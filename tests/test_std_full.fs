// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// tests/test_std_full.fs - Full Cross-Platform Stdlib Verification (Linux)
// Exercises: heap_alloc/realloc/free, Pool[T]+Handle[T], Vec[T], RingBuf[T],
//            MapI64[V], StrBuf+fmt_parse_i64, Thread (sync), TCP Loopback (net),
//            floor_f64/sin_f64/cos_f64 edge cases (math)

import std.os
import std.mem
import std.collections
import std.fmt
import std.sync
import std.net
import std.io
import std.math
import std.testing

struct Entity {
    id: i64,
    score: i64,
}

struct WorkerArg {
    start: i64,
    end: i64,
    result: i64,
}

fn worker_sum(raw: *void) -> *void {
    let arg = raw as *WorkerArg
    var acc: i64 = 0
    var i = arg.start
    while i <= arg.end {
        acc += i
        i += 1
    }
    arg.result = acc
    sync_sfence()
    return null
}

struct NetServerArg {
    listen_fd: i64,
    ok: i64,
}

fn tcp_server_worker(raw: *void) -> *void {
    let sa = raw as *NetServerArg
    let cfd = net_tcp_accept(sa.listen_fd)
    if cfd < 0 {
        sa.ok = 0
        return null
    }
    var buf: [32]u8
    let n = net_recv(cfd, &buf[0], 31)
    if n == 7 {
        buf[7] = 0 as u8
        if str_equal(&buf[0], "PING-FS") {
            net_send(cfd, "PONG-FS", 7)
            sa.ok = 1
        }
    }
    net_close(cfd)
    return null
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

fn main() -> i64 {
    io_println("=== FicshScript 26.1.2.2 Full Stdlib Test Suite ===")

    // 1. Heap allocator: small slab, realloc grow/shrink, large mmap (>32KB)
    var p = heap_alloc(20)
    test_expect(p != null, "heap_alloc(20) non-null")
    for i in 0..20 { p[i] = (i + 10) as u8 }
    p = heap_realloc(p, 128)
    test_expect(p != null, "heap_realloc grow 20 -> 128")
    var intact: bool = true
    for i in 0..20 {
        if p[i] != ((i + 10) as u8) { intact = false }
    }
    test_expect(intact, "heap_realloc preserved all 20 bytes on grow")
    p[127] = 0xAB as u8
    p = heap_realloc(p, 12)
    test_expect(p != null && p[0] == (10 as u8) && p[11] == (21 as u8), "heap_realloc shrink 128 -> 12")
    heap_free(p)

    let big = heap_alloc(65536)
    test_expect(big != null, "heap_alloc(65536) large mmap non-null")
    big[0] = 0x42 as u8
    big[65535] = 0x99 as u8
    test_expect(big[0] == (0x42 as u8) && big[65535] == (0x99 as u8), "large mmap read/write")
    heap_free(big)

    // 2. Generational Pool[T] + Handle[T]
    var pool: Pool[Entity]
    pool_init[Entity](&pool, 8)
    defer pool_destroy[Entity](&pool)

    let h1 = pool_insert[Entity](&pool, Entity { id: 101, score: 500 })
    let h2 = pool_insert[Entity](&pool, Entity { id: 202, score: 900 })
    test_eq_i64(pool.count, 2, "pool count == 2")
    let e1 = pool_get[Entity](&pool, h1)
    test_expect(e1 != null && e1.id == 101 && e1.score == 500, "pool_get h1 valid")
    test_expect(pool_remove[Entity](&pool, h1), "pool_remove h1 succeeds")
    test_expect(pool_get[Entity](&pool, h1) == null, "stale handle h1 returns null after remove")
    let h3 = pool_insert[Entity](&pool, Entity { id: 303, score: 777 })
    test_expect(h3.idx == h1.idx && h3.gen != h1.gen, "reused slot increments generation")
    test_expect(pool_get[Entity](&pool, h1) == null, "stale handle h1 still rejected after slot reuse")
    let e3 = pool_get[Entity](&pool, h3)
    test_expect(e3 != null && e3.id == 303 && e3.score == 777, "new handle h3 resolves cleanly")
    let e2 = pool_get[Entity](&pool, h2)
    test_expect(e2 != null && e2.id == 202, "handle h2 untouched")

    // 3. Generic Vec[T] (primitives + structs, growth, pop, slice)
    var vi: Vec[i64]
    vec_init[i64](&vi, 4)
    defer vec_free[i64](&vi)
    for k in 0..50 {
        vec_push[i64](&vi, k * 3)
    }
    test_eq_i64(vi.len, 50, "Vec[i64] len == 50 after multiple resizes")
    let sl = vec_slice[i64](&vi)
    test_eq_i64(sl.len, 50, "vec_slice len == 50")
    test_eq_i64(sl[0], 0, "vec_slice[0] == 0")
    test_eq_i64(sl[49], 147, "vec_slice[49] == 147")
    test_eq_i64(vec_pop[i64](&vi), 147, "vec_pop returns 147")
    test_eq_i64(vi.len, 49, "vec len == 49 after pop")

    var ve: Vec[Entity]
    vec_init[Entity](&ve, 2)
    defer vec_free[Entity](&ve)
    for k in 0..10 {
        vec_push[Entity](&ve, Entity { id: k, score: k * 10 })
    }
    test_eq_i64(ve.len, 10, "Vec[Entity] len == 10")
    test_eq_i64(ve.data[9].score, 90, "Vec[Entity][9].score == 90")

    // 4. Generic RingBuf[T] with wrap-around
    var rb: RingBuf[i64]
    ring_init[i64](&rb, 4)
    defer ring_free[i64](&rb)
    test_expect(ring_push[i64](&rb, 10), "ring push 10")
    test_expect(ring_push[i64](&rb, 20), "ring push 20")
    test_expect(ring_push[i64](&rb, 30), "ring push 30")
    test_expect(ring_push[i64](&rb, 40), "ring push 40")
    test_expect(!ring_push[i64](&rb, 50), "ring push fails when full")
    var out_v: i64 = 0
    test_expect(ring_pop[i64](&rb, &out_v) && out_v == 10, "ring pop 10")
    test_expect(ring_pop[i64](&rb, &out_v) && out_v == 20, "ring pop 20")
    test_expect(ring_push[i64](&rb, 50), "ring push 50 after wrap")
    test_expect(ring_push[i64](&rb, 60), "ring push 60 after wrap")
    test_expect(ring_pop[i64](&rb, &out_v) && out_v == 30, "ring pop 30")
    test_expect(ring_pop[i64](&rb, &out_v) && out_v == 40, "ring pop 40")
    test_expect(ring_pop[i64](&rb, &out_v) && out_v == 50, "ring pop 50")
    test_expect(ring_pop[i64](&rb, &out_v) && out_v == 60, "ring pop 60")
    test_expect(!ring_pop[i64](&rb, &out_v), "ring pop empty returns false")

    // 5. Generic MapI64[V]
    var mp: MapI64[i64]
    map_init[i64](&mp, 64)
    defer map_free[i64](&mp)
    for k in 0..30 {
        test_expect(map_put[i64](&mp, k * 1007 + 7, k * k), "map_put succeeds")
    }
    test_expect(map_put[i64](&mp, 7, 9999), "map_put overwrite existing key")
    var mv: i64 = 0
    test_expect(map_get[i64](&mp, 7, &mv) && mv == 9999, "map_get overwritten value == 9999")
    test_expect(map_get[i64](&mp, 15 * 1007 + 7, &mv) && mv == 225, "map_get(15) == 225")
    test_expect(!map_get[i64](&mp, 123456789, &mv), "map_get missing key returns false")

    // 6. StrBuf & fmt_parse_i64
    var sb: StrBuf
    strbuf_init(&sb, 16)
    defer strbuf_free(&sb)
    strbuf_push_cstr(&sb, "FicshScript ")
    strbuf_push_i64(&sb, 1)
    strbuf_push_byte(&sb, '.' as u8)
    strbuf_push_i64(&sb, 0)
    strbuf_push_cstr(&sb, " val=")
    strbuf_push_i64(&sb, -42069)
    test_expect(str_equal(strbuf_cstr(&sb), "FicshScript 1.0 val=-42069"), "StrBuf builds exact string")

    var parsed: i64 = 0
    test_expect(fmt_parse_i64("123456", &parsed) && parsed == 123456, "fmt_parse_i64 positive")
    test_expect(fmt_parse_i64("-9876", &parsed) && parsed == -9876, "fmt_parse_i64 negative")
    test_expect(!fmt_parse_i64("12x4", &parsed), "fmt_parse_i64 rejects junk")

    // 7. OS Threads (std/sync) + Fences
    sync_mfence()
    sync_lfence()
    sync_pause()
    var w1 = WorkerArg { start: 1, end: 500, result: 0 }
    var w2 = WorkerArg { start: 501, end: 1000, result: 0 }
    var t1 = thread_spawn_raw(worker_sum, (&w1) as *void)
    var t2 = thread_spawn_raw(worker_sum, (&w2) as *void)
    test_expect(thread_valid(t1) && thread_valid(t2), "OS threads spawned cleanly")
    test_expect(thread_join(&t1), "thread_join t1")
    test_expect(thread_join(&t2), "thread_join t2")
    test_eq_i64(w1.result + w2.result, 500500, "2 OS threads sum 1..1000 == 500500")

    // 8. TCP Loopback Server + Client (std/net)
    net_init()
    let loopback = net_ipv4(127 as u8, 0 as u8, 0 as u8, 1 as u8)
    let port: u16 = 19473 as u16
    let lfd = net_tcp_listen(loopback, port, 4)
    test_expect(lfd >= 0, "net_tcp_listen on 127.0.0.1:19473 succeeds")
    if lfd >= 0 {
        var sarg = NetServerArg { listen_fd: lfd, ok: 0 }
        var st = thread_spawn_raw(tcp_server_worker, (&sarg) as *void)
        os_sleep_ms(10)
        let cfd = net_tcp_connect(loopback, port)
        test_expect(cfd >= 0, "net_tcp_connect succeeds")
        if cfd >= 0 {
            net_send(cfd, "PING-FS", 7)
            var rbuf: [32]u8
            let rn = net_recv(cfd, &rbuf[0], 31)
            rbuf[7] = 0 as u8
            test_expect(rn == 7 && str_equal(&rbuf[0], "PONG-FS"), "TCP client received PONG-FS")
            net_close(cfd)
        }
        thread_join(&st)
        net_close(lfd)
        test_eq_i64(sarg.ok, 1, "TCP server validated PING-FS")
    }

    // i64::MIN formatting regression test
    var sb_min: StrBuf
    strbuf_init(&sb_min, 32)
    defer strbuf_free(&sb_min)
    strbuf_push_i64(&sb_min, (-9223372036854775807) - 1)
    test_expect(str_equal(strbuf_cstr(&sb_min), "-9223372036854775808"), "StrBuf i64::MIN exact")

    // 9. std.math float edge cases
    check_std_math_edges()

    return test_finish()
}
