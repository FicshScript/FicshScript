// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

@[noinline]
fn run_realloc_churn(iters i64) u64 {
	mut ring := [][]u8{len: 32}
	mut pinned := [][]u8{len: 16}

	for i in 0 .. 16 {
		psz := 8192 + i * 4096
		mut pp := []u8{len: psz, init: u8(i & 255)}
		pp[psz / 2] = u8((i * 7 + 3) & 255)
		pp[psz - 1] = u8((i * 13 + 5) & 255)
		pinned[i] = pp
	}

	mut state := u64(0x9E3779B97F4A7C15)
	mut acc := u64(0)

	for iter in 0 .. iters {
		state = state * u64(6364136223846793005) + u64(1442695040888963407)
		slot := int((state >> 32) & u64(31))
		if ring[slot].len > 0 {
			old := ring[slot]
			osz := old.len
			acc += u64(old[0]) + (u64(old[osz / 2]) << 8) + (u64(old[osz - 1]) << 16)
			ring[slot] = []u8{}
		}

		mut sz := 2048 + int((state >> 20) & u64(3)) * 2048
		ring[slot] = []u8{len: sz, init: u8(iter & 255)}
		ring[slot][sz / 2] = u8((iter * 5 + 1) & 255)
		ring[slot][sz - 1] = u8((iter * 11 + 7) & 255)

		steps := i64(2 + ((state >> 40) & u64(3)))
		for s in 0 .. steps {
			new_sz := sz * 2
			unsafe { ring[slot].grow_len(sz) }
			acc += u64(ring[slot][0]) ^ u64(ring[slot][sz - 1])
			fv := u8((iter + s * 17) & 255)
			unsafe { C.memset(&ring[slot][sz], int(fv), usize(new_sz - sz)) }
			sz = new_sz
		}

		if (iter & 3) == 0 && sz >= 16384 {
			shrink_sz := sz / 2
			ring[slot].trim(shrink_sz)
			sz = shrink_sz
			acc += u64(ring[slot][0]) + u64(ring[slot][sz - 1])
		}
	}

	for i in 0 .. 32 {
		if ring[i].len > 0 {
			osz := ring[i].len
			acc += u64(ring[i][0]) + u64(ring[i][osz - 1])
		}
	}
	for i in 0 .. 16 {
		psz := pinned[i].len
		acc += u64(pinned[i][0]) + u64(pinned[i][psz / 2]) + u64(pinned[i][psz - 1])
	}
	return acc
}

fn main() {
	iters := i64(4000)
	sw := time.new_stopwatch()
	digest := run_realloc_churn(iters)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	chk := i64(digest & u64(0x7FFFFFFFFFFFFFFF))
	println('time_ms=${ms:.3f} checksum=${chk}')
}
