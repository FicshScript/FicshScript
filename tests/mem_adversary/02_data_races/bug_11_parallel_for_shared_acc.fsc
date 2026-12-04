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
struct Acc { sum: i64 }
var g_p_seen: i64 = 0
fn pf_cb(s: i64, e: i64, raw: *void) {
    let a = raw as *Acc
    let _ = atomic_fetch_add_ord(&g_p_seen, 1, ORDER_RELAXED)
    while atomic_load_ord(&g_p_seen, ORDER_RELAXED) < 2 { sync_pause() }
    var i = s
    while i < e { a.sum += 1; i += 1 }
}
fn main() -> i64 {
    var tp: ThreadPool
    tpool_init(&tp, 4, 32)
    var acc = Acc { sum: 0 }
    parallel_for(&tp, 400, 100, pf_cb, (&acc) as *void)
    tpool_destroy(&tp)
    return 0
}
