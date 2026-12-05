// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

fn prod_worker(ch chan u64, tid int, count int) {
	base := (u64(tid) << 20) + u64(1)
	for i in 0 .. count {
		val := base + u64(i)
		ch <- val
	}
}

fn cons_worker(ch chan u64) u64 {
	mut acc := u64(0)
	for {
		v := <-ch or { break }
		acc += v
	}
	return acc
}

fn main() {
	per_prod := 250000
	ch := chan u64{cap: 256}

	sw := time.new_stopwatch()
	cth := spawn cons_worker(ch)
	mut pths := []thread{cap: 4}
	for k in 0 .. 4 {
		pths << spawn prod_worker(ch, k, per_prod)
	}
	pths.wait()
	ch.close()
	sum := cth.wait()
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	chk := i64(sum & u64(0x7FFFFFFFFFFFFFFF))
	println('time_ms=${ms:.3f} checksum=${chk}')
}
