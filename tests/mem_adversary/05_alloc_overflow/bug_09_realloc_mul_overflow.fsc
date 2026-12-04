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
@inline(never) fn get_huge() -> i64 { return (1 << 61) + 3 }
fn main() -> i64 {
    let p = heap_alloc(16)
    let n = get_huge()
    let np = heap_realloc(p, n * 8)
    if np != null { heap_free(np) } else { heap_free(p) }
    return 0
}
