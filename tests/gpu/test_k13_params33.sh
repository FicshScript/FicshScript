#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# B11 (K13) regression test: kernel with 35 parameters (>32 fixed array limit)
# must compile cleanly without OOB writes in SpvPushAbi.param_ssbo_bind, pass spirv-val,
# simulate cleanly on AMD & NVIDIA, and execute cleanly on live AMD / Vulkan / lavapipe.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

SRC="$WORK/params35.fsc"
cat > "$SRC" << 'EOF'
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn sum35(
    out: []global u32,
    p01: u32, p02: u32, p03: u32, p04: u32, p05: u32, p06: u32, p07: u32, p08: u32,
    p09: u32, p10: u32, p11: u32, p12: u32, p13: u32, p14: u32, p15: u32, p16: u32,
    p17: u32, p18: u32, p19: u32, p20: u32, p21: u32, p22: u32, p23: u32, p24: u32,
    p25: u32, p26: u32, p27: u32, p28: u32, p29: u32, p30: u32, p31: u32, p32: u32,
    p33: u32, p34: u32
) {
    let t = @global_id_x()
    if t < 64u32 {
        out[t] = t + p01 + p02 + p03 + p04 + p05 + p06 + p07 + p08
               + p09 + p10 + p11 + p12 + p13 + p14 + p15 + p16
               + p17 + p18 + p19 + p20 + p21 + p22 + p23 + p24
               + p25 + p26 + p27 + p28 + p29 + p30 + p31 + p32
               + p33 + p34
    }
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 0 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    let n: i64 = 64
    var d_out = gpu_alloc[u32](&dev, n)
    defer gpu_free[u32](&dev, &d_out)
    var h_out: [64]u32
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    let rc = @gpu_launch(&q, cfg, sum35, gpu_slice[u32](&d_out),
        1u32, 2u32, 3u32, 4u32, 5u32, 6u32, 7u32, 8u32,
        9u32, 10u32, 11u32, 12u32, 13u32, 14u32, 15u32, 16u32,
        17u32, 18u32, 19u32, 20u32, 21u32, 22u32, 23u32, 24u32,
        25u32, 26u32, 27u32, 28u32, 29u32, 30u32, 31u32, 32u32,
        33u32, 34u32)
    if rc != GPU_OK { return 1 }
    let _ = gpu_download[u32](&q, h_out[..], &d_out)
    // sum(1..34) = 34 * 35 / 2 = 595
    var t: i64 = 0
    while t < n {
        if h_out[t] != ((t as u32) + 595u32) { return 2 }
        t += 1
    }
    return 0
}
EOF

# Compact <=128B variant for Vulkan 1.1 push-constant-only limit
SRC_VK11="$WORK/params35_vk11.fsc"
cat > "$SRC_VK11" << 'EOF'
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn sum35_vk11(
    out: []global u32,
    p01: u16, p02: u16, p03: u16, p04: u16, p05: u16, p06: u16, p07: u16, p08: u16,
    p09: u16, p10: u16, p11: u16, p12: u16, p13: u16, p14: u16, p15: u16, p16: u16,
    p17: u16, p18: u16, p19: u16, p20: u16, p21: u16, p22: u16, p23: u16, p24: u16,
    p25: u16, p26: u16, p27: u16, p28: u16, p29: u16, p30: u16, p31: u16, p32: u16,
    p33: u16, p34: u16
) {
    let t = @global_id_x()
    if t < 64u32 {
        out[t] = t + (p01 as u32) + (p02 as u32) + (p03 as u32) + (p04 as u32)
               + (p05 as u32) + (p06 as u32) + (p07 as u32) + (p08 as u32)
               + (p09 as u32) + (p10 as u32) + (p11 as u32) + (p12 as u32)
               + (p13 as u32) + (p14 as u32) + (p15 as u32) + (p16 as u32)
               + (p17 as u32) + (p18 as u32) + (p19 as u32) + (p20 as u32)
               + (p21 as u32) + (p22 as u32) + (p23 as u32) + (p24 as u32)
               + (p25 as u32) + (p26 as u32) + (p27 as u32) + (p28 as u32)
               + (p29 as u32) + (p30 as u32) + (p31 as u32) + (p32 as u32)
               + (p33 as u32) + (p34 as u32)
    }
}
fn main() -> i64 { return 0 }
EOF

# 1. Offline compile + spirv-val across vulkan:1.1 (<=128B), 1.2, 1.4, amd:gfx1101, nvidia:sm_89
if gpu_tool spirv "spirv-val on sum35 (vulkan1.1/1.2/1.4)"; then
    HAS_SPIRV=1
else
    HAS_SPIRV=0
fi
mkdir -p "$WORK/spv_1.1"
"$FICSHC" -O2 --gpu=vulkan:1.1 --gpu-emit-only "--gpu-emit-dir=$WORK/spv_1.1" "$SRC_VK11"
test -f "$WORK/spv_1.1/sum35_vk11.spv"
if [ "$HAS_SPIRV" = "1" ]; then
    spirv-val --target-env vulkan1.1 "$WORK/spv_1.1/sum35_vk11.spv" >/dev/null
fi
for vk in 1.2 1.4; do
    d="$WORK/spv_${vk}"
    mkdir -p "$d"
    "$FICSHC" -O2 "--gpu=vulkan:${vk}" --gpu-emit-only "--gpu-emit-dir=$d" "$SRC"
    test -f "$d/sum35.spv"
    if [ "$HAS_SPIRV" = "1" ]; then
        spirv-val --target-env "vulkan${vk}" "$d/sum35.spv" >/dev/null
    fi
done
echo "  ok: 35-parameter kernel compiled and passed spirv-val on vulkan:1.1, 1.2, 1.4"

# 2. ISA simulator on amd:gfx1101 and nvidia:sm_89
python3 -I - "$ROOT/tools" "$FICSHC" "$SRC" "$WORK" << 'PY'
import os, struct, sys
tools, ficshc, src, work = sys.argv[1:5]
sys.path.insert(0, tools)
import run_gpu_isa_sim as R

N = 64
vals = list(range(1, 35))
exp_sum = sum(vals)
for backend, tgt in (("amd", "gfx1101"), ("nvidia", "sm_89")):
    bpath = R.compile_gpu(ficshc, f"{backend}:{tgt}", src, os.path.join(work, f"sim_{backend}"))
    mem = R.make_mem(backend)
    p_out = mem.alloc(N * 4, tag="out")
    p_trap = mem.alloc(64, b"\x00" * 64, tag="trap")
    args = R.pack_slice(p_out, N) + struct.pack("<34I", *vals)
    R.run_bin(backend, bpath, "sum35", (1, 1, 1), (64, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
    got = list(struct.unpack(f"<{N}I", mem.read_bytes(p_out, N * 4)))
    exp = [t + exp_sum for t in range(N)]
    assert got == exp, f"{backend}:{tgt} sum35 mismatch: {got[:8]} != {exp[:8]}"
print("  ok: 35-parameter sum35 simulated cleanly on amd:gfx1101 and nvidia:sm_89")
PY

# 3. Live GPU execution (AMD native / Vulkan / lavapipe)
"$FICSHC" -O2 --gpu=amd:gfx1101,vulkan:1.4 "$SRC" -o "$WORK/params35_bin"
"$WORK/params35_bin"
for pair in "amd:native AMD" "vulkan:Vulkan hardware" "lavapipe:lavapipe"; do
    bk="${pair%%:*}"; nm="${pair#*:}"
    if gpu_has "$bk" "live 35-parameter kernel ($nm)"; then
        FICSH_GPU_BACKEND="$bk" "$WORK/params35_bin"
        echo "  ok: live sum35 passed on $nm ($bk)"
    fi
done

gpu_summary
