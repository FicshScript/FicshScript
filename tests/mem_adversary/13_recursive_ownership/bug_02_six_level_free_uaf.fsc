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
fn fr1(p: *u8) { heap_free(p) }
fn fr2(p: *u8) { fr1(p) }
fn fr3(p: *u8) { fr2(p) }
fn fr4(p: *u8) { fr3(p) }
fn fr5(p: *u8) { fr4(p) }
fn fr6(p: *u8) { fr5(p) }
fn main() -> i64 {
    let p = heap_alloc_zeroed(64)
    fr6(p)
    p[0] = 9 as u8
    return 0
}
