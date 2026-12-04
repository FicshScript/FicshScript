// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_uaf
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=use-after-free

import std.mem
struct Node { buf: *u8 }
fn main() -> i64 {
    let n1 = heap_alloc_zeroed(sizeof(Node)) as *Node
    let n2 = heap_alloc_zeroed(sizeof(Node)) as *Node
    let p = heap_alloc_zeroed(32)
    n1.buf = p; n2.buf = p
    heap_free(n1.buf)
    n2.buf[0] = 9 as u8
    heap_free(n1 as *u8); heap_free(n2 as *u8)
    return 0
}
