// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

fn main() -> i64 {
    var a: [16]i64
    for i in 0..16 { a[i] = i }
    let s1 = a[4..12]
    let s2 = s1[2..6]
    if s2[0] != 6 || s2[3] != 9 { return 1 }
    return 0
}
