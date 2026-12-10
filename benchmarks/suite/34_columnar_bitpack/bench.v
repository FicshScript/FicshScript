// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

const col_n = 8388608
const col_chunk = 1024
const col_regions = 64
const col_passes = 3

struct RegionAgg {
mut:
	count i64
	sum   i64
	min   i64
	max   i64
}

@[inline]
fn b2i(b bool) i64 {
	return if b { i64(1) } else { i64(0) }
}

@[noinline]
fn run_columnar(ts_stream []u8, val_stream []u8, meta_col []u16, mut agg []RegionAgg) {
	mut ts_buf := [col_chunk]u64{}
	mut val_buf := [col_chunk]i64{}

	for _ in 0 .. col_passes {
		mut ts_pos := 0
		mut val_pos := 0
		mut ts_acc := u64(0)
		mut val_acc := i64(0)

		mut base := 0
		for base < col_n {
			for j in 0 .. col_chunk {
				mut v := u64(0)
				mut sh := u64(0)
				for {
					b := ts_stream[ts_pos]
					ts_pos++
					v |= u64(b & u8(0x7F)) << sh
					if (b & u8(0x80)) == 0 {
						break
					}
					sh += u64(7)
				}
				ts_acc += v
				ts_buf[j] = ts_acc
			}

			for j in 0 .. col_chunk {
				mut zz := u64(0)
				mut sh := u64(0)
				for {
					b := val_stream[val_pos]
					val_pos++
					zz |= u64(b & u8(0x7F)) << sh
					if (b & u8(0x80)) == 0 {
						break
					}
					sh += u64(7)
				}
				d := i64((zz >> 1) ^ (u64(0) - (zz & u64(1))))
				val_acc += d
				val_buf[j] = val_acc
			}

			for j in 0 .. col_chunk {
				m := u64(meta_col[base + j])
				flags := m & u64(0xF)
				cat := (m >> 4) & u64(0x3F)
				region := int((m >> 10) & u64(0x3F))
				val := val_buf[j]
				ts := ts_buf[j]

				p_flags := b2i((flags & u64(5)) == u64(1))
				p_cat := b2i(cat >= u64(8)) & b2i(cat <= u64(42))
				p_val := b2i(val > -500) & b2i(val < 5000)
				p_ts := b2i((ts & u64(3)) != u64(0))
				pass_row := p_flags & p_cat & p_val & p_ts
				mask := -pass_row

				agg[region].count += pass_row
				agg[region].sum += val & mask
				cur_min := agg[region].min
				cur_max := agg[region].max
				cmin := (val & mask) | (cur_min & (~mask))
				cmax := (val & mask) | (cur_max & (~mask))
				if cmin < cur_min {
					agg[region].min = cmin
				}
				if cmax > cur_max {
					agg[region].max = cmax
				}
			}

			base += col_chunk
		}
	}
}

fn main() {
	mut ts_stream := []u8{cap: col_n * 2}
	mut val_stream := []u8{cap: col_n * 2}
	mut meta_col := []u16{len: col_n}

	mut state := u64(0x243F6A8885A308D3)
	mut prev_val := i64(1000)

	for i in 0 .. col_n {
		state += u64(0x9E3779B97F4A7C15)
		mut z := state
		z = (z ^ (z >> 30)) * u64(0xBF58476D1CE4E5B9)
		z = (z ^ (z >> 27)) * u64(0x94D049BB133111EB)
		r := z ^ (z >> 31)

		sel := r & u64(15)
		mut ts_delta := u64(0)
		if sel == u64(0) {
			ts_delta = u64(16384) + ((r >> 8) & u64(0x7FFF))
		} else if (sel & u64(3)) == u64(0) {
			ts_delta = u64(128) + ((r >> 8) & u64(0x3FFF))
		} else {
			ts_delta = u64(1) + ((r >> 8) & u64(0x7E))
		}

		mut tv := ts_delta
		for {
			b := u8(tv & u64(0x7F))
			tv >>= 7
			if tv == u64(0) {
				ts_stream << b
				break
			}
			ts_stream << b | u8(0x80)
		}

		mut cur_val := i64(0)
		if ((r >> 20) & u64(7)) == u64(0) {
			cur_val = i64((r >> 23) % u64(16000)) - i64(1500)
		} else {
			cur_val = prev_val + i64((r >> 23) % u64(120)) - i64(60)
		}
		if cur_val < -2000 || cur_val > 15000 {
			cur_val = i64((r >> 32) % u64(6000)) - i64(1000)
		}
		vdelta := cur_val - prev_val
		prev_val = cur_val

		uv := u64(vdelta)
		neg := if vdelta < 0 { ~u64(0) } else { u64(0) }
		mut zz := (uv << 1) ^ neg
		for {
			b := u8(zz & u64(0x7F))
			zz >>= 7
			if zz == u64(0) {
				val_stream << b
				break
			}
			val_stream << b | u8(0x80)
		}

		flags := u16((r >> 40) & u64(0xF))
		cat := u16((r >> 44) & u64(0x3F))
		region := u16((r >> 50) & u64(0x3F))
		meta_col[i] = (flags & u16(0xF)) | ((cat & u16(0x3F)) << 4) | ((region & u16(0x3F)) << 10)
	}

	mut agg := []RegionAgg{len: col_regions}
	for r in 0 .. col_regions {
		agg[r].min = i64(0x7FFFFFFFFFFFFFFF)
		agg[r].max = -i64(0x7FFFFFFFFFFFFFFF) - 1
	}

	sw := time.new_stopwatch()
	run_columnar(ts_stream, val_stream, meta_col, mut agg)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	mut chk_acc := u64(0x9E3779B97F4A7C15)
	for r in 0 .. col_regions {
		chk_acc ^= u64(agg[r].count) * u64(0xBF58476D1CE4E5B9)
		chk_acc = (chk_acc << 11) | (chk_acc >> 53)
		chk_acc ^= u64(agg[r].sum) * u64(0x94D049BB133111EB)
		chk_acc = (chk_acc << 7) | (chk_acc >> 57)
		chk_acc ^= u64(agg[r].min)
		chk_acc ^= u64(agg[r].max) << 13
	}
	chk := i64(chk_acc & u64(0x7FFFFFFFFFFFFFFF))
	println('time_ms=${ms:.3f} checksum=${chk}')
}
