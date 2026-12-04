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
    let a: fn(i64) -> *u8 = heap_alloc_zeroed
    let p = a(32)
    p[0] = 7 as u8
    let v = p[0] as i64
    heap_free(p)
    if v == 7 { return 0 }
    return 1
}
