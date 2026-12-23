#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# K9 (B8) regression suite: loop-carried GpuPhi lowering on AMD, unroller interior GpuPhi cloning,
# loop-header back-edge divergence propagation, and unconditional GPU SSA verification.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

SRC="$WORK/k9_suite.fsc"
cat > "$SRC" << 'EOF'
import std.gpu
import std.os

// F1: loop-carried conditional, divergent condition (cont-block single-arg phi; unrolled at -O2)
@kernel(workgroup = [64, 1, 1])
fn f1(out: []global u32) {
    let t = @global_id_x()
    var bad: u32 = 0u32
    var i: u32 = 0u32
    while i < 4u32 {
        if (t & 7u32) == i { bad = 1u32 }
        i += 1u32
    }
    out[t] = bad
}

// F2: same, uniform condition
@kernel(workgroup = [64, 1, 1])
fn f2(out: []global u32, n: u32) {
    let t = @global_id_x()
    var bad: u32 = 0u32
    var i: u32 = 0u32
    while i < 4u32 {
        if n == i { bad = bad + 7u32 }
        i += 1u32
    }
    out[t] = bad + t
}

// F3: non-constant trip count (never unrolled), divergent conditional accumulate
@kernel(workgroup = [64, 1, 1])
fn f3(out: []global u32, n: u32) {
    let t = @global_id_x()
    var cnt: u32 = 0u32
    var i: u32 = 0u32
    while i < n {
        if ((t + i) % 3u32) == 0u32 { cnt = cnt + i }
        i += 1u32
    }
    out[t] = cnt
}

// F4: if/else inside loop, both arms assign
@kernel(workgroup = [64, 1, 1])
fn f4(out: []global u32) {
    let t = @global_id_x()
    var x: u32 = t
    var i: u32 = 0u32
    while i < 6u32 {
        if ((t >> i) & 1u32) == 1u32 { x = x + 3u32 } else { x = x * 2u32 }
        i += 1u32
    }
    out[t] = x
}

// F5: nested divergence inside the loop
@kernel(workgroup = [64, 1, 1])
fn f5(out: []global u32) {
    let t = @global_id_x()
    var a: u32 = 0u32
    var b: u32 = 0u32
    var i: u32 = 0u32
    while i < 5u32 {
        if t > i {
            if (t & 1u32) == 1u32 { a = a + 1u32 } else { b = b + 2u32 }
        }
        i += 1u32
    }
    out[t] = a * 100u32 + b
}

// F6: break carrying a value out of the loop
@kernel(workgroup = [64, 1, 1])
fn f6(out: []global u32) {
    let t = @global_id_x()
    var x: u32 = 99u32
    var i: u32 = 0u32
    while i < 8u32 {
        if (t & 7u32) == i { x = i * 10u32; break }
        i += 1u32
    }
    out[t] = x + i
}

// F7: continue skipping an update
@kernel(workgroup = [64, 1, 1])
fn f7(out: []global u32) {
    let t = @global_id_x()
    var acc: u32 = 0u32
    var i: u32 = 0u32
    while i < 6u32 {
        i += 1u32
        if ((t + i) & 1u32) == 0u32 { continue }
        acc = acc + i
    }
    out[t] = acc
}

// F8: nested loops, inner loop-carried conditional
@kernel(workgroup = [64, 1, 1])
fn f8(out: []global u32) {
    let t = @global_id_x()
    var tot: u32 = 0u32
    var j: u32 = 0u32
    while j < 3u32 {
        var hit: u32 = 0u32
        var i: u32 = 0u32
        while i < 4u32 {
            if ((t + j) & 3u32) == i { hit = i + 1u32 }
            i += 1u32
        }
        tot = tot * 5u32 + hit
        j += 1u32
    }
    out[t] = tot
}

// F9: two sequential conditionals in the loop body
@kernel(workgroup = [64, 1, 1])
fn f9(out: []global u32) {
    let t = @global_id_x()
    var a: u32 = 0u32
    var b: u32 = 1u32
    var i: u32 = 0u32
    while i < 4u32 {
        if (t & 1u32) == (i & 1u32) { a = a + i }
        if (t & 2u32) != 0u32 { b = b * 3u32 }
        i += 1u32
    }
    out[t] = a * 1000u32 + b
}

// F10: break and continue in the same loop, divergent
@kernel(workgroup = [64, 1, 1])
fn f10(out: []global u32) {
    let t = @global_id_x()
    var s: u32 = 0u32
    var i: u32 = 0u32
    while i < 10u32 {
        i += 1u32
        if (i % 3u32) == (t % 3u32) { continue }
        if i > (t & 15u32) { break }
        s = s + i
    }
    out[t] = s * 16u32 + i
}

// F11: f32 accumulate + loop-carried flag + slice load in loop
@kernel(workgroup = [64, 1, 1])
fn f11(out: []global u32, a: []const global f32) {
    let t = @global_id_x()
    var bad: u32 = 0u32
    var acc: f32 = 0.0f32
    var i: u32 = 0u32
    while i < 16u32 {
        let ua = a[(t + i) & 63u32]
        if ua == 3.0f32 { bad = 1u32 }
        acc = acc + ua
        i += 1u32
    }
    out[t] = bad * 100000u32 + (acc as u32)
}

// G1: selection merge that is also a loop preheader/header neighbour
@kernel(workgroup = [64, 1, 1])
fn g1(out: []global u32) {
    let t = @global_id_x()
    var x: u32 = 0u32
    if (t & 1u32) == 1u32 { x = 3u32 }
    while x < 6u32 { x += 1u32 }
    out[t] = x * 10u32 + (t & 1u32)
}

// G2: for-range loop with continue
@kernel(workgroup = [64, 1, 1])
fn g2(out: []global u32) {
    let t = @global_id_x()
    var acc: u32 = 0u32
    for i in 0..7 {
        if ((t as i64 + i) % 3) == 0 { continue }
        acc = acc + (i as u32) * 2u32
    }
    out[t] = acc
}

// G4: if / else-if / else chain inside loop
@kernel(workgroup = [64, 1, 1])
fn g4(out: []global u32) {
    let t = @global_id_x()
    var a: u32 = 1u32
    var i: u32 = 0u32
    while i < 5u32 {
        let r = (t + i) % 3u32
        if r == 0u32 { a = a + 1u32 } else if r == 1u32 { a = a * 2u32 } else { a = a + 10u32 }
        i += 1u32
    }
    out[t] = a
}

// G6: divergent loop exit with conditional inside
@kernel(workgroup = [64, 1, 1])
fn g6(out: []global u32) {
    let t = @global_id_x()
    var odd: u32 = 0u32
    var i: u32 = 0u32
    while i < (t & 15u32) {
        if (i & 1u32) == 1u32 { odd = odd + i }
        i += 1u32
    }
    out[t] = odd
}

// G7: two loop-carried values swapped under a divergent condition
@kernel(workgroup = [64, 1, 1])
fn g7(out: []global u32) {
    let t = @global_id_x()
    var a: u32 = t
    var b: u32 = 1000u32
    var i: u32 = 0u32
    while i < 4u32 {
        if ((t >> i) & 1u32) == 1u32 {
            let tmp = a
            a = b
            b = tmp
        }
        i += 1u32
    }
    out[t] = a * 3u32 + b
}

fn check_out(code: i64, got: []const u32, exp: []const u32) -> i64 {
    var i: i64 = 0
    while i < got.len {
        if got[i] != exp[i] {
            return code
        }
        i += 1
    }
    return 0
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 0 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    let n: i64 = 128
    var d_out = gpu_alloc[u32](&dev, n)
    defer gpu_free[u32](&dev, &d_out)
    var d_a   = gpu_alloc[f32](&dev, 64)
    defer gpu_free[f32](&dev, &d_a)
    var h_out: [128]u32
    var h_exp: [128]u32
    var h_a: [64]f32
    var k: i64 = 0
    while k < 64 {
        h_a[k] = (k % 7) as f32
        k += 1
    }
    let _ = gpu_upload[f32](&q, &d_a, h_a[..])
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 2u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    var fails: i64 = 0

    let l1 = @gpu_launch(&q, cfg, f1, gpu_slice[u32](&d_out))
    if l1 != GPU_OK { return 1 }
    let _ = gpu_download[u32](&q, h_out[..], &d_out)
    for t in 0..n {
        h_exp[t] = 0u32
        if ((t as u32) & 7u32) < 4u32 { h_exp[t] = 1u32 }
    }
    fails = check_out(101, h_out[..], h_exp[..])
    if fails != 0 { return fails }

    let l3 = @gpu_launch(&q, cfg, f3, gpu_slice[u32](&d_out), 9u32)
    if l3 != GPU_OK { return 2 }
    let _ = gpu_download[u32](&q, h_out[..], &d_out)
    for t in 0..n {
        var cnt: u32 = 0u32
        for i in 0..9 { if (((t as u32) + (i as u32)) % 3u32) == 0u32 { cnt += (i as u32) } }
        h_exp[t] = cnt
    }
    fails = check_out(103, h_out[..], h_exp[..])
    if fails != 0 { return fails }

    let l6 = @gpu_launch(&q, cfg, f6, gpu_slice[u32](&d_out))
    if l6 != GPU_OK { return 3 }
    let _ = gpu_download[u32](&q, h_out[..], &d_out)
    for t in 0..n {
        let j = (t as u32) & 7u32
        h_exp[t] = j * 10u32 + j
    }
    fails = check_out(106, h_out[..], h_exp[..])
    if fails != 0 { return fails }

    let l7 = @gpu_launch(&q, cfg, f7, gpu_slice[u32](&d_out))
    if l7 != GPU_OK { return 4 }
    let _ = gpu_download[u32](&q, h_out[..], &d_out)
    for t in 0..n {
        var acc: u32 = 0u32
        for i in 1..7 { if (((t as u32) + (i as u32)) & 1u32) != 0u32 { acc += (i as u32) } }
        h_exp[t] = acc
    }
    fails = check_out(107, h_out[..], h_exp[..])
    if fails != 0 { return fails }

    let l10 = @gpu_launch(&q, cfg, f10, gpu_slice[u32](&d_out))
    if l10 != GPU_OK { return 5 }
    let _ = gpu_download[u32](&q, h_out[..], &d_out)
    for t in 0..n {
        let tu = t as u32
        var s: u32 = 0u32
        var i: u32 = 0u32
        while i < 10u32 {
            i += 1u32
            if (i % 3u32) == (tu % 3u32) { continue }
            if i > (tu & 15u32) { break }
            s += i
        }
        h_exp[t] = s * 16u32 + i
    }
    fails = check_out(110, h_out[..], h_exp[..])
    if fails != 0 { return fails }

    let lf11 = @gpu_launch(&q, cfg, f11, gpu_slice[u32](&d_out), gpu_slice[f32](&d_a))
    if lf11 != GPU_OK { return 6 }
    let _ = gpu_download[u32](&q, h_out[..], &d_out)
    for t in 0..n {
        var bad: u32 = 0u32
        var acc: f32 = 0.0f32
        for i in 0..16 {
            let ua = h_a[(t + i) & 63]
            if ua == 3.0f32 { bad = 1u32 }
            acc += ua
        }
        h_exp[t] = bad * 100000u32 + (acc as u32)
    }
    fails = check_out(111, h_out[..], h_exp[..])
    if fails != 0 { return fails }

    let lg2 = @gpu_launch(&q, cfg, g2, gpu_slice[u32](&d_out))
    if lg2 != GPU_OK { return 7 }
    let _ = gpu_download[u32](&q, h_out[..], &d_out)
    for t in 0..n {
        var acc: u32 = 0u32
        for i in 0..7 { if ((t + i) % 3) != 0 { acc += (i as u32) * 2u32 } }
        h_exp[t] = acc
    }
    fails = check_out(122, h_out[..], h_exp[..])
    if fails != 0 { return fails }

    let lg7 = @gpu_launch(&q, cfg, g7, gpu_slice[u32](&d_out))
    if lg7 != GPU_OK { return 8 }
    let _ = gpu_download[u32](&q, h_out[..], &d_out)
    for t in 0..n {
        var a: u32 = t as u32
        var b: u32 = 1000u32
        for i in 0..4 {
            if (((t as u32) >> (i as u32)) & 1u32) == 1u32 {
                let tmp = a; a = b; b = tmp
            }
        }
        h_exp[t] = a * 3u32 + b
    }
    fails = check_out(127, h_out[..], h_exp[..])
    if fails != 0 { return fails }

    if fails != 0 { return 1 }
    return 0
}
EOF

# 1. --debug-gpu=verify at -O0 and -O2 across AMD, NVIDIA, and Vulkan
for tgt in amd:gfx1101 amd:gfx942 nvidia:sm_89 vulkan:1.4; do
    for opt in -O0 -O2; do
        mkdir -p "$WORK/ver_${tgt//:/_}_${opt#-}"
        "$FICSHC" "$opt" "--gpu=$tgt" --debug-gpu=verify --gpu-emit-only "--gpu-emit-dir=$WORK/ver_${tgt//:/_}_${opt#-}" "$SRC" >/dev/null 2>"$WORK/ver_err.txt" || {
            cat "$WORK/ver_err.txt" >&2
            exit 1
        }
    done
done
echo "  ok: --debug-gpu=verify passed across gfx1101, gfx942, sm_89, vulkan:1.4 (-O0 and -O2)"

# 2. spirv-val across -O0..-O3
if gpu_tool spirv "spirv-val on K9 suite (-O0..-O3)"; then
    for opt in -O0 -O1 -O2 -O3; do
        d="$WORK/spv_${opt#-}"
        mkdir -p "$d"
        "$FICSHC" "$opt" --gpu=vulkan:1.4 --gpu-emit-only "--gpu-emit-dir=$d" "$SRC"
        for k in f1 f2 f3 f4 f5 f6 f7 f8 f9 f10 f11 g1 g2 g4 g6 g7; do
            spirv-val --target-env vulkan1.4 "$d/${k}.spv" >/dev/null
        done
    done
    echo "  ok: spirv-val passed all 16 K9 kernels at -O0..-O3"
fi

# 3. Verify unroller runs cleanly on f1 at -O2 via --debug-gpu=report
mkdir -p "$WORK/rep"
"$FICSHC" -O2 --gpu=amd:gfx1101 --debug-gpu=report --gpu-emit-only "--gpu-emit-dir=$WORK/rep" "$SRC" 2>"$WORK/rep.txt"
grep -q "unrolled=[1-9]" "$WORK/rep.txt"
echo "  ok: --debug-gpu=report confirms loop unrolling ran (unrolled >= 1)"

# 4. ISA simulator verification across AMD gfx1101, AMD gfx942, and NVIDIA sm_89
python3 -I - "$ROOT/tools" "$FICSHC" "$SRC" "$WORK" << 'PY'
import os, struct, sys
tools, ficshc, src, work = sys.argv[1:5]
sys.path.insert(0, tools)
import run_gpu_isa_sim as R

N = 128
GRID = (2, 1, 1)
BLK = (64, 1, 1)

def oracle(k):
    res = []
    if k == "f1":
        for t in range(N):
            bad = 0
            for i in range(4):
                if (t & 7) == i: bad = 1
            res.append(bad)
    elif k == "f2":
        n = 2
        for t in range(N):
            bad = 7 if n < 4 else 0
            res.append(bad + t)
    elif k == "f3":
        n = 9
        for t in range(N):
            res.append(sum(i for i in range(n) if ((t + i) % 3) == 0))
    elif k == "f4":
        for t in range(N):
            x = t
            for i in range(6):
                x = (x + 3) if (((t >> i) & 1) == 1) else (x * 2)
            res.append(x & 0xFFFFFFFF)
    elif k == "f5":
        for t in range(N):
            a = b = 0
            for i in range(5):
                if t > i:
                    if (t & 1) == 1: a += 1
                    else: b += 2
            res.append(a * 100 + b)
    elif k == "f6":
        for t in range(N):
            x = 99
            i = 0
            while i < 8:
                if (t & 7) == i:
                    x = i * 10
                    break
                i += 1
            res.append(x + i)
    elif k == "f7":
        for t in range(N):
            acc = 0
            for i in range(1, 7):
                if ((t + i) & 1) == 0: continue
                acc += i
            res.append(acc)
    elif k == "f8":
        for t in range(N):
            tot = 0
            for j in range(3):
                hit = 0
                for i in range(4):
                    if ((t + j) & 3) == i: hit = i + 1
                tot = tot * 5 + hit
            res.append(tot)
    elif k == "f9":
        for t in range(N):
            a = 0; b = 1
            for i in range(4):
                if (t & 1) == (i & 1): a += i
                if (t & 2) != 0: b *= 3
            res.append(a * 1000 + b)
    elif k == "f10":
        for t in range(N):
            s = 0; i = 0
            while i < 10:
                i += 1
                if (i % 3) == (t % 3): continue
                if i > (t & 15): break
                s += i
            res.append(s * 16 + i)
    elif k == "f11":
        a = [float(idx % 7) for idx in range(64)]
        for t in range(N):
            bad = 0; acc = 0.0
            for i in range(16):
                ua = a[(t + i) & 63]
                if ua == 3.0: bad = 1
                acc += ua
            res.append(bad * 100000 + int(acc))
    elif k == "g1":
        for t in range(N):
            x = 3 if (t & 1) == 1 else 0
            while x < 6: x += 1
            res.append(x * 10 + (t & 1))
    elif k == "g2":
        for t in range(N):
            res.append(sum(i * 2 for i in range(7) if ((t + i) % 3) != 0))
    elif k == "g4":
        for t in range(N):
            a = 1
            for i in range(5):
                r = (t + i) % 3
                if r == 0: a += 1
                elif r == 1: a *= 2
                else: a += 10
            res.append(a)
    elif k == "g6":
        for t in range(N):
            res.append(sum(i for i in range(t & 15) if (i & 1) == 1))
    elif k == "g7":
        for t in range(N):
            a = t; b = 1000
            for i in range(4):
                if ((t >> i) & 1) == 1: a, b = b, a
            res.append(a * 3 + b)
    else:
        raise KeyError(k)
    return res

def run_suite(backend, tgt, opt, kernels):
    d = os.path.join(work, f"sim_{backend}_{tgt}_{opt[1:]}")
    bpath = R.compile_gpu(ficshc, f"{backend}:{tgt}", src, d, extra_flags=[opt])
    for k in kernels:
        mem = R.make_mem(backend)
        p_out = mem.alloc(N * 4, tag="out")
        p_trap = mem.alloc(64, b"\x00" * 64, tag="trap")
        args = R.pack_slice(p_out, N)
        if k == "f2":
            args += struct.pack("<I", 2)
        elif k == "f3":
            args += struct.pack("<I", 9)
        elif k == "f11":
            a_vals = [float(idx % 7) for idx in range(64)]
            p_a = mem.alloc(64 * 4, struct.pack("<64f", *a_vals), tag="a")
            args += R.pack_slice(p_a, 64)
        R.run_bin(backend, bpath, k, GRID, BLK, mem, args, trap_addr=p_trap, has_traps=True)
        got = list(struct.unpack(f"<{N}I", mem.read_bytes(p_out, N * 4)))
        exp = oracle(k)
        assert got == exp, f"{backend}:{tgt} {opt} {k} mismatch:\n  got={got[:16]}\n  exp={exp[:16]}"

all_k = ["f1","f2","f3","f4","f5","f6","f7","f8","f9","f10","f11","g1","g2","g4","g6","g7"]
o0_k = ["f1","f3","f6","f7","f10","g2","g6","g7"]
# Divergent break kernels (f6, f10) on NVIDIA are covered by B9's NV-BRK test once B9 lands.
nv_all_k = ["f1","f2","f3","f4","f5","f7","f8","f9","f11","g1","g2","g4","g6","g7"]
nv_o0_k = ["f1","f3","f7","g2","g6","g7"]
for backend, tgt in (("amd", "gfx1101"), ("amd", "gfx942"), ("nvidia", "sm_89")):
    ks2 = all_k if backend == "amd" else nv_all_k
    ks0 = o0_k if backend == "amd" else nv_o0_k
    run_suite(backend, tgt, "-O2", ks2)
    run_suite(backend, tgt, "-O0", ks0)
    print(f"  ok: {backend}:{tgt} passed {len(ks2)} -O2 + {len(ks0)} -O0 K9 kernels (128 lanes)")
PY

# 5. Live GPU verification (AMD native / Vulkan / lavapipe)
"$FICSHC" -O2 --gpu=amd:gfx1101,vulkan:1.4 "$SRC" -o "$WORK/k9_live_bin"
"$WORK/k9_live_bin"

for pair in "amd:native AMD" "vulkan:Vulkan hardware" "lavapipe:lavapipe"; do
    bk="${pair%%:*}"; nm="${pair#*:}"
    if gpu_has "$bk" "live K9 suite ($nm)"; then
        FICSH_GPU_BACKEND="$bk" "$WORK/k9_live_bin"
        echo "  ok: live K9 suite passed on $nm ($bk)"
    fi
done

gpu_summary
