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
fn main() -> i64 {
    var a: Arena
    arena_init(&a, 4096)
    let p = arena_push(&a, 64, 8)
    p[0] = 11 as u8
    arena_reset(&a)
    p[0] = 22 as u8
    arena_destroy(&a)
    return 0
}
