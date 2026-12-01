// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// benchmarks/bench_mem_modes.fs — Memory Verification Tier Overhead Benchmark
// Measures exact overhead of --memory=off vs fast vs strict vs provenance on:
//   (A) 20,000 heap_alloc/heap_free cycles + Vec[i64] growth churn
//   (B) 10,000,000 heap-buffer element accesses
// =============================================================================

import std.os
import std.mem
import std.collections
import std.io

@inline(never)
fn bench_heap_churn(cycles: i64) -> i64 {
    var acc: i64 = 0
    var i: i64 = 0
    while i < cycles {
        let p = heap_alloc(128) as *i64
        p[0] = i
        p[7] = i * 3 + 1
        p[15] = p[0] + p[7]
        acc += p[15]
        heap_free(p as *u8)
        i += 1
    }
    return acc
}

@inline(never)
fn bench_vec_and_scan(n: i64, reps: i64) -> i64 {
    var v: Vec[i64]
    vec_init[i64](&v, 16)
    defer vec_free[i64](&v)
    for i in 0..n {
        vec_push[i64](&v, (i * 7 + 3) & 1023)
    }
    let sl = vec_slice[i64](&v)
    var sum: i64 = 0
    var r: i64 = 0
    while r < reps {
        var i: i64 = 0
        while i < n {
            sum += sl[i]
            i += 1
        }
        r += 1
    }
    return sum
}

fn main() -> i64 {
    let t0 = os_clock_ns()
    let c1 = bench_heap_churn(20000)
    let t1 = os_clock_ns()
    let c2 = bench_vec_and_scan(4096, 1000)
    let t2 = os_clock_ns()

    io_print("churn_ms=")
    io_print_f64(((t1 - t0) as f64) / 1000000.0, 3)
    io_print(" scan_ms=")
    io_print_f64(((t2 - t1) as f64) / 1000000.0, 3)
    io_print(" total_ms=")
    io_print_f64(((t2 - t0) as f64) / 1000000.0, 3)
    io_print(" checksum=")
    io_print_i64(c1 + c2)
    io_println("")
    return 0
}
