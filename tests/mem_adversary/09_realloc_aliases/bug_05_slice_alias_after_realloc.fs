// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_uaf
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=use-after-free

import std.mem
fn main() -> i64 {
    let p = heap_alloc_zeroed(32)
    p[0] = 7 as u8
    let sl = p[0..16]
    let np = heap_realloc(p, 128)
    let v = sl[0] as i64
    heap_free(np)
    return v
}
