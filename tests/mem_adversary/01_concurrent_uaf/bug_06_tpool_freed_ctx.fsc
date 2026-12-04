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
var g_started: i64 = 0
var g_go: i64 = 0
fn task(raw: *void) {
    let p = raw as *i64
    atomic_store_ord(&g_started, 1, ORDER_RELAXED)
    while atomic_load_ord(&g_go, ORDER_RELAXED) == 0 { sync_pause() }
    p[0] = 55
}
fn main() -> i64 {
    var tp: ThreadPool
    tpool_init(&tp, 2, 8)
    let p = heap_alloc(64) as *i64
    p[0] = 1
    tpool_submit(&tp, task, p as *void)
    while atomic_load_ord(&g_started, ORDER_RELAXED) == 0 { sync_pause() }
    heap_free(p as *u8)
    atomic_store_ord(&g_go, 1, ORDER_RELAXED)
    tpool_wait_idle(&tp)
    tpool_destroy(&tp)
    return 0
}
