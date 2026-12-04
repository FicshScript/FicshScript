// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=use-after-free|provenance

import std.mem
struct Hold { addr: u64 }
fn main() -> i64 {
    let p = heap_alloc_zeroed(32)
    var h = Hold { addr: p as u64 }
    heap_free(p)
    let q = h.addr as *u8
    let v = q[0] as i64
    return v
}
