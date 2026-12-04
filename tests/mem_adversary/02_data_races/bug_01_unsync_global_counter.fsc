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
var g_cnt: i64 = 0
fn worker(x: *i64) { var i: i64 = 0; while i < 5000 { g_cnt += 1; i += 1 } }
fn main() -> i64 {
    var x: i64 = 0
    var t1 = thread_spawn[i64](worker, &x)
    var t2 = thread_spawn[i64](worker, &x)
    thread_join(&t1); thread_join(&t2)
    return 0
}
