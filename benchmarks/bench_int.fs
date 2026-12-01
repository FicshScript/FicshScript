// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// benchmarks/bench_int.fs — Sieve of Eratosthenes (2M) + Quicksort (200K i64)
// =============================================================================

import std.os
import std.mem
import std.io

@inline(never)
fn run_sieve(flags: *u8, limit: i64) -> i64 {
    var i: i64 = 0
    while i <= limit {
        flags[i] = 1 as u8
        i += 1
    }
    flags[0] = 0 as u8
    flags[1] = 0 as u8
    var p: i64 = 2
    while p * p <= limit {
        if flags[p] != 0 {
            var m = p * p
            while m <= limit {
                flags[m] = 0 as u8
                m += p
            }
        }
        p += 1
    }
    var cnt: i64 = 0
    i = 2
    while i <= limit {
        if flags[i] != 0 { cnt += 1 }
        i += 1
    }
    return cnt
}

fn qsort_rec(arr: *i64, lo: i64, hi: i64) {
    var l = lo
    var r = hi
    while l < r {
        let pivot = arr[(l + r) >> 1]
        var i = l
        var j = r
        while i <= j {
            while arr[i] < pivot { i += 1 }
            while arr[j] > pivot { j -= 1 }
            if i <= j {
                let tmp = arr[i]
                arr[i] = arr[j]
                arr[j] = tmp
                i += 1
                j -= 1
            }
        }
        if (j - l) < (r - i) {
            if l < j { qsort_rec(arr, l, j) }
            l = i
        } else {
            if i < r { qsort_rec(arr, i, r) }
            r = j
        }
    }
}

fn main() -> i64 {
    let sieve_n: i64 = 2000000
    let sort_n: i64 = 200000
    var arena: Arena
    arena_init(&arena, 8 * 1024 * 1024)
    defer arena_destroy(&arena)

    let flags = arena_push(&arena, sieve_n + 16, 16)
    let arr = arena_push(&arena, sort_n * 8, 16) as *i64

    // Deterministic xorshift64 fill
    var st: u64 = 0x123456789ABCDEF0 as u64
    for i in 0..sort_n {
        st = st ^ (st << 13)
        st = st ^ (st >> 7)
        st = st ^ (st << 17)
        arr[i] = (st & (0x7FFFFFFF as u64)) as i64
    }

    let t0 = os_clock_ns()
    let primes = run_sieve(flags, sieve_n)
    qsort_rec(arr, 0, sort_n - 1)
    let dt_ns = os_clock_ns() - t0

    let chk = primes + arr[0] + arr[sort_n / 2] + arr[sort_n - 1]
    io_print("time_ms=")
    io_print_f64((dt_ns as f64) / 1000000.0, 3)
    io_print(" primes=")
    io_print_i64(primes)
    io_print(" checksum=")
    io_print_i64(chk)
    io_println("")
    return 0
}
