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
fn worker(p: *u8) {
    while atomic_load_ord(&g_go, ORDER_RELAXED) == 0 { sync_pause() }
    let b = p[128]
}
fn main() -> i64 {
    let p = heap_alloc(65536)
    p[128] = 7 as u8
    var t = thread_spawn[u8](worker, p)
    heap_free(p)
    atomic_store_ord(&g_go, 1, ORDER_RELAXED)
    thread_join(&t)
    return 0
}
