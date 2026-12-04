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

import std.mem
import std.sync
var g_buf: [64]u8
var g_go: i64 = 0
fn w1(x: *i64) {
    mem_set_bytes(&g_buf[0], 7 as u8, 64)
    atomic_store_ord(&g_go, 1, ORDER_RELAXED)
}
fn w2(x: *i64) {
    while atomic_load_ord(&g_go, ORDER_RELAXED) == 0 { sync_pause() }
    g_buf[31] = 9 as u8
}
fn main() -> i64 {
    var x: i64 = 0
    var t1 = thread_spawn[i64](w1, &x)
    var t2 = thread_spawn[i64](w2, &x)
    thread_join(&t1); thread_join(&t2)
    return 0
}
