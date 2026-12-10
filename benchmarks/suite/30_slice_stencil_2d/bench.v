// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import math
import time

const img_w = 1024
const img_h = 1024
const img_cnt = img_w * img_h
const stencil_iters = 20

@[inline]
fn splitmix64(mut state &u64) u64 {
	unsafe {
		*state += u64(0x9E3779B97F4A7C15)
		mut z := *state
		z = (z ^ (z >> 30)) * u64(0xBF58476D1CE4E5B9)
		z = (z ^ (z >> 27)) * u64(0x94D049BB133111EB)
		return z ^ (z >> 31)
	}
}

@[noinline]
fn stencil_step(src []f32, mut dst []f32, w int, h int) {
	for r := 1; r < h - 1; r++ {
		prev_row := src[(r - 1) * w..r * w]
		cur_row := src[r * w..(r + 1) * w]
		next_row := src[(r + 1) * w..(r + 2) * w]
		mut out_row := unsafe { dst[r * w..(r + 1) * w] }
		for c := 1; c < w - 1; c++ {
			out_row[c] = (cur_row[c] + prev_row[c] + next_row[c] + cur_row[c - 1] + cur_row[c + 1]) * f32(0.2)
		}
	}
}

fn main() {
	mut buf_a := []f32{len: img_cnt}
	mut rng := u64(0x123456789ABCDEF0)
	for i in 0 .. img_cnt {
		x := splitmix64(mut &rng)
		v := i64(x & u64(1023)) - 512
		buf_a[i] = f32(v) * f32(0.0625)
	}
	mut buf_b := buf_a.clone()

	sw := time.new_stopwatch()
	for it in 0 .. stencil_iters {
		if (it & 1) == 0 {
			stencil_step(buf_a, mut buf_b, img_w, img_h)
		} else {
			stencil_step(buf_b, mut buf_a, img_w, img_h)
		}
	}
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	mut sum := f64(0.0)
	for r := 16; r < img_h - 1; r += 16 {
		for c := 16; c < img_w - 1; c += 16 {
			av := math.abs(f64(buf_a[r * img_w + c]))
			wt := f64(((r * 7 + c * 13) & 15) + 1) * 0.0625
			sum += av * wt
		}
	}
	chk_i := i64(sum * 100.0)
	println('time_ms=${ms:.3f} checksum=${chk_i}')
}
