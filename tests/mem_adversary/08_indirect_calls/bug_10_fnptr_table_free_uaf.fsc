// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=use-after-free

import std.mem
fn noop(p: *u8) { let _ = p }
@inline(never) fn get_one() -> i64 { return 1 }
fn main() -> i64 {
    var tbl: [2]fn(*u8)
    tbl[0] = noop
    tbl[1] = heap_free
    let p = heap_alloc_zeroed(32)
    let f = tbl[get_one()]
    f(p)
    p[0] = 5 as u8
    return 0
}
