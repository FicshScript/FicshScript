// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import math
import time

const spmv_rows = 131072
const spmv_deg = 16
const spmv_nnz = 2097152
const spmv_iters = 25

struct RngState {
mut:
	s u64
}

@[inline]
fn splitmix64(mut rng RngState) u64 {
	rng.s += u64(0x9E3779B97F4A7C15)
	mut z := rng.s
	z = (z ^ (z >> 30)) * u64(0xBF58476D1CE4E5B9)
	z = (z ^ (z >> 27)) * u64(0x94D049BB133111EB)
	return z ^ (z >> 31)
}

@[inline]
fn u64_to_unit_f64(z u64) f64 {
	return f64(i64(z >> 11)) * (1.0 / 4503599627370496.0) - 1.0
}

@[noinline]
fn spmv_csr(n_rows int, row_ptr []i32, col_idx []i32, vals []f64, x []f64, mut y []f64) {
	for r := 0; r < n_rows; r++ {
		start := int(row_ptr[r])
		end := int(row_ptr[r + 1])
		mut sum := 0.0
		for k := start; k < end; k++ {
			sum += vals[k] * x[col_idx[k]]
		}
		y[r] = sum
	}
}

fn main() {
	n_rows := spmv_rows
	nnz := spmv_nnz
	mask := n_rows - 1

	mut row_ptr := []i32{len: n_rows + 1}
	mut col_idx := []i32{len: nnz}
	mut vals := []f64{len: nnz}
	mut x := []f64{len: n_rows}
	mut y := []f64{len: n_rows}

	mut rng := RngState{
		s: u64(0x243F6A8885A308D3)
	}
	for r := 0; r < n_rows; r++ {
		base := r * spmv_deg
		row_ptr[r] = i32(base)
		for j := 0; j < 8; j++ {
			col := (r + n_rows - 16 + j * 5) & mask
			col_idx[base + j] = i32(col)
			mut v := u64_to_unit_f64(splitmix64(mut rng))
			if math.abs(v) < 1.0e-6 {
				v = 0.5
			}
			vals[base + j] = v
		}
		for j := 8; j < 16; j++ {
			col := int(splitmix64(mut rng) >> 16) & mask
			col_idx[base + j] = i32(col)
			mut v := u64_to_unit_f64(splitmix64(mut rng))
			if math.abs(v) < 1.0e-6 {
				v = 0.5
			}
			vals[base + j] = v
		}
	}
	row_ptr[n_rows] = i32(nnz)

	for i := 0; i < n_rows; i++ {
		x[i] = u64_to_unit_f64(splitmix64(mut rng))
	}

	sw := time.new_stopwatch()
	for _ in 0 .. spmv_iters {
		spmv_csr(n_rows, row_ptr, col_idx, vals, x, mut y)
		for i := 0; i < n_rows; i++ {
			x[i] = y[i] * 0.0625 + 0.001
		}
	}
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	mut chk := 0.0
	for i := 0; i < n_rows; i++ {
		chk += math.abs(y[i]) * (1.0 + f64(i & 7) * 0.1)
	}
	chk_i := i64(chk * 1000.0)

	println('time_ms=${ms:.3f} checksum=${chk_i}')
}
