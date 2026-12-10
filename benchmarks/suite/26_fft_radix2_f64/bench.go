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
	fftN     = 262144
	fftLogN  = 18
	fftHalfN = 131072
	fftPI    = 3.14159265358979323846
)

func splitmix64(state *uint64) uint64 {
	*state += 0x9E3779B97F4A7C15
	z := *state
	z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9
	z = (z ^ (z >> 27)) * 0x94D049BB133111EB
	return z ^ (z >> 31)
}

func u64ToUnitF64(z uint64) float64 {
	return float64(int64(z>>11))*(1.0/4503599627370496.0) - 1.0
}

//go:noinline
func fftRadix2(re, im []float64, rev []int32, cosTbl, sinTbl []float64, n int, inverse int) {
	for i := 0; i < n; i++ {
		j := int(rev[i])
		if i < j {
			re[i], re[j] = re[j], re[i]
			im[i], im[j] = im[j], im[i]
		}
	}

	sign := -1.0
	if inverse != 0 {
		sign = 1.0
	}

	for length := 2; length <= n; length <<= 1 {
		half := length >> 1
		step := n / length
		for i := 0; i < n; i += length {
			for k := 0; k < half; k++ {
				idx1 := i + k
				idx2 := idx1 + half
				tw := k * step
				wr := cosTbl[tw]
				wi := sign * sinTbl[tw]
				xr := re[idx2]
				xi := im[idx2]
				tr := wr*xr - wi*xi
				ti := wr*xi + wi*xr
				ur := re[idx1]
				ui := im[idx1]
				re[idx1] = ur + tr
				im[idx1] = ui + ti
				re[idx2] = ur - tr
				im[idx2] = ui - ti
			}
		}
	}

	if inverse != 0 {
		invN := 1.0 / float64(n)
		for i := 0; i < n; i++ {
			re[i] = re[i] * invN
			im[i] = im[i] * invN
		}
	}
}

func main() {
	const n = fftN
	const halfN = fftHalfN

	re := make([]float64, n)
	im := make([]float64, n)
	rev := make([]int32, n)
	cosTbl := make([]float64, halfN)
	sinTbl := make([]float64, halfN)

	var rng uint64 = 0x123456789ABCDEF1
	for i := 0; i < n; i++ {
		re[i] = u64ToUnitF64(splitmix64(&rng))
		im[i] = u64ToUnitF64(splitmix64(&rng))
	}

	for i := 1; i < n; i++ {
		rev[i] = (rev[i>>1] >> 1) | int32((i&1)<<(fftLogN-1))
	}

	twoPiOverN := (2.0 * fftPI) / float64(n)
	for k := 0; k < halfN; k++ {
		angle := float64(k) * twoPiOverN
		cosTbl[k] = math.Cos(angle)
		sinTbl[k] = math.Sin(angle)
	}

	t0 := time.Now()
	for r := 0; r < 3; r++ {
		fftRadix2(re, im, rev, cosTbl, sinTbl, n, 0)
		fftRadix2(re, im, rev, cosTbl, sinTbl, n, 1)
	}
	fftRadix2(re, im, rev, cosTbl, sinTbl, n, 0)
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	sampled := 0.0
	for k := 0; k < n; k += 257 {
		sampled += math.Abs(re[k]) + math.Abs(im[k])
	}
	totalEnergy := 0.0
	for i := 0; i < n; i++ {
		totalEnergy += re[i]*re[i] + im[i]*im[i]
	}
	chkI := int64((sampled + totalEnergy*1.0e-6) * 100.0)

	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chkI)
}
