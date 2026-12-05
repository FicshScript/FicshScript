// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

@[noinline]
fn lz77_compress(src []u8, n int, mut dst []u8, mut head []i32) int {
	for i := 0; i < 4096; i++ {
		head[i] = -1
	}
	mut pos := 0
	mut out_pos := 0
	for pos < n {
		flag_pos := out_pos
		out_pos++
		mut flags := u32(0)
		for bit := 0; bit < 8 && pos < n; bit++ {
			mut matched := false
			if pos + 3 <= n {
				b0 := u32(src[pos])
				b1 := u32(src[pos + 1])
				b2 := u32(src[pos + 2])
				h := ((b0 << 10) ^ (b1 << 5) ^ b2) & 4095
				cand := int(head[h])
				head[h] = i32(pos)
				if cand >= 0 {
					dist := pos - cand
					if dist >= 1 && dist <= 4096 {
						mut max_len := n - pos
						if max_len > 18 {
							max_len = 18
						}
						mut mlen := 0
						for mlen < max_len && src[cand + mlen] == src[pos + mlen] {
							mlen++
						}
						if mlen >= 3 {
							tok := u32(((dist - 1) << 4) | (mlen - 3))
							dst[out_pos] = u8(tok & 255)
							dst[out_pos + 1] = u8((tok >> 8) & 255)
							out_pos += 2
							flags |= u32(1) << u32(bit)
							pos += mlen
							matched = true
						}
					}
				}
			}
			if !matched {
				dst[out_pos] = src[pos]
				out_pos++
				pos++
			}
		}
		dst[flag_pos] = u8(flags)
	}
	return out_pos
}

@[noinline]
fn lz77_decompress(comp []u8, mut out []u8, n int) {
	mut ip := 0
	mut op := 0
	for op < n {
		flags := u32(comp[ip])
		ip++
		for bit := 0; bit < 8 && op < n; bit++ {
			if (flags & (u32(1) << u32(bit))) == 0 {
				out[op] = comp[ip]
				op++
				ip++
			} else {
				tok := int(comp[ip]) | (int(comp[ip + 1]) << 8)
				ip += 2
				dist := (tok >> 4) + 1
				mlen := (tok & 15) + 3
				base := op - dist
				for k := 0; k < mlen; k++ {
					out[op + k] = out[base + k]
				}
				op += mlen
			}
		}
	}
}

fn fnv1a(p []u8) u64 {
	mut h := u64(0xcbf29ce484222325)
	prime := u64(0x00000100000001b3)
	for b in p {
		h = (h ^ u64(b)) * prime
	}
	return h
}

fn main() {
	n := 4194304
	dst_cap := n + (n / 4) + 256
	mut src := []u8{len: n}
	mut comp := []u8{len: dst_cap}
	mut out := []u8{len: n}
	mut head := []i32{len: 4096}

	mut dict := []u8{len: 256}
	mut st := u64(0x9E3779B97F4A7C15)
	for i := 0; i < 256; i++ {
		st ^= st << 13; st ^= st >> 7; st ^= st << 17
		dict[i] = u8(32 + (st & 63))
	}
	mut p := 0
	for p < n {
		st ^= st << 13; st ^= st >> 7; st ^= st << 17
		if (st & 3) != 0 {
			slot := int((st >> 4) & 15) * 16
			for k := 0; k < 16 && p < n; k++ {
				src[p] = dict[slot + k]
				p++
			}
		} else {
			for k := 0; k < 16 && p < n; k++ {
				st ^= st << 13; st ^= st >> 7; st ^= st << 17
				src[p] = u8(65 + (st % 26))
				p++
			}
		}
	}

	sw := time.new_stopwatch()
	mut comp_len := 0
	for _ in 0 .. 2 {
		comp_len = lz77_compress(src, n, mut comp, mut head)
		lz77_decompress(comp, mut out, n)
	}
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	h := fnv1a(out)
	chk := i64((h ^ u64(comp_len)) & u64(0x7FFFFFFFFFFFFFFF))
	println('time_ms=${ms:.3f} comp_bytes=${comp_len} checksum=${chk}')
}
