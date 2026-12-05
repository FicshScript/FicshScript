// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

@[noinline]
fn run_bulk_round(a []u8, mut b []u8, mut c []u8, sz int, reps int) i64 {
	mut acc := i64(0)
	mask := sz - 1
	a_sl := a[..sz]
	mut b_sl := b[..sz]
	mut c_sl := c[..sz]
	for r := 0; r < reps; r++ {
		copy(mut b_sl, a_sl)
		unsafe {
			C.memset(c_sl.data, 0, usize(sz))
		}
		if a_sl == b_sl {
			acc += 1
		}
		if a_sl != c_sl {
			acc += 2
		}
		acc += i64(b_sl[(r * 7) & mask]) + i64(c_sl[r & mask])
	}
	return acc
}

@[noinline]
fn run_strlen_bench(mut s64 []u8, mut s4k []u8) i64 {
	mut acc := i64(0)
	for r := 0; r < 500000; r++ {
		s64[0] = u8(65 + (r & 15))
		acc += unsafe { i64(C.strlen(&char(s64.data))) }
	}
	for r := 0; r < 50000; r++ {
		s4k[0] = u8(65 + (r & 15))
		acc += unsafe { i64(C.strlen(&char(s4k.data))) }
	}
	return acc
}

fn main() {
	max_sz := 1048576
	mut a := []u8{len: max_sz}
	mut b := []u8{len: max_sz}
	mut c := []u8{len: max_sz}
	mut s64 := []u8{len: 64}
	mut s4k := []u8{len: 4096}

	for i in 0 .. max_sz {
		a[i] = u8(65 + ((i * 17 + 5) % 26))
	}
	for i in 0 .. 63 {
		s64[i] = u8(65 + (i % 26))
	}
	s64[63] = 0
	for i in 0 .. 4095 {
		s4k[i] = u8(65 + (i % 26))
	}
	s4k[4095] = 0

	sw := time.new_stopwatch()
	mut chk := i64(0)
	chk += run_bulk_round(a, mut b, mut c, 64, 200000)
	chk += run_bulk_round(a, mut b, mut c, 4096, 16000)
	chk += run_bulk_round(a, mut b, mut c, 65536, 1200)
	chk += run_bulk_round(a, mut b, mut c, 1048576, 100)
	chk += run_strlen_bench(mut s64, mut s4k)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	println('time_ms=${ms:.3f} checksum=${chk}')
}
