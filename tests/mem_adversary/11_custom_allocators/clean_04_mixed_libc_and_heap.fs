// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.mem
@alloc extern "libc.so.6" fn malloc(n: i64) -> *u8
@free(0) extern "libc.so.6" fn free(p: *u8)
fn main() -> i64 {
    let a = malloc(32)
    let b = heap_alloc_zeroed(32)
    a[0] = 10 as u8
    b[0] = 20 as u8
    let sum = (a[0] as i64) + (b[0] as i64)
    free(a)
    heap_free(b)
    if sum == 30 { return 0 }
    return 1
}
