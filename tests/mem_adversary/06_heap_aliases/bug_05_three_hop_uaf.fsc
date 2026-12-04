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
struct C { p: *u8 }
struct B { c: *C }
struct A { b: *B }
fn main() -> i64 {
    let p = heap_alloc_zeroed(32)
    let c = heap_alloc_zeroed(sizeof(C)) as *C
    let b = heap_alloc_zeroed(sizeof(B)) as *B
    let a = heap_alloc_zeroed(sizeof(A)) as *A
    c.p = p; b.c = c; a.b = b
    heap_free(p)
    a.b.c.p[0] = 7 as u8
    heap_free(a as *u8); heap_free(b as *u8); heap_free(c as *u8)
    return 0
}
