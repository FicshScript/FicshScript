// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// tests/test_phase_d_autovec.fs — Lightweight Auto-Vectorization Verification
// Tests: f32, f64, i32 counted loops, odd/non-multiple trip counts (0..19),
// in-place transforms, AND overlapping/aliased pointers (proving runtime alias
// guard falls back cleanly to scalar execution without corrupting dependencies!).
// =============================================================================

import std.io
import std.testing

@inline(never)
fn saxpy_f32(dst: *f32, src: *f32, a: f32, n: i64) {
    var i: i64 = 0
    while i < n {
        dst[i] = dst[i] + a * src[i]
        i += 1
    }
}

@inline(never)
fn add_f64(out: *f64, a: *f64, b: *f64, n: i64) {
    var i: i64 = 0
    while i < n {
        out[i] = a[i] + b[i]
        i += 1
    }
}

@inline(never)
fn mul_add_i32(out: *i32, a: *i32, k: i32, n: i64) {
    var i: i64 = 0
    while i < n {
        out[i] = out[i] + a[i] * k
        i += 1
    }
}

// Prefix-sum-like overlapping write: dst = &buf[1], src = &buf[0]
// MUST fall back to scalar via runtime alias guard so buf[i+1] sees updated buf[i]!
@inline(never)
fn copy_plus_one_f32(dst: *f32, src: *f32, n: i64) {
    var i: i64 = 0
    while i < n {
        dst[i] = src[i] + 1.0f32
        i += 1
    }
}

@inline(never)
fn sum_reduce_i64(p: *const i64, n: i64) -> i64 {
    var acc: i64 = 0
    var i: i64 = 0
    while i < n {
        acc += p[i]
        i += 1
    }
    return acc
}

@inline(never)
fn sum_reduce_i32(p: *const i32, n: i64) -> i32 {
    var acc: i32 = 0 as i32
    var i: i64 = 0
    while i < n {
        acc = (acc + p[i]) as i32
        i += 1
    }
    return acc
}

fn main() -> i64 {
    // 1. f32 SAXPY across all lengths 0..19 (exercises 0, remainder-only, 1 vec + rem, unrolled vec + rem!)
    var fx: [24]f32
    var fy: [24]f32
    for n in 0..20 {
        for i in 0..24 {
            fx[i] = (i as f32) * 1.5f32
            fy[i] = (i as f32) + 2.0f32
        }
        saxpy_f32(&fx[0], &fy[0], 3.0f32, n)
        var ok: bool = true
        for i in 0..24 {
            var want = (i as f32) * 1.5f32
            if i < n { want = want + 3.0f32 * ((i as f32) + 2.0f32) }
            if fx[i] != want { ok = false }
        }
        test_expect(ok, "autovec saxpy_f32 exact for length")
    }

    // 2. f64 add_f64
    var da: [17]f64
    var db: [17]f64
    var dc: [17]f64
    for i in 0..17 {
        da[i] = (i as f64) * 0.5
        db[i] = (i as f64) * 2.25
        dc[i] = 0.0
    }
    add_f64(&dc[0], &da[0], &db[0], 17)
    var ok_d: bool = true
    for i in 0..17 {
        if dc[i] != ((i as f64) * 2.75) { ok_d = false }
    }
    test_expect(ok_d, "autovec add_f64 exact for length 17")

    // 3. i32 mul_add_i32 (tests SSE2 fallback i32x4 mul on baseline AND AVX2 i32x8 on v3/native!)
    var ia: [19]i32
    var io: [19]i32
    for i in 0..19 {
        ia[i] = (i - 5) as i32
        io[i] = (i * 10) as i32
    }
    mul_add_i32(&io[0], &ia[0], 7 as i32, 19)
    var ok_i: bool = true
    for i in 0..19 {
        let want = (i * 10 + (i - 5) * 7) as i32
        if io[i] != want { ok_i = false }
    }
    test_expect(ok_i, "autovec mul_add_i32 exact for length 19")

    // 4. CRITICAL ALIASING TEST: overlapping dst = &alias_buf[1], src = &alias_buf[0]
    // Scalar semantics produce [1, 2, 3, 4, ..., 17]. Broken unguarded SIMD would produce [1, 2, 1, 1, ...]!!
    var abuf: [18]f32
    for i in 0..18 { abuf[i] = 0.0f32 }
    abuf[0] = 1.0f32
    copy_plus_one_f32(&abuf[1], &abuf[0], 16)
    var ok_alias: bool = true
    for i in 0..17 {
        if abuf[i] != ((i + 1) as f32) { ok_alias = false }
    }
    test_expect(ok_alias, "runtime alias guard preserves loop-carried dependency!")

    // 5. Exact 2's-complement integer sum-reduction auto-vectorization (i64 & i32 across odd lengths!)
    var r64: [35]i64
    var r32: [35]i32
    for i in 0..35 {
        r64[i] = (i - 10) * 1000000007
        r32[i] = ((i - 12) * 37) as i32
    }
    for n in 0..36 {
        var want64: i64 = 0
        var want32: i32 = 0 as i32
        for k in 0..n {
            want64 += r64[k]
            want32 = (want32 + r32[k]) as i32
        }
        test_eq_i64(sum_reduce_i64(&r64[0], n), want64, "autovec i64 sum reduction exact")
        test_eq_i64(sum_reduce_i32(&r32[0], n) as i64, want32 as i64, "autovec i32 sum reduction exact")
    }

    return test_finish()
}
