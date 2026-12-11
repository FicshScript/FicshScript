#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# K14: native AMD 64-bit atomics. 64-bit sub, unsigned and signed min/max, and, or and xor on global and @shared
# memory lower to global_atomic_{sub,umin,smin,umax,smax,and,or,xor}_x2 (gfx9/gfx10) / global_atomic_{sub_u64,
# min_u64,min_i64,max_u64,max_i64,and_b64,or_b64,xor_b64} (gfx11+) and ds_{sub_rtn_u64,min_rtn_u64,min_rtn_i64,
# max_rtn_u64,max_rtn_i64,and_rtn_b64,or_rtn_b64,xor_rtn_b64}, with the returning form and the waits of the 64-bit
# add/exchange paths. Before, every one of them was a compile error on every AMD target ("64-bit atomic 'xor' is not
# supported on AMD targets", BASE: "AMDGPU backend: unsupported 64-bit global atomic op"), although the
# atomic_i64_global / atomic_i64_shared feature keys said they compile.
#
#   1. gret/gnoret (global) and lret/lnoret (@shared), from tests/gpu/k14_atomics64_lib.py: every 64-bit read-modify-
#      write, result used and unused, contended by 64-128 lanes on one word, per lane, and with a scalar operand,
#      with values that cross the sign bit and the 32-bit boundary. They compile at -O0/-O2 on every AMD target, the
#      listings use the native instruction for every op (no compare-exchange loop), and the global/@shared feature
#      keys select the 64-bit code on every AMD target.
#   2. Exact in the simulator against the Python reference on gfx908/90a/942/950/1030/1101/1200 (-O0/-O2): final
#      words, values returned per lane, and one sequential order for the returned values of every contended word.
#   3. verify_amd_hsaco passes every code object; the --debug-gpu=asm listing matches llvm-objdump.
#   4. Live on gfx1101 via ROCr, same reference (skipped without a device).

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
import k14_atomics64_lib as L
open(f"{sys.argv[2]}/k14.fsc", "w").write(L.program())
open(f"{sys.argv[2]}/k14.in", "wb").write(L.input_bytes())
PY

SIM_TARGETS="gfx908 gfx90a gfx942 gfx950 gfx1030 gfx1101 gfx1200"
ALL_AMD="gfx908 gfx90a gfx942 gfx950 gfx1010 gfx1011 gfx1012 gfx1013 gfx1030 gfx1031 gfx1032 gfx1033 gfx1034 gfx1035
gfx1036 gfx1100 gfx1101 gfx1102 gfx1103 gfx1150 gfx1151 gfx1152 gfx1153 gfx1200 gfx1201 gfx10-1-generic
gfx10-3-generic gfx11-generic gfx12-generic"

# 1. compile + native instructions in every listing
for o in O0 O2; do
    for t in $SIM_TARGETS; do
        d="$WORK/$o/$t"
        mkdir -p "$d"
        "$FICSHC" -$o -I "$ROOT" --gpu=amd:$t --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$WORK/k14.fsc" \
            2> "$d/err.txt" || fail "k14.fsc did not compile (-$o, $t): $(grep -v '^===\|^BB\|^    ' "$d/err.txt" | head -n 3)"
    done
done
d="$WORK/all"
mkdir -p "$d"
gpus="$(for t in $ALL_AMD; do printf 'amd:%s,' "$t"; done)"
"$FICSHC" -O2 -I "$ROOT" --gpu="${gpus%,}" --gpu-emit-only --gpu-emit-dir="$d" "$WORK/k14.fsc" 2> "$d/err.txt" ||
    fail "k14.fsc did not compile for every AMD target: $(head -n 3 "$d/err.txt")"
python3 -I - "$WORK" "$SIM_TARGETS" << 'PY'
import os, re, sys
work, targets = sys.argv[1], sys.argv[2].split()
G9 = {"sub": "sub_x2", "umin": "umin_x2", "smin": "smin_x2", "umax": "umax_x2", "smax": "smax_x2", "and": "and_x2",
      "or": "or_x2", "xor": "xor_x2", "add": "add_x2", "xchg": "swap_x2"}
G11 = {"sub": "sub_u64", "umin": "min_u64", "smin": "min_i64", "umax": "max_u64", "smax": "max_i64", "and": "and_b64",
       "or": "or_b64", "xor": "xor_b64", "add": "add_u64", "xchg": "swap_b64"}
DS = {"sub": "sub_rtn_u64", "umin": "min_rtn_u64", "smin": "min_rtn_i64", "umax": "max_rtn_u64", "smax": "max_rtn_i64",
      "and": "and_rtn_b64", "or": "or_rtn_b64", "xor": "xor_rtn_b64", "add": "add_rtn_u64"}
DS_X = {9: "ds_wrxchg_rtn_b64", 10: "ds_wrxchg_rtn_b64", 11: "ds_storexchg_rtn_b64", 12: "ds_storexchg_rtn_b64"}
for o in ("O0", "O2"):
    for t in targets:
        gen = 9 if t.startswith("gfx9") else 10 if t.startswith("gfx10") else 12 if t.startswith("gfx12") else 11
        gnames = G9 if gen <= 10 else G11
        for k in ("gret", "gnoret", "lret", "lnoret"):
            asm = open(os.path.join(work, o, t, f"{k}.amd-{t}.s")).read()
            mn = [m.group(1) for m in re.finditer(r"^\s+([a-z_0-9]+)\s", asm, re.M)]
            if k.startswith("g"):
                for op, name in gnames.items():  # three sites per op: contended, per lane, scalar operand
                    got = mn.count(f"global_atomic_{name}")
                    assert got >= 3, f"-{o} {t} {k}: {got} global_atomic_{name} (want 3)"
                bad = [x for x in mn if x.startswith("global_atomic_cmpswap") and x not in ("global_atomic_cmpswap", "global_atomic_cmpswap_b32")]
                assert not bad, f"-{o} {t} {k}: 64-bit compare-exchange in the listing: {bad[:3]}"
                rets = [l for l in asm.splitlines() if "global_atomic_" in l and "cmpswap" not in l]
                rtn = re.compile(r"\b(glc|sc0|th:TH_ATOMIC_RETURN)\b")
                assert all(rtn.search(l) for l in rets), f"-{o} {t} {k}: non-returning global atomic in the listing"
            else:
                for op, name in DS.items():
                    got = mn.count(f"ds_{name}")
                    assert got >= 3, f"-{o} {t} {k}: {got} ds_{name} (want 3)"
                assert mn.count(DS_X[gen]) >= 3, f"-{o} {t} {k}: {mn.count(DS_X[gen])} {DS_X[gen]}"
                assert not any(x.startswith("ds_cmpst") for x in mn), f"-{o} {t} {k}: compare-exchange in the listing"
print(f"  ok: gret/gnoret/lret/lnoret compile at -O0/-O2 with native 64-bit atomics on {' '.join(targets)}")
PY
echo "  ok: k14.fsc compiles for all 29 AMD targets (-O2)"

# feature keys: on every AMD target `when gpu_feature == "atomic_i64_global"` / `"atomic_i64_shared"` picks the 64-bit
# code, and that code compiles to the native instructions
cat > "$WORK/when.fsc" << 'FSC'
@kernel(workgroup = [64, 1, 1])
fn wf(out: []global u64, out32: []global u32) {
    @shared var s64: [1]u64
    @shared var s32: [1]u32
    let lx = @local_id_x()
    if lx == 0u32 { s64[0] = 0u64; s32[0] = 0u32 }
    @barrier_workgroup()
    when gpu_feature == "atomic_i64_global" {
        let _ = @atomic_fetch_xor(&out[1], (lx as u64) << 40u64, relaxed)
    } else {
        let _ = @atomic_fetch_xor(&out32[1], lx, relaxed)
    }
    when gpu_feature == "atomic_i64_shared" {
        let _ = @atomic_fetch_max(&s64[0], (lx as u64) << 33u64, relaxed)
    } else {
        let _ = @atomic_fetch_max(&s32[0], lx, relaxed)
    }
    @barrier_workgroup()
    if lx == 0u32 {
        when gpu_feature == "atomic_i64_shared" { out[0] = s64[0] } else { out[0] = s32[0] as u64 }
    }
}
fn main() -> i64 { return 0 }
FSC
for t in $ALL_AMD; do
    d="$WORK/when/$t"
    mkdir -p "$d"
    "$FICSHC" -O2 --gpu=amd:$t --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$WORK/when.fsc" 2> "$d/err.txt" ||
        fail "$t: when.fsc did not compile: $(grep -v '^===\|^BB\|^    ' "$d/err.txt" | head -n 3)"
    grep -Eq "global_atomic_xor_(x2|b64) " "$d/wf.amd-$t.s" || fail "$t: atomic_i64_global did not select the 64-bit xor"
    grep -q "ds_max_rtn_u64 " "$d/wf.amd-$t.s" || fail "$t: atomic_i64_shared did not select the 64-bit max"
    ! grep -Eq "global_atomic_xor(_b32)? |ds_max_rtn_u32 " "$d/wf.amd-$t.s" || fail "$t: the 32-bit fallback was compiled"
done
echo "  ok: atomic_i64_global / atomic_i64_shared select native 64-bit xor / max on all 29 AMD targets"

if gpu_tool llvm "simulator / verify_amd_hsaco / llvm-objdump K14 checks"; then
    # 2. exact in the simulator
    python3 -I - "$ROOT/tools" "$ROOT/tests/gpu" "$WORK" "$SIM_TARGETS" << 'PY'
import os, struct, sys
tools, lib, work = sys.argv[1:4]
targets = sys.argv[4].split()
sys.path.insert(0, tools)
sys.path.insert(0, lib)
import run_gpu_isa_sim as R
import sim_amd_hsaco as S
import k14_atomics64_lib as L
parsed = {}
parse = S.parse_hsaco
def parse_once(path):
    if path not in parsed:
        parsed[path] = parse(path)
    return parsed[path]
S.parse_hsaco = parse_once
src, srci, m0, mi0 = L.inputs()
EE = 0xEEEEEEEEEEEEEEEE
def pk(vals):
    return struct.pack(f"<{len(vals)}Q", *vals)
for o in ("O0", "O2"):
    for t in targets:
        h = os.path.join(work, o, t, "gret.hsaco")
        for kname in ("gret", "gnoret", "lret", "lnoret"):
            mem = S.SimMemory(high_addr=True)
            lds = kname.startswith("l")
            pm = mem.alloc(L.NM * 8, pk([EE] * L.NM if lds else m0), tag="m")
            pmi = mem.alloc(L.NMI * 8, pk([EE] * L.NMI if lds else mi0), tag="mi")
            pr = mem.alloc(L.NR * 8, pk([EE] * L.NR), tag="r")
            pri = mem.alloc(L.NRI * 8, pk([EE] * L.NRI), tag="ri")
            ps = mem.alloc(L.NSRC * 8, pk(src), tag="src")
            psi = mem.alloc(L.NSRCI * 8, pk(srci), tag="srci")
            p_trap = mem.alloc(64, b"\0" * 64, tag="trap")
            args = (R.pack_slice(pm, L.NM) + R.pack_slice(pmi, L.NMI) + R.pack_slice(pr, L.NR) +
                    R.pack_slice(pri, L.NRI) + R.pack_slice(ps, L.NSRC) + R.pack_slice(psi, L.NSRCI))
            if lds:
                pi0 = mem.alloc(L.NM * 8, pk(m0), tag="init")
                pii0 = mem.alloc(L.NMI * 8, pk(mi0), tag="initi")
                args += R.pack_slice(pi0, L.NM) + R.pack_slice(pii0, L.NMI)
            args += struct.pack("<Qq", L.N_PARAM, L.NI_PARAM)
            R.run_bin("amd", h, kname, (2, 1, 1), (64, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
            trap = struct.unpack("<8I", mem.read_bytes(p_trap, 32))
            assert trap[0] == 0, f"-{o} {t} {kname}: unexpected trap {trap[:4]}"
            rd = lambda p, n: list(struct.unpack(f"<{n}Q", mem.read_bytes(p, n * 8)))
            try:
                L.check(kname, rd(pm, L.NM), rd(pmi, L.NMI), rd(pr, L.NR), rd(pri, L.NRI))
            except AssertionError as e:
                raise AssertionError(f"-{o} {t}: {e}") from None
print(f"  ok: gret/gnoret/lret/lnoret exact in the simulator on {' '.join(targets)} (-O0/-O2)")
PY
    # 3. verifier + llvm-objdump
    for o in O0 O2; do
        for t in $SIM_TARGETS; do
            python3 -I "$ROOT/tools/verify_amd_hsaco.py" --mcpu "$t" "$WORK/$o/$t/gret.hsaco" > /dev/null || fail "-$o $t: verify_amd_hsaco"
            python3 -I "$ROOT/tests/tools/gpu_asm_xcheck.py" amd --objdump "$LLVM_OBJDUMP" --listing "$WORK/$o/$t/err.txt" \
                "$WORK/$o/$t/gret.hsaco" > "$WORK/$o/$t/xcheck.txt" ||
                fail "-$o $t: listing differs from llvm-objdump: $(tail -n 3 "$WORK/$o/$t/xcheck.txt")"
        done
    done
    for t in $ALL_AMD; do
        python3 -I "$ROOT/tools/verify_amd_hsaco.py" "$WORK/all/gret.$t.hsaco" > /dev/null || fail "$t: verify_amd_hsaco (all targets)"
    done
    echo "  ok: verify_amd_hsaco passes every code object; --debug-gpu=asm matches llvm-objdump"
fi

# 4. live gfx1101 via ROCr
if gpu_has amd "K14 live AMD 64-bit atomics"; then
    for o in O0 O2; do
        "$FICSHC" -$o -I "$ROOT" --gpu=amd:gfx1101 "$WORK/k14.fsc" -o "$WORK/k14_live_$o" || fail "build k14_live_$o"
        set +e
        FICSH_GPU_BACKEND=amd timeout 60 "$WORK/k14_live_$o" < "$WORK/k14.in" > "$WORK/k14_live_$o.out" 2> "$WORK/k14_live_$o.err"
        rc=$?
        set -e
        [ "$rc" = 0 ] || fail "k14_live_$o on amd exited $rc: $(head -c 400 "$WORK/k14_live_$o.err")"
        python3 -I - "$ROOT/tests/gpu" "$WORK/k14_live_$o.out" "$o" << 'PY' || fail "k14_live_$o: wrong results on gfx1101"
import sys
sys.path.insert(0, sys.argv[1])
import k14_atomics64_lib as L
res = L.parse_live(open(sys.argv[2]).read())
assert sorted(res) == ["gnoret", "gret", "lnoret", "lret"], sorted(res)
for k, (m, mi, r, ri) in res.items():
    try:
        L.check(k, m, mi, r, ri)
    except AssertionError as e:
        print(f"FAIL: -{sys.argv[3]} live gfx1101: {e}", file=sys.stderr)
        sys.exit(1)
PY
    done
    echo "  ok: live gfx1101 (ROCr): gret/gnoret/lret/lnoret match the reference (-O0/-O2)"
fi

gpu_summary
echo "PASS: test_k14_amd_atomics64.sh (K14)"
