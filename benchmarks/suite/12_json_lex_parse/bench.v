// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import strings
import time

fn build_json(n_recs i64) []u8 {
	mut sb := strings.new_builder(8 * 1024 * 1024)
	sb.write_u8(`[`)
	for i := i64(0); i < n_recs; i++ {
		if i > 0 {
			sb.write_u8(`,`)
		}
		val := ((i * 7919) % 200001) - 100000
		sb.write_string('{"id":')
		sb.write_string(i.str())
		sb.write_string(',"val":')
		sb.write_string(val.str())
		sb.write_string(',"tag":"item_')
		sb.write_string((i % 997).str())
		sb.write_string('","arr":[')
		sb.write_string((i & 255).str())
		sb.write_u8(`,`)
		sb.write_string(((i * 3) & 255).str())
		sb.write_u8(`,`)
		sb.write_string(((i * 7) & 255).str())
		sb.write_u8(`,`)
		sb.write_string(((i * 11) & 255).str())
		sb.write_string(']}')
	}
	sb.write_u8(`]`)
	return sb.str().bytes()
}

fn push_i64(mut buf []u8, v i64) {
	if v == 0 {
		buf << u8(`0`)
		return
	}
	neg := v < 0
	mut u := if neg { u64(0) - u64(v) } else { u64(v) }
	mut tmp := [32]u8{}
	mut idx := 32
	for u > 0 {
		idx--
		tmp[idx] = u8(`0`) + u8(u % 10)
		u /= 10
	}
	if neg {
		idx--
		tmp[idx] = u8(`-`)
	}
	for k := idx; k < 32; k++ {
		buf << tmp[k]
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

@[noinline]
fn parse_json_pass(data []u8, mut out_sb []u8) i64 {
	out_sb.clear()
	n := data.len
	mut tok_cnt := i64(0)
	mut str_acc := i64(0)
	mut num_cnt := i64(0)
	mut num_sum := i64(0)

	mut i := 0
	for i < n {
		ch := data[i]
		if ch == ` ` || ch == `\n` || ch == `\r` || ch == `\t` {
			i++
			continue
		}
		if ch == `{` || ch == `}` || ch == `[` || ch == `]` || ch == `:` || ch == `,` {
			tok_cnt++
			i++
		} else if ch == `"` {
			i++
			start := i
			for i < n && data[i] != `"` {
				i++
			}
			str_acc += i64(i - start)
			if i < n {
				i++
			}
		} else if ch == `-` || (ch >= `0` && ch <= `9`) {
			mut neg := false
			if ch == `-` {
				neg = true
				i++
			}
			mut v := i64(0)
			for i < n && data[i] >= `0` && data[i] <= `9` {
				v = v * 10 + i64(data[i] - `0`)
				i++
			}
			if neg {
				v = -v
			}
			num_sum += v
			num_cnt++
			if (num_cnt & 63) == 0 {
				if out_sb.len > 0 {
					out_sb << u8(`,`)
				}
				push_i64(mut out_sb, v)
			}
		} else {
			i++
		}
	}
	h := fnv1a(out_sb)
	hu := i64(h & u64(0x7FFFFFFFFFFFFFFF))
	return (num_sum ^ ((tok_cnt + str_acc) * 131) ^ hu) & i64(0x7FFFFFFFFFFFFFFF)
}

fn main() {
	doc := build_json(120000)
	mut out_sb := []u8{cap: 131072}

	sw := time.new_stopwatch()
	mut chk := i64(0)
	for _ in 0 .. 3 {
		chk ^= parse_json_pass(doc, mut out_sb)
	}
	ms := f64(sw.elapsed().nanoseconds()) / 1e6
	println('time_ms=${ms:.3f} json_bytes=${doc.len} checksum=${chk}')
}
