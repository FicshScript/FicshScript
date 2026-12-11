# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""G5 Part B: f32 subnormal arithmetic on AMD, for tests/gpu/test_g5_amd_f32_subnormals.sh.

Kernel g5_sub32: lane i reads a = x[i], b = y[i], c = z[i] (f32) and writes eight results r[8i..8i+7] = a + b, a - b,
a * b, a / c, @sqrt(a), f32(f64(a) * 0.5), a * c, f32(f64(a) * f64(c)) and the flags f[i] (bit 0: a < b, bit 1:
a == b, bit 2: a > 0, bit 3: b != 0). The inputs are subnormal or near the smallest normal, so every result, or the
operand it depends on, is subnormal: a kernel that flushes f32 subnormals (inputs or results) gets some wrong. c is a
normal value (the simulator does not model V_DIV_SCALE, so a subnormal divisor would test the simulator, not the
code). Nothing is contractible, so --fast-math gives the same results.

Reference: exact rational arithmetic rounded once to f32 (round to nearest even, subnormals kept); @sqrt through the
K18 reference (correctly rounded).
"""

import random
import struct
from fractions import Fraction

import k18_sqrt_lib as K18

N = 64
OUTS = 8

KERNEL = """
@kernel(workgroup = [64, 1, 1])
fn g5_sub32(r: []global f32, f: []global u32, x: []const global f32, y: []const global f32, z: []const global f32) {
    let i = @global_id_x()
    let a = x[i]
    let b = y[i]
    let c = z[i]
    let o = i * 8u32
    r[o] = a + b
    r[o + 1u32] = a - b
    r[o + 2u32] = a * b
    r[o + 3u32] = a / c
    r[o + 4u32] = @sqrt(a)
    r[o + 5u32] = ((a as f64) * 0.5f64) as f32
    r[o + 6u32] = a * c
    r[o + 7u32] = ((a as f64) * (c as f64)) as f32
    var fl: u32 = 0u32
    if a < b { fl = fl | 1u32 }
    if a == b { fl = fl | 2u32 }
    if a > 0.0f32 { fl = fl | 4u32 }
    if b != 0.0f32 { fl = fl | 8u32 }
    f[i] = fl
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

// stdin: 64 x, 64 y, 64 z (f32 bit patterns); stdout: 512 results (f32 bits), then 64 flags (u32)
fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { io_eprintln("SKIP: no GPU device"); return 77 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    let pin = heap_alloc(3 * 64 * 4); defer heap_free(pin)
    let pr = heap_alloc(512 * 4); defer heap_free(pr)
    let pf = heap_alloc(64 * 4); defer heap_free(pf)
    if !read_all(pin as *u8, 3 * 64 * 4) { io_eprintln("short input"); return 2 }
    let hin = (pin as *f32)[0..192]
    var dx = gpu_alloc[f32](&dev, 64); defer gpu_free(&dev, &dx)
    var dy = gpu_alloc[f32](&dev, 64); defer gpu_free(&dev, &dy)
    var dz = gpu_alloc[f32](&dev, 64); defer gpu_free(&dev, &dz)
    var dr = gpu_alloc[f32](&dev, 512); defer gpu_free(&dev, &dr)
    var df = gpu_alloc[u32](&dev, 64); defer gpu_free(&dev, &df)
    if gpu_upload(&q, &dx, hin[0..64]) != GPU_OK { return 2 }
    if gpu_upload(&q, &dy, hin[64..128]) != GPU_OK { return 2 }
    if gpu_upload(&q, &dz, hin[128..192]) != GPU_OK { return 2 }
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    if @gpu_launch(&q, cfg, g5_sub32, gpu_slice(&dr), gpu_slice(&df), gpu_const_slice(&dx), gpu_const_slice(&dy),
                   gpu_const_slice(&dz)) != GPU_OK {
        io_eprintln("launch g5_sub32")
        return 3
    }
    if gpu_download(&q, (pr as *f32)[0..512], &dr) != GPU_OK { return 4 }
    if gpu_download(&q, (pf as *u32)[0..64], &df) != GPU_OK { return 4 }
    if !write_all(pr as *u8, 512 * 4) || !write_all(pf as *u8, 64 * 4) { return 5 }
    return 0
}
"""


def program(live=False):
    src = "import std.io\nimport std.os\nimport std.mem\nimport std.gpu\n" + KERNEL
    return src + (HOST if live else "\nfn main() -> i32 { return 0i32 }\n")


def _bits(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


def inputs():
    """(x, y, z) bit patterns, 64 each."""
    sub = [0x00000001, 0x00000002, 0x00000003, 0x007FFFFF, 0x00400000, 0x00123457, 0x00000101, 0x0000FFFF]
    xs = sub + [u | 0x80000000 for u in sub[:4]] + [0x00800000, 0x00800001, 0x00FFFFFF, 0x80800000,
                                                    _bits(2.0 ** -125), _bits(2.0 ** -100), _bits(1.5 * 2.0 ** -110),
                                                    _bits(3.0 * 2.0 ** -127)]
    ys = [0x00000001, 0x00000001, 0x80000002, 0x00000001, 0x00400000, 0x80123456, _bits(2.0 ** 20), _bits(3.0 * 2 ** 30),
          0x00000005, 0x80000001, _bits(2.0 ** 23), 0x807FFFFF, 0x80000001, 0x00000001, _bits(2.0 ** -30),
          _bits(-(2.0 ** -27))]
    zs = [_bits(v) for v in (2.0, 3.0, 4.0, 0.5, 1024.0, 2.0 ** 20, 5.0, 0.75)]
    rng = random.Random(0x6A55)
    while len(xs) < N:
        xs.append(rng.getrandbits(23) | (rng.getrandbits(1) << 31))      # random subnormal (or zero)
    while len(ys) < N:
        e = rng.choice((0, 0, 1, 2, 20, 120))                              # subnormal, near the smallest normal, ...
        ys.append(((e << 23) | rng.getrandbits(23)) | (rng.getrandbits(1) << 31))
    zs = [zs[i % len(zs)] if i % 3 else _bits(2.0 ** -rng.randrange(1, 40) * rng.choice((1.0, 1.25, 3.0)))
          for i in range(N)]
    return xs, ys, zs


def _q(u):
    """Exact value of f32 bits u (finite)."""
    s = -1 if u >> 31 else 1
    e = (u >> 23) & 0xFF
    m = u & 0x7FFFFF
    if e == 0:
        return s * Fraction(m, 1 << 149)
    return s * Fraction(m | 0x800000, 1 << 150) * Fraction(2) ** e


def _neg(u):
    return u >> 31 == 1


def rnd32(v, neg_zero=False):
    """f32 bits of the rational v rounded to nearest even (subnormals kept); neg_zero: the sign of an exact zero."""
    if v == 0:
        return 0x80000000 if neg_zero else 0
    sign = 0x80000000 if v < 0 else 0
    v = abs(v)
    e = v.numerator.bit_length() - v.denominator.bit_length()
    if Fraction(2) ** e > v:
        e -= 1
    q = Fraction(2) ** (max(e, -126) - 23)
    m = v / q
    n = m.numerator // m.denominator
    rest = m - n
    if rest > Fraction(1, 2) or (rest == Fraction(1, 2) and n & 1):
        n += 1
    w = n * q
    if w >= Fraction(2) ** 128:
        return sign | 0x7F800000
    return sign | (_bits(float(w)) if n else 0)


def expected():
    xs, ys, zs = inputs()
    res, flags = [], []
    for a, b, c in zip(xs, ys, zs):
        qa, qb, qc = _q(a), _q(b), _q(c)
        prod_neg = _neg(a) != _neg(b)
        sq = K18.ref_bits(32, a)    # None: a NaN (any payload)
        res += [
            rnd32(qa + qb, _neg(a) and _neg(b)),
            rnd32(qa - qb, _neg(a) and not _neg(b)),
            rnd32(qa * qb, prod_neg),
            rnd32(qa / qc, _neg(a) != _neg(c)),
            0x7FC00000 if sq is None else sq,
            rnd32(qa / 2, _neg(a)),
            rnd32(qa * qc, _neg(a) != _neg(c)),
            rnd32(qa * qc, _neg(a) != _neg(c)),
        ]
        flags.append((qa < qb) | ((qa == qb) << 1) | ((qa > 0) << 2) | ((qb != 0) << 3))
    return res, flags


def live_input():
    xs, ys, zs = inputs()
    return struct.pack(f"<{3 * N}I", *(xs + ys + zs))


def parse_live_output(data):
    if len(data) != (N * OUTS + N) * 4:
        raise AssertionError(f"live output has {len(data)} bytes, expected {(N * OUTS + N) * 4}")
    return list(struct.unpack_from(f"<{N * OUTS}I", data, 0)), list(struct.unpack_from(f"<{N}I", data, N * OUTS * 4))


NAMES = ("a+b", "a-b", "a*b", "a/c", "sqrt(a)", "f32(f64(a)*0.5)", "a*c", "f32(f64(a)*f64(c))")


def check(res, flags, tag):
    want_r, want_f = expected()
    xs, ys, zs = inputs()
    bad = []
    for k in range(N * OUTS):
        w, g = want_r[k], res[k]
        if w != g and not ((w & 0x7FFFFFFF) > 0x7F800000 and (g & 0x7FFFFFFF) > 0x7F800000):
            i = k // OUTS
            bad.append(f"lane {i} {NAMES[k % OUTS]} (a={xs[i]:#010x} b={ys[i]:#010x} c={zs[i]:#010x}): {g:#010x}, "
                       f"expected {w:#010x}")
    for i in range(N):
        if flags[i] != want_f[i]:
            bad.append(f"lane {i} flags (a={xs[i]:#010x} b={ys[i]:#010x}): {flags[i]:#x}, expected {want_f[i]:#x}")
    if bad:
        raise AssertionError(f"{tag}: {len(bad)} wrong: " + "; ".join(bad[:4]))


def sim_run(sim, runner, hsaco):
    xs, ys, zs = inputs()
    mem = sim.SimMemory(high_addr=True)
    px = mem.alloc(4 * N, struct.pack(f"<{N}I", *xs), tag="x")
    py = mem.alloc(4 * N, struct.pack(f"<{N}I", *ys), tag="y")
    pz = mem.alloc(4 * N, struct.pack(f"<{N}I", *zs), tag="z")
    pr = mem.alloc(4 * N * OUTS, b"\xEE" * (4 * N * OUTS), tag="r")
    pf = mem.alloc(4 * N, b"\xEE" * (4 * N), tag="f")
    pt = mem.alloc(64, b"\0" * 64, tag="trap")
    args = (runner.pack_slice(pr, N * OUTS) + runner.pack_slice(pf, N) + runner.pack_slice(px, N) +
            runner.pack_slice(py, N) + runner.pack_slice(pz, N))
    runner.run_bin("amd", hsaco, "g5_sub32", (1, 1, 1), (N, 1, 1), mem, args, trap_addr=pt, has_traps=True)
    trap = struct.unpack("<8I", mem.read_bytes(pt, 32))
    if trap[0] != 0:
        raise AssertionError(f"g5_sub32: unexpected trap {trap[:4]}")
    return (list(struct.unpack(f"<{N * OUTS}I", mem.read_bytes(pr, 4 * N * OUTS))),
            list(struct.unpack(f"<{N}I", mem.read_bytes(pf, 4 * N))))
