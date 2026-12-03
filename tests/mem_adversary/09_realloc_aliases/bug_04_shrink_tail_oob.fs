// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_oob
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=buffer overflow|out-of-bounds

import std.mem
fn main() -> i64 {
    var p = heap_alloc_zeroed(128)
    p = heap_realloc(p, 16)
    p[32] = 1 as u8
    heap_free(p)
    return 0
}
