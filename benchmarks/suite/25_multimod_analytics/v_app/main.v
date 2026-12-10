// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time
import types
import lexer
import intern
import filter
import agg
import report

fn push_str(mut buf []u8, s string) {
	for i := 0; i < s.len; i++ {
		buf << s[i]
	}
}

fn generate_logs(n_lines int) []u8 {
	mut buf := []u8{cap: 8 * 1024 * 1024}
	mut st := types.RngState{
		s: u64(0x25A1109202612000)
	}
	codes := [i64(200), 200, 200, 201, 204, 400, 404, 500]
	for i := 0; i < n_lines; i++ {
		r1 := types.splitmix64(mut st)
		r2 := types.splitmix64(mut st)
		ts := i64(1700000000) + i64(i) * 10 + i64(r1 & 7)

		p := (r1 >> 4) & 1023
		mut svc_idx := 0
		if p < 400 {
			svc_idx = int(p & 3)
		} else if p < 750 {
			svc_idx = 4 + int((p >> 2) % 12)
		} else {
			svc_idx = 16 + int((r1 >> 16) % 48)
		}

		code := codes[int((r2 >> 4) & 7)]
		mut lat := i64(0)
		if (r2 & 31) == 0 {
			lat = 1000 + i64((r2 >> 20) % 50000)
		} else if (r2 & 7) == 0 {
			lat = 100 + i64((r2 >> 20) % 900)
		} else {
			lat = 5 + i64((r2 >> 20) % 120)
		}

		mut bytes_val := i64(0)
		if code != 204 {
			bytes_val = 64 + i64((r2 >> 36) % 16384)
		}

		push_str(mut buf, 'ts=')
		types.push_i64(mut buf, ts)
		push_str(mut buf, ' svc=svc-')
		buf << u8(48 + (svc_idx / 100) % 10)
		buf << u8(48 + (svc_idx / 10) % 10)
		buf << u8(48 + svc_idx % 10)
		push_str(mut buf, ' code=')
		types.push_i64(mut buf, code)
		push_str(mut buf, ' lat=')
		types.push_i64(mut buf, lat)
		push_str(mut buf, ' bytes=')
		types.push_i64(mut buf, bytes_val)
		buf << u8(`\n`)
	}
	return buf
}

fn main() {
	log_buf := generate_logs(types.num_lines)
	mut tbl := intern.new_table(types.intern_cap, types.arena_cap, types.max_svcs)
	mut agg_tbl := agg.new_table(types.max_svcs)
	mut out_buf := []u8{cap: 16384}

	sw := time.new_stopwatch()
	mut chk := u64(0)
	for _ in 0 .. types.num_passes {
		intern.reset_table(mut tbl)
		agg.reset_table(mut agg_tbl)
		mut pos := lexer.LexPos{
			p: 0
		}
		mut rec := types.LogRecord{}
		for lexer.lex_line(log_buf, mut pos, mut rec) {
			agg_tbl.total_lines += 1
			sid := intern.intern_str(mut tbl, log_buf, rec.svc_off, rec.svc_len)
			if sid >= 0 {
				if filter.filter_record(&rec, tbl.arena, tbl.svc_off[sid], tbl.svc_len[sid]) {
					agg_tbl.kept_lines += 1
					agg.record(mut agg_tbl, sid, &rec)
				}
			}
		}
		pass_chk := report.build(&agg_tbl, &tbl, mut out_buf)
		chk = ((chk << 7) | (chk >> 57)) ^ pass_chk
	}
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	final_chk := i64(chk & u64(0x7FFFFFFFFFFFFFFF))
	println('time_ms=${ms:.3f} checksum=${final_chk}')
}
