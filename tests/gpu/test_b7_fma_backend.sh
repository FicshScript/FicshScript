#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# B7 regression test: scalar @fma lowering across AMD, NVIDIA SASS, and NVIDIA PTX,
# single-rounding simulation accuracy, and fail-loud gpu_ice (exit 70) on unhandled IR ops.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# 1. Check PTX emits fma.rn.f32 and fma.rn.f64 (BASE drops VFma silently)
CPU_FLAG=""
case "$(uname -m)" in x86_64|amd64) CPU_FLAG="--cpu=x86-64-v3" ;; esac

cat > "$WORK/fma_ptx.fsc" << 'EOF'
import std.gpu
@kernel(workgroup = [32, 1, 1])
fn fma_pair(out_f: []global f32, out_d: []global f64, a: []const global f32, da: []const global f64, n: u32) {
    let i = @global_id_x()
    if i < n {
        out_f[i] = @fma(a[i], a[i], -1.0f32)
        out_d[i] = @fma(da[i], da[i], -1.0)
    }
}
fn main() -> i64 { return 0 }
EOF

mkdir -p "$WORK/ptx"
"$FICSHC" -O2 $CPU_FLAG --gpu=nvidia-ptx:sm_89 --gpu-emit-only --gpu-emit-dir="$WORK/ptx" "$WORK/fma_ptx.fsc"
PTX="$(echo "$WORK/ptx"/*.ptx | awk '{print $1}')"
grep -q "fma\.rn\.f32" "$PTX"
grep -q "fma\.rn\.f64" "$PTX"
python3 "$ROOT/tools/verify_nv_cubin.py" --ptx --expect-sm 89 "$PTX" >/dev/null
echo "  ok: PTX emits fma.rn.f32 and fma.rn.f64"

# 2. Check AMD emits a single v_fma_f32 (not 4-lane SIMD loop) and v_fma_f64
mkdir -p "$WORK/amd"
"$FICSHC" -O2 $CPU_FLAG --gpu=amd:gfx1101 --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$WORK/amd" "$WORK/fma_ptx.fsc" 2>"$WORK/amd_asm.txt"
CNT_F32=$(grep -c "v_fma_f32" "$WORK/amd_asm.txt" || true)
CNT_F64=$(grep -c "v_fma_f64" "$WORK/amd_asm.txt" || true)
if [ "$CNT_F32" -ne 1 ] || [ "$CNT_F64" -ne 1 ]; then
    echo "FAIL: expected 1 v_fma_f32 and 1 v_fma_f64, got f32=$CNT_F32 f64=$CNT_F64" >&2
    exit 1
fi
echo "  ok: AMD emits single v_fma_f32 and single v_fma_f64"

# 3. Single-rounding FMA simulator check on gfx1101 and sm_89
python3 -I - "$ROOT/tools" "$FICSHC" "$WORK" << 'PY'
import os, sys
tools, ficshc, work = sys.argv[1:4]
sys.path.insert(0, tools)
import run_gpu_isa_sim as R
fma_src = os.path.join(work, "fma_scalar.fsc")
with open(fma_src, "w") as f:
    f.write(R.FMA_SCALAR_FSC)
for backend, tgt in (("amd", "gfx1101"), ("amd", "gfx942"), ("nvidia", "sm_61"), ("nvidia", "sm_89")):
    R.test_fma_scalar(ficshc, backend, tgt, fma_src, work)
print("  ok: rounding-discriminating f32/f64 @fma passed on gfx1101, gfx942, sm_61, sm_89")
PY

# 4. Closed LeaRodata hole: string literal in @kernel fails cleanly with located compile error (exit 1)
# across AMD, SASS, and PTX (the backend gpu_ice default remains as a defensive compiler backstop).
cat > "$WORK/unhandled_op.fsc" << 'EOF'
@kernel(workgroup = [32, 1, 1])
fn bad_rodata(out: []global u64) {
    let p = "unhandled"
    if out.len > 0 { out[0] = p as u64 }
}
fn main() -> i64 { return 0 }
EOF
for tgt in amd:gfx1101 nvidia:sm_89 nvidia-ptx:sm_89; do
    set +e
    "$FICSHC" -O2 --gpu="$tgt" --gpu-emit-only --gpu-emit-dir="$WORK/bad_${tgt//:/_}" "$WORK/unhandled_op.fsc" 2>"$WORK/bad.err"
    RC=$?
    set -e
    if [ "$RC" -ne 1 ]; then
        echo "FAIL: expected exit 1 compile error for string literal on $tgt, got rc=$RC" >&2
        cat "$WORK/bad.err" >&2
        exit 1
    fi
    grep -q "string literals are not supported in GPU code" "$WORK/bad.err"
done
echo "  ok: string literal in @kernel fails cleanly with located compile error across AMD, SASS, and PTX"

gpu_summary
