// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

#[derive(Clone, Copy)]
struct Rec24 {
    key: u64,
    a: i64,
    b: f64,
}

#[derive(Clone, Copy)]
struct Rec64 {
    key: u64,
    payload: [u64; 7],
}

struct GenVec<T> {
    data: Vec<T>,
}

struct GenHeap<T> {
    data: Vec<T>,
}

fn splitmix64(state: &mut u64) -> u64 {
    *state = state.wrapping_add(0x9E3779B97F4A7C15);
    let mut z = *state;
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
    z ^ (z >> 31)
}

#[inline(always)]
fn mix_acc(acc: u64, v: u64) -> u64 {
    (acc ^ v).wrapping_mul(0x9E3779B97F4A7C15) ^ (acc >> 29)
}

fn gvec_init<T>(cap: usize) -> GenVec<T> {
    GenVec { data: Vec::with_capacity(cap.max(4)) }
}

fn gvec_push<T>(v: &mut GenVec<T>, item: T) {
    v.data.push(item);
}

fn gheap_init<T>(cap: usize) -> GenHeap<T> {
    GenHeap { data: Vec::with_capacity(cap.max(4)) }
}

fn gheap_sift_down<T: Copy, F: Fn(&T, &T) -> bool>(data: &mut [T], n: usize, start: usize, less: &F) {
    let mut idx = start;
    loop {
        let left = 2 * idx + 1;
        if left >= n {
            break;
        }
        let mut smallest = left;
        let right = left + 1;
        if right < n && less(&data[right], &data[left]) {
            smallest = right;
        }
        if !less(&data[smallest], &data[idx]) {
            break;
        }
        data.swap(idx, smallest);
        idx = smallest;
    }
}

fn gheap_push<T: Copy, F: Fn(&T, &T) -> bool>(h: &mut GenHeap<T>, item: T, less: &F) {
    let mut idx = h.data.len();
    h.data.push(item);
    while idx > 0 {
        let parent = (idx - 1) >> 1;
        if !less(&h.data[idx], &h.data[parent]) {
            break;
        }
        h.data.swap(idx, parent);
        idx = parent;
    }
}

fn gheap_pop<T: Copy, F: Fn(&T, &T) -> bool>(h: &mut GenHeap<T>, less: &F) -> T {
    let top = h.data[0];
    let last = h.data.pop().unwrap();
    let n = h.data.len();
    if n > 0 {
        h.data[0] = last;
        gheap_sift_down(&mut h.data, n, 0, less);
    }
    top
}

fn gheap_replace_top<T: Copy, F: Fn(&T, &T) -> bool>(h: &mut GenHeap<T>, item: T, less: &F) {
    h.data[0] = item;
    let n = h.data.len();
    gheap_sift_down(&mut h.data, n, 0, less);
}

fn g_insertion_sort<T: Copy, F: Fn(&T, &T) -> bool>(data: &mut [T], lo: usize, hi: usize, less: &F) {
    for i in (lo + 1)..=hi {
        let key = data[i];
        let mut j = i;
        while j > lo && less(&key, &data[j - 1]) {
            data[j] = data[j - 1];
            j -= 1;
        }
        data[j] = key;
    }
}

fn g_sift_down_max<T: Copy, F: Fn(&T, &T) -> bool>(
    data: &mut [T],
    base: usize,
    root: usize,
    count: usize,
    less: &F,
) {
    let mut r = root;
    loop {
        let left = 2 * r + 1;
        if left >= count {
            break;
        }
        let mut best = left;
        let right = left + 1;
        if right < count && less(&data[base + left], &data[base + right]) {
            best = right;
        }
        if !less(&data[base + r], &data[base + best]) {
            break;
        }
        data.swap(base + r, base + best);
        r = best;
    }
}

fn g_heapsort<T: Copy, F: Fn(&T, &T) -> bool>(data: &mut [T], lo: usize, hi: usize, less: &F) {
    let count = hi - lo + 1;
    let mut i = count / 2;
    while i > 0 {
        i -= 1;
        g_sift_down_max(data, lo, i, count, less);
    }
    let mut end = count - 1;
    while end > 0 {
        data.swap(lo, lo + end);
        g_sift_down_max(data, lo, 0, end, less);
        end -= 1;
    }
}

fn g_introsort_loop<T: Copy, F: Fn(&T, &T) -> bool>(
    data: &mut [T],
    mut lo: usize,
    mut hi: usize,
    mut depth: usize,
    less: &F,
) {
    while hi - lo + 1 > 16 {
        if depth == 0 {
            g_heapsort(data, lo, hi, less);
            return;
        }
        depth -= 1;
        let mid = lo + ((hi - lo) >> 1);
        if less(&data[mid], &data[lo]) { data.swap(mid, lo); }
        if less(&data[hi], &data[lo]) { data.swap(hi, lo); }
        if less(&data[hi], &data[mid]) { data.swap(hi, mid); }
        let pivot = data[mid];
        let mut i = lo;
        let mut j = hi;
        while i <= j {
            while less(&data[i], &pivot) { i += 1; }
            while less(&pivot, &data[j]) { j -= 1; }
            if i <= j {
                data.swap(i, j);
                i += 1;
                if j == 0 {
                    break;
                }
                j -= 1;
            }
        }
        if j >= lo && (j - lo) < (hi - i) {
            if lo < j { g_introsort_loop(data, lo, j, depth, less); }
            lo = i;
        } else {
            if i < hi { g_introsort_loop(data, i, hi, depth, less); }
            if j < lo { break; }
            hi = j;
        }
    }
    if lo < hi {
        g_insertion_sort(data, lo, hi, less);
    }
}

fn gsort<T: Copy, F: Fn(&T, &T) -> bool>(data: &mut [T], less: &F) {
    let len = data.len();
    if len <= 1 {
        return;
    }
    let mut depth: usize = 0;
    let mut n = len;
    while n > 1 {
        depth += 2;
        n >>= 1;
    }
    g_introsort_loop(data, 0, len - 1, depth, less);
}

fn gfold<T, G: Fn(u64, &T) -> u64>(data: &[T], init: u64, fold_fn: &G) -> u64 {
    let mut acc = init;
    for x in data.iter() {
        acc = fold_fn(acc, x);
    }
    acc
}

fn less_i32(a: &i32, b: &i32) -> bool { *a < *b }
fn fold_i32(acc: u64, x: &i32) -> u64 { mix_acc(acc, (*x as i64) as u64) }

fn less_f64(a: &f64, b: &f64) -> bool { *a < *b }
fn fold_f64(acc: u64, x: &f64) -> u64 {
    let scaled = ((*x + 134217728.0) * 16.0) as u64;
    mix_acc(acc, scaled)
}

fn less_rec24(x: &Rec24, y: &Rec24) -> bool {
    if x.key != y.key { return x.key < y.key; }
    if x.a != y.a { return x.a < y.a; }
    x.b < y.b
}
fn fold_rec24(acc: u64, x: &Rec24) -> u64 {
    let bu = (x.b * 8.0) as u64;
    let h = x.key ^ (x.a as u64) ^ (bu << 17);
    mix_acc(acc, h)
}

fn less_rec64(x: &Rec64, y: &Rec64) -> bool {
    if x.key != y.key { return x.key < y.key; }
    for k in 0..7 {
        if x.payload[k] != y.payload[k] { return x.payload[k] < y.payload[k]; }
    }
    false
}
fn fold_rec64(acc: u64, x: &Rec64) -> u64 {
    let h = x.key ^ x.payload[0] ^ x.payload[3] ^ x.payload[6];
    mix_acc(acc, h)
}

#[inline(never)]
fn run_i32(n: usize, heap_k: usize, seed: u64) -> u64 {
    let mut vec = gvec_init::<i32>(64);
    let mut heap = gheap_init::<i32>(heap_k);

    let mut rng = seed;
    for _ in 0..n {
        let r = splitmix64(&mut rng);
        let val = ((r & 0xFFFFFFFF) as i64 - 0x80000000) as i32;
        gvec_push(&mut vec, val);
        if heap.data.len() < heap_k {
            gheap_push(&mut heap, val, &less_i32);
        } else if less_i32(&heap.data[0], &val) {
            gheap_replace_top(&mut heap, val, &less_i32);
        }
    }

    let mut digest: u64 = 0x123456789ABCDEF0;
    while !heap.data.is_empty() {
        let top = gheap_pop(&mut heap, &less_i32);
        digest = fold_i32(digest, &top);
    }
    gsort(&mut vec.data, &less_i32);
    gfold(&vec.data, digest, &fold_i32)
}

#[inline(never)]
fn run_f64(n: usize, heap_k: usize, seed: u64) -> u64 {
    let mut vec = gvec_init::<f64>(64);
    let mut heap = gheap_init::<f64>(heap_k);

    let mut rng = seed;
    for _ in 0..n {
        let r = splitmix64(&mut rng);
        let val = ((r & 0xFFFFFFFF) as f64) * 0.0625 - 134217728.0;
        gvec_push(&mut vec, val);
        if heap.data.len() < heap_k {
            gheap_push(&mut heap, val, &less_f64);
        } else if less_f64(&heap.data[0], &val) {
            gheap_replace_top(&mut heap, val, &less_f64);
        }
    }

    let mut digest: u64 = 0x123456789ABCDEF0;
    while !heap.data.is_empty() {
        let top = gheap_pop(&mut heap, &less_f64);
        digest = fold_f64(digest, &top);
    }
    gsort(&mut vec.data, &less_f64);
    gfold(&vec.data, digest, &fold_f64)
}

#[inline(never)]
fn run_rec24(n: usize, heap_k: usize, seed: u64) -> u64 {
    let mut vec = gvec_init::<Rec24>(64);
    let mut heap = gheap_init::<Rec24>(heap_k);

    let mut rng = seed;
    for _ in 0..n {
        let r1 = splitmix64(&mut rng);
        let r2 = splitmix64(&mut rng);
        let val = Rec24 {
            key: r1,
            a: (r2 & 0xFFFFFFFF) as i64 - 0x80000000,
            b: (((r2 >> 32) & 0xFFFFFF) as f64) * 0.125,
        };
        gvec_push(&mut vec, val);
        if heap.data.len() < heap_k {
            gheap_push(&mut heap, val, &less_rec24);
        } else if less_rec24(&heap.data[0], &val) {
            gheap_replace_top(&mut heap, val, &less_rec24);
        }
    }

    let mut digest: u64 = 0x123456789ABCDEF0;
    while !heap.data.is_empty() {
        let top = gheap_pop(&mut heap, &less_rec24);
        digest = fold_rec24(digest, &top);
    }
    gsort(&mut vec.data, &less_rec24);
    gfold(&vec.data, digest, &fold_rec24)
}

#[inline(never)]
fn run_rec64(n: usize, heap_k: usize, seed: u64) -> u64 {
    let mut vec = gvec_init::<Rec64>(64);
    let mut heap = gheap_init::<Rec64>(heap_k);

    let mut rng = seed;
    for _ in 0..n {
        let r1 = splitmix64(&mut rng);
        let r2 = splitmix64(&mut rng);
        let mut payload = [0u64; 7];
        payload[0] = r2;
        for k in 1..7 {
            payload[k] = r2 ^ ((k as u64).wrapping_mul(0x517CC1B727220A95));
        }
        let val = Rec64 { key: r1, payload };
        gvec_push(&mut vec, val);
        if heap.data.len() < heap_k {
            gheap_push(&mut heap, val, &less_rec64);
        } else if less_rec64(&heap.data[0], &val) {
            gheap_replace_top(&mut heap, val, &less_rec64);
        }
    }

    let mut digest: u64 = 0x123456789ABCDEF0;
    while !heap.data.is_empty() {
        let top = gheap_pop(&mut heap, &less_rec64);
        digest = fold_rec64(digest, &top);
    }
    gsort(&mut vec.data, &less_rec64);
    gfold(&vec.data, digest, &fold_rec64)
}

fn main() {
    let n: usize = 131072;
    let heap_k: usize = 1024;
    let rounds: u64 = 2;

    let t0 = Instant::now();
    let mut final_hash: u64 = 0xCAFEBABE12345678;
    for r in 0..rounds {
        let salt = r.wrapping_mul(0xBF58476D1CE4E5B9);
        let d1 = run_i32(n, heap_k, 0x1111111111111111 ^ salt);
        let d2 = run_f64(n, heap_k, 0x2222222222222222 ^ salt);
        let d3 = run_rec24(n, heap_k, 0x3333333333333333 ^ salt);
        let d4 = run_rec64(n, heap_k, 0x4444444444444444 ^ salt);
        final_hash = mix_acc(final_hash, d1);
        final_hash = mix_acc(final_hash, d2);
        final_hash = mix_acc(final_hash, d3);
        final_hash = mix_acc(final_hash, d4);
    }
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let chk = (final_hash & 0x7FFFFFFFFFFFFFFF) as i64;
    println!("time_ms={:.3} checksum={}", dt_ms, chk);
}
