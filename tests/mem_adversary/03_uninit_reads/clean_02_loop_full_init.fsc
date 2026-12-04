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
    let p = heap_alloc(64) as *i64
    for i in 0..8 { p[i] = i * 2 }
    var s: i64 = 0
    for i in 0..8 { s += p[i] }
    heap_free(p as *u8)
    if s != 56 { return 1 }
    return 0
}
