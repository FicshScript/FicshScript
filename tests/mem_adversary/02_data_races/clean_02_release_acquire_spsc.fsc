// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.sync
struct Spsc { data: i64, ready: i64 }
fn prod(s: *Spsc) {
    s.data = 9876
    atomic_store_ord(&s.ready, 1, ORDER_RELEASE)
}
fn cons(s: *Spsc) {
    while atomic_load_ord(&s.ready, ORDER_ACQUIRE) == 0 { sync_pause() }
    let v = s.data
}
fn main() -> i64 {
    var s = Spsc { data: 0, ready: 0 }
    var t1 = thread_spawn[Spsc](prod, &s)
    var t2 = thread_spawn[Spsc](cons, &s)
    thread_join(&t1); thread_join(&t2)
    if s.data != 9876 { return 1 }
    return 0
}
