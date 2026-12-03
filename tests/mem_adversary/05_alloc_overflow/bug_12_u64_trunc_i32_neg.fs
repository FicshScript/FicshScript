// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: RT_MODES=fast,strict,full
// ADV: RT_TRAP=overflow|invalid allocation

import std.mem
@inline(never) fn get_u32_hi() -> u64 { return 0x80000010 as u64 }
fn main() -> i64 {
    let x = (get_u32_hi() as i32) as i64
    let p = heap_alloc(x)
    if p != null { heap_free(p) }
    return 0
}
