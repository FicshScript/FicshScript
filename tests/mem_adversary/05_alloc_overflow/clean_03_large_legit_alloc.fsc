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
    let p = heap_alloc_zeroed(4 * 1024 * 1024)
    p[0] = 1 as u8
    p[4194303] = 2 as u8
    heap_free(p)
    return 0
}
