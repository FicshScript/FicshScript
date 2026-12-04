// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_concurrent
// ADV: RT_MODES=tsan,full
// ADV: RT_TRAP=data race|use-after-free

import std.mem
import std.sync
struct Ctx { buf: *i64 }
var g_go: i64 = 0
fn worker(c: *Ctx) {
    while atomic_load_ord(&g_go, ORDER_RELAXED) == 0 { sync_pause() }
    c.buf[0] = 5
}
fn main() -> i64 {
    let b = heap_alloc(64) as *i64
    b[0] = 1
    var ctx = Ctx { buf: b }
    var t = thread_spawn[Ctx](worker, &ctx)
    heap_free(b as *u8)
    atomic_store_ord(&g_go, 1, ORDER_RELAXED)
    thread_join(&t)
    return 0
}
