// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.mem
struct Node { buf: *u8 }
fn main() -> i64 {
    let n = heap_alloc_zeroed(sizeof(Node)) as *Node
    n.buf = heap_alloc_zeroed(32)
    n.buf[0] = 11 as u8
    let v = n.buf[0] as i64
    heap_free(n.buf)
    heap_free(n as *u8)
    if v == 11 { return 0 }
    return 1
}
