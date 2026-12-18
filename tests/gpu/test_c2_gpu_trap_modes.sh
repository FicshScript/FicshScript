#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# C2 regression suite:
#   1. Explicit --gpu-trap=fast|strict wins over --memory=off across all backends.
#   2. Plain (unannotated) helpers called from kernels also trap when --gpu-trap is on,
#      while host callers of the same helper remain unchecked under --memory=off.
#   3. Default --gpu-trap follows --memory (off for --memory=off, on otherwise), and
#      explicit --gpu-trap=off suppresses kernel bounds traps while keeping host checks.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

cat > "$WORK/kern_oob.fsc" << 'EOF'
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn fill(out: []global u32, n: u32) {
    let i = @global_id_x()
    if i < n {
        out[i] = i
    }
    if i == 0u32 {
        out[n] = 999u32
    }
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 2 }
    var q = gpu_queue(&dev)
    var b = gpu_alloc[u32](&dev, 64)
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    let rc = @gpu_launch(&q, cfg, fill, gpu_slice[u32](&b), 64u32)
    gpu_free[u32](&dev, &b)
    gpu_shutdown(&dev)
    return rc
}
EOF

cat > "$WORK/helper_oob.fsc" << 'EOF'
import std.gpu

fn touch_oob(buf: []global u32, idx: u32) -> u32 {
    return buf[idx]
}

@device
fn dev_read(buf: []global u32, idx: u32) -> u32 {
    return touch_oob(buf, idx)
}

@kernel(workgroup = [64, 1, 1])
fn probe_k(buf: []global u32, n: u32) {
    let i = @global_id_x()
    if i == 0u32 {
        buf[0] = dev_read(buf, n)
    }
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 2 }
    var q = gpu_queue(&dev)
    var b = gpu_alloc[u32](&dev, 64)
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    let rc = @gpu_launch(&q, cfg, probe_k, gpu_slice[u32](&b), 64u32)
    gpu_free[u32](&dev, &b)
    gpu_shutdown(&dev)
    return rc
}
EOF

cat > "$WORK/host_only.fsc" << 'EOF'
fn pick_val(s: []u32, idx: i64) -> u32 {
    return s[idx]
}

fn main() -> i64 {
    var arr: [4]u32
    arr[0] = 11u32
    arr[1] = 22u32
    arr[2] = 33u32
    arr[3] = 44u32
    let v = pick_val(arr[0..2], 2)
    return v as i64
}
EOF

# 1. Offline emit-only artifact hash relations across all 4 backends + validators + ISA simulator
python3 -I - "$ROOT" "$FICSHC" "$WORK" << 'PY'
import glob, hashlib, os, struct, subprocess, sys

root, ficshc, work = sys.argv[1:4]
sys.path.insert(0, os.path.join(root, "tools"))
import run_gpu_isa_sim as R
import sim_amd_hsaco as S

def emit_hash(src, tgt, extra, tag):
    d = os.path.join(work, f"{os.path.basename(src)}_{tgt.replace(':', '_')}_{tag}")
    os.makedirs(d, exist_ok=True)
    cmd = [ficshc, "-I", root, "-O2", f"--gpu={tgt}", "--gpu-emit-only", f"--gpu-emit-dir={d}"] + extra + [src]
    cp = subprocess.run(cmd, capture_output=True, text=True)
    assert cp.returncode == 0, f"emit failed ({cmd}): {cp.stderr}"
    files = sorted(glob.glob(os.path.join(d, "*")))
    assert len(files) == 1, f"expected 1 artifact in {d}, got {files}"
    data = open(files[0], "rb").read()
    return hashlib.sha256(data).hexdigest(), files[0]

for src in (os.path.join(work, "kern_oob.fsc"), os.path.join(work, "helper_oob.fsc")):
    for tgt in ("vulkan:1.4", "amd:gfx1101", "nvidia:sm_89", "nvidia-ptx:sm_89"):
        h_def, _   = emit_hash(src, tgt, [], "def")
        h_off, _   = emit_hash(src, tgt, ["--memory=off"], "off")
        h_str, f_s = emit_hash(src, tgt, ["--memory=off", "--gpu-trap=strict"], "off_strict")
        h_fst, _   = emit_hash(src, tgt, ["--memory=off", "--gpu-trap=fast"], "off_fast")
        h_o_o, _   = emit_hash(src, tgt, ["--memory=off", "--gpu-trap=off"], "off_off")
        h_f_o, _   = emit_hash(src, tgt, ["--memory=fast", "--gpu-trap=off"], "fast_off")
        assert h_str == h_def, f"{os.path.basename(src)} {tgt}: --memory=off --gpu-trap=strict != default"
        assert h_fst == h_def, f"{os.path.basename(src)} {tgt}: --memory=off --gpu-trap=fast != default"
        assert h_o_o == h_off, f"{os.path.basename(src)} {tgt}: --memory=off --gpu-trap=off != --memory=off"
        assert h_f_o == h_off, f"{os.path.basename(src)} {tgt}: --memory=fast --gpu-trap=off != --memory=off"
        assert h_off != h_def, f"{os.path.basename(src)} {tgt}: --memory=off == default (missing traps!)"

        # Simulator verification for AMD + NVIDIA under --memory=off --gpu-trap=strict
        if tgt in ("amd:gfx1101", "nvidia:sm_89"):
            backend = "amd" if tgt.startswith("amd:") else "nvidia"
            kname = "fill" if src.endswith("kern_oob.fsc") else "probe_k"
            mem = S.SimMemory()
            n = 64
            p_buf = mem.alloc((n + 4) * 4, tag="buf")
            p_trap = mem.alloc(64, tag="trap")
            args = R.pack_slice(p_buf, n) + struct.pack("<I", n)
            R.run_bin(backend, f_s, kname, (1, 1, 1), (64, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
            t_state = mem.read_u(p_trap, 4)
            t_kind = mem.read_u(p_trap + 4, 4)
            assert t_state != 0 and t_kind == 1, f"{backend} {kname} --memory=off --gpu-trap=strict: trap=({t_state},{t_kind})"

print("  ok: emit-only hash equivalences (4 backends) & simulator trap verification (AMD/NV) passed")
PY

if gpu_tool spirv "C2 spirv-val"; then
    spirv-val --target-env vulkan1.4 "$WORK"/kern_oob.fsc_vulkan_1.4_off_strict/*.spv
    spirv-val --target-env vulkan1.4 "$WORK"/helper_oob.fsc_vulkan_1.4_off_strict/*.spv
    echo "  ok: spirv-val passed on --memory=off --gpu-trap=strict artifacts"
fi
if gpu_tool llvm "C2 verify_amd_hsaco"; then
    python3 -I "$ROOT/tools/verify_amd_hsaco.py" "$WORK"/kern_oob.fsc_amd_gfx1101_off_strict/*.hsaco >/dev/null
    python3 -I "$ROOT/tools/verify_amd_hsaco.py" "$WORK"/helper_oob.fsc_amd_gfx1101_off_strict/*.hsaco >/dev/null
    echo "  ok: verify_amd_hsaco passed on --memory=off --gpu-trap=strict artifacts"
fi
python3 -I "$ROOT/tools/verify_nv_cubin.py" "$WORK"/kern_oob.fsc_nvidia_sm_89_off_strict/*.cubin >/dev/null
python3 -I "$ROOT/tools/verify_nv_cubin.py" "$WORK"/helper_oob.fsc_nvidia_sm_89_off_strict/*.cubin >/dev/null
echo "  ok: verify_nv_cubin passed on --memory=off --gpu-trap=strict artifacts"

# 2. Host-only OOB read remains unchecked under --memory=off --gpu-trap=strict, and checked under --memory=fast --gpu-trap=off
# The fixture is an intentional out-of-bounds read, so bypass the static auditor that rejects it at compile time.
"$FICSHC" -O2 --memory=off --gpu-trap=strict --no-mem-audit "$WORK/host_only.fsc" -o "$WORK/host_only_bin"
hrc_off=0
"$WORK/host_only_bin" || hrc_off=$?
[ "$hrc_off" -eq 33 ] || { echo "FAIL: host_only --memory=off --gpu-trap=strict expected rc=33, got $hrc_off"; exit 1; }
"$FICSHC" -O2 --memory=fast --gpu-trap=off --no-mem-audit "$WORK/host_only.fsc" -o "$WORK/host_only_fast"
hrc=0
"$WORK/host_only_fast" > /dev/null 2>&1 || hrc=$?
[ "$hrc" -eq 134 ] || { echo "FAIL: host_only --memory=fast --gpu-trap=off expected rc=134, got $hrc"; exit 1; }
echo "  ok: host-only OOB unchecked (v=33) under --memory=off --gpu-trap=strict and trapped (134) under --memory=fast --gpu-trap=off"

# 3. Compile fat binaries for live verification
"$FICSHC" -I "$ROOT" -O2 --gpu=vulkan:1.4,amd:gfx1101 --memory=off --gpu-trap=strict "$WORK/kern_oob.fsc" -o "$WORK/k_off_strict"
"$FICSHC" -I "$ROOT" -O2 --gpu=vulkan:1.4,amd:gfx1101 --memory=off --gpu-trap=fast   "$WORK/kern_oob.fsc" -o "$WORK/k_off_fast"
"$FICSHC" -I "$ROOT" -O2 --gpu=vulkan:1.4,amd:gfx1101 --memory=off                   "$WORK/kern_oob.fsc" -o "$WORK/k_off"
"$FICSHC" -I "$ROOT" -O2 --gpu=vulkan:1.4,amd:gfx1101 --gpu-trap=off                 "$WORK/kern_oob.fsc" -o "$WORK/k_trap_off"
"$FICSHC" -I "$ROOT" -O2 --gpu=vulkan:1.4,amd:gfx1101 --memory=off --gpu-trap=strict "$WORK/helper_oob.fsc" -o "$WORK/h_off_strict"
"$FICSHC" -I "$ROOT" -O2 --gpu=vulkan:1.4,amd:gfx1101 --memory=off                   "$WORK/helper_oob.fsc" -o "$WORK/h_off"

run_live_expect() {
    local label="$1" be="$2" bin="$3" want_rc="$4" want_line="$5"
    local rc=0
    FICSH_GPU_BACKEND="$be" timeout 15 "$bin" > "$WORK/live.out" 2> "$WORK/live.err" || rc=$?
    if [ "$rc" -ne "$want_rc" ]; then
        echo "FAIL: [$label/$be] expected rc=$want_rc, got $rc" >&2
        cat "$WORK/live.err" >&2
        exit 1
    fi
    if [ "$want_rc" -eq 134 ]; then
        grep -q "\[ficsh-gpu trap\].*kind=1" "$WORK/live.err" || { echo "FAIL: [$label/$be] missing trap message"; cat "$WORK/live.err"; exit 1; }
        if [ -n "$want_line" ]; then
            grep -q "line=$want_line " "$WORK/live.err" || { echo "FAIL: [$label/$be] expected line=$want_line"; cat "$WORK/live.err"; exit 1; }
        fi
    fi
}

for be in vulkan lavapipe amd; do
    if ! gpu_has "$be" "C2 live trap matrix ($be)"; then continue; fi
    run_live_expect "k_off_strict" "$be" "$WORK/k_off_strict" 134 10
    run_live_expect "k_off_fast"   "$be" "$WORK/k_off_fast"   134 10
    run_live_expect "k_off"        "$be" "$WORK/k_off"        0   ""
    run_live_expect "k_trap_off"   "$be" "$WORK/k_trap_off"   0   ""
    run_live_expect "h_off_strict" "$be" "$WORK/h_off_strict" 134 4
    run_live_expect "h_off"        "$be" "$WORK/h_off"        0   ""
    echo "  ok: live [$be] --memory=off --gpu-trap=fast|strict & plain-helper trap matrix passed"
done

gpu_summary
echo "PASS: test_c2_gpu_trap_modes.sh"
