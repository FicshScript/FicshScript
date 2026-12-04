// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: RT_MODES=fast,strict,provenance,full
// ADV: RT_TRAP=interior|unaligned|corrupt

import std.mem
@inline(never) fn get_off() -> i64 { return 4 }
fn main() -> i64 {
    let p = heap_alloc_zeroed(64)
    heap_free(p + get_off())
    return 0
}
