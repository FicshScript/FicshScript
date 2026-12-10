#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
VERIFIER="$ROOT/tools/verify_nv_cubin.py"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

. "$ROOT/tests/gpu/gpu_env.sh"

echo "=== GPU Phase 3A Verification Suite (Independent Native NVIDIA SASS Backend, SM 6.0 .. SM 12.1) ==="

gpu_tool readelf "Phase 3A llvm-readelf cross-checks of the cubin ELF layout" || true

# 0. Self-test the clean-room verifier against NAK reference vectors
python3 "$VERIFIER" --self-test

# 1. Comprehensive multi-kernel suite covering integer, 64-bit, div/rem, float/f64, shared, barriers, subgroups, atomics
cat > "$TMP/nv_suite.fsc" <<'EOF'
@kernel(workgroup = [64, 1, 1])
fn vec_and_div(a: []const global u32, b: []const global u32, out: []global u32, n: u32) {
    let gid = @global_id_x()
    if gid < n && n <= a.len as u32 && n <= b.len as u32 && n <= out.len as u32 {
        let q = a[gid] / (b[gid] + 1u32)
        let r = a[gid] % (b[gid] + 1u32)
        out[gid] = q ^ r
    }
}

@kernel(workgroup = [32, 1, 1])
fn math_and_sg(src: []const global f32, dst: []global f32, n: u32) {
    let gid = @global_id_x()
    var v: f32 = 1.0f32
    if gid < n && n <= src.len as u32 { v = src[gid] / 3.0f32 }
    let s = @subgroup_add(v)
    if gid < n && n <= dst.len as u32 { dst[gid] = s }
}

@kernel(workgroup = [64, 1, 1])
fn shared_and_atom(acc: []global u64, out: []global u32, vals: []const global u32, n: u32) {
    @shared var tile: [64]u32
    let lid = @local_id_x()
    let gid = @global_id_x()
    var v: u32 = 0u32
    if gid < n && n <= vals.len as u32 { v = vals[gid] }
    tile[lid] = v
    @barrier_workgroup()
    let peer = tile[63u32 - lid]
    if gid < n && n <= out.len as u32 {
        out[gid] = peer + tile[lid]
    }
    if lid == 0u32 && acc.len > 0 {
        let _old = @atomic_fetch_add(&acc[0], 1u64, relaxed)
    }
}

@kernel(workgroup = [64, 1, 1])
fn watchdog_loop_k(out: []global u32, iters: u32) {
    let gid = @global_id_x()
    var s: u32 = 0u32
    var i: u32 = 0u32
    while i < iters {
        s = s + i
        i = i + 1u32
    }
    if (gid as i64) < out.len {
        out[gid] = s
    }
}

fn main() -> i64 { return 0 }
EOF

# 2. All 16 concrete SM targets
ALL_SMS="60 61 62 70 72 75 80 86 87 89 90 100 103 110 120 121"
for sm in $ALL_SMS; do
    OUT_C="$TMP/suite_sm${sm}.cubin"
    "$FICSHC" -O2 --gpu="nvidia:sm_${sm}" --debug-gpu=verify --gpu-emit-only --gpu-watchdog=1000000 \
        "$TMP/nv_suite.fsc" -o "$OUT_C" 2>/dev/null
    python3 "$VERIFIER" --expect-sm "$sm" --expect-qual base --require-watchdog "$OUT_C" >/dev/null
    if [ "$GPU_TOOL_READELF" = 1 ]; then "$LLVM_READELF" -h -S -s -l "$OUT_C" >/dev/null; fi
done
echo "  ok: all 16 concrete SM targets (sm_60..sm_121) compiled, decoded & Level-2D verified"

# 3. Accelerator ('a') and Family ('f') qualifiers
ACCEL_TARGETS="90a 100a 103a 110a 120a 121a"
for t in $ACCEL_TARGETS; do
    sm="${t%a}"
    OUT_C="$TMP/suite_sm${t}.cubin"
    "$FICSHC" -O2 --gpu="nvidia:sm_${t}" --debug-gpu=verify --gpu-emit-only "$TMP/nv_suite.fsc" -o "$OUT_C" 2>/dev/null
    python3 "$VERIFIER" --expect-sm "$sm" --expect-qual a "$OUT_C" >/dev/null
done
FAM_TARGETS="100f 103f 110f 120f 121f"
for t in $FAM_TARGETS; do
    sm="${t%f}"
    OUT_C="$TMP/suite_sm${t}.cubin"
    "$FICSHC" -O2 --gpu="nvidia:sm_${t}" --debug-gpu=verify --gpu-emit-only "$TMP/nv_suite.fsc" -o "$OUT_C" 2>/dev/null
    python3 "$VERIFIER" --expect-sm "$sm" --expect-qual f "$OUT_C" >/dev/null
done
echo "  ok: all 'a' and 'f' qualifiers validated (e_flags & .note.nv.family)"

# 4. Existing GPU test programs (SGEMM tiled, scan/hist, Strategy-B traps)
for prog in "$ROOT/tests/gpu/p1b_sgemm_tiled.fsc" "$ROOT/tests/gpu/p1b_scan_hist.fsc" "$ROOT/tests/gpu/p1b_strategy_b_trap.fsc"; do
    for sm in 61 75 89 90 100 120; do
        OUT_P="$TMP/$(basename "$prog" .fsc)_sm${sm}.cubin"
        "$FICSHC" -O2 --gpu="nvidia:sm_${sm}" --debug-gpu=verify --gpu-emit-only --gpu-watchdog=1000000 "$prog" -o "$OUT_P" 2>/dev/null
        python3 "$VERIFIER" --expect-sm "$sm" --require-watchdog "$OUT_P" >/dev/null
    done
done
echo "  ok: existing SGEMM, scan/hist & Strategy-B trap suites verified across SM61..SM120"

# 5. Serial scheduling & register spill / local memory stress test (forces > 248 live regs)
python3 - <<'PY' > "$TMP/hi_pressure.fsc"
lines = ["@kernel(workgroup = [64, 1, 1])", "fn spill_stress(inp: []const global u32, out: []global u32) {", "    let gid = @global_id_x()", "    if (gid as i64) + 270 >= inp.len || (gid as i64) >= out.len { return }"]
N = 265
for i in range(N):
    lines.append(f"    let v{i} = inp[gid + {i}u32] + {i + 1}u32")
acc = " + ".join(f"v{i}" for i in range(N))
lines.append(f"    out[gid] = {acc}")
lines.append("}")
lines.append("fn main() -> i64 { return 0 }")
print("\n".join(lines))
PY

for sm in 61 89 120; do
    SP_C="$TMP/spill_sm${sm}.cubin"
    "$FICSHC" -O2 --gpu="nvidia:sm_${sm}" --debug-gpu=verify --gpu-emit-only --gpu-sched=serial \
        "$TMP/hi_pressure.fsc" -o "$SP_C" 2>/dev/null
    python3 "$VERIFIER" --expect-sm "$sm" --require-serial "$SP_C" >/dev/null
    if [ "$GPU_TOOL_READELF" = 1 ]; then "$LLVM_READELF" -S "$SP_C" | grep -q '\.nv\.local\.'; fi
done
echo "  ok: high-pressure STL/LDL spill (.nv.local.*) & --gpu-sched=serial verified on SM61/SM89/SM120"

# 6. Multi-target emission & bit-for-bit determinism
mkdir -p "$TMP/m1" "$TMP/m2"
"$FICSHC" -O2 --gpu="nvidia:sm_61,nvidia:sm_89,nvidia:sm_120" --debug-gpu=verify --gpu-emit-only --gpu-emit-dir="$TMP/m1" "$TMP/nv_suite.fsc" 2>/dev/null
"$FICSHC" -O2 --gpu="nvidia:sm_61,nvidia:sm_89,nvidia:sm_120" --debug-gpu=verify --gpu-emit-only --gpu-emit-dir="$TMP/m2" "$TMP/nv_suite.fsc" 2>/dev/null
for sm in 61 89 120; do
    F1="$TMP/m1/vec_and_div.sm_${sm}.cubin"
    F2="$TMP/m2/vec_and_div.sm_${sm}.cubin"
    test -f "$F1"
    cmp -s "$F1" "$F2"
    python3 "$VERIFIER" --expect-sm "$sm" "$F1" >/dev/null
done
echo "  ok: multi-target CUBIN emission & bit-for-bit determinism"

# 7. Negative compile-time rejections (Maxwell sm_5x, bad qualifiers, deferred PTX, SMEM overflow)
neg_check() {
    local name="$1"; local tgt="$2"; local expect="$3"; local src="$4"
    if "$FICSHC" --gpu="$tgt" --gpu-emit-only "$src" -o "$TMP/bad.cubin" 2>"$TMP/neg.err"; then
        echo "FAIL: negative test '$name' unexpectedly succeeded!"
        exit 1
    fi
    grep -q "$expect" "$TMP/neg.err"
}
neg_check "sm_50 rejected" "nvidia:sm_50" "minimum supported architecture is Pascal" "$TMP/nv_suite.fsc"
neg_check "sm_52 rejected" "nvidia:sm_52" "minimum supported architecture is Pascal" "$TMP/nv_suite.fsc"
neg_check "sm_75a rejected" "nvidia:sm_75a" "qualifier is only valid on sm_90a" "$TMP/nv_suite.fsc"
neg_check "sm_89f rejected" "nvidia:sm_89f" "qualifier is only valid on Blackwell" "$TMP/nv_suite.fsc"
neg_check "sm_90f rejected" "nvidia:sm_90f" "qualifier is only valid on Blackwell" "$TMP/nv_suite.fsc"
neg_check "nvidia-ptx sm_50 rejected" "nvidia-ptx:sm_50" "minimum supported architecture is Pascal" "$TMP/nv_suite.fsc"

cat > "$TMP/smem_big.fsc" <<'EOF'
@kernel(workgroup = [64, 1, 1])
fn too_big(out: []global u32) {
    @shared var big: [36000]u32 // 144 KB > 128 KB on sm_110
    big[0] = 1u32
    if out.len > 0 { out[0] = big[0] }
}
fn main() -> i64 { return 0 }
EOF
neg_check "smem overflow sm_110" "nvidia:sm_110" "exceeds SM shared memory limit" "$TMP/smem_big.fsc"
echo "  ok: negative architecture/qualifier/SMEM diagnostics verified"

gpu_summary
echo "PASS: test_gpu_phase3a.sh"
