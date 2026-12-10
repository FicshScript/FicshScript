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

func splitmix64(state *uint64) uint64 {
	*state += 0x9E3779B97F4A7C15
	z := *state
	z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9
	z = (z ^ (z >> 27)) * 0x94D049BB133111EB
	return z ^ (z >> 31)
}

//go:noinline
func choleskySolve(a, l, b, y, x []float64, n int) {
	copy(l, a)

	for i := 0; i < n; i++ {
		rowI := i * n
		for j := 0; j < i; j++ {
			rowJ := j * n
			sum := 0.0
			for k := 0; k < j; k++ {
				sum += l[rowI+k] * l[rowJ+k]
			}
			l[rowI+j] = (l[rowI+j] - sum) / l[rowJ+j]
		}
		dsum := 0.0
		for k := 0; k < i; k++ {
			v := l[rowI+k]
			dsum += v * v
		}
		l[rowI+i] = math.Sqrt(l[rowI+i] - dsum)
	}

	for i := 0; i < n; i++ {
		rowI := i * n
		sum := b[i]
		for j := 0; j < i; j++ {
			sum -= l[rowI+j] * y[j]
		}
		y[i] = sum / l[rowI+i]
	}

	for i := n - 1; i >= 0; i-- {
		sum := y[i]
		for j := i + 1; j < n; j++ {
			sum -= l[j*n+i] * x[j]
		}
		x[i] = sum / l[i*n+i]
	}
}

func main() {
	const n = 1024
	const iters = 2

	a := make([]float64, n*n)
	l := make([]float64, n*n)
	b := make([]float64, n)
	y := make([]float64, n)
	x := make([]float64, n)

	for i := 0; i < n; i++ {
		for j := 0; j < n; j++ {
			minIJ := i
			if j < i {
				minIJ = j
			}
			maxIJ := i
			if j > i {
				maxIJ = j
			}
			diff := maxIJ - minIJ
			pert := float64(((minIJ*13 + maxIJ*7) & 31) - 16)
			val := 1.0/(1.0+float64(diff)) + 0.001*pert*0.01
			if i == j {
				val += 16.0
			}
			a[i*n+j] = val
		}
	}

	var rng uint64 = 0x123456789ABCDEF0
	for i := 0; i < n; i++ {
		r := splitmix64(&rng)
		signedV := int64(r&0xFFFF) - 32768
		b[i] = float64(signedV) * 0.001
	}

	t0 := time.Now()
	for iter := 0; iter < iters; iter++ {
		choleskySolve(a, l, b, y, x, n)
	}
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	chk := 0.0
	for i := 0; i < n; i++ {
		w := 1.0 + float64(i&15)*0.1
		chk += math.Abs(x[i]) * w
	}
	chkI := int64(chk * 10000.0)
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chkI)
}
