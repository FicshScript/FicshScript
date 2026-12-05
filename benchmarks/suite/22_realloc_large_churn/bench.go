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

func fillBytes(dst []byte, v byte) {
	if len(dst) == 0 {
		return
	}
	dst[0] = v
	for bp := 1; bp < len(dst); bp *= 2 {
		copy(dst[bp:], dst[:bp])
	}
}

//go:noinline
func runReallocChurn(iters int64) uint64 {
	var ring [32][]byte
	var pinned [16][]byte

	for i := 0; i < 16; i++ {
		psz := 8192 + i*4096
		pp := make([]byte, psz)
		fillBytes(pp, byte(i&255))
		pp[psz/2] = byte((i*7 + 3) & 255)
		pp[psz-1] = byte((i*13 + 5) & 255)
		pinned[i] = pp
	}

	var state uint64 = 0x9E3779B97F4A7C15
	var acc uint64

	for it := int64(0); it < iters; it++ {
		state = state*6364136223846793005 + 1442695040888963407
		slot := int((state >> 32) & 31)
		if ring[slot] != nil {
			old := ring[slot]
			osz := len(old)
			acc += uint64(old[0]) + (uint64(old[osz/2]) << 8) + (uint64(old[osz-1]) << 16)
			ring[slot] = nil
		}

		sz := 2048 + int((state>>20)&3)*2048
		p := make([]byte, sz)
		fillBytes(p, byte(it&255))
		p[sz/2] = byte((it*5 + 1) & 255)
		p[sz-1] = byte((it*11 + 7) & 255)

		steps := int64(2 + ((state >> 40) & 3))
		for s := int64(0); s < steps; s++ {
			newSz := sz * 2
			np := make([]byte, newSz)
			copy(np, p)
			p = np
			acc += uint64(p[0]) ^ uint64(p[sz-1])
			fillBytes(p[sz:newSz], byte((it+s*17)&255))
			sz = newSz
		}

		if (it&3) == 0 && sz >= 16384 {
			shrinkSz := sz / 2
			sp := make([]byte, shrinkSz)
			copy(sp, p[:shrinkSz])
			p = sp
			sz = shrinkSz
			acc += uint64(p[0]) + uint64(p[sz-1])
		}

		ring[slot] = p
	}

	for i := 0; i < 32; i++ {
		if ring[i] != nil {
			osz := len(ring[i])
			acc += uint64(ring[i][0]) + uint64(ring[i][osz-1])
		}
	}
	for i := 0; i < 16; i++ {
		psz := len(pinned[i])
		acc += uint64(pinned[i][0]) + uint64(pinned[i][psz/2]) + uint64(pinned[i][psz-1])
	}
	return acc
}

func main() {
	const iters int64 = 4000
	t0 := time.Now()
	digest := runReallocChurn(iters)
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	chk := int64(digest & 0x7FFFFFFFFFFFFFFF)
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chk)
}
