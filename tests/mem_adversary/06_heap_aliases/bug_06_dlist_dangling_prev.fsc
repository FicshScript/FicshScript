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
struct DNode { val: i64, prev: *DNode, next: *DNode }
fn main() -> i64 {
    let n1 = heap_alloc_zeroed(sizeof(DNode)) as *DNode
    let n2 = heap_alloc_zeroed(sizeof(DNode)) as *DNode
    n1.val = 10; n2.val = 20
    n1.next = n2; n2.prev = n1
    heap_free(n1 as *u8)
    let v = n2.prev.val
    heap_free(n2 as *u8)
    return v
}
