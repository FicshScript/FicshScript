// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.mem
fn mk1(n: i64) -> *u8 { return heap_alloc_zeroed(n) }
fn mk2(n: i64) -> *u8 { return mk1(n) }
fn mk3(n: i64) -> *u8 { return mk2(n) }
fn mk4(n: i64) -> *u8 { return mk3(n) }
fn mk5(n: i64) -> *u8 { return mk4(n) }
fn mk6(n: i64) -> *u8 { return mk5(n) }
fn fr1(p: *u8) { heap_free(p) }
fn fr2(p: *u8) { fr1(p) }
fn fr3(p: *u8) { fr2(p) }
fn fr4(p: *u8) { fr3(p) }
fn fr5(p: *u8) { fr4(p) }
fn fr6(p: *u8) { fr5(p) }
fn main() -> i64 {
    let p = mk6(64)
    p[0] = 7 as u8
    let v = p[0] as i64
    fr6(p)
    if v == 7 { return 0 }
    return 1
}
