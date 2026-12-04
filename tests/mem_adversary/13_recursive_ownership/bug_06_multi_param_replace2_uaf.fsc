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
fn replace2(a: *u8, b: *u8) -> *u8 {
    heap_free(a)
    heap_free(b)
    return heap_alloc_zeroed(64)
}
fn main() -> i64 {
    let a = heap_alloc_zeroed(32)
    let b = heap_alloc_zeroed(32)
    let c = replace2(a, b)
    b[0] = 5 as u8
    heap_free(c)
    return 0
}
