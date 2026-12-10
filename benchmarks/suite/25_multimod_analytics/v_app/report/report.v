// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module report

import types

fn push_str(mut buf []u8, s string) {
	for i := 0; i < s.len; i++ {
		buf << s[i]
	}
}

pub fn build(a &types.AggTable, tbl &types.InternTable, mut out_buf []u8) u64 {
	mut order := [128]int{}
	mut n_act := 0
	for i := 0; i < tbl.num_svcs; i++ {
		if a.items[i].count > 0 {
			order[n_act] = i
			n_act++
		}
	}

	for i := 1; i < n_act; i++ {
		key_id := order[i]
		key_lat := a.items[key_id].sum_lat
		mut j := i - 1
		for j >= 0 {
			cur_id := order[j]
			cur_lat := a.items[cur_id].sum_lat
			if cur_lat < key_lat || (cur_lat == key_lat && cur_id > key_id) {
				order[j + 1] = cur_id
				j--
			} else {
				break
			}
		}
		order[j + 1] = key_id
	}

	out_buf.clear()
	top := if n_act > 24 { 24 } else { n_act }
	for i := 0; i < top; i++ {
		sid := order[i]
		it := &a.items[sid]
		soff := tbl.svc_off[sid]
		slen := tbl.svc_len[sid]
		for k := 0; k < slen; k++ {
			out_buf << tbl.arena[soff + k]
		}
		push_str(mut out_buf, ':n=')
		types.push_i64(mut out_buf, it.count)
		push_str(mut out_buf, ',e=')
		types.push_i64(mut out_buf, it.error_count)
		push_str(mut out_buf, ',s=')
		types.push_i64(mut out_buf, it.sum_lat)
		push_str(mut out_buf, ',m=')
		types.push_i64(mut out_buf, it.max_lat)
		push_str(mut out_buf, ',b=')
		types.push_i64(mut out_buf, it.sum_bytes)
		push_str(mut out_buf, ',h=[')
		for b := 0; b < types.hist_buckets; b++ {
			if b > 0 {
				out_buf << u8(`,`)
			}
			types.push_i64(mut out_buf, it.hist[b])
		}
		push_str(mut out_buf, ']\n')
	}

	h := types.hash_fnv1a(out_buf, 0, out_buf.len)
	return h ^ (u64(a.total_lines) * u64(0x9E3779B97F4A7C15)) ^ (u64(a.kept_lines) << 13) ^ (u64(n_act) * 131)
}
