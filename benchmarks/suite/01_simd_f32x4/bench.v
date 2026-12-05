// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

@[noinline]
fn run_simd_f32x4(mut buf_x []f32, buf_v []f32, n int, reps int) f64 {
	dt := f32(0.015625)
	for _ in 0 .. reps {
		for j := 0; j < n; j += 4 {
			buf_x[j] += buf_v[j] * dt
			buf_x[j + 1] += buf_v[j + 1] * dt
			buf_x[j + 2] += buf_v[j + 2] * dt
			buf_x[j + 3] += buf_v[j + 3] * dt
		}
	}
	mut sum := f64(0.0)
	for i in 0 .. n {
		sum += f64(buf_x[i])
	}
	return sum
}

fn main() {
	n := 4096
	reps := 100000
	mut bx := []f32{len: n}
	mut bv := []f32{len: n}
	for i in 0 .. n {
		bx[i] = f32(i & 255) * f32(0.25)
		bv[i] = f32(1.25)
	}
	sw := time.new_stopwatch()
	chk := run_simd_f32x4(mut bx, bv, n, reps)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6
	chk_i := i64(chk * 100.0)
	println('time_ms=${ms:.3f} checksum=${chk_i}')
}
