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
struct Pub { data: i64, ready: i64 }
fn prod(p: *Pub) {
    p.data = 42
    atomic_store_ord(&p.ready, 1, ORDER_RELAXED)
}
fn cons(p: *Pub) {
    while atomic_load_ord(&p.ready, ORDER_RELAXED) == 0 { sync_pause() }
    let v = p.data
}
fn main() -> i64 {
    var pb: Pub
    var t1 = thread_spawn[Pub](prod, &pb)
    var t2 = thread_spawn[Pub](cons, &pb)
    thread_join(&t1); thread_join(&t2)
    return 0
}
