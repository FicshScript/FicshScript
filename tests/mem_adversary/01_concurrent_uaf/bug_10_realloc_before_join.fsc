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
fn worker(p: *i64) {
    while atomic_load_ord(&g_go, ORDER_RELAXED) == 0 { sync_pause() }
    let v = p[0]
}
fn main() -> i64 {
    let p = heap_alloc(32) as *i64
    p[0] = 9
    var t = thread_spawn[i64](worker, p)
    let np = heap_realloc(p as *u8, 256) as *i64
    atomic_store_ord(&g_go, 1, ORDER_RELAXED)
    thread_join(&t)
    heap_free(np as *u8)
    return 0
}
