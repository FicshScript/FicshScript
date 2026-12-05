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
func runHashmapRound(insKeys []int64, qryKeys []int64) int64 {
	m := make(map[int64]int64, len(insKeys))
	for i, k := range insKeys {
		m[k] = int64(i)*31 + 7
	}
	var sum int64
	var hits int64
	for _, qk := range qryKeys {
		if val, ok := m[qk]; ok {
			sum += val
			hits++
		}
	}
	return sum + hits
}

func main() {
	const nIns = 500000
	const nQry = 2000000
	insKeys := make([]int64, nIns)
	qryKeys := make([]int64, nQry)

	var st uint64 = 0x123456789ABCDEF0
	for i := 0; i < nIns; i++ {
		st ^= st << 13; st ^= st >> 7; st ^= st << 17
		insKeys[i] = int64(st)
	}
	var st2 uint64 = 0xFEDCBA9876543210
	for q := 0; q < nQry; q++ {
		st2 ^= st2 << 13; st2 ^= st2 >> 7; st2 ^= st2 << 17
		if (q & 1) == 0 {
			idx := int((st2 >> 8) % uint64(nIns))
			qryKeys[q] = insKeys[idx]
		} else {
			qryKeys[q] = int64(st2 ^ 0x5555555555555555)
		}
	}

	t0 := time.Now()
	var acc int64
	for rep := 0; rep < 3; rep++ {
		acc += runHashmapRound(insKeys, qryKeys)
	}
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, acc)
}
