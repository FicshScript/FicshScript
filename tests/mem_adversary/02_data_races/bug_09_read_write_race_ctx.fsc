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
struct Shared { v: i64 }
var g_go: i64 = 0
fn writer(s: *Shared) {
    s.v = 100
    atomic_store_ord(&g_go, 1, ORDER_RELAXED)
}
fn reader(s: *Shared) {
    while atomic_load_ord(&g_go, ORDER_RELAXED) == 0 { sync_pause() }
    let y = s.v
}
fn main() -> i64 {
    var sh = Shared { v: 0 }
    var t1 = thread_spawn[Shared](writer, &sh)
    var t2 = thread_spawn[Shared](reader, &sh)
    thread_join(&t1); thread_join(&t2)
    return 0
}
