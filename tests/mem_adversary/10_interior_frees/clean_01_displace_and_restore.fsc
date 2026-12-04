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
    let p = heap_alloc_zeroed(64)
    var q = p
    q = q + 16
    q[0] = 5 as u8
    q = q - 16
    heap_free(q)
    return 0
}
