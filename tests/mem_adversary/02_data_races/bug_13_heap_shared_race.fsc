// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_race
// ADV: RT_MODES=tsan,full
// ADV: RT_TRAP=data race

import std.mem
import std.sync
var g_go: i64 = 0
fn w1(p: *i64) {
    p[0] = 11
    atomic_store_ord(&g_go, 1, ORDER_RELAXED)
}
fn w2(p: *i64) {
    while atomic_load_ord(&g_go, ORDER_RELAXED) == 0 { sync_pause() }
    p[0] = 22
}
fn main() -> i64 {
    let p = heap_alloc(64) as *i64
    p[0] = 0
    var t1 = thread_spawn[i64](w1, p)
    var t2 = thread_spawn[i64](w2, p)
    thread_join(&t1); thread_join(&t2)
    heap_free(p as *u8)
    return 0
}
