// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: RT_MODES=strict,full
// ADV: RT_TRAP=memory leak

import std.mem
struct TNode { val: i64, left: *TNode, right: *TNode }
fn mk_tree(d: i64) -> *TNode {
    if d <= 0 { return null as *TNode }
    let nd = heap_alloc_zeroed(sizeof(TNode)) as *TNode
    nd.val = d
    nd.left = mk_tree(d - 1)
    nd.right = mk_tree(d - 1)
    return nd
}
fn buggy_free_tree(nd: *TNode) {
    if nd == null { return }
    buggy_free_tree(nd.left)
    // Purposefully forgot nd.right!
    heap_free(nd as *u8)
}
fn main() -> i64 {
    let root = mk_tree(3)
    buggy_free_tree(root)
    return 0
}
