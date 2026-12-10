// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use crate::intern::intern_name;
use crate::types::{hash_fnv1a, push_i64, AggTable, InternTable, HIST_BUCKETS};

pub fn report_build(a: &AggTable, tbl: &InternTable, out_buf: &mut Vec<u8>) -> u64 {
    let mut order = [0i32; 128];
    let mut n_act: usize = 0;
    let n_svcs = tbl.num_svcs;
    for i in 0..n_svcs {
        if a.items[i].count > 0 {
            order[n_act] = i as i32;
            n_act += 1;
        }
    }

    for i in 1..n_act {
        let key_id = order[i];
        let key_lat = a.items[key_id as usize].sum_lat;
        let mut j = i as isize - 1;
        while j >= 0 {
            let cur_id = order[j as usize];
            let cur_lat = a.items[cur_id as usize].sum_lat;
            if cur_lat < key_lat || (cur_lat == key_lat && cur_id > key_id) {
                order[j as usize + 1] = cur_id;
                j -= 1;
            } else {
                break;
            }
        }
        order[(j + 1) as usize] = key_id;
    }

    out_buf.clear();
    let top = if n_act > 24 { 24 } else { n_act };
    for i in 0..top {
        let sid = order[i];
        let it = &a.items[sid as usize];
        let sname = intern_name(tbl, sid);
        out_buf.extend_from_slice(sname);
        out_buf.extend_from_slice(b":n=");
        push_i64(out_buf, it.count);
        out_buf.extend_from_slice(b",e=");
        push_i64(out_buf, it.error_count);
        out_buf.extend_from_slice(b",s=");
        push_i64(out_buf, it.sum_lat);
        out_buf.extend_from_slice(b",m=");
        push_i64(out_buf, it.max_lat);
        out_buf.extend_from_slice(b",b=");
        push_i64(out_buf, it.sum_bytes);
        out_buf.extend_from_slice(b",h=[");
        for b in 0..HIST_BUCKETS {
            if b > 0 {
                out_buf.push(b',');
            }
            push_i64(out_buf, it.hist[b]);
        }
        out_buf.extend_from_slice(b"]\n");
    }

    let h = hash_fnv1a(out_buf);
    h ^ ((a.total_lines as u64).wrapping_mul(0x9E3779B97F4A7C15))
        ^ ((a.kept_lines as u64) << 13)
        ^ ((n_act as u64).wrapping_mul(131))
}
