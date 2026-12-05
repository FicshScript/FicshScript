// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

fn compute_chunk(s int, e int, mut out []u64, rounds int) {
	for i := s; i < e; i++ {
		mut z := u64(i) * u64(0x9E3779B97F4A7C15) + u64(1)
		for _ in 0 .. rounds {
			z = (z ^ (z >> 30)) * u64(0xBF58476D1CE4E5B9)
			z = (z ^ (z >> 27)) * u64(0x94D049BB133111EB)
			z = z ^ (z >> 31)
		}
		out[i] = z
	}
}

@[noinline]
fn run_parallel(mut out []u64, n int, rounds int) {
	band := n / 8
	mut threads := []thread{cap: 8}
	for t in 0 .. 8 {
		s := t * band
		e := if t == 7 { n } else { s + band }
		threads << spawn compute_chunk(s, e, mut out, rounds)
	}
	threads.wait()
}

fn main() {
	n := 524288
	rounds := 200
	mut out := []u64{len: n}

	run_parallel(mut out, n, rounds)
	sw := time.new_stopwatch()
	for _ in 0 .. 3 {
		run_parallel(mut out, n, rounds)
	}
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	chk := i64((out[0] ^ out[n / 2] ^ out[n - 1]) & u64(0x7FFFFFFFFFFFFFFF))
	println('time_ms=${ms:.3f} checksum=${chk}')
}
