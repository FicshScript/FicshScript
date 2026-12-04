// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.sync
var g_d1: i64 = 0
var g_d2: i64 = 0
fn w1(p: *i64) { atomic_store_ord(p, 1, ORDER_RELEASE) }
fn w2(p: *i64) { atomic_store_ord(p, 1, ORDER_RELEASE) }
fn main() -> i64 {
    var t1 = thread_spawn[i64](w1, &g_d1)
    var t2 = thread_spawn[i64](w2, &g_d2)
    thread_join(&t1)
    thread_detach(&t2)
    while atomic_load_ord(&g_d2, ORDER_ACQUIRE) == 0 { sync_pause() }
    if atomic_load_ord(&g_d1, ORDER_ACQUIRE) == 1 { return 0 }
    return 1
}
