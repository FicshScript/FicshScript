// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package agg

import "ficshbench/25_multimod_analytics/go_app/types"

func New(maxSvcs int) types.AggTable {
	items := make([]types.ServiceAgg, maxSvcs)
	for i := 0; i < maxSvcs; i++ {
		items[i].SvcID = int32(i)
	}
	return types.AggTable{
		Items:   items,
		MaxSvcs: maxSvcs,
	}
}

func Reset(a *types.AggTable) {
	for i := 0; i < a.MaxSvcs; i++ {
		a.Items[i] = types.ServiceAgg{SvcID: int32(i)}
	}
	a.TotalLines = 0
	a.KeptLines = 0
}

func Record(a *types.AggTable, svcID int32, rec *types.LogRecord) {
	it := &a.Items[svcID]
	it.Count += 1
	if rec.Code >= 400 {
		it.ErrorCount += 1
	}
	it.SumLat += rec.LatUs
	if rec.LatUs > it.MaxLat {
		it.MaxLat = rec.LatUs
	}
	it.SumBytes += rec.Bytes

	v := rec.LatUs
	b := 0
	for b < 15 && v > 1 {
		v >>= 1
		b++
	}
	it.Hist[b] += 1
}
