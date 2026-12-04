// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_double_free
// ADV: RT_MODES=fast,strict,provenance,full
// ADV: RT_TRAP=double-free|use-after-free|provenance

import std.mem
fn main() -> i64 {
    let p = heap_alloc_zeroed(32)
    let addr = p as u64
    heap_free(p)
    heap_free(addr as *u8)
    return 0
}
