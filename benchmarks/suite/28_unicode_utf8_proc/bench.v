// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

@[inline]
fn splitmix64(mut st &u64) u64 {
	unsafe {
		*st += u64(0x9E3779B97F4A7C15)
		mut z := *st
		z = (z ^ (z >> 30)) * u64(0xBF58476D1CE4E5B9)
		z = (z ^ (z >> 27)) * u64(0x94D049BB133111EB)
		return z ^ (z >> 31)
	}
}

@[inline]
fn encode_cp(mut buf []u8, pos int, cp u32) int {
	if cp < 0x80 {
		buf[pos] = u8(cp)
		return pos + 1
	} else if cp < 0x800 {
		buf[pos] = u8(u32(0xC0) | (cp >> 6))
		buf[pos + 1] = u8(u32(0x80) | (cp & u32(0x3F)))
		return pos + 2
	} else if cp < 0x10000 {
		buf[pos] = u8(u32(0xE0) | (cp >> 12))
		buf[pos + 1] = u8(u32(0x80) | ((cp >> 6) & u32(0x3F)))
		buf[pos + 2] = u8(u32(0x80) | (cp & u32(0x3F)))
		return pos + 3
	} else {
		buf[pos] = u8(u32(0xF0) | (cp >> 18))
		buf[pos + 1] = u8(u32(0x80) | ((cp >> 12) & u32(0x3F)))
		buf[pos + 2] = u8(u32(0x80) | ((cp >> 6) & u32(0x3F)))
		buf[pos + 3] = u8(u32(0x80) | (cp & u32(0x3F)))
		return pos + 4
	}
}

fn generate_utf8_corpus(mut buf []u8, target_bytes int) int {
	mut st := u64(0x285554463850524F)
	mut pos := 0
	limit := target_bytes - 4
	for pos < limit {
		r := splitmix64(mut &st)
		cat := r % 100
		r2 := r >> 8
		mut cp := u32(0x20)
		if cat < 45 {
			sub := r2 % 100
			v := r2 >> 8
			if sub < 18 {
				s := sub % 8
				if s < 3 {
					cp = u32(0x20)
				} else if s == 3 {
					cp = u32(0x2C)
				} else if s == 4 {
					cp = u32(0x2E)
				} else if s == 5 {
					cp = u32(0x2D)
				} else if s == 6 {
					cp = u32(0x3A)
				} else {
					cp = u32(0x0A)
				}
			} else if sub < 55 {
				cp = u32(0x41) + u32(v % 26)
			} else if sub < 88 {
				cp = u32(0x61) + u32(v % 26)
			} else {
				cp = u32(0x30) + u32(v % 10)
			}
		} else if cat < 65 {
			script := (r2 >> 4) % 6
			v := r2 >> 8
			if script == 0 {
				cp = u32(0xC0) + u32(v % 23)
			} else if script == 1 {
				cp = u32(0xE0) + u32(v % 23)
			} else if script == 2 {
				idx := u32(v % 26)
				cp = if idx < 17 { u32(0x391) + idx } else { u32(0x3A3) + (idx - 17) }
			} else if script == 3 {
				idx := u32(v % 26)
				cp = if idx < 17 { u32(0x3B1) + idx } else { u32(0x3C3) + (idx - 17) }
			} else if script == 4 {
				cp = u32(0x410) + u32(v % 32)
			} else {
				cp = u32(0x430) + u32(v % 32)
			}
		} else if cat < 90 {
			sel := r2 & 7
			v := r2 >> 8
			if sel == 0 {
				cp = u32(0x2010) + u32(v % 24)
			} else if sel == 1 {
				cp = u32(0x2190) + u32(v % 80)
			} else {
				cp = u32(0x4E00) + u32(v % 20902)
			}
		} else {
			v := r2 >> 8
			if (r2 & 1) == 0 {
				cp = u32(0x1F600) + u32(v % 80)
			} else {
				cp = u32(0x1D400) + u32(v % 512)
			}
		}
		pos = encode_cp(mut buf, pos, cp)
	}
	return pos
}

fn hash_fnv1a(p []u8, len int) u64 {
	mut h := u64(0xcbf29ce484222325)
	prime := u64(0x00000100000001b3)
	for i := 0; i < len; i++ {
		h = (h ^ u64(p[i])) * prime
	}
	return h
}

@[noinline]
fn process_utf8(in_buf []u8, in_len int, mut out_buf []u8) u64 {
	mut i := 0
	mut o := 0
	mut total_cp := u64(0)
	mut words := u64(0)
	mut c1 := u64(0)
	mut c2 := u64(0)
	mut c3 := u64(0)
	mut c4 := u64(0)
	mut in_word := false

	for i < in_len {
		b0 := u32(in_buf[i])
		mut cp := u32(0)
		if b0 < 0x80 {
			cp = b0
			i += 1
			c1 += 1
		} else if (b0 & u32(0xE0)) == u32(0xC0) {
			if i + 1 >= in_len || b0 < 0xC2 {
				return u64(0)
			}
			b1 := u32(in_buf[i + 1])
			if (b1 & u32(0xC0)) != u32(0x80) {
				return u64(0)
			}
			cp = ((b0 & u32(0x1F)) << 6) | (b1 & u32(0x3F))
			i += 2
			c2 += 1
		} else if (b0 & u32(0xF0)) == u32(0xE0) {
			if i + 2 >= in_len {
				return u64(0)
			}
			b1 := u32(in_buf[i + 1])
			b2 := u32(in_buf[i + 2])
			if (b1 & u32(0xC0)) != u32(0x80) || (b2 & u32(0xC0)) != u32(0x80) {
				return u64(0)
			}
			if (b0 == u32(0xE0) && b1 < u32(0xA0)) || (b0 == u32(0xED) && b1 >= u32(0xA0)) {
				return u64(0)
			}
			cp = ((b0 & u32(0x0F)) << 12) | ((b1 & u32(0x3F)) << 6) | (b2 & u32(0x3F))
			i += 3
			c3 += 1
		} else if (b0 & u32(0xF8)) == u32(0xF0) {
			if i + 3 >= in_len || b0 > 0xF4 {
				return u64(0)
			}
			b1 := u32(in_buf[i + 1])
			b2 := u32(in_buf[i + 2])
			b3 := u32(in_buf[i + 3])
			if (b1 & u32(0xC0)) != u32(0x80) || (b2 & u32(0xC0)) != u32(0x80)
				|| (b3 & u32(0xC0)) != u32(0x80) {
				return u64(0)
			}
			if (b0 == u32(0xF0) && b1 < u32(0x90)) || (b0 == u32(0xF4) && b1 > u32(0x8F)) {
				return u64(0)
			}
			cp = ((b0 & u32(0x07)) << 18) | ((b1 & u32(0x3F)) << 12) | ((b2 & u32(0x3F)) << 6) | (b3 & u32(0x3F))
			i += 4
			c4 += 1
		} else {
			return u64(0)
		}

		if cp >= 0x41 && cp <= 0x5A {
			cp += 32
		} else if (cp >= 0xC0 && cp <= 0xD6) || (cp >= 0xD8 && cp <= 0xDE) {
			cp += 32
		} else if (cp >= 0x391 && cp <= 0x3A1) || (cp >= 0x3A3 && cp <= 0x3AB) {
			cp += 32
		} else if cp >= 0x410 && cp <= 0x42F {
			cp += 32
		}

		total_cp += 1
		is_word := (cp >= 0x61 && cp <= 0x7A) || (cp >= 0x30 && cp <= 0x39) || cp == 0x5F
			|| (cp >= 0xC0 && cp <= 0x24F) || (cp >= 0x370 && cp <= 0x4FF)
			|| (cp >= 0x4E00 && cp <= 0x9FFF) || cp >= 0x10000
		if is_word && !in_word {
			words += 1
		}
		in_word = is_word

		o = encode_cp(mut out_buf, o, cp)
	}

	h := hash_fnv1a(out_buf, o)
	return h ^ (total_cp * u64(0x9E3779B97F4A7C15)) ^ (words << 17) ^ (c1 * 31 + c2 * 131 + c3 * 1313 + c4 * 13131)
}

fn main() {
	target := 16 * 1024 * 1024
	mut in_buf := []u8{len: target}
	mut out_buf := []u8{len: target + 64}
	in_len := generate_utf8_corpus(mut in_buf, target)

	sw := time.new_stopwatch()
	mut chk := u64(0)
	for _ in 0 .. 3 {
		step := process_utf8(in_buf, in_len, mut out_buf)
		chk = ((chk << 5) | (chk >> 59)) ^ step
	}
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	final_chk := i64(chk & u64(0x7FFFFFFFFFFFFFFF))
	println('time_ms=${ms:.3f} checksum=${final_chk}')
}
