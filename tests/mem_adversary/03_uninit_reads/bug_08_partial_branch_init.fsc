// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=warn:mem_uninit
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=uninitialized

import std.mem
@inline(never) fn get_zero() -> i64 { return 0 }
fn main() -> i64 {
    let p = heap_alloc(16) as *i64
    if get_zero() != 0 { p[0] = 99 }
    let v = p[0]
    heap_free(p as *u8)
    return v & 1
}
