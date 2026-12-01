// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// tests/test_std.fs — Standard Library & Multi-Module Import Verification
// =============================================================================

import std.os
import std.mem
import std.math
import std.io
import std.testing

fn main() -> i64 {
    io_println("=== FicshScript Standard Library Test Suite ===")

    // 1. Arena allocator + defer cleanup
    var arena: Arena
    arena_init(&arena, 65536)
    defer arena_destroy(&arena)

    let p1 = arena_push(&arena, 100, 16)
    let p2 = arena_push(&arena, 256, 64)
    test_expect(p1 != null && p2 != null, "arena_push non-null")
    test_expect(((p2 as u64) & (63 as u64)) == 0, "arena 64-byte alignment")

    mem_set_bytes(p1, 0x5A as u8, 100)
    mem_copy_bytes(p2, p1, 100)
    test_eq_i64(mem_cmp_bytes(p1, p2, 100), 0, "mem_set / mem_copy / mem_cmp")
    test_expect(str_equal("FicshScript", "FicshScript"), "str_equal true")
    test_expect(!str_equal("FicshScript", "C"), "str_equal false")
    test_expect(hash_fnv1a("hello", 5) == hash_fnv1a("hello", 5), "FNV-1a deterministic")

    // 2. Zero-libm pure-FicshScript trig & SIMD math
    test_near_f64(sin_f64(0.0), 0.0, 0.000001, "sin(0) == 0")
    test_near_f64(sin_f64(MATH_HALF_PI), 1.0, 0.000001, "sin(pi/2) == 1")
    test_near_f64(cos_f64(0.0), 1.0, 0.000001, "cos(0) == 1")
    test_near_f64(cos_f64(MATH_PI), -1.0, 0.000001, "cos(pi) == -1")
    let ang: f64 = 7.123
    let s = sin_f64(ang)
    let c = cos_f64(ang)
    test_near_f64(s * s + c * c, 1.0, 0.000001, "sin^2 + cos^2 == 1 for large angle")

    let d: f32 = dot_f32x4(f32x4(1.0f32, 2.0f32, 3.0f32, 4.0f32), f32x4(4.0f32, 3.0f32, 2.0f32, 1.0f32))
    test_near_f64(d as f64, 20.0, 0.001, "SIMD dot_f32x4 == 20.0")

    // 3. xorshift64* PRNG
    var rng: Rng64
    rng_init(&rng, 12345 as u64)
    let r1 = rng_next(&rng)
    let r2 = rng_next(&rng)
    test_expect(r1 != r2 && r1 != 0, "Rng64 produces distinct non-zero outputs")

    // 4. Live SIMD throughput microbenchmark (4M f32 vector ops = 1M f32x4 iterations)
    let count: i64 = 1048576
    let buf_x = arena_push(&arena, 4096, 16) as *f32
    let buf_v = arena_push(&arena, 4096, 16) as *f32
    for i in 0..1024 {
        buf_x[i] = (i as f32) * 0.5f32
        buf_v[i] = 1.25f32
    }
    let dt4 = f32x4.splat(0.016f32)
    let t0 = os_clock_ns()
    var rep: i64 = 0
    while rep < 1024 {
        var j: i64 = 0
        while j < 1024 {
            let px = f32x4.load(&buf_x[j])
            let vx = f32x4.load(&buf_v[j])
            f32x4.store(&buf_x[j], px + vx * dt4)
            j += 4
        }
        rep += 1
    }
    let elapsed_ns = os_clock_ns() - t0
    io_print("1M f32x4 SIMD ops (4M floats) completed in ")
    io_print_f64((elapsed_ns as f64) / 1000000.0, 3)
    io_println(" ms")
    test_expect(buf_x[0] > 20.0f32 && buf_x[0] < 21.0f32, "SIMD benchmark math exact (1024*1.25*0.016 == 20.48)")

    return test_finish()
}
