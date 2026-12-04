// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: NEEDS_SO=1
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=redzone|FFI|external library|overflow

import std.mem
extern "libficsh_adv_ovf.so" fn ext_smash_plus4(p: *u8, n: i64)
fn main() -> i64 {
    let buf = heap_alloc_zeroed(32)
    ext_smash_plus4(buf, 32)
    heap_free(buf)
    return 0
}
