#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# K17 on AMD: 128-bit SIMD (f32x4, i32x4, u32x4, f64x2, u8x16) in kernels, lane by lane over a 4-VGPR tuple per
# thread. Before, .hadd, '/' and every f64x2 lane operation emitted nothing (an internal "use of potentially
# uninitialized physical VGPR" error, BASE: "GPU MIR verify error [post-RA]"), u8x16 +, -, *, splat and lane reads
# were computed on 32-bit lanes (silent wrong results), u8x16.min/.eq_mask/.eq_mask4 were internal errors, and a lane
# read into a uniform scalar wrote a VGPR instead of the SGPR.
#
#   1. k_f32x4 .. k_u8x16 from tests/gpu/k17_simd_lib.py (every operation on edge and pseudo-random values; global,
#      @shared and private vectors; divergent and loop merges; uniform operands and uniform scalar results) compile
#      at -O0/-O2 for every AMD target.
#   2. Exact in the simulator against the Python reference on gfx908/90a/942/950/1030/1101/1200 (-O0/-O2).
#   3. verify_amd_hsaco passes every code object (with --listing, the code object encodes what the listing names);
#      the --debug-gpu=asm listing matches llvm-objdump.
#   4. Live on gfx1101 via ROCr, same reference, bit for bit (.sqrt is correctly rounded since K18; skipped without
#      a device).
#   5. The f32x4.hadd kernel of the F4 report (proto/F4/repro/y1_simd.fsc) compiles for every AMD target.
#   6. SPIR-V: every kernel (also k_u8x16 and k_u8x16w, u8x16 without u8 scalars) passes spirv-val for Vulkan 1.0-1.4
#      (-O0/-O2). Before, '&|^' on float vectors and the f64x2 constructor were invalid SPIR-V, a vector merged with a
#      guarded load was an invalid OpPhi, a 16-byte @shared store was refused, and u8x16 (G4) was a 64-bit integer:
#      splat, lane reads and hadd were invalid SPIR-V, .min/.eq_mask/.eq_mask4 an internal error.
#   7. The same kernels give the same results on RADV (FICSH_GPU_BACKEND=vulkan) and lavapipe, Vulkan 1.0/1.2/1.4,
#      -O0/-O2, under the SPIR-V precision rules (division and sqrt within 3 ulp, subnormals may be flushed; hadd order,
#      fused fma, u8x16 and everything else exact). Before, f32x4.hadd added in another order than the hosts and AMD,
#      and RADV split .fma into a multiply and an add on Vulkan 1.0-1.3 (no NoContraction). k_u8x16 uses u8 scalars
#      (Int8): on Vulkan 1.0 it runs where the runtime enabled shaderInt8 (G5, VK_KHR_shader_float16_int8; RADV and
#      lavapipe) and must otherwise be refused with GPU_ERR_UNSUPPORTED naming i8; k_u8x16w runs on every version.
#      No validation message on either stream (the validation layer writes to stdout).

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
import k17_simd_lib as L
open(f"{sys.argv[2]}/k17.fsc", "w").write(L.program(u8w=True))
open(f"{sys.argv[2]}/k17vk.fsc", "w").write(L.program(types=L.VK_TYPES, may_refuse=L.VK_I8_TYPES, u8w=True))
open(f"{sys.argv[2]}/k17.in", "wb").write(L.input_bytes())
PY

SIM_TARGETS="gfx908 gfx90a gfx942 gfx950 gfx1030 gfx1101 gfx1200"
ALL_AMD="gfx908 gfx90a gfx942 gfx950 gfx1010 gfx1011 gfx1012 gfx1013 gfx1030 gfx1031 gfx1032 gfx1033 gfx1034 gfx1035
gfx1036 gfx1100 gfx1101 gfx1102 gfx1103 gfx1150 gfx1151 gfx1152 gfx1153 gfx1200 gfx1201 gfx10-1-generic
gfx10-3-generic gfx11-generic gfx12-generic"
gpus="$(for t in $ALL_AMD; do printf 'amd:%s,' "$t"; done)"

# 1. compile
for o in O0 O2; do
    for t in $SIM_TARGETS; do
        d="$WORK/$o/$t"
        mkdir -p "$d"
        "$FICSHC" -$o -I "$ROOT" --gpu=amd:$t --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$WORK/k17.fsc" \
            2> "$d/err.txt" || fail "k17.fsc did not compile (-$o, $t): $(grep -v '^===\|^BB\|^    ' "$d/err.txt" | head -n 3)"
    done
    d="$WORK/all$o"
    mkdir -p "$d"
    "$FICSHC" -$o -I "$ROOT" --gpu="${gpus%,}" --gpu-emit-only --gpu-emit-dir="$d" "$WORK/k17.fsc" 2> "$d/err.txt" ||
        fail "k17.fsc did not compile for every AMD target (-$o): $(head -n 3 "$d/err.txt")"
done
echo "  ok: k_f32x4/k_i32x4/k_u32x4/k_f64x2/k_u8x16 compile at -O0/-O2 for all 29 AMD targets"

cat > "$WORK/y1.fsc" << 'FSC'
@kernel(workgroup = [64, 1, 1])
fn k(f: []global f32) {
    let i = @global_id_x()
    let a = f32x4.splat(1.0f32)
    let b = a + a
    f[i] = f32x4.hadd(b)
}
fn main() -> i64 { return 0 }
FSC
for o in O0 O2; do
    mkdir -p "$WORK/y1$o"
    "$FICSHC" -$o --gpu="${gpus%,}" --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$WORK/y1$o" "$WORK/y1.fsc" \
        2> "$WORK/y1$o/err.txt" || fail "y1.fsc (f32x4.hadd) did not compile (-$o): $(grep -v '^===\|^BB\|^    ' "$WORK/y1$o/err.txt" | head -n 3)"
done
echo "  ok: the F4 f32x4.hadd kernel compiles for all 29 AMD targets (-O0/-O2)"

if gpu_tool llvm "simulator / verify_amd_hsaco / llvm-objdump K17 checks"; then
    # 2. exact in the simulator
    python3 -I - "$ROOT/tools" "$ROOT/tests/gpu" "$WORK" "$SIM_TARGETS" << 'PY'
import os, struct, sys
tools, lib, work = sys.argv[1:4]
targets = sys.argv[4].split()
sys.path.insert(0, tools)
sys.path.insert(0, lib)
import run_gpu_isa_sim as R
import sim_amd_hsaco as S
import k17_simd_lib as L
parsed = {}
parse = S.parse_hsaco
def parse_once(path):
    if path not in parsed:
        parsed[path] = parse(path)
    return parsed[path]
S.parse_hsaco = parse_once
for o in ("O0", "O2"):
    for t in targets:
        h = os.path.join(work, o, t, "k_f32x4.hsaco")
        for ty in L.TYPES:
            mem = S.SimMemory(high_addr=True)
            a, b, c = L.input_raw(ty)
            nr, ns, nm, nq = L.sizes(ty)
            ssz = 8 if ty == "f64x2" else 4
            pa = mem.alloc(len(a), a, tag="a")
            pb = mem.alloc(len(b), b, tag="b")
            pc = mem.alloc(len(c), c, tag="c")
            pr = mem.alloc(nr, b"\xEE" * nr, tag="r")
            ps = mem.alloc(ns, b"\xEE" * ns, tag="s")
            p_trap = mem.alloc(64, b"\0" * 64, tag="trap")
            args = (R.pack_slice(pa, L.NL) + R.pack_slice(pb, L.NL) + R.pack_slice(pc, L.NL) +
                    R.pack_slice(pr, nr // 16) + R.pack_slice(ps, ns // ssz))
            args += struct.pack("<Q", L.NPARAM[ty]) if ty == "f64x2" else struct.pack("<I", L.NPARAM[ty])
            if ty == "u8x16":
                pm = mem.alloc(nm, b"\xEE" * nm, tag="m")
                pq = mem.alloc(nq, b"\xEE" * nq, tag="q")
                args += b"\0" * 4 + R.pack_slice(pm, nm // 4) + R.pack_slice(pq, nq // 8)
            R.run_bin("amd", h, f"k_{ty}", (2, 1, 1), (64, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
            trap = struct.unpack("<8I", mem.read_bytes(p_trap, 32))
            assert trap[0] == 0, f"-{o} {t} k_{ty}: unexpected trap {trap[:4]}"
            try:
                L.check(ty, mem.read_bytes(pr, nr), mem.read_bytes(ps, ns),
                        mem.read_bytes(pm, nm) if ty == "u8x16" else b"",
                        mem.read_bytes(pq, nq) if ty == "u8x16" else b"")
            except AssertionError as e:
                raise AssertionError(f"-{o} {t}: {e}") from None
        # k_u8x16w (no u8 scalars; the kernel Vulkan 1.0 runs too)
        mem = S.SimMemory(high_addr=True)
        a, b, c = L.input_raw("u8x16")
        nr, nq = L.NL * L.U8W_NR * 16, L.NL * L.U8W_NQ * 8
        pa = mem.alloc(len(a), a, tag="a")
        pb = mem.alloc(len(b), b, tag="b")
        pc = mem.alloc(len(c), c, tag="c")
        pr = mem.alloc(nr, b"\xEE" * nr, tag="r")
        pq = mem.alloc(nq, b"\xEE" * nq, tag="q")
        sti = L.u8w_st_input()
        pst = mem.alloc(len(sti), sti, tag="st")
        p_trap = mem.alloc(64, b"\0" * 64, tag="trap")
        args = (R.pack_slice(pa, L.NL) + R.pack_slice(pb, L.NL) + R.pack_slice(pc, L.NL) +
                R.pack_slice(pr, nr // 16) + R.pack_slice(pq, nq // 8) +
                bytes(L.U8W_P) + R.pack_slice(pst, L.NL))
        R.run_bin("amd", h, "k_u8x16w", (2, 1, 1), (64, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
        try:
            L.check_u8w(mem.read_bytes(pr, nr), mem.read_bytes(pq, nq), mem.read_bytes(pst, len(sti)))
        except AssertionError as e:
            raise AssertionError(f"-{o} {t}: {e}") from None
print(f"  ok: k_f32x4/k_i32x4/k_u32x4/k_f64x2/k_u8x16/k_u8x16w exact in the simulator on {' '.join(targets)} (-O0/-O2)")
PY
    # 3. verifier + llvm-objdump
    for o in O0 O2; do
        for t in $SIM_TARGETS; do
            python3 -I "$ROOT/tools/verify_amd_hsaco.py" --mcpu "$t" --listing "$WORK/$o/$t/err.txt" "$WORK/$o/$t/k_f32x4.hsaco" \
                > /dev/null || fail "-$o $t: verify_amd_hsaco --listing"
            python3 -I "$ROOT/tests/tools/gpu_asm_xcheck.py" amd --objdump "$LLVM_OBJDUMP" --listing "$WORK/$o/$t/err.txt" \
                "$WORK/$o/$t/k_f32x4.hsaco" > "$WORK/$o/$t/xcheck.txt" ||
                fail "-$o $t: listing differs from llvm-objdump: $(tail -n 3 "$WORK/$o/$t/xcheck.txt")"
        done
        for t in $ALL_AMD; do
            python3 -I "$ROOT/tools/verify_amd_hsaco.py" "$WORK/all$o/k_f32x4.$t.hsaco" > /dev/null || fail "-$o $t: verify_amd_hsaco (all targets)"
            python3 -I "$ROOT/tools/verify_amd_hsaco.py" "$WORK/y1$o/k.$t.hsaco" > /dev/null || fail "-$o $t: verify_amd_hsaco (y1)"
        done
    done
    echo "  ok: verify_amd_hsaco passes every code object (with --listing on $SIM_TARGETS); --debug-gpu=asm matches llvm-objdump"
fi

# 4. live gfx1101 via ROCr
if gpu_has amd "K17 live AMD SIMD kernels"; then
    for o in O0 O2; do
        "$FICSHC" -$o -I "$ROOT" --gpu=amd:gfx1101 "$WORK/k17.fsc" -o "$WORK/k17_live_$o" || fail "build k17_live_$o"
        set +e
        FICSH_GPU_BACKEND=amd timeout 60 "$WORK/k17_live_$o" < "$WORK/k17.in" > "$WORK/k17_live_$o.out" 2> "$WORK/k17_live_$o.err"
        rc=$?
        set -e
        [ "$rc" = 0 ] || fail "k17_live_$o on amd exited $rc: $(head -c 400 "$WORK/k17_live_$o.err")"
        python3 -I - "$ROOT/tests/gpu" "$WORK/k17_live_$o.out" "$o" << 'PY' || fail "k17_live_$o: wrong results on gfx1101"
import sys
sys.path.insert(0, sys.argv[1])
import k17_simd_lib as L
res = L.parse_live(open(sys.argv[2]).read())
for t in L.TYPES:
    try:
        L.check(t, res[f"{t} r"], res[f"{t} s"], res.get(f"{t} m", b""), res.get(f"{t} q", b""), mode="exact")
    except (AssertionError, KeyError) as e:
        print(f"FAIL: -{sys.argv[3]} live gfx1101 k_{t}: {e}", file=sys.stderr)
        sys.exit(1)
try:
    L.check_u8w(res["u8x16w r"], res["u8x16w q"], res["u8x16w st"])
except (AssertionError, KeyError) as e:
    print(f"FAIL: -{sys.argv[3]} live gfx1101 k_u8x16w: {e}", file=sys.stderr)
    sys.exit(1)
PY
    done
    echo "  ok: live gfx1101 (ROCr): k_f32x4/k_i32x4/k_u32x4/k_f64x2/k_u8x16/k_u8x16w match the reference (-O0/-O2)"
fi

# 6. SPIR-V validation
VKS="1.0 1.1 1.2 1.3 1.4"
if gpu_tool spirv "spirv-val of the K17 Vulkan kernels"; then
    for o in O0 O2; do
        d="$WORK/vk$o"
        mkdir -p "$d"
        "$FICSHC" -$o -I "$ROOT" --gpu="$(for v in $VKS; do printf 'vulkan:%s,' "$v"; done | sed 's/,$//')" --gpu-emit-only \
            --gpu-emit-dir="$d" "$WORK/k17vk.fsc" 2> "$d/err.txt" || fail "k17vk.fsc did not compile for Vulkan (-$o): $(head -n 3 "$d/err.txt")"
        for v in $VKS; do
            for t in f32x4 i32x4 u32x4 f64x2 u8x16 u8x16w; do
                spirv-val --target-env "vulkan$v" "$d/k_$t.vk${v/./}.spv" > "$d/val.txt" 2>&1 ||
                    fail "-$o vulkan:$v k_$t: spirv-val: $(head -n 3 "$d/val.txt")"
            done
        done
    done
    echo "  ok: k_f32x4/k_i32x4/k_u32x4/k_f64x2/k_u8x16/k_u8x16w pass spirv-val for Vulkan 1.0-1.4 (-O0/-O2)"
fi

# 7. live RADV and lavapipe, same reference under the SPIR-V precision rules
vk_live() { # vk_live <backend> <validate 0|1>
    local be="$1" val="$2" o v out
    for o in O0 O2; do
        [ -x "$WORK/k17vk_$o" ] || "$FICSHC" -$o -I "$ROOT" --gpu=vulkan:1.0,vulkan:1.2,vulkan:1.4 "$WORK/k17vk.fsc" \
            -o "$WORK/k17vk_$o" || fail "build k17vk_$o"
        for v in 1.0 1.2 1.4; do
            out="$WORK/k17vk_${be}_${o}_$v"
            set +e
            FICSH_GPU_BACKEND=$be FICSH_GPU_VK_VERSION=$v FICSH_GPU_VK_VALIDATE=$val FICSH_GPU_DEBUG=1 timeout 60 \
                "$WORK/k17vk_$o" < "$WORK/k17.in" > "$out.out" 2> "$out.err"
            rc=$?
            set -e
            [ "$rc" = 0 ] || fail "k17vk_$o on $be Vulkan $v exited $rc: $(head -c 400 "$out.err")"
            # the validation layer writes its messages to stdout
            ! grep -aqiE "VUID-|validation error" "$out.out" "$out.err" ||
                fail "k17vk_$o on $be Vulkan $v: validation messages: $(grep -ahiE -m 2 "VUID-|validation error" "$out.out" "$out.err" | head -c 400)"
            python3 -I - "$ROOT/tests/gpu" "$out.out" "-$o $be Vulkan $v" "$v" "$out.err" << 'PY' || fail "k17vk_$o: wrong results on $be Vulkan $v"
import sys
sys.path.insert(0, sys.argv[1])
import k17_simd_lib as L
text = open(sys.argv[2]).read()
res = L.parse_live(text)
refused = {ln[4:].strip() for ln in text.splitlines() if ln.startswith("U k_")}
for t in L.VK_TYPES:
    if t in L.VK_I8_TYPES and sys.argv[4] == "1.0" and "Vulkan 1.0: no shaderInt8" in open(sys.argv[5]).read():
        # u8 scalars need Int8, which a Vulkan 1.0 device without VK_KHR_shader_float16_int8 lacks: refused, explicitly
        if t not in refused or "requires capability i8" not in open(sys.argv[5]).read():
            print(f"FAIL: {sys.argv[3]} k_{t}: expected the launch to be refused for the i8 capability", file=sys.stderr)
            sys.exit(1)
        continue
    if t in refused:
        print(f"FAIL: {sys.argv[3]} k_{t}: launch refused", file=sys.stderr)
        sys.exit(1)
    try:
        L.check(t, res[f"{t} r"], res[f"{t} s"], res.get(f"{t} m", b""), res.get(f"{t} q", b""), mode="vulkan")
    except (AssertionError, KeyError) as e:
        print(f"FAIL: {sys.argv[3]} k_{t}: {e}", file=sys.stderr)
        sys.exit(1)
try:
    L.check_u8w(res["u8x16w r"], res["u8x16w q"], res["u8x16w st"])
except (AssertionError, KeyError) as e:
    print(f"FAIL: {sys.argv[3]} k_u8x16w: {e}", file=sys.stderr)
    sys.exit(1)
PY
        done
    done
    echo "  ok: live $be: k_f32x4/k_i32x4/k_u32x4/k_f64x2/k_u8x16/k_u8x16w match the reference on Vulkan 1.0/1.2/1.4 (-O0/-O2; k_u8x16 on 1.0 runs with shaderInt8, else refused for i8)"
}
if gpu_has vulkan "K17 live RADV/hardware Vulkan SIMD kernels"; then
    VAL=0
    gpu_has vulkan "K17 Vulkan validation layer" validate && VAL=1
    vk_live vulkan "$VAL"
fi
if gpu_has lavapipe "K17 live lavapipe SIMD kernels"; then
    vk_live lavapipe 0
fi

gpu_summary
echo "PASS: test_k17_amd_simd.sh (K17)"
