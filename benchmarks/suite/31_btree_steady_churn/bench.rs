// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

const BTREE_T: usize = 8;
const BTREE_MAX_KEYS: usize = 2 * BTREE_T - 1;
const BTREE_MAX_CHILDREN: usize = 2 * BTREE_T;
const NONE_NODE: Option<Box<BTreeNode>> = None;

struct BTreeNode {
    keys: [u64; BTREE_MAX_KEYS],
    vals: [u64; BTREE_MAX_KEYS],
    children: [Option<Box<BTreeNode>>; BTREE_MAX_CHILDREN],
    n: usize,
    leaf: bool,
}

impl BTreeNode {
    fn new(leaf: bool) -> Box<BTreeNode> {
        Box::new(BTreeNode {
            keys: [0; BTREE_MAX_KEYS],
            vals: [0; BTREE_MAX_KEYS],
            children: [NONE_NODE; BTREE_MAX_CHILDREN],
            n: 0,
            leaf,
        })
    }
}

struct BTree {
    root: Option<Box<BTreeNode>>,
}

#[inline(always)]
fn splitmix64(state: &mut u64) -> u64 {
    *state = state.wrapping_add(0x9E3779B97F4A7C15);
    let mut z = *state;
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
    z ^ (z >> 31)
}

fn btree_find(t: &BTree, key: u64) -> Option<u64> {
    let mut cur = t.root.as_deref();
    while let Some(node) = cur {
        let mut i = 0;
        while i < node.n && key > node.keys[i] {
            i += 1;
        }
        if i < node.n && key == node.keys[i] {
            return Some(node.vals[i]);
        }
        if node.leaf {
            return None;
        }
        cur = node.children[i].as_deref();
    }
    None
}

fn split_child(parent: &mut BTreeNode, idx: usize) {
    let mut z;
    let mid_key;
    let mid_val;
    {
        let y = parent.children[idx].as_mut().unwrap();
        z = BTreeNode::new(y.leaf);
        z.n = BTREE_T - 1;
        for j in 0..(BTREE_T - 1) {
            z.keys[j] = y.keys[j + BTREE_T];
            z.vals[j] = y.vals[j + BTREE_T];
        }
        if !y.leaf {
            for j in 0..BTREE_T {
                z.children[j] = y.children[j + BTREE_T].take();
            }
        }
        y.n = BTREE_T - 1;
        mid_key = y.keys[BTREE_T - 1];
        mid_val = y.vals[BTREE_T - 1];
    }

    for j in (idx + 1..=parent.n).rev() {
        parent.children[j + 1] = parent.children[j].take();
    }
    parent.children[idx + 1] = Some(z);

    for j in (idx..parent.n).rev() {
        parent.keys[j + 1] = parent.keys[j];
        parent.vals[j + 1] = parent.vals[j];
    }
    parent.keys[idx] = mid_key;
    parent.vals[idx] = mid_val;
    parent.n += 1;
}

fn insert_non_full(mut x: &mut BTreeNode, key: u64, val: u64) {
    loop {
        if x.leaf {
            let mut i = x.n;
            while i > 0 && key < x.keys[i - 1] {
                x.keys[i] = x.keys[i - 1];
                x.vals[i] = x.vals[i - 1];
                i -= 1;
            }
            x.keys[i] = key;
            x.vals[i] = val;
            x.n += 1;
            return;
        }
        let mut i = x.n;
        while i > 0 && key < x.keys[i - 1] {
            i -= 1;
        }
        if x.children[i].as_ref().unwrap().n == BTREE_MAX_KEYS {
            split_child(x, i);
            if key > x.keys[i] {
                i += 1;
            }
        }
        x = x.children[i].as_mut().unwrap();
    }
}

fn btree_insert(t: &mut BTree, key: u64, val: u64) {
    if t.root.is_none() {
        let mut r = BTreeNode::new(true);
        r.keys[0] = key;
        r.vals[0] = val;
        r.n = 1;
        t.root = Some(r);
        return;
    }
    if t.root.as_ref().unwrap().n == BTREE_MAX_KEYS {
        let mut s = BTreeNode::new(false);
        s.children[0] = t.root.take();
        split_child(&mut s, 0);
        insert_non_full(&mut s, key, val);
        t.root = Some(s);
    } else {
        insert_non_full(t.root.as_mut().unwrap(), key, val);
    }
}

fn borrow_from_prev(x: &mut BTreeNode, idx: usize) {
    let (left, right) = x.children.split_at_mut(idx);
    let sib = left[idx - 1].as_mut().unwrap();
    let child = right[0].as_mut().unwrap();

    for i in (0..child.n).rev() {
        child.keys[i + 1] = child.keys[i];
        child.vals[i + 1] = child.vals[i];
    }
    if !child.leaf {
        for i in (0..=child.n).rev() {
            child.children[i + 1] = child.children[i].take();
        }
    }
    child.keys[0] = x.keys[idx - 1];
    child.vals[0] = x.vals[idx - 1];
    if !child.leaf {
        child.children[0] = sib.children[sib.n].take();
    }
    x.keys[idx - 1] = sib.keys[sib.n - 1];
    x.vals[idx - 1] = sib.vals[sib.n - 1];
    child.n += 1;
    sib.n -= 1;
}

fn borrow_from_next(x: &mut BTreeNode, idx: usize) {
    let (left, right) = x.children.split_at_mut(idx + 1);
    let child = left[idx].as_mut().unwrap();
    let sib = right[0].as_mut().unwrap();

    child.keys[child.n] = x.keys[idx];
    child.vals[child.n] = x.vals[idx];
    if !child.leaf {
        child.children[child.n + 1] = sib.children[0].take();
    }
    x.keys[idx] = sib.keys[0];
    x.vals[idx] = sib.vals[0];

    for i in 1..sib.n {
        sib.keys[i - 1] = sib.keys[i];
        sib.vals[i - 1] = sib.vals[i];
    }
    if !sib.leaf {
        for i in 1..=sib.n {
            sib.children[i - 1] = sib.children[i].take();
        }
    }
    child.n += 1;
    sib.n -= 1;
}

fn merge_children(x: &mut BTreeNode, idx: usize) {
    let mut sib = x.children[idx + 1].take().unwrap();
    {
        let child = x.children[idx].as_mut().unwrap();
        child.keys[BTREE_T - 1] = x.keys[idx];
        child.vals[BTREE_T - 1] = x.vals[idx];

        for i in 0..sib.n {
            child.keys[i + BTREE_T] = sib.keys[i];
            child.vals[i + BTREE_T] = sib.vals[i];
        }
        if !child.leaf {
            for i in 0..=sib.n {
                child.children[i + BTREE_T] = sib.children[i].take();
            }
        }
        child.n += sib.n + 1;
    }

    for i in (idx + 1)..x.n {
        x.keys[i - 1] = x.keys[i];
        x.vals[i - 1] = x.vals[i];
    }
    for i in (idx + 2)..=x.n {
        x.children[i - 1] = x.children[i].take();
    }
    x.n -= 1;
}

fn fill_child(x: &mut BTreeNode, idx: usize) {
    if idx != 0 && x.children[idx - 1].as_ref().unwrap().n >= BTREE_T {
        borrow_from_prev(x, idx);
    } else if idx != x.n && x.children[idx + 1].as_ref().unwrap().n >= BTREE_T {
        borrow_from_next(x, idx);
    } else if idx != x.n {
        merge_children(x, idx);
    } else {
        merge_children(x, idx - 1);
    }
}

fn delete_from_node(x: &mut BTreeNode, key: u64) {
    let mut idx = 0;
    while idx < x.n && x.keys[idx] < key {
        idx += 1;
    }
    if idx < x.n && x.keys[idx] == key {
        if x.leaf {
            for i in (idx + 1)..x.n {
                x.keys[i - 1] = x.keys[i];
                x.vals[i - 1] = x.vals[i];
            }
            x.n -= 1;
        } else if x.children[idx].as_ref().unwrap().n >= BTREE_T {
            let mut cur = x.children[idx].as_deref().unwrap();
            while !cur.leaf {
                cur = cur.children[cur.n].as_deref().unwrap();
            }
            let pk = cur.keys[cur.n - 1];
            let pv = cur.vals[cur.n - 1];
            x.keys[idx] = pk;
            x.vals[idx] = pv;
            delete_from_node(x.children[idx].as_mut().unwrap(), pk);
        } else if x.children[idx + 1].as_ref().unwrap().n >= BTREE_T {
            let mut cur = x.children[idx + 1].as_deref().unwrap();
            while !cur.leaf {
                cur = cur.children[0].as_deref().unwrap();
            }
            let sk = cur.keys[0];
            let sv = cur.vals[0];
            x.keys[idx] = sk;
            x.vals[idx] = sv;
            delete_from_node(x.children[idx + 1].as_mut().unwrap(), sk);
        } else {
            merge_children(x, idx);
            delete_from_node(x.children[idx].as_mut().unwrap(), key);
        }
        return;
    }

    if x.leaf {
        return;
    }

    let flag = idx == x.n;
    if x.children[idx].as_ref().unwrap().n < BTREE_T {
        fill_child(x, idx);
    }
    if flag && idx > x.n {
        delete_from_node(x.children[idx - 1].as_mut().unwrap(), key);
    } else {
        delete_from_node(x.children[idx].as_mut().unwrap(), key);
    }
}

fn btree_delete(t: &mut BTree, key: u64) {
    if let Some(r) = t.root.as_mut() {
        delete_from_node(r, key);
        if r.n == 0 {
            t.root = if r.leaf {
                None
            } else {
                r.children[0].take()
            };
        }
    }
}

fn inorder_checksum(node: Option<&BTreeNode>, hash: &mut u64, count: &mut i64) {
    if let Some(x) = node {
        for i in 0..x.n {
            if !x.leaf {
                inorder_checksum(x.children[i].as_deref(), hash, count);
            }
            *count += 1;
            *hash = hash
                .wrapping_mul(0x9E3779B97F4A7C15)
                .wrapping_add(x.keys[i] ^ (x.vals[i] << 1));
        }
        if !x.leaf {
            inorder_checksum(x.children[x.n].as_deref(), hash, count);
        }
    }
}

#[inline(never)]
fn run_btree_churn(live: &mut [u64]) -> i64 {
    let mut tree = BTree { root: None };
    let mut key_rng: u64 = 0x123456789ABCDEF0;
    let mut op_rng: u64 = 0xFEDCBA9876543210;
    let mut live_len: usize = 0;

    for _ in 0..150_000 {
        let k = splitmix64(&mut key_rng);
        let v = k ^ 0xA5A5A5A5A5A5A5A5;
        btree_insert(&mut tree, k, v);
        live[live_len] = k;
        live_len += 1;
    }

    let mut find_sum: u64 = 0;
    let mut find_hits: i64 = 0;
    for _ in 0..600_000 {
        let r = splitmix64(&mut op_rng) % 10;
        if r < 4 {
            if live_len > 0 {
                let idx = (splitmix64(&mut op_rng) % (live_len as u64)) as usize;
                if let Some(val) = btree_find(&tree, live[idx]) {
                    find_sum = find_sum.wrapping_add(val);
                    find_hits += 1;
                }
            }
        } else if r < 7 {
            if live_len < live.len() {
                let k = splitmix64(&mut key_rng);
                let v = k ^ 0xA5A5A5A5A5A5A5A5;
                btree_insert(&mut tree, k, v);
                live[live_len] = k;
                live_len += 1;
            }
        } else if live_len > 0 {
            let idx = (splitmix64(&mut op_rng) % (live_len as u64)) as usize;
            let k = live[idx];
            btree_delete(&mut tree, k);
            live_len -= 1;
            live[idx] = live[live_len];
        }
    }

    let mut hash: u64 = 0xCBF29CE484222325;
    let mut count: i64 = 0;
    inorder_checksum(tree.root.as_deref(), &mut hash, &mut count);
    drop(tree);

    let combined = hash ^ (count as u64) ^ find_sum ^ (find_hits as u64);
    (combined & 0x7FFFFFFFFFFFFFFF) as i64
}

fn main() {
    let mut live = vec![0u64; 750_000];
    let t0 = Instant::now();
    let chk = run_btree_churn(&mut live);
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;
    println!("time_ms={:.3} checksum={}", dt_ms, chk);
}
