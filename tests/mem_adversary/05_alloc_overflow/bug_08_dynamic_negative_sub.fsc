// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=strict_static:mem_alloc_overflow
// ADV: RT_MODES=fast,strict,full
// ADV: RT_TRAP=overflow|invalid allocation

import std.mem
@inline(never) fn get_a() -> i64 { return 4 }
@inline(never) fn get_b() -> i64 { return 16 }
fn main() -> i64 {
    let sz = get_a() - get_b()
    let p = heap_alloc(sz)
    if p != null { heap_free(p) }
    return 0
}
