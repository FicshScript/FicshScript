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
    let n1 = heap_alloc_zeroed(sizeof(Node)) as *Node
    let n2 = heap_alloc_zeroed(sizeof(Node)) as *Node
    n1.buf = heap_alloc_zeroed(32)
    n2.buf = heap_alloc_zeroed(32)
    n1.buf[0] = 1 as u8
    n2.buf[0] = 2 as u8
    let tmp = n1.buf
    n1.buf = n2.buf
    n2.buf = tmp
    let sum = (n1.buf[0] as i64) + (n2.buf[0] as i64)
    heap_free(n1.buf); heap_free(n2.buf)
    heap_free(n1 as *u8); heap_free(n2 as *u8)
    if sum == 3 { return 0 }
    return 1
}
