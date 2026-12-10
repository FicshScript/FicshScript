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
	spmvRows  = 131072
	spmvDeg   = 16
	spmvNNZ   = spmvRows * spmvDeg
	spmvIters = 25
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
func spmvCSR(nRows int, rowPtr []int32, colIdx []int32, vals []float64, x []float64, y []float64) {
	for r := 0; r < nRows; r++ {
		start := int(rowPtr[r])
		end := int(rowPtr[r+1])
		sum := 0.0
		for k := start; k < end; k++ {
			sum += vals[k] * x[colIdx[k]]
		}
		y[r] = sum
	}
}

func main() {
	const nRows = spmvRows
	const nnz = spmvNNZ
	const mask = nRows - 1

	rowPtr := make([]int32, nRows+1)
	colIdx := make([]int32, nnz)
	vals := make([]float64, nnz)
	x := make([]float64, nRows)
	y := make([]float64, nRows)

	var rng uint64 = 0x243F6A8885A308D3
	for r := 0; r < nRows; r++ {
		base := r * spmvDeg
		rowPtr[r] = int32(base)
		for j := 0; j < 8; j++ {
			col := (r + nRows - 16 + j*5) & mask
			colIdx[base+j] = int32(col)
			v := u64ToUnitF64(splitmix64(&rng))
			if math.Abs(v) < 1.0e-6 {
				v = 0.5
			}
			vals[base+j] = v
		}
		for j := 8; j < 16; j++ {
			col := int(splitmix64(&rng)>>16) & mask
			colIdx[base+j] = int32(col)
			v := u64ToUnitF64(splitmix64(&rng))
			if math.Abs(v) < 1.0e-6 {
				v = 0.5
			}
			vals[base+j] = v
		}
	}
	rowPtr[nRows] = int32(nnz)

	for i := 0; i < nRows; i++ {
		x[i] = u64ToUnitF64(splitmix64(&rng))
	}

	t0 := time.Now()
	for iter := 0; iter < spmvIters; iter++ {
		spmvCSR(nRows, rowPtr, colIdx, vals, x, y)
		for i := 0; i < nRows; i++ {
			x[i] = y[i]*0.0625 + 0.001
		}
	}
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	chk := 0.0
	for i := 0; i < nRows; i++ {
		chk += math.Abs(y[i]) * (1.0 + float64(i&7)*0.1)
	}
	chkI := int64(chk * 1000.0)

	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chkI)
}
