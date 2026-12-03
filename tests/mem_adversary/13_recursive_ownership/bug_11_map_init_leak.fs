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

import std.collections
fn main() -> i64 {
    var m: MapI64[i64]
    map_init[i64](&m, 16)
    let _ = map_put[i64](&m, 1, 99)
    return 0
}
