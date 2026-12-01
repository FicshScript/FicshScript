// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

@[noinline]
fn run_sieve(mut flags []u8, limit int) i64 {
	for i := 0; i <= limit; i++ {
		flags[i] = 1
	}
	flags[0] = 0
	flags[1] = 0
	for p := 2; p * p <= limit; p++ {
		if flags[p] != 0 {
			for m := p * p; m <= limit; m += p {
				flags[m] = 0
			}
		}
	}
	mut cnt := i64(0)
	for i := 2; i <= limit; i++ {
		if flags[i] != 0 {
			cnt++
		}
	}
	return cnt
}

fn qsort_rec(mut arr []i64, lo int, hi int) {
	mut l := lo
	mut r := hi
	for l < r {
		pivot := arr[(l + r) >> 1]
		mut i := l
		mut j := r
		for i <= j {
			for arr[i] < pivot {
				i++
			}
			for arr[j] > pivot {
				j--
			}
			if i <= j {
				tmp := arr[i]
				arr[i] = arr[j]
				arr[j] = tmp
				i++
				j--
			}
		}
		if (j - l) < (r - i) {
			if l < j {
				qsort_rec(mut arr, l, j)
			}
			l = i
		} else {
			if i < r {
				qsort_rec(mut arr, i, r)
			}
			r = j
		}
	}
}

fn main() {
	sieve_n := 2000000
	sort_n := 200000
	mut flags := []u8{len: sieve_n + 16}
	mut arr := []i64{len: sort_n}

	mut st := u64(0x123456789ABCDEF0)
	for i in 0 .. sort_n {
		st ^= st << 13
		st ^= st >> 7
		st ^= st << 17
		arr[i] = i64(st & u64(0x7FFFFFFF))
	}

	sw := time.new_stopwatch()
	primes := run_sieve(mut flags, sieve_n)
	qsort_rec(mut arr, 0, sort_n - 1)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	chk := primes + arr[0] + arr[sort_n / 2] + arr[sort_n - 1]
	println('time_ms=${ms:.3f} primes=${primes} checksum=${chk}')
}
