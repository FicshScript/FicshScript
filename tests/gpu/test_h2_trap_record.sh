#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# H2 (K11): one trap record and one trap-kind numbering on every GPU backend. Before, the NVIDIA backends (SASS and
# PTX) wrote only the kind and the line and left the record in state 1, so CUDA printed gid=(0,0,0) lid=0 idx=0 len=0
# for every trap, and their loop watchdog recorded kind 9 where AMD records 6; the runtime had no text for some kinds.
#
#   1. Kind table: every GPU_TRAP_KIND_* (compiler/core/config.fsc) has its own text in gpu_trap_kind_text
#      (std/gpu.fsc), and a kind it does not know prints a text too.
#   2. tests/gpu/h2_trap.fsc (tests/gpu/h2_trap_lib.py) on sm_61/70/75/80/86/89/90/120 (sim_nv_cubin.py) and PTX
#      sm_70/89 (sim_nv_ptx.py) at -O0/-O2 and AMD gfx1101/gfx942 at -O2 (sim_amd_hsaco.py): one failing lane per
#      kernel (out of bounds in a 3D launch with a fixed and a launch-time workgroup, out of bounds before a barrier,
#      a loop the watchdog ends, also before a workgroup barrier and before @coop_mma): the 64-byte record is the same
#      on every backend, word for word (state 2, kind, line, global id, local linear id, idx, len), outputs exact,
#      --debug-gpu=verify and verify_nv_cubin.py clean. The watchdog ends the lane (AMD: its wave), so the barrier
#      lets the other lanes through (the simulators' exit_releases_barrier rule) and warp 0 skips @coop_mma when it is
#      no longer whole; before, NVIDIA poisoned the lane and kept it looping, so such a launch never ended.
#   3. Live (exit 77 per step when the device is absent): the out-of-bounds launch on ROCr, RADV and lavapipe and the
#      watchdog launches (without and with a barrier) on ROCr exit 134 with the whole report line.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

python3 -I "$ROOT/tests/gpu/h2_trap_lib.py" --kinds
python3 -I "$ROOT/tests/gpu/h2_trap_lib.py" "$FICSHC" "$WORK/sim" --jobs "${GPU_SIM_JOBS:-$(nproc 2>/dev/null || echo 1)}"

# --- live: the report line of each runtime ---------------------------------------------------------------------
cat > "$WORK/h2_live_oob.fsc" << 'EOF'
import std.gpu

@kernel(workgroup = [4, 4, 2])
fn h2_live_oob(out: []global u32, sel: u32) {
    let i = @global_id_x() + @global_id_y() * 8u32 + @global_id_z() * 64u32
    var j = i
    if i == sel { j = i + 1000u32 }
    out[j] = i
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 77 }
    var q = gpu_queue(&dev)
    var obuf = gpu_alloc[u32](&dev, 256)
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 2u32, y: 2u32, z: 2u32 },
        workgroup: Dim3 { x: 4u32, y: 4u32, z: 2u32 },
        shared_bytes: 0u32,
    }
    let rc = @gpu_launch(&q, cfg, h2_live_oob, gpu_slice[u32](&obuf), 245u32)
    gpu_free[u32](&dev, &obuf)
    gpu_shutdown(&dev)
    return rc
}
EOF
cat > "$WORK/h2_live_wd.fsc" << 'EOF'
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn h2_live_wd(out: []global u32, sel: u32) {
    let i = @global_id_x()
    var x = i + 1u32
    while x != 0u32 && i == sel { x = (x + 1u32) | 1u32 }
    out[i] = x
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 77 }
    var q = gpu_queue(&dev)
    var obuf = gpu_alloc[u32](&dev, 128)
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 2u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    let rc = @gpu_launch(&q, cfg, h2_live_wd, gpu_slice[u32](&obuf), 64u32)
    gpu_free[u32](&dev, &obuf)
    gpu_shutdown(&dev)
    return rc
}
EOF
# the same loop before a workgroup barrier: the watchdog ends the wave, and the other wave passes the barrier
sed -e 's/fn h2_live_wd(/fn h2_live_wd_bar(/' -e 's/^    out\[i\] = x$/    @barrier_workgroup()\n    out[i] = x/' \
    -e 's/cfg, h2_live_wd,/cfg, h2_live_wd_bar,/' "$WORK/h2_live_wd.fsc" > "$WORK/h2_live_wd_bar.fsc"
grep -q '@barrier_workgroup()' "$WORK/h2_live_wd_bar.fsc"
OOB_LINE="$(grep -n 'out\[j\] = i' "$WORK/h2_live_oob.fsc" | cut -d: -f1)"
"$FICSHC" -O2 --gpu=amd:gfx1101,vulkan:1.2 "$WORK/h2_live_oob.fsc" -o "$WORK/live_oob"
"$FICSHC" -O2 --gpu=amd:gfx1101 --gpu-watchdog=50 "$WORK/h2_live_wd.fsc" -o "$WORK/live_wd"
"$FICSHC" -O2 --gpu=amd:gfx1101 --gpu-watchdog=50 "$WORK/h2_live_wd_bar.fsc" -o "$WORK/live_wd_bar"

live_trap() { # live_trap <label> <binary> <expected report line> <env...>
    local label="$1" bin="$2" want="$3" rc
    shift 3
    set +e
    env "$@" timeout 20s "$bin" > "$WORK/$label.out" 2> "$WORK/$label.err"
    rc=$?
    set -e
    if [ "$rc" -ne 134 ]; then
        echo "FAIL: $label: expected exit 134 from the trap, got $rc" >&2; cat "$WORK/$label.err" >&2; exit 1
    fi
    if ! grep -qxF "$want" "$WORK/$label.err"; then
        echo "FAIL: $label: expected the report line" >&2; echo "  $want" >&2; echo "got:" >&2; cat "$WORK/$label.err" >&2
        exit 1
    fi
    echo "  ok: $label: $want"
}
if gpu_has amd "live ROCr gfx1101 out-of-bounds report"; then
    live_trap rocr_oob "$WORK/live_oob" \
        "[ficsh-gpu trap] backend=amd-gfx1101 kind=1 line=$OOB_LINE gid=(5,6,3) lid=25 idx=1245 len=256 (index out of bounds)" \
        FICSH_GPU_BACKEND=amd
fi
if gpu_has amd "live ROCr gfx1101 watchdog report"; then
    live_trap rocr_wd "$WORK/live_wd" \
        "[ficsh-gpu trap] backend=amd-gfx1101 kind=6 line=0 gid=(64,0,0) lid=0 idx=50 len=50 (watchdog: a loop ran more than --gpu-watchdog iterations)" \
        FICSH_GPU_BACKEND=amd
fi
if gpu_has amd "live ROCr gfx1101 watchdog report with a barrier"; then
    live_trap rocr_wd_bar "$WORK/live_wd_bar" \
        "[ficsh-gpu trap] backend=amd-gfx1101 kind=6 line=0 gid=(64,0,0) lid=0 idx=50 len=50 (watchdog: a loop ran more than --gpu-watchdog iterations)" \
        FICSH_GPU_BACKEND=amd
fi
VK_OOB="kind=1 line=$OOB_LINE wg=(1,1,1) loc=(1,2,1) idx=1245 len=256 (index out of bounds)"
if gpu_has vulkan "live RADV out-of-bounds report"; then
    live_trap radv_oob "$WORK/live_oob" "[ficsh-gpu trap] backend=vulkan $VK_OOB" FICSH_GPU_BACKEND=vulkan
fi
if gpu_has lavapipe "live lavapipe out-of-bounds report"; then
    live_trap lvp_oob "$WORK/live_oob" "[ficsh-gpu trap] backend=lavapipe $VK_OOB" FICSH_GPU_BACKEND=lavapipe
fi

gpu_summary
