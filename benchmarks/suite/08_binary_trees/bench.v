// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

struct TreeNode {
	left  &TreeNode = unsafe { nil }
	right &TreeNode = unsafe { nil }
}

fn bottom_up_tree(depth i64) &TreeNode {
	if depth > 0 {
		return &TreeNode{
			left: bottom_up_tree(depth - 1)
			right: bottom_up_tree(depth - 1)
		}
	}
	return &TreeNode{}
}

fn item_check(n &TreeNode) i64 {
	if isnil(n.left) {
		return 1
	}
	return 1 + item_check(n.left) + item_check(n.right)
}

@[noinline]
fn run_binary_trees(min_depth i64, max_depth i64) i64 {
	mut total_chk := i64(0)
	long_lived := bottom_up_tree(max_depth)

	for depth := min_depth; depth <= max_depth; depth += 2 {
		iters := i64(1) << (max_depth - depth + min_depth)
		mut chk := i64(0)
		for _ in 0 .. iters {
			t := bottom_up_tree(depth)
			chk += item_check(t)
		}
		total_chk += chk
	}

	total_chk += item_check(long_lived)
	return total_chk
}

fn main() {
	sw := time.new_stopwatch()
	chk := run_binary_trees(4, 16)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6
	println('time_ms=${ms:.3f} checksum=${chk}')
}
