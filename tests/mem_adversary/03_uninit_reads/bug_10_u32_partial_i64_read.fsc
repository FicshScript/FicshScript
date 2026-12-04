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
    let p = heap_alloc(16)
    (p as *u32)[0] = 123 as u32
    let v = (p as *i64)[0]
    heap_free(p)
    return v & 1
}
