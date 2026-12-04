// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.mem
import std.sync
fn task(raw: *void) { let p = raw as *i64; p[0] = 123 }
fn main() -> i64 {
    var tp: ThreadPool
    tpool_init(&tp, 2, 8)
    let p = heap_alloc(64) as *i64
    p[0] = 0
    tpool_submit(&tp, task, p as *void)
    tpool_wait_idle(&tp)
    let v = p[0]
    heap_free(p as *u8)
    tpool_destroy(&tp)
    if v != 123 { return 1 }
    return 0
}
