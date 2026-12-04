// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.sync
var g_tbl: [16]i64
var g_sum: AtomicI64
fn reader(x: *i64) {
    var s: i64 = 0
    for i in 0..16 { s += g_tbl[i] }
    ai64_fetch_add(&g_sum, s)
}
fn main() -> i64 {
    for i in 0..16 { g_tbl[i] = i + 1 }
    var x: i64 = 0
    var t1 = thread_spawn[i64](reader, &x)
    var t2 = thread_spawn[i64](reader, &x)
    thread_join(&t1); thread_join(&t2)
    if ai64_load(&g_sum) != 272 { return 1 }
    return 0
}
