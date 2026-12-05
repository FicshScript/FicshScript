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
	"time"
)

func main() {
	const perProd = 250000
	ch := make(chan uint64, 256)

	t0 := time.Now()
	var sum uint64
	var cwg sync.WaitGroup
	cwg.Add(1)
	go func() {
		defer cwg.Done()
		var acc uint64
		for v := range ch {
			acc += v
		}
		sum = acc
	}()

	var pwg sync.WaitGroup
	pwg.Add(4)
	for tid := 0; tid < 4; tid++ {
		t := uint64(tid)
		go func() {
			defer pwg.Done()
			base := (t << 20) + 1
			for i := 0; i < perProd; i++ {
				ch <- base + uint64(i)
			}
		}()
	}
	pwg.Wait()
	close(ch)
	cwg.Wait()
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	chk := int64(sum & 0x7FFFFFFFFFFFFFFF)
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chk)
}
