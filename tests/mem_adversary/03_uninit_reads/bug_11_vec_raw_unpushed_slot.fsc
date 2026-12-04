// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=uninitialized

import std.mem
fn main() -> i64 {
    let p = heap_alloc(128) as *i64
    p[0] = 1; p[1] = 2
    let v = p[10]
    heap_free(p as *u8)
    return v & 1
}
