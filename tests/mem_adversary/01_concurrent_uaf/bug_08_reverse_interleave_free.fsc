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
var g_done: i64 = 0
fn worker(p: *i64) {
    p[0] = 123
    atomic_store_ord(&g_done, 1, ORDER_RELAXED)
}
fn main() -> i64 {
    let p = heap_alloc(64) as *i64
    p[0] = 1
    var t = thread_spawn[i64](worker, p)
    while atomic_load_ord(&g_done, ORDER_RELAXED) == 0 { sync_pause() }
    heap_free(p as *u8)
    thread_join(&t)
    return 0
}
