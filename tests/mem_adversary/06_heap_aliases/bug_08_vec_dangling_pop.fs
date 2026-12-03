// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=use-after-free

import std.mem
import std.collections
fn main() -> i64 {
    var v: Vec[*u8]
    vec_init[*u8](&v, 4)
    let p = heap_alloc_zeroed(32)
    vec_push[*u8](&v, p)
    heap_free(p)
    let q = vec_pop[*u8](&v)
    q[0] = 9 as u8
    vec_free[*u8](&v)
    return 0
}
