// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import math
import time

fn splitmix64(mut state []u64) u64 {
	state[0] += u64(0x9E3779B97F4A7C15)
	mut z := state[0]
	z = (z ^ (z >> 30)) * u64(0xBF58476D1CE4E5B9)
	z = (z ^ (z >> 27)) * u64(0x94D049BB133111EB)
	return z ^ (z >> 31)
}

@[noinline]
fn cholesky_solve(a []f64, mut l []f64, b []f64, mut y []f64, mut x []f64, n int) {
	for idx := 0; idx < n * n; idx++ {
		l[idx] = a[idx]
	}

	for i := 0; i < n; i++ {
		row_i := i * n
		for j := 0; j < i; j++ {
			row_j := j * n
			mut sum := f64(0.0)
			for k := 0; k < j; k++ {
				sum += l[row_i + k] * l[row_j + k]
			}
			l[row_i + j] = (l[row_i + j] - sum) / l[row_j + j]
		}
		mut dsum := f64(0.0)
		for k := 0; k < i; k++ {
			v := l[row_i + k]
			dsum += v * v
		}
		l[row_i + i] = math.sqrt(l[row_i + i] - dsum)
	}

	for i := 0; i < n; i++ {
		row_i := i * n
		mut sum := b[i]
		for j := 0; j < i; j++ {
			sum -= l[row_i + j] * y[j]
		}
		y[i] = sum / l[row_i + i]
	}

	for i := n - 1; i >= 0; i-- {
		mut sum := y[i]
		for j := i + 1; j < n; j++ {
			sum -= l[j * n + i] * x[j]
		}
		x[i] = sum / l[i * n + i]
	}
}

fn main() {
	n := 1024
	iters := 2

	mut a := []f64{len: n * n}
	mut l := []f64{len: n * n}
	mut b := []f64{len: n}
	mut y := []f64{len: n}
	mut x := []f64{len: n}

	for i := 0; i < n; i++ {
		for j := 0; j < n; j++ {
			min_ij := if i < j { i } else { j }
			max_ij := if i > j { i } else { j }
			diff := max_ij - min_ij
			pert := f64(((min_ij * 13 + max_ij * 7) & 31) - 16)
			mut val := 1.0 / (1.0 + f64(diff)) + 0.001 * pert * 0.01
			if i == j {
				val += 16.0
			}
			a[i * n + j] = val
		}
	}

	mut rng := [u64(0x123456789ABCDEF0)]
	for i := 0; i < n; i++ {
		r := splitmix64(mut rng)
		signed_v := i64(r & u64(0xFFFF)) - 32768
		b[i] = f64(signed_v) * 0.001
	}

	sw := time.new_stopwatch()
	for _ in 0 .. iters {
		cholesky_solve(a, mut l, b, mut y, mut x, n)
	}
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	mut chk := f64(0.0)
	for i := 0; i < n; i++ {
		w := 1.0 + f64(i & 15) * 0.1
		chk += math.abs(x[i]) * w
	}
	chk_i := i64(chk * 10000.0)
	println('time_ms=${ms:.3f} checksum=${chk_i}')
}
