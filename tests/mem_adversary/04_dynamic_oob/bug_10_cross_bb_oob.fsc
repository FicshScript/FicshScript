// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=warn:mem_oob
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=buffer overflow|out-of-bounds|provenance

import std.mem
@inline(never) fn get_one() -> i64 { return 1 }
fn main() -> i64 {
    let p = heap_alloc_zeroed(32)
    var q = p
    if get_one() != 0 { q = p + 500 }
    let v = q[0] as i64
    heap_free(p)
    return v
}
