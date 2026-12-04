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
    let p = heap_alloc_zeroed(24)
    let v = u8x16.load(p + 12)
    heap_free(p)
    return 0
}
