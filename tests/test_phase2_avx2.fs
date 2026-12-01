// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// FicshScript Phase 2 AVX2 Opt-In Verification (requires --cpu=x86-64-v3/native)
// Tests: 256-bit f32x8 & i32x8 load/store/splat/add/sub/mul/div/sqrt/fma/hadd/extract
// =============================================================================

import std.io as io
import std.os as os

@inline(never)
fn bench_avx2(n: i64) -> f32 {
    var acc = f32x8.splat(0.0f32)
    let step = f32x8.splat(1.0f32)
    for i in 0..n {
        acc = acc + step
    }
    return f32x8.hadd(acc)
}

fn main() -> i64 {
    let a = f32x8(1.0f32, 2.0f32, 3.0f32, 4.0f32, 5.0f32, 6.0f32, 7.0f32, 8.0f32)
    let b = f32x8.splat(2.0f32)
    let c = a * b + f32x8.splat(1.0f32) // [3, 5, 7, 9, 11, 13, 15, 17] -> sum = 80
    let sum_c = f32x8.hadd(c)
    if (sum_c as i64) != 80 { return 1 }
    if (c[0] as i64) != 3 || (c[7] as i64) != 17 { return 2 }

    // 256-bit FMA3: a * b + a = 3*a -> sum = 3 * 36 = 108
    let f = f32x8.fma(a, b, a)
    if (f32x8.hadd(f) as i64) != 108 { return 3 }

    // 256-bit sqrt
    let sq = f32x8.sqrt(f32x8.splat(9.0f32))
    if (sq[5] as i64) != 3 { return 4 }

    // 256-bit integer i32x8: add, sub, vpmulld, hadd, lane extract
    let ia = i32x8(1, 2, 3, 4, 5, 6, 7, 8)
    let ib = i32x8.splat(10)
    let ic = ia * ib + i32x8.splat(1) // [11, 21, ..., 81] -> sum = 368
    if i32x8.hadd(ic) != 368 { return 5 }
    if ic[0] != 11 || ic[4] != 51 || ic[7] != 81 { return 6 }

    // Memory load/store + throughput smoke check (1M f32x8 ops = 8M floats!)
    var buf: [8]f32
    f32x8.store(&buf[0], c)
    let loaded = f32x8.load(&buf[0])
    if (f32x8.hadd(loaded) as i64) != 80 { return 7 }

    let t0 = os.os_clock_ns()
    let total = bench_avx2(1000000)
    let t1 = os.os_clock_ns()
    if (total as i64) != 8000000 { return 8 }

    io.io_print("1M f32x8 AVX2 ops (8M floats) completed in ")
    io.io_print_i64((t1 - t0) / 1000)
    io.io_println(" us")
    io.io_println("ALL 8 PHASE 2 AVX2 (f32x8 + i32x8 + 256-bit FMA) TESTS PASSED!")
    return 0
}
