// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_concurrent
// ADV: RT_MODES=tsan,full
// ADV: RT_TRAP=data race|use-after-free

import std.mem
import std.sync
var g_go: i64 = 0
fn consumer(ch: *Channel[*i64]) {
    var p = null as *i64
    if chan_recv[*i64](ch, &p) {
        p[0] = 88
        atomic_store_ord(&g_go, 1, ORDER_RELAXED)
        while atomic_load_ord(&g_go, ORDER_RELAXED) == 1 { sync_pause() }
        heap_free(p as *u8)
    }
}
fn main() -> i64 {
    var ch: Channel[*i64]
    chan_init[*i64](&ch, 4)
    var t = thread_spawn[Channel[*i64]](consumer, &ch)
    let p = heap_alloc(32) as *i64
    p[0] = 10
    chan_send[*i64](&ch, p)
    while atomic_load_ord(&g_go, ORDER_RELAXED) == 0 { sync_pause() }
    p[0] = 99
    atomic_store_ord(&g_go, 2, ORDER_RELAXED)
    thread_join(&t)
    chan_free[*i64](&ch)
    return 0
}
