// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_oob
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=buffer overflow|out-of-bounds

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
    let p = my_slab_alloc(32)
    p[40] = 9 as u8
    my_slab_free(p)
    return 0
}
