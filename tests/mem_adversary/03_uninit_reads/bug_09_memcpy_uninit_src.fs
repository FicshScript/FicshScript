// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=uninitialized

import std.mem
fn main() -> i64 {
    let src = heap_alloc(64)
    let dst = heap_alloc(64)
    mem_copy_bytes(dst, src, 64)
    let v = dst[0] as i64
    heap_free(src); heap_free(dst)
    return v
}
