// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

@[noinline]
fn run_hashes(buf []u8, reps int, crc_tbl []u32) u64 {
	mut acc := u64(0)
	prime := u64(0x00000100000001b3)
	for _ in 0 .. reps {
		mut h := u64(0xcbf29ce484222325)
		mut crc := u32(0xFFFFFFFF)
		for b in buf {
			h = (h ^ u64(b)) * prime
			idx := int((crc ^ u32(b)) & u32(0xFF))
			crc = (crc >> 8) ^ crc_tbl[idx]
		}
		acc ^= h ^ u64(crc ^ u32(0xFFFFFFFF))
	}
	return acc
}

fn main() {
	length := 65536
	reps := 2001
	mut buf := []u8{len: length}
	mut tbl := []u32{len: 256}

	for i in 0 .. length {
		buf[i] = u8((i * 31 + 17) & 255)
	}
	for i in 0 .. 256 {
		mut c := u32(i)
		for _ in 0 .. 8 {
			if (c & 1) != 0 {
				c = (c >> 1) ^ u32(0xEDB88320)
			} else {
				c = c >> 1
			}
		}
		tbl[i] = c
	}

	sw := time.new_stopwatch()
	digest := run_hashes(buf, reps, tbl)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	chk := i64(digest & u64(0x7FFFFFFFFFFFFFFF))
	println('time_ms=${ms:.3f} checksum=${chk}')
}
