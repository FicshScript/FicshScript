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
    let i = x as i64
    let fi = i as f64
    if x < fi { return fi - 1.0 }
    return fi
}

// Accurate range-reduced sin(x) using zero-division 11th-order Horner polynomial on [-pi/2, pi/2]
fn sin_f64(x_in: f64) -> f64 {
    // Reduce modulo 2*pi into [-pi, pi] using precomputed 1/(2*pi)
    let k = floor_f64((x_in + MATH_PI) * MATH_INV_TAU)
    var x = x_in - k * MATH_TAU
    // Fold into [-pi/2, pi/2]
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

fn cos_f64(x: f64) -> f64 {
    return sin_f64(x + MATH_HALF_PI)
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
