// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.mem
fn main() -> i64 {
    var pl: Pool[i64]
    pool_init[i64](&pl, 16)
    let h1 = pool_insert[i64](&pl, 123)
    let p1 = pool_get[i64](&pl, h1)
    if p1 == null || p1[0] != 123 { pool_destroy[i64](&pl); return 1 }
    let ok = pool_remove[i64](&pl, h1)
    let stale = pool_get[i64](&pl, h1)
    pool_destroy[i64](&pl)
    if ok && stale == null { return 0 }
    return 1
}
