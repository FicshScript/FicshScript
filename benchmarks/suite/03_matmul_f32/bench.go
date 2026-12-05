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
func matmulIKJ(a []float32, b []float32, c []float32, n int) {
	for i := 0; i < n; i++ {
		cRow := c[i*n : i*n+n]
		aRow := a[i*n : i*n+n]
		for k := 0; k < n; k++ {
			aik := aRow[k]
			bRow := b[k*n : k*n+n]
			_ = cRow[n-1]
			_ = bRow[n-1]
			for j := 0; j < n; j++ {
				cRow[j] += aik * bRow[j]
			}
		}
	}
}

func main() {
	const n = 512
	const reps = 4
	const cnt = n * n
	a := make([]float32, cnt)
	b := make([]float32, cnt)
	c := make([]float32, cnt)

	for i := 0; i < cnt; i++ {
		a[i] = float32((i*17+3)&31) * 0.03125
		b[i] = float32((i*13+7)&31) * 0.03125
	}

	t0 := time.Now()
	for r := 0; r < reps; r++ {
		clear(c)
		matmulIKJ(a, b, c, n)
	}
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	chk := float64(c[0]) + float64(c[cnt/2]) + float64(c[cnt-1])
	chkI := int64(chk * 1000.0)
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chkI)
}
