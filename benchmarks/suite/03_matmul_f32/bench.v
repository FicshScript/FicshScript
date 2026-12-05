// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

@[noinline]
fn matmul_ikj(a []f32, b []f32, mut c []f32, n int) {
	for i := 0; i < n; i++ {
		c_off := i * n
		a_off := i * n
		for k := 0; k < n; k++ {
			aik := a[a_off + k]
			b_off := k * n
			for j := 0; j < n; j++ {
				c[c_off + j] += aik * b[b_off + j]
			}
		}
	}
}

fn main() {
	n := 512
	reps := 4
	cnt := n * n
	mut a := []f32{len: cnt}
	mut b := []f32{len: cnt}
	mut c := []f32{len: cnt}

	for i := 0; i < cnt; i++ {
		a[i] = f32((i * 17 + 3) & 31) * f32(0.03125)
		b[i] = f32((i * 13 + 7) & 31) * f32(0.03125)
	}

	sw := time.new_stopwatch()
	for _ in 0 .. reps {
		for i := 0; i < cnt; i++ {
			c[i] = 0.0
		}
		matmul_ikj(a, b, mut c, n)
	}
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	chk := f64(c[0]) + f64(c[cnt / 2]) + f64(c[cnt - 1])
	chk_i := i64(chk * 1000.0)
	println('time_ms=${ms:.3f} checksum=${chk_i}')
}
