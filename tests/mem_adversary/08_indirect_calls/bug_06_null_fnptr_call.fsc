// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=CFI|indirect|null

import std.mem
@inline(never) fn make_null_fn() -> fn(*u8) {
    return (0 as *void) as fn(*u8)
}
fn main() -> i64 {
    let p = heap_alloc_zeroed(32)
    let f = make_null_fn()
    f(p)
    heap_free(p)
    return 0
}
