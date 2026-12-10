// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module types

pub const num_lines = 120000
pub const num_passes = 3
pub const max_svcs = 128
pub const intern_cap = 512
pub const arena_cap = 65536
pub const hist_buckets = 16

pub struct RngState {
pub mut:
	s u64
}

pub struct LogRecord {
pub mut:
	ts      i64
	svc_off int
	svc_len int
	code    i64
	lat_us  i64
	bytes   i64
}

pub struct InternTable {
pub mut:
	arena      []u8
	slots_hash []u64
	slots_off  []int
	slots_len  []int
	slots_id   []int
	cap        int
	svc_off    []int
	svc_len    []int
	num_svcs   int
	max_svcs   int
}

pub struct ServiceAgg {
pub mut:
	svc_id      int
	count       i64
	error_count i64
	sum_lat     i64
	max_lat     i64
	sum_bytes   i64
	hist        [16]i64
}

pub struct AggTable {
pub mut:
	items       []ServiceAgg
	max_svcs    int
	total_lines i64
	kept_lines  i64
}

pub fn splitmix64(mut st RngState) u64 {
	st.s += u64(0x9E3779B97F4A7C15)
	mut z := st.s
	z = (z ^ (z >> 30)) * u64(0xBF58476D1CE4E5B9)
	z = (z ^ (z >> 27)) * u64(0x94D049BB133111EB)
	return z ^ (z >> 31)
}

pub fn hash_fnv1a(p []u8, start int, len int) u64 {
	mut h := u64(0xcbf29ce484222325)
	prime := u64(0x00000100000001b3)
	end := start + len
	for i := start; i < end; i++ {
		h = (h ^ u64(p[i])) * prime
	}
	return h
}

pub fn push_i64(mut buf []u8, v i64) {
	if v == 0 {
		buf << u8(`0`)
		return
	}
	neg := v < 0
	mut u := if neg { u64(0) - u64(v) } else { u64(v) }
	mut tmp := [32]u8{}
	mut idx := 32
	for u > 0 {
		idx--
		tmp[idx] = u8(`0`) + u8(u % 10)
		u /= 10
	}
	if neg {
		idx--
		tmp[idx] = u8(`-`)
	}
	for k := idx; k < 32; k++ {
		buf << tmp[k]
	}
}
