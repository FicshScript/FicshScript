// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=strict_static:mem_ptr_int_cast
// ADV: RT_MODES=provenance,full
// ADV: RT_TRAP=provenance|forged|unexposed

import std.mem
fn main() -> i64 {
    let p = (65536 as u64) as *u8
    let v = p[0] as i64
    return v
}
