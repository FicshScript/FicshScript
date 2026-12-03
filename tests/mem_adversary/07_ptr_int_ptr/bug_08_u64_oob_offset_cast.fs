// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=buffer overflow|out-of-bounds|provenance|forged|unexposed

import std.mem
fn main() -> i64 {
    let p = heap_alloc_zeroed(32)
    let q = ((p as u64) + (128 as u64)) as *u8
    q[0] = 9 as u8
    heap_free(p)
    return 0
}
