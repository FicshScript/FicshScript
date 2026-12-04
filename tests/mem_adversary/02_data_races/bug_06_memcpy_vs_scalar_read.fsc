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
var g_dst: [64]u8
var g_src: [64]u8
var g_go: i64 = 0
fn w(x: *i64) {
    mem_copy_bytes(&g_dst[0], &g_src[0], 64)
    atomic_store_ord(&g_go, 1, ORDER_RELAXED)
}
fn main() -> i64 {
    var x: i64 = 0
    var t = thread_spawn[i64](w, &x)
    while atomic_load_ord(&g_go, ORDER_RELAXED) == 0 { sync_pause() }
    let b = g_dst[23]
    thread_join(&t)
    return 0
}
