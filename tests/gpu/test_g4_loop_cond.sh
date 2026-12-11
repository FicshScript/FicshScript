#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G4: loops whose condition is a short-circuit `&&` / `||`. The header evaluates the first operand and branches into
# the loop; the loop is left where the operands merge. The structurizer now ends such a header with `jmp` to its
# branch, and the AMD backend lowers headers that end in `jmp` and conditional break / continue arms. Before, every
# AMD target died with "ficshc internal error: amdgpu: unlowered GpuPhi in AMD isel" (BASE: "kernel has no reachable
# S_ENDPGM exit"); NVIDIA and Vulkan compiled them.
#
#   1. Every kernel compiles with --debug-gpu=verify at -O0/-O2 for every AMD target, NVIDIA sm_61..sm_90 and
#      Vulkan 1.0-1.4; spirv-val passes (Vulkan 1.0-1.4, -O0..-O3).
#   2. Exact in the AMD simulator (gfx908/90a/942/950/1030/1101/1200) and the NVIDIA simulator (sm_61/70/75/80/89/90)
#      against a Python reference, -O0/-O2; verify_amd_hsaco (also with --listing) and the llvm-objdump cross-check pass.
#   3. Live on gfx1101 (ROCr), hardware Vulkan (under the validation layer when present) and lavapipe (Vulkan
#      1.0/1.2/1.4), -O0/-O2, same reference.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

cat > "$WORK/kern.fsc" << 'FSC'
// The repro: a uniform `&&` condition on a flag assigned in if/else in the body (64-bit value carried out).
@kernel(workgroup = [64, 1, 1])
fn lc_and_uni(m: []global u32, out: []global u64) {
    let i = @global_id_x()
    var cur = m[1] as u64
    var tries = 0u32
    var done = false
    while !done && tries < 1000u32 {
        tries += 1u32
        if tries > 5u32 { done = true } else { cur = cur + 1u64 }
    }
    out[i] = (tries as u64) * 1000000u64 + cur
}

// Divergent `&&`: lanes leave on either operand at different iterations.
@kernel(workgroup = [64, 1, 1])
fn lc_and_div(m: []global u32, out: []global u64) {
    let i = @global_id_x()
    var cur = (m[i] % 97u32) as u64 + 1u64
    var tries = 0u32
    var done = false
    while !done && tries < 40u32 {
        tries += 1u32
        if cur % 7u64 == 3u64 { done = true } else if (cur & 1u64) == 0u64 { cur = cur / 2u64 } else { cur = cur * 3u64 + 1u64 }
    }
    out[i] = (tries as u64) * 1000000u64 + cur
}

// Divergent `||`.
@kernel(workgroup = [64, 1, 1])
fn lc_or_div(m: []global u32, out: []global u64) {
    let i = @global_id_x()
    var a = m[i] % 13u32
    var b = 0u32
    while a > 3u32 || b < (m[i] & 3u32) {
        if a > 0u32 { a -= 1u32 }
        b += 1u32
    }
    out[i] = (a as u64) * 100u64 + b as u64
}

// Condition on two variables assigned in if/else, three operands, a value assigned in the condition's operands' scope.
@kernel(workgroup = [64, 1, 1])
fn lc_ifelse(m: []global u32, out: []global u64) {
    let i = @global_id_x()
    var x = m[i] % 50u32 + 2u32
    var go = true
    var odd = false
    var n = 0u32
    var s = 0u32
    while go && n < 30u32 && (odd || x != 4u32) {
        if (x & 1u32) == 0u32 { x = x / 2u32; go = x > 1u32; odd = false } else { x = 3u32 * x + 1u32; odd = true }
        s += x
        n += 1u32
    }
    out[i] = ((n as u64) << 32u64) | (s as u64)
}

// `&&` loop with a break carrying a value out, and a continue.
@kernel(workgroup = [64, 1, 1])
fn lc_brk(m: []global u32, out: []global u64) {
    let i = @global_id_x()
    var k = 0u32
    var v = 7u32
    var hit = false
    while !hit && k < (m[i] % 9u32) + 3u32 {
        k += 1u32
        if (k + i) % 5u32 == 0u32 { v = k * 11u32; break }
        if (k & 1u32) == 1u32 { continue }
        v = v + k
        hit = v > (m[i] % 40u32)
    }
    out[i] = (v as u64) * 1000u64 + k as u64
}

// Nested `&&` / `||` loops with break and continue in both.
@kernel(workgroup = [64, 1, 1])
fn lc_nested(m: []global u32, out: []global u64) {
    let i = @global_id_x()
    var acc = 0u32
    var k = 0u32
    var ok = true
    while ok && k < (m[i] % 5u32) + 1u32 {
        var j = 0u32
        var found = false
        while !found && (j < 10u32 || acc == 0u32) {
            j += 1u32
            if (j * (k + 1u32) + m[i]) % 4u32 == 0u32 { found = true }
            if j == 7u32 { continue }
            if j > 12u32 { break }
            acc += j
        }
        if acc > 200u32 { ok = false }
        k += 1u32
        if k == 3u32 && m[i] % 2u32 == 0u32 { break }
    }
    out[i] = (acc as u64) * 10u64 + k as u64
}
FSC

KERNELS="lc_and_uni lc_and_div lc_or_div lc_ifelse lc_brk lc_nested"
N=128

# reference and inputs
cat > "$WORK/ref.py" << 'PY'
import struct
N = 128
M = [(i * 2654435761 + 12345) & 0xFFFFFFFF for i in range(N)]

def ref(k):
    out = []
    for i in range(N):
        m = M[i]
        if k == "lc_and_uni":
            cur, tries, done = M[1], 0, False
            while not done and tries < 1000:
                tries += 1
                if tries > 5: done = True
                else: cur += 1
            out.append(tries * 1000000 + cur)
        elif k == "lc_and_div":
            cur, tries, done = m % 97 + 1, 0, False
            while not done and tries < 40:
                tries += 1
                if cur % 7 == 3: done = True
                elif cur & 1 == 0: cur //= 2
                else: cur = cur * 3 + 1
            out.append(tries * 1000000 + cur)
        elif k == "lc_or_div":
            a, b = m % 13, 0
            while a > 3 or b < (m & 3):
                if a > 0: a -= 1
                b += 1
            out.append(a * 100 + b)
        elif k == "lc_ifelse":
            x, go, odd, n, s = m % 50 + 2, True, False, 0, 0
            while go and n < 30 and (odd or x != 4):
                if x & 1 == 0: x //= 2; go = x > 1; odd = False
                else: x = (3 * x + 1) & 0xFFFFFFFF; odd = True
                s = (s + x) & 0xFFFFFFFF
                n += 1
            out.append((n << 32) | s)
        elif k == "lc_brk":
            kk, v, hit = 0, 7, False
            while not hit and kk < m % 9 + 3:
                kk += 1
                if (kk + i) % 5 == 0: v = kk * 11; break
                if kk & 1 == 1: continue
                v += kk
                hit = v > m % 40
            out.append(v * 1000 + kk)
        elif k == "lc_nested":
            acc, kk, ok = 0, 0, True
            while ok and kk < m % 5 + 1:
                j, found = 0, False
                while not found and (j < 10 or acc == 0):
                    j += 1
                    if ((j * (kk + 1) + m) & 0xFFFFFFFF) % 4 == 0: found = True
                    if j == 7: continue
                    if j > 12: break
                    acc += j
                if acc > 200: ok = False
                kk += 1
                if kk == 3 and m % 2 == 0: break
            out.append(acc * 10 + kk)
        else:
            raise KeyError(k)
    return out
PY

# host program: inputs from the kernel launch order, prints every result
python3 -I - "$WORK" "$KERNELS" << 'PY'
import sys
work, ks = sys.argv[1], sys.argv[2].split()
sys.path.insert(0, work)
import ref
lines = ["import std.io", "import std.gpu", "", open(f"{work}/kern.fsc").read(), "fn main() -> i64 {",
         "    var dev = gpu_init(0)",
         '    if !gpu_is_valid(&dev) { io_eprintln("SKIP: no GPU device"); return 77 }',
         "    defer gpu_shutdown(&dev)", "    var q = gpu_queue(&dev)",
         f"    var hm: [{ref.N}]u32", f"    var ho: [{ref.N}]u64"]
for i, v in enumerate(ref.M):
    lines.append(f"    hm[{i}] = {v}u32")
lines += [f"    var dm = gpu_alloc[u32](&dev, {ref.N}); defer gpu_free(&dev, &dm)",
          f"    var dout = gpu_alloc[u64](&dev, {ref.N}); defer gpu_free(&dev, &dout)",
          "    if gpu_upload(&q, &dm, hm[..]) != GPU_OK { return 2 }",
          "    let cfg = GpuLaunchCfg { grid: Dim3 { x: 2u32, y: 1u32, z: 1u32 }, "
          "workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }"]
for k in ks:
    lines += [f"    if @gpu_launch(&q, cfg, {k}, gpu_slice(&dm), gpu_slice(&dout)) != GPU_OK {{ return 3 }}",
              "    if gpu_download(&q, ho[..], &dout) != GPU_OK { return 4 }",
              f'    io_print("K {k}"); io_println("")',
              f"    for t in 0..{ref.N} {{ io_print_hex(ho[t]); io_println(\"\") }}"]
lines += ["    return 0", "}", ""]
open(f"{work}/live.fsc", "w").write("\n".join(lines))
PY

check_live() { # check_live <output file> <what>
    python3 -I - "$WORK" "$1" "$2" << 'PY'
import sys
work, path, what = sys.argv[1:4]
sys.path.insert(0, work)
import ref
res, cur = {}, None
for line in open(path):
    line = line.strip()
    if line.startswith("K "):
        cur = line[2:]; res[cur] = []
    elif line and cur:
        res[cur].append(int(line, 16))
for k in ("lc_and_uni", "lc_and_div", "lc_or_div", "lc_ifelse", "lc_brk", "lc_nested"):
    want = ref.ref(k)
    got = res.get(k)
    if got != want:
        bad = [t for t in range(ref.N) if got is None or t >= len(got) or got[t] != want[t]]
        print(f"FAIL: {what} {k}: {len(bad)} lanes wrong, first lane {bad[0]}: got "
              f"{'none' if got is None or bad[0] >= len(got) else got[bad[0]]} want {want[bad[0]]}", file=sys.stderr)
        sys.exit(1)
PY
}

SIM_AMD="gfx908 gfx90a gfx942 gfx950 gfx1030 gfx1101 gfx1200"
ALL_AMD="gfx908 gfx90a gfx942 gfx950 gfx1010 gfx1011 gfx1012 gfx1013 gfx1030 gfx1031 gfx1032 gfx1033 gfx1034 gfx1035
gfx1036 gfx1100 gfx1101 gfx1102 gfx1103 gfx1150 gfx1151 gfx1152 gfx1153 gfx1200 gfx1201 gfx10-1-generic
gfx10-3-generic gfx11-generic gfx12-generic"
SIM_NV="sm_61 sm_70 sm_75 sm_80 sm_89 sm_90"
VKS="1.0 1.1 1.2 1.3 1.4"

# 1. compile with the IR verifier everywhere
gpus="$(for t in $ALL_AMD; do printf 'amd:%s,' "$t"; done)$(for t in $SIM_NV; do printf 'nvidia:%s,' "$t"; done)"
gpus="$gpus$(for v in $VKS; do printf 'vulkan:%s,' "$v"; done)"
for o in O0 O2; do
    d="$WORK/all$o"
    mkdir -p "$d"
    "$FICSHC" -$o --gpu="${gpus%,}" --debug-gpu=verify --gpu-emit-only --gpu-emit-dir="$d" "$WORK/kern.fsc" > "$d/err.txt" 2>&1 ||
        fail "kern.fsc did not compile (-$o): $(grep -v 'gpu-verify' "$d/err.txt" | head -n 3)"
done
echo "  ok: every kernel compiles with --debug-gpu=verify for all 29 AMD targets, $SIM_NV and Vulkan 1.0-1.4 (-O0/-O2)"

if gpu_tool spirv "spirv-val of the G4 loop-condition kernels"; then
    for o in O0 O1 O2 O3; do
        d="$WORK/vk$o"
        mkdir -p "$d"
        "$FICSHC" -$o --gpu="$(for v in $VKS; do printf 'vulkan:%s,' "$v"; done | sed 's/,$//')" --gpu-emit-only \
            --gpu-emit-dir="$d" "$WORK/kern.fsc" 2> "$d/err.txt" || fail "Vulkan compile (-$o): $(head -n 3 "$d/err.txt")"
        for v in $VKS; do
            for k in $KERNELS; do
                spirv-val --target-env "vulkan$v" "$d/$k.vk${v/./}.spv" > "$d/val.txt" 2>&1 ||
                    fail "-$o vulkan:$v $k: spirv-val: $(head -n 3 "$d/val.txt")"
            done
        done
    done
    echo "  ok: spirv-val passes every kernel for Vulkan 1.0-1.4 (-O0..-O3)"
fi

# 2. simulators
if gpu_tool llvm "AMD / NVIDIA simulator checks of the G4 loop-condition kernels"; then
    python3 -I - "$ROOT/tools" "$FICSHC" "$WORK" "$SIM_AMD" "$SIM_NV" "$KERNELS" << 'PY'
import multiprocessing, os, struct, sys
tools, ficshc, work = sys.argv[1:4]
amd, nv, ks = sys.argv[4].split(), sys.argv[5].split(), sys.argv[6].split()
sys.path.insert(0, tools)
sys.path.insert(0, work)
import ref
src = os.path.join(work, "kern.fsc")


def job(a):
    backend, t, opt = a
    import run_gpu_isa_sim as R
    d = os.path.join(work, f"sim_{backend}_{t}_{opt[1:]}")
    b = R.compile_gpu(ficshc, f"{backend}:{t}", src, d, extra_flags=[opt])
    for k in ks:
        mem = R.make_mem(backend)
        pm = mem.alloc(ref.N * 4, struct.pack(f"<{ref.N}I", *ref.M), tag="m")
        po = mem.alloc(ref.N * 8, b"\xEE" * (ref.N * 8), tag="out")
        p_trap = mem.alloc(64, b"\0" * 64, tag="trap")
        R.run_bin(backend, b, k, (2, 1, 1), (64, 1, 1), mem, R.pack_slice(pm, ref.N) + R.pack_slice(po, ref.N),
                  trap_addr=p_trap, has_traps=True)
        got = list(struct.unpack(f"<{ref.N}Q", mem.read_bytes(po, ref.N * 8)))
        want = ref.ref(k)
        if got != want:
            bad = [i for i in range(ref.N) if got[i] != want[i]]
            return f"{backend}:{t} {opt} {k}: {len(bad)} lanes wrong, lane {bad[0]} got {got[bad[0]]} want {want[bad[0]]}"
    return None


jobs = [(be, t, o) for be, tgts in (("amd", amd), ("nvidia", nv)) for t in tgts for o in ("-O0", "-O2")]
workers = max(1, min(8, len(os.sched_getaffinity(0))))
with multiprocessing.get_context("fork").Pool(workers) as pool:
    errs = sorted(e for e in pool.imap_unordered(job, jobs) if e)
if errs:
    print("FAIL: " + "\n      ".join(errs[:8]), file=sys.stderr)
    sys.exit(1)
print(f"  ok: every kernel exact in the AMD simulator ({' '.join(amd)}) and the NVIDIA simulator ({' '.join(nv)}), -O0/-O2")
PY
    for o in O0 O2; do
        for t in $SIM_AMD; do
            h="$(ls "$WORK/sim_amd_${t}_$o"/*.hsaco | head -n 1)"
            python3 -I "$ROOT/tools/verify_amd_hsaco.py" --mcpu "$t" "$h" > /dev/null || fail "-$o $t: verify_amd_hsaco"
        done
        for t in $ALL_AMD; do
            python3 -I "$ROOT/tools/verify_amd_hsaco.py" "$WORK/all$o/lc_and_uni.$t.hsaco" > /dev/null || fail "-$o $t: verify_amd_hsaco (all targets)"
        done
    done
    for t in gfx908 gfx1101 gfx1200; do
        d="$WORK/x$t"
        mkdir -p "$d"
        "$FICSHC" -O2 --gpu=amd:$t --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$WORK/kern.fsc" 2> "$d/err.txt" || fail "asm $t"
        python3 -I "$ROOT/tools/verify_amd_hsaco.py" --listing "$d/err.txt" "$d/lc_and_uni.hsaco" > /dev/null ||
            fail "$t: verify_amd_hsaco --listing"
        python3 -I "$ROOT/tests/tools/gpu_asm_xcheck.py" amd --objdump "$LLVM_OBJDUMP" --listing "$d/err.txt" \
            "$d/lc_and_uni.hsaco" > "$d/xcheck.txt" || fail "$t: listing differs from llvm-objdump: $(tail -n 3 "$d/xcheck.txt")"
    done
    echo "  ok: verify_amd_hsaco passes every code object (with --listing on gfx908/1101/1200); --debug-gpu=asm matches llvm-objdump"
fi

# 3. live
live() { # live <backend> <binary> <what> [env...]
    local be="$1" bin="$2" what="$3" rc
    shift 3
    set +e
    env FICSH_GPU_BACKEND="$be" "$@" timeout 60 "$bin" > "$WORK/live.out" 2> "$WORK/live.err"
    rc=$?
    set -e
    [ "$rc" = 0 ] || fail "$what exited $rc: $(head -c 400 "$WORK/live.err")"
    ! grep -qE "VUID-|validation error" "$WORK/live.err" || fail "$what: validation messages: $(head -c 400 "$WORK/live.err")"
    check_live "$WORK/live.out" "$what" || fail "$what: wrong results"
}
need_live=0
gpu_has amd "G4 loop conditions live on ROCr" && need_live=1
HAVE_VK=0; gpu_has vulkan "G4 loop conditions live on hardware Vulkan" && HAVE_VK=1
VAL=0; [ "$HAVE_VK" = 1 ] && gpu_has vulkan "G4 loop conditions under the Vulkan validation layer" validate && VAL=1
HAVE_LVP=0; gpu_has lavapipe "G4 loop conditions live on lavapipe" && HAVE_LVP=1
for o in O0 O2; do
    if [ "$need_live" = 1 ] || [ "$HAVE_VK" = 1 ] || [ "$HAVE_LVP" = 1 ]; then
        "$FICSHC" -$o --gpu=amd:gfx1101,vulkan:1.0,vulkan:1.2,vulkan:1.4 "$WORK/live.fsc" -o "$WORK/live_$o" || fail "build live_$o"
    fi
    [ "$need_live" = 1 ] && live amd "$WORK/live_$o" "-$o live gfx1101"
    for v in 1.0 1.2 1.4; do
        [ "$HAVE_VK" = 1 ] && live vulkan "$WORK/live_$o" "-$o live hardware Vulkan $v" FICSH_GPU_VK_VERSION=$v FICSH_GPU_VK_VALIDATE=$VAL
        [ "$HAVE_LVP" = 1 ] && live lavapipe "$WORK/live_$o" "-$o live lavapipe Vulkan $v" FICSH_GPU_VK_VERSION=$v
    done
done
[ "$need_live" = 1 ] && echo "  ok: live gfx1101 (ROCr): every kernel exact (-O0/-O2)"
[ "$HAVE_VK" = 1 ] && echo "  ok: live hardware Vulkan: every kernel exact on Vulkan 1.0/1.2/1.4 (-O0/-O2; validation layer: $VAL)"
[ "$HAVE_LVP" = 1 ] && echo "  ok: live lavapipe: every kernel exact on Vulkan 1.0/1.2/1.4 (-O0/-O2)"

gpu_summary
echo "PASS: test_g4_loop_cond.sh (G4)"
