// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: RT_MODES=provenance,full
// ADV: RT_TRAP=provenance|buffer overflow

import std.mem
struct Box { p: *u8 }
@inline(never) fn make_bad(a: *u8, b: *u8) -> *u8 {
    let diff = (b as i64) - (a as i64)
    return a + diff
}
fn main() -> i64 {
    let a = heap_alloc_zeroed(32)
    let b = heap_alloc_zeroed(32)
    let bx = heap_alloc_zeroed(sizeof(Box)) as *Box
    bx.p = make_bad(a, b)
    bx.p[0] = 5 as u8
    heap_free(bx as *u8); heap_free(a); heap_free(b)
    return 0
}
