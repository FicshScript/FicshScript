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
fn worker(p: *i64) { p[0] = 42 }
fn main() -> i64 {
    let p = heap_alloc(64) as *i64
    p[0] = 1
    var t = thread_spawn[i64](worker, p)
    thread_join(&t)
    let r = p[0]
    heap_free(p as *u8)
    if r != 42 { return 1 }
    return 0
}
