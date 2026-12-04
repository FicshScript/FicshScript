// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.sync
struct Pair { a: u8, b: u8 }
var g_p: Pair
fn w1(x: *i64) { var i: i64 = 0; while i < 10000 { g_p.a = (i & 255) as u8; i += 1 } }
fn w2(x: *i64) { var i: i64 = 0; while i < 10000 { g_p.b = (i & 255) as u8; i += 1 } }
fn main() -> i64 {
    var x: i64 = 0
    var t1 = thread_spawn[i64](w1, &x)
    var t2 = thread_spawn[i64](w2, &x)
    thread_join(&t1); thread_join(&t2)
    return 0
}
