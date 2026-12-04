// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_uaf
// ADV: RT_MODES=none

import std.collections
fn main() -> i64 {
    var v: Vec[i64]
    vec_init[i64](&v, 8)
    vec_push[i64](&v, 1)
    vec_free[i64](&v)
    vec_push[i64](&v, 2)
    return 0
}
