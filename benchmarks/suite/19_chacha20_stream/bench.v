// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

@[inline]
fn rotl32(v u32, n u32) u32 {
	return (v << n) | (v >> (u32(32) - n))
}

@[inline]
fn xor_u32_le(mut dst []u8, off int, v u32) {
	dst[off] ^= u8(v & u32(0xFF))
	dst[off + 1] ^= u8((v >> 8) & u32(0xFF))
	dst[off + 2] ^= u8((v >> 16) & u32(0xFF))
	dst[off + 3] ^= u8((v >> 24) & u32(0xFF))
}

@[noinline]
fn chacha20_xor(mut buf []u8, blocks int, reps int, key []u32, nonce []u32) {
	c0 := u32(0x61707865)
	c1 := u32(0x3320646e)
	c2 := u32(0x79622d32)
	c3 := u32(0x6b206574)
	k0 := key[0]
	k1 := key[1]
	k2 := key[2]
	k3 := key[3]
	k4 := key[4]
	k5 := key[5]
	k6 := key[6]
	k7 := key[7]
	n0 := nonce[0]
	n1 := nonce[1]
	n2 := nonce[2]

	mut counter := u32(1)
	for _ in 0 .. reps {
		for blk in 0 .. blocks {
			mut x0 := c0
			mut x1 := c1
			mut x2 := c2
			mut x3 := c3
			mut x4 := k0
			mut x5 := k1
			mut x6 := k2
			mut x7 := k3
			mut x8 := k4
			mut x9 := k5
			mut x10 := k6
			mut x11 := k7
			mut x12 := counter
			mut x13 := n0
			mut x14 := n1
			mut x15 := n2

			for _ in 0 .. 10 {
				x0 += x4; x12 = rotl32(x12 ^ x0, 16)
				x8 += x12; x4 = rotl32(x4 ^ x8, 12)
				x0 += x4; x12 = rotl32(x12 ^ x0, 8)
				x8 += x12; x4 = rotl32(x4 ^ x8, 7)

				x1 += x5; x13 = rotl32(x13 ^ x1, 16)
				x9 += x13; x5 = rotl32(x5 ^ x9, 12)
				x1 += x5; x13 = rotl32(x13 ^ x1, 8)
				x9 += x13; x5 = rotl32(x5 ^ x9, 7)

				x2 += x6; x14 = rotl32(x14 ^ x2, 16)
				x10 += x14; x6 = rotl32(x6 ^ x10, 12)
				x2 += x6; x14 = rotl32(x14 ^ x2, 8)
				x10 += x14; x6 = rotl32(x6 ^ x10, 7)

				x3 += x7; x15 = rotl32(x15 ^ x3, 16)
				x11 += x15; x7 = rotl32(x7 ^ x11, 12)
				x3 += x7; x15 = rotl32(x15 ^ x3, 8)
				x11 += x15; x7 = rotl32(x7 ^ x11, 7)

				x0 += x5; x15 = rotl32(x15 ^ x0, 16)
				x10 += x15; x5 = rotl32(x5 ^ x10, 12)
				x0 += x5; x15 = rotl32(x15 ^ x0, 8)
				x10 += x15; x5 = rotl32(x5 ^ x10, 7)

				x1 += x6; x12 = rotl32(x12 ^ x1, 16)
				x11 += x12; x6 = rotl32(x6 ^ x11, 12)
				x1 += x6; x12 = rotl32(x12 ^ x1, 8)
				x11 += x12; x6 = rotl32(x6 ^ x11, 7)

				x2 += x7; x13 = rotl32(x13 ^ x2, 16)
				x8 += x13; x7 = rotl32(x7 ^ x8, 12)
				x2 += x7; x13 = rotl32(x13 ^ x2, 8)
				x8 += x13; x7 = rotl32(x7 ^ x8, 7)

				x3 += x4; x14 = rotl32(x14 ^ x3, 16)
				x9 += x14; x4 = rotl32(x4 ^ x9, 12)
				x3 += x4; x14 = rotl32(x14 ^ x3, 8)
				x9 += x14; x4 = rotl32(x4 ^ x9, 7)
			}

			off := blk * 64
			xor_u32_le(mut buf, off, x0 + c0)
			xor_u32_le(mut buf, off + 4, x1 + c1)
			xor_u32_le(mut buf, off + 8, x2 + c2)
			xor_u32_le(mut buf, off + 12, x3 + c3)
			xor_u32_le(mut buf, off + 16, x4 + k0)
			xor_u32_le(mut buf, off + 20, x5 + k1)
			xor_u32_le(mut buf, off + 24, x6 + k2)
			xor_u32_le(mut buf, off + 28, x7 + k3)
			xor_u32_le(mut buf, off + 32, x8 + k4)
			xor_u32_le(mut buf, off + 36, x9 + k5)
			xor_u32_le(mut buf, off + 40, x10 + k6)
			xor_u32_le(mut buf, off + 44, x11 + k7)
			xor_u32_le(mut buf, off + 48, x12 + counter)
			xor_u32_le(mut buf, off + 52, x13 + n0)
			xor_u32_le(mut buf, off + 56, x14 + n1)
			xor_u32_le(mut buf, off + 60, x15 + n2)

			counter++
		}
	}
}

fn fnv1a(buf []u8) u64 {
	mut h := u64(0xcbf29ce484222325)
	for b in buf {
		h ^= u64(b)
		h *= u64(0x00000100000001b3)
	}
	return h
}

fn main() {
	blocks := 1024
	length := blocks * 64
	reps := 1024
	mut buf := []u8{len: length}
	for i in 0 .. length {
		buf[i] = u8((i * 37 + 13) & 255)
	}
	mut key := []u32{len: 8}
	for i in 0 .. 8 {
		key[i] = u32(0x03020100) + u32(i) * u32(0x04040404)
	}
	nonce := [u32(0x09000000), u32(0x4a000000), u32(0x00000000)]

	sw := time.new_stopwatch()
	chacha20_xor(mut buf, blocks, reps, key, nonce)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	digest := fnv1a(buf)
	chk := i64(digest & u64(0x7FFFFFFFFFFFFFFF))
	println('time_ms=${ms:.3f} checksum=${chk}')
}
