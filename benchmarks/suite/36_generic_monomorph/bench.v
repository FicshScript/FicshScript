// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

struct Rec24 {
	key u64
	a   i64
	b   f64
}

struct Rec64 {
	key     u64
	payload [7]u64
}

struct GenVec[T] {
mut:
	data []T
}

struct GenHeap[T] {
mut:
	data []T
}

fn splitmix64(mut state []u64) u64 {
	state[0] += u64(0x9E3779B97F4A7C15)
	mut z := state[0]
	z = (z ^ (z >> 30)) * u64(0xBF58476D1CE4E5B9)
	z = (z ^ (z >> 27)) * u64(0x94D049BB133111EB)
	return z ^ (z >> 31)
}

@[inline]
fn mix_acc(acc u64, v u64) u64 {
	return ((acc ^ v) * u64(0x9E3779B97F4A7C15)) ^ (acc >> 29)
}

fn gvec_init[T](cap_hint int) GenVec[T] {
	c := if cap_hint < 4 { 4 } else { cap_hint }
	return GenVec[T]{
		data: []T{cap: c}
	}
}

fn gvec_push[T](mut v GenVec[T], item T) {
	v.data << item
}

fn gheap_init[T](cap_hint int) GenHeap[T] {
	c := if cap_hint < 4 { 4 } else { cap_hint }
	return GenHeap[T]{
		data: []T{cap: c}
	}
}

fn gheap_sift_down[T](mut data []T, n int, start int, less fn (T, T) bool) {
	mut idx := start
	for {
		left := 2 * idx + 1
		if left >= n {
			break
		}
		mut smallest := left
		right := left + 1
		if right < n && less(data[right], data[left]) {
			smallest = right
		}
		if !less(data[smallest], data[idx]) {
			break
		}
		tmp := data[idx]
		data[idx] = data[smallest]
		data[smallest] = tmp
		idx = smallest
	}
}

fn gheap_push[T](mut h GenHeap[T], item T, less fn (T, T) bool) {
	mut idx := h.data.len
	h.data << item
	for idx > 0 {
		parent := (idx - 1) >> 1
		if !less(h.data[idx], h.data[parent]) {
			break
		}
		tmp := h.data[idx]
		h.data[idx] = h.data[parent]
		h.data[parent] = tmp
		idx = parent
	}
}

fn gheap_pop[T](mut h GenHeap[T], less fn (T, T) bool) T {
	top := h.data[0]
	n := h.data.len - 1
	if n > 0 {
		h.data[0] = h.data[n]
		h.data.trim(n)
		gheap_sift_down[T](mut h.data, n, 0, less)
	} else {
		h.data.trim(0)
	}
	return top
}

fn gheap_replace_top[T](mut h GenHeap[T], item T, less fn (T, T) bool) {
	h.data[0] = item
	gheap_sift_down[T](mut h.data, h.data.len, 0, less)
}

fn g_insertion_sort[T](mut data []T, lo int, hi int, less fn (T, T) bool) {
	for i := lo + 1; i <= hi; i++ {
		key := data[i]
		mut j := i - 1
		for j >= lo && less(key, data[j]) {
			data[j + 1] = data[j]
			j--
		}
		data[j + 1] = key
	}
}

fn g_sift_down_max[T](mut data []T, base int, root int, count int, less fn (T, T) bool) {
	mut r := root
	for {
		left := 2 * r + 1
		if left >= count {
			break
		}
		mut best := left
		right := left + 1
		if right < count && less(data[base + left], data[base + right]) {
			best = right
		}
		if !less(data[base + r], data[base + best]) {
			break
		}
		tmp := data[base + r]
		data[base + r] = data[base + best]
		data[base + best] = tmp
		r = best
	}
}

fn g_heapsort[T](mut data []T, lo int, hi int, less fn (T, T) bool) {
	count := hi - lo + 1
	for i := (count / 2) - 1; i >= 0; i-- {
		g_sift_down_max[T](mut data, lo, i, count, less)
	}
	for end := count - 1; end > 0; end-- {
		tmp := data[lo]
		data[lo] = data[lo + end]
		data[lo + end] = tmp
		g_sift_down_max[T](mut data, lo, 0, end, less)
	}
}

fn g_introsort_loop[T](mut data []T, lo_in int, hi_in int, depth_in int, less fn (T, T) bool) {
	mut lo := lo_in
	mut hi := hi_in
	mut depth := depth_in
	for hi - lo + 1 > 16 {
		if depth == 0 {
			g_heapsort[T](mut data, lo, hi, less)
			return
		}
		depth--
		mid := lo + ((hi - lo) >> 1)
		if less(data[mid], data[lo]) {
			t := data[mid]; data[mid] = data[lo]; data[lo] = t
		}
		if less(data[hi], data[lo]) {
			t := data[hi]; data[hi] = data[lo]; data[lo] = t
		}
		if less(data[hi], data[mid]) {
			t := data[hi]; data[hi] = data[mid]; data[mid] = t
		}
		pivot := data[mid]
		mut i := lo
		mut j := hi
		for i <= j {
			for less(data[i], pivot) {
				i++
			}
			for less(pivot, data[j]) {
				j--
			}
			if i <= j {
				t := data[i]; data[i] = data[j]; data[j] = t
				i++
				j--
			}
		}
		if (j - lo) < (hi - i) {
			if lo < j {
				g_introsort_loop[T](mut data, lo, j, depth, less)
			}
			lo = i
		} else {
			if i < hi {
				g_introsort_loop[T](mut data, i, hi, depth, less)
			}
			hi = j
		}
	}
	if lo < hi {
		g_insertion_sort[T](mut data, lo, hi, less)
	}
}

fn gsort[T](mut data []T, less fn (T, T) bool) {
	n_len := data.len
	if n_len <= 1 {
		return
	}
	mut depth := 0
	mut n := n_len
	for n > 1 {
		depth += 2
		n >>= 1
	}
	g_introsort_loop[T](mut data, 0, n_len - 1, depth, less)
}

fn gfold[T](data []T, init u64, fold_fn fn (u64, T) u64) u64 {
	mut acc := init
	for i in 0 .. data.len {
		acc = fold_fn(acc, data[i])
	}
	return acc
}

fn less_i32(a i32, b i32) bool { return a < b }
fn fold_i32(acc u64, x i32) u64 { return mix_acc(acc, u64(i64(x))) }

fn less_f64(a f64, b f64) bool { return a < b }
fn fold_f64(acc u64, x f64) u64 {
	scaled := u64((x + 134217728.0) * 16.0)
	return mix_acc(acc, scaled)
}

fn less_rec24(x Rec24, y Rec24) bool {
	if x.key != y.key {
		return x.key < y.key
	}
	if x.a != y.a {
		return x.a < y.a
	}
	return x.b < y.b
}
fn fold_rec24(acc u64, x Rec24) u64 {
	bu := u64(x.b * 8.0)
	h := x.key ^ u64(x.a) ^ (bu << 17)
	return mix_acc(acc, h)
}

fn less_rec64(x Rec64, y Rec64) bool {
	if x.key != y.key {
		return x.key < y.key
	}
	for k in 0 .. 7 {
		if x.payload[k] != y.payload[k] {
			return x.payload[k] < y.payload[k]
		}
	}
	return false
}
fn fold_rec64(acc u64, x Rec64) u64 {
	h := x.key ^ x.payload[0] ^ x.payload[3] ^ x.payload[6]
	return mix_acc(acc, h)
}

@[noinline]
fn run_i32(n int, heap_k int, seed u64) u64 {
	mut vec := gvec_init[i32](64)
	mut heap := gheap_init[i32](heap_k)

	mut rng := [seed]
	for _ in 0 .. n {
		r := splitmix64(mut rng)
		val := i32(i64(r & u64(0xFFFFFFFF)) - i64(0x80000000))
		gvec_push[i32](mut vec, val)
		if heap.data.len < heap_k {
			gheap_push[i32](mut heap, val, less_i32)
		} else if less_i32(heap.data[0], val) {
			gheap_replace_top[i32](mut heap, val, less_i32)
		}
	}

	mut digest := u64(0x123456789ABCDEF0)
	for heap.data.len > 0 {
		top := gheap_pop[i32](mut heap, less_i32)
		digest = fold_i32(digest, top)
	}
	gsort[i32](mut vec.data, less_i32)
	return gfold[i32](vec.data, digest, fold_i32)
}

@[noinline]
fn run_f64(n int, heap_k int, seed u64) u64 {
	mut vec := gvec_init[f64](64)
	mut heap := gheap_init[f64](heap_k)

	mut rng := [seed]
	for _ in 0 .. n {
		r := splitmix64(mut rng)
		val := f64(r & u64(0xFFFFFFFF)) * 0.0625 - 134217728.0
		gvec_push[f64](mut vec, val)
		if heap.data.len < heap_k {
			gheap_push[f64](mut heap, val, less_f64)
		} else if less_f64(heap.data[0], val) {
			gheap_replace_top[f64](mut heap, val, less_f64)
		}
	}

	mut digest := u64(0x123456789ABCDEF0)
	for heap.data.len > 0 {
		top := gheap_pop[f64](mut heap, less_f64)
		digest = fold_f64(digest, top)
	}
	gsort[f64](mut vec.data, less_f64)
	return gfold[f64](vec.data, digest, fold_f64)
}

@[noinline]
fn run_rec24(n int, heap_k int, seed u64) u64 {
	mut vec := gvec_init[Rec24](64)
	mut heap := gheap_init[Rec24](heap_k)

	mut rng := [seed]
	for _ in 0 .. n {
		r1 := splitmix64(mut rng)
		r2 := splitmix64(mut rng)
		val := Rec24{
			key: r1
			a: i64(r2 & u64(0xFFFFFFFF)) - i64(0x80000000)
			b: f64((r2 >> 32) & u64(0xFFFFFF)) * 0.125
		}
		gvec_push[Rec24](mut vec, val)
		if heap.data.len < heap_k {
			gheap_push[Rec24](mut heap, val, less_rec24)
		} else if less_rec24(heap.data[0], val) {
			gheap_replace_top[Rec24](mut heap, val, less_rec24)
		}
	}

	mut digest := u64(0x123456789ABCDEF0)
	for heap.data.len > 0 {
		top := gheap_pop[Rec24](mut heap, less_rec24)
		digest = fold_rec24(digest, top)
	}
	gsort[Rec24](mut vec.data, less_rec24)
	return gfold[Rec24](vec.data, digest, fold_rec24)
}

@[noinline]
fn run_rec64(n int, heap_k int, seed u64) u64 {
	mut vec := gvec_init[Rec64](64)
	mut heap := gheap_init[Rec64](heap_k)

	mut rng := [seed]
	for _ in 0 .. n {
		r1 := splitmix64(mut rng)
		r2 := splitmix64(mut rng)
		mut payload := [7]u64{}
		payload[0] = r2
		for k in 1 .. 7 {
			payload[k] = r2 ^ (u64(k) * u64(0x517CC1B727220A95))
		}
		val := Rec64{
			key: r1
			payload: payload
		}
		gvec_push[Rec64](mut vec, val)
		if heap.data.len < heap_k {
			gheap_push[Rec64](mut heap, val, less_rec64)
		} else if less_rec64(heap.data[0], val) {
			gheap_replace_top[Rec64](mut heap, val, less_rec64)
		}
	}

	mut digest := u64(0x123456789ABCDEF0)
	for heap.data.len > 0 {
		top := gheap_pop[Rec64](mut heap, less_rec64)
		digest = fold_rec64(digest, top)
	}
	gsort[Rec64](mut vec.data, less_rec64)
	return gfold[Rec64](vec.data, digest, fold_rec64)
}

fn main() {
	n := 131072
	heap_k := 1024
	rounds := 2

	sw := time.new_stopwatch()
	mut final_hash := u64(0xCAFEBABE12345678)
	for r in 0 .. rounds {
		salt := u64(r) * u64(0xBF58476D1CE4E5B9)
		d1 := run_i32(n, heap_k, u64(0x1111111111111111) ^ salt)
		d2 := run_f64(n, heap_k, u64(0x2222222222222222) ^ salt)
		d3 := run_rec24(n, heap_k, u64(0x3333333333333333) ^ salt)
		d4 := run_rec64(n, heap_k, u64(0x4444444444444444) ^ salt)
		final_hash = mix_acc(final_hash, d1)
		final_hash = mix_acc(final_hash, d2)
		final_hash = mix_acc(final_hash, d3)
		final_hash = mix_acc(final_hash, d4)
	}
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	chk := i64(final_hash & u64(0x7FFFFFFFFFFFFFFF))
	println('time_ms=${ms:.3f} checksum=${chk}')
}
