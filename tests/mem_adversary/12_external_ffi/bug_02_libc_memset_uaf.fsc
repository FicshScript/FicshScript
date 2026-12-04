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
extern "libc.so.6" fn memset(dst: *u8, c: i32, n: i64) -> *u8
fn main() -> i64 {
    let p = heap_alloc_zeroed(32)
    heap_free(p)
    let _ = memset(p, 0 as i32, 16)
    return 0
}
