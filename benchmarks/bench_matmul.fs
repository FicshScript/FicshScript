// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// benchmarks/bench_matmul.fs — 512x512 f32 Matrix Multiply (ikj order)
// 512^3 = 134.2M multiply-adds (268.4M FLOPs)
// =============================================================================

import std.os
import std.mem
import std.io

@inline(never)
fn matmul_ikj(a: *f32, b: *f32, c: *f32, n: i64) {
    var i: i64 = 0
    while i < n {
        let c_row = c + i * n
        let a_row = a + i * n
        var k: i64 = 0
        while k < n {
            let aik = a_row[k]
            let b_row = b + k * n
            var j: i64 = 0
            while j < n {
                c_row[j] = c_row[j] + aik * b_row[j]
                j += 1
            }
            k += 1
        }
        i += 1
    }
}

fn main() -> i64 {
    let n: i64 = 512
    let bytes = n * n * 4
    var arena: Arena
    arena_init(&arena, bytes * 4)
    defer arena_destroy(&arena)

    let a = arena_push(&arena, bytes, 64) as *f32
    let b = arena_push(&arena, bytes, 64) as *f32
    let c = arena_push(&arena, bytes, 64) as *f32

    for i in 0..(n * n) {
        a[i] = (((i * 17 + 3) & 31) as f32) * 0.03125f32
        b[i] = (((i * 13 + 7) & 31) as f32) * 0.03125f32
        c[i] = 0.0f32
    }

    let t0 = os_clock_ns()
    matmul_ikj(a, b, c, n)
    let dt_ns = os_clock_ns() - t0

    let chk = (c[0] as f64) + (c[n * n / 2] as f64) + (c[n * n - 1] as f64)
    io_print("time_ms=")
    io_print_f64((dt_ns as f64) / 1000000.0, 3)
    io_print(" checksum=")
    io_print_f64(chk, 3)
    io_println("")
    return 0
}
