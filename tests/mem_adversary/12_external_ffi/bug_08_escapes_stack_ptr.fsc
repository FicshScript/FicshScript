// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_escape
// ADV: NEEDS_SO=1
// ADV: RT_MODES=none

@escapes(0) extern "libficsh_adv_ovf.so" fn ext_fill_exact(p: *u8, n: i64)
fn main() -> i64 {
    var local_buf: [16]u8
    ext_fill_exact(&local_buf[0], 16)
    return 0
}
