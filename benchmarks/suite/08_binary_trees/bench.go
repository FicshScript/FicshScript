// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package main

import (
	"fmt"
	"time"
)

type TreeNode struct {
	left  *TreeNode
	right *TreeNode
}

func bottomUpTree(depth int64) *TreeNode {
	if depth > 0 {
		return &TreeNode{
			left:  bottomUpTree(depth - 1),
			right: bottomUpTree(depth - 1),
		}
	}
	return &TreeNode{}
}

func itemCheck(n *TreeNode) int64 {
	if n.left == nil {
		return 1
	}
	return 1 + itemCheck(n.left) + itemCheck(n.right)
}

//go:noinline
func runBinaryTrees(minDepth int64, maxDepth int64) int64 {
	var totalChk int64
	longLived := bottomUpTree(maxDepth)

	for depth := minDepth; depth <= maxDepth; depth += 2 {
		iters := int64(1) << (maxDepth - depth + minDepth)
		var chk int64
		for i := int64(0); i < iters; i++ {
			t := bottomUpTree(depth)
			chk += itemCheck(t)
		}
		totalChk += chk
	}

	totalChk += itemCheck(longLived)
	return totalChk
}

func main() {
	t0 := time.Now()
	chk := runBinaryTrees(4, 16)
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chk)
}
