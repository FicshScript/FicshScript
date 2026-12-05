// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package main

import (
	"fmt"
	"sync"
	"sync/atomic"
	"time"
)

func computeChunk(s int, e int, out []uint64, rounds int) {
	for i := s; i < e; i++ {
		z := uint64(i)*0x9E3779B97F4A7C15 + 1
		for r := 0; r < rounds; r++ {
			z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9
			z = (z ^ (z >> 27)) * 0x94D049BB133111EB
			z = z ^ (z >> 31)
		}
		out[i] = z
	}
}

//go:noinline
func runParallel(out []uint64, n int, rounds int) {
	const chunk = 1024
	var nextIdx atomic.Int64
	var wg sync.WaitGroup
	wg.Add(8)
	for t := 0; t < 8; t++ {
		go func() {
			defer wg.Done()
			for {
				s := int(nextIdx.Add(chunk) - chunk)
				if s >= n {
					return
				}
				e := s + chunk
				if e > n {
					e = n
				}
				computeChunk(s, e, out, rounds)
			}
		}()
	}
	wg.Wait()
}

func main() {
	const n = 524288
	const rounds = 200
	out := make([]uint64, n)

	runParallel(out, n, rounds)
	t0 := time.Now()
	for rep := 0; rep < 3; rep++ {
		runParallel(out, n, rounds)
	}
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	chk := int64((out[0] ^ out[n/2] ^ out[n-1]) & 0x7FFFFFFFFFFFFFFF)
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chk)
}
