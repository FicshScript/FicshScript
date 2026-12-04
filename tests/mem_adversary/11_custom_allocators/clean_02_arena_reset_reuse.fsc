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
    var a: Arena
    arena_init(&a, 4096)
    let p1 = arena_push(&a, 64, 8)
    p1[0] = 1 as u8
    arena_reset(&a)
    let p2 = arena_push(&a, 64, 8)
    p2[0] = 9 as u8
    let v = p2[0] as i64
    arena_destroy(&a)
    if v == 9 { return 0 }
    return 1
}
