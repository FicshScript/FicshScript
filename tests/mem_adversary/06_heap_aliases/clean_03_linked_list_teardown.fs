// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.mem
struct LNode { val: i64, next: *LNode }
fn main() -> i64 {
    var head: *LNode = null as *LNode
    for i in 0..5 {
        let nd = heap_alloc_zeroed(sizeof(LNode)) as *LNode
        nd.val = i
        nd.next = head
        head = nd
    }
    var sum: i64 = 0
    var cur = head
    while cur != null {
        let nxt = cur.next
        sum += cur.val
        heap_free(cur as *u8)
        cur = nxt
    }
    if sum == 10 { return 0 }
    return 1
}
