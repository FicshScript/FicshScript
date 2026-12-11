#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G2: @shared compare-exchange on gfx11 and gfx12. gfx9/gfx10 ds_cmpst_rtn_b32/b64 take the compare value in data0
# and the new value in data1; gfx11+ ds_cmpstore_rtn_b32/b64 take the new value in data0 and the compare value in
# data1 (LLVM selects them that way). ficshc passed the gfx9 order on every generation, so on gfx11/gfx12 a
# @shared @atomic_cas_val(p, expected, desired) stored `expected` when *p == desired and never stored `desired`
# (live gfx1101: CAS(5 -> 9) on a word holding 5 left 5; a CAS loop never finished).
#
#   1. cas64 / cas32 (u64 and u32): per lane a CAS that must succeed and one that must fail although its desired
#      value equals the word, a one-shot CAS by every lane on one word (exactly one winner), and a CAS-loop add by
#      every lane on one word, on @shared and on global memory. They compile at -O0/-O2; the listings use
#      ds_cmpst_rtn (gfx9/gfx10) or ds_cmpstore_rtn (gfx11+) with the new value in the right data operand.
#   2. Exact in the simulator (which decodes the per-generation operand order) on gfx908/90a/942/950/1030/1101/1200.
#   3. verify_amd_hsaco passes every code object; the --debug-gpu=asm listing matches llvm-objdump.
#   4. Live on gfx1101 via ROCr (skipped without a device).

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

# Shared by the generator, the simulator check and the live check
cat > "$WORK/g2cas.py" << 'PY'
import struct
M = {64: (1 << 64) - 1, 32: (1 << 32) - 1}
NL = 128
X = {64: 0x8000000100000001, 32: 0x80000001}
TY = {64: "u64", 32: "u32"}
NOUT, NLF, NINIT = 8 * NL, 4 + 2 * NL, 2 + 2 * NL
MAXTRY = 1000

def init(b):
    v = [0] * NINIT
    v[0] = 1 << (b - 1)                                  # one-shot word: sign bit set
    v[1] = M[b] - 0x7F if b == 64 else 0xFFFFFF00        # CAS-loop word: wraps
    for i in range(NL):
        v[2 + i] = ((i * 0x9E3779B97F4A7C15) ^ (i << 29) ^ 0xC3) & M[b]
        v[130 + i] = ((i * 0xBF58476D1CE4E5B9) ^ (i << 33) ^ 0x5A) & M[b]
    return v

def one_shot(b, i):
    return ((i + 1) * 0x100000001) & M[b] if b == 64 else i + 1

def add_v(b, i):
    return (i * 0x100000001 + 0xFFFFFFFF) & M[b] if b == 64 else (i * 0x10001 + 0xFFFF) & M[b]

def kernel(b):
    t = TY[b]
    one = f"((i as u64) + 1u64) * 0x100000001u64" if b == 64 else "i + 1u32"
    addv = f"(i as u64) * 0x100000001u64 + 0xFFFFFFFFu64" if b == 64 else "i * 0x10001u32 + 0xFFFFu32"
    def loop(word, k):
        return f"""    var cur{k} = @atomic_load(&{word}, relaxed)
    var tries{k} = 0u32
    var done{k} = false
    while !done{k} {{
        let seen = @atomic_cas_val(&{word}, cur{k}, cur{k} + ({addv}), relaxed, relaxed)
        tries{k} += 1u32
        if seen == cur{k} {{ done{k} = true }} else {{ cur{k} = seen }}
        if tries{k} >= {MAXTRY}u32 {{ done{k} = true }}
    }}
    out[{k * NL}u32 + i] = tries{k} as {t}"""
    return f"""@kernel(workgroup = [64, 1, 1])
fn cas{b}(m: []global {t}, lf: []global {t}, out: []global {t}, init: []const global {t}) {{
    @shared var a: [2]{t}
    @shared var p: [128]{t}
    let i = @global_id_x()
    let lx = @local_id_x()
    let w = @workgroup_id_x()
    if lx < 2u32 {{ a[lx] = init[lx] }}
    p[lx] = init[2u32 + i]
    p[64u32 + lx] = init[130u32 + i]
    @barrier_workgroup()
    out[i] = @atomic_cas_val(&m[2u32 + i], init[2u32 + i], init[2u32 + i] ^ {X[b]:#x}{t}, acq_rel, acquire)
    out[{NL}u32 + i] = @atomic_cas_val(&m[130u32 + i], init[130u32 + i] ^ 1{t}, init[130u32 + i], relaxed, relaxed)
    out[{2 * NL}u32 + i] = @atomic_cas_val(&m[0], init[0], {one}, seq_cst, relaxed)
{loop("m[1]", 3)}
    out[{4 * NL}u32 + i] = @atomic_cas_val(&p[lx], init[2u32 + i], init[2u32 + i] ^ {X[b]:#x}{t}, acq_rel, acquire)
    out[{5 * NL}u32 + i] = @atomic_cas_val(&p[64u32 + lx], init[130u32 + i] ^ 1{t}, init[130u32 + i], relaxed, relaxed)
    out[{6 * NL}u32 + i] = @atomic_cas_val(&a[0], init[0], {one}, seq_cst, relaxed)
{loop("a[1]", 7)}
    @barrier_workgroup()
    if lx < 2u32 {{ lf[2u32 * w + lx] = a[lx] }}
    lf[4u32 + i] = p[lx]
    lf[{4 + NL}u32 + i] = p[64u32 + lx]
}}
"""

def check(b, m, lf, out):
    iv = init(b)
    tag = f"cas{b}"
    for sec, mem, base, ofs in (("global", m, 2, 0), ("@shared", lf, 4, 4 * NL)):
        for i in range(NL):
            x0, y0 = iv[2 + i], iv[130 + i]
            assert out[ofs + i] == x0, f"{tag} {sec} lane {i}: matching CAS returned {out[ofs + i]:#x}, expected {x0:#x}"
            assert mem[base + i] == x0 ^ X[b], f"{tag} {sec} lane {i}: matching CAS left {mem[base + i]:#x}, expected {x0 ^ X[b]:#x}"
            assert out[ofs + NL + i] == y0, f"{tag} {sec} lane {i}: failing CAS returned {out[ofs + NL + i]:#x}"
            assert mem[base + NL + i] == y0, f"{tag} {sec} lane {i}: failing CAS (desired == word) changed the word to {mem[base + NL + i]:#x}"
        groups = [list(range(NL))] if sec == "global" else [list(range(64)), list(range(64, 128))]
        for gi, lanes in enumerate(groups):
            fin0 = m[0] if sec == "global" else lf[2 * gi]
            fin1 = m[1] if sec == "global" else lf[2 * gi + 1]
            rets = [out[ofs + 2 * NL + i] for i in lanes]
            winners = [i for i in lanes if out[ofs + 2 * NL + i] == iv[0]]
            assert len(winners) == 1, f"{tag} {sec} one-shot: {len(winners)} lanes saw the initial value (want 1)"
            assert fin0 == one_shot(b, winners[0]), f"{tag} {sec} one-shot: word {fin0:#x}, winner lane {winners[0]}"
            assert all(r == fin0 for i, r in zip(lanes, rets) if i != winners[0]), f"{tag} {sec} one-shot: a losing lane did not see the winner"
            want = (iv[1] + sum(add_v(b, i) for i in lanes)) & M[b]
            tries = [out[ofs + 3 * NL + i] for i in lanes]
            assert all(1 <= t < MAXTRY for t in tries), f"{tag} {sec} CAS loop: tries {sorted(tries)[-3:]} (limit {MAXTRY})"
            assert fin1 == want, f"{tag} {sec} CAS loop: word {fin1:#x}, expected {want:#x}"

HOST_HDR = "import std.io\nimport std.os\nimport std.mem\nimport std.gpu\n\n"

def program():
    host = f"""
fn read_all(buf: *u8, len: i64) -> bool {{
    var off: i64 = 0
    while off < len {{
        let got = os_read(OS_STDIN, &buf[off], len - off)
        if got <= 0 {{ return false }}
        off += got
    }}
    return true
}}

fn main() -> i64 {{
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) {{ io_eprintln("SKIP: no GPU device"); return 77 }}
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    let cfg = GpuLaunchCfg {{
        grid: Dim3 {{ x: 2u32, y: 1u32, z: 1u32 }},
        workgroup: Dim3 {{ x: 64u32, y: 1u32, z: 1u32 }},
        shared_bytes: 0u32,
    }}
    let pin = heap_alloc({2 * NINIT} * 8); defer heap_free(pin)
    if !read_all(pin as *u8, {2 * NINIT} * 8) {{ io_eprintln("short input"); return 2 }}
    let hin = (pin as *u64)[0..{2 * NINIT}]
    let p64 = heap_alloc({NOUT} * 8); defer heap_free(p64)
    let p32 = heap_alloc({NOUT} * 4); defer heap_free(p32)
    let h64 = (p64 as *u64)[0..{NOUT}]
    let h32 = (p32 as *u32)[0..{NOUT}]
    var i64b = gpu_alloc[u64](&dev, {NINIT}); defer gpu_free(&dev, &i64b)
    var i32b = gpu_alloc[u32](&dev, {NINIT}); defer gpu_free(&dev, &i32b)
    var m64 = gpu_alloc[u64](&dev, {NINIT}); defer gpu_free(&dev, &m64)
    var m32 = gpu_alloc[u32](&dev, {NINIT}); defer gpu_free(&dev, &m32)
    var l64 = gpu_alloc[u64](&dev, {NLF}); defer gpu_free(&dev, &l64)
    var l32 = gpu_alloc[u32](&dev, {NLF}); defer gpu_free(&dev, &l32)
    var o64 = gpu_alloc[u64](&dev, {NOUT}); defer gpu_free(&dev, &o64)
    var o32 = gpu_alloc[u32](&dev, {NOUT}); defer gpu_free(&dev, &o32)
    for k in 0..{NINIT} {{ h64[k] = hin[k]; h32[k] = hin[{NINIT} + k] as u32 }}
    if gpu_upload(&q, &i64b, h64[0..{NINIT}]) != GPU_OK {{ return 2 }}
    if gpu_upload(&q, &m64, h64[0..{NINIT}]) != GPU_OK {{ return 2 }}
    if gpu_upload(&q, &i32b, h32[0..{NINIT}]) != GPU_OK {{ return 2 }}
    if gpu_upload(&q, &m32, h32[0..{NINIT}]) != GPU_OK {{ return 2 }}
    let rc1 = @gpu_launch(&q, cfg, cas64, gpu_slice(&m64), gpu_slice(&l64), gpu_slice(&o64), gpu_slice(&i64b))
    if rc1 != GPU_OK {{ io_eprintln("cas64 launch failed"); return 3 }}
    let rc2 = @gpu_launch(&q, cfg, cas32, gpu_slice(&m32), gpu_slice(&l32), gpu_slice(&o32), gpu_slice(&i32b))
    if rc2 != GPU_OK {{ io_eprintln("cas32 launch failed"); return 3 }}
    if gpu_download(&q, h64[0..{NINIT}], &m64) != GPU_OK {{ return 4 }}
    if gpu_download(&q, h32[0..{NINIT}], &m32) != GPU_OK {{ return 4 }}
    io_println("M")
    for k in 0..{NINIT} {{ io_print_hex(h64[k]); io_print(" "); io_print_hex(h32[k] as u64); io_println("") }}
    if gpu_download(&q, h64[0..{NLF}], &l64) != GPU_OK {{ return 4 }}
    if gpu_download(&q, h32[0..{NLF}], &l32) != GPU_OK {{ return 4 }}
    io_println("L")
    for k in 0..{NLF} {{ io_print_hex(h64[k]); io_print(" "); io_print_hex(h32[k] as u64); io_println("") }}
    if gpu_download(&q, h64, &o64) != GPU_OK {{ return 4 }}
    if gpu_download(&q, h32, &o32) != GPU_OK {{ return 4 }}
    io_println("O")
    for k in 0..{NOUT} {{ io_print_hex(h64[k]); io_print(" "); io_print_hex(h32[k] as u64); io_println("") }}
    return 0
}}
"""
    return HOST_HDR + kernel(64) + "\n" + kernel(32) + host

def input_bytes():
    v = init(64) + init(32)
    return struct.pack(f"<{len(v)}Q", *v)

def parse_live(text):
    sec, data = None, {"M": ([], []), "L": ([], []), "O": ([], [])}
    for line in text.splitlines():
        if line in ("M", "L", "O"):
            sec = line
        elif line.startswith("0x"):
            a, c = line.split()
            data[sec][0].append(int(a, 16))
            data[sec][1].append(int(c, 16))
    return data
PY

python3 -I - "$WORK" << 'PY'
import sys
sys.path.insert(0, sys.argv[1])
import g2cas as G
open(f"{sys.argv[1]}/g2cas.fsc", "w").write(G.program())
open(f"{sys.argv[1]}/g2cas.in", "wb").write(G.input_bytes())
PY

SIM_TARGETS="gfx908 gfx90a gfx942 gfx950 gfx1030 gfx1101 gfx1200"

# 1. compile; the new value sits in data1 (gfx9/gfx10) or data0 (gfx11+) of the @shared compare-exchange
for o in O0 O2; do
    for t in $SIM_TARGETS; do
        d="$WORK/$o/$t"
        mkdir -p "$d"
        "$FICSHC" -$o -I "$ROOT" --gpu=amd:$t --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$WORK/g2cas.fsc" \
            2> "$d/err.txt" || fail "g2cas.fsc did not compile (-$o, $t): $(grep -v '^===\|^BB\|^    ' "$d/err.txt" | head -n 3)"
        case "$t" in
            gfx9*|gfx10*) mn="ds_cmpst_rtn" ;;
            *)            mn="ds_cmpstore_rtn" ;;
        esac
        for b in 64 32; do
            [ "$(grep -c "$mn" "$d/cas$b.amd-$t.s")" -ge 4 ] || fail "-$o $t cas$b: fewer than 4 $mn in the listing"
        done
    done
done
echo "  ok: cas64/cas32 compile at -O0/-O2 on $SIM_TARGETS (ds_cmpst_rtn on gfx9/gfx10, ds_cmpstore_rtn on gfx11+)"

if gpu_tool llvm "simulator / verify_amd_hsaco / llvm-objdump G2 compare-exchange checks"; then
    # 2. exact in the simulator
    python3 -I - "$ROOT/tools" "$WORK" "$SIM_TARGETS" << 'PY'
import os, struct, sys
tools, work = sys.argv[1:3]
targets = sys.argv[3].split()
sys.path.insert(0, tools)
sys.path.insert(0, work)
import run_gpu_isa_sim as R
import sim_amd_hsaco as S
import g2cas as G
parsed = {}
parse = S.parse_hsaco
def parse_once(path):
    if path not in parsed:
        parsed[path] = parse(path)
    return parsed[path]
S.parse_hsaco = parse_once
fmt = {64: "Q", 32: "I"}
for o in ("O0", "O2"):
    for t in targets:
        h = os.path.join(work, o, t, "cas64.hsaco")
        for b in (64, 32):
            nb = b // 8
            pk = lambda vals: struct.pack(f"<{len(vals)}{fmt[b]}", *vals)
            iv = G.init(b)
            mem = S.SimMemory(high_addr=True)
            pm = mem.alloc(G.NINIT * nb, pk(iv), tag="m")
            pl = mem.alloc(G.NLF * nb, pk([0xEEEEEEEE & G.M[b]] * G.NLF), tag="lf")
            po = mem.alloc(G.NOUT * nb, pk([0xEEEEEEEE & G.M[b]] * G.NOUT), tag="out")
            pi = mem.alloc(G.NINIT * nb, pk(iv), tag="init")
            p_trap = mem.alloc(64, b"\0" * 64, tag="trap")
            args = R.pack_slice(pm, G.NINIT) + R.pack_slice(pl, G.NLF) + R.pack_slice(po, G.NOUT) + R.pack_slice(pi, G.NINIT)
            R.run_bin("amd", h, f"cas{b}", (2, 1, 1), (64, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
            trap = struct.unpack("<8I", mem.read_bytes(p_trap, 32))
            assert trap[0] == 0, f"-{o} {t} cas{b}: unexpected trap {trap[:4]}"
            rd = lambda p, n: list(struct.unpack(f"<{n}{fmt[b]}", mem.read_bytes(p, n * nb)))
            try:
                G.check(b, rd(pm, G.NINIT), rd(pl, G.NLF), rd(po, G.NOUT))
            except AssertionError as e:
                raise AssertionError(f"-{o} {t}: {e}") from None
print(f"  ok: cas64/cas32 exact in the simulator on {' '.join(targets)} (-O0/-O2)")
PY
    # 3. verifier + llvm-objdump
    for o in O0 O2; do
        for t in $SIM_TARGETS; do
            python3 -I "$ROOT/tools/verify_amd_hsaco.py" --mcpu "$t" "$WORK/$o/$t/cas64.hsaco" > /dev/null || fail "-$o $t: verify_amd_hsaco"
            python3 -I "$ROOT/tests/tools/gpu_asm_xcheck.py" amd --objdump "$LLVM_OBJDUMP" --listing "$WORK/$o/$t/err.txt" \
                "$WORK/$o/$t/cas64.hsaco" > "$WORK/$o/$t/xcheck.txt" ||
                fail "-$o $t: listing differs from llvm-objdump: $(tail -n 3 "$WORK/$o/$t/xcheck.txt")"
        done
    done
    echo "  ok: verify_amd_hsaco passes every code object; --debug-gpu=asm matches llvm-objdump"
fi

# 4. live gfx1101 via ROCr
if gpu_has amd "G2 live @shared compare-exchange"; then
    for o in O0 O2; do
        "$FICSHC" -$o -I "$ROOT" --gpu=amd:gfx1101 "$WORK/g2cas.fsc" -o "$WORK/g2cas_live_$o" || fail "build g2cas_live_$o"
        set +e
        FICSH_GPU_BACKEND=amd timeout 60 "$WORK/g2cas_live_$o" < "$WORK/g2cas.in" > "$WORK/g2cas_live_$o.out" 2> "$WORK/g2cas_live_$o.err"
        rc=$?
        set -e
        [ "$rc" = 0 ] || fail "g2cas_live_$o on amd exited $rc: $(head -c 400 "$WORK/g2cas_live_$o.err")"
        python3 -I - "$WORK" "$WORK/g2cas_live_$o.out" "$o" << 'PY' || fail "g2cas_live_$o: wrong results on gfx1101"
import sys
sys.path.insert(0, sys.argv[1])
import g2cas as G
d = G.parse_live(open(sys.argv[2]).read())
try:
    for col, b in ((0, 64), (1, 32)):
        G.check(b, d["M"][col], d["L"][col], d["O"][col])
except AssertionError as e:
    print(f"FAIL: -{sys.argv[3]} live gfx1101: {e}", file=sys.stderr)
    sys.exit(1)
PY
    done
    echo "  ok: live gfx1101 (ROCr): cas64/cas32 match the reference (-O0/-O2)"
fi

gpu_summary
echo "PASS: test_g2_amd_ds_cas.sh (G2)"
