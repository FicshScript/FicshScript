#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G4: verify_amd_hsaco --listing compares a code object with the ficshc --debug-gpu=asm listing it was built from.
# The code object alone cannot show a register-file slip: before G3, a uniform `u32x4.splat(n)[2]` was listed as
# `v_mov_b32_e32 s7, v10` but encoded as `v_mov_b32_e32 v7, v10` (an SGPR number in the VGPR destination field),
# which every check on the code object accepted. The wave64 carry / scale-flag destination of VOP3b instructions is
# now listed as the SGPR pair the hardware writes (`v_div_scale_f32 v30, s[12:13], ...`; before, `s12`).
#
#   1. The G3 kernel and K17_amd_simd_ops compile with --debug-gpu=asm at -O0/-O2 for gfx9, gfx10, gfx11 and gfx12
#      targets (wave64 and wave32); verify_amd_hsaco --listing passes every code object.
#   2. It rejects the G3 bug, reproduced by encoding the kernel's `v_readfirstlane_b32 sN, v10` as v_mov_b32 and
#      listing it as `v_mov_b32_e32 sN, v10` (the pre-G3 code object and listing), and the sibling slips: a listing
#      that names other registers than the encoding, a VALU SGPR-destination form listed with a VGPR destination, a
#      listed instruction whose words differ from the code object, and a code-object instruction the listing omits.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

cat > "$WORK/g3.fsc" << 'FSC'
// The G3 shape: a uniform lane read of a splat goes through v_readfirstlane_b32 into an SGPR
@kernel(workgroup = [64, 1, 1])
fn k(out: []global u32, n: u32) {
    let i = @global_id_x()
    let v = u32x4.splat(n)
    out[i] = v[2] + i
}
fn main() -> i64 { return 0 }
FSC

TARGETS="gfx908 gfx942 gfx1030 gfx1101 gfx1200 gfx11-generic"
for o in O0 O2; do
    for t in $TARGETS; do
        for s in g3 simd; do
            d="$WORK/$o/$t/$s"
            mkdir -p "$d"
            src="$WORK/g3.fsc"
            [ "$s" = simd ] && src="$ROOT/tests/gpu/cases/K17_amd_simd_ops.fsc"
            "$FICSHC" -$o --gpu=amd:$t --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$src" 2> "$d/err.txt" ||
                fail "-$o $t: $s does not compile: $(tail -n 3 "$d/err.txt")"
        done
    done
done
grep -q "v_div_scale_f32 v[0-9]*, s\[[0-9]*:[0-9]*\]," "$WORK/O2/gfx908/simd/err.txt" ||
    fail "the gfx908 listing does not name the SGPR pair v_div_scale_f32 writes"
grep -q "v_div_scale_f32 v[0-9]*, s[0-9]*," "$WORK/O2/gfx1101/simd/err.txt" ||
    fail "the gfx1101 (wave32) listing does not name the single SGPR v_div_scale_f32 writes"
echo "  ok: the G3 kernel and K17_amd_simd_ops compile for $TARGETS (-O0/-O2); wave64 VOP3b carries are listed as pairs"

if gpu_tool llvm "verify_amd_hsaco --listing"; then
    n=0
    for o in O0 O2; do
        for t in $TARGETS; do
            for s in g3 simd; do
                d="$WORK/$o/$t/$s"
                for h in "$d"/*.hsaco; do
                    python3 -I "$ROOT/tools/verify_amd_hsaco.py" --listing "$d/err.txt" "$h" > "$d/verify.txt" 2>&1 ||
                        fail "-$o $t: verify_amd_hsaco --listing $(basename "$h"): $(head -n 5 "$d/verify.txt")"
                    grep -q "listing=verified" "$d/verify.txt" || fail "-$o $t: $(basename "$h"): the listing was not compared"
                    n=$((n + 1))
                done
            done
        done
    done
    echo "  ok: verify_amd_hsaco --listing passes all $n code objects"

    # Mutate a code object and its listing the ways a register-file or listing slip would; each must be rejected
    python3 -I - "$WORK" "$TARGETS" << 'PY'
import os, re, struct, sys
work, targets = sys.argv[1], sys.argv[2].split()
RFL = re.compile(r"^(\s+)v_readfirstlane_b32 s(\d+), v(\d+)(\s+//\s*([0-9A-F]{6}):\s+)([0-9A-F]{8})\s*$")


def kernel_file_off(blob, name):
    """File offset of kernel `name` in an ELF64 code object (from its symbol table and section)."""
    shoff, = struct.unpack_from("<Q", blob, 0x28)
    shentsize, shnum = struct.unpack_from("<HH", blob, 0x3A)
    secs = [struct.unpack_from("<IIQQQQIIQQ", blob, shoff + i * shentsize) for i in range(shnum)]
    for sh in secs:
        if sh[1] not in (2, 11):  # SHT_SYMTAB, SHT_DYNSYM
            continue
        strtab = secs[sh[6]]
        for j in range(sh[5] // sh[9]):
            st_name, st_info, _o, st_shndx, st_value, _sz = struct.unpack_from("<IBBHQQ", blob, sh[4] + j * sh[9])
            end = blob.index(b"\0", strtab[4] + st_name)
            if blob[strtab[4] + st_name:end] == name.encode() and (st_info & 0xF) == 2:  # STT_FUNC
                tsec = secs[st_shndx]
                return tsec[4] + (st_value - tsec[3])
    sys.exit(f"kernel {name} not in the symbol table")


for o in ("O0", "O2"):
    for t in targets:
        d = os.path.join(work, o, t, "g3")
        lines = open(os.path.join(d, "err.txt")).read().splitlines()
        hits = [i for i, ln in enumerate(lines) if RFL.match(ln)]
        if len(hits) != 1:
            sys.exit(f"-{o} {t}: expected one v_readfirstlane_b32 in the G3 listing, found {len(hits)}")
        li = hits[0]
        m = RFL.match(lines[li])
        ind, sreg, vreg, mid = m.group(1), m.group(2), m.group(3), m.group(4)
        off, word = int(m.group(5), 16), int(m.group(6), 16)
        blob = open(os.path.join(d, "k.hsaco"), "rb").read()
        at = kernel_file_off(blob, "k") + off
        if struct.unpack_from("<I", blob, at)[0] != word:
            sys.exit(f"-{o} {t}: the listed word {word:08X} is not at +0x{off:x} in k.hsaco")
        # VOP1 opcode field [16:9]: v_readfirstlane_b32 = 2, v_mov_b32 = 1 on gfx9..gfx12
        mov = (word & ~(0xFF << 9)) | (1 << 9)
        mov_blob = blob[:at] + struct.pack("<I", mov) + blob[at + 4:]
        cases = {
            # the pre-G3 code object and listing: the SGPR destination lands in the VGPR field
            "g3": (mov_blob, f"{ind}v_mov_b32_e32 s{sreg}, v{vreg}{mid}{mov:08X}", "VALU writes an SGPR"),
            "reg": (blob, f"{ind}v_readfirstlane_b32 s{int(sreg) + 1}, v{vreg}{mid}{word:08X}",
                    "the code object encodes other registers than the listing names"),
            "file": (blob, f"{ind}v_readfirstlane_b32 v{sreg}, v{vreg}{mid}{word:08X}",
                     "VALU with an SGPR-destination field writes a VGPR"),
            "words": (mov_blob, lines[li], "is not in the code object"),
            "drop": (blob, None, "is not in the listing"),
        }
        for name, (b, new_line, want) in cases.items():
            cd = os.path.join(d, "mut_" + name)
            os.makedirs(cd)
            open(os.path.join(cd, "k.hsaco"), "wb").write(b)
            out = lines[:li] + ([new_line] if new_line is not None else []) + lines[li + 1:]
            open(os.path.join(cd, "err.txt"), "w").write("\n".join(out) + "\n")
            open(os.path.join(cd, "want"), "w").write(want)
PY
    for o in O0 O2; do
        for t in $TARGETS; do
            for cd in "$WORK/$o/$t/g3"/mut_*; do
                set +e
                python3 -I "$ROOT/tools/verify_amd_hsaco.py" --listing "$cd/err.txt" "$cd/k.hsaco" > "$cd/verify.txt" 2>&1
                rc=$?
                set -e
                [ "$rc" != 0 ] && grep -qF "$(cat "$cd/want")" "$cd/verify.txt" ||
                    fail "-$o $t: verify_amd_hsaco --listing accepted mutation ${cd##*/mut_} (rc=$rc): $(head -n 4 "$cd/verify.txt")"
            done
        done
    done
    v="$WORK/O2/gfx1101/g3/mut_g3/verify.txt"
    grep -q "listed 'v_mov_b32_e32 s[0-9]*, v10', encoded 'v_mov_b32_e32 v[0-9]*, v10'" "$v" ||
        fail "the G3 rejection does not name the listed and encoded instruction: $(head -n 4 "$v")"
    echo "  ok: verify_amd_hsaco --listing rejects the G3 v_mov_b32 SGPR destination and every sibling slip (-O0/-O2, $TARGETS)"
fi

gpu_summary
echo "PASS: test_g4_verify_listing.sh (G4)"
