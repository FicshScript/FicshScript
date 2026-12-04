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
fn main() -> i64 {
    let a = heap_alloc_zeroed(32)
    let b = heap_alloc_zeroed(32)
    let link = (a as u64) ^ (b as u64)
    let wrong_key = (a as u64) ^ (128 as u64)
    let bad = (link ^ wrong_key) as *u8
    bad[0] = 1 as u8
    heap_free(a); heap_free(b)
    return 0
}
