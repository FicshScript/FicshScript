// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_leak
// ADV: RT_MODES=none

import std.mem
fn grow() -> *u8 {
    let p = heap_alloc_zeroed(32)
    if p == null { return null as *u8 }
    let np = heap_realloc(p, 128)
    if np == null { return null as *u8 }
    return np
}
fn main() -> i64 {
    let r = grow()
    if r != null { heap_free(r) }
    return 0
}
