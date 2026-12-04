// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_ffi
// ADV: NEEDS_SO=1
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=buffer overflow|out-of-bounds

import std.mem
@writes(ptr=0, len=1) extern "libficsh_adv_ovf.so" fn ext_fill_exact(p: *u8, n: i64)
fn main() -> i64 {
    let buf = heap_alloc_zeroed(16)
    ext_fill_exact(buf, 64)
    heap_free(buf)
    return 0
}
