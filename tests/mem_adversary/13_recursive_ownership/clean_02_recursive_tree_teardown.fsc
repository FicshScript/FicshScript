// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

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
fn sum_and_free(nd: *TNode) -> i64 {
    if nd == null { return 0 }
    let s = nd.val + sum_and_free(nd.left) + sum_and_free(nd.right)
    heap_free(nd as *u8)
    return s
}
fn main() -> i64 {
    let root = mk_tree(4)
    let s = sum_and_free(root)
    if s > 0 { return 0 }
    return 1
}
