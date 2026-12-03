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
fn worker(p: *i64) { p[0] = 99 }
fn bad_detach() {
    var local_x: i64 = 7
    var t = thread_spawn[i64](worker, &local_x)
    thread_detach(&t)
}
fn main() -> i64 { bad_detach(); return 0 }
