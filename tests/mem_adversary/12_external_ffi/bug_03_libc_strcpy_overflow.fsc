// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_ffi
// ADV: RT_MODES=strict,full
// ADV: RT_TRAP=redzone|FFI|overflow

import std.mem
extern "libc.so.6" fn strcpy(dst: *u8, src: *const u8) -> *u8
fn main() -> i64 {
    let buf = heap_alloc_zeroed(8)
    let _ = strcpy(buf, "this_string_is_way_too_long_for_8_bytes")
    heap_free(buf)
    return 0
}
