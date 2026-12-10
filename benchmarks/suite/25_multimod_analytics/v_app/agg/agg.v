// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module agg

import types

pub fn new_table(max_svcs int) types.AggTable {
	mut items := []types.ServiceAgg{len: max_svcs}
	for i := 0; i < max_svcs; i++ {
		items[i].svc_id = i
	}
	return types.AggTable{
		items: items
		max_svcs: max_svcs
		total_lines: 0
		kept_lines: 0
	}
}

pub fn reset_table(mut a types.AggTable) {
	for i := 0; i < a.max_svcs; i++ {
		a.items[i] = types.ServiceAgg{
			svc_id: i
		}
	}
	a.total_lines = 0
	a.kept_lines = 0
}

pub fn record(mut a types.AggTable, svc_id int, rec &types.LogRecord) {
	a.items[svc_id].count += 1
	if rec.code >= 400 {
		a.items[svc_id].error_count += 1
	}
	a.items[svc_id].sum_lat += rec.lat_us
	if rec.lat_us > a.items[svc_id].max_lat {
		a.items[svc_id].max_lat = rec.lat_us
	}
	a.items[svc_id].sum_bytes += rec.bytes

	mut v := rec.lat_us
	mut b := 0
	for b < 15 && v > 1 {
		v >>= 1
		b++
	}
	a.items[svc_id].hist[b] += 1
}
