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
fn main() -> i64 {
    var a: Arena
    arena_init(&a, 4096)
    let p = arena_push(&a, 64, 8)
    p[0] = 3 as u8
    heap_free(p)
    arena_destroy(&a)
    return 0
}
