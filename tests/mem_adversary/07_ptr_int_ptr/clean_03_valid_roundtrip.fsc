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
    let addr = p as u64
    let q = addr as *u8
    q[15] = 99 as u8
    let v = q[15] as i64
    heap_free(q)
    if v == 99 { return 0 }
    return 1
}
