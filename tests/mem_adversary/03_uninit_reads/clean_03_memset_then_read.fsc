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
    let p = heap_alloc(64)
    mem_set_bytes(p, 7 as u8, 64)
    let v = p[63] as i64
    heap_free(p)
    if v != 7 { return 1 }
    return 0
}
