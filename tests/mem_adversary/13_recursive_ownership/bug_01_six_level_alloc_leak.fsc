// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_leak
// ADV: RT_MODES=strict,full
// ADV: RT_TRAP=memory leak

import std.mem
fn mk1(n: i64) -> *u8 { return heap_alloc_zeroed(n) }
fn mk2(n: i64) -> *u8 { return mk1(n) }
fn mk3(n: i64) -> *u8 { return mk2(n) }
fn mk4(n: i64) -> *u8 { return mk3(n) }
fn mk5(n: i64) -> *u8 { return mk4(n) }
fn mk6(n: i64) -> *u8 { return mk5(n) }
fn main() -> i64 {
    let p = mk6(64)
    p[0] = 1 as u8
    return 0
}
