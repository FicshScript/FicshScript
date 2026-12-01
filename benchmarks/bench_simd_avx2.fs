// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// benchmarks/bench_simd_avx2.fs — Opt-In AVX2+FMA f32x8 (--cpu=x86-64-v3/native)
// 4096 floats * 50,000 iterations = 204.8M float ops (25.6M f32x8 FMA ops)
// =============================================================================

import std.os
import std.mem
import std.io

@inline(never)
fn run_simd_f32x8(buf_x: *f32, buf_v: *f32, n: i64, reps: i64) -> f64 {
    let dt8 = f32x8.splat(0.016f32)
    var rep: i64 = 0
    while rep < reps {
        var j: i64 = 0
        while j < n {
            let px = f32x8.load(&buf_x[j])
            let vx = f32x8.load(&buf_v[j])
            f32x8.store(&buf_x[j], f32x8.fma(vx, dt8, px))
            j += 8
        }
        rep += 1
    }
    var sum: f64 = 0.0
    for i in 0..n { sum = sum + (buf_x[i] as f64) }
    return sum
}

fn main() -> i64 {
    let n: i64 = 4096
    let reps: i64 = 50000
    var arena: Arena
    arena_init(&arena, 65536)
    defer arena_destroy(&arena)

    let bx = arena_push(&arena, n * 4, 32) as *f32
    let bv = arena_push(&arena, n * 4, 32) as *f32
    for i in 0..n {
        bx[i] = ((i & 255) as f32) * 0.25f32
        bv[i] = 1.25f32
    }

    let t0 = os_clock_ns()
    let chk = run_simd_f32x8(bx, bv, n, reps)
    let dt_ns = os_clock_ns() - t0

    io_print("time_ms=")
    io_print_f64((dt_ns as f64) / 1000000.0, 3)
    io_print(" checksum=")
    io_print_f64(chk, 2)
    io_println("")
    return 0
}
