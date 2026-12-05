// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

#[derive(Clone, Copy)]
struct HeapNode {
    dist: i64,
    node: usize,
}

fn heap_push(h: &mut Vec<HeapNode>, item: HeapNode) {
    h.push(item);
    let mut idx = h.len() - 1;
    while idx > 0 {
        let p = (idx - 1) >> 1;
        if h[p].dist <= h[idx].dist {
            break;
        }
        h.swap(p, idx);
        idx = p;
    }
}

fn heap_pop(h: &mut Vec<HeapNode>) -> HeapNode {
    let top = h[0];
    let last = h.pop().unwrap();
    let n = h.len();
    if n > 0 {
        h[0] = last;
        let mut idx = 0;
        loop {
            let l = (idx << 1) + 1;
            if l >= n {
                break;
            }
            let mut best = l;
            let r = l + 1;
            if r < n && h[r].dist < h[l].dist {
                best = r;
            }
            if h[idx].dist <= h[best].dist {
                break;
            }
            h.swap(idx, best);
            idx = best;
        }
    }
    top
}

#[inline(never)]
fn dijkstra_run(nv: usize, head: &[usize], to: &[usize], wt: &[i64], src: usize, dist: &mut [i64]) -> i64 {
    let inf: i64 = 1_000_000_000_000_000;
    dist.fill(inf);
    dist[src] = 0;

    let mut pq = Vec::with_capacity(1024);
    heap_push(&mut pq, HeapNode { dist: 0, node: src });
    while !pq.is_empty() {
        let cur = heap_pop(&mut pq);
        let u = cur.node;
        if cur.dist > dist[u] {
            continue;
        }
        let e_start = head[u];
        let e_end = head[u + 1];
        for e in e_start..e_end {
            let v = to[e];
            let nd = cur.dist + wt[e];
            if nd < dist[v] {
                dist[v] = nd;
                heap_push(&mut pq, HeapNode { dist: nd, node: v });
            }
        }
    }

    let mut sum: i64 = 0;
    for &d in dist.iter() {
        if d < inf {
            sum += d;
        }
    }
    sum
}

fn main() {
    let nv: usize = 65536;
    let deg: usize = 6;
    let ne = nv * deg;
    let mut head = vec![0usize; nv + 1];
    let mut to = vec![0usize; ne];
    let mut wt = vec![0i64; ne];
    let mut dist = vec![0i64; nv];

    let mut st: u64 = 0x123456789ABCDEF1;
    for u in 0..nv {
        head[u] = u * deg;
        for k in 0..deg {
            st ^= st << 13; st ^= st >> 7; st ^= st << 17;
            let dst_v = ((st >> 16) as usize) & (nv - 1);
            st ^= st << 13; st ^= st >> 7; st ^= st << 17;
            let w = 1 + ((st >> 8) % 1000) as i64;
            to[u * deg + k] = dst_v;
            wt[u * deg + k] = w;
        }
    }
    head[nv] = ne;

    let srcs = [0usize, 16384, 32768, 49152];
    let t0 = Instant::now();
    let mut total: i64 = 0;
    for &s in srcs.iter() {
        total += dijkstra_run(nv, &head, &to, &wt, s, &mut dist);
    }
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;
    println!("time_ms={:.3} checksum={}", dt_ms, total);
}
