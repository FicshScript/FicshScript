// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// tests/test_std_win64.fs - Cross-Platform Stdlib Verification on Win64 PE32+
// Runs the exact same std/os, std/io, std/mem, std/collections, std/fmt,
// std/math, std/testing modules natively on Windows (verified under Wine)

import std.os
import std.mem
import std.collections
import std.fmt
import std.math
import std.io
import std.testing

struct Item {
    key: i64,
    val: i64,
}

// floor_f64 / sin_f64 / cos_f64 on |x| >= 2^52, +/-inf and NaN (fixed in 26.1.2.1).
// Inputs are built from exact power-of-two arithmetic; references are libm values.
fn check_std_math_edges() {
    let zero = 0.0
    let inf = 1.0 / zero
    let nan = zero / zero
    let p52 = 4503599627370496.0
    let p64 = p52 * 4096.0
    var p960 = p64
    var k: i64 = 0
    while k < 14 {
        p960 = p960 * p64
        k += 1
    }
    test_expect(floor_f64(2.5) == 2.0 && floor_f64(-2.5) == -3.0 && floor_f64(-0.5) == -1.0, "floor_f64 small values")
    test_expect(floor_f64(p52 - 0.5) == p52 - 1.0 && floor_f64(0.5 - p52) == -p52, "floor_f64 just below 2^52")
    test_expect(floor_f64(p64) == p64 && floor_f64(-p64) == -p64, "floor_f64(+/-2^64) unchanged")
    test_expect(floor_f64(p960) == p960, "floor_f64(2^960) unchanged")
    test_expect(floor_f64(inf) == inf && floor_f64(-inf) == -inf, "floor_f64(+/-inf) unchanged")
    let fl_nan = floor_f64(nan)
    test_expect(fl_nan != fl_nan, "floor_f64(nan) is nan")
    let s_inf = sin_f64(inf)
    let c_ninf = cos_f64(-inf)
    let s_nan = sin_f64(nan)
    test_expect(s_inf != s_inf && c_ninf != c_ninf && s_nan != s_nan, "sin/cos of inf and nan are nan")
    test_near_f64(sin_f64(1048576.0), 0.3304931400217347, 0.000001, "sin(2^20)")
    test_near_f64(sin_f64(p64), 0.023598509904439558, 0.000001, "sin(2^64)")
    test_near_f64(sin_f64(-p64), -0.023598509904439558, 0.000001, "sin(-2^64)")
    test_near_f64(cos_f64(p64), -0.9997215163885841, 0.000001, "cos(2^64)")
    test_near_f64(sin_f64(p960), 0.7525600564617423, 0.000001, "sin(2^960)")
    test_near_f64(cos_f64(p960), -0.6585236225210901, 0.000001, "cos(2^960)")
}

fn main(argc: i64, argv: **u8) -> i64 {
    io_println("=== FicshScript 26.1.2.1 Cross-Platform Stdlib Test (Win64 PE32+) ===")

    // 0. Native Win64 CRT argc/argv & os_open/os_write/os_read/os_close
    test_expect(argc >= 1 && argv != null && argv[0] != null && argv[0][0] != (0 as u8), "Win64 CRT argc/argv populated")
    let bad_fd = os_open("definitely_no_such_file_ficsh.tmp", OS_O_RDONLY, 0)
    test_expect(bad_fd < 0, "Win64 os_open missing file returns < 0")
    if bad_fd >= 0 { os_close(bad_fd) }
    let fpath = "ficsh_win64_open_test.tmp"
    let wfd = os_open(fpath, OS_O_WRONLY_CREAT_TRUNC, 0x1A4)
    test_expect(wfd >= 0, "Win64 os_open create/write")
    if wfd >= 0 {
        test_eq_i64(os_write(wfd, "WinOpenOK", 9), 9, "Win64 os_write 9 bytes")
        test_eq_i64(os_close(wfd), 0, "Win64 os_close write fd")
        let rfd = os_open(fpath, OS_O_RDONLY, 0)
        test_expect(rfd >= 0, "Win64 os_open read")
        if rfd >= 0 {
            var rbuf: [16]u8
            let nr = os_read(rfd, &rbuf[0], 15)
            if nr >= 0 { rbuf[nr] = 0 as u8 }
            test_eq_i64(os_close(rfd), 0, "Win64 os_close read fd")
            test_expect(nr == 9 && str_equal(&rbuf[0], "WinOpenOK"), "Win64 os_read round-trip exact")
        }
    }

    // 1. VirtualAlloc-backed heap_alloc / heap_realloc / heap_free
    var p = heap_alloc(32)
    test_expect(p != null, "Win64 heap_alloc non-null")
    for i in 0..32 { p[i] = (i * 2 + 1) as u8 }
    p = heap_realloc(p, 256)
    test_expect(p != null && p[0] == (1 as u8) && p[31] == (63 as u8), "Win64 heap_realloc preserved bytes")
    heap_free(p)

    // 2. Arena
    var arena: Arena
    arena_init(&arena, 65536)
    defer arena_destroy(&arena)
    let ap = arena_push(&arena, 128, 32)
    test_expect(ap != null && (((ap as u64) & (31 as u64)) == 0), "Win64 Arena aligned push")

    // 3. Generational Pool[Item]
    var pool: Pool[Item]
    pool_init[Item](&pool, 8)
    defer pool_destroy[Item](&pool)
    let h1 = pool_insert[Item](&pool, Item { key: 7, val: 700 })
    let got = pool_get[Item](&pool, h1)
    test_expect(got != null && got.val == 700, "Win64 Pool[Item] get")
    test_expect(pool_remove[Item](&pool, h1), "Win64 Pool remove")
    test_expect(pool_get[Item](&pool, h1) == null, "Win64 stale handle rejected")

    // 4. Vec[i64], RingBuf[i64], MapI64[i64]
    var v: Vec[i64]
    vec_init[i64](&v, 4)
    defer vec_free[i64](&v)
    for k in 0..25 { vec_push[i64](&v, k * 5) }
    test_eq_i64(v.len, 25, "Win64 Vec[i64] len == 25")
    test_eq_i64(v.data[24], 120, "Win64 Vec[i64][24] == 120")

    var rb: RingBuf[i64]
    ring_init[i64](&rb, 4)
    defer ring_free[i64](&rb)
    ring_push[i64](&rb, 11)
    ring_push[i64](&rb, 22)
    var rv: i64 = 0
    test_expect(ring_pop[i64](&rb, &rv) && rv == 11, "Win64 RingBuf pop 11")
    test_expect(ring_pop[i64](&rb, &rv) && rv == 22, "Win64 RingBuf pop 22")

    var mp: MapI64[i64]
    map_init[i64](&mp, 32)
    defer map_free[i64](&mp)
    map_put[i64](&mp, 42, 1337)
    var mv: i64 = 0
    test_expect(map_get[i64](&mp, 42, &mv) && mv == 1337, "Win64 MapI64 get == 1337")

    // 5. StrBuf + i64::MIN + fmt_parse_i64 + Math
    var sb: StrBuf
    strbuf_init(&sb, 16)
    defer strbuf_free(&sb)
    strbuf_push_cstr(&sb, "Win64=")
    strbuf_push_i64(&sb, -2026)
    test_expect(str_equal(strbuf_cstr(&sb), "Win64=-2026"), "Win64 StrBuf exact")
    var sb_min: StrBuf
    strbuf_init(&sb_min, 32)
    defer strbuf_free(&sb_min)
    strbuf_push_i64(&sb_min, (-9223372036854775807) - 1)
    test_expect(str_equal(strbuf_cstr(&sb_min), "-9223372036854775808"), "Win64 StrBuf i64::MIN exact")
    var pv: i64 = 0
    test_expect(fmt_parse_i64("-2026", &pv) && pv == -2026, "Win64 fmt_parse_i64")
    test_near_f64(sin_f64(MATH_HALF_PI), 1.0, 0.0001, "Win64 sin(pi/2) == 1")
    check_std_math_edges()

    return test_finish()
}
