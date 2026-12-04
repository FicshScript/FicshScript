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
    let p = heap_alloc_zeroed(32)
    if p == null { return 1 }
    let np = heap_realloc(p, 128)
    if np == null { heap_free(p); return 1 }
    np[0] = 4 as u8
    heap_free(np)
    return 0
}
