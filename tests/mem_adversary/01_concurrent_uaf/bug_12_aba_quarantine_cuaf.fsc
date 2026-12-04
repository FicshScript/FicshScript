// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: RT_MODES=strict,tsan,full
// ADV: RT_TRAP=data race|use-after-free

import std.mem
import std.sync
var g_ptr: *i64 = 0
var g_freed: i64 = 0
fn reader(x: *i64) {
    while atomic_load_ord(&g_freed, ORDER_RELAXED) == 0 { sync_pause() }
    let p = g_ptr
    let v = p[0]
}
fn main() -> i64 {
    let p = heap_alloc(64) as *i64
    p[0] = 777
    g_ptr = p
    var dummy: i64 = 0
    var t = thread_spawn[i64](reader, &dummy)
    heap_free(p as *u8)
    // Churn 16 allocations (quarantine holds 64 slots so p stays poisoned/quarantined)
    var i: i64 = 0
    while i < 16 {
        let q = heap_alloc(64)
        heap_free(q)
        i += 1
    }
    atomic_store_ord(&g_freed, 1, ORDER_RELAXED)
    thread_join(&t)
    return 0
}
