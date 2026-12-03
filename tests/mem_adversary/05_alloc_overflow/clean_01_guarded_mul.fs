// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.mem
@inline(never) fn get_n() -> i64 { return 64 }
fn main() -> i64 {
    let n = get_n()
    if n > 0 && n < 1000000 {
        let p = heap_alloc_zeroed(n * 8) as *i64
        p[0] = 1
        heap_free(p as *u8)
    }
    return 0
}
