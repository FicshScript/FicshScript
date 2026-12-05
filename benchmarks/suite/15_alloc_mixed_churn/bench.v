// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

struct Rec {
	k i64
	v i64
	w i64
}

@[noinline]
fn bench_mixed_churn(cycles int) i64 {
	sizes := [24, 48, 96, 192, 384, 768, 1536, 4096]
	mut ring := [][]u8{len: 1024}

	mut acc := i64(0)
	mut st := u64(0xCAFEBABE12345678)
	for c := 0; c < cycles; c++ {
		st ^= st << 13; st ^= st >> 7; st ^= st << 17
		slot := int(st & 1023)
		if ring[slot].len > 0 {
			old_p := ring[slot]
			old_sz := old_p.len
			acc += i64(old_p[0]) + i64(old_p[old_sz >> 1]) + i64(old_p[old_sz - 1])
		}
		sz := sizes[int((st >> 10) & 7)]
		mut p := []u8{len: sz}
		p[0] = u8(c & 255)
		p[sz >> 1] = u8((c * 3) & 255)
		p[sz - 1] = u8((c * 7) & 255)
		ring[slot] = p
	}
	for i in 0 .. 1024 {
		if ring[i].len > 0 {
			p := ring[i]
			sz := p.len
			acc += i64(p[0]) + i64(p[sz >> 1]) + i64(p[sz - 1])
		}
	}
	return acc
}

@[noinline]
fn bench_vec_scan(n int, reps int) i64 {
	mut v := []Rec{cap: 16}
	for i in 0 .. n {
		ii := i64(i)
		v << Rec{ii, (ii * 7 + 3) & 1023, (ii * 13 + 5) & 1023}
	}
	mut sum := i64(0)
	for _ in 0 .. reps {
		for i in 0 .. n {
			sum += (v[i].k + v[i].v + v[i].w) & 1023
		}
	}
	return sum
}

fn main() {
	sw := time.new_stopwatch()
	c1 := bench_mixed_churn(500000)
	c2 := bench_vec_scan(65536, 250)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6
	println('time_ms=${ms:.3f} checksum=${c1 + c2}')
}
