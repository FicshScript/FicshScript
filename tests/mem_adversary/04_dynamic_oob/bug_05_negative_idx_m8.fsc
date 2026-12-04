// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_oob
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=buffer overflow|out-of-bounds|provenance

import std.mem
fn main() -> i64 {
    let p = heap_alloc(32) as *i64
    let v = (p - 1)[0]
    heap_free(p as *u8)
    return v & 1
}
