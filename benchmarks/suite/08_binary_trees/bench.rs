// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

struct TreeNode {
    left: Option<Box<TreeNode>>,
    right: Option<Box<TreeNode>>,
}

fn bottom_up_tree(depth: i64) -> Box<TreeNode> {
    if depth > 0 {
        Box::new(TreeNode {
            left: Some(bottom_up_tree(depth - 1)),
            right: Some(bottom_up_tree(depth - 1)),
        })
    } else {
        Box::new(TreeNode { left: None, right: None })
    }
}

fn item_check(n: &TreeNode) -> i64 {
    match (&n.left, &n.right) {
        (Some(l), Some(r)) => 1 + item_check(l) + item_check(r),
        _ => 1,
    }
}

#[inline(never)]
fn run_binary_trees(min_depth: i64, max_depth: i64) -> i64 {
    let mut total_chk: i64 = 0;
    let long_lived = bottom_up_tree(max_depth);

    let mut depth = min_depth;
    while depth <= max_depth {
        let iters = 1i64 << (max_depth - depth + min_depth);
        let mut chk: i64 = 0;
        for _ in 0..iters {
            let t = bottom_up_tree(depth);
            chk += item_check(&t);
        }
        total_chk += chk;
        depth += 2;
    }

    total_chk += item_check(&long_lived);
    total_chk
}

fn main() {
    let t0 = Instant::now();
    let chk = run_binary_trees(4, 16);
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;
    println!("time_ms={:.3} checksum={}", dt_ms, chk);
}
