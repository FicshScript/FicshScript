// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: RT_MODES=provenance,full
// ADV: RT_TRAP=provenance|forged|unexposed

import std.mem
@inline(never) fn get_delta(a: *u8, b: *u8) -> i64 {
    // Only a is exposed in main; compute delta to unexposed b's slot via raw address math
    return (b as i64) - (a as i64)
}
fn main() -> i64 {
    let a = heap_alloc_zeroed(32)
    let b = heap_alloc_zeroed(32)
    let ia = a as u64
    // Guess address into b (b was never exposed to integer in main; step by slab stride)
    let q = (ia + (64 as u64)) as *u8
    let v = q[0] as i64
    heap_free(a); heap_free(b)
    return v
}
