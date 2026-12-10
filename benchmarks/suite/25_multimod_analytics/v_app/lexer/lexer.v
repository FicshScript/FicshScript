// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module lexer

import types

pub struct LexPos {
pub mut:
	p int
}

@[inline]
fn skip_to_eq(buf []u8, len int, p_in int) int {
	mut p := p_in
	for p < len && buf[p] != `=` && buf[p] != `\n` {
		p++
	}
	if p < len && buf[p] == `=` {
		p++
	}
	return p
}

@[inline]
fn parse_uint(buf []u8, len int, p_in int) (int, i64) {
	mut p := p_in
	mut v := i64(0)
	for p < len {
		ch := buf[p]
		if ch >= `0` && ch <= `9` {
			v = v * 10 + i64(ch - `0`)
			p++
		} else {
			break
		}
	}
	return p, v
}

pub fn lex_line(buf []u8, mut pos LexPos, mut rec types.LogRecord) bool {
	len := buf.len
	mut p := pos.p
	if p >= len {
		return false
	}

	p = skip_to_eq(buf, len, p)
	p1, ts := parse_uint(buf, len, p)

	p = skip_to_eq(buf, len, p1)
	svc_off := p
	for p < len && buf[p] != ` ` && buf[p] != `\n` {
		p++
	}
	svc_len := p - svc_off

	p = skip_to_eq(buf, len, p)
	p2, code := parse_uint(buf, len, p)

	p = skip_to_eq(buf, len, p2)
	p3, lat := parse_uint(buf, len, p)

	p = skip_to_eq(buf, len, p3)
	p4, bytes_val := parse_uint(buf, len, p)

	mut pend := p4
	for pend < len && buf[pend] != `\n` {
		pend++
	}
	if pend < len && buf[pend] == `\n` {
		pend++
	}

	rec.ts = ts
	rec.svc_off = svc_off
	rec.svc_len = svc_len
	rec.code = code
	rec.lat_us = lat
	rec.bytes = bytes_val
	pos.p = pend
	return true
}
