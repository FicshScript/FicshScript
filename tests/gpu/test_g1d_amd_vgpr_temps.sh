#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G1d: AMD VGPR spill and copy temps. The VGPR pool, the reload window, the phi copy-cycle temp, the scratch address
# VGPR and the SGPR spill data VGPR come from one map below each kernel's VGPR ceiling (the K1 cap), so they cannot
# overlap. Before, a 2- or 4-VGPR phi copy cycle parked its value at v[top-7..] / v[top-8..] and the copies between
# spill slots of the same cycle went through v[top-8:top-7] (silently clobbering it), reload tuples were packed
# without alignment (odd tuples on gfx90a/gfx942/gfx950: invalid encodings), and the reload window could not hold
# the operands of v_wmma / v_mfma.
#
#   1. v4rot (u32x4 and u64 values rotated in a loop, max_regs = 32), swap2 (u64 swap, max_regs = 32), swapbig (130
#      live u64, no cap) and sgswap (rotated u64 uniforms with SGPR spills) simulate exactly on gfx908/90a/942/950/
#      1030/1101/1200 at -O0 and -O2. Before, v4rot gave 128/128 wrong outputs on every target (BASE too), swap2 128
#      wrong on gfx908/gfx1101 and an invalid odd tuple v[25:26] on gfx942, swapbig 128 wrong (BASE too).
#   2. mma_cap: @coop_mma_16x16x16_f16_f32 under max_regs = 32 with its fragments spilled: compiles (before: "kernel
#      does not fit in VGPR cap" on gfx11/gfx12), the WMMA destination never overlaps A or B, exact in the simulator
#      on gfx942 (MFMA), gfx1101 and gfx1200 (WMMA).
#   3. verify_amd_hsaco passes every code object (it now also rejects operands llvm-objdump marks as invalid
#      registers, such as odd VGPR tuples on gfx90a+).
#   4. Live on gfx1101 via ROCr: v4rot, swap2, swapbig and sgswap (skipped without a device).

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

python3 -I - "$WORK" << 'PY'
import os, sys
work = sys.argv[1]
NB = 130   # swapbig: live u64 values (more than the 256 VGPRs hold)
NU = 50    # sgswap: live u64 uniforms (more than the SGPRs hold)

KERNELS = """@kernel(workgroup = [64, 1, 1], max_regs = 32)
fn v4rot(out: []global u64, data: []const global u64, n: u32) {
    let i = @global_id_x()
    let d0 = data[i & 255u32]
    let d1 = data[(i + 1u32) & 255u32]
    var a = u32x4(d0 as u32, (d0 >> 32u64) as u32, i, 7u32)
    var b = u32x4(d1 as u32, (d1 >> 32u64) as u32, i * 3u32, 9u32)
    var c = u32x4.splat(i ^ 0x5A5Au32)
    var x: u64 = data[(i + 2u32) & 255u32]
    var y: u64 = data[(i + 3u32) & 255u32]
    let k0 = data[(i + 4u32) & 255u32]
    let k1 = data[(i + 5u32) & 255u32]
    let k2 = data[(i + 6u32) & 255u32]
    var acc = u32x4.splat(0u32)
    var r: u32 = 0u32
    while r < n {
        acc = acc + (a ^ b) + c
        let t = a
        a = b
        b = c
        c = t
        let tx = x
        x = y * k0 + k1
        y = tx ^ k2
        r += 1u32
    }
    let s = acc + a * u32x4.splat(3u32) + b + c * u32x4.splat(5u32)
    out[i] = ((s[0] ^ s[1]) as u64) + ((s[2] as u64) << 32u64) + (s[3] as u64) + x * 7u64 + y + k0 + k1 + k2
}

@kernel(workgroup = [64, 1, 1], max_regs = 32)
fn swap2(out: []global u64, data: []const global u64, n: u32) {
    let i = @global_id_x()
    var a: u64 = data[i & 255u32] * 3u64 + (i as u64)
    var b: u64 = data[(i + 1u32) & 255u32] ^ 0x123456789ABCDEFu64
    let c0 = data[(i + 2u32) & 255u32]
    let c1 = data[(i + 3u32) & 255u32]
    let c2 = data[(i + 4u32) & 255u32]
    let c3 = data[(i + 5u32) & 255u32]
    var acc: u64 = 0u64
    var r: u32 = 0u32
    while r < n {
        acc = acc + ((a ^ c0) * (b + c1)) + (c2 * c3)
        let t = a
        a = b
        b = t
        r += 1u32
    }
    out[i] = c0 + c1 + c2 + c3 + acc + a * 7u64 + b
}
"""

big_defs = "\n".join(f"    let c{k} = data[(i + {k + 2}u32) & 255u32] * {2 * k + 3}u64" for k in range(NB))
big_x = " ^ ".join(f"c{k}" for k in range(NB))
KERNELS += f"""
@kernel(workgroup = [64, 1, 1])
fn swapbig(out: []global u64, data: []const global u64, n: u32) {{
    let i = @global_id_x()
    var a: u64 = data[i & 255u32] * 3u64 + (i as u64)
    var b: u64 = data[(i + 1u32) & 255u32] ^ 0x123456789ABCDEFu64
{big_defs}
    var acc: u64 = 0u64
    var r: u32 = 0u32
    while r < n {{
        acc = acc + ((a ^ c0) * (b + c1))
        let t = a
        a = b
        b = t
        r += 1u32
    }}
    out[i] = ({big_x}) + acc + a * 7u64 + b
}}
"""

sg_defs = "\n".join(f"    let u{k} = (n as u64) * {2 * k + 3}u64 + {0xF000000000000000 + (k << 40) + 7 * k + 1}u64"
                    for k in range(NU))
sg_x = " ^ ".join(f"u{k}" for k in range(NU))
KERNELS += f"""
@kernel(workgroup = [64, 1, 1])
fn sgswap(out: []global u64, data: []const global u64, n: u32) {{
    let i = @global_id_x()
    var a: u64 = (n as u64) * 3u64 + 0x1111u64
    var b: u64 = (n as u64) ^ 0x123456789ABCDEFu64
    var c: u64 = (n as u64) + 0x55555555AAAAu64
    var d: u64 = (n as u64) * 0x10001u64
    var e: u64 = (n as u64) * 9u64 + 0xFEDCBA9876543210u64
{sg_defs}
    var acc: u64 = 0u64
    var r: u32 = 0u32
    while r < n {{
        acc = acc + ((a ^ u0) * (b + u1)) + c * u2 + (d ^ e)
        let t = a
        a = b
        b = c
        c = t
        let t2 = d
        d = e
        e = t2
        r += 1u32
    }}
    out[i] = ({sg_x}) + acc + a * 7u64 + b * 3u64 + c + d * 11u64 + e + data[i & 255u32]
}}

@kernel(workgroup = [64, 1, 1], subgroup_size = 32, max_regs = 32)
fn mma_cap(a: *const global u16, b: *const global u16, c: *const global f32, d: *global f32, out: []global u64,
           data: []const global u64, n: u32) {{
    let i = @global_id_x()
    var x0 = data[i & 255u32]
    var x1 = data[(i + 1u32) & 255u32]
    var x2 = data[(i + 2u32) & 255u32]
    var x3 = data[(i + 3u32) & 255u32]
    var x4 = data[(i + 4u32) & 255u32]
    var x5 = data[(i + 5u32) & 255u32]
    var x6 = data[(i + 6u32) & 255u32]
    var x7 = data[(i + 7u32) & 255u32]
    var x8 = data[(i + 8u32) & 255u32]
    var x9 = data[(i + 9u32) & 255u32]
    var r: u32 = 0u32
    while r < n {{
        @coop_mma_16x16x16_f16_f32(a, b, c, d, 16u32)
        let t = x0
        x0 = x1 * 3u64 + x9
        x1 = x2
        x2 = x3 ^ x8
        x3 = x4
        x4 = x5 + x7
        x5 = x6
        x6 = x7
        x7 = x8
        x8 = x9
        x9 = t ^ x5
        r += 1u32
    }}
    out[i] = x0 + x1 * 3u64 + (x2 ^ x3) + x4 * 5u64 + x5 + (x6 ^ x7) + x8 * 7u64 + x9
}}
"""

HOST = f"""
fn ref_v4rot(i: u64, n: u32, d: []u64) -> u64 {{
    let m = 0xFFFFFFFFu64
    let d0 = d[(i & 255u64) as i64]
    let d1 = d[((i + 1u64) & 255u64) as i64]
    var a0 = d0 & m; var a1 = d0 >> 32u64; var a2 = i; var a3 = 7u64
    var b0 = d1 & m; var b1 = d1 >> 32u64; var b2 = (i * 3u64) & m; var b3 = 9u64
    let cs = (i ^ 0x5A5Au64) & m
    var c0 = cs; var c1 = cs; var c2 = cs; var c3 = cs
    var x = d[((i + 2u64) & 255u64) as i64]
    var y = d[((i + 3u64) & 255u64) as i64]
    let k0 = d[((i + 4u64) & 255u64) as i64]
    let k1 = d[((i + 5u64) & 255u64) as i64]
    let k2 = d[((i + 6u64) & 255u64) as i64]
    var s0: u64 = 0u64; var s1: u64 = 0u64; var s2: u64 = 0u64; var s3: u64 = 0u64
    var r: u32 = 0u32
    while r < n {{
        s0 = (s0 + (a0 ^ b0) + c0) & m; s1 = (s1 + (a1 ^ b1) + c1) & m
        s2 = (s2 + (a2 ^ b2) + c2) & m; s3 = (s3 + (a3 ^ b3) + c3) & m
        let t0 = a0; let t1 = a1; let t2 = a2; let t3 = a3
        a0 = b0; a1 = b1; a2 = b2; a3 = b3
        b0 = c0; b1 = c1; b2 = c2; b3 = c3
        c0 = t0; c1 = t1; c2 = t2; c3 = t3
        let tx = x
        x = y * k0 + k1
        y = tx ^ k2
        r += 1u32
    }}
    s0 = (s0 + a0 * 3u64 + b0 + c0 * 5u64) & m; s1 = (s1 + a1 * 3u64 + b1 + c1 * 5u64) & m
    s2 = (s2 + a2 * 3u64 + b2 + c2 * 5u64) & m; s3 = (s3 + a3 * 3u64 + b3 + c3 * 5u64) & m
    return (s0 ^ s1) + (s2 << 32u64) + s3 + x * 7u64 + y + k0 + k1 + k2
}}

fn ref_swap2(i: u64, n: u32, d: []u64) -> u64 {{
    var a = d[(i & 255u64) as i64] * 3u64 + i
    var b = d[((i + 1u64) & 255u64) as i64] ^ 0x123456789ABCDEFu64
    let c0 = d[((i + 2u64) & 255u64) as i64]
    let c1 = d[((i + 3u64) & 255u64) as i64]
    let c2 = d[((i + 4u64) & 255u64) as i64]
    let c3 = d[((i + 5u64) & 255u64) as i64]
    var acc: u64 = 0u64
    var r: u32 = 0u32
    while r < n {{
        acc = acc + ((a ^ c0) * (b + c1)) + (c2 * c3)
        let t = a
        a = b
        b = t
        r += 1u32
    }}
    return c0 + c1 + c2 + c3 + acc + a * 7u64 + b
}}

fn ref_swapbig(i: u64, n: u32, d: []u64) -> u64 {{
    var a = d[(i & 255u64) as i64] * 3u64 + i
    var b = d[((i + 1u64) & 255u64) as i64] ^ 0x123456789ABCDEFu64
    let c0 = d[((i + 2u64) & 255u64) as i64] * 3u64
    let c1 = d[((i + 3u64) & 255u64) as i64] * 5u64
    var x: u64 = 0u64
    var k: u64 = 0u64
    while k < {NB}u64 {{
        x = x ^ (d[((i + k + 2u64) & 255u64) as i64] * (2u64 * k + 3u64))
        k += 1u64
    }}
    var acc: u64 = 0u64
    var r: u32 = 0u32
    while r < n {{
        acc = acc + ((a ^ c0) * (b + c1))
        let t = a
        a = b
        b = t
        r += 1u32
    }}
    return x + acc + a * 7u64 + b
}}

fn ref_sgswap(i: u64, n: u32, d: []u64) -> u64 {{
    let nn = n as u64
    var u0: u64 = 0u64; var u1: u64 = 0u64; var u2: u64 = 0u64
    var x: u64 = 0u64
    var k: u64 = 0u64
    while k < {NU}u64 {{
        let u = nn * (2u64 * k + 3u64) + 0xF000000000000000u64 + (k << 40u64) + 7u64 * k + 1u64
        if k == 0u64 {{ u0 = u }}
        if k == 1u64 {{ u1 = u }}
        if k == 2u64 {{ u2 = u }}
        x = x ^ u
        k += 1u64
    }}
    var a = nn * 3u64 + 0x1111u64
    var b = nn ^ 0x123456789ABCDEFu64
    var c = nn + 0x55555555AAAAu64
    var e1 = nn * 0x10001u64
    var e2 = nn * 9u64 + 0xFEDCBA9876543210u64
    var acc: u64 = 0u64
    var r: u32 = 0u32
    while r < n {{
        acc = acc + ((a ^ u0) * (b + u1)) + c * u2 + (e1 ^ e2)
        let t = a
        a = b
        b = c
        c = t
        let t2 = e1
        e1 = e2
        e2 = t2
        r += 1u32
    }}
    return x + acc + a * 7u64 + b * 3u64 + c + e1 * 11u64 + e2 + d[(i & 255u64) as i64]
}}

fn check(name: *const u8, got: []u64, want: []u64) -> i64 {{
    var bad: i64 = 0
    for k in 0..128 {{ if got[k] != want[k] {{ bad += 1 }} }}
    if bad != 0 {{ io_print("BAD "); io_print(name); io_print(" mismatches="); io_print_i64(bad); io_println("") }}
    return bad
}}

fn main() -> i64 {{
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) {{ io_eprintln("SKIP: no GPU device"); return 77 }}
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    let n = 5u32
    let cfg = GpuLaunchCfg {{
        grid: Dim3 {{ x: 2u32, y: 1u32, z: 1u32 }},
        workgroup: Dim3 {{ x: 64u32, y: 1u32, z: 1u32 }},
        shared_bytes: 0u32,
    }}
    let pd = heap_alloc(256 * 8); defer heap_free(pd)
    let po = heap_alloc(128 * 8); defer heap_free(po)
    let pw = heap_alloc(128 * 8); defer heap_free(pw)
    let hd = (pd as *u64)[0..256]
    let ho = (po as *u64)[0..128]
    let hw = (pw as *u64)[0..128]
    for k in 0..256 {{ hd[k] = ((k as u64) * 0x9E3779B97F4A7C15u64) ^ ((k as u64) << 17u64) ^ 0xDEADBEEFu64 }}
    var dd = gpu_alloc[u64](&dev, 256); defer gpu_free(&dev, &dd)
    var dout = gpu_alloc[u64](&dev, 128); defer gpu_free(&dev, &dout)
    if gpu_upload(&q, &dd, hd) != GPU_OK {{ return 2 }}
    var bad: i64 = 0

    for k in 0..128 {{ ho[k] = 0xEEEEEEEEEEEEEEEEu64; hw[k] = ref_v4rot(k as u64, n, hd) }}
    if gpu_upload(&q, &dout, ho) != GPU_OK {{ return 2 }}
    let rc1 = @gpu_launch(&q, cfg, v4rot, gpu_slice(&dout), gpu_slice(&dd), n)
    if rc1 != GPU_OK {{ io_print("v4rot launch rc="); io_print_i64(rc1); io_println(""); return 3 }}
    if gpu_download(&q, ho, &dout) != GPU_OK {{ return 4 }}
    bad += check("v4rot", ho, hw)

    for k in 0..128 {{ ho[k] = 0xEEEEEEEEEEEEEEEEu64; hw[k] = ref_swap2(k as u64, n, hd) }}
    if gpu_upload(&q, &dout, ho) != GPU_OK {{ return 2 }}
    let rc2 = @gpu_launch(&q, cfg, swap2, gpu_slice(&dout), gpu_slice(&dd), n)
    if rc2 != GPU_OK {{ io_print("swap2 launch rc="); io_print_i64(rc2); io_println(""); return 3 }}
    if gpu_download(&q, ho, &dout) != GPU_OK {{ return 4 }}
    bad += check("swap2", ho, hw)

    for k in 0..128 {{ ho[k] = 0xEEEEEEEEEEEEEEEEu64; hw[k] = ref_swapbig(k as u64, n, hd) }}
    if gpu_upload(&q, &dout, ho) != GPU_OK {{ return 2 }}
    let rc3 = @gpu_launch(&q, cfg, swapbig, gpu_slice(&dout), gpu_slice(&dd), n)
    if rc3 != GPU_OK {{ io_print("swapbig launch rc="); io_print_i64(rc3); io_println(""); return 3 }}
    if gpu_download(&q, ho, &dout) != GPU_OK {{ return 4 }}
    bad += check("swapbig", ho, hw)

    for k in 0..128 {{ ho[k] = 0xEEEEEEEEEEEEEEEEu64; hw[k] = ref_sgswap(k as u64, n, hd) }}
    if gpu_upload(&q, &dout, ho) != GPU_OK {{ return 2 }}
    let rc4 = @gpu_launch(&q, cfg, sgswap, gpu_slice(&dout), gpu_slice(&dd), n)
    if rc4 != GPU_OK {{ io_print("sgswap launch rc="); io_print_i64(rc4); io_println(""); return 3 }}
    if gpu_download(&q, ho, &dout) != GPU_OK {{ return 4 }}
    bad += check("sgswap", ho, hw)

    if bad != 0 {{ return 1 }}
    io_println("ok")
    return 0
}}
"""

HDR = "import std.io\nimport std.mem\nimport std.gpu\n\n"
with open(os.path.join(work, "g1d.fsc"), "w") as f:
    f.write(HDR + KERNELS + HOST)
PY

SIM_TARGETS="gfx908 gfx90a gfx942 gfx950 gfx1030 gfx1101 gfx1200"
MMA_TARGETS="gfx942 gfx1101 gfx1200"

# One code object holds every kernel; it is named after the first (v4rot.hsaco). Listings are per kernel.
for o in O0 O2; do
    for t in $SIM_TARGETS; do
        d="$WORK/$o/$t"
        mkdir -p "$d"
        "$FICSHC" -$o -I "$ROOT" --gpu=amd:$t --debug-gpu=report,asm --gpu-emit-only --gpu-emit-dir="$d" "$WORK/g1d.fsc" \
            2> "$d/err.txt" || fail "g1d.fsc did not compile (-$o, $t): $(grep -v '^\[gpu' "$d/err.txt" | head -n 3)"
        for k in v4rot swap2; do
            sp=$(sed -n "s/.*fn $k arch=$t .* spills=\([0-9]*\).*/\1/p" "$d/err.txt")
            [ "${sp:-0}" -ge 8 ] || fail "-$o $t: $k spills only ${sp:-0} values; the test needs VGPR spills under the cap"
        done
    done
    for t in $MMA_TARGETS; do
        grep -q "v_wmma_f32_16x16x16_f16\|v_mfma_f32_16x16x16f16" "$WORK/$o/$t/mma_cap.amd-$t.s" ||
            fail "-$o $t: mma_cap has no hardware matrix instruction"
    done
done
echo "  ok: v4rot, swap2, swapbig, sgswap and mma_cap compile with VGPR spills for $SIM_TARGETS (-O0 and -O2)"

if gpu_tool llvm "simulator / verify_amd_hsaco VGPR temp checks"; then

    python3 -I - "$ROOT/tools" "$WORK" "$SIM_TARGETS" "$MMA_TARGETS" << 'PY'
import os, re, struct, sys
tools, work = sys.argv[1:3]
sim_targets, mma_targets = sys.argv[3].split(), sys.argv[4].split()
sys.path.insert(0, tools)
import run_gpu_isa_sim as R
import sim_amd_hsaco as S
M32 = 0xFFFFFFFF
M64 = 0xFFFFFFFFFFFFFFFF
N = 5
data = [((k * 0x9E3779B97F4A7C15) ^ (k << 17) ^ 0xDEADBEEF) & M64 for k in range(256)]

def ref_v4rot(i):
    def vadd(p, q): return [(u + v) & M32 for u, v in zip(p, q)]
    def vxor(p, q): return [u ^ v for u, v in zip(p, q)]
    def vmul(p, q): return [(u * v) & M32 for u, v in zip(p, q)]
    d0, d1 = data[i & 255], data[(i + 1) & 255]
    a = [d0 & M32, d0 >> 32, i, 7]; b = [d1 & M32, d1 >> 32, (i * 3) & M32, 9]; c = [i ^ 0x5A5A] * 4
    x, y = data[(i + 2) & 255], data[(i + 3) & 255]
    k0, k1, k2 = data[(i + 4) & 255], data[(i + 5) & 255], data[(i + 6) & 255]
    acc = [0] * 4
    for _ in range(N):
        acc = vadd(vadd(acc, vxor(a, b)), c)
        a, b, c = b, c, a
        x, y = (y * k0 + k1) & M64, x ^ k2
    s = vadd(vadd(vadd(acc, vmul(a, [3] * 4)), b), vmul(c, [5] * 4))
    return ((s[0] ^ s[1]) + (s[2] << 32) + s[3] + x * 7 + y + k0 + k1 + k2) & M64

def ref_swap2(i):
    a = (data[i & 255] * 3 + i) & M64
    b = data[(i + 1) & 255] ^ 0x123456789ABCDEF
    c = [data[(i + 2 + k) & 255] for k in range(4)]
    acc = 0
    for _ in range(N):
        acc = (acc + ((a ^ c[0]) * ((b + c[1]) & M64)) + c[2] * c[3]) & M64
        a, b = b, a
    return (c[0] + c[1] + c[2] + c[3] + acc + a * 7 + b) & M64

def ref_swapbig(i):
    a = (data[i & 255] * 3 + i) & M64
    b = data[(i + 1) & 255] ^ 0x123456789ABCDEF
    c = [(data[(i + k + 2) & 255] * (2 * k + 3)) & M64 for k in range(130)]
    x = 0
    for v in c:
        x ^= v
    acc = 0
    for _ in range(N):
        acc = (acc + ((a ^ c[0]) * ((b + c[1]) & M64))) & M64
        a, b = b, a
    return (x + acc + a * 7 + b) & M64

def ref_sgswap(i):
    u = [(N * (2 * k + 3) + 0xF000000000000000 + (k << 40) + 7 * k + 1) & M64 for k in range(50)]
    a, b = (N * 3 + 0x1111) & M64, N ^ 0x123456789ABCDEF
    c, d, e = (N + 0x55555555AAAA) & M64, (N * 0x10001) & M64, (N * 9 + 0xFEDCBA9876543210) & M64
    acc = 0
    for _ in range(N):
        acc = (acc + ((a ^ u[0]) * ((b + u[1]) & M64)) + c * u[2] + (d ^ e)) & M64
        a, b, c = b, c, a
        d, e = e, d
    x = 0
    for v in u:
        x ^= v
    return (x + acc + a * 7 + b * 3 + c + d * 11 + e + data[i & 255]) & M64

def ref_mma_x(i):
    x = [data[(i + k) & 255] for k in range(10)]
    for _ in range(N):
        t = x[0]
        x0 = (x[1] * 3 + x[9]) & M64
        x2 = x[3] ^ x[8]
        x4 = (x[5] + x[7]) & M64
        x = [x0, x[2], x2, x[4], x4, x[6], x[7], x[8], x[9], t ^ x[6]]
    return (x[0] + x[1] * 3 + (x[2] ^ x[3]) + x[4] * 5 + x[5] + (x[6] ^ x[7]) + x[8] * 7 + x[9]) & M64

parsed = {}
parse = S.parse_hsaco
def parse_once(path):  # run_bin and run_kernel each disassemble the code object; do it once per file
    if path not in parsed:
        parsed[path] = parse(path)
    return parsed[path]
S.parse_hsaco = parse_once

def check(tag, got, ref, trap):
    assert trap[0] == 0, f"{tag}: unexpected trap {trap[:4]}"
    bad = [i for i in range(len(got)) if got[i] != ref(i)]
    assert not bad, (f"{tag}: {len(bad)} wrong outputs, first out[{bad[0]}]=0x{got[bad[0]]:x}, "
                     f"expected 0x{ref(bad[0]):x}")

def run(h, kname, ref):
    mem = S.SimMemory(high_addr=True)
    p_out = mem.alloc(128 * 8, b"\xee" * 1024, tag="out")
    p_d = mem.alloc(256 * 8, struct.pack("<256Q", *data), tag="data")
    p_trap = mem.alloc(64, b"\0" * 64, tag="trap")
    args = R.pack_slice(p_out, 128) + R.pack_slice(p_d, 256) + struct.pack("<I", N)
    R.run_bin("amd", h, kname, (2, 1, 1), (64, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
    got = struct.unpack("<128Q", mem.read_bytes(p_out, 1024))
    check(f"{os.path.relpath(h, work)} {kname}", got, ref, struct.unpack("<8I", mem.read_bytes(p_trap, 32)))

def run_mma(h):
    af = [((r * 2 + c) % 5) * 0.5 - 0.5 for r in range(16) for c in range(16)]
    bf = [((c + r * 3) % 4) * 0.5 for r in range(16) for c in range(16)]
    hc = [(r * 3 + c) * 0.125 for r in range(16) for c in range(16)]
    mem = S.SimMemory(high_addr=True)
    pa = mem.alloc(512, struct.pack("<256H", *[R.f32_to_f16_simple(v) for v in af]), tag="a")
    pb = mem.alloc(512, struct.pack("<256H", *[R.f32_to_f16_simple(v) for v in bf]), tag="b")
    pc = mem.alloc(1024, struct.pack("<256f", *hc), tag="c")
    pd = mem.alloc(1024, tag="d")
    p_out = mem.alloc(64 * 8, b"\xee" * 512, tag="out")
    p_d = mem.alloc(256 * 8, struct.pack("<256Q", *data), tag="data")
    p_trap = mem.alloc(64, b"\0" * 64, tag="trap")
    args = struct.pack("<QQQQ", pa, pb, pc, pd) + R.pack_slice(p_out, 64) + R.pack_slice(p_d, 256) + struct.pack("<I", N)
    R.run_bin("amd", h, "mma_cap", (1, 1, 1), (64, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
    got_d = struct.unpack("<256f", mem.read_bytes(pd, 1024))
    for r in range(16):
        for c in range(16):
            exp = hc[r * 16 + c] + sum(af[r * 16 + k] * bf[k * 16 + c] for k in range(16))
            assert abs(got_d[r * 16 + c] - exp) < 0.02, f"{h} mma_cap D[{r},{c}] {got_d[r * 16 + c]} != {exp}"
    got = struct.unpack("<64Q", mem.read_bytes(p_out, 512))
    check(f"{os.path.relpath(h, work)} mma_cap", got, ref_mma_x, struct.unpack("<8I", mem.read_bytes(p_trap, 32)))

TUP = re.compile(r"\bv\[(\d+):(\d+)\]")
for o in ("O0", "O2"):
    for t in sim_targets:
        h = os.path.join(work, o, t, "v4rot.hsaco")
        for kname, ref in (("v4rot", ref_v4rot), ("swap2", ref_swap2), ("swapbig", ref_swapbig), ("sgswap", ref_sgswap)):
            run(h, kname, ref)
        if t in ("gfx90a", "gfx942", "gfx950"):  # every VGPR tuple starts on an even VGPR
            for k in ("v4rot", "swap2", "swapbig", "sgswap", "mma_cap"):
                asm = open(os.path.join(work, o, t, f"{k}.amd-{t}.s")).read()
                odd = [m.group(0) for m in TUP.finditer(asm) if int(m.group(1)) % 2]
                assert not odd, f"-{o} {t} {k}: odd-aligned VGPR tuples {odd[:4]}"
    for t in mma_targets:
        run_mma(os.path.join(work, o, t, "v4rot.hsaco"))
        if t != "gfx942":  # the WMMA destination may share VGPRs with C only, never with A or B
            for m in re.finditer(r"v_wmma_f32_16x16x16_f16 v\[(\d+):(\d+)\], v\[(\d+):(\d+)\], v\[(\d+):(\d+)\]",
                                 open(os.path.join(work, o, t, f"mma_cap.amd-{t}.s")).read()):
                d0, d1, a0, a1, b0, b1 = map(int, m.groups())
                assert d1 < a0 or a1 < d0, f"-{o} {t}: WMMA D v[{d0}:{d1}] overlaps A v[{a0}:{a1}]"
                assert d1 < b0 or b1 < d0, f"-{o} {t}: WMMA D v[{d0}:{d1}] overlaps B v[{b0}:{b1}]"
print(f"  ok: v4rot, swap2, swapbig, sgswap simulated exactly on {' '.join(sim_targets)} (-O0/-O2); no odd VGPR "
      f"tuple on gfx90a/gfx942/gfx950; mma_cap exact on {' '.join(mma_targets)}")
PY
    for o in O0 O2; do
        for t in $SIM_TARGETS; do
            python3 -I "$ROOT/tools/verify_amd_hsaco.py" "$WORK/$o/$t/v4rot.hsaco" > /dev/null || fail "-$o $t: verify_amd_hsaco"
        done
    done
    echo "  ok: verify_amd_hsaco passes every code object (no invalid register operand)"
fi

# 4. live gfx1101 via ROCr
if gpu_has amd "G1d live AMD VGPR temps"; then
    for o in O0 O2; do
        "$FICSHC" -$o -I "$ROOT" --gpu=amd:gfx1101 "$WORK/g1d.fsc" -o "$WORK/g1d_live_$o" || fail "build g1d_live_$o"
        set +e
        FICSH_GPU_BACKEND=amd "$WORK/g1d_live_$o" > "$WORK/g1d_live_$o.out" 2>&1
        rc=$?
        set -e
        [ "$rc" = 0 ] || fail "g1d_live_$o on amd exited $rc: $(cat "$WORK/g1d_live_$o.out")"
        grep -qx "ok" "$WORK/g1d_live_$o.out" || fail "g1d_live_$o on amd: $(cat "$WORK/g1d_live_$o.out")"
    done
    echo "  ok: live gfx1101 (ROCr): v4rot, swap2, swapbig and sgswap match the host reference (-O0/-O2)"
fi

gpu_summary
echo "PASS: test_g1d_amd_vgpr_temps.sh (G1d)"
