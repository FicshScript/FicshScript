// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package main

import (
	"fmt"
	"strconv"
	"strings"
	"time"
)

func buildJSON(nRecs int64) []byte {
	var sb strings.Builder
	sb.Grow(8 * 1024 * 1024)
	sb.WriteByte('[')
	for i := int64(0); i < nRecs; i++ {
		if i > 0 {
			sb.WriteByte(',')
		}
		val := ((i * 7919) % 200001) - 100000
		sb.WriteString(`{"id":`)
		sb.WriteString(strconv.FormatInt(i, 10))
		sb.WriteString(`,"val":`)
		sb.WriteString(strconv.FormatInt(val, 10))
		sb.WriteString(`,"tag":"item_`)
		sb.WriteString(strconv.FormatInt(i%997, 10))
		sb.WriteString(`","arr":[`)
		sb.WriteString(strconv.FormatInt(i&255, 10))
		sb.WriteByte(',')
		sb.WriteString(strconv.FormatInt((i*3)&255, 10))
		sb.WriteByte(',')
		sb.WriteString(strconv.FormatInt((i*7)&255, 10))
		sb.WriteByte(',')
		sb.WriteString(strconv.FormatInt((i*11)&255, 10))
		sb.WriteString(`]}`)
	}
	sb.WriteByte(']')
	return []byte(sb.String())
}

func fnv1a(p []byte) uint64 {
	var h uint64 = 0xcbf29ce484222325
	const prime uint64 = 0x00000100000001b3
	for _, b := range p {
		h = (h ^ uint64(b)) * prime
	}
	return h
}

//go:noinline
func parseJSONPass(data []byte, outSb []byte) (int64, []byte) {
	outSb = outSb[:0]
	n := len(data)
	var tokCnt, strAcc, numCnt, numSum int64

	i := 0
	for i < n {
		ch := data[i]
		if ch == ' ' || ch == '\n' || ch == '\r' || ch == '\t' {
			i++
			continue
		}
		if ch == '{' || ch == '}' || ch == '[' || ch == ']' || ch == ':' || ch == ',' {
			tokCnt++
			i++
		} else if ch == '"' {
			i++
			start := i
			for i < n && data[i] != '"' {
				i++
			}
			strAcc += int64(i - start)
			if i < n {
				i++
			}
		} else if ch == '-' || (ch >= '0' && ch <= '9') {
			neg := false
			if ch == '-' {
				neg = true
				i++
			}
			var v int64
			for i < n && data[i] >= '0' && data[i] <= '9' {
				v = v*10 + int64(data[i]-'0')
				i++
			}
			if neg {
				v = -v
			}
			numSum += v
			numCnt++
			if (numCnt & 63) == 0 {
				if len(outSb) > 0 {
					outSb = append(outSb, ',')
				}
				outSb = strconv.AppendInt(outSb, v, 10)
			}
		} else {
			i++
		}
	}
	h := fnv1a(outSb)
	hu := int64(h & 0x7FFFFFFFFFFFFFFF)
	return (numSum ^ ((tokCnt + strAcc) * 131) ^ hu) & 0x7FFFFFFFFFFFFFFF, outSb
}

func main() {
	doc := buildJSON(120000)
	outSb := make([]byte, 0, 131072)

	t0 := time.Now()
	var chk int64
	for rep := 0; rep < 3; rep++ {
		var r int64
		r, outSb = parseJSONPass(doc, outSb)
		chk ^= r
	}
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6
	fmt.Printf("time_ms=%.3f json_bytes=%d checksum=%d\n", dtMs, len(doc), chk)
}
