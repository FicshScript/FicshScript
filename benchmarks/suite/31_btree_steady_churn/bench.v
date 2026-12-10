// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

const btree_t = 8
const btree_max_keys = 15

struct BTreeNode {
mut:
	keys     [15]u64
	vals     [15]u64
	children [16]voidptr
	n        int
	leaf     bool
}

struct BTree {
mut:
	root &BTreeNode = unsafe { nil }
}

@[inline]
fn child_at(x &BTreeNode, idx int) &BTreeNode {
	return unsafe { &BTreeNode(x.children[idx]) }
}

@[inline]
fn set_child(mut x BTreeNode, idx int, c &BTreeNode) {
	x.children[idx] = voidptr(c)
}

@[inline]
fn clear_child(mut x BTreeNode, idx int) {
	x.children[idx] = unsafe { nil }
}

@[inline]
fn splitmix64(mut state &u64) u64 {
	unsafe {
		*state += u64(0x9E3779B97F4A7C15)
		mut z := *state
		z = (z ^ (z >> 30)) * u64(0xBF58476D1CE4E5B9)
		z = (z ^ (z >> 27)) * u64(0x94D049BB133111EB)
		return z ^ (z >> 31)
	}
}

fn node_alloc(leaf bool) &BTreeNode {
	return &BTreeNode{
		n: 0
		leaf: leaf
	}
}

fn btree_find(t &BTree, key u64, mut out_val &u64) bool {
	mut cur := t.root
	for !isnil(cur) {
		mut i := 0
		for i < cur.n && key > cur.keys[i] {
			i++
		}
		if i < cur.n && key == cur.keys[i] {
			unsafe {
				*out_val = cur.vals[i]
			}
			return true
		}
		if cur.leaf {
			return false
		}
		cur = child_at(cur, i)
	}
	return false
}

fn split_child(mut parent BTreeNode, idx int) {
	mut y := child_at(parent, idx)
	mut z := node_alloc(y.leaf)
	z.n = btree_t - 1

	for j := 0; j < btree_t - 1; j++ {
		z.keys[j] = y.keys[j + btree_t]
		z.vals[j] = y.vals[j + btree_t]
	}
	if !y.leaf {
		for j := 0; j < btree_t; j++ {
			z.children[j] = y.children[j + btree_t]
			clear_child(mut y, j + btree_t)
		}
	}
	y.n = btree_t - 1

	for j := parent.n; j >= idx + 1; j-- {
		parent.children[j + 1] = parent.children[j]
	}
	set_child(mut parent, idx + 1, z)

	for j := parent.n - 1; j >= idx; j-- {
		parent.keys[j + 1] = parent.keys[j]
		parent.vals[j + 1] = parent.vals[j]
	}
	parent.keys[idx] = y.keys[btree_t - 1]
	parent.vals[idx] = y.vals[btree_t - 1]
	parent.n++
}

fn insert_non_full(mut x BTreeNode, key u64, val u64) {
	mut i := x.n - 1
	if x.leaf {
		for i >= 0 && key < x.keys[i] {
			x.keys[i + 1] = x.keys[i]
			x.vals[i + 1] = x.vals[i]
			i--
		}
		x.keys[i + 1] = key
		x.vals[i + 1] = val
		x.n++
		return
	}
	for i >= 0 && key < x.keys[i] {
		i--
	}
	i++
	if child_at(x, i).n == btree_max_keys {
		split_child(mut x, i)
		if key > x.keys[i] {
			i++
		}
	}
	mut next_c := child_at(x, i)
	insert_non_full(mut next_c, key, val)
}

fn btree_insert(mut t BTree, key u64, val u64) {
	if isnil(t.root) {
		mut r := node_alloc(true)
		r.keys[0] = key
		r.vals[0] = val
		r.n = 1
		t.root = r
		return
	}
	if t.root.n == btree_max_keys {
		mut s := node_alloc(false)
		set_child(mut s, 0, t.root)
		t.root = s
		split_child(mut s, 0)
		insert_non_full(mut s, key, val)
	} else {
		insert_non_full(mut t.root, key, val)
	}
}

fn borrow_from_prev(mut x BTreeNode, idx int) {
	mut child := child_at(x, idx)
	mut sib := child_at(x, idx - 1)

	for i := child.n - 1; i >= 0; i-- {
		child.keys[i + 1] = child.keys[i]
		child.vals[i + 1] = child.vals[i]
	}
	if !child.leaf {
		for i := child.n; i >= 0; i-- {
			child.children[i + 1] = child.children[i]
		}
	}
	child.keys[0] = x.keys[idx - 1]
	child.vals[0] = x.vals[idx - 1]
	if !child.leaf {
		child.children[0] = sib.children[sib.n]
		clear_child(mut sib, sib.n)
	}
	x.keys[idx - 1] = sib.keys[sib.n - 1]
	x.vals[idx - 1] = sib.vals[sib.n - 1]
	child.n++
	sib.n--
}

fn borrow_from_next(mut x BTreeNode, idx int) {
	mut child := child_at(x, idx)
	mut sib := child_at(x, idx + 1)

	child.keys[child.n] = x.keys[idx]
	child.vals[child.n] = x.vals[idx]
	if !child.leaf {
		child.children[child.n + 1] = sib.children[0]
	}
	x.keys[idx] = sib.keys[0]
	x.vals[idx] = sib.vals[0]

	for i := 1; i < sib.n; i++ {
		sib.keys[i - 1] = sib.keys[i]
		sib.vals[i - 1] = sib.vals[i]
	}
	if !sib.leaf {
		for i := 1; i <= sib.n; i++ {
			sib.children[i - 1] = sib.children[i]
		}
		clear_child(mut sib, sib.n)
	}
	child.n++
	sib.n--
}

fn merge_children(mut x BTreeNode, idx int) {
	mut child := child_at(x, idx)
	mut sib := child_at(x, idx + 1)

	child.keys[btree_t - 1] = x.keys[idx]
	child.vals[btree_t - 1] = x.vals[idx]

	for i := 0; i < sib.n; i++ {
		child.keys[i + btree_t] = sib.keys[i]
		child.vals[i + btree_t] = sib.vals[i]
	}
	if !child.leaf {
		for i := 0; i <= sib.n; i++ {
			child.children[i + btree_t] = sib.children[i]
			clear_child(mut sib, i)
		}
	}

	for i := idx + 1; i < x.n; i++ {
		x.keys[i - 1] = x.keys[i]
		x.vals[i - 1] = x.vals[i]
	}
	for i := idx + 2; i <= x.n; i++ {
		x.children[i - 1] = x.children[i]
	}
	clear_child(mut x, x.n)

	child.n += sib.n + 1
	x.n--
}

fn fill_child(mut x BTreeNode, idx int) {
	if idx != 0 && child_at(x, idx - 1).n >= btree_t {
		borrow_from_prev(mut x, idx)
	} else if idx != x.n && child_at(x, idx + 1).n >= btree_t {
		borrow_from_next(mut x, idx)
	} else if idx != x.n {
		merge_children(mut x, idx)
	} else {
		merge_children(mut x, idx - 1)
	}
}

fn delete_from_node(mut x BTreeNode, key u64) {
	mut idx := 0
	for idx < x.n && x.keys[idx] < key {
		idx++
	}
	if idx < x.n && x.keys[idx] == key {
		if x.leaf {
			for i := idx + 1; i < x.n; i++ {
				x.keys[i - 1] = x.keys[i]
				x.vals[i - 1] = x.vals[i]
			}
			x.n--
		} else if child_at(x, idx).n >= btree_t {
			mut cur := child_at(x, idx)
			for !cur.leaf {
				cur = child_at(cur, cur.n)
			}
			pk := cur.keys[cur.n - 1]
			pv := cur.vals[cur.n - 1]
			x.keys[idx] = pk
			x.vals[idx] = pv
			mut cnode := child_at(x, idx)
			delete_from_node(mut cnode, pk)
		} else if child_at(x, idx + 1).n >= btree_t {
			mut cur := child_at(x, idx + 1)
			for !cur.leaf {
				cur = child_at(cur, 0)
			}
			sk := cur.keys[0]
			sv := cur.vals[0]
			x.keys[idx] = sk
			x.vals[idx] = sv
			mut cnode := child_at(x, idx + 1)
			delete_from_node(mut cnode, sk)
		} else {
			merge_children(mut x, idx)
			mut cnode := child_at(x, idx)
			delete_from_node(mut cnode, key)
		}
		return
	}

	if x.leaf {
		return
	}

	flag := idx == x.n
	if child_at(x, idx).n < btree_t {
		fill_child(mut x, idx)
	}
	if flag && idx > x.n {
		mut cnode := child_at(x, idx - 1)
		delete_from_node(mut cnode, key)
	} else {
		mut cnode := child_at(x, idx)
		delete_from_node(mut cnode, key)
	}
}

fn btree_delete(mut t BTree, key u64) {
	if isnil(t.root) {
		return
	}
	delete_from_node(mut t.root, key)
	if t.root.n == 0 {
		mut tmp := t.root
		if t.root.leaf {
			t.root = unsafe { nil }
		} else {
			t.root = child_at(t.root, 0)
			clear_child(mut tmp, 0)
		}
	}
}

fn inorder_checksum(x &BTreeNode, mut hash &u64, mut count &i64) {
	if isnil(x) {
		return
	}
	for i := 0; i < x.n; i++ {
		if !x.leaf {
			inorder_checksum(child_at(x, i), mut hash, mut count)
		}
		unsafe {
			*count = *count + 1
			*hash = (*hash) * u64(0x9E3779B97F4A7C15) + (x.keys[i] ^ (x.vals[i] << 1))
		}
	}
	if !x.leaf {
		inorder_checksum(child_at(x, x.n), mut hash, mut count)
	}
}

@[noinline]
fn run_btree_churn(mut live []u64) i64 {
	mut tree := BTree{}
	mut key_rng := u64(0x123456789ABCDEF0)
	mut op_rng := u64(0xFEDCBA9876543210)
	mut live_len := 0

	for _ in 0 .. 150000 {
		k := splitmix64(mut &key_rng)
		v := k ^ u64(0xA5A5A5A5A5A5A5A5)
		btree_insert(mut tree, k, v)
		live[live_len] = k
		live_len++
	}

	mut find_sum := u64(0)
	mut find_hits := i64(0)
	for _ in 0 .. 600000 {
		r := splitmix64(mut &op_rng) % 10
		if r < 4 {
			if live_len > 0 {
				idx := int(splitmix64(mut &op_rng) % u64(live_len))
				mut val := u64(0)
				if btree_find(&tree, live[idx], mut &val) {
					find_sum += val
					find_hits++
				}
			}
		} else if r < 7 {
			if live_len < live.len {
				k := splitmix64(mut &key_rng)
				v := k ^ u64(0xA5A5A5A5A5A5A5A5)
				btree_insert(mut tree, k, v)
				live[live_len] = k
				live_len++
			}
		} else if live_len > 0 {
			idx := int(splitmix64(mut &op_rng) % u64(live_len))
			k := live[idx]
			btree_delete(mut tree, k)
			live_len--
			live[idx] = live[live_len]
		}
	}

	mut hash := u64(0xCBF29CE484222325)
	mut count := i64(0)
	inorder_checksum(tree.root, mut &hash, mut &count)
	tree.root = unsafe { nil }

	combined := hash ^ u64(count) ^ find_sum ^ u64(find_hits)
	return i64(combined & u64(0x7FFFFFFFFFFFFFFF))
}

fn main() {
	mut live := []u64{len: 750000}
	sw := time.new_stopwatch()
	chk := run_btree_churn(mut live)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6
	println('time_ms=${ms:.3f} checksum=${chk}')
}
