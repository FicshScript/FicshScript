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
var g_w: u64 = 0
var g_go: i64 = 0
fn w(x: *i64) {
    let bp = (&g_w) as *u8
    bp[3] = 9 as u8
    atomic_store_ord(&g_go, 1, ORDER_RELAXED)
}
fn main() -> i64 {
    var x: i64 = 0
    var t = thread_spawn[i64](w, &x)
    while atomic_load_ord(&g_go, ORDER_RELAXED) == 0 { sync_pause() }
    g_w = 0x1122334455667788 as u64
    thread_join(&t)
    return 0
}
