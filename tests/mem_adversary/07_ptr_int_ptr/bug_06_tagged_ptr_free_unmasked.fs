// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_interior_free
// ADV: RT_MODES=fast,strict,full
// ADV: RT_TRAP=interior|unaligned|corrupt

import std.mem
fn main() -> i64 {
    let p = heap_alloc_zeroed(32)
    let tagged = ((p as u64) | (1 as u64)) as *u8
    heap_free(tagged)
    return 0
}
