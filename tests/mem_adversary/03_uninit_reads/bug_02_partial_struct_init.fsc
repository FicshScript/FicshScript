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
struct S { a: i64, b: i64 }
fn main() -> i64 {
    let s = heap_alloc(sizeof(S)) as *S
    s.a = 10
    let v = s.b
    heap_free(s as *u8)
    return v & 1
}
