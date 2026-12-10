// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package report

import (
	"ficshbench/25_multimod_analytics/go_app/intern"
	"ficshbench/25_multimod_analytics/go_app/types"
)

func Build(a *types.AggTable, tbl *types.InternTable, outBuf []byte) (uint64, []byte) {
	var order [128]int32
	nAct := 0
	for i := 0; i < tbl.NumSvcs; i++ {
		if a.Items[i].Count > 0 {
			order[nAct] = int32(i)
			nAct++
		}
	}

	for i := 1; i < nAct; i++ {
		keyID := order[i]
		keyLat := a.Items[keyID].SumLat
		j := i - 1
		for j >= 0 {
			curID := order[j]
			curLat := a.Items[curID].SumLat
			if curLat < keyLat || (curLat == keyLat && curID > keyID) {
				order[j+1] = curID
				j--
			} else {
				break
			}
		}
		order[j+1] = keyID
	}

	outBuf = outBuf[:0]
	top := nAct
	if top > 24 {
		top = 24
	}
	for i := 0; i < top; i++ {
		sid := order[i]
		it := &a.Items[sid]
		sname := intern.Name(tbl, sid)
		outBuf = append(outBuf, sname...)
		outBuf = append(outBuf, ":n="...)
		outBuf = types.PushI64(outBuf, it.Count)
		outBuf = append(outBuf, ",e="...)
		outBuf = types.PushI64(outBuf, it.ErrorCount)
		outBuf = append(outBuf, ",s="...)
		outBuf = types.PushI64(outBuf, it.SumLat)
		outBuf = append(outBuf, ",m="...)
		outBuf = types.PushI64(outBuf, it.MaxLat)
		outBuf = append(outBuf, ",b="...)
		outBuf = types.PushI64(outBuf, it.SumBytes)
		outBuf = append(outBuf, ",h=["...)
		for b := 0; b < types.HistBuckets; b++ {
			if b > 0 {
				outBuf = append(outBuf, ',')
			}
			outBuf = types.PushI64(outBuf, it.Hist[b])
		}
		outBuf = append(outBuf, "]\n"...)
	}

	h := types.HashFNV1a(outBuf)
	chk := h ^ (uint64(a.TotalLines) * 0x9E3779B97F4A7C15) ^ (uint64(a.KeptLines) << 13) ^ (uint64(nAct) * 131)
	return chk, outBuf
}
