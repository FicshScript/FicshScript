// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import math
import time

const fft_n = 262144
const fft_log_n = 18
const fft_half_n = 131072
const fft_pi = 3.14159265358979323846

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
fn fft_radix2(mut re []f64, mut im []f64, rev []i32, cos_tbl []f64, sin_tbl []f64, n int, inverse int) {
	for i := 0; i < n; i++ {
		j := int(rev[i])
		if i < j {
			tr := re[i]
			re[i] = re[j]
			re[j] = tr
			ti := im[i]
			im[i] = im[j]
			im[j] = ti
		}
	}

	sign := if inverse != 0 { 1.0 } else { -1.0 }
	for length := 2; length <= n; length <<= 1 {
		half := length >> 1
		step := n / length
		for i := 0; i < n; i += length {
			for k := 0; k < half; k++ {
				idx1 := i + k
				idx2 := idx1 + half
				tw := k * step
				wr := cos_tbl[tw]
				wi := sign * sin_tbl[tw]
				xr := re[idx2]
				xi := im[idx2]
				tr := wr * xr - wi * xi
				ti := wr * xi + wi * xr
				ur := re[idx1]
				ui := im[idx1]
				re[idx1] = ur + tr
				im[idx1] = ui + ti
				re[idx2] = ur - tr
				im[idx2] = ui - ti
			}
		}
	}

	if inverse != 0 {
		inv_n := 1.0 / f64(n)
		for i := 0; i < n; i++ {
			re[i] = re[i] * inv_n
			im[i] = im[i] * inv_n
		}
	}
}

fn main() {
	n := fft_n
	half_n := fft_half_n

	mut re := []f64{len: n}
	mut im := []f64{len: n}
	mut rev := []i32{len: n}
	mut cos_tbl := []f64{len: half_n}
	mut sin_tbl := []f64{len: half_n}

	mut rng := RngState{
		s: u64(0x123456789ABCDEF1)
	}
	for i := 0; i < n; i++ {
		re[i] = u64_to_unit_f64(splitmix64(mut rng))
		im[i] = u64_to_unit_f64(splitmix64(mut rng))
	}

	for i := 1; i < n; i++ {
		rev[i] = (rev[i >> 1] >> 1) | i32((i & 1) << (fft_log_n - 1))
	}

	two_pi_over_n := (2.0 * fft_pi) / f64(n)
	for k := 0; k < half_n; k++ {
		angle := f64(k) * two_pi_over_n
		cos_tbl[k] = math.cos(angle)
		sin_tbl[k] = math.sin(angle)
	}

	sw := time.new_stopwatch()
	for _ in 0 .. 3 {
		fft_radix2(mut re, mut im, rev, cos_tbl, sin_tbl, n, 0)
		fft_radix2(mut re, mut im, rev, cos_tbl, sin_tbl, n, 1)
	}
	fft_radix2(mut re, mut im, rev, cos_tbl, sin_tbl, n, 0)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	mut sampled := 0.0
	for k := 0; k < n; k += 257 {
		sampled += math.abs(re[k]) + math.abs(im[k])
	}
	mut total_energy := 0.0
	for i := 0; i < n; i++ {
		total_energy += re[i] * re[i] + im[i] * im[i]
	}
	chk_i := i64((sampled + total_energy * 1.0e-6) * 100.0)

	println('time_ms=${ms:.3f} checksum=${chk_i}')
}
