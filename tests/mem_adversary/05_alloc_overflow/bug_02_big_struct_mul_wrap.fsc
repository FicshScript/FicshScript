// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_alloc_overflow
// ADV: RT_MODES=fast,strict,full
// ADV: RT_TRAP=overflow|invalid allocation

import std.mem
struct Big { data: [128]i64 }
fn main() -> i64 {
    let n: i64 = (1 << 54) + 1
    let p = heap_alloc(n * sizeof(Big))
    if p != null { heap_free(p) }
    return 0
}
