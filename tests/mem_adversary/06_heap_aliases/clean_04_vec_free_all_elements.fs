// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.mem
import std.collections
fn main() -> i64 {
    var v: Vec[*u8]
    vec_init[*u8](&v, 4)
    for i in 0..8 {
        let p = heap_alloc_zeroed(32)
        p[0] = i as u8
        vec_push[*u8](&v, p)
    }
    var sum: i64 = 0
    for i in 0..v.len {
        let p = v.data[i]
        sum += p[0] as i64
        heap_free(p)
    }
    vec_free[*u8](&v)
    if sum == 28 { return 0 }
    return 1
}
