// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: RT_MODES=provenance,full
// ADV: RT_TRAP=provenance

import std.mem
@inline(never) fn hop(a: *u8, b: *u8) -> i64 {
    let diff = (b as i64) - (a as i64)
    let forged = a + diff
    return forged[0] as i64
}
fn main() -> i64 {
    let a = heap_alloc_zeroed(32)
    let b = heap_alloc_zeroed(32)
    b[0] = 7 as u8
    let v = hop(a, b)
    heap_free(a); heap_free(b)
    return v
}
