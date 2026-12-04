// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_uninit
// ADV: RT_MODES=strict,full
// ADV: RT_TRAP=uninitialized

import std.mem
extern "libc.so.6" fn memcmp(a: *u8, b: *u8, n: i64) -> i32
fn main() -> i64 {
    let a = heap_alloc(32)
    let b = heap_alloc_zeroed(32)
    let r = memcmp(a, b, 16) as i64
    heap_free(a); heap_free(b)
    return r
}
