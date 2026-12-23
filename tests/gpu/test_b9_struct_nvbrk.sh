#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# B9 regression test:
# - K9-S1: nested continue inside conditional inside loop (`g8`)
# - K9-S2: nested loops with inner break carrying value into outer loop (`g3`)
# - NV-BRK: divergent loop break must not emit BSSY/BSYNC/SSY/SYNC at non-post-dominating merge (`b1`, `f6`, `f10`, `g5`)

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

SRC="$WORK/b9_suite.fsc"
cat > "$SRC" << 'EOF'
import std.gpu
import std.os

// K9-S1: continue inside a nested if, plus an unconditional update after it
@kernel(workgroup = [64, 1, 1])
fn g8(out: []global u32) {
    let t = @global_id_x()
    var c: u32 = 0u32
    var s: u32 = 0u32
    var i: u32 = 0u32
    while i < 8u32 {
        i += 1u32
        if (t & 1u32) == 0u32 {
            if (i & 3u32) == (t & 3u32) { c = c + 1u32; continue }
        }
        s = s + i
    }
    out[t] = c * 1000u32 + s
}

// K9-S2: nested loops, inner break carries value into outer loop-carried accumulator
@kernel(workgroup = [64, 1, 1])
fn g3(out: []global u32) {
    let t = @global_id_x()
    var tot: u32 = 0u32
    var j: u32 = 0u32
    while j < 3u32 {
        var found: u32 = 77u32
        var i: u32 = 0u32
        while i < 8u32 {
            if ((t + j * 3u32) & 7u32) == i { found = i; break }
            i += 1u32
        }
        tot = tot * 100u32 + found
        j += 1u32
    }
    out[t] = tot
}

// NV-BRK minimal divergent break
@kernel(workgroup = [64, 1, 1])
fn b1(out: []global u32) {
    let t = @global_id_x()
    var i: u32 = 0u32
    while i < 8u32 {
        if (t & 7u32) == i { break }
        i += 1u32
    }
    out[t] = i
}

// F6: divergent break carrying a value out of loop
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

// F10: divergent break and continue in same loop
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

// G5: uniform loop bound with divergent break, value used after loop
@kernel(workgroup = [64, 1, 1])
fn g5(out: []global u32, n: u32) {
    let t = @global_id_x()
    var last: u32 = 0u32
    var i: u32 = 0u32
    while i < n {
        last = last + i
        if last > t { break }
        i += 1u32
    }
    out[t] = last * 1000u32 + i
}

fn check_out(code: i64, got: []const u32, exp: []const u32) -> i64 {
    var i: i64 = 0
    while i < got.len {
        if got[i] != exp[i] { return code }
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
    var h_out: [128]u32
    var h_exp: [128]u32
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 2u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    var fails: i64 = 0

    let lg8 = @gpu_launch(&q, cfg, g8, gpu_slice[u32](&d_out))
    if lg8 != GPU_OK { return 1 }
    let _ = gpu_download[u32](&q, h_out[..], &d_out)
    for t in 0..n {
        let tu = t as u32
        var c: u32 = 0u32; var s: u32 = 0u32; var i: u32 = 0u32
        while i < 8u32 {
            i += 1u32
            if (tu & 1u32) == 0u32 && (i & 3u32) == (tu & 3u32) { c += 1u32; continue }
            s += i
        }
        h_exp[t] = c * 1000u32 + s
    }
    fails = check_out(108, h_out[..], h_exp[..])
    if fails != 0 { return fails }

    let lg3 = @gpu_launch(&q, cfg, g3, gpu_slice[u32](&d_out))
    if lg3 != GPU_OK { return 2 }
    let _ = gpu_download[u32](&q, h_out[..], &d_out)
    for t in 0..n {
        let tu = t as u32
        var tot: u32 = 0u32; var j: u32 = 0u32
        while j < 3u32 {
            var found: u32 = 77u32; var i: u32 = 0u32
            while i < 8u32 {
                if ((tu + j * 3u32) & 7u32) == i { found = i; break }
                i += 1u32
            }
            tot = tot * 100u32 + found
            j += 1u32
        }
        h_exp[t] = tot
    }
    fails = check_out(103, h_out[..], h_exp[..])
    if fails != 0 { return fails }

    let lb1 = @gpu_launch(&q, cfg, b1, gpu_slice[u32](&d_out))
    if lb1 != GPU_OK { return 3 }
    let _ = gpu_download[u32](&q, h_out[..], &d_out)
    for t in 0..n { h_exp[t] = (t as u32) & 7u32 }
    fails = check_out(101, h_out[..], h_exp[..])
    if fails != 0 { return fails }

    let lg5 = @gpu_launch(&q, cfg, g5, gpu_slice[u32](&d_out), 20u32)
    if lg5 != GPU_OK { return 4 }
    let _ = gpu_download[u32](&q, h_out[..], &d_out)
    for t in 0..n {
        let tu = t as u32
        var last: u32 = 0u32; var i: u32 = 0u32
        while i < 20u32 {
            last += i
            if last > tu { break }
            i += 1u32
        }
        h_exp[t] = last * 1000u32 + i
    }
    fails = check_out(105, h_out[..], h_exp[..])
    if fails != 0 { return fails }

    return 0
}
EOF

# 1. --debug-gpu=verify at -O0 and -O2 across AMD, NVIDIA, and Vulkan
for tgt in amd:gfx1101 amd:gfx942 nvidia:sm_61 nvidia:sm_70 nvidia:sm_89 nvidia:sm_90 vulkan:1.4; do
    for opt in -O0 -O2; do
        mkdir -p "$WORK/ver_${tgt//:/_}_${opt#-}"
        "$FICSHC" "$opt" "--gpu=$tgt" --debug-gpu=verify --gpu-emit-only "--gpu-emit-dir=$WORK/ver_${tgt//:/_}_${opt#-}" "$SRC" >/dev/null 2>"$WORK/ver_err.txt" || {
            cat "$WORK/ver_err.txt" >&2
            exit 1
        }
    done
done
echo "  ok: --debug-gpu=verify passed across AMD, NV sm_61..sm_90, vulkan:1.4 (-O0 and -O2)"

# 2. spirv-val at -O0..-O3
if gpu_tool spirv "spirv-val on B9 suite (-O0..-O3)"; then
    for opt in -O0 -O1 -O2 -O3; do
        d="$WORK/spv_${opt#-}"
        mkdir -p "$d"
        "$FICSHC" "$opt" --gpu=vulkan:1.4 --gpu-emit-only "--gpu-emit-dir=$d" "$SRC"
        for k in g8 g3 b1 f6 f10 g5; do
            spirv-val --target-env vulkan1.4 "$d/${k}.spv" >/dev/null
        done
    done
    echo "  ok: spirv-val passed g8, g3, b1, f6, f10, g5 at -O0..-O3"
fi

# 3. ISA simulator verification on AMD and NVIDIA (Pascal..Hopper)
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
    if k == "g8":
        for t in range(N):
            c = s = i = 0
            while i < 8:
                i += 1
                if (t & 1) == 0 and (i & 3) == (t & 3):
                    c += 1
                    continue
                s += i
            res.append(c * 1000 + s)
    elif k == "g3":
        for t in range(N):
            tot = 0
            for j in range(3):
                found = 77
                i = 0
                while i < 8:
                    if ((t + j * 3) & 7) == i:
                        found = i
                        break
                    i += 1
                tot = tot * 100 + found
            res.append(tot)
    elif k == "b1":
        for t in range(N):
            i = 0
            while i < 8:
                if (t & 7) == i: break
                i += 1
            res.append(i)
    elif k == "f6":
        for t in range(N):
            x = 99; i = 0
            while i < 8:
                if (t & 7) == i: x = i * 10; break
                i += 1
            res.append(x + i)
    elif k == "f10":
        for t in range(N):
            s = i = 0
            while i < 10:
                i += 1
                if (i % 3) == (t % 3): continue
                if i > (t & 15): break
                s += i
            res.append(s * 16 + i)
    elif k == "g5":
        n = 20
        for t in range(N):
            last = i = 0
            while i < n:
                last += i
                if last > t: break
                i += 1
            res.append(last * 1000 + i)
    else:
        raise KeyError(k)
    return res

ks = ["g8", "g3", "b1", "f6", "f10", "g5"]
for backend, tgt in (("amd", "gfx1101"), ("amd", "gfx942"),
                     ("nvidia", "sm_61"), ("nvidia", "sm_70"), ("nvidia", "sm_89"), ("nvidia", "sm_90")):
    for opt in ("-O2", "-O0"):
        d = os.path.join(work, f"sim_{backend}_{tgt}_{opt[1:]}")
        bpath = R.compile_gpu(ficshc, f"{backend}:{tgt}", src, d, extra_flags=[opt])
        for k in ks:
            mem = R.make_mem(backend)
            p_out = mem.alloc(N * 4, tag="out")
            p_trap = mem.alloc(64, b"\x00" * 64, tag="trap")
            args = R.pack_slice(p_out, N)
            if k == "g5":
                args += struct.pack("<I", 20)
            R.run_bin(backend, bpath, k, GRID, BLK, mem, args, trap_addr=p_trap, has_traps=True)
            got = list(struct.unpack(f"<{N}I", mem.read_bytes(p_out, N * 4)))
            exp = oracle(k)
            assert got == exp, f"{backend}:{tgt} {opt} {k} mismatch:\n  got={got[:16]}\n  exp={exp[:16]}"
    print(f"  ok: {backend}:{tgt} passed all 6 B9 kernels at -O2 and -O0 (128 lanes)")
PY

# 4. Live GPU execution (AMD native / Vulkan / lavapipe)
"$FICSHC" -O2 --gpu=amd:gfx1101,vulkan:1.4 "$SRC" -o "$WORK/b9_live_bin"
"$WORK/b9_live_bin"
for pair in "amd:native AMD" "vulkan:Vulkan hardware" "lavapipe:lavapipe"; do
    bk="${pair%%:*}"; nm="${pair#*:}"
    if gpu_has "$bk" "live B9 suite ($nm)"; then
        FICSH_GPU_BACKEND="$bk" "$WORK/b9_live_bin"
        echo "  ok: live B9 suite passed on $nm ($bk)"
    fi
done

gpu_summary
