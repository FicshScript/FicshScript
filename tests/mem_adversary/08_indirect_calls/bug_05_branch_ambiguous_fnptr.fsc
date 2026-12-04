// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=strict_static:mem_indirect_call
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=use-after-free

import std.mem
fn noop(p: *u8) { let _ = p }
@inline(never) fn get_one() -> i64 { return 1 }
fn main() -> i64 {
    let p = heap_alloc_zeroed(32)
    var f: fn(*u8) = noop
    if get_one() != 0 { f = heap_free }
    f(p)
    p[0] = 5 as u8
    return 0
}
