// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_alloc_mismatch
// ADV: RT_MODES=strict,full
// ADV: RT_TRAP=domain mismatch

import std.mem
import std.os
@alloc(domain="slab", size=0)
fn my_slab_alloc(sz: i64) -> *u8 {
    return os_mmap(4096)
}
@free(ptr=0, domain="slab")
fn my_slab_free(p: *u8) {
    os_munmap(p, 4096)
}
fn main() -> i64 {
    let p = my_slab_alloc(64)
    p[0] = 5 as u8
    heap_free(p)
    return 0
}
