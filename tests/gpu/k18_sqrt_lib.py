# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""K18: kernels, inputs and the correctly rounded reference for tests/gpu/test_k18_amd_sqrt.sh.

Four kernels, one square root per element: k_s64 (@sqrt on f64), k_s32 (@sqrt on f32), k_v64 (f64x2.sqrt) and k_v32
(f32x4.sqrt). Lane i reads x[i] and writes r[i]; the vector kernels take the same values two / four at a time.

Inputs (bit patterns): an edge set (+-0, +-inf, quiet and signalling NaN, negatives down to the smallest subnormal,
every power of two of the format (subnormals included), the smallest normal and its neighbours, the scaling threshold
of the expansion (2^-767 / 2^-96) and its neighbours, values near 0.25, 0.5, 1, 2 and 4, perfect squares (small
integers, the largest exact integer squares, exact squares of random short values at every even exponent), the
largest finite values, and values whose square root lies within a tiny fraction of an ulp of a rounding midpoint,
the hardest cases to round), then pseudo-random values with a uniform exponent over the whole range (subnormals
included, one in eight negative): RAND_N of each format.

Reference: math.sqrt for f64 (correctly rounded); f32 through f64 then rounded once to f32 (correctly rounded: 53 >=
2 * 24 + 2). A NaN result must be a NaN (any payload); everything else must match bit for bit. With --fast-math
(mode "ftz") AMD kernels flush f32 and f64 subnormal operands, so the reference is the square root of the input with
a subnormal replaced by a zero of its sign.
"""

import math
import random
import struct
from fractions import Fraction

RAND_N = 100_000
WG = 64


def f32(u):
    return struct.unpack("<f", struct.pack("<I", u & 0xFFFFFFFF))[0]


def f32_bits(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


def f64(u):
    return struct.unpack("<d", struct.pack("<Q", u & 0xFFFFFFFFFFFFFFFF))[0]


def f64_bits(x):
    return struct.unpack("<Q", struct.pack("<d", x))[0]


FMT = {  # bits, mantissa bits, exponent max, conversions
    64: (64, 52, 0x7FF, f64, f64_bits),
    32: (32, 23, 0xFF, f32, f32_bits),
}


def _midpoint_cases(bits, rng, n):
    """Values x = RN(m^2) for random midpoints m between adjacent floats, and their neighbours."""
    width, mb, emax, cv, cb = FMT[bits]
    out = []
    for _ in range(n):
        k = rng.getrandbits(mb) | (1 << mb)                   # significand of a float in [1, 2)
        e = rng.randrange(-(emax // 4) + 1, emax // 4 - 1)    # x = m^2 * 4^e stays normal
        u = cb(float(Fraction(2 * k + 1, 1 << (mb + 1)) ** 2 * Fraction(4) ** e))
        out += [(u + d) & ((1 << width) - 1) for d in (-1, 0, 1)]
    return out


def _sqrt_roots(t, n):
    """Every odd y in [0, 2^n) with y^2 = t mod 2^n (t = 1 mod 8, n >= 4): Hensel lifting gives one, the others are
    -y and +-y + 2^(n-1)."""
    y = 1
    for i in range(3, n):
        if ((y * y - t) >> i) & 1:
            y += 1 << (i - 1)
    m = 1 << (n - 1)
    return {(s * y + k * m) % (1 << n) for s in (1, -1) for k in (0, 1)}


def _hardest_cases(bits, rng, tmax=64):
    """The inputs whose square root lies closest to a rounding midpoint (the classic worst cases): x = (y^2 - t) /
    2^(2p+2) * 4^e with y an odd (p+1)-bit integer and t small, so sqrt(x) = (y - t / 2y - ...) / 2^(p+1) * 2^e is
    within about t / 2^(p+3) ulp of the midpoint y / 2^(p+1) * 2^e of two p-bit floats. x has p bits when y^2 = t
    modulo 2^(p+2) (y^2 of 2p+2 bits) or modulo 2^(p+1) (y^2 of 2p+1 bits, the other exponent parity). Every such y for
    |t| < 8 tmax, each at a few exponents, one of them below the scaling threshold of the expansion."""
    width, mb, emax, cv, cb = FMT[bits]
    p = mb + 1
    low = -767 if bits == 64 else -96
    out = set()
    for t in range(-8 * tmax + 1, 8 * tmax, 8):
        for n, hi in ((p + 2, 1 << (p + 1)), (p + 1, math.isqrt(1 << (2 * p + 1)) + 1)):
            for y0 in _sqrt_roots(t, n):
                for y in range(y0, hi, 1 << n):
                    if y < (1 << p) or not 0 < y * y - t < (1 << (2 * p + 2)):
                        continue
                    for e in (rng.randrange(-(emax // 4) + 1, emax // 4 - 1), rng.randrange(-(emax // 4) + 1, low // 2),
                              rng.randrange(-8, 8)):
                        xf = Fraction(y * y - t, 1 << (2 * p + 2)) * Fraction(4) ** e
                        x = float(xf)
                        if Fraction(x) == xf:
                            out.add(cb(x))
    return sorted(out)


def edge_bits(bits):
    width, mb, emax, cv, cb = FMT[bits]
    sign = 1 << (width - 1)
    inf = emax << mb
    qnan = inf | (1 << (mb - 1))
    out = [0, sign, inf, sign | inf, qnan, inf | 1, sign | qnan, cb(-1.0), sign | 1, sign | (inf - 1),
           sign | cb(2.0 ** (-767 if bits == 64 else -96)), cb(-4.0)]
    out += [1, 2, 3, (1 << mb) - 1, 1 << (mb - 1), (1 << mb) + 1]   # subnormals
    out += [(1 << mb) + d for d in (-2, -1, 0, 1, 2)]               # smallest normal
    th = cb(2.0 ** (-767 if bits == 64 else -96))                  # scaling threshold of the expansion
    out += [th + d for d in range(-3, 4)]
    for e in range(-(emax // 2) - mb + 1, emax // 2 + 1):          # every power of two
        out.append(cb(2.0 ** e))
    for c in (0.25, 0.5, 1.0, 2.0, 4.0):
        out += [cb(c) + d for d in range(-8, 9)]
    out += [inf - 1 - d for d in range(9)]                          # largest finite values
    top = 1 << ((mb + 1) // 2)                                      # largest k with k^2 exact
    for k in list(range(1, 4097)) + list(range(top - 512, top + 1)):
        out.append(cb(float(k * k)))
    rng = random.Random(0x5E1F + bits)
    for _ in range(2000):                                           # exact squares across exponents
        k = rng.getrandbits((mb + 1) // 2) | 1
        e = rng.randrange(-(emax // 4) + 1, emax // 4 - 1 - mb // 2)
        out.append(cb(float(k * k) * 4.0 ** e))
    out += _midpoint_cases(bits, rng, 1000)
    out += _hardest_cases(bits, rng)
    return out


def random_bits(bits, n=RAND_N, seed=0x18):
    width, mb, emax, cv, cb = FMT[bits]
    rng = random.Random(seed * 1000 + bits)
    out = []
    for _ in range(n):
        u = (rng.randrange(0, emax) << mb) | rng.getrandbits(mb)
        if rng.randrange(8) == 0:
            u |= 1 << (width - 1)
        out.append(u)
    return out


def inputs(bits, n_rand=RAND_N, mult=4 * WG):
    """Input bit patterns of one format, padded with 1.0 to a multiple of mult values."""
    v = edge_bits(bits) + random_bits(bits, n_rand)
    one = FMT[bits][4](1.0)
    while len(v) % mult:
        v.append(one)
    return v


def ftz_bits(bits, u):
    width, mb, emax, cv, cb = FMT[bits]
    if (u >> mb) & emax == 0:
        return u & (1 << (width - 1))
    return u


def ref_bits(bits, u, ftz=False):
    width, mb, emax, cv, cb = FMT[bits]
    if ftz:
        u = ftz_bits(bits, u)
    x = cv(u)
    if math.isnan(x) or x < 0.0:
        return None                                                 # any NaN
    return cb(math.sqrt(x))                                         # f32: f64 sqrt rounded to f32


def check(bits, xs, rs, what, ftz=False, limit=4):
    """Compare result bit patterns rs with the reference of xs; raise AssertionError naming the first mismatches."""
    width, mb, emax, cv, cb = FMT[bits]
    nan_mask = (emax << mb)
    bad = []
    for x, r in zip(xs, rs):
        want = ref_bits(bits, x, ftz)
        if want is None:
            ok = (r & nan_mask) == nan_mask and (r & ((1 << mb) - 1)) != 0
        else:
            ok = r == want
        if not ok:
            bad.append((x, r, want))
    if bad:
        first = "; ".join(f"x={x:#x} got {r:#x} want {'NaN' if w is None else hex(w)}" for x, r, w in bad[:limit])
        raise AssertionError(f"{what}: {len(bad)}/{len(xs)} wrong; {first}")


def kernels():
    return """@kernel(workgroup = [64, 1, 1])
fn k_s64(x: []const global f64, r: []global f64) {
    let i = @global_id_x()
    r[i] = @sqrt(x[i])
}

@kernel(workgroup = [64, 1, 1])
fn k_s32(x: []const global f32, r: []global f32) {
    let i = @global_id_x()
    r[i] = @sqrt(x[i])
}

@kernel(workgroup = [64, 1, 1])
fn k_v64(x: []const global f64x2, r: []global f64x2) {
    let i = @global_id_x()
    r[i] = f64x2.sqrt(x[i])
}

@kernel(workgroup = [64, 1, 1])
fn k_v32(x: []const global f32x4, r: []global f32x4) {
    let i = @global_id_x()
    r[i] = f32x4.sqrt(x[i])
}
"""


# kernel -> (format bits, values per lane)
KERNELS = {"k_s64": (64, 1), "k_s32": (32, 1), "k_v64": (64, 2), "k_v32": (32, 4)}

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

fn cfg_for(lanes: i64) -> GpuLaunchCfg {
    return GpuLaunchCfg {
        grid: Dim3 { x: (lanes / 64) as u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
}

// stdin: u64 n64, u64 n32, n64 f64 bit patterns, n32 f32 bit patterns
// stdout: r of k_s64, k_v64 (n64 f64 each), k_s32, k_v32 (n32 f32 each)
fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { io_eprintln("SKIP: no GPU device"); return 77 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var hdr: [2]u64
    if !read_all((&hdr[0]) as *u8, 16) { io_eprintln("short input"); return 2 }
    let n64 = hdr[0] as i64
    let n32 = hdr[1] as i64
    let p64 = heap_alloc(n64 * 8); defer heap_free(p64)
    let p32 = heap_alloc(n32 * 4); defer heap_free(p32)
    let o64 = heap_alloc(n64 * 8); defer heap_free(o64)
    let o32 = heap_alloc(n32 * 4); defer heap_free(o32)
    if !read_all(p64 as *u8, n64 * 8) || !read_all(p32 as *u8, n32 * 4) { io_eprintln("short input"); return 2 }
    let h64 = (p64 as *f64)[0..n64]
    let h32 = (p32 as *f32)[0..n32]
    let r64 = (o64 as *f64)[0..n64]
    let r32 = (o32 as *f32)[0..n32]
    {
        var dx = gpu_alloc[f64](&dev, n64); defer gpu_free(&dev, &dx)
        var dr = gpu_alloc[f64](&dev, n64); defer gpu_free(&dev, &dr)
        if gpu_upload(&q, &dx, h64) != GPU_OK { return 2 }
        if @gpu_launch(&q, cfg_for(n64), k_s64, gpu_slice(&dx), gpu_slice(&dr)) != GPU_OK { io_eprintln("launch k_s64"); return 3 }
        if gpu_download(&q, r64, &dr) != GPU_OK { return 4 }
        if !write_all(o64 as *u8, n64 * 8) { return 5 }
    }
    {
        var dx = gpu_alloc[f64x2](&dev, n64 / 2); defer gpu_free(&dev, &dx)
        var dr = gpu_alloc[f64x2](&dev, n64 / 2); defer gpu_free(&dev, &dr)
        if gpu_upload(&q, &dx, (p64 as *f64x2)[0..n64 / 2]) != GPU_OK { return 2 }
        if @gpu_launch(&q, cfg_for(n64 / 2), k_v64, gpu_slice(&dx), gpu_slice(&dr)) != GPU_OK { io_eprintln("launch k_v64"); return 3 }
        if gpu_download(&q, (o64 as *f64x2)[0..n64 / 2], &dr) != GPU_OK { return 4 }
        if !write_all(o64 as *u8, n64 * 8) { return 5 }
    }
    {
        var dx = gpu_alloc[f32](&dev, n32); defer gpu_free(&dev, &dx)
        var dr = gpu_alloc[f32](&dev, n32); defer gpu_free(&dev, &dr)
        if gpu_upload(&q, &dx, h32) != GPU_OK { return 2 }
        if @gpu_launch(&q, cfg_for(n32), k_s32, gpu_slice(&dx), gpu_slice(&dr)) != GPU_OK { io_eprintln("launch k_s32"); return 3 }
        if gpu_download(&q, r32, &dr) != GPU_OK { return 4 }
        if !write_all(o32 as *u8, n32 * 4) { return 5 }
    }
    {
        var dx = gpu_alloc[f32x4](&dev, n32 / 4); defer gpu_free(&dev, &dx)
        var dr = gpu_alloc[f32x4](&dev, n32 / 4); defer gpu_free(&dev, &dr)
        if gpu_upload(&q, &dx, (p32 as *f32x4)[0..n32 / 4]) != GPU_OK { return 2 }
        if @gpu_launch(&q, cfg_for(n32 / 4), k_v32, gpu_slice(&dx), gpu_slice(&dr)) != GPU_OK { io_eprintln("launch k_v32"); return 3 }
        if gpu_download(&q, (o32 as *f32x4)[0..n32 / 4], &dr) != GPU_OK { return 4 }
        if !write_all(o32 as *u8, n32 * 4) { return 5 }
    }
    return 0
}
"""


def program():
    return "import std.io\nimport std.os\nimport std.mem\nimport std.gpu\n\n" + kernels() + HOST


def live_input(x64, x32):
    return (struct.pack("<QQ", len(x64), len(x32)) + struct.pack(f"<{len(x64)}Q", *x64) +
            struct.pack(f"<{len(x32)}I", *x32))


def parse_live_output(data, n64, n32):
    """{kernel: [result bits]} from the live program's stdout."""
    need = 2 * n64 * 8 + 2 * n32 * 4
    if len(data) != need:
        raise AssertionError(f"live output has {len(data)} bytes, expected {need}")
    o = 0
    out = {}
    for k, n, sz, fm in (("k_s64", n64, 8, "Q"), ("k_v64", n64, 8, "Q"), ("k_s32", n32, 4, "I"), ("k_v32", n32, 4, "I")):
        out[k] = list(struct.unpack_from(f"<{n}{fm}", data, o))
        o += n * sz
    return out


def check_all(x64, x32, res, where, ftz=False):
    for k, (bits, _per) in KERNELS.items():
        check(bits, x64 if bits == 64 else x32, res[k], f"{where} {k}", ftz)


def sim_run(sim, runner, hsaco, kname, xs):
    """Run kernel kname of hsaco in the AMD simulator over the bit patterns xs; returns the result bit patterns."""
    bits, per = KERNELS[kname]
    sz = bits // 8
    fm = "Q" if bits == 64 else "I"
    n = len(xs)
    lanes = n // per
    mem = sim.SimMemory(high_addr=True)
    px = mem.alloc(n * sz, struct.pack(f"<{n}{fm}", *xs), tag="x")
    pr = mem.alloc(n * sz, b"\xEE" * (n * sz), tag="r")
    p_trap = mem.alloc(64, b"\0" * 64, tag="trap")
    args = runner.pack_slice(px, lanes) + runner.pack_slice(pr, lanes)
    runner.run_bin("amd", hsaco, kname, (lanes // WG, 1, 1), (WG, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
    trap = struct.unpack("<8I", mem.read_bytes(p_trap, 32))
    if trap[0] != 0:
        raise AssertionError(f"{kname}: unexpected trap {trap[:4]}")
    return list(struct.unpack(f"<{n}{fm}", mem.read_bytes(pr, n * sz)))
