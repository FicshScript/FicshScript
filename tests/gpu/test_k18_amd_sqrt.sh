#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# K18 on AMD: @sqrt, f32x4.sqrt and f64x2.sqrt are correctly rounded. Before, they were one v_sqrt_f64 / v_sqrt_f32,
# which the hardware computes to 2^29 ulp (f64; up to 2.4e-8 relative error measured on gfx1101) and 1 ulp (f32;
# subnormal inputs read as zero). Now they are LLVM's expansion (lowerFSQRTF64 / lowerFSQRTF32 without afn): scaling,
# v_rsq, Goldschmidt and Newton steps with fma, and a class fixup; f32 uses v_sqrt_f32 plus a neighbour test where
# the kernel keeps f32 subnormals (gfx10/gfx11) and the v_rsq_f32 form where it flushes them (gfx9/gfx12,
# --fast-math).
#
#   1. k_s64/k_s32/k_v64/k_v32 from tests/gpu/k18_sqrt_lib.py compile at -O0/-O2 for every AMD target; no listing
#      contains a bare v_sqrt_f64, the f64 kernels use v_rsq_f64/v_ldexp_f64/v_cmp_class_f64, the f32 ones v_sqrt_f32
#      (gfx10/gfx11) or v_rsq_f32 (gfx9/gfx12) and v_cmp_class_f32.
#   2. Bit-exact in the simulator (its default "hw" model returns v_sqrt/v_rsq results with the hardware's documented
#      error, so an uncorrected square root fails) against the correctly rounded Python reference, on
#      gfx908/90a/942/950/1030/1101/1200: at -O2 the scalar kernels get the edge set and 1e5 pseudo-random values of
#      each format over the whole exponent range, the vector kernels the edge set and 2e4 random values; at -O0 every
#      kernel gets the edge set and 1e4 random values.
#   3. verify_amd_hsaco passes every code object; the --debug-gpu=asm listing matches llvm-objdump.
#   4. Live on gfx1101 via ROCr: every value of every kernel bit-exact (-O0/-O2), and with --fast-math (f32 and f64
#      subnormals flushed by the kernel's float mode) equal to the square root of the flushed input.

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
import k18_sqrt_lib as L
open(f"{sys.argv[2]}/k18.fsc", "w").write(L.program())
x64, x32 = L.inputs(64), L.inputs(32)
open(f"{sys.argv[2]}/k18.in", "wb").write(L.live_input(x64, x32))
open(f"{sys.argv[2]}/k18.n", "w").write(f"{len(x64)} {len(x32)}\n")
PY

SIM_TARGETS="gfx908 gfx90a gfx942 gfx950 gfx1030 gfx1101 gfx1200"
ALL_AMD="gfx908 gfx90a gfx942 gfx950 gfx1010 gfx1011 gfx1012 gfx1013 gfx1030 gfx1031 gfx1032 gfx1033 gfx1034 gfx1035
gfx1036 gfx1100 gfx1101 gfx1102 gfx1103 gfx1150 gfx1151 gfx1152 gfx1153 gfx1200 gfx1201 gfx10-1-generic
gfx10-3-generic gfx11-generic gfx12-generic"
gpus="$(for t in $ALL_AMD; do printf 'amd:%s,' "$t"; done)"

# 1. compile, and the instructions each listing must (not) contain
for o in O0 O2; do
    for t in $SIM_TARGETS; do
        d="$WORK/$o/$t"
        mkdir -p "$d"
        "$FICSHC" -$o -I "$ROOT" --gpu=amd:$t --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$WORK/k18.fsc" \
            2> "$d/err.txt" || fail "k18.fsc did not compile (-$o, $t): $(grep -v '^===\|^BB\|^    ' "$d/err.txt" | head -n 3)"
    done
    d="$WORK/all$o"
    mkdir -p "$d"
    "$FICSHC" -$o -I "$ROOT" --gpu="${gpus%,}" --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$WORK/k18.fsc" \
        2> "$d/err.txt" || fail "k18.fsc did not compile for every AMD target (-$o): $(head -n 3 "$d/err.txt")"
    for t in $ALL_AMD; do
        case "$t" in gfx9*|gfx12*) f32op=v_rsq_f32 ;; *) f32op=v_sqrt_f32 ;; esac
        for k in k_s64 k_v64 k_s32 k_v32; do
            s="$d/$k.amd-$t.s"
            [ -f "$s" ] || fail "-$o $t: no listing $k"
            ! grep -q 'v_sqrt_f64' "$s" || fail "-$o $t $k: bare v_sqrt_f64 (2^29 ulp)"
            case "$k" in
                *64) want="v_rsq_f64 v_ldexp_f64 v_fma_f64 v_cmp_class_f64" ;;
                *32) want="$f32op v_fma_f32 v_cmp_class_f32" ;;
            esac
            for m in $want; do
                grep -q "$m" "$s" || fail "-$o $t $k: no $m in the listing"
            done
        done
    done
done
echo "  ok: k_s64/k_v64/k_s32/k_v32 compile at -O0/-O2 for all 29 AMD targets with the corrected square root (no bare v_sqrt_f64)"

if gpu_tool llvm "simulator / verify_amd_hsaco / llvm-objdump K18 checks"; then
    # 2. bit-exact in the simulator
    python3 -I - "$ROOT/tools" "$ROOT/tests/gpu" "$WORK" "$SIM_TARGETS" << 'PY'
import functools, multiprocessing, os, sys
tools, lib, work = sys.argv[1:4]
targets = sys.argv[4].split()
sys.path.insert(0, tools)
sys.path.insert(0, lib)
import k18_sqrt_lib as L

CHUNK = 64 * 4 * 32


@functools.lru_cache(maxsize=None)
def values(bits, n_rand):
    return L.inputs(bits, n_rand)


def job(a):
    o, t, k, lo, hi, n_rand = a
    import run_gpu_isa_sim as R
    import sim_amd_hsaco as S
    bits, _per = L.KERNELS[k]
    xs = values(bits, n_rand)[lo:hi]
    rs = L.sim_run(S, R, os.path.join(work, o, t, "k_s64.hsaco"), k, xs)
    try:
        L.check(bits, xs, rs, f"-{o} {t} {k}")
    except AssertionError as e:
        return str(e)
    return None


jobs = []
for o in ("O0", "O2"):
    for t in targets:
        for k in ("k_s64", "k_s32", "k_v64", "k_v32"):
            bits = L.KERNELS[k][0]
            n_rand = 10_000 if o == "O0" else (L.RAND_N if k in ("k_s64", "k_s32") else 20_000)
            n = len(values(bits, n_rand))
            jobs += [(o, t, k, lo, min(lo + CHUNK, n), n_rand) for lo in range(0, n, CHUNK)]
workers = max(1, min(8, len(os.sched_getaffinity(0))))
with multiprocessing.get_context("fork").Pool(workers) as pool:
    errs = [e for e in pool.imap_unordered(job, jobs) if e]
if errs:
    print("FAIL: " + "\n      ".join(sorted(errs)[:8]), file=sys.stderr)
    sys.exit(1)
print(f"  ok: k_s64/k_s32/k_v64/k_v32 bit-exact in the simulator (hw square-root model) on {' '.join(targets)} "
      f"(-O0/-O2; -O2 scalar: edge set + {L.RAND_N} random values of each format)")
PY
    # 3. verifier + llvm-objdump
    for o in O0 O2; do
        for t in $SIM_TARGETS; do
            python3 -I "$ROOT/tools/verify_amd_hsaco.py" --mcpu "$t" "$WORK/$o/$t/k_s64.hsaco" > /dev/null || fail "-$o $t: verify_amd_hsaco"
            python3 -I "$ROOT/tests/tools/gpu_asm_xcheck.py" amd --objdump "$LLVM_OBJDUMP" --listing "$WORK/$o/$t/err.txt" \
                "$WORK/$o/$t/k_s64.hsaco" > "$WORK/$o/$t/xcheck.txt" ||
                fail "-$o $t: listing differs from llvm-objdump: $(tail -n 3 "$WORK/$o/$t/xcheck.txt")"
        done
        for t in $ALL_AMD; do
            python3 -I "$ROOT/tools/verify_amd_hsaco.py" "$WORK/all$o/k_s64.$t.hsaco" > /dev/null || fail "-$o $t: verify_amd_hsaco (all targets)"
        done
    done
    echo "  ok: verify_amd_hsaco passes every code object; --debug-gpu=asm matches llvm-objdump"
fi

# 4. live gfx1101 via ROCr
if gpu_has amd "K18 live AMD square root"; then
    read -r N64 N32 < "$WORK/k18.n"
    for cfg in O0 O2 O2-fast; do
        flags="-${cfg%%-*}"
        ftz=0
        [ "$cfg" = O2-fast ] && { flags="$flags --fast-math"; ftz=1; }
        # shellcheck disable=SC2086
        "$FICSHC" $flags -I "$ROOT" --gpu=amd:gfx1101 "$WORK/k18.fsc" -o "$WORK/k18_live_$cfg" || fail "build k18_live_$cfg"
        set +e
        FICSH_GPU_BACKEND=amd timeout 60 "$WORK/k18_live_$cfg" < "$WORK/k18.in" > "$WORK/k18_live_$cfg.out" 2> "$WORK/k18_live_$cfg.err"
        rc=$?
        set -e
        [ "$rc" = 0 ] || fail "k18_live_$cfg on amd exited $rc: $(head -c 400 "$WORK/k18_live_$cfg.err")"
        python3 -I - "$ROOT/tests/gpu" "$WORK/k18_live_$cfg.out" "$cfg" "$N64" "$N32" "$ftz" << 'PY' || fail "k18_live_$cfg: wrong results on gfx1101"
import sys
sys.path.insert(0, sys.argv[1])
import k18_sqrt_lib as L
cfg, n64, n32, ftz = sys.argv[3], int(sys.argv[4]), int(sys.argv[5]), sys.argv[6] == "1"
try:
    res = L.parse_live_output(open(sys.argv[2], "rb").read(), n64, n32)
    L.check_all(L.inputs(64), L.inputs(32), res, f"{cfg} live gfx1101", ftz)
except AssertionError as e:
    print(f"FAIL: {e}", file=sys.stderr)
    sys.exit(1)
PY
    done
    echo "  ok: live gfx1101 (ROCr): every k_s64/k_v64/k_s32/k_v32 result bit-exact (-O0/-O2; --fast-math: sqrt of the flushed input)"
fi

gpu_summary
echo "PASS: test_k18_amd_sqrt.sh (K18)"
