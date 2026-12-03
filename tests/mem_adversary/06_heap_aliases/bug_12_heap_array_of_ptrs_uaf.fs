// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=use-after-free

import std.mem
fn main() -> i64 {
    let arr = heap_alloc_zeroed(16) as **u8
    let p = heap_alloc_zeroed(32)
    arr[0] = p
    arr[1] = p
    heap_free(arr[0])
    arr[1][0] = 7 as u8
    heap_free(arr as *u8)
    return 0
}
