// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.mem
struct VTable { drop: @free(0) fn(*u8) }
fn main() -> i64 {
    let p = heap_alloc_zeroed(32)
    p[0] = 3 as u8
    var vt = VTable { drop: heap_free }
    let df = vt.drop
    df(p)
    return 0
}
