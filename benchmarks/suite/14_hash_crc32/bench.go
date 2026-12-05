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
func runHashes(buf []byte, reps int, crcTbl *[256]uint32) uint64 {
	var acc uint64
	const prime uint64 = 0x00000100000001b3
	for r := 0; r < reps; r++ {
		var h uint64 = 0xcbf29ce484222325
		var crc uint32 = 0xFFFFFFFF
		for _, b := range buf {
			h = (h ^ uint64(b)) * prime
			idx := (crc ^ uint32(b)) & 0xFF
			crc = (crc >> 8) ^ crcTbl[idx]
		}
		acc ^= h ^ uint64(crc^0xFFFFFFFF)
	}
	return acc
}

func main() {
	const length = 65536
	const reps = 2001
	buf := make([]byte, length)
	var tbl [256]uint32

	for i := 0; i < length; i++ {
		buf[i] = byte((i*31 + 17) & 255)
	}
	for i := 0; i < 256; i++ {
		c := uint32(i)
		for b := 0; b < 8; b++ {
			if (c & 1) != 0 {
				c = (c >> 1) ^ 0xEDB88320
			} else {
				c = c >> 1
			}
		}
		tbl[i] = c
	}

	t0 := time.Now()
	digest := runHashes(buf, reps, &tbl)
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	chk := int64(digest & 0x7FFFFFFFFFFFFFFF)
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chk)
}
