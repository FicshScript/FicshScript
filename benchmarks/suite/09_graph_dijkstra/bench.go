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

type HeapNode struct {
	dist int64
	node int
}

func heapPush(h []HeapNode, item HeapNode) []HeapNode {
	h = append(h, item)
	idx := len(h) - 1
	for idx > 0 {
		p := (idx - 1) >> 1
		if h[p].dist <= h[idx].dist {
			break
		}
		h[p], h[idx] = h[idx], h[p]
		idx = p
	}
	return h
}

func heapPop(h []HeapNode) (HeapNode, []HeapNode) {
	top := h[0]
	n := len(h) - 1
	h[0] = h[n]
	h = h[:n]
	idx := 0
	for {
		l := (idx << 1) + 1
		if l >= n {
			break
		}
		best := l
		r := l + 1
		if r < n && h[r].dist < h[l].dist {
			best = r
		}
		if h[idx].dist <= h[best].dist {
			break
		}
		h[idx], h[best] = h[best], h[idx]
		idx = best
	}
	return top, h
}

//go:noinline
func dijkstraRun(nv int, head []int, to []int, wt []int64, src int, dist []int64) int64 {
	const inf int64 = 1000000000000000
	for i := 0; i < nv; i++ {
		dist[i] = inf
	}
	dist[src] = 0

	pq := make([]HeapNode, 0, 1024)
	pq = heapPush(pq, HeapNode{0, src})
	for len(pq) > 0 {
		var cur HeapNode
		cur, pq = heapPop(pq)
		u := cur.node
		if cur.dist > dist[u] {
			continue
		}
		eStart := head[u]
		eEnd := head[u+1]
		for e := eStart; e < eEnd; e++ {
			v := to[e]
			nd := cur.dist + wt[e]
			if nd < dist[v] {
				dist[v] = nd
				pq = heapPush(pq, HeapNode{nd, v})
			}
		}
	}

	var sum int64
	for i := 0; i < nv; i++ {
		if dist[i] < inf {
			sum += dist[i]
		}
	}
	return sum
}

func main() {
	const nv = 65536
	const deg = 6
	const ne = nv * deg
	head := make([]int, nv+1)
	to := make([]int, ne)
	wt := make([]int64, ne)
	dist := make([]int64, nv)

	var st uint64 = 0x123456789ABCDEF1
	for u := 0; u < nv; u++ {
		head[u] = u * deg
		for k := 0; k < deg; k++ {
			st ^= st << 13; st ^= st >> 7; st ^= st << 17
			dstV := int((st >> 16) & uint64(nv-1))
			st ^= st << 13; st ^= st >> 7; st ^= st << 17
			w := 1 + int64((st>>8)%1000)
			to[u*deg+k] = dstV
			wt[u*deg+k] = w
		}
	}
	head[nv] = ne

	srcs := [4]int{0, 16384, 32768, 49152}
	t0 := time.Now()
	var total int64
	for _, s := range srcs {
		total += dijkstraRun(nv, head, to, wt, s, dist)
	}
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, total)
}
