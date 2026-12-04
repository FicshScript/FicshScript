// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean
// ADV: NEEDS_SO=1

import std.mem
@writes(ptr=0, len=1) extern "libficsh_adv_ovf.so" fn ext_fill_exact(p: *u8, n: i64)
@reads(ptr=0, len=1) extern "libficsh_adv_ovf.so" fn ext_read_n(p: *u8, n: i64) -> i64
fn main() -> i64 {
    let buf = heap_alloc(32)
    ext_fill_exact(buf, 32)
    let s = ext_read_n(buf, 32)
    heap_free(buf)
    if s == 496 { return 0 }
    return 1
}
