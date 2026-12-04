// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: RT_MODES=tsan,full
// ADV: RT_TRAP=data race

import std.sync
var g_v: i64 = 0
var g_go: i64 = 0
fn child(x: *i64) {
    g_v = 77
    atomic_store_ord(&g_go, 1, ORDER_RELAXED)
}
fn main() -> i64 {
    var x: i64 = 0
    var t = thread_spawn[i64](child, &x)
    while atomic_load_ord(&g_go, ORDER_RELAXED) == 0 { sync_pause() }
    let y = g_v
    thread_join(&t)
    return 0
}
