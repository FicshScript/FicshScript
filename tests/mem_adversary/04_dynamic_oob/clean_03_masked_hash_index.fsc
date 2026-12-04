// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

fn main() -> i64 {
    var tbl: [64]i64
    var acc: i64 = 0
    for i in 0..200 {
        let idx = (i * 37) & 63
        tbl[idx] = i
        acc += tbl[idx]
    }
    if acc <= 0 { return 1 }
    return 0
}
