module main

import time

@[noinline]
fn run_simd_v(mut buf_x []f32, buf_v []f32, n int, reps int) f64 {
	dt := f32(0.016)
	for _ in 0 .. reps {
		for j := 0; j < n; j++ {
			buf_x[j] = buf_x[j] + buf_v[j] * dt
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
	reps := 50000
	mut bx := []f32{len: n}
	mut bv := []f32{len: n}
	for i in 0 .. n {
		bx[i] = f32(i & 255) * f32(0.25)
		bv[i] = f32(1.25)
	}
	sw := time.new_stopwatch()
	chk := run_simd_v(mut bx, bv, n, reps)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6
	println('time_ms=${ms:.3f} checksum=${chk:.2f}')
}
