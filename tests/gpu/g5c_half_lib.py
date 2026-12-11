# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""G5c Part B: @f32_to_f16 / @f16_to_f32 bits on Vulkan, for tests/gpu/test_g5c_vk_half.sh.

The reference is the host's conversion (x86 F16C VCVTPS2PH/VCVTPH2PS with MXCSR at its default, AArch64 FCVT with
FPCR.DN = 0, and the AMD and NVIDIA backends): IEEE 754 binary16, round to nearest even, subnormals kept, a NaN
quieted with the sign and the leading payload bits kept (IEEE 754-2008 6.2.3):
  f32 -> f16: NaN -> sign | 0x7E00 | (payload >> 13); 65520 and up -> infinity; else correctly rounded
  f16 -> f32: exact; NaN -> sign | 0x7FC00000 | (payload << 13)

self_check() compares it with CPython's binary16 packing (struct format 'e', correctly rounded) on every non-NaN input,
and checks the NaN rule both ways.

Inputs (inputs()): every f16 value (f16 -> f32), and for f32 -> f16 a dense edge set (every f16 value as f32 and
+-1, +-2 ulp around it, every halfway point between neighbouring f16 values and +-1 ulp around it, the overflow and
underflow boundaries, f32 subnormals, quiet and signaling NaNs with each payload bit) plus N_RAND random values (half
uniform over all bit patterns, half with exponents in and around the f16 range).
"""

import random
import struct

N_RAND = 1000000
SEED = 0x95C5

KERNELS = """
@kernel(workgroup = [64, 1, 1])
fn g5c_h(h: []global u16, w: []const global f32) {
    let i = @global_id_x()
    h[i] = @f32_to_f16(w[i])
}

@kernel(workgroup = [64, 1, 1])
fn g5c_g(g: []global f32, k: []const global u16) {
    let i = @global_id_x()
    g[i] = @f16_to_f32(k[i])
}
"""

HOST = """
fn read_all(buf: *u8, len: i64) -> bool {
    var off: i64 = 0
    while off < len {
        let got = os_read(OS_STDIN, &buf[off], len - off)
        if got <= 0 { return false }
        off += got
    }
    return true
}

fn write_all(buf: *const u8, len: i64) -> bool {
    var off: i64 = 0
    while off < len {
        let put = os_write(OS_STDOUT, &buf[off], len - off)
        if put <= 0 { return false }
        off += put
    }
    return true
}

// stdin: u32 nw, u32 nk (multiples of 64), nw f32 bits, nk f16 bits; stdout: nw f16 bits, nk f32 bits
fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { io_eprintln("SKIP: no GPU device"); return 77 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var hdr: [8]u8
    if !read_all(&hdr[0], 8) { return 2 }
    let nw = ((&hdr[0]) as *u32)[0] as i64
    let nk = ((&hdr[4]) as *u32)[0] as i64
    let pw = heap_alloc(nw * 4); defer heap_free(pw)
    let pk = heap_alloc(nk * 2); defer heap_free(pk)
    if !read_all(pw, nw * 4) || !read_all(pk, nk * 2) { return 2 }
    let ph = heap_alloc(nw * 2); defer heap_free(ph)
    let pg = heap_alloc(nk * 4); defer heap_free(pg)
    var dw = gpu_alloc[f32](&dev, nw); defer gpu_free(&dev, &dw)
    var dh = gpu_alloc[u16](&dev, nw); defer gpu_free(&dev, &dh)
    var dk = gpu_alloc[u16](&dev, nk); defer gpu_free(&dev, &dk)
    var dg = gpu_alloc[f32](&dev, nk); defer gpu_free(&dev, &dg)
    if gpu_upload(&q, &dw, (pw as *f32)[0..nw]) != GPU_OK { return 2 }
    if gpu_upload(&q, &dk, (pk as *u16)[0..nk]) != GPU_OK { return 2 }
    let cfg_w = GpuLaunchCfg {
        grid: Dim3 { x: (nw / 64) as u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    let cfg_k = GpuLaunchCfg {
        grid: Dim3 { x: (nk / 64) as u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    if @gpu_launch(&q, cfg_w, g5c_h, gpu_slice(&dh), gpu_const_slice(&dw)) != GPU_OK { io_eprintln("launch g5c_h failed"); return 3 }
    if @gpu_launch(&q, cfg_k, g5c_g, gpu_slice(&dg), gpu_const_slice(&dk)) != GPU_OK { io_eprintln("launch g5c_g failed"); return 3 }
    if gpu_download(&q, (ph as *u16)[0..nw], &dh) != GPU_OK { return 4 }
    if gpu_download(&q, (pg as *f32)[0..nk], &dg) != GPU_OK { return 4 }
    if !write_all(ph, nw * 2) || !write_all(pg, nk * 4) { return 5 }
    return 0
}
"""


def program():
    return "import std.io\nimport std.os\nimport std.mem\nimport std.gpu\n" + KERNELS + HOST


def f32_to_f16(u):
    s = (u >> 16) & 0x8000
    a = u & 0x7FFFFFFF
    if a > 0x7F800000:
        return s | 0x7E00 | ((a >> 13) & 0x1FF)
    if a >= 0x477FF000:  # 65520 (halfway between 65504 and 65536) and up
        return s | 0x7C00
    if a >= 0x38800000:  # normal f16
        t = a - 0x38000000
        t += 0xFFF + ((t >> 13) & 1)
        return s | (t >> 13)
    if a <= 0x33000000:  # up to 2^-25, half the smallest subnormal (a tie, to even: zero)
        return s
    e = a >> 23
    m = (a & 0x7FFFFF) | 0x800000
    sh = 126 - e  # 14..24
    q = m >> sh
    r = m & ((1 << sh) - 1)
    half = 1 << (sh - 1)
    if r > half or (r == half and (q & 1)):
        q += 1
    return s | q


def f16_to_f32(h):
    s = (h & 0x8000) << 16
    e = (h >> 10) & 0x1F
    m = h & 0x3FF
    if e == 31:
        return s | 0x7F800000 | (0x400000 if m else 0) | (m << 13)
    if e == 0:
        if m == 0:
            return s
        k = m.bit_length() - 1  # m * 2^-24 = 1.f * 2^(k - 24)
        return s | ((k - 24 + 127) << 23) | ((m << (23 - k)) & 0x7FFFFF)
    return s | ((e + 112) << 23) | (m << 13)


def _f(u):
    return struct.unpack("<f", struct.pack("<I", u))[0]


def _u(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


def edge_inputs():
    out = set()
    for h in range(0x10000):
        if (h & 0x7C00) == 0x7C00 and (h & 0x3FF):
            continue
        f = f16_to_f32(h)
        for d in (-2, -1, 0, 1, 2):
            out.add((f + d) & 0xFFFFFFFF)
        if (h & 0x7FFF) < 0x7C00:  # the halfway point to the next f16 away from zero (2^16 after the largest)
            nxt = f16_to_f32(h + 1) if (h & 0x7FFF) != 0x7BFF else ((h & 0x8000) << 16) | 0x47800000
            mid = _u((_f(f & 0x7FFFFFFF) + _f(nxt & 0x7FFFFFFF)) / 2)  # exact in f32
            for d in (-1, 0, 1):
                out.add((f & 0x80000000) | (mid + d))
    for v in (0, 1, 2, 3, 0x400000, 0x7FFFFF, 0x800000, 0x32FFFFFF, 0x33000000, 0x33000001, 0x33400000, 0x337FFFFF,
              0x33800000, 0x33C00000, 0x33E00000, 0x387FC000, 0x387FE000, 0x387FF000, 0x387FFFFF, 0x38800000,
              0x477FE000, 0x477FEFFF, 0x477FF000, 0x477FF001, 0x47800000, 0x7F7FFFFF, 0x7F800000):
        out.add(v)
        out.add(v | 0x80000000)
    for b in range(23):  # NaNs: signaling and quiet, each payload bit
        for base in (0x7F800000, 0x7FC00000):
            out.add(base | (1 << b))
            out.add(0x80000000 | base | (1 << b))
    for v in (0x7F800001, 0x7F801FFF, 0x7FA00000, 0x7FBFE000, 0x7FBFFFFF, 0x7FC00000, 0x7FC12345, 0x7FFFFFFF):
        out.add(v)
        out.add(v | 0x80000000)
    return sorted(out)


def inputs():
    """(w, k): the f32 bits for f32 -> f16 (a multiple of 64 values) and every f16 value for f16 -> f32."""
    rng = random.Random(SEED)
    w = edge_inputs()
    half = N_RAND // 2
    w += [rng.getrandbits(32) for _ in range(half)]
    for _ in range(N_RAND - half):
        e = rng.randint(100, 145)
        w.append((rng.getrandbits(1) << 31) | (e << 23) | rng.getrandbits(23))
    while len(w) % 64:
        w.append(rng.getrandbits(32))
    return w, list(range(0x10000))


def pack_input(w, k):
    return struct.pack("<II", len(w), len(k)) + struct.pack(f"<{len(w)}I", *w) + struct.pack(f"<{len(k)}H", *k)


def expected(w, k):
    return struct.pack(f"<{len(w)}H", *map(f32_to_f16, w)) + struct.pack(f"<{len(k)}I", *map(f16_to_f32, k))


def _is_nan32(u):
    return (u & 0x7FFFFFFF) > 0x7F800000


def _is_nan16(h):
    return (h & 0x7FFF) > 0x7C00


def self_check(w, k):
    """Returns a list of disagreements (empty when the reference is right)."""
    bad = []
    for u in w:
        if _is_nan32(u):
            h = f32_to_f16(u)
            if not (_is_nan16(h) and h & 0x200 and (h & 0x8000) == (u >> 16) & 0x8000 and
                    (h & 0x1FF) == (u >> 13) & 0x1FF):
                bad.append(f"f32_to_f16({u:#010x}) = {h:#06x} is not the quieted NaN")
            continue
        try:
            want = struct.unpack("<H", struct.pack("<e", _f(u)))[0]
        except OverflowError:  # CPython refuses what rounds past 65504: infinity
            want = ((u >> 16) & 0x8000) | 0x7C00
        if f32_to_f16(u) != want:
            bad.append(f"f32_to_f16({u:#010x}) = {f32_to_f16(u):#06x}, CPython {want:#06x}")
    for h in k:
        g = f16_to_f32(h)
        if _is_nan16(h):
            if not (_is_nan32(g) and g & 0x400000 and f32_to_f16(g) == h | 0x200):
                bad.append(f"f16_to_f32({h:#06x}) = {g:#010x} is not the quieted NaN")
            continue
        want = _u(struct.unpack("<e", struct.pack("<H", h))[0])
        if g != want:
            bad.append(f"f16_to_f32({h:#06x}) = {g:#010x}, CPython {want:#010x}")
        if f32_to_f16(g) != h:
            bad.append(f"f32_to_f16(f16_to_f32({h:#06x})) = {f32_to_f16(g):#06x}")
    return bad


def classes(w):
    """How many f32 -> f16 inputs fall in each class (what the test covers)."""
    c = {"nan": 0, "overflow": 0, "halfway": 0, "f16-subnormal": 0, "f16-normal": 0, "zero": 0}
    for u in w:
        a = u & 0x7FFFFFFF
        if a > 0x7F800000:
            c["nan"] += 1
        elif a >= 0x477FF000:
            c["overflow"] += 1
        elif a <= 0x33000000:
            c["zero"] += 1
        else:
            if a < 0x38800000:
                c["f16-subnormal"] += 1
                sh = 126 - (a >> 23)
                m = (a & 0x7FFFFF) | 0x800000
                if m & ((1 << sh) - 1) == 1 << (sh - 1):
                    c["halfway"] += 1
            else:
                c["f16-normal"] += 1
                if a & 0x1FFF == 0x1000:
                    c["halfway"] += 1
    return c


def mismatches(w, k, data, limit=12):
    """(counts per class, examples) of the live output `data` against the reference."""
    nw, nk = len(w), len(k)
    if len(data) != nw * 2 + nk * 4:
        return {"size": 1}, [f"output has {len(data)} bytes, expected {nw * 2 + nk * 4}"]
    h = struct.unpack_from(f"<{nw}H", data, 0)
    g = struct.unpack_from(f"<{nk}I", data, nw * 2)
    cnt = {}
    ex = []
    for u, got in zip(w, h):
        want = f32_to_f16(u)
        if got != want:
            a = u & 0x7FFFFFFF
            c = ("f32_to_f16 nan" if a > 0x7F800000 else "f32_to_f16 overflow" if a >= 0x477FF000 else
                 "f32_to_f16 normal" if a >= 0x38800000 else "f32_to_f16 subnormal/zero")
            cnt[c] = cnt.get(c, 0) + 1
            if len(ex) < limit:
                ex.append(f"f32_to_f16({u:#010x}) = {got:#06x}, expected {want:#06x}")
    for hh, got in zip(k, g):
        want = f16_to_f32(hh)
        if got != want:
            c = ("f16_to_f32 nan" if _is_nan16(hh) else "f16_to_f32 subnormal" if hh & 0x7C00 == 0 else
                 "f16_to_f32 other")
            cnt[c] = cnt.get(c, 0) + 1
            if len(ex) < limit:
                ex.append(f"f16_to_f32({hh:#06x}) = {got:#010x}, expected {want:#010x}")
    return cnt, ex
