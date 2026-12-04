// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_alloc_mismatch
// ADV: RT_MODES=strict,full
// ADV: RT_TRAP=domain mismatch

import std.mem
@alloc extern "libc.so.6" fn malloc(n: i64) -> *u8
fn main() -> i64 {
    let p = malloc(64)
    p[0] = 1 as u8
    heap_free(p)
    return 0
}
