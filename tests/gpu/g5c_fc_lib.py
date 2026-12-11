# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""G5c Part C: Vulkan float controls the device may not honour, for tests/gpu/test_g5c_vk_float_controls.sh.

Kernels g5c_f32 / g5c_f64: lane i reads a = x[i], b = y[i] and writes r[3i..3i+2] = a + b, a - b, a * b and
f[i] = bit 0 a < b, bit 1 a == b, bit 2 a != a. Kernel g5c_int: integers only (asks for no float control).

Without --fast-math a Vulkan 1.2/1.3 module asks for SignedZeroInfNanPreserve and RoundingModeRTE on each float width
it uses, and a Vulkan 1.4 module for FPFastMathDefault with no flags (which preserves signed zeros, infinities and
NaNs). Inputs: special lanes (signed zeros, infinities, NaNs, and operands whose sum or difference is zero) and
ordinary lanes (normal operands with exponents in [-10, 10], so every result is a normal number that needs rounding).
The reference is exact: Python's float arithmetic on the f64 operands (correctly rounded binary64), and for f32 the
exact double result (no rounding: the operands' exponents are close) rounded once to binary32.

check() always checks the ordinary lanes; the special lanes only where the kernel preserves signed zeros, infinities
and NaNs for that width (a NaN result is compared as any NaN).
"""

import math
import random
import struct

N = 64

KERNELS = """
@kernel(workgroup = [64, 1, 1])
fn g5c_f32(r: []global f32, f: []global u32, x: []const global f32, y: []const global f32) {
    let i = @global_id_x()
    let a = x[i]
    let b = y[i]
    let o = i * 3u32
    r[o] = a + b
    r[o + 1u32] = a - b
    r[o + 2u32] = a * b
    var fl: u32 = 0u32
    if a < b { fl = fl | 1u32 }
    if a == b { fl = fl | 2u32 }
    if a != a { fl = fl | 4u32 }
    f[i] = fl
}

@kernel(workgroup = [64, 1, 1])
fn g5c_f64(r: []global f64, f: []global u32, x: []const global f64, y: []const global f64) {
    let i = @global_id_x()
    let a = x[i]
    let b = y[i]
    let o = i * 3u32
    r[o] = a + b
    r[o + 1u32] = a - b
    r[o + 2u32] = a * b
    var fl: u32 = 0u32
    if a < b { fl = fl | 1u32 }
    if a == b { fl = fl | 2u32 }
    if a != a { fl = fl | 4u32 }
    f[i] = fl
}

@kernel(workgroup = [64, 1, 1])
fn g5c_int(o: []global u32, x: []const global u32) {
    let i = @global_id_x()
    o[i] = (x[i] ^ 0x5A5A5A5Au32) + i * 3u32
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

fn status(rc: i64) -> u32 {
    if rc == GPU_OK { return 0u32 }
    if rc == GPU_ERR_UNSUPPORTED { return 4u32 }
    return 3u32
}

// stdin: 64 x, 64 y (f32 bits), 64 u, 64 v (f64 bits); stdout: 3 u32 launch status (g5c_f32, g5c_f64, g5c_int:
// 0 ran, 4 GPU_ERR_UNSUPPORTED, 3 failed), 192 f32 results, 64 flags, 192 f64 results, 64 flags, 64 u32 results
fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { io_eprintln("SKIP: no GPU device"); return 77 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    let in_len = 64 * 4 * 2 + 64 * 8 * 2
    let pin = heap_alloc(in_len); defer heap_free(pin)
    if !read_all(pin as *u8, in_len) { io_eprintln("short input"); return 2 }
    let out_len = 12 + 192 * 4 + 64 * 4 + 192 * 8 + 64 * 4 + 64 * 4
    let pout = heap_alloc(out_len); defer heap_free(pout)
    for i in 0..out_len { pout[i] = 0u8 }
    let hx = (pin as *f32)[0..128]
    let hu = ((pin + 512) as *f64)[0..128]
    var dx = gpu_alloc[f32](&dev, 64); defer gpu_free(&dev, &dx)
    var dy = gpu_alloc[f32](&dev, 64); defer gpu_free(&dev, &dy)
    var du = gpu_alloc[f64](&dev, 64); defer gpu_free(&dev, &du)
    var dv = gpu_alloc[f64](&dev, 64); defer gpu_free(&dev, &dv)
    var dr = gpu_alloc[f32](&dev, 192); defer gpu_free(&dev, &dr)
    var dd = gpu_alloc[f64](&dev, 192); defer gpu_free(&dev, &dd)
    var df = gpu_alloc[u32](&dev, 64); defer gpu_free(&dev, &df)
    var di = gpu_alloc[u32](&dev, 64); defer gpu_free(&dev, &di)
    var dio = gpu_alloc[u32](&dev, 64); defer gpu_free(&dev, &dio)
    if gpu_upload(&q, &dx, hx[0..64]) != GPU_OK { return 2 }
    if gpu_upload(&q, &dy, hx[64..128]) != GPU_OK { return 2 }
    if gpu_upload(&q, &du, hu[0..64]) != GPU_OK { return 2 }
    if gpu_upload(&q, &dv, hu[64..128]) != GPU_OK { return 2 }
    if gpu_upload(&q, &di, (pin as *u32)[0..64]) != GPU_OK { return 2 }
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    let st = pout as *u32
    let o32 = pout + 12
    let o64 = o32 + 192 * 4 + 64 * 4
    let oin = o64 + 192 * 8 + 64 * 4
    let rc32 = @gpu_launch(&q, cfg, g5c_f32, gpu_slice(&dr), gpu_slice(&df), gpu_const_slice(&dx), gpu_const_slice(&dy))
    st[0] = status(rc32)
    if rc32 == GPU_OK {
        if gpu_download(&q, (o32 as *f32)[0..192], &dr) != GPU_OK { return 4 }
        if gpu_download(&q, ((o32 + 768) as *u32)[0..64], &df) != GPU_OK { return 4 }
    }
    let rc64 = @gpu_launch(&q, cfg, g5c_f64, gpu_slice(&dd), gpu_slice(&df), gpu_const_slice(&du), gpu_const_slice(&dv))
    st[1] = status(rc64)
    if rc64 == GPU_OK {
        if gpu_download(&q, (o64 as *f64)[0..192], &dd) != GPU_OK { return 4 }
        if gpu_download(&q, ((o64 + 1536) as *u32)[0..64], &df) != GPU_OK { return 4 }
    }
    let rci = @gpu_launch(&q, cfg, g5c_int, gpu_slice(&dio), gpu_const_slice(&di))
    st[2] = status(rci)
    if rci == GPU_OK {
        if gpu_download(&q, (oin as *u32)[0..64], &dio) != GPU_OK { return 4 }
    }
    // a refused kernel is launched again: its line is printed once
    if st[0] == 4u32 {
        let _ = @gpu_launch(&q, cfg, g5c_f32, gpu_slice(&dr), gpu_slice(&df), gpu_const_slice(&dx), gpu_const_slice(&dy))
    }
    if st[1] == 4u32 {
        let _ = @gpu_launch(&q, cfg, g5c_f64, gpu_slice(&dd), gpu_slice(&df), gpu_const_slice(&du), gpu_const_slice(&dv))
    }
    if !write_all(pout, out_len) { return 5 }
    return 0
}
"""


def program():
    return "import std.io\nimport std.os\nimport std.mem\nimport std.gpu\n" + KERNELS + HOST


def _b32(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


def _f32(u):
    return struct.unpack("<f", struct.pack("<I", u))[0]


def _b64(x):
    return struct.unpack("<Q", struct.pack("<d", x))[0]


def _f64(u):
    return struct.unpack("<d", struct.pack("<Q", u))[0]


INF = float("inf")
NAN = float("nan")
SPECIAL = [(0.0, 0.0), (-0.0, -0.0), (-0.0, 0.0), (0.0, -0.0), (INF, -INF), (INF, INF), (-INF, 0.0), (INF, -0.0),
           (NAN, 1.0), (1.0, NAN), (NAN, NAN), (-0.0, 1.0), (1.5, -1.5), (-2.25, 2.25), (3.0, 3.0), (-0.0, -7.0),
           (INF, 2.0), (-INF, -INF), (5.0, -0.0), (-1.0, INF)]


def inputs():
    """x, y (f32 bits), u, v (f64 bits): 64 each; lanes 0..len(SPECIAL)-1 are special."""
    rng = random.Random(0x95C6)

    def ordinary(bits):
        while True:
            e = rng.randint(-10, 10)
            m = 1.0 + rng.random()
            v = math.ldexp(m, e) * (-1 if rng.getrandbits(1) else 1)
            if bits == 32:
                v = _f32(_b32(v))
            if v != 0:
                return v

    xs, ys, us, vs = [], [], [], []
    for a, b in SPECIAL:
        xs.append(_b32(a)); ys.append(_b32(b)); us.append(_b64(a)); vs.append(_b64(b))
    while len(xs) < N:
        xs.append(_b32(ordinary(32))); ys.append(_b32(ordinary(32)))
        us.append(_b64(ordinary(64))); vs.append(_b64(ordinary(64)))
    return xs, ys, us, vs


def live_input():
    xs, ys, us, vs = inputs()
    return struct.pack(f"<{2 * N}I", *(xs + ys)) + struct.pack(f"<{2 * N}Q", *(us + vs))


def _flags(a, b):
    return (a < b) | ((a == b) << 1) | ((a != a) << 2)


def expected():
    """(r32 bits, f32 flags, r64 bits, f64 flags, int results, special32 lanes, special64 lanes)"""
    xs, ys, us, vs = inputs()
    r32, f32, r64, f64, sp32, sp64 = [], [], [], [], set(), set()
    for i in range(N):
        a, b = _f32(xs[i]), _f32(ys[i])
        res = [a + b, a - b, a * b]  # exact in binary64 (close exponents), so one rounding to binary32 below
        r32 += [_b32(v) for v in res]
        f32.append(_flags(a, b))
        if any(not math.isfinite(v) or v == 0 for v in [a, b] + res):
            sp32.add(i)
        p, q = _f64(us[i]), _f64(vs[i])
        res = [p + q, p - q, p * q]
        r64 += [_b64(v) for v in res]
        f64.append(_flags(p, q))
        if any(not math.isfinite(v) or v == 0 for v in [p, q] + res):
            sp64.add(i)
    ints = [((xs[i] ^ 0x5A5A5A5A) + i * 3) & 0xFFFFFFFF for i in range(N)]
    return r32, f32, r64, f64, ints, sp32, sp64


def parse(data):
    want = 12 + 192 * 4 + 64 * 4 + 192 * 8 + 64 * 4 + 64 * 4
    if len(data) != want:
        raise AssertionError(f"live output has {len(data)} bytes, expected {want}")
    st = struct.unpack_from("<3I", data, 0)
    r32 = struct.unpack_from("<192I", data, 12)
    f32 = struct.unpack_from("<64I", data, 12 + 768)
    r64 = struct.unpack_from("<192Q", data, 12 + 1024)
    f64 = struct.unpack_from("<64I", data, 12 + 1024 + 1536)
    ints = struct.unpack_from("<64I", data, 12 + 1024 + 1792)
    return st, r32, f32, r64, f64, ints


def _same(want, got, nan_mask, sign_mask):
    if (want & ~sign_mask) > nan_mask and (got & ~sign_mask) > nan_mask:
        return True  # both NaN
    return want == got


def check(out, special32, special64):
    """Mismatches of the kernels that ran; special lanes of a width only when special<width> is True."""
    st, r32, f32, r64, f64, ints = out
    w32, wf32, w64, wf64, wint, sp32, sp64 = expected()
    xs, ys, us, vs = inputs()
    bad = []
    names = ("a+b", "a-b", "a*b")
    if st[0] == 0:
        for i in range(N):
            if i in sp32 and not special32:
                continue
            for k in range(3):
                if not _same(w32[3 * i + k], r32[3 * i + k], 0x7F800000, 1 << 31):
                    bad.append(f"g5c_f32 lane {i} {names[k]} (a={xs[i]:#010x} b={ys[i]:#010x}): {r32[3 * i + k]:#010x}, expected {w32[3 * i + k]:#010x}")
            if wf32[i] != f32[i]:
                bad.append(f"g5c_f32 lane {i} flags (a={xs[i]:#010x} b={ys[i]:#010x}): {f32[i]:#x}, expected {wf32[i]:#x}")
    if st[1] == 0:
        for i in range(N):
            if i in sp64 and not special64:
                continue
            for k in range(3):
                if not _same(w64[3 * i + k], r64[3 * i + k], 0x7FF0000000000000, 1 << 63):
                    bad.append(f"g5c_f64 lane {i} {names[k]} (a={us[i]:#018x} b={vs[i]:#018x}): {r64[3 * i + k]:#018x}, expected {w64[3 * i + k]:#018x}")
            if wf64[i] != f64[i]:
                bad.append(f"g5c_f64 lane {i} flags: {f64[i]:#x}, expected {wf64[i]:#x}")
    if st[2] == 0 and list(ints) != wint:
        bad.append("g5c_int: wrong results")
    return bad


def self_check():
    """The f32 reference needs no double rounding: every ordinary f32 result is exact in binary64."""
    from fractions import Fraction
    xs, ys, _us, _vs = inputs()
    _w32, _wf32, _w64, _wf64, _wint, sp32, _sp64 = expected()
    for i in range(N):
        if i in sp32:
            continue
        a, b = _f32(xs[i]), _f32(ys[i])
        for exact, dbl in ((Fraction(a) + Fraction(b), a + b), (Fraction(a) - Fraction(b), a - b),
                           (Fraction(a) * Fraction(b), a * b)):
            assert Fraction(dbl) == exact, (i, a, b)
    assert len(sp32) >= len(SPECIAL) and len(sp32) < N // 2, sorted(sp32)
