// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.mem
fn step(n: i64, acc: *i64, self_fn: fn(i64, *i64, *void)) {
    if n <= 0 { return }
    acc[0] += n
    let next_fn = self_fn as *void
    self_fn(n - 1, acc, next_fn)
}
fn step_tramp(n: i64, acc: *i64, fraw: *void) {
    if n <= 0 { return }
    acc[0] += n
    let f = fraw as fn(i64, *i64, *void)
    f(n - 1, acc, fraw)
}
fn main() -> i64 {
    var acc: i64 = 0
    let f: fn(i64, *i64, *void) = step_tramp
    f(4, &acc, f as *void)
    if acc == 10 { return 0 }
    return 1
}
