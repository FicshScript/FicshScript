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
func runSimdF32x8(bufX []float32, bufV []float32, n int, reps int) float64 {
	dt := float32(0.015625)
	_ = bufX[n-1]
	_ = bufV[n-1]
	for rep := 0; rep < reps; rep++ {
		for j := 0; j < n; j += 8 {
			bufX[j] += bufV[j] * dt
			bufX[j+1] += bufV[j+1] * dt
			bufX[j+2] += bufV[j+2] * dt
			bufX[j+3] += bufV[j+3] * dt
			bufX[j+4] += bufV[j+4] * dt
			bufX[j+5] += bufV[j+5] * dt
			bufX[j+6] += bufV[j+6] * dt
			bufX[j+7] += bufV[j+7] * dt
		}
	}
	var sum float64
	for i := 0; i < n; i++ {
		sum += float64(bufX[i])
	}
	return sum
}

func main() {
	const n = 4096
	const reps = 200000
	bx := make([]float32, n)
	bv := make([]float32, n)
	for i := 0; i < n; i++ {
		bx[i] = float32(i&255) * 0.25
		bv[i] = 1.25
	}
	t0 := time.Now()
	chk := runSimdF32x8(bx, bv, n, reps)
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6
	chkI := int64(chk * 100.0)
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chkI)
}
