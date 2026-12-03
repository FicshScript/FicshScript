// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

fn sum_sl(sl: []i64) -> i64 {
    var s: i64 = 0
    for i in 0..sl.len { s += sl[i] }
    return s
}
fn main() -> i64 {
    var a: [4]i64
    let empty = a[0..0]
    return sum_sl(empty)
}
