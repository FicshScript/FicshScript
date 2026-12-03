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
fn handoff_free(p: *u8, d: i64) -> i64 {
    if d <= 0 {
        let v = p[0] as i64
        heap_free(p)
        return v
    }
    return handoff_free(p, d - 1)
}
fn main() -> i64 {
    var v: Vec[i64]
    vec_init[i64](&v, 8)
    defer vec_free[i64](&v)
    for i in 0..16 { vec_push[i64](&v, i) }

    var m: MapI64[i64]
    map_init[i64](&m, 16)
    defer map_free[i64](&m)
    let _ = map_put[i64](&m, 1, 99)
    var got: i64 = 0
    let ok = map_get[i64](&m, 1, &got)

    let p = heap_alloc_zeroed(32)
    p[0] = 5 as u8
    let hv = handoff_free(p, 500)
    if ok && got == 99 && hv == 5 { return 0 }
    return 1
}
