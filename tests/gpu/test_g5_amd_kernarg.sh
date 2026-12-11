#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G5 (K10 on AMD): slice and struct kernel parameters are read straight from the kernarg segment (s_load) instead of
# being copied into a private slot first. Before, every aggregate parameter cost a scratch copy in the prologue and a
# scratch load per use (SAXPY with two slices: scratch=32, 4 scratch_store + 4 scratch_load, about 25% slower than
# the same kernel with pointers on gfx1101).
#
#   1. g5_saxpy/g5_sargs/g5_pargs/g5_mixed/g5_loop (tests/gpu/g5_kernarg_lib.py) compile at -O0/-O2 for all 29 AMD
#      targets with no scratch: kernel descriptor private_segment_fixed_size 0, metadata .private_segment_fixed_size
#      0, ENABLE_PRIVATE_SEGMENT (rsrc2 bit 0) clear, and no scratch_/buffer_ instruction in the listing.
#   2. Exact in the simulator on gfx908/90a/942/950/1030/1101/1200 (-O0/-O2), g5_copy (a struct parameter copied
#      into a local: keeps its private copy) included; with y (g5_saxpy) or s.dst (g5_sargs) one element short, lane
#      63 traps with kind 1, the line of the store, gid 63, idx 63 and len 63 (the length comes from the kernarg
#      segment now). verify_amd_hsaco (with --listing) passes every code object.
#   3. Live on gfx1101 via ROCr (-O0/-O2): every kernel's results exact, and the short-y launch aborts with
#      "kind=1 line=<store> gid=(63,0,0) lid=63 idx=63 len=63".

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
import g5_kernarg_lib as L
for host, name in (("none", "g5"), ("live", "g5_live"), ("trap", "g5_trap")):
    open(f"{sys.argv[2]}/{name}.fsc", "w").write(L.program(host))
src = L.program("trap")
open(f"{sys.argv[2]}/trap_line", "w").write(f"{L.marker_line(src, 'G5_LINE_SAXPY')}\n")
PY

SIM_TARGETS="gfx908 gfx90a gfx942 gfx950 gfx1030 gfx1101 gfx1200"
ALL_AMD="gfx908 gfx90a gfx942 gfx950 gfx1010 gfx1011 gfx1012 gfx1013 gfx1030 gfx1031 gfx1032 gfx1033 gfx1034 gfx1035
gfx1036 gfx1100 gfx1101 gfx1102 gfx1103 gfx1150 gfx1151 gfx1152 gfx1153 gfx1200 gfx1201 gfx10-1-generic
gfx10-3-generic gfx11-generic gfx12-generic"
POSITIVE="g5_saxpy g5_sargs g5_pargs g5_mixed g5_loop"
gpus="$(for t in $ALL_AMD; do printf 'amd:%s,' "$t"; done)"

# 1. no scratch on any target
for o in O0 O2; do
    d="$WORK/all$o"
    mkdir -p "$d"
    "$FICSHC" -$o -I "$ROOT" --gpu="${gpus%,}" --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$WORK/g5.fsc" \
        2> "$d/err.txt" || fail "g5.fsc did not compile for every AMD target (-$o): $(grep -v '^===\|^BB\|^    ' "$d/err.txt" | head -n 3)"
    for t in $ALL_AMD; do
        for k in $POSITIVE; do
            s="$d/$k.amd-$t.s"
            [ -f "$s" ] || fail "-$o $t: no listing of $k"
            if grep -qE '^\s+(scratch|buffer)_' "$s"; then
                fail "-$o $t $k: private memory access in the listing: $(grep -E '^\s+(scratch|buffer)_' "$s" | head -n 2 | tr -s ' ')"
            fi
        done
    done
done
python3 -I - "$ROOT/tests/gpu" "$WORK" "$ALL_AMD" "$POSITIVE" << 'PY'
import sys
sys.path.insert(0, sys.argv[1])
import g5_kernarg_lib as L
work, targets, positive = sys.argv[2], sys.argv[3].split(), sys.argv[4].split()
bad = []
for o in ("O0", "O2"):
    for t in targets:
        facts = L.scratch_facts(open(f"{work}/all{o}/g5_saxpy.{t}.hsaco", "rb").read())
        for k in positive:
            if facts[k] != (0, 0, 0):
                bad.append(f"-{o} {t} {k}: KD private_segment_fixed_size={facts[k][0]}, metadata "
                           f".private_segment_fixed_size={facts[k][1]}, ENABLE_PRIVATE_SEGMENT={facts[k][2]}")
if bad:
    print("FAIL: aggregate parameters still use scratch:\n      " + "\n      ".join(bad[:8]), file=sys.stderr)
    sys.exit(1)
PY
echo "  ok: $POSITIVE compile at -O0/-O2 for all 29 AMD targets with no scratch (KD 0, metadata 0, rsrc2 bit 0 clear, no scratch_/buffer_ instruction)"

if gpu_tool llvm "simulator / verify_amd_hsaco G5 checks"; then
    # 2. simulator: results and traps
    python3 -I - "$ROOT/tools" "$ROOT/tests/gpu" "$WORK" "$SIM_TARGETS" << 'PY'
import sys
tools, lib, work = sys.argv[1:4]
targets = sys.argv[4].split()
sys.path.insert(0, tools)
sys.path.insert(0, lib)
import g5_kernarg_lib as L
import run_gpu_isa_sim as R
import sim_amd_hsaco as S

src = L.program()
errs = []
for o in ("O0", "O2"):
    for t in targets:
        h = f"{work}/all{o}/g5_saxpy.{t}.hsaco"
        tag = f"-{o} {t}"
        for k in L.ALL_KERNELS:
            res, trap = L.sim_run(S, R, h, k)
            if trap[0] != 0:
                errs.append(f"{tag} {k}: unexpected trap {trap}")
                continue
            try:
                L.check({k: res}, tag)
            except AssertionError as e:
                errs.append(str(e))
        for k, kw, marker in (("g5_saxpy", {"y_len": L.N - 1}, "G5_LINE_SAXPY"),
                              ("g5_sargs", {"dst_len": L.N - 1}, "G5_LINE_SARGS")):
            _res, trap = L.sim_run(S, R, h, k, **kw)
            want = (1, L.marker_line(src, marker), L.N - 1, L.N - 1, L.N - 1)
            got = (trap[1], trap[3], trap[4], trap[8], trap[9])
            if trap[0] == 0 or got != want:
                errs.append(f"{tag} {k} short slice: trap {trap}; expected kind/line/gid/idx/len {want}")
if errs:
    print("FAIL: " + "\n      ".join(errs[:8]), file=sys.stderr)
    sys.exit(1)
print(f"  ok: every kernel exact in the simulator on {' '.join(targets)} (-O0/-O2); a short y / s.dst traps with "
      f"kind 1, the store's line, gid 63, idx 63, len 63")
PY
    for o in O0 O2; do
        for t in $ALL_AMD; do
            python3 -I "$ROOT/tools/verify_amd_hsaco.py" --listing "$WORK/all$o/err.txt" "$WORK/all$o/g5_saxpy.$t.hsaco" \
                > "$WORK/verify.txt" 2>&1 || fail "-$o $t: verify_amd_hsaco: $(tail -n 3 "$WORK/verify.txt")"
        done
    done
    echo "  ok: verify_amd_hsaco --listing passes every code object (29 targets, -O0/-O2)"
fi

# 3. live gfx1101 via ROCr
if gpu_has amd "G5 live AMD kernarg parameters"; then
    line="$(cat "$WORK/trap_line")"
    for o in O0 O2; do
        "$FICSHC" -$o -I "$ROOT" --gpu=amd:gfx1101 "$WORK/g5_live.fsc" -o "$WORK/g5_live_$o" || fail "build g5_live -$o"
        "$FICSHC" -$o -I "$ROOT" --gpu=amd:gfx1101 "$WORK/g5_trap.fsc" -o "$WORK/g5_trap_$o" || fail "build g5_trap -$o"
        set +e
        FICSH_GPU_BACKEND=amd timeout 60 "$WORK/g5_live_$o" > "$WORK/live_$o.out" 2> "$WORK/live_$o.err"
        rc=$?
        set -e
        [ "$rc" = 0 ] || fail "g5_live -$o on amd exited $rc: $(head -c 400 "$WORK/live_$o.err")"
        python3 -I - "$ROOT/tests/gpu" "$WORK/live_$o.out" "$o" << 'PY' || fail "g5_live -$o: wrong results on gfx1101"
import sys
sys.path.insert(0, sys.argv[1])
import g5_kernarg_lib as L
try:
    L.check(L.parse_live_output(open(sys.argv[2], "rb").read()), f"-{sys.argv[3]} live gfx1101")
except AssertionError as e:
    print(f"FAIL: {e}", file=sys.stderr)
    sys.exit(1)
PY
        set +e
        FICSH_GPU_BACKEND=amd timeout 60 "$WORK/g5_trap_$o" > "$WORK/trap_$o.out" 2> "$WORK/trap_$o.err"
        rc=$?
        set -e
        [ "$rc" = 134 ] || fail "g5_trap -$o on amd: expected the trap exit 134, got $rc: $(head -c 400 "$WORK/trap_$o.err")"
        want="kind=1 line=$line gid=(63,0,0) lid=63 idx=63 len=63"
        grep -qF "$want" "$WORK/trap_$o.err" || fail "g5_trap -$o on amd: no '$want' in: $(head -c 400 "$WORK/trap_$o.err")"
    done
    echo "  ok: live gfx1101 (ROCr): every kernel exact (-O0/-O2); the short-y launch traps with kind=1 line=$line idx=63 len=63"
fi

gpu_summary
echo "PASS: test_g5_amd_kernarg.sh (G5)"
