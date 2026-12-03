// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_uninit
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=uninitialized

import std.mem
fn main() -> i64 {
    let s1 = heap_alloc(64) as *i64
    s1[0] = 0x5EC4E7 as i64
    heap_free(s1 as *u8)
    let s2 = heap_alloc(64) as *i64
    let leaked = s2[0]
    heap_free(s2 as *u8)
    return leaked & 1
}
