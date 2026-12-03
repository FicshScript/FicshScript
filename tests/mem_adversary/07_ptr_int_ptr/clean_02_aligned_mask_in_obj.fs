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
    p[0] = 77 as u8
    let tagged = (p as u64) | (3 as u64)
    let q = (tagged & (-4 as u64)) as *u8
    let v = q[0] as i64
    heap_free(q)
    if v == 77 { return 0 }
    return 1
}
