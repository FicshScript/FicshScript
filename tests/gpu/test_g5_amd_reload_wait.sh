#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G5 Part E: the s_waitcnt the register allocator puts after a VGPR spill reload waits for that reload (vmcnt(0)) on
# every generation. On gfx9 it used the gfx11 immediate 0x03F7, which the gfx9 layout reads as vmcnt(7) lgkmcnt(3):
# it did not wait for the reload (the wait pass added a second s_waitcnt vmcnt(0) before the use) but stalled on
# SMEM/LDS results, 4 bytes and one wasted wait per reload.
#
#   1. g5_spill (32 live u32 values rotated in a loop under max_regs = 32, so it spills on every target) compiles at
#      -O0/-O2 for gfx908/90a/942/950/1030/1101/1200. Decoding each s_waitcnt from its code words with the
#      generation's own layout (independent of ficshc's listing text): the first wait after every spill reload
#      (scratch_load) waits for it (vmcnt <= the loads issued since) and for nothing else (lgkmcnt and expcnt at their
#      maximum); every use of a reloaded VGPR comes after a wait for it. Before, the first wait after a gfx9 reload
#      was vmcnt(7) lgkmcnt(3) (not a wait for the reload) and the wait pass added the vmcnt(0) before the use.
#   2. Exact in the simulator on the 7 targets; verify_amd_hsaco --listing passes every code object.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

NV=32
python3 -I - "$WORK/spill.fsc" "$NV" << 'PY'
import sys
path, nv = sys.argv[1], int(sys.argv[2])
loads = "\n".join(f"    var v{k} = data[(i + {k}u32) & 63u32]" for k in range(nv))
mix = " + ".join(f"(v{k} ^ v{(k + 1) % nv})" for k in range(0, nv, 2))
rot = "\n".join([f"        let t = v0"] + [f"        v{k} = v{k + 1} * 3u32 + r" for k in range(nv - 1)] + [f"        v{nv - 1} = t"])
fin = " + ".join(f"v{k}" for k in range(nv))
open(path, "w").write(f"""
@kernel(workgroup = [64, 1, 1], max_regs = 32)
fn g5_spill(out: []global u32, data: []const global u32, n: u32) {{
    let i = @global_id_x()
{loads}
    var acc: u32 = 0u32
    var r: u32 = 0u32
    while r < n {{
        acc = acc * 31u32 + {mix}
{rot}
        r += 1u32
    }}
    out[i] = acc + {fin}
}}
fn main() -> i32 {{ return 0i32 }}
""")
PY

TARGETS="gfx908 gfx90a gfx942 gfx950 gfx1030 gfx1101 gfx1200"
for o in O0 O2; do
    for t in $TARGETS; do
        d="$WORK/$o/$t"
        mkdir -p "$d"
        "$FICSHC" -$o --gpu=amd:$t --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$WORK/spill.fsc" 2> "$d/err.txt" ||
            fail "-$o $t: spill.fsc does not compile: $(grep -v '^===\|^BB\|^    ' "$d/err.txt" | head -n 3)"
    done
done

python3 -I - "$WORK" "$TARGETS" << 'PY'
import re, sys
work, targets = sys.argv[1], sys.argv[2].split()
INST = re.compile(r"^\s+(\S+)(.*?)//\s*[0-9A-Fa-f]{6}:((?:\s+[0-9A-Fa-f]{8})+)\s*$")
REG = re.compile(r"\bv(?:\[(\d+):(\d+)\]|(\d+)\b)")
VMEM_LOAD = ("global_load", "scratch_load", "flat_load", "buffer_load")

def decode(t, mnem, w):
    """(vmcnt, lgkmcnt, expcnt, maxima) of an s_waitcnt / s_wait_loadcnt word, in the generation's layout."""
    imm = w & 0xFFFF
    if t.startswith("gfx12"):
        return (imm & 0x3F, 63, 7, (63, 63, 7)) if mnem == "s_wait_loadcnt" else (63, 0 if "cnt" in mnem else 63, 7, (63, 63, 7))
    if t.startswith("gfx9"):
        return ((imm & 15) | ((imm >> 14) & 3) << 4, (imm >> 8) & 15, (imm >> 4) & 7, (63, 15, 7))
    if t.startswith("gfx10"):
        return ((imm & 15) | ((imm >> 14) & 3) << 4, (imm >> 8) & 63, (imm >> 4) & 7, (63, 63, 7))
    return ((imm >> 10) & 63, (imm >> 4) & 63, imm & 7, (63, 63, 7))

def vregs(ops):
    out = set()
    for m in REG.finditer(ops):
        lo, hi = (int(m.group(1)), int(m.group(2))) if m.group(1) else (int(m.group(3)), int(m.group(3)))
        out.update(range(lo, hi + 1))
    return out

errs, nreload = [], 0
for o in ("O0", "O2"):
    for t in targets:
        lines = [m.groups() for m in map(INST.match, open(f"{work}/{o}/{t}/err.txt", errors="replace")) if m]
        insts = [(mn, ops.strip(), [int(x, 16) for x in words.split()]) for mn, ops, words in lines]
        for i, (mn, ops, _w) in enumerate(insts):
            if not mn.startswith("scratch_load"):
                continue
            nreload += 1
            dst = vregs(ops.split(",")[0])
            loads_since, covered_at, first = 0, -1, True
            for mn2, ops2, w2 in insts[i + 1:]:
                if mn2 in ("s_waitcnt", "s_wait_loadcnt"):
                    vm, lg, ex, mx = decode(t, mn2, w2[0])
                    if vm <= loads_since:
                        covered_at = loads_since
                    if first:
                        if vm > loads_since or lg != mx[1] or ex != mx[2]:
                            errs.append(f"-{o} {t} +{i}: the first wait after the reload '{mn} {ops}' is '{mn2} {ops2}' "
                                        f"(vmcnt {vm}, lgkmcnt {lg}, expcnt {ex}): not vmcnt(<= {loads_since}) alone")
                        first = False
                    continue
                if mn2.startswith(VMEM_LOAD):
                    loads_since += 1
                if dst & vregs(ops2) or mn2.startswith(("s_branch", "s_cbranch", "s_endpgm")):
                    if covered_at < 0:
                        errs.append(f"-{o} {t} +{i}: '{mn2} {ops2}' uses the reload '{mn} {ops}' before a wait for it")
                    break
if nreload < 7 * 2 * 4:
    errs.append(f"only {nreload} spill reloads in g5_spill: the kernel no longer spills")
if errs:
    print("FAIL: " + "\n      ".join(errs[:8]) + (f"\n      ... {len(errs)} in all" if len(errs) > 8 else ""), file=sys.stderr)
    sys.exit(1)
print(f"  ok: {nreload} spill reloads on {' '.join(targets)} (-O0/-O2): the first wait after each one waits for it, vmcnt alone")
PY

if gpu_tool llvm "simulator / verify_amd_hsaco G5 reload checks"; then
    python3 -I - "$ROOT/tools" "$ROOT/tests/gpu" "$WORK" "$TARGETS" "$NV" << 'PY'
import struct, sys
tools, lib, work = sys.argv[1:4]
targets, nv = sys.argv[4].split(), int(sys.argv[5])
sys.path.insert(0, tools)
sys.path.insert(0, lib)
import g5_kernarg_lib as K
import run_gpu_isa_sim as R
import sim_amd_hsaco as S

N, ITERS = 64, 5
data = [(0x9E3779B9 * (k + 1)) & 0xFFFFFFFF for k in range(64)]

def ref(i):
    v = [data[(i + k) & 63] for k in range(nv)]
    acc = 0
    for r in range(ITERS):
        acc = (acc * 31 + sum(v[k] ^ v[(k + 1) % nv] for k in range(0, nv, 2))) & 0xFFFFFFFF
        t = v[0]
        v = [(v[k + 1] * 3 + r) & 0xFFFFFFFF for k in range(nv - 1)] + [t]
    return (acc + sum(v)) & 0xFFFFFFFF

want = [ref(i) for i in range(N)]
errs = []
for o in ("O0", "O2"):
    for t in targets:
        h = f"{work}/{o}/{t}/g5_spill.hsaco"
        md = K.kernel_metadata(open(h, "rb").read())["g5_spill"]
        mem = S.SimMemory(high_addr=True)
        pd = mem.alloc(4 * 64, struct.pack("<64I", *data), tag="data")
        po = mem.alloc(4 * N, b"\xEE" * (4 * N), tag="out")
        pt = mem.alloc(64, b"\0" * 64, tag="trap")
        args = K._kernargs(md, [R.pack_slice(po, N), R.pack_slice(pd, 64), struct.pack("<I", ITERS)])
        R.run_bin("amd", h, "g5_spill", (1, 1, 1), (N, 1, 1), mem, args, trap_addr=pt, has_traps=True)
        got = list(struct.unpack(f"<{N}I", mem.read_bytes(po, 4 * N)))
        bad = [i for i in range(N) if got[i] != want[i]]
        if bad:
            errs.append(f"-{o} {t}: {len(bad)}/{N} lanes wrong (lane {bad[0]}: 0x{got[bad[0]]:08x}, want 0x{want[bad[0]]:08x})")
if errs:
    print("FAIL: " + "\n      ".join(errs[:8]), file=sys.stderr)
    sys.exit(1)
print(f"  ok: g5_spill exact in the simulator on {' '.join(targets)} (-O0/-O2)")
PY
    for o in O0 O2; do
        for t in $TARGETS; do
            python3 -I "$ROOT/tools/verify_amd_hsaco.py" --listing "$WORK/$o/$t/err.txt" "$WORK/$o/$t/g5_spill.hsaco" \
                > "$WORK/verify.txt" 2>&1 || fail "-$o $t: verify_amd_hsaco: $(tail -n 3 "$WORK/verify.txt")"
        done
    done
    echo "  ok: verify_amd_hsaco --listing passes every code object"
fi

gpu_summary
echo "PASS: test_g5_amd_reload_wait.sh (G5 Part E)"
