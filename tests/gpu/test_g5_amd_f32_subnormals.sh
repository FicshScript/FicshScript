#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G5 Part B: every AMD kernel keeps f16, f32 and f64 subnormals (kernel descriptor FLOAT_DENORM_MODE_32 =
# FLOAT_DENORM_MODE_16_64 = 3), on every generation and also with --fast-math, as NVIDIA and the hosts do. Before,
# gfx9 and gfx12 kernels flushed f32 subnormals (mode 0) and --fast-math flushed f16/f32/f64 everywhere, so f32
# arithmetic on subnormals (and the f32 division and square root sequences, which need subnormal intermediates) gave
# zeros there.
#
#   1. g5_sub32 (tests/gpu/g5_subnormal_lib.py) compiles at -O0, -O2 and -O2 --fast-math for all 29 AMD targets: every
#      kernel descriptor has FLOAT_DENORM_MODE_32 = FLOAT_DENORM_MODE_16_64 = 3, and the f32 @sqrt is the
#      v_sqrt_f32 form (no v_rsq_f32, the form for kernels that flush).
#   2. Exact in the simulator (which applies the kernel descriptor's float mode) on gfx908/90a/942/950/1030/1101/1200
#      for every configuration: sums, differences, products, quotients and square roots of subnormals, results that
#      are subnormal, f32 <-> f64 conversions and compares. verify_amd_hsaco (its check 8 is the float mode) passes
#      every code object.
#   3. Live on gfx1101 via ROCr: exact for every configuration.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

python3 -I - "$ROOT/tests/gpu" "$WORK" << 'PY'
import sys
sys.path.insert(0, sys.argv[1])
import g5_subnormal_lib as L
open(f"{sys.argv[2]}/sub.fsc", "w").write(L.program())
open(f"{sys.argv[2]}/sub_live.fsc", "w").write(L.program(live=True))
open(f"{sys.argv[2]}/sub.in", "wb").write(L.live_input())
PY

SIM_TARGETS="gfx908 gfx90a gfx942 gfx950 gfx1030 gfx1101 gfx1200"
ALL_AMD="gfx908 gfx90a gfx942 gfx950 gfx1010 gfx1011 gfx1012 gfx1013 gfx1030 gfx1031 gfx1032 gfx1033 gfx1034 gfx1035
gfx1036 gfx1100 gfx1101 gfx1102 gfx1103 gfx1150 gfx1151 gfx1152 gfx1153 gfx1200 gfx1201 gfx10-1-generic
gfx10-3-generic gfx11-generic gfx12-generic"
CFGS="O0 O2 O2f"
gpus="$(for t in $ALL_AMD; do printf 'amd:%s,' "$t"; done)"
cfg_flags() { case "$1" in O2f) echo "-O2 --fast-math" ;; *) echo "-$1" ;; esac; }

# 1. kernel descriptors and the square root form
for c in $CFGS; do
    d="$WORK/$c"
    mkdir -p "$d"
    # shellcheck disable=SC2046
    "$FICSHC" $(cfg_flags "$c") -I "$ROOT" --gpu="${gpus%,}" --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" \
        "$WORK/sub.fsc" 2> "$d/err.txt" || fail "sub.fsc did not compile for every AMD target ($c): $(head -n 3 "$d/err.txt")"
    for t in $ALL_AMD; do
        s="$d/g5_sub32.amd-$t.s"
        [ -f "$s" ] || fail "$c $t: no listing of g5_sub32"
        grep -q 'v_sqrt_f32' "$s" || fail "$c $t: no v_sqrt_f32 in the listing"
        ! grep -q 'v_rsq_f32' "$s" || fail "$c $t: v_rsq_f32 (the square root form for kernels that flush f32 subnormals)"
    done
done
python3 -I - "$ROOT/tests/gpu" "$WORK" "$ALL_AMD" "$CFGS" << 'PY'
import sys
sys.path.insert(0, sys.argv[1])
import g5_kernarg_lib as K
work, targets, cfgs = sys.argv[2], sys.argv[3].split(), sys.argv[4].split()
bad = []
for c in cfgs:
    for t in targets:
        for k, (_priv, _karg, rsrc1, _rsrc2) in K.kernel_descriptors(open(f"{work}/{c}/g5_sub32.{t}.hsaco", "rb").read()).items():
            m32, m16_64 = (rsrc1 >> 16) & 3, (rsrc1 >> 18) & 3
            if (m32, m16_64) != (3, 3):
                bad.append(f"{c} {t} {k}: FLOAT_DENORM_MODE_32={m32} FLOAT_DENORM_MODE_16_64={m16_64}")
if bad:
    print("FAIL: kernels that flush subnormals:\n      " + "\n      ".join(bad[:8]), file=sys.stderr)
    sys.exit(1)
PY
echo "  ok: g5_sub32 at -O0/-O2/-O2 --fast-math on all 29 AMD targets: FLOAT_DENORM_MODE_32 = FLOAT_DENORM_MODE_16_64 = 3, f32 sqrt via v_sqrt_f32"

if gpu_tool llvm "simulator / verify_amd_hsaco G5 subnormal checks"; then
    # 2. simulator + verifier
    python3 -I - "$ROOT/tools" "$ROOT/tests/gpu" "$WORK" "$SIM_TARGETS" "$CFGS" << 'PY'
import sys
tools, lib, work = sys.argv[1:4]
targets, cfgs = sys.argv[4].split(), sys.argv[5].split()
sys.path.insert(0, tools)
sys.path.insert(0, lib)
import g5_subnormal_lib as L
import run_gpu_isa_sim as R
import sim_amd_hsaco as S

errs = []
for c in cfgs:
    for t in targets:
        try:
            res, flags = L.sim_run(S, R, f"{work}/{c}/g5_sub32.{t}.hsaco")
            L.check(res, flags, f"{c} {t}")
        except AssertionError as e:
            errs.append(str(e))
if errs:
    print("FAIL: " + "\n      ".join(errs[:6]), file=sys.stderr)
    sys.exit(1)
print(f"  ok: g5_sub32 exact in the simulator on {' '.join(targets)} (-O0, -O2, -O2 --fast-math)")
PY
    for c in $CFGS; do
        for t in $ALL_AMD; do
            python3 -I "$ROOT/tools/verify_amd_hsaco.py" --listing "$WORK/$c/err.txt" "$WORK/$c/g5_sub32.$t.hsaco" \
                > "$WORK/verify.txt" 2>&1 || fail "$c $t: verify_amd_hsaco: $(tail -n 3 "$WORK/verify.txt")"
        done
    done
    echo "  ok: verify_amd_hsaco --listing (float mode check included) passes every code object"
fi

# 3. live gfx1101 via ROCr
if gpu_has amd "G5 live AMD f32 subnormals"; then
    for c in $CFGS; do
        # shellcheck disable=SC2046
        "$FICSHC" $(cfg_flags "$c") -I "$ROOT" --gpu=amd:gfx1101 "$WORK/sub_live.fsc" -o "$WORK/live_$c" || fail "build live_$c"
        set +e
        FICSH_GPU_BACKEND=amd timeout 60 "$WORK/live_$c" < "$WORK/sub.in" > "$WORK/live_$c.out" 2> "$WORK/live_$c.err"
        rc=$?
        set -e
        [ "$rc" = 0 ] || fail "live_$c on amd exited $rc: $(head -c 400 "$WORK/live_$c.err")"
        python3 -I - "$ROOT/tests/gpu" "$WORK/live_$c.out" "$c" << 'PY' || fail "live_$c: wrong results on gfx1101"
import sys
sys.path.insert(0, sys.argv[1])
import g5_subnormal_lib as L
try:
    L.check(*L.parse_live_output(open(sys.argv[2], "rb").read()), f"{sys.argv[3]} live gfx1101")
except AssertionError as e:
    print(f"FAIL: {e}", file=sys.stderr)
    sys.exit(1)
PY
    done
    echo "  ok: live gfx1101 (ROCr): g5_sub32 exact (-O0, -O2, -O2 --fast-math)"
fi

gpu_summary
echo "PASS: test_g5_amd_f32_subnormals.sh (G5 Part B)"
