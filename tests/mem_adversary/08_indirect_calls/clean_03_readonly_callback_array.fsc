// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.mem
fn cb_add1(p: *u8) -> i64 { return (p[0] as i64) + 1 }
fn cb_add2(p: *u8) -> i64 { return (p[0] as i64) + 2 }
fn main() -> i64 {
    var cbs: [2]fn(*u8) -> i64
    cbs[0] = cb_add1
    cbs[1] = cb_add2
    let p = heap_alloc_zeroed(32)
    p[0] = 10 as u8
    var sum: i64 = 0
    for i in 0..2 {
        let f = cbs[i]
        sum += f(p)
    }
    heap_free(p)
    if sum == 23 { return 0 }
    return 1
}
