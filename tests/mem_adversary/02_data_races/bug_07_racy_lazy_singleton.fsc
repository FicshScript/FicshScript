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

import std.sync
var g_init: i64 = 0
var g_val: i64 = 0
var g_go: i64 = 0
fn w1(x: *i64) {
    if g_init == 0 { g_val = 42; g_init = 1 }
    atomic_store_ord(&g_go, 1, ORDER_RELAXED)
}
fn w2(x: *i64) {
    while atomic_load_ord(&g_go, ORDER_RELAXED) == 0 { sync_pause() }
    if g_init == 0 { g_val = 42; g_init = 1 }
}
fn main() -> i64 {
    var x: i64 = 0
    var t1 = thread_spawn[i64](w1, &x)
    var t2 = thread_spawn[i64](w2, &x)
    thread_join(&t1); thread_join(&t2)
    return 0
}
