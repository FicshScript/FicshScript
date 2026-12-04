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

import std.mem
struct Node { buf: *u8 }
fn main() -> i64 {
    let n = heap_alloc_zeroed(sizeof(Node)) as *Node
    n.buf = heap_alloc_zeroed(32)
    n.buf = heap_alloc_zeroed(32)
    heap_free(n.buf)
    heap_free(n as *u8)
    return 0
}
