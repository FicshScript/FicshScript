// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_uaf
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=use-after-free

import std.mem
struct Box { p: *u8 }
fn main() -> i64 {
    let p = heap_alloc_zeroed(32)
    let bx = heap_alloc_zeroed(sizeof(Box)) as *Box
    bx.p = p
    let np = heap_realloc(p, 128)
    bx.p[0] = 1 as u8
    heap_free(np); heap_free(bx as *u8)
    return 0
}
