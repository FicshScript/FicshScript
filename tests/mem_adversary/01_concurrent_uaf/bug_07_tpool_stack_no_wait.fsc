// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_concurrent
// ADV: RT_MODES=none

import std.sync
fn task(raw: *void) { let p = raw as *i64; p[0] = 3 }
fn submit_local(tp: *ThreadPool) {
    var x: i64 = 1
    tpool_submit(tp, task, (&x) as *void)
}
fn main() -> i64 {
    var tp: ThreadPool
    tpool_init(&tp, 2, 8)
    submit_local(&tp)
    tpool_destroy(&tp)
    return 0
}
