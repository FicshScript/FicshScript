// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package main

import (
	"bytes"
	"fmt"
	"time"
)

//go:noinline
func runBulkRound(a []byte, b []byte, c []byte, sz int, reps int) int64 {
	var acc int64
	mask := sz - 1
	aSl := a[:sz]
	bSl := b[:sz]
	cSl := c[:sz]
	for r := 0; r < reps; r++ {
		copy(bSl, aSl)
		clear(cSl)
		if bytes.Equal(aSl, bSl) {
			acc += 1
		}
		if !bytes.Equal(aSl, cSl) {
			acc += 2
		}
		acc += int64(bSl[(r*7)&mask]) + int64(cSl[r&mask])
	}
	return acc
}

//go:noinline
func runStrlenBench(s64 []byte, s4k []byte) int64 {
	var acc int64
	for r := 0; r < 500000; r++ {
		s64[0] = byte(65 + (r & 15))
		pos := bytes.IndexByte(s64, 0)
		if pos >= 0 {
			acc += int64(pos)
		}
	}
	for r := 0; r < 50000; r++ {
		s4k[0] = byte(65 + (r & 15))
		pos := bytes.IndexByte(s4k, 0)
		if pos >= 0 {
			acc += int64(pos)
		}
	}
	return acc
}

func main() {
	const maxSz = 1048576
	a := make([]byte, maxSz)
	b := make([]byte, maxSz)
	c := make([]byte, maxSz)
	s64 := make([]byte, 64)
	s4k := make([]byte, 4096)

	for i := 0; i < maxSz; i++ {
		a[i] = byte(65 + ((i*17 + 5) % 26))
	}
	for i := 0; i < 63; i++ {
		s64[i] = byte(65 + (i % 26))
	}
	s64[63] = 0
	for i := 0; i < 4095; i++ {
		s4k[i] = byte(65 + (i % 26))
	}
	s4k[4095] = 0

	t0 := time.Now()
	var chk int64
	chk += runBulkRound(a, b, c, 64, 200000)
	chk += runBulkRound(a, b, c, 4096, 16000)
	chk += runBulkRound(a, b, c, 65536, 1200)
	chk += runBulkRound(a, b, c, 1048576, 100)
	chk += runStrlenBench(s64, s4k)
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chk)
}
