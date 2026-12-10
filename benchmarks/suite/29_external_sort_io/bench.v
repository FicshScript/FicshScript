// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import os
import time

#include <fcntl.h>
#include <unistd.h>

fn C.open(path &char, flags int, mode int) int
fn C.read(fd int, buf voidptr, count usize) isize
fn C.write(fd int, buf voidptr, count usize) isize
fn C.close(fd int) int

const k_runs = 16
const run_recs = 131072
const total_recs = 2097152
const write_chunk_recs = 4096
const read_buf_recs = 2048
const rec_bytes = 16

struct Rec {
mut:
	key u64
	val u64
}

struct HeapItem {
mut:
	key     u64
	val     u64
	run_idx int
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

@[inline]
fn rec_lt(a Rec, b Rec) bool {
	return a.key < b.key || (a.key == b.key && a.val < b.val)
}

@[inline]
fn heap_lt(a HeapItem, b HeapItem) bool {
	return a.key < b.key || (a.key == b.key && a.val < b.val)
}

fn sort_recs(mut arr []Rec, lo int, hi int) {
	mut l := lo
	mut r := hi
	for l < r {
		pivot := arr[(l + r) >> 1]
		mut i := l
		mut j := r
		for i <= j {
			for rec_lt(arr[i], pivot) {
				i++
			}
			for rec_lt(pivot, arr[j]) {
				j--
			}
			if i <= j {
				tmp := arr[i]
				arr[i] = arr[j]
				arr[j] = tmp
				i++
				j--
			}
		}
		if (j - l) < (r - i) {
			if l < j {
				sort_recs(mut arr, l, j)
			}
			l = i
		} else {
			if i < r {
				sort_recs(mut arr, i, r)
			}
			r = j
		}
	}
}

fn sift_down(mut heap []HeapItem, n int, idx int) {
	mut i := idx
	item := heap[i]
	for {
		left := (i << 1) + 1
		if left >= n {
			break
		}
		mut best := left
		right := left + 1
		if right < n && heap_lt(heap[right], heap[left]) {
			best = right
		}
		if !heap_lt(heap[best], item) {
			break
		}
		heap[i] = heap[best]
		i = best
	}
	heap[i] = item
}

fn write_all_fd(fd int, buf voidptr, total_bytes int) bool {
	mut off := 0
	for off < total_bytes {
		n := unsafe { C.write(fd, voidptr(&u8(buf) + off), usize(total_bytes - off)) }
		if n <= 0 {
			return false
		}
		off += int(n)
	}
	return true
}

fn read_full_chunk(fd int, buf voidptr, cap_bytes int) int {
	mut off := 0
	for off < cap_bytes {
		n := unsafe { C.read(fd, voidptr(&u8(buf) + off), usize(cap_bytes - off)) }
		if n < 0 {
			return -1
		}
		if n == 0 {
			break
		}
		off += int(n)
	}
	return off
}

fn run_path(r int) string {
	return '/tmp/fsbench_extsort_r${r:02d}.bin'
}

fn main() {
	mut run_buf := []Rec{len: run_recs}
	mut read_bufs := []Rec{len: k_runs * read_buf_recs}
	mut out_buf := []Rec{len: write_chunk_recs}

	out_path := '/tmp/fsbench_extsort_out.bin'
	mut rng := u64(0x123456789ABCDEF0)

	sw := time.new_stopwatch()

	// Phase 1: generate, sort, and write 16 runs in 64 KB chunks
	for r in 0 .. k_runs {
		for i in 0 .. run_recs {
			run_buf[i].key = splitmix64(mut &rng)
			run_buf[i].val = splitmix64(mut &rng)
		}
		sort_recs(mut run_buf, 0, run_recs - 1)
		p := run_path(r)
		fd := C.open(&char(p.str), C.O_WRONLY | C.O_CREAT | C.O_TRUNC, 420)
		if fd < 0 {
			exit(2)
		}
		mut off := 0
		for off < run_recs {
			ok := unsafe { write_all_fd(fd, voidptr(&Rec(run_buf.data) + off), write_chunk_recs * rec_bytes) }
			if !ok {
				C.close(fd)
				exit(3)
			}
			off += write_chunk_recs
		}
		C.close(fd)
	}

	// Phase 2: 16-way binary min-heap merge with 32 KB read buffers and 64 KB write chunks
	mut fds := []int{len: k_runs, init: -1}
	mut rpos := []int{len: k_runs}
	mut rlen := []int{len: k_runs}
	mut heap := []HeapItem{len: k_runs}
	mut heap_sz := 0

	for r in 0 .. k_runs {
		p := run_path(r)
		fd := C.open(&char(p.str), C.O_RDONLY, 0)
		if fd < 0 {
			for k in 0 .. r {
				C.close(fds[k])
			}
			exit(4)
		}
		fds[r] = fd
		got_bytes := unsafe {
			read_full_chunk(fd, voidptr(&Rec(read_bufs.data) + r * read_buf_recs), read_buf_recs * rec_bytes)
		}
		if got_bytes < 0 {
			for k in 0 .. (r + 1) {
				C.close(fds[k])
			}
			exit(5)
		}
		rlen[r] = got_bytes / rec_bytes
		if rlen[r] > 0 {
			first := read_bufs[r * read_buf_recs]
			heap[heap_sz] = HeapItem{
				key: first.key
				val: first.val
				run_idx: r
			}
			heap_sz++
		}
	}
	for hi := (heap_sz >> 1) - 1; hi >= 0; hi-- {
		sift_down(mut heap, heap_sz, hi)
	}

	out_fd := C.open(&char(out_path.str), C.O_WRONLY | C.O_CREAT | C.O_TRUNC, 420)
	if out_fd < 0 {
		for r in 0 .. k_runs {
			C.close(fds[r])
		}
		exit(6)
	}

	mut out_len := 0
	mut merged_cnt := 0
	mut prev_key := u64(0)
	mut has_prev := false
	mut chk := u64(0)

	for heap_sz > 0 {
		top := heap[0]
		if has_prev && top.key < prev_key {
			C.close(out_fd)
			for r in 0 .. k_runs {
				C.close(fds[r])
			}
			exit(7)
		}
		prev_key = top.key
		has_prev = true
		chk = chk * u64(31) + (top.key ^ top.val)

		out_buf[out_len] = Rec{
			key: top.key
			val: top.val
		}
		out_len++
		merged_cnt++

		if out_len == write_chunk_recs {
			ok := write_all_fd(out_fd, out_buf.data, write_chunk_recs * rec_bytes)
			if !ok {
				C.close(out_fd)
				for r in 0 .. k_runs {
					C.close(fds[r])
				}
				exit(8)
			}
			out_len = 0
		}

		r := top.run_idx
		rpos[r]++
		if rpos[r] == rlen[r] {
			got_bytes := unsafe {
				read_full_chunk(fds[r], voidptr(&Rec(read_bufs.data) + r * read_buf_recs), read_buf_recs * rec_bytes)
			}
			if got_bytes < 0 {
				C.close(out_fd)
				for k in 0 .. k_runs {
					C.close(fds[k])
				}
				exit(9)
			}
			rlen[r] = got_bytes / rec_bytes
			rpos[r] = 0
		}
		if rpos[r] < rlen[r] {
			nxt := read_bufs[r * read_buf_recs + rpos[r]]
			heap[0] = HeapItem{
				key: nxt.key
				val: nxt.val
				run_idx: r
			}
			sift_down(mut heap, heap_sz, 0)
		} else {
			heap_sz--
			if heap_sz > 0 {
				heap[0] = heap[heap_sz]
				sift_down(mut heap, heap_sz, 0)
			}
		}
	}

	if out_len > 0 {
		ok := write_all_fd(out_fd, out_buf.data, out_len * rec_bytes)
		if !ok {
			C.close(out_fd)
			for r in 0 .. k_runs {
				C.close(fds[r])
			}
			exit(10)
		}
	}

	C.close(out_fd)
	for r in 0 .. k_runs {
		C.close(fds[r])
	}

	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	for r in 0 .. k_runs {
		os.rm(run_path(r)) or {}
	}
	os.rm(out_path) or {}

	if merged_cnt != total_recs {
		exit(11)
	}

	chk_i := i64(chk & u64(0x7FFFFFFFFFFFFFFF))
	println('time_ms=${ms:.3f} checksum=${chk_i}')
}
