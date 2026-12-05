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

type Rec struct {
	k, v, w int64
}

//go:noinline
func benchMixedChurn(cycles int) int64 {
	sizes := [8]int{24, 48, 96, 192, 384, 768, 1536, 4096}
	ring := make([][]byte, 1024)

	var acc int64
	var st uint64 = 0xCAFEBABE12345678
	for c := 0; c < cycles; c++ {
		st ^= st << 13; st ^= st >> 7; st ^= st << 17
		slot := int(st & 1023)
		if ring[slot] != nil {
			oldP := ring[slot]
			oldSz := len(oldP)
			acc += int64(oldP[0]) + int64(oldP[oldSz>>1]) + int64(oldP[oldSz-1])
			ring[slot] = nil
		}
		sz := sizes[(st>>10)&7]
		p := make([]byte, sz)
		p[0] = byte(c & 255)
		p[sz>>1] = byte((c * 3) & 255)
		p[sz-1] = byte((c * 7) & 255)
		ring[slot] = p
	}
	for i := 0; i < 1024; i++ {
		if ring[i] != nil {
			p := ring[i]
			sz := len(p)
			acc += int64(p[0]) + int64(p[sz>>1]) + int64(p[sz-1])
		}
	}
	return acc
}

//go:noinline
func benchVecScan(n int, reps int) int64 {
	v := make([]Rec, 0, 16)
	for i := 0; i < n; i++ {
		ii := int64(i)
		v = append(v, Rec{ii, (ii*7 + 3) & 1023, (ii*13 + 5) & 1023})
	}
	var sum int64
	for r := 0; r < reps; r++ {
		for i := 0; i < n; i++ {
			sum += (v[i].k + v[i].v + v[i].w) & 1023
		}
	}
	return sum
}

func main() {
	t0 := time.Now()
	c1 := benchMixedChurn(500000)
	c2 := benchVecScan(65536, 250)
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, c1+c2)
}
