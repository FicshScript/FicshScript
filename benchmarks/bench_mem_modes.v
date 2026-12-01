// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

@[noinline]
fn bench_heap_churn(cycles int) i64 {
	mut acc := i64(0)
	for i := 0; i < cycles; i++ {
		mut p := []i64{len: 16}
		p[0] = i64(i)
		p[7] = i64(i) * 3 + 1
		p[15] = p[0] + p[7]
		acc += p[15]
	}
	return acc
}

@[noinline]
fn bench_vec_and_scan(n int, reps int) i64 {
	mut v := []i64{cap: 16}
	for i := 0; i < n; i++ {
		v << i64((i * 7 + 3) & 1023)
	}
	mut sum := i64(0)
	for _ in 0 .. reps {
		for i := 0; i < n; i++ {
			sum += v[i]
		}
	}
	return sum
}

fn main() {
	sw0 := time.new_stopwatch()
	c1 := bench_heap_churn(20000)
	churn_ms := f64(sw0.elapsed().nanoseconds()) / 1e6
	sw1 := time.new_stopwatch()
	c2 := bench_vec_and_scan(4096, 1000)
	scan_ms := f64(sw1.elapsed().nanoseconds()) / 1e6
	total_ms := churn_ms + scan_ms
	println('churn_ms=${churn_ms:.3f} scan_ms=${scan_ms:.3f} total_ms=${total_ms:.3f} checksum=${c1 + c2}')
}
