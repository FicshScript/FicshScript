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

type Rec24 struct {
	key uint64
	a   int64
	b   float64
}

type Rec64 struct {
	key     uint64
	payload [7]uint64
}

type GenVec[T any] struct {
	data []T
}

type GenHeap[T any] struct {
	data []T
}

func splitmix64(state *uint64) uint64 {
	*state += 0x9E3779B97F4A7C15
	z := *state
	z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9
	z = (z ^ (z >> 27)) * 0x94D049BB133111EB
	return z ^ (z >> 31)
}

func mixAcc(acc, v uint64) uint64 {
	return ((acc ^ v) * 0x9E3779B97F4A7C15) ^ (acc >> 29)
}

func gvecInit[T any](capHint int) GenVec[T] {
	if capHint < 4 {
		capHint = 4
	}
	return GenVec[T]{data: make([]T, 0, capHint)}
}

func gvecPush[T any](v *GenVec[T], item T) {
	v.data = append(v.data, item)
}

func gheapInit[T any](capHint int) GenHeap[T] {
	if capHint < 4 {
		capHint = 4
	}
	return GenHeap[T]{data: make([]T, 0, capHint)}
}

func gheapSiftDown[T any](data []T, n int, start int, less func(*T, *T) bool) {
	idx := start
	for {
		left := 2*idx + 1
		if left >= n {
			break
		}
		smallest := left
		right := left + 1
		if right < n && less(&data[right], &data[left]) {
			smallest = right
		}
		if !less(&data[smallest], &data[idx]) {
			break
		}
		data[idx], data[smallest] = data[smallest], data[idx]
		idx = smallest
	}
}

func gheapPush[T any](h *GenHeap[T], item T, less func(*T, *T) bool) {
	idx := len(h.data)
	h.data = append(h.data, item)
	for idx > 0 {
		parent := (idx - 1) >> 1
		if !less(&h.data[idx], &h.data[parent]) {
			break
		}
		h.data[idx], h.data[parent] = h.data[parent], h.data[idx]
		idx = parent
	}
}

func gheapPop[T any](h *GenHeap[T], less func(*T, *T) bool) T {
	top := h.data[0]
	n := len(h.data) - 1
	if n > 0 {
		h.data[0] = h.data[n]
		h.data = h.data[:n]
		gheapSiftDown(h.data, n, 0, less)
	} else {
		h.data = h.data[:0]
	}
	return top
}

func gheapReplaceTop[T any](h *GenHeap[T], item T, less func(*T, *T) bool) {
	h.data[0] = item
	gheapSiftDown(h.data, len(h.data), 0, less)
}

func gInsertionSort[T any](data []T, lo, hi int, less func(*T, *T) bool) {
	for i := lo + 1; i <= hi; i++ {
		key := data[i]
		j := i - 1
		for j >= lo && less(&key, &data[j]) {
			data[j+1] = data[j]
			j--
		}
		data[j+1] = key
	}
}

func gSiftDownMax[T any](data []T, base, root, count int, less func(*T, *T) bool) {
	r := root
	for {
		left := 2*r + 1
		if left >= count {
			break
		}
		best := left
		right := left + 1
		if right < count && less(&data[base+left], &data[base+right]) {
			best = right
		}
		if !less(&data[base+r], &data[base+best]) {
			break
		}
		data[base+r], data[base+best] = data[base+best], data[base+r]
		r = best
	}
}

func gHeapsort[T any](data []T, lo, hi int, less func(*T, *T) bool) {
	count := hi - lo + 1
	for i := (count / 2) - 1; i >= 0; i-- {
		gSiftDownMax(data, lo, i, count, less)
	}
	for end := count - 1; end > 0; end-- {
		data[lo], data[lo+end] = data[lo+end], data[lo]
		gSiftDownMax(data, lo, 0, end, less)
	}
}

func gIntrosortLoop[T any](data []T, lo, hi, depth int, less func(*T, *T) bool) {
	for hi-lo+1 > 16 {
		if depth == 0 {
			gHeapsort(data, lo, hi, less)
			return
		}
		depth--
		mid := lo + ((hi - lo) >> 1)
		if less(&data[mid], &data[lo]) {
			data[mid], data[lo] = data[lo], data[mid]
		}
		if less(&data[hi], &data[lo]) {
			data[hi], data[lo] = data[lo], data[hi]
		}
		if less(&data[hi], &data[mid]) {
			data[hi], data[mid] = data[mid], data[hi]
		}
		pivot := data[mid]
		i := lo
		j := hi
		for i <= j {
			for less(&data[i], &pivot) {
				i++
			}
			for less(&pivot, &data[j]) {
				j--
			}
			if i <= j {
				data[i], data[j] = data[j], data[i]
				i++
				j--
			}
		}
		if (j - lo) < (hi - i) {
			if lo < j {
				gIntrosortLoop(data, lo, j, depth, less)
			}
			lo = i
		} else {
			if i < hi {
				gIntrosortLoop(data, i, hi, depth, less)
			}
			hi = j
		}
	}
	if lo < hi {
		gInsertionSort(data, lo, hi, less)
	}
}

func gsort[T any](data []T, less func(*T, *T) bool) {
	nLen := len(data)
	if nLen <= 1 {
		return
	}
	depth := 0
	n := nLen
	for n > 1 {
		depth += 2
		n >>= 1
	}
	gIntrosortLoop(data, 0, nLen-1, depth, less)
}

func gfold[T any](data []T, init uint64, foldFn func(uint64, *T) uint64) uint64 {
	acc := init
	for i := 0; i < len(data); i++ {
		acc = foldFn(acc, &data[i])
	}
	return acc
}

func lessI32(a, b *int32) bool { return *a < *b }
func foldI32(acc uint64, x *int32) uint64 { return mixAcc(acc, uint64(int64(*x))) }

func lessF64(a, b *float64) bool { return *a < *b }
func foldF64(acc uint64, x *float64) uint64 {
	scaled := uint64((*x + 134217728.0) * 16.0)
	return mixAcc(acc, scaled)
}

func lessRec24(x, y *Rec24) bool {
	if x.key != y.key {
		return x.key < y.key
	}
	if x.a != y.a {
		return x.a < y.a
	}
	return x.b < y.b
}
func foldRec24(acc uint64, x *Rec24) uint64 {
	bu := uint64(x.b * 8.0)
	h := x.key ^ uint64(x.a) ^ (bu << 17)
	return mixAcc(acc, h)
}

func lessRec64(x, y *Rec64) bool {
	if x.key != y.key {
		return x.key < y.key
	}
	for k := 0; k < 7; k++ {
		if x.payload[k] != y.payload[k] {
			return x.payload[k] < y.payload[k]
		}
	}
	return false
}
func foldRec64(acc uint64, x *Rec64) uint64 {
	h := x.key ^ x.payload[0] ^ x.payload[3] ^ x.payload[6]
	return mixAcc(acc, h)
}

//go:noinline
func runI32(n, heapK int, seed uint64) uint64 {
	vec := gvecInit[int32](64)
	heap := gheapInit[int32](heapK)

	rng := seed
	for i := 0; i < n; i++ {
		r := splitmix64(&rng)
		val := int32(int64(r&0xFFFFFFFF) - 0x80000000)
		gvecPush(&vec, val)
		if len(heap.data) < heapK {
			gheapPush(&heap, val, lessI32)
		} else if lessI32(&heap.data[0], &val) {
			gheapReplaceTop(&heap, val, lessI32)
		}
	}

	var digest uint64 = 0x123456789ABCDEF0
	for len(heap.data) > 0 {
		top := gheapPop(&heap, lessI32)
		digest = foldI32(digest, &top)
	}
	gsort(vec.data, lessI32)
	return gfold(vec.data, digest, foldI32)
}

//go:noinline
func runF64(n, heapK int, seed uint64) uint64 {
	vec := gvecInit[float64](64)
	heap := gheapInit[float64](heapK)

	rng := seed
	for i := 0; i < n; i++ {
		r := splitmix64(&rng)
		val := float64(r&0xFFFFFFFF)*0.0625 - 134217728.0
		gvecPush(&vec, val)
		if len(heap.data) < heapK {
			gheapPush(&heap, val, lessF64)
		} else if lessF64(&heap.data[0], &val) {
			gheapReplaceTop(&heap, val, lessF64)
		}
	}

	var digest uint64 = 0x123456789ABCDEF0
	for len(heap.data) > 0 {
		top := gheapPop(&heap, lessF64)
		digest = foldF64(digest, &top)
	}
	gsort(vec.data, lessF64)
	return gfold(vec.data, digest, foldF64)
}

//go:noinline
func runRec24(n, heapK int, seed uint64) uint64 {
	vec := gvecInit[Rec24](64)
	heap := gheapInit[Rec24](heapK)

	rng := seed
	for i := 0; i < n; i++ {
		r1 := splitmix64(&rng)
		r2 := splitmix64(&rng)
		val := Rec24{
			key: r1,
			a:   int64(r2&0xFFFFFFFF) - 0x80000000,
			b:   float64((r2>>32)&0xFFFFFF) * 0.125,
		}
		gvecPush(&vec, val)
		if len(heap.data) < heapK {
			gheapPush(&heap, val, lessRec24)
		} else if lessRec24(&heap.data[0], &val) {
			gheapReplaceTop(&heap, val, lessRec24)
		}
	}

	var digest uint64 = 0x123456789ABCDEF0
	for len(heap.data) > 0 {
		top := gheapPop(&heap, lessRec24)
		digest = foldRec24(digest, &top)
	}
	gsort(vec.data, lessRec24)
	return gfold(vec.data, digest, foldRec24)
}

//go:noinline
func runRec64(n, heapK int, seed uint64) uint64 {
	vec := gvecInit[Rec64](64)
	heap := gheapInit[Rec64](heapK)

	rng := seed
	for i := 0; i < n; i++ {
		r1 := splitmix64(&rng)
		r2 := splitmix64(&rng)
		var val Rec64
		val.key = r1
		val.payload[0] = r2
		for k := 1; k < 7; k++ {
			val.payload[k] = r2 ^ (uint64(k) * 0x517CC1B727220A95)
		}
		gvecPush(&vec, val)
		if len(heap.data) < heapK {
			gheapPush(&heap, val, lessRec64)
		} else if lessRec64(&heap.data[0], &val) {
			gheapReplaceTop(&heap, val, lessRec64)
		}
	}

	var digest uint64 = 0x123456789ABCDEF0
	for len(heap.data) > 0 {
		top := gheapPop(&heap, lessRec64)
		digest = foldRec64(digest, &top)
	}
	gsort(vec.data, lessRec64)
	return gfold(vec.data, digest, foldRec64)
}

func main() {
	const n = 131072
	const heapK = 1024
	const rounds = 2

	t0 := time.Now()
	var finalHash uint64 = 0xCAFEBABE12345678
	for r := 0; r < rounds; r++ {
		salt := uint64(r) * 0xBF58476D1CE4E5B9
		d1 := runI32(n, heapK, 0x1111111111111111^salt)
		d2 := runF64(n, heapK, 0x2222222222222222^salt)
		d3 := runRec24(n, heapK, 0x3333333333333333^salt)
		d4 := runRec64(n, heapK, 0x4444444444444444^salt)
		finalHash = mixAcc(finalHash, d1)
		finalHash = mixAcc(finalHash, d2)
		finalHash = mixAcc(finalHash, d3)
		finalHash = mixAcc(finalHash, d4)
	}
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	chk := int64(finalHash & 0x7FFFFFFFFFFFFFFF)
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chk)
}
