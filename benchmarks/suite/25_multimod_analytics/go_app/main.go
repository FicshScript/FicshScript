// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package main

import (
	"ficshbench/25_multimod_analytics/go_app/agg"
	"ficshbench/25_multimod_analytics/go_app/filter"
	"ficshbench/25_multimod_analytics/go_app/intern"
	"ficshbench/25_multimod_analytics/go_app/lexer"
	"ficshbench/25_multimod_analytics/go_app/report"
	"ficshbench/25_multimod_analytics/go_app/types"
	"fmt"
	"time"
)

func generateLogs(nLines int) []byte {
	buf := make([]byte, 0, 8*1024*1024)
	var st uint64 = 0x25A1109202612000
	codes := [8]int64{200, 200, 200, 201, 204, 400, 404, 500}
	for i := 0; i < nLines; i++ {
		r1 := types.SplitMix64(&st)
		r2 := types.SplitMix64(&st)
		ts := int64(1700000000) + int64(i)*10 + int64(r1&7)

		p := (r1 >> 4) & 1023
		var svcIdx int
		if p < 400 {
			svcIdx = int(p & 3)
		} else if p < 750 {
			svcIdx = 4 + int((p>>2)%12)
		} else {
			svcIdx = 16 + int((r1>>16)%48)
		}

		code := codes[(r2>>4)&7]
		var lat int64
		if (r2 & 31) == 0 {
			lat = 1000 + int64((r2>>20)%50000)
		} else if (r2 & 7) == 0 {
			lat = 100 + int64((r2>>20)%900)
		} else {
			lat = 5 + int64((r2>>20)%120)
		}

		var bytesVal int64
		if code != 204 {
			bytesVal = 64 + int64((r2>>36)%16384)
		}

		buf = append(buf, "ts="...)
		buf = types.PushI64(buf, ts)
		buf = append(buf, " svc=svc-"...)
		buf = append(buf, byte(48+(svcIdx/100)%10))
		buf = append(buf, byte(48+(svcIdx/10)%10))
		buf = append(buf, byte(48+svcIdx%10))
		buf = append(buf, " code="...)
		buf = types.PushI64(buf, code)
		buf = append(buf, " lat="...)
		buf = types.PushI64(buf, lat)
		buf = append(buf, " bytes="...)
		buf = types.PushI64(buf, bytesVal)
		buf = append(buf, '\n')
	}
	return buf
}

func main() {
	logBuf := generateLogs(types.NumLines)
	tbl := intern.New(types.InternCap, types.ArenaCap, types.MaxSvcs)
	aggTbl := agg.New(types.MaxSvcs)
	outBuf := make([]byte, 0, 16384)

	t0 := time.Now()
	var chk uint64
	for pass := 0; pass < types.NumPasses; pass++ {
		intern.Reset(&tbl)
		agg.Reset(&aggTbl)
		pos := 0
		var rec types.LogRecord
		for lexer.LexLine(logBuf, &pos, &rec) {
			aggTbl.TotalLines += 1
			sid := intern.InternStr(&tbl, logBuf, rec.SvcOff, rec.SvcLen)
			if sid >= 0 {
				sname := intern.Name(&tbl, sid)
				if filter.FilterRecord(&rec, sname) {
					aggTbl.KeptLines += 1
					agg.Record(&aggTbl, sid, &rec)
				}
			}
		}
		var passChk uint64
		passChk, outBuf = report.Build(&aggTbl, &tbl, outBuf)
		chk = ((chk << 7) | (chk >> 57)) ^ passChk
	}
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	finalChk := int64(chk & 0x7FFFFFFFFFFFFFFF)
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, finalChk)
}
