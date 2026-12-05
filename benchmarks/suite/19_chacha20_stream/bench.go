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

func rotl32(v, n uint32) uint32 {
	return (v << n) | (v >> (32 - n))
}

func xorU32LE(dst []byte, off int, v uint32) {
	dst[off] ^= byte(v)
	dst[off+1] ^= byte(v >> 8)
	dst[off+2] ^= byte(v >> 16)
	dst[off+3] ^= byte(v >> 24)
}

//go:noinline
func chacha20Xor(buf []byte, blocks, reps int, key *[8]uint32, nonce *[3]uint32) {
	const (
		c0 uint32 = 0x61707865
		c1 uint32 = 0x3320646e
		c2 uint32 = 0x79622d32
		c3 uint32 = 0x6b206574
	)
	k0, k1, k2, k3 := key[0], key[1], key[2], key[3]
	k4, k5, k6, k7 := key[4], key[5], key[6], key[7]
	n0, n1, n2 := nonce[0], nonce[1], nonce[2]

	var counter uint32 = 1
	for r := 0; r < reps; r++ {
		for blk := 0; blk < blocks; blk++ {
			x0, x1, x2, x3 := c0, c1, c2, c3
			x4, x5, x6, x7 := k0, k1, k2, k3
			x8, x9, x10, x11 := k4, k5, k6, k7
			x12, x13, x14, x15 := counter, n0, n1, n2

			for rnd := 0; rnd < 10; rnd++ {
				x0 += x4; x12 = rotl32(x12^x0, 16)
				x8 += x12; x4 = rotl32(x4^x8, 12)
				x0 += x4; x12 = rotl32(x12^x0, 8)
				x8 += x12; x4 = rotl32(x4^x8, 7)

				x1 += x5; x13 = rotl32(x13^x1, 16)
				x9 += x13; x5 = rotl32(x5^x9, 12)
				x1 += x5; x13 = rotl32(x13^x1, 8)
				x9 += x13; x5 = rotl32(x5^x9, 7)

				x2 += x6; x14 = rotl32(x14^x2, 16)
				x10 += x14; x6 = rotl32(x6^x10, 12)
				x2 += x6; x14 = rotl32(x14^x2, 8)
				x10 += x14; x6 = rotl32(x6^x10, 7)

				x3 += x7; x15 = rotl32(x15^x3, 16)
				x11 += x15; x7 = rotl32(x7^x11, 12)
				x3 += x7; x15 = rotl32(x15^x3, 8)
				x11 += x15; x7 = rotl32(x7^x11, 7)

				x0 += x5; x15 = rotl32(x15^x0, 16)
				x10 += x15; x5 = rotl32(x5^x10, 12)
				x0 += x5; x15 = rotl32(x15^x0, 8)
				x10 += x15; x5 = rotl32(x5^x10, 7)

				x1 += x6; x12 = rotl32(x12^x1, 16)
				x11 += x12; x6 = rotl32(x6^x11, 12)
				x1 += x6; x12 = rotl32(x12^x1, 8)
				x11 += x12; x6 = rotl32(x6^x11, 7)

				x2 += x7; x13 = rotl32(x13^x2, 16)
				x8 += x13; x7 = rotl32(x7^x8, 12)
				x2 += x7; x13 = rotl32(x13^x2, 8)
				x8 += x13; x7 = rotl32(x7^x8, 7)

				x3 += x4; x14 = rotl32(x14^x3, 16)
				x9 += x14; x4 = rotl32(x4^x9, 12)
				x3 += x4; x14 = rotl32(x14^x3, 8)
				x9 += x14; x4 = rotl32(x4^x9, 7)
			}

			off := blk * 64
			chunk := buf[off : off+64]
			xorU32LE(chunk, 0, x0+c0)
			xorU32LE(chunk, 4, x1+c1)
			xorU32LE(chunk, 8, x2+c2)
			xorU32LE(chunk, 12, x3+c3)
			xorU32LE(chunk, 16, x4+k0)
			xorU32LE(chunk, 20, x5+k1)
			xorU32LE(chunk, 24, x6+k2)
			xorU32LE(chunk, 28, x7+k3)
			xorU32LE(chunk, 32, x8+k4)
			xorU32LE(chunk, 36, x9+k5)
			xorU32LE(chunk, 40, x10+k6)
			xorU32LE(chunk, 44, x11+k7)
			xorU32LE(chunk, 48, x12+counter)
			xorU32LE(chunk, 52, x13+n0)
			xorU32LE(chunk, 56, x14+n1)
			xorU32LE(chunk, 60, x15+n2)

			counter++
		}
	}
}

func fnv1a(buf []byte) uint64 {
	var h uint64 = 0xcbf29ce484222325
	for _, b := range buf {
		h ^= uint64(b)
		h *= 0x00000100000001b3
	}
	return h
}

func main() {
	const blocks = 1024
	const length = blocks * 64
	const reps = 1024
	buf := make([]byte, length)
	for i := 0; i < length; i++ {
		buf[i] = byte((i*37 + 13) & 255)
	}
	var key [8]uint32
	for i := 0; i < 8; i++ {
		key[i] = 0x03020100 + uint32(i)*0x04040404
	}
	nonce := [3]uint32{0x09000000, 0x4a000000, 0x00000000}

	t0 := time.Now()
	chacha20Xor(buf, blocks, reps, &key, &nonce)
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	digest := fnv1a(buf)
	chk := int64(digest & 0x7FFFFFFFFFFFFFFF)
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chk)
}
