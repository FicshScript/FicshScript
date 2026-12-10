// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use crate::types::{AggTable, LogRecord, ServiceAgg};

pub fn agg_new(max_svcs: usize) -> AggTable {
    let mut items = vec![ServiceAgg::default(); max_svcs];
    for i in 0..max_svcs {
        items[i].svc_id = i as i32;
    }
    AggTable {
        items,
        max_svcs,
        total_lines: 0,
        kept_lines: 0,
    }
}

pub fn agg_reset(a: &mut AggTable) {
    for i in 0..a.max_svcs {
        a.items[i] = ServiceAgg::default();
        a.items[i].svc_id = i as i32;
    }
    a.total_lines = 0;
    a.kept_lines = 0;
}

pub fn agg_record(a: &mut AggTable, svc_id: i32, rec: &LogRecord) {
    let it = &mut a.items[svc_id as usize];
    it.count += 1;
    if rec.code >= 400 {
        it.error_count += 1;
    }
    it.sum_lat += rec.lat_us;
    if rec.lat_us > it.max_lat {
        it.max_lat = rec.lat_us;
    }
    it.sum_bytes += rec.bytes;

    let mut v = rec.lat_us;
    let mut b: usize = 0;
    while b < 15 && v > 1 {
        v >>= 1;
        b += 1;
    }
    it.hist[b] += 1;
}
