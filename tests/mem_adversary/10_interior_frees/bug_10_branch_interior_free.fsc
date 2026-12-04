// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=warn:mem_interior_free
// ADV: RT_MODES=fast,strict,provenance,full
// ADV: RT_TRAP=interior|unaligned|corrupt

import std.mem
@inline(never) fn get_one() -> i64 { return 1 }
fn main() -> i64 {
    let p = heap_alloc_zeroed(64)
    var q = p
    if get_one() != 0 { q = p + 4 }
    heap_free(q)
    return 0
}
