# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""G5b Part B: f32/f64 (and f16 conversion) subnormals on Vulkan, for tests/gpu/test_g5b_vk_denorm.sh.

Kernel g5b_dn: lane i reads a = x[i], b = y[i] (f32) and p = u[i], q = v[i] (f64) and writes
  r[6i..6i+5] (f32): a + b, a - b, a * b, a * 0.5, f32(p), f32(f64(a) * 0.25)
  d[4i..4i+3] (f64): p + q, p - q, p * q, f64(a) * f64(b)
  f[i] (u32): bit 0 a < b, 1 a == b, 2 a > 0, 3 b != 0, 4 p < q, 5 p > 0, 6 q != 0
Only operations the Vulkan precision rules make correctly rounded (add, sub, mul, conversions, compares), so the
reference is exact: rational arithmetic rounded once (round to nearest even, subnormals kept). The inputs are
subnormal or near the smallest normal, so a kernel that flushes subnormals (operands or results) gets some wrong.
Nothing is contractible, so --fast-math gives the same results.

Kernel g5b_h16: lane i writes h[i] = @f32_to_f16(w[i]) and g[i] = @f16_to_f32(k[i]) for f16 subnormal results and
inputs. Since G5c these are integer sequences on every Vulkan version (no f16 type, so no DenormPreserve 16), exact
whatever the device does with float subnormals: mismatches() compares them with the exact reference only, also with
allow_flush (tests/gpu/test_g5c_vk_half.sh checks every f16 value and 1.5 million f32 inputs).

A zero result is compared without its sign (the sign of a zero is not what this test is about).

flush_variants() models a device that does not keep subnormals (Vulkan allows that without DenormPreserve): per float
format, subnormal inputs may read as zero (DAZ) and subnormal results may be written as zero (FTZ, with tininess
detected after or before rounding).
"""

import random
import struct
from fractions import Fraction

N = 64
O32 = 6
O64 = 4

KERNEL = """
@kernel(workgroup = [64, 1, 1])
fn g5b_dn(r: []global f32, d: []global f64, f: []global u32, x: []const global f32, y: []const global f32,
          u: []const global f64, v: []const global f64) {
    let i = @global_id_x()
    let a = x[i]
    let b = y[i]
    let p = u[i]
    let q = v[i]
    let o = i * 6u32
    r[o] = a + b
    r[o + 1u32] = a - b
    r[o + 2u32] = a * b
    r[o + 3u32] = a * 0.5f32
    r[o + 4u32] = p as f32
    r[o + 5u32] = ((a as f64) * 0.25f64) as f32
    let e = i * 4u32
    d[e] = p + q
    d[e + 1u32] = p - q
    d[e + 2u32] = p * q
    d[e + 3u32] = (a as f64) * (b as f64)
    var fl: u32 = 0u32
    if a < b { fl = fl | 1u32 }
    if a == b { fl = fl | 2u32 }
    if a > 0.0f32 { fl = fl | 4u32 }
    if b != 0.0f32 { fl = fl | 8u32 }
    if p < q { fl = fl | 16u32 }
    if p > 0.0f64 { fl = fl | 32u32 }
    if q != 0.0f64 { fl = fl | 64u32 }
    f[i] = fl
}
"""

KERNEL16 = """
@kernel(workgroup = [64, 1, 1])
fn g5b_h16(h: []global u16, g: []global f32, w: []const global f32, k: []const global u16) {
    let i = @global_id_x()
    h[i] = @f32_to_f16(w[i])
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

// stdin: 64 x, 64 y (f32 bits), 64 u, 64 v (f64 bits), 64 w (f32 bits), 64 k (f16 bits, u16)
// stdout: 384 f32 results, 256 f64 results, 64 flags, 64 f16 bits and 64 f32 results
fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { io_eprintln("SKIP: no GPU device"); return 77 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    let in_len = 64 * 4 * 2 + 64 * 8 * 2 + 64 * 4 + 64 * 2
    let pin = heap_alloc(in_len); defer heap_free(pin)
    if !read_all(pin as *u8, in_len) { io_eprintln("short input"); return 2 }
    let hx = (pin as *f32)[0..128]
    let hu = ((pin + 512) as *f64)[0..128]
    let hw = ((pin + 1536) as *f32)[0..64]
    let hk = ((pin + 1792) as *u16)[0..64]
    let pr = heap_alloc(384 * 4); defer heap_free(pr)
    let pd = heap_alloc(256 * 8); defer heap_free(pd)
    let pf = heap_alloc(64 * 4); defer heap_free(pf)
    let ph = heap_alloc(64 * 2); defer heap_free(ph)
    let pg = heap_alloc(64 * 4); defer heap_free(pg)
    var dx = gpu_alloc[f32](&dev, 64); defer gpu_free(&dev, &dx)
    var dy = gpu_alloc[f32](&dev, 64); defer gpu_free(&dev, &dy)
    var du = gpu_alloc[f64](&dev, 64); defer gpu_free(&dev, &du)
    var dv = gpu_alloc[f64](&dev, 64); defer gpu_free(&dev, &dv)
    var dr = gpu_alloc[f32](&dev, 384); defer gpu_free(&dev, &dr)
    var dd = gpu_alloc[f64](&dev, 256); defer gpu_free(&dev, &dd)
    var df = gpu_alloc[u32](&dev, 64); defer gpu_free(&dev, &df)
    if gpu_upload(&q, &dx, hx[0..64]) != GPU_OK { return 2 }
    if gpu_upload(&q, &dy, hx[64..128]) != GPU_OK { return 2 }
    if gpu_upload(&q, &du, hu[0..64]) != GPU_OK { return 2 }
    if gpu_upload(&q, &dv, hu[64..128]) != GPU_OK { return 2 }
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    let rc = @gpu_launch(&q, cfg, g5b_dn, gpu_slice(&dr), gpu_slice(&dd), gpu_slice(&df), gpu_const_slice(&dx),
                         gpu_const_slice(&dy), gpu_const_slice(&du), gpu_const_slice(&dv))
    if rc != GPU_OK { io_eprintln("launch g5b_dn failed"); return 3 }
    if gpu_download(&q, (pr as *f32)[0..384], &dr) != GPU_OK { return 4 }
    if gpu_download(&q, (pd as *f64)[0..256], &dd) != GPU_OK { return 4 }
    if gpu_download(&q, (pf as *u32)[0..64], &df) != GPU_OK { return 4 }
    if !write_all(pr as *u8, 384 * 4) || !write_all(pd as *u8, 256 * 8) || !write_all(pf as *u8, 64 * 4) { return 5 }
    var dw = gpu_alloc[f32](&dev, 64); defer gpu_free(&dev, &dw)
    var dk = gpu_alloc[u16](&dev, 64); defer gpu_free(&dev, &dk)
    var dh = gpu_alloc[u16](&dev, 64); defer gpu_free(&dev, &dh)
    var dg = gpu_alloc[f32](&dev, 64); defer gpu_free(&dev, &dg)
    if gpu_upload(&q, &dw, hw) != GPU_OK { return 2 }
    if gpu_upload(&q, &dk, hk) != GPU_OK { return 2 }
    let rc16 = @gpu_launch(&q, cfg, g5b_h16, gpu_slice(&dh), gpu_slice(&dg), gpu_const_slice(&dw), gpu_const_slice(&dk))
    if rc16 != GPU_OK { io_eprintln("launch g5b_h16 failed"); return 3 }
    if gpu_download(&q, (ph as *u16)[0..64], &dh) != GPU_OK { return 4 }
    if gpu_download(&q, (pg as *f32)[0..64], &dg) != GPU_OK { return 4 }
    if !write_all(ph as *u8, 64 * 2) || !write_all(pg as *u8, 64 * 4) { return 5 }
    return 0
}
"""


def program(live=False):
    src = "import std.io\nimport std.os\nimport std.mem\nimport std.gpu\n" + KERNEL + KERNEL16
    return src + (HOST if live else "\nfn main() -> i32 { return 0i32 }\n")


def _b32(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


def _b64(x):
    return struct.unpack("<Q", struct.pack("<d", x))[0]


def _q32(u):
    s = -1 if u >> 31 else 1
    e, m = (u >> 23) & 0xFF, u & 0x7FFFFF
    return s * (Fraction(m, 1 << 149) if e == 0 else Fraction(m | 0x800000, 1 << 150) * Fraction(2) ** e)


def _q64(u):
    s = -1 if u >> 63 else 1
    e, m = (u >> 52) & 0x7FF, u & 0xFFFFFFFFFFFFF
    return s * (Fraction(m, 1 << 1074) if e == 0 else Fraction(m | (1 << 52), 1 << 1075) * Fraction(2) ** e)


def _q16(u):
    s = -1 if u >> 15 else 1
    e, m = (u >> 10) & 0x1F, u & 0x3FF
    return s * (Fraction(m, 1 << 24) if e == 0 else Fraction(m | 0x400, 1 << 25) * Fraction(2) ** e)


def _rnd(v, mant, emin, ebias, ebits):
    """Bits of the rational v rounded to nearest even in a binary format with `mant` fraction bits (subnormals kept)."""
    if v == 0:
        return 0
    sign = 1 << (mant + ebits) if v < 0 else 0
    v = abs(v)
    e = v.numerator.bit_length() - v.denominator.bit_length()
    if Fraction(2) ** e > v:
        e -= 1
    while Fraction(2) ** (e + 1) <= v:
        e += 1
    ee = max(e, emin)
    ulp = Fraction(2) ** (ee - mant)
    m = v / ulp
    n = m.numerator // m.denominator
    rest = m - n
    if rest > Fraction(1, 2) or (rest == Fraction(1, 2) and n & 1):
        n += 1
    if n == 0:
        return sign
    if n >= 1 << (mant + 1):
        n >>= 1
        ee += 1
    if ee > ebias:
        return sign | (((1 << ebits) - 1) << mant)
    if n < 1 << mant:
        return sign | n                       # subnormal
    return sign | ((ee + ebias) << mant) | (n - (1 << mant))


def rnd32(v):
    return _rnd(v, 23, -126, 127, 8)


def rnd64(v):
    return _rnd(v, 52, -1022, 1023, 11)


def rnd16(v):
    return _rnd(v, 10, -14, 15, 5)


def inputs():
    """x, y (f32 bits), u, v (f64 bits), w (f32 bits), k (f16 bits): 64 each."""
    rng = random.Random(0x95B5)
    sub32 = [0x00000001, 0x00000002, 0x00000003, 0x007FFFFF, 0x00400000, 0x00123457, 0x00000101, 0x0000FFFF]
    xs = sub32 + [u | 0x80000000 for u in sub32[:4]] + [0x00800000, 0x00800001, 0x00FFFFFF, 0x80800000,
                                                        _b32(2.0 ** -125), _b32(1.5 * 2.0 ** -110), 0x00000001, 0x00400001]
    ys = [0x00000001, 0x00000001, 0x80000002, 0x00000001, 0x00400000, 0x80123456, _b32(2.0 ** 20), _b32(3.0 * 2 ** 30),
          0x00000005, 0x80000001, _b32(2.0 ** 23), 0x807FFFFF, 0x80000001, 0x00000001, _b32(2.0 ** -30),
          _b32(-(2.0 ** -27)), 0x00000001, 0x00800000, 0x00400001, _b32(2.0 ** 70)]
    while len(xs) < N:
        xs.append(rng.getrandbits(23) | (rng.getrandbits(1) << 31))
    while len(ys) < N:
        e = rng.choice((0, 0, 1, 2, 20, 120))
        ys.append(((e << 23) | rng.getrandbits(23)) | (rng.getrandbits(1) << 31))
    sub64 = [0x1, 0x2, 0xFFFFFFFFFFFFF, 0x8000000000000, 0x123456789ABCD, 0x10000000000000, 0x10000000000001]
    us = sub64 + [u | (1 << 63) for u in sub64[:3]] + [_b64(2.0 ** -540), _b64(1.5 * 2.0 ** -530), _b64(2.0 ** -1000),
                                                       _b64(2.0 ** -126), _b64(2.0 ** -149), _b64(1.75 * 2.0 ** -140)]
    vs = [0x1, 0x8000000000001, 0x1, 0x8000000000000, _b64(2.0 ** 60), (1 << 63) | 0x123456789ABCC, 0x1,
          0x1, (1 << 63) | 0x2, 0x5, _b64(2.0 ** -500), _b64(3.0 * 2.0 ** -530), _b64(2.0 ** -40),
          _b64(1.0), _b64(0.75), _b64(2.0 ** -3)]
    while len(us) < N:
        us.append(rng.getrandbits(52) | (rng.getrandbits(1) << 63) if len(us) % 2 else
                  _b64(rng.choice((1.0, 1.25, 1.5, 1.75)) * 2.0 ** -rng.randrange(126, 160)))
    while len(vs) < N:
        e = rng.choice((0, 0, 1, 2, 3))
        vs.append(((e << 52) | rng.getrandbits(52)) | (rng.getrandbits(1) << 63) if e else
                  _b64(rng.choice((1.0, 3.0)) * 2.0 ** -rng.randrange(500, 560)))
    ws = [_b32(m * 2.0 ** -e) for m, e in ((1.0, 24), (1.0, 15), (1.5, 20), (1.0, 25), (3.0, 26), (1.0, 14),
                                           (1.999, 15), (1.25, 17))]
    while len(ws) < N:
        ws.append(_b32(rng.choice((1.0, 1.125, 1.5, 1.75)) * 2.0 ** -rng.randrange(14, 26)))
    ks = [0x0001, 0x0002, 0x03FF, 0x0200, 0x8001, 0x0400, 0x0123, 0x83FF]
    while len(ks) < N:
        ks.append(rng.getrandbits(10) | (rng.getrandbits(1) << 15))
    return xs[:N], ys[:N], us[:N], vs[:N], ws[:N], ks[:N]


_MIN32, _MIN64, _MIN16 = Fraction(2) ** -126, Fraction(2) ** -1022, Fraction(2) ** -14
_KEEP = (False, None)
# per format: (subnormal inputs read as zero, subnormal results written as zero: None, "after" or "before" rounding)
MODES = [(daz, ftz) for daz in (False, True) for ftz in (None, "after", "before")]


def _in(q, mode, lo):
    return Fraction(0) if mode[0] and 0 < abs(q) < lo else q


def _out(v, mode, lo, rnd, signbit):
    u = rnd(v)
    if mode[1] == "before" and 0 < abs(v) < lo:
        return signbit if v < 0 else 0
    if mode[1] == "after" and u & ~signbit and rnd(abs(v)) < rnd(lo):
        return u & signbit
    return u


def _model(m32, m64, m16):
    """Results with each format's subnormal handling: m32/m64/m16 are entries of MODES (_KEEP: exact)."""
    xs, ys, us, vs, ws, ks = inputs()
    s32, s64, s16 = 1 << 31, 1 << 63, 1 << 15
    r, d, f = [], [], []
    for a, b, p, q in zip(xs, ys, us, vs):
        qa, qb = _in(_q32(a), m32, _MIN32), _in(_q32(b), m32, _MIN32)
        qp, qq = _in(_q64(p), m64, _MIN64), _in(_q64(q), m64, _MIN64)
        r += [_out(v, m32, _MIN32, rnd32, s32) for v in (qa + qb, qa - qb, qa * qb, qa / 2)]
        r.append(_out(qp, m32, _MIN32, rnd32, s32))
        r.append(_out(qa / 4, m32, _MIN32, rnd32, s32))
        d += [_out(v, m64, _MIN64, rnd64, s64) for v in (qp + qq, qp - qq, qp * qq, qa * qb)]
        f.append((qa < qb) | ((qa == qb) << 1) | ((qa > 0) << 2) | ((qb != 0) << 3) | ((qp < qq) << 4) |
                 ((qp > 0) << 5) | ((qq != 0) << 6))
    h = [_out(_in(_q32(w), m32, _MIN32), m16, _MIN16, rnd16, s16) for w in ws]
    g = [_out(_in(_q16(k), m16, _MIN16), m32, _MIN32, rnd32, s32) for k in ks]
    return r, d, f, h, g


def expected():
    return _model(_KEEP, _KEEP, _KEEP)


def flush_variants():
    """Every combination of per-format subnormal handling for the f32/f64 results (and the f16 conversions, which
    mismatches() checks against the exact reference only)."""
    out = []
    for m32 in MODES:
        for m64 in MODES:
            out.append(_model(m32, m64, m32 if m64 == _KEEP else m64))
    for m16 in MODES:
        for m32 in MODES:
            out.append(_model(m32, _KEEP, m16))
    return out


def live_input():
    xs, ys, us, vs, ws, ks = inputs()
    return (struct.pack(f"<{2 * N}I", *(xs + ys)) + struct.pack(f"<{2 * N}Q", *(us + vs)) +
            struct.pack(f"<{N}I", *ws) + struct.pack(f"<{N}H", *ks))


def parse_live_output(data):
    base = N * O32 * 4 + N * O64 * 8 + N * 4
    if len(data) != base + N * 2 + N * 4:
        raise AssertionError(f"live output has {len(data)} bytes, expected {base + N * 6}")
    r = list(struct.unpack_from(f"<{N * O32}I", data, 0))
    d = list(struct.unpack_from(f"<{N * O64}Q", data, N * O32 * 4))
    f = list(struct.unpack_from(f"<{N}I", data, N * O32 * 4 + N * O64 * 8))
    h = list(struct.unpack_from(f"<{N}H", data, base))
    g = list(struct.unpack_from(f"<{N}I", data, base + N * 2))
    return r, d, f, h, g


N32 = ("a+b", "a-b", "a*b", "a*0.5", "f32(p)", "f32(f64(a)*0.25)")
N64 = ("p+q", "p-q", "p*q", "f64(a)*f64(b)")


def _same(want, got, signbit):
    return want == got or (want & ~signbit == 0 and got & ~signbit == 0)


def _any_same(alts, got, signbit):
    return any(_same(w, got, signbit) for w in alts)


def mismatches(out, allow_flush=False):
    """Every result of `out` (parse_live_output) that differs from the exact reference (with allow_flush: from the
    exact reference and from every flush_variants() model)."""
    r, d, f, h, g = out
    models = [expected()] + (flush_variants() if allow_flush else [])
    wr, wd, wf, wh, wg = models[0]
    xs, ys, us, vs, ws, ks = inputs()
    bad = []
    for k in range(N * O32):
        if not _any_same([m[0][k] for m in models], r[k], 1 << 31):
            i = k // O32
            bad.append(f"lane {i} {N32[k % O32]} (a={xs[i]:#010x} b={ys[i]:#010x} p={us[i]:#018x}): {r[k]:#010x}, expected {wr[k]:#010x}")
    for k in range(N * O64):
        if not _any_same([m[1][k] for m in models], d[k], 1 << 63):
            i = k // O64
            bad.append(f"lane {i} {N64[k % O64]} (p={us[i]:#018x} q={vs[i]:#018x} a={xs[i]:#010x} b={ys[i]:#010x}): {d[k]:#018x}, expected {wd[k]:#018x}")
    for i in range(N):
        if f[i] not in [m[2][i] for m in models]:
            bad.append(f"lane {i} flags (a={xs[i]:#010x} b={ys[i]:#010x} p={us[i]:#018x} q={vs[i]:#018x}): {f[i]:#x}, expected {wf[i]:#x}")
    for i in range(N):  # integer sequences: exact on every device
        if not _same(wh[i], h[i], 1 << 15):
            bad.append(f"lane {i} f32_to_f16(w={ws[i]:#010x}): {h[i]:#06x}, expected {wh[i]:#06x}")
        if not _same(wg[i], g[i], 1 << 31):
            bad.append(f"lane {i} f16_to_f32(k={ks[i]:#06x}): {g[i]:#010x}, expected {wg[i]:#010x}")
    return bad


def self_check():
    """The reference agrees with the host's IEEE arithmetic wherever Python floats give the same rounding."""
    xs, ys, us, vs, _ws, _ks = inputs()
    wr, wd, _wf, _wh, _wg = expected()
    for i, (a, b, p, q) in enumerate(zip(xs, ys, us, vs)):
        fa, fb = struct.unpack("<f", struct.pack("<I", a))[0], struct.unpack("<f", struct.pack("<I", b))[0]
        fp, fq = struct.unpack("<d", struct.pack("<Q", p))[0], struct.unpack("<d", struct.pack("<Q", q))[0]
        for k, v in ((0, fp + fq), (1, fp - fq), (2, fp * fq), (3, fa * fb)):
            assert _same(wd[4 * i + k], _b64(v), 1 << 63), (i, k)
        assert _same(wr[6 * i + 4], _b32(fp) if abs(fp) < 3e38 else wr[6 * i + 4], 1 << 31), i


def count_flushed(out):
    """How many results differ from the exact reference (on a device that flushes: the flushed ones)."""
    r, d, f, h, g = out
    wr, wd, wf, wh, wg = expected()
    n = sum(1 for a, b in zip(wr, r) if not _same(a, b, 1 << 31))
    n += sum(1 for a, b in zip(wd, d) if not _same(a, b, 1 << 63))
    n += sum(1 for a, b in zip(wf, f) if a != b)
    n += sum(1 for a, b in zip(wh, h) if not _same(a, b, 1 << 15))
    n += sum(1 for a, b in zip(wg, g) if not _same(a, b, 1 << 31))
    return n


def count_subnormal_results():
    """How many reference results (or their operands) are subnormal: the test is only as strong as this count."""
    wr, wd, _wf, wh, wg = expected()
    n = sum(1 for v in wr if v & 0x7F800000 == 0 and v & 0x7FFFFF)
    n += sum(1 for v in wd if (v >> 52) & 0x7FF == 0 and v & 0xFFFFFFFFFFFFF)
    n += sum(1 for v in wh if v & 0x7C00 == 0 and v & 0x3FF)
    return n
