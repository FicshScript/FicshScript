// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=warn:mem_uaf
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=use-after-free|provenance

import std.mem
@inline(never) fn get_one() -> i64 { return 1 }
fn main() -> i64 {
    let p = heap_alloc_zeroed(32)
    let raw = p as u64
    if get_one() != 0 { heap_free(p) }
    let q = raw as *u8
    q[0] = 1 as u8
    return 0
}
