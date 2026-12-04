// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.mem
fn main() -> i64 {
    let p = heap_alloc(16) as *i64
    p[0] = 10; p[1] = 20
    let np = heap_realloc(p as *u8, 64) as *i64
    let s = np[0] + np[1]
    heap_free(np as *u8)
    if s != 30 { return 1 }
    return 0
}
