#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G1d: the GFX9 store-data hazard. A global or scratch store or atomic whose data operand is wider than 64 bits
# still reads that data after it issues, so a VALU that writes any of those VGPRs needs 1 wait state after it on
# gfx908/gfx90a and 2 on gfx942/gfx950 (LLVM's GCNHazardRecognizer emits s_nop 0 / s_nop 1); gfx10+ has no such
# hazard. Before, ficshc inserted nothing: cas2 (global_atomic_cmpswap_x2 in a loop) wrote its data VGPRs on the next
# instruction at -O1 on every gfx9 target and at -O2 on gfx942/gfx950. 16-byte private values are now stored with
# one scratch_store_b128 (dwordx4 on gfx9/gfx10) instead of two 8-byte halves; pst (a private array of vectors under
# max_regs = 32) reuses the data VGPRs of that store on the next instruction.
#
#   1. cas2 and pst compile at -O0/-O1/-O2 for gfx908/90a/942/950/1030/1101/1200; pst stores with scratch_store_b128
#      (dwordx4).
#   2. In the listings, every VALU that writes the data VGPRs of a >64-bit store within the wait states the target
#      needs has s_nops before it that make up the difference; cas2 and pst each produce such a site on a 1-wait-state
#      and on a 2-wait-state target; gfx10+ listings have no s_nop at such sites.
#   3. Both kernels simulate exactly on every target and level (the simulator executes each instruction in order, so
#      it cannot show the hazard itself); verify_amd_hsaco passes every code object (its store-data hazard check
#      covers every path) and rejects a gfx942 code object with one hazard s_nop shortened by a wait state.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

cat > "$WORK/g1d_hz.fsc" << 'FSC'
import std.gpu

// The 64-bit compare-and-swap reads its 128-bit {desired, expected} data operand after it issues
@kernel(workgroup = [64, 1, 1])
fn cas2(out: []global u64, data: []const global u64, n: u32) {
    let i = @global_id_x()
    let j = data[(i + 7u32) & 255u32] as u32
    var x: u64 = data[i & 255u32]
    var acc: u32 = 0u32
    var k: u32 = 0u32
    while k < n {
        let old = @atomic_cas_val(&out[i & 63u32], x, x + 1u64, relaxed, relaxed)
        acc = acc + (i ^ j)
        x = old ^ x
        k += 1u32
    }
    out[64u32 + i] = x + (acc as u64)
}

// A private array of vectors written in a loop; under the cap the next value reuses the stored VGPRs at once
@kernel(workgroup = [64, 1, 1], max_regs = 32)
fn pst(out: []global u32x4, data: []const global u32, n: u32) {
    let i = @global_id_x()
    var arr: [8]u32x4
    var q0 = u32x4(data[(i + 0u32) & 1023u32], i + 0u32, 1u32, data[(i + 7u32) & 1023u32])
    var q1 = u32x4(data[(i + 1u32) & 1023u32], i + 1u32, 2u32, data[(i + 8u32) & 1023u32])
    var k: u32 = 0u32
    while k < n {
        let t = q0
        arr[(k + i) & 7u32] = t + q1
        q0 = q1 ^ u32x4.splat(k)
        q1 = t
        k += 1u32
    }
    out[i] = q0 + q1 + arr[i & 7u32]
}
FSC

TARGETS="gfx908 gfx90a gfx942 gfx950 gfx1030 gfx1101 gfx1200"

# 1. compile; one code object holds both kernels (cas2.hsaco), listings are per kernel
for o in O0 O1 O2; do
    for t in $TARGETS; do
        d="$WORK/$o/$t"
        mkdir -p "$d"
        "$FICSHC" -$o -I "$ROOT" --gpu=amd:$t --debug-gpu=report,asm --gpu-emit-only --gpu-emit-dir="$d" \
            "$WORK/g1d_hz.fsc" 2> "$d/err.txt" ||
            fail "g1d_hz.fsc did not compile (-$o, $t): $(grep -v '^\[gpu' "$d/err.txt" | head -n 3)"
        grep -Eq "scratch_store_(b128|dwordx4) " "$d/pst.amd-$t.s" ||
            fail "-$o $t: pst stores its 16-byte values without scratch_store_b128"
    done
done
echo "  ok: cas2 and pst compile for $TARGETS (-O0/-O1/-O2); pst uses scratch_store_b128 (dwordx4)"

# 2. the hazard sites in the listings
python3 -I - "$WORK" "$TARGETS" << 'PY'
import os, re, sys
work, targets = sys.argv[1], sys.argv[2].split()
NEED = {"gfx908": 1, "gfx90a": 1, "gfx942": 2, "gfx950": 2}
INST = re.compile(r"^\s+([a-z_0-9]+)\s*(.*?)\s*//\s*[0-9A-F]+:")
VREG = re.compile(r"^v(\d+)$|^v\[(\d+):(\d+)\]$")
VTUP = re.compile(r"\bv\[(\d+):(\d+)\]")
END = ("s_branch", "s_cbranch_", "s_endpgm", "s_setpc_b64")

def regs(op):
    m = VREG.match(op.strip())
    if not m:
        return set()
    if m.group(1):
        return {int(m.group(1))}
    return set(range(int(m.group(2)), int(m.group(3)) + 1))

def store_data(mn, ops):
    # the >64-bit data tuple of a global/scratch store or atomic (vaddr and return values are at most 64 bits)
    if not mn.startswith(("global_", "scratch_")) or ("_store_" not in mn and "_atomic_" not in mn):
        return set()
    for m in VTUP.finditer(ops):
        if int(m.group(2)) - int(m.group(1)) >= 2:
            return set(range(int(m.group(1)), int(m.group(2)) + 1))
    return set()

def sites(path, need):
    """(wait states without s_nops, with s_nops, s_nop count) for each VALU that writes the data of a >64-bit store
    in the same straight-line run fewer than `need` non-s_nop instructions after it"""
    lines = [m.groups() for m in map(INST.match, open(path).read().splitlines()) if m]
    out = []
    for si, (mn, ops) in enumerate(lines):
        data = store_data(mn, ops)
        if not data:
            continue
        plain = total = nops = 0
        for mn2, ops2 in lines[si + 1:]:
            if mn2.startswith("v_") and regs(ops2.split(",")[0]) & data:
                out.append((plain, total, nops))
                break
            if mn2.startswith(END) or plain >= need:
                break
            if mn2 == "s_nop":
                total += int(ops2, 0) + 1
                nops += 1
            else:
                plain += 1
                total += 1
    return out

seen = {}
for o in ("O0", "O1", "O2"):
    for t in targets:
        for k in ("cas2", "pst"):
            path = os.path.join(work, o, t, f"{k}.amd-{t}.s")
            need = NEED.get(t, 0)
            for plain, total, nops in sites(path, max(need, 2)):
                if need:
                    if plain >= need:
                        continue
                    assert total >= need, (f"-{o} {t} {k}: a VALU overwrites the data of a >64-bit store {total} wait "
                                           f"state(s) after it (needs {need})")
                    seen.setdefault((k, need), []).append(f"-{o} {t}")
                else:
                    assert nops == 0, f"-{o} {t} {k}: s_nop between a >64-bit store and a VALU writing its data (gfx10+)"
                    seen.setdefault((k, 0), []).append(f"-{o} {t}")
for k in ("cas2", "pst"):
    for need in (1, 2):
        assert seen.get((k, need)), f"{k}: no store-data hazard site on a {need}-wait-state target; the test lost its case"
    print(f"  ok: {k}: hazard s_nops at " + "; ".join(f"{n} wait state(s): {', '.join(sorted(set(seen[(k, n)])))}"
                                                     for n in (1, 2)))
for k in ("cas2", "pst"):
    if seen.get((k, 0)):
        print(f"  ok: {k}: no s_nop at the same sites on gfx10+ ({', '.join(sorted(set(seen[(k, 0)])))})")
PY

# 3. simulator and verify_amd_hsaco
if gpu_tool llvm "simulator / verify_amd_hsaco store-data hazard checks"; then

    python3 -I - "$ROOT/tools" "$WORK" "$TARGETS" << 'PY'
import os, struct, sys
tools, work, targets = sys.argv[1], sys.argv[2], sys.argv[3].split()
sys.path.insert(0, tools)
import run_gpu_isa_sim as R
import sim_amd_hsaco as S
M32 = 0xFFFFFFFF
M64 = 0xFFFFFFFFFFFFFFFF
N = 8
d64 = [((k * 0x9E3779B97F4A7C15) ^ (k << 17) ^ 0xDEADBEEF) & M64 for k in range(256)]
d32 = [(k * 0x9E3779B9 + 0x12345) & M32 for k in range(1024)]
# cas2 slots: every other lane starts equal to its first expected value, so some exchanges succeed
slot0 = [d64[i] if i % 2 == 0 else d64[i] ^ 1 for i in range(64)]

def ref_cas2(i):
    j = d64[(i + 7) & 255] & M32
    x, m, acc = d64[i & 255], slot0[i], 0
    for _ in range(N):
        old = m
        if m == x:
            m = (x + 1) & M64
        acc = (acc + (i ^ j)) & M32
        x = old ^ x
    return m, (x + acc) & M64

def ref_pst(i):
    def vadd(p, q): return [(u + v) & M32 for u, v in zip(p, q)]
    q0 = [d32[i & 1023], i, 1, d32[(i + 7) & 1023]]
    q1 = [d32[(i + 1) & 1023], i + 1, 2, d32[(i + 8) & 1023]]
    arr = [[0] * 4 for _ in range(8)]
    for k in range(N):
        t = q0
        arr[(k + i) & 7] = vadd(t, q1)
        q0 = [u ^ k for u in q1]
        q1 = t
    return vadd(vadd(q0, q1), arr[i & 7])

parsed = {}
parse = S.parse_hsaco
def parse_once(path):  # run_bin disassembles the code object for each kernel; do it once per file
    if path not in parsed:
        parsed[path] = parse(path)
    return parsed[path]
S.parse_hsaco = parse_once

for o in ("O0", "O1", "O2"):
    for t in targets:
        h = os.path.join(work, o, t, "cas2.hsaco")
        tag = os.path.relpath(h, work)
        mem = S.SimMemory(high_addr=True)
        p_out = mem.alloc(128 * 8, struct.pack("<64Q", *slot0) + b"\xee" * 512, tag="out")
        p_d = mem.alloc(256 * 8, struct.pack("<256Q", *d64), tag="data")
        p_trap = mem.alloc(64, b"\0" * 64, tag="trap")
        args = R.pack_slice(p_out, 128) + R.pack_slice(p_d, 256) + struct.pack("<I", N)
        R.run_bin("amd", h, "cas2", (1, 1, 1), (64, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
        assert struct.unpack("<8I", mem.read_bytes(p_trap, 32))[0] == 0, f"{tag} cas2: unexpected trap"
        got = struct.unpack("<128Q", mem.read_bytes(p_out, 1024))
        for i in range(64):
            m, r = ref_cas2(i)
            assert got[i] == m and got[64 + i] == r, (f"{tag} cas2 lane {i}: slot 0x{got[i]:x} result 0x{got[64 + i]:x}, "
                                                      f"expected 0x{m:x} 0x{r:x}")

        mem = S.SimMemory(high_addr=True)
        p_out = mem.alloc(64 * 16, b"\xee" * 1024, tag="out")
        p_d = mem.alloc(1024 * 4, struct.pack("<1024I", *d32), tag="data")
        p_trap = mem.alloc(64, b"\0" * 64, tag="trap")
        args = R.pack_slice(p_out, 64) + R.pack_slice(p_d, 1024) + struct.pack("<I", N)
        R.run_bin("amd", h, "pst", (1, 1, 1), (64, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
        assert struct.unpack("<8I", mem.read_bytes(p_trap, 32))[0] == 0, f"{tag} pst: unexpected trap"
        got = struct.unpack("<256I", mem.read_bytes(p_out, 1024))
        for i in range(64):
            want = ref_pst(i)
            assert list(got[4 * i:4 * i + 4]) == want, f"{tag} pst lane {i}: {got[4 * i:4 * i + 4]} != {want}"
print(f"  ok: cas2 and pst simulated exactly on {' '.join(targets)} (-O0/-O1/-O2)")
PY
    for o in O0 O1 O2; do
        for t in $TARGETS; do
            python3 -I "$ROOT/tools/verify_amd_hsaco.py" "$WORK/$o/$t/cas2.hsaco" > "$WORK/verify.txt" 2>&1 ||
                fail "-$o $t: verify_amd_hsaco: $(head -n 5 "$WORK/verify.txt")"
        done
    done

    # Shorten one gfx942 hazard s_nop (s_nop 1 directly before the VALU) by a wait state: the check must reject it
    python3 -I - "$WORK" > "$WORK/shortened.txt" << 'PY'
import os, re, struct, sys
work = sys.argv[1]
ENC = re.compile(r"//\s*[0-9A-F]+:\s*((?:[0-9A-F]{8}\s*)+)$")
for o in ("O0", "O1", "O2"):
    for k in ("pst", "cas2"):
        lines = open(os.path.join(work, o, "gfx942", f"{k}.amd-gfx942.s")).read().splitlines()
        for li in range(1, len(lines) - 1):
            if not re.match(r"\s+s_nop 0x1\b", lines[li]) or not re.search(r"_store_dwordx4 |_atomic_cmpswap_x2 ", lines[li - 1]):
                continue
            words = [w for ln in lines[li - 1:li + 2] for w in ENC.search(ln).group(1).split()]
            pat = b"".join(struct.pack("<I", int(w, 16)) for w in words)
            blob = open(os.path.join(work, o, "gfx942", "cas2.hsaco"), "rb").read()
            if blob.count(pat) != 1:
                continue
            nop_at = blob.index(pat) + 4 * (len(words) - len(ENC.search(lines[li + 1]).group(1).split()) - 1)
            assert blob[nop_at:nop_at + 4] == struct.pack("<I", 0xBF800001)
            open(os.path.join(work, "shortened.hsaco"), "wb").write(blob[:nop_at] + struct.pack("<I", 0xBF800000) +
                                                                   blob[nop_at + 4:])
            print(f"-{o} {k}", end="")
            sys.exit(0)
sys.exit("no gfx942 store followed directly by s_nop 0x1 to shorten")
PY
    set +e
    python3 -I "$ROOT/tools/verify_amd_hsaco.py" "$WORK/shortened.hsaco" > "$WORK/verify_short.txt" 2>&1
    rc=$?
    set -e
    [ "$rc" != 0 ] && grep -q "overwrites the data of a >64-bit store 1 wait state(s) after it (needs 2)" "$WORK/verify_short.txt" ||
        fail "verify_amd_hsaco accepted a gfx942 code object with a hazard s_nop one wait state short (rc=$rc): $(head -n 5 "$WORK/verify_short.txt")"
    echo "  ok: verify_amd_hsaco passes every code object and rejects gfx942 $(cat "$WORK/shortened.txt") with a hazard s_nop one wait state short"
fi

gpu_summary
echo "PASS: test_g1d_amd_store_hazard.sh (G1d)"
