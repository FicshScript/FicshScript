// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package lexer

import "ficshbench/25_multimod_analytics/go_app/types"

func skipToEq(buf []byte, p int) int {
	n := len(buf)
	for p < n && buf[p] != '=' && buf[p] != '\n' {
		p++
	}
	if p < n && buf[p] == '=' {
		p++
	}
	return p
}

func parseUint(buf []byte, p int) (int, int64) {
	n := len(buf)
	var v int64
	for p < n {
		ch := buf[p]
		if ch >= '0' && ch <= '9' {
			v = v*10 + int64(ch-'0')
			p++
		} else {
			break
		}
	}
	return p, v
}

func LexLine(buf []byte, pos *int, rec *types.LogRecord) bool {
	n := len(buf)
	p := *pos
	if p >= n {
		return false
	}

	p = skipToEq(buf, p)
	p, ts := parseUint(buf, p)

	p = skipToEq(buf, p)
	svcOff := p
	for p < n && buf[p] != ' ' && buf[p] != '\n' {
		p++
	}
	svcLen := p - svcOff

	p = skipToEq(buf, p)
	p, code := parseUint(buf, p)

	p = skipToEq(buf, p)
	p, lat := parseUint(buf, p)

	p = skipToEq(buf, p)
	p, bytesVal := parseUint(buf, p)

	for p < n && buf[p] != '\n' {
		p++
	}
	if p < n && buf[p] == '\n' {
		p++
	}

	rec.Ts = ts
	rec.SvcOff = svcOff
	rec.SvcLen = svcLen
	rec.Code = code
	rec.LatUs = lat
	rec.Bytes = bytesVal
	*pos = p
	return true
}
