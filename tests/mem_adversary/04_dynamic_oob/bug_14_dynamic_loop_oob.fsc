// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=buffer overflow|out-of-bounds|provenance

import std.mem
@inline(never) fn bad_n() -> i64 { return 17 }
fn main() -> i64 {
    let p = heap_alloc_zeroed(128) as *i64
    let n = bad_n()
    var i: i64 = 0
    while i < n { p[i] = i; i += 1 }
    heap_free(p as *u8)
    return 0
}
