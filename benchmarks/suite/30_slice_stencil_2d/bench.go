// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package main

import (
	"fmt"
	"math"
	"time"
)

const (
	imgW         = 1024
	imgH         = 1024
	imgCnt       = imgW * imgH
	stencilIters = 20
)

func splitmix64(state *uint64) uint64 {
	*state += 0x9E3779B97F4A7C15
	z := *state
	z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9
	z = (z ^ (z >> 27)) * 0x94D049BB133111EB
	return z ^ (z >> 31)
}

//go:noinline
func stencilStep(src []float32, dst []float32, w int, h int) {
	for r := 1; r < h-1; r++ {
		prevRow := src[(r-1)*w : r*w]
		curRow := src[r*w : (r+1)*w]
		nextRow := src[(r+1)*w : (r+2)*w]
		outRow := dst[r*w : (r+1)*w]
		_ = prevRow[w-1]
		_ = curRow[w-1]
		_ = nextRow[w-1]
		_ = outRow[w-1]
		for c := 1; c < w-1; c++ {
			outRow[c] = (curRow[c] + prevRow[c] + nextRow[c] + curRow[c-1] + curRow[c+1]) * float32(0.2)
		}
	}
}

func main() {
	bufA := make([]float32, imgCnt)
	bufB := make([]float32, imgCnt)

	var rng uint64 = 0x123456789ABCDEF0
	for i := 0; i < imgCnt; i++ {
		x := splitmix64(&rng)
		v := int64(x&1023) - 512
		bufA[i] = float32(v) * 0.0625
	}
	copy(bufB, bufA)

	t0 := time.Now()
	for it := 0; it < stencilIters; it++ {
		if (it & 1) == 0 {
			stencilStep(bufA, bufB, imgW, imgH)
		} else {
			stencilStep(bufB, bufA, imgW, imgH)
		}
	}
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	sum := 0.0
	for r := 16; r < imgH-1; r += 16 {
		for c := 16; c < imgW-1; c += 16 {
			av := math.Abs(float64(bufA[r*imgW+c]))
			wt := float64(((r*7+c*13)&15)+1) * 0.0625
			sum += av * wt
		}
	}
	chkI := int64(sum * 100.0)
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chkI)
}
