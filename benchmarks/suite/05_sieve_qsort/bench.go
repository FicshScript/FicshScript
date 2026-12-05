// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package main

import (
	"fmt"
	"time"
)

//go:noinline
func runSieve(flags []byte, limit int) int64 {
	for i := 0; i <= limit; i++ {
		flags[i] = 1
	}
	flags[0] = 0
	flags[1] = 0
	for p := 2; p*p <= limit; p++ {
		if flags[p] != 0 {
			for m := p * p; m <= limit; m += p {
				flags[m] = 0
			}
		}
	}
	var cnt int64
	for i := 2; i <= limit; i++ {
		if flags[i] != 0 {
			cnt++
		}
	}
	return cnt
}

func qsortRec(arr []int64, lo int, hi int) {
	l, r := lo, hi
	for l < r {
		pivot := arr[(l+r)>>1]
		i, j := l, r
		for i <= j {
			for arr[i] < pivot {
				i++
			}
			for arr[j] > pivot {
				j--
			}
			if i <= j {
				arr[i], arr[j] = arr[j], arr[i]
				i++
				j--
			}
		}
		if (j - l) < (r - i) {
			if l < j {
				qsortRec(arr, l, j)
			}
			l = i
		} else {
			if i < r {
				qsortRec(arr, i, r)
			}
			r = j
		}
	}
}

func main() {
	const sieveN = 4000000
	const sortN = 500000
	flags := make([]byte, sieveN+16)
	arr := make([]int64, sortN)

	var st uint64 = 0x123456789ABCDEF0
	for i := 0; i < sortN; i++ {
		st ^= st << 13
		st ^= st >> 7
		st ^= st << 17
		arr[i] = int64(st & 0x7FFFFFFF)
	}

	t0 := time.Now()
	primes := runSieve(flags, sieveN)
	qsortRec(arr, 0, sortN-1)
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	chk := primes + arr[0] + arr[sortN/2] + arr[sortN-1]
	fmt.Printf("time_ms=%.3f primes=%d checksum=%d\n", dtMs, primes, chk)
}
