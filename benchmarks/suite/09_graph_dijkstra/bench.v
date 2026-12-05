// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

struct HeapNode {
	dist i64
	node int
}

fn heap_push(mut h []HeapNode, item HeapNode) {
	h << item
	mut idx := h.len - 1
	for idx > 0 {
		p := (idx - 1) >> 1
		if h[p].dist <= h[idx].dist {
			break
		}
		tmp := h[p]
		h[p] = h[idx]
		h[idx] = tmp
		idx = p
	}
}

fn heap_pop(mut h []HeapNode) HeapNode {
	top := h[0]
	n := h.len - 1
	if n > 0 {
		h[0] = h[n]
	}
	h.trim(n)
	mut idx := 0
	for {
		l := (idx << 1) + 1
		if l >= n {
			break
		}
		mut best := l
		r := l + 1
		if r < n && h[r].dist < h[l].dist {
			best = r
		}
		if h[idx].dist <= h[best].dist {
			break
		}
		tmp := h[idx]
		h[idx] = h[best]
		h[best] = tmp
		idx = best
	}
	return top
}

@[noinline]
fn dijkstra_run(nv int, head []int, to []int, wt []i64, src int, mut dist []i64) i64 {
	inf := i64(1000000000000000)
	for i := 0; i < nv; i++ {
		dist[i] = inf
	}
	dist[src] = 0

	mut pq := []HeapNode{cap: 1024}
	heap_push(mut pq, HeapNode{0, src})
	for pq.len > 0 {
		cur := heap_pop(mut pq)
		u := cur.node
		if cur.dist > dist[u] {
			continue
		}
		e_start := head[u]
		e_end := head[u + 1]
		for e := e_start; e < e_end; e++ {
			v := to[e]
			nd := cur.dist + wt[e]
			if nd < dist[v] {
				dist[v] = nd
				heap_push(mut pq, HeapNode{nd, v})
			}
		}
	}

	mut sum := i64(0)
	for i := 0; i < nv; i++ {
		if dist[i] < inf {
			sum += dist[i]
		}
	}
	return sum
}

fn main() {
	nv := 65536
	deg := 6
	ne := nv * deg
	mut head := []int{len: nv + 1}
	mut to := []int{len: ne}
	mut wt := []i64{len: ne}
	mut dist := []i64{len: nv}

	mut st := u64(0x123456789ABCDEF1)
	for u in 0 .. nv {
		head[u] = u * deg
		for k in 0 .. deg {
			st ^= st << 13; st ^= st >> 7; st ^= st << 17
			dst_v := int((st >> 16) & u64(nv - 1))
			st ^= st << 13; st ^= st >> 7; st ^= st << 17
			w := i64(1) + i64((st >> 8) % 1000)
			to[u * deg + k] = dst_v
			wt[u * deg + k] = w
		}
	}
	head[nv] = ne

	srcs := [0, 16384, 32768, 49152]
	sw := time.new_stopwatch()
	mut total := i64(0)
	for s in srcs {
		total += dijkstra_run(nv, head, to, wt, s, mut dist)
	}
	ms := f64(sw.elapsed().nanoseconds()) / 1e6
	println('time_ms=${ms:.3f} checksum=${total}')
}
