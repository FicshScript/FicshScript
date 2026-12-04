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
    var p = heap_alloc_zeroed(32)
    p[0] = 7 as u8
    let np = heap_realloc(p, 64)
    if np == null { heap_free(p); return 1 }
    p = np
    let sl = p[0..64]
    let v = sl[0] as i64
    heap_free(p)
    if v == 7 { return 0 }
    return 1
}
