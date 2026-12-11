#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G5 (found with Part E): the lgkmcnt(0) wait that instruction selection puts after an ordered LDS atomic load or
# store and at a subgroup barrier or memory fence is encoded in each generation's own s_waitcnt layout. gfx10 used the
# gfx11 immediate 0xFC07, which the gfx10 layout reads as vmcnt(55) expcnt(0) lgkmcnt(60): no wait at all for LDS, so
# an acquire LDS load did not order the loads after it; gfx9 used 0x007F, vmcnt(15) lgkmcnt(0) (a needless VMEM wait).
#
#   1. g5_lds_order (release/acquire LDS atomics, a subgroup barrier) and the K8 LDS-atomic and K17 SIMD cases compile
#      at -O0/-O2 for all 29 AMD targets. Decoding every s_waitcnt from its code word with the generation's layout
#      (independent of ficshc's listing text): no wait names a count ficshc never needs (vmcnt/lgkmcnt above 14 below
#      their maximum, or any expcnt: compute kernels export nothing).
#   2. In g5_lds_order, the first counter wait or memory access after the acquire LDS load is a wait for LDS results
#      (lgkmcnt(0), or s_wait_dscnt 0 on gfx12) that does not wait for VMEM: the global load after it is ordered.
#      Hazard waits (s_waitcnt_depctr, s_wait_alu) wait for no memory result and are skipped: on gfx1010-gfx1013 the
#      EXEC write right after the load needs depctr vm_vsrc(0) first (G6a, VMEM-to-scalar-write).
#   3. verify_amd_hsaco --listing passes every code object of g5_lds_order.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

cat > "$WORK/lds.fsc" << 'FSC'
@kernel(workgroup = [64, 1, 1])
fn g5_lds_order(out: []global u32, inp: []const global u32) {
    @shared var flag: [1]u32
    let lx = @local_id_x()
    if lx == 0u32 { @atomic_store(&flag[0], inp[0] & 7u32, release) }
    @barrier_workgroup()
    let f = @atomic_load(&flag[0], acquire)
    let g = inp[(lx + f) & 63u32]
    if (g & 1u32) == 0u32 { @barrier_subgroup() }
    out[lx] = g + f
}
fn main() -> i64 { return 0 }
FSC

ALL_AMD="gfx908 gfx90a gfx942 gfx950 gfx1010 gfx1011 gfx1012 gfx1013 gfx1030 gfx1031 gfx1032 gfx1033 gfx1034 gfx1035
gfx1036 gfx1100 gfx1101 gfx1102 gfx1103 gfx1150 gfx1151 gfx1152 gfx1153 gfx1200 gfx1201 gfx10-1-generic
gfx10-3-generic gfx11-generic gfx12-generic"
gpus="$(for t in $ALL_AMD; do printf 'amd:%s,' "$t"; done)"
SRCS="$WORK/lds.fsc $ROOT/tests/gpu/cases/K8_atomic64_shared_vk12.fsc $ROOT/tests/gpu/cases/K17_amd_simd_ops.fsc"
for o in O0 O2; do
    for s in $SRCS; do
        d="$WORK/$o/$(basename "$s" .fsc)"
        mkdir -p "$d"
        "$FICSHC" -$o -I "$ROOT" --gpu="${gpus%,}" --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$s" 2> "$d/err.txt" ||
            fail "-$o $(basename "$s"): does not compile for every AMD target: $(grep -v '^===\|^BB\|^    ' "$d/err.txt" | head -n 3)"
    done
done

python3 -I - "$WORK" << 'PY'
import os, re, sys
work = sys.argv[1]
HDR = re.compile(r"^=== GPU ASM: (\S+) \[amd (\S+)\]")
INST = re.compile(r"^\s+(\S+)(.*?)//\s*[0-9A-Fa-f]{6}:((?:\s+[0-9A-Fa-f]{8})+)\s*$")

def decode(t, imm):
    """(vmcnt, lgkmcnt, expcnt) of an s_waitcnt immediate and the maxima, in the generation's layout."""
    if t.startswith("gfx9"):
        return ((imm & 15) | ((imm >> 14) & 3) << 4, (imm >> 8) & 15, (imm >> 4) & 7), (63, 15, 7)
    if t.startswith("gfx10"):
        return ((imm & 15) | ((imm >> 14) & 3) << 4, (imm >> 8) & 63, (imm >> 4) & 7), (63, 63, 7)
    return ((imm >> 10) & 63, (imm >> 4) & 63, imm & 7), (63, 63, 7)

def listing(path):
    res, cur = {}, None
    for ln in open(path, errors="replace"):
        m = HDR.match(ln)
        if m:
            cur = res.setdefault((m.group(1), m.group(2)), [])
            continue
        if ln.startswith("=== "):
            cur = None
            continue
        m = INST.match(ln)
        if m and cur is not None:
            cur.append((m.group(1), m.group(2).strip(), [int(w, 16) for w in m.group(3).split()]))
    return res

errs, nwait, nacq = [], 0, 0
for o in ("O0", "O2"):
    for src in sorted(os.listdir(f"{work}/{o}")):
        for (k, t), insts in listing(f"{work}/{o}/{src}/err.txt").items():
            for mn, ops, w in insts:
                if mn != "s_waitcnt":
                    continue
                nwait += 1
                (vm, lg, ex), mx = decode(t, w[0] & 0xFFFF)
                if (14 < vm < mx[0]) or (14 < lg < mx[1]) or ex != mx[2]:
                    errs.append(f"-{o} {t} {k}: '{mn} {ops}' (0x{w[0] & 0xFFFF:04X}) decodes as vmcnt({vm}) "
                                f"lgkmcnt({lg}) expcnt({ex}) in the {t} layout")
            if k != "g5_lds_order":
                continue
            # the acquire load: the ds_read of flag after the workgroup barrier (the only LDS load in the kernel)
            loads = [i for i, (mn, _o, _w) in enumerate(insts) if mn.startswith(("ds_read", "ds_load"))]
            if len(loads) != 1:
                errs.append(f"-{o} {t}: expected one LDS load in g5_lds_order, found {len(loads)}")
                continue
            nacq += 1
            nxt = [x for x in insts[loads[0] + 1:] if x[0].startswith(("s_wait", "global_", "buffer_", "flat_", "scratch_"))
                   and x[0] not in ("s_waitcnt_depctr", "s_wait_alu")]
            mn, ops, w = nxt[0] if nxt else ("(none)", "", [0])
            if t.startswith("gfx12"):
                ok = mn == "s_wait_dscnt" and (w[0] & 0xFFFF) == 0
            else:
                (vm, lg, ex), mx = decode(t, w[0] & 0xFFFF)
                ok = mn == "s_waitcnt" and lg == 0 and vm == mx[0]
            if not ok:
                errs.append(f"-{o} {t}: the first counter wait or memory access after the acquire LDS load is '{mn} {ops}', "
                            f"not a wait for LDS alone")
if nacq != 2 * 29:
    errs.append(f"checked {nacq} acquire loads, expected {2 * 29}")
if errs:
    print("FAIL: " + "\n      ".join(errs[:8]) + (f"\n      ... {len(errs)} in all" if len(errs) > 8 else ""), file=sys.stderr)
    sys.exit(1)
print(f"  ok: {nwait} s_waitcnt in the generation's own layout; the acquire LDS load waits for LDS alone on all 29 targets (-O0/-O2)")
PY

if gpu_tool llvm "verify_amd_hsaco G5 LDS-order checks"; then
    for o in O0 O2; do
        for t in $ALL_AMD; do
            python3 -I "$ROOT/tools/verify_amd_hsaco.py" --listing "$WORK/$o/lds/err.txt" "$WORK/$o/lds/g5_lds_order.$t.hsaco" \
                > "$WORK/verify.txt" 2>&1 || fail "-$o $t: verify_amd_hsaco: $(tail -n 3 "$WORK/verify.txt")"
        done
    done
    echo "  ok: verify_amd_hsaco --listing passes every g5_lds_order code object"
fi

gpu_summary
echo "PASS: test_g5_amd_waitcnt_layout.sh (G5)"
