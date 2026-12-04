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
extern "libc.so.6" fn strlen(s: *u8) -> i64
fn main() -> i64 {
    let p = heap_alloc_zeroed(16)
    p[0] = 65 as u8
    heap_free(p)
    let n = strlen(p)
    return n
}
