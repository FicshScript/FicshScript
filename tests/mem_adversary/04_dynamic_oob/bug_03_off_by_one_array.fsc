// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_oob
// ADV: RT_MODES=fast,strict,provenance,full
// ADV: RT_TRAP=out of bounds|out-of-bounds

fn main() -> i64 {
    var a: [4]i64
    var i: i64 = 4
    return a[i]
}
