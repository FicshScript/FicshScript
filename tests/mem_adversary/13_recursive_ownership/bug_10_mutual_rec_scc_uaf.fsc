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
fn odd_free(p: *u8, n: i64) {
    if n <= 0 { heap_free(p); return }
    even_free(p, n - 1)
}
fn even_free(p: *u8, n: i64) {
    if n <= 0 { heap_free(p); return }
    odd_free(p, n - 1)
}
fn main() -> i64 {
    let p = heap_alloc_zeroed(32)
    even_free(p, 4)
    p[0] = 7 as u8
    return 0
}
