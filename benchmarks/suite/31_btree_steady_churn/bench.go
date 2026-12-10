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

const (
	btreeT           = 8
	btreeMaxKeys     = 2*btreeT - 1
	btreeMaxChildren = 2 * btreeT
)

type BTreeNode struct {
	keys     [btreeMaxKeys]uint64
	vals     [btreeMaxKeys]uint64
	children [btreeMaxChildren]*BTreeNode
	n        int
	leaf     bool
}

type BTree struct {
	root *BTreeNode
}

func splitmix64(state *uint64) uint64 {
	*state += 0x9E3779B97F4A7C15
	z := *state
	z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9
	z = (z ^ (z >> 27)) * 0x94D049BB133111EB
	return z ^ (z >> 31)
}

func btreeFind(t *BTree, key uint64) (uint64, bool) {
	cur := t.root
	for cur != nil {
		i := 0
		for i < cur.n && key > cur.keys[i] {
			i++
		}
		if i < cur.n && key == cur.keys[i] {
			return cur.vals[i], true
		}
		if cur.leaf {
			return 0, false
		}
		cur = cur.children[i]
	}
	return 0, false
}

func splitChild(parent *BTreeNode, idx int) {
	y := parent.children[idx]
	z := &BTreeNode{leaf: y.leaf, n: btreeT - 1}

	for j := 0; j < btreeT-1; j++ {
		z.keys[j] = y.keys[j+btreeT]
		z.vals[j] = y.vals[j+btreeT]
	}
	if !y.leaf {
		for j := 0; j < btreeT; j++ {
			z.children[j] = y.children[j+btreeT]
			y.children[j+btreeT] = nil
		}
	}
	y.n = btreeT - 1

	for j := parent.n; j >= idx+1; j-- {
		parent.children[j+1] = parent.children[j]
	}
	parent.children[idx+1] = z

	for j := parent.n - 1; j >= idx; j-- {
		parent.keys[j+1] = parent.keys[j]
		parent.vals[j+1] = parent.vals[j]
	}
	parent.keys[idx] = y.keys[btreeT-1]
	parent.vals[idx] = y.vals[btreeT-1]
	parent.n++
}

func insertNonFull(x *BTreeNode, key uint64, val uint64) {
	for {
		i := x.n - 1
		if x.leaf {
			for i >= 0 && key < x.keys[i] {
				x.keys[i+1] = x.keys[i]
				x.vals[i+1] = x.vals[i]
				i--
			}
			x.keys[i+1] = key
			x.vals[i+1] = val
			x.n++
			return
		}
		for i >= 0 && key < x.keys[i] {
			i--
		}
		i++
		if x.children[i].n == btreeMaxKeys {
			splitChild(x, i)
			if key > x.keys[i] {
				i++
			}
		}
		x = x.children[i]
	}
}

func btreeInsert(t *BTree, key uint64, val uint64) {
	if t.root == nil {
		r := &BTreeNode{leaf: true, n: 1}
		r.keys[0] = key
		r.vals[0] = val
		t.root = r
		return
	}
	if t.root.n == btreeMaxKeys {
		s := &BTreeNode{leaf: false, n: 0}
		s.children[0] = t.root
		t.root = s
		splitChild(s, 0)
		insertNonFull(s, key, val)
	} else {
		insertNonFull(t.root, key, val)
	}
}

func borrowFromPrev(x *BTreeNode, idx int) {
	child := x.children[idx]
	sib := x.children[idx-1]

	for i := child.n - 1; i >= 0; i-- {
		child.keys[i+1] = child.keys[i]
		child.vals[i+1] = child.vals[i]
	}
	if !child.leaf {
		for i := child.n; i >= 0; i-- {
			child.children[i+1] = child.children[i]
		}
	}
	child.keys[0] = x.keys[idx-1]
	child.vals[0] = x.vals[idx-1]
	if !child.leaf {
		child.children[0] = sib.children[sib.n]
		sib.children[sib.n] = nil
	}
	x.keys[idx-1] = sib.keys[sib.n-1]
	x.vals[idx-1] = sib.vals[sib.n-1]
	child.n++
	sib.n--
}

func borrowFromNext(x *BTreeNode, idx int) {
	child := x.children[idx]
	sib := x.children[idx+1]

	child.keys[child.n] = x.keys[idx]
	child.vals[child.n] = x.vals[idx]
	if !child.leaf {
		child.children[child.n+1] = sib.children[0]
	}
	x.keys[idx] = sib.keys[0]
	x.vals[idx] = sib.vals[0]

	for i := 1; i < sib.n; i++ {
		sib.keys[i-1] = sib.keys[i]
		sib.vals[i-1] = sib.vals[i]
	}
	if !sib.leaf {
		for i := 1; i <= sib.n; i++ {
			sib.children[i-1] = sib.children[i]
		}
		sib.children[sib.n] = nil
	}
	child.n++
	sib.n--
}

func mergeChildren(x *BTreeNode, idx int) {
	child := x.children[idx]
	sib := x.children[idx+1]

	child.keys[btreeT-1] = x.keys[idx]
	child.vals[btreeT-1] = x.vals[idx]

	for i := 0; i < sib.n; i++ {
		child.keys[i+btreeT] = sib.keys[i]
		child.vals[i+btreeT] = sib.vals[i]
	}
	if !child.leaf {
		for i := 0; i <= sib.n; i++ {
			child.children[i+btreeT] = sib.children[i]
			sib.children[i] = nil
		}
	}

	for i := idx + 1; i < x.n; i++ {
		x.keys[i-1] = x.keys[i]
		x.vals[i-1] = x.vals[i]
	}
	for i := idx + 2; i <= x.n; i++ {
		x.children[i-1] = x.children[i]
	}
	x.children[x.n] = nil

	child.n += sib.n + 1
	x.n--
}

func fillChild(x *BTreeNode, idx int) {
	if idx != 0 && x.children[idx-1].n >= btreeT {
		borrowFromPrev(x, idx)
	} else if idx != x.n && x.children[idx+1].n >= btreeT {
		borrowFromNext(x, idx)
	} else if idx != x.n {
		mergeChildren(x, idx)
	} else {
		mergeChildren(x, idx-1)
	}
}

func deleteFromNode(x *BTreeNode, key uint64) {
	idx := 0
	for idx < x.n && x.keys[idx] < key {
		idx++
	}
	if idx < x.n && x.keys[idx] == key {
		if x.leaf {
			for i := idx + 1; i < x.n; i++ {
				x.keys[i-1] = x.keys[i]
				x.vals[i-1] = x.vals[i]
			}
			x.n--
		} else if x.children[idx].n >= btreeT {
			cur := x.children[idx]
			for !cur.leaf {
				cur = cur.children[cur.n]
			}
			pk := cur.keys[cur.n-1]
			pv := cur.vals[cur.n-1]
			x.keys[idx] = pk
			x.vals[idx] = pv
			deleteFromNode(x.children[idx], pk)
		} else if x.children[idx+1].n >= btreeT {
			cur := x.children[idx+1]
			for !cur.leaf {
				cur = cur.children[0]
			}
			sk := cur.keys[0]
			sv := cur.vals[0]
			x.keys[idx] = sk
			x.vals[idx] = sv
			deleteFromNode(x.children[idx+1], sk)
		} else {
			mergeChildren(x, idx)
			deleteFromNode(x.children[idx], key)
		}
		return
	}

	if x.leaf {
		return
	}

	flag := idx == x.n
	if x.children[idx].n < btreeT {
		fillChild(x, idx)
	}
	if flag && idx > x.n {
		deleteFromNode(x.children[idx-1], key)
	} else {
		deleteFromNode(x.children[idx], key)
	}
}

func btreeDelete(t *BTree, key uint64) {
	if t.root == nil {
		return
	}
	deleteFromNode(t.root, key)
	if t.root.n == 0 {
		tmp := t.root
		if t.root.leaf {
			t.root = nil
		} else {
			t.root = t.root.children[0]
			tmp.children[0] = nil
		}
	}
}

func inorderChecksum(x *BTreeNode, hash *uint64, count *int64) {
	if x == nil {
		return
	}
	for i := 0; i < x.n; i++ {
		if !x.leaf {
			inorderChecksum(x.children[i], hash, count)
		}
		*count++
		*hash = (*hash)*0x9E3779B97F4A7C15 + (x.keys[i] ^ (x.vals[i] << 1))
	}
	if !x.leaf {
		inorderChecksum(x.children[x.n], hash, count)
	}
}

//go:noinline
func runBtreeChurn(live []uint64) int64 {
	var tree BTree
	var keyRng uint64 = 0x123456789ABCDEF0
	var opRng uint64 = 0xFEDCBA9876543210
	liveLen := 0

	for i := 0; i < 150000; i++ {
		k := splitmix64(&keyRng)
		v := k ^ 0xA5A5A5A5A5A5A5A5
		btreeInsert(&tree, k, v)
		live[liveLen] = k
		liveLen++
	}

	var findSum uint64
	var findHits int64
	for opI := 0; opI < 600000; opI++ {
		r := splitmix64(&opRng) % 10
		if r < 4 {
			if liveLen > 0 {
				idx := int(splitmix64(&opRng) % uint64(liveLen))
				if val, ok := btreeFind(&tree, live[idx]); ok {
					findSum += val
					findHits++
				}
			}
		} else if r < 7 {
			if liveLen < len(live) {
				k := splitmix64(&keyRng)
				v := k ^ 0xA5A5A5A5A5A5A5A5
				btreeInsert(&tree, k, v)
				live[liveLen] = k
				liveLen++
			}
		} else if liveLen > 0 {
			idx := int(splitmix64(&opRng) % uint64(liveLen))
			k := live[idx]
			btreeDelete(&tree, k)
			liveLen--
			live[idx] = live[liveLen]
		}
	}

	var hash uint64 = 0xCBF29CE484222325
	var count int64
	inorderChecksum(tree.root, &hash, &count)
	tree.root = nil

	combined := hash ^ uint64(count) ^ findSum ^ uint64(findHits)
	return int64(combined & 0x7FFFFFFFFFFFFFFF)
}

func main() {
	live := make([]uint64, 750000)
	t0 := time.Now()
	chk := runBtreeChurn(live)
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chk)
}
