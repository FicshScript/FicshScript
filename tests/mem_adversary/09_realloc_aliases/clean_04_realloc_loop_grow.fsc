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
    var p = heap_alloc_zeroed(16)
    if p == null { return 1 }
    var sz: i64 = 16
    for i in 0..4 {
        sz = sz * 2
        let np = heap_realloc(p, sz)
        if np == null { heap_free(p); return 1 }
        p = np
        p[i] = (i + 1) as u8
    }
    let v = p[3] as i64
    heap_free(p)
    if v == 4 { return 0 }
    return 1
}
