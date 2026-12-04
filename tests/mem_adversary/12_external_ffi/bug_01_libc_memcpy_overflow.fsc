// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_ffi
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=buffer overflow|out-of-bounds

import std.mem
extern "libc.so.6" fn memcpy(dst: *u8, src: *u8, n: i64) -> *u8
fn main() -> i64 {
    let dst = heap_alloc_zeroed(16)
    let src = heap_alloc_zeroed(64)
    let _ = memcpy(dst, src, 64)
    heap_free(dst); heap_free(src)
    return 0
}
