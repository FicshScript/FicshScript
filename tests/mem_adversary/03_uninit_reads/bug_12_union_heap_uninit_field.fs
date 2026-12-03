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
struct Pair { tag: u8, big: i64 }
fn main() -> i64 {
    let p = heap_alloc(sizeof(Pair)) as *Pair
    p.tag = 1 as u8
    let v = p.big
    heap_free(p as *u8)
    return v & 1
}
