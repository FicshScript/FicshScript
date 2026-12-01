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
		ci := i * n
		for k := 0; k < n; k++ {
			aik := a[ci + k]
			bk := k * n
			for j := 0; j < n; j++ {
				c[ci + j] += aik * b[bk + j]
			}
		}
	}
}

fn main() {
	n := 512
	mut a := []f32{len: n * n}
	mut b := []f32{len: n * n}
	mut c := []f32{len: n * n}
	for i in 0 .. n * n {
		a[i] = f32((i * 17 + 3) & 31) * f32(0.03125)
		b[i] = f32((i * 13 + 7) & 31) * f32(0.03125)
		c[i] = 0.0
	}
	sw := time.new_stopwatch()
	matmul_ikj(a, b, mut c, n)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6
	chk := f64(c[0]) + f64(c[n * n / 2]) + f64(c[n * n - 1])
	println('time_ms=${ms:.3f} checksum=${chk:.3f}')
}
