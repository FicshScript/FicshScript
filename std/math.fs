// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
//
// This file is a Runtime Component under Section 5.2 of the License.

// std/math.fs - Zero-Dependency General-Purpose Math, Trig, SIMD & PRNG

const MATH_PI: f64      = 3.141592653589793
const MATH_TAU: f64     = 6.283185307179586
const MATH_HALF_PI: f64 = 1.5707963267948966
const MATH_INV_TAU: f64 = 0.15915494309189535

union _F64Bits { f: f64, u: u64 }
union _F32Bits { f: f32, u: u32 }

@inline(always)
fn min_i64(a: i64, b: i64) -> i64 {
    if a < b { return a }
    return b
}

@inline(always)
fn max_i64(a: i64, b: i64) -> i64 {
    if a > b { return a }
    return b
}

@inline(always)
fn abs_i64(x: i64) -> i64 {
    if x < 0 { return -x }
    return x
}

@inline(always)
fn abs_f64(x: f64) -> f64 {
    var b: _F64Bits
    b.f = x
    b.u = b.u & (0x7FFFFFFFFFFFFFFF as u64)
    return b.f
}

@inline(always)
fn abs_f32(x: f32) -> f32 {
    var b: _F32Bits
    b.f = x
    b.u = b.u & (0x7FFFFFFF as u32)
    return b.f
}

@inline(always)
fn clamp_f64(x: f64, lo: f64, hi: f64) -> f64 {
    if x < lo { return lo }
    if x > hi { return hi }
    return x
}

@inline(always)
fn clamp_f32(x: f32, lo: f32, hi: f32) -> f32 {
    if x < lo { return lo }
    if x > hi { return hi }
    return x
}

@inline(always)
fn floor_f64(x: f64) -> f64 {
    // |x| >= 2^52 is already integral, and +/-inf and NaN (which fail both compares) pass
    // through unchanged. None of them survive the i64 round trip below.
    if !(x < 4503599627370496.0 && x > -4503599627370496.0) { return x }
    let i = x as i64
    let fi = i as f64
    if x < fi { return fi - 1.0 }
    return fi
}

// 1/(2*pi) as a big-endian binary fraction: word k (k >= 1) holds fraction bits
// 64*(k-1)+1 .. 64*k; word 0 is the (zero) integer part. 1216 bits cover every finite f64.
const _MATH_INV_TAU_BITS: [20]u64 = [
    0x0000000000000000, 0x28BE60DB9391054A,
    0x7F09D5F47D4D3770, 0x36D8A5664F10E410,
    0x7F9458EAF7AEF158, 0x6DC91B8E909374B8,
    0x01924BBA82746487, 0x3F877AC72C4A69CF,
    0xBA208D7D4BAED121, 0x3A671C09AD17DF90,
    0x4E64758E60D4CE7D, 0x272117E2EF7E4A0E,
    0xC7FE25FFF7816603, 0xFBCBC462D6829B47,
    0xDB4D9FB3C9F2C26D, 0xD3D18FD9A797FA8B,
    0x5D49EEB1FAF97C5E, 0xCF41CE7DE294A4BA,
    0x9AFED7EC47E35742, 0x1580CC11BF1EDAEA,
]

// High 64 bits of the 128-bit product a * b.
fn _math_mulhi_u64(a: u64, b: u64) -> u64 {
    let m32 = 0xFFFFFFFF as u64
    let a0 = a & m32
    let a1 = a >> 32
    let b0 = b & m32
    let b1 = b >> 32
    let p01 = a0 * b1
    let p10 = a1 * b0
    let mid = ((a0 * b0) >> 32) + (p01 & m32) + (p10 & m32)
    return a1 * b1 + (p01 >> 32) + (p10 >> 32) + (mid >> 32)
}

// 64 bits of _MATH_INV_TAU_BITS starting at bit p (bit 0 = MSB of word 0), 0 <= p <= 1216.
fn _math_inv_tau_window(p: i64) -> u64 {
    let w = p >> 6
    let sh = p & 63
    let hi = _MATH_INV_TAU_BITS[w]
    if sh == 0 { return hi }
    return (hi << sh) | (_MATH_INV_TAU_BITS[w + 1] >> (64 - sh))
}

// Payne-Hanek reduction for finite |x| >= 2^20: r in [-pi, pi] with r == x (mod 2*pi).
// Writing |x| = m * 2^e, only the 1/(2*pi) bits below weight 2^-e affect the fractional
// part of |x| / (2*pi); a 192-bit slice of them gives that fraction to 128 bits.
fn _math_rem_tau_large(x: f64) -> f64 {
    var b: _F64Bits
    b.f = x
    let m = (b.u & (0x000FFFFFFFFFFFFF as u64)) | (0x0010000000000000 as u64)
    let e = (((b.u >> 52) & (0x7FF as u64)) as i64) - 1075
    let p = 64 + e
    let w0 = _math_inv_tau_window(p)
    let w1 = _math_inv_tau_window(p + 64)
    let w2 = _math_inv_tau_window(p + 128)
    // Bits 64..191 of m * (w0:w1:w2); bits above 191 are the integer part of |x| / (2*pi).
    let lo1 = m * w1
    let g = lo1 + _math_mulhi_u64(m, w2)
    var carry: u64 = 0
    if g < lo1 { carry = 1 as u64 }
    let f = m * w0 + _math_mulhi_u64(m, w1) + carry
    // Reading the top word as signed centres the fraction on [-1/2, 1/2).
    let t = ((f as i64) as f64) + (((g >> 11) as i64) as f64) * 1.1102230246251565e-16  // 2^-53
    let r = t * 5.421010862427522e-20 * MATH_TAU  // 2^-64
    if x < 0.0 { return -r }
    return r
}

// Out-of-line part of _math_reduce_tau: NaN for +/-inf and NaN, Payne-Hanek otherwise.
fn _math_reduce_tau_slow(x: f64) -> f64 {
    var b: _F64Bits
    b.f = x
    if (b.u & (0x7FF0000000000000 as u64)) == (0x7FF0000000000000 as u64) {
        b.u = 0x7FF8000000000000 as u64  // quiet NaN
        return b.f
    }
    return _math_rem_tau_large(x)
}

// x reduced into [-pi, pi] (up to rounding) with the same value mod 2*pi; NaN for +/-inf and NaN.
@inline(always)
fn _math_reduce_tau(x: f64) -> f64 {
    if x < 1048576.0 && x > -1048576.0 {
        // |q| < 2^18: floor via i64 is exact, and one-constant reduction error stays ~1e-10.
        let q = (x + MATH_PI) * MATH_INV_TAU
        var k = (q as i64) as f64
        if q < k { k = k - 1.0 }
        return x - k * MATH_TAU
    }
    return _math_reduce_tau_slow(x)
}

// 11th-order Horner polynomial after folding |x| <= 3*pi/2 into [-pi/2, pi/2].
@inline(always)
fn _math_sin_kernel(x_in: f64) -> f64 {
    var x = x_in
    if x > MATH_HALF_PI {
        x = MATH_PI - x
    } else if x < -MATH_HALF_PI {
        x = -MATH_PI - x
    }
    let x2 = x * x
    let c11: f64 = -0.00000002505210838544172
    let c9:  f64 =  0.0000027557319223985893
    let c7:  f64 = -0.0001984126984126984
    let c5:  f64 =  0.008333333333333333
    let c3:  f64 = -0.16666666666666666
    let poly = c3 + x2 * (c5 + x2 * (c7 + x2 * (c9 + x2 * c11)))
    return x + x * (x2 * poly)
}

// Range-reduced sin(x) for every f64: Payne-Hanek for |x| >= 2^20, NaN for +/-inf and NaN.
fn sin_f64(x_in: f64) -> f64 {
    return _math_sin_kernel(_math_reduce_tau(x_in))
}

// cos(x) = sin(x + pi/2), with the shift applied after reduction so it survives huge |x|.
fn cos_f64(x: f64) -> f64 {
    return _math_sin_kernel(_math_reduce_tau(x) + MATH_HALF_PI)
}

@inline(always)
fn dot_f32x4(a: f32x4, b: f32x4) -> f32 {
    return f32x4.hadd(a * b)
}

// Fast 64-bit xorshift* PRNG
struct Rng64 {
    state: u64,
}

fn rng_init(r: *Rng64, seed: u64) {
    var s = seed
    if s == 0 { s = 0x9E3779B97F4A7C15 as u64 }
    r.state = s
}

fn rng_next(r: *Rng64) -> u64 {
    var x = r.state
    x = x ^ (x >> 12)
    x = x ^ (x << 25)
    x = x ^ (x >> 27)
    r.state = x
    return x * (0x2545F4914F6CDD1D as u64)
}
