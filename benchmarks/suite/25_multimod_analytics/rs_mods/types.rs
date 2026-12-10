// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

pub const NUM_LINES: usize = 120000;
pub const NUM_PASSES: usize = 3;
pub const MAX_SVCS: usize = 128;
pub const INTERN_CAP: usize = 512;
pub const ARENA_CAP: usize = 65536;
pub const HIST_BUCKETS: usize = 16;

#[derive(Clone, Copy, Default)]
pub struct LogRecord {
    pub ts: i64,
    pub svc_off: usize,
    pub svc_len: usize,
    pub code: i64,
    pub lat_us: i64,
    pub bytes: i64,
}

pub struct InternTable {
    pub arena: Vec<u8>,
    pub slots_hash: Vec<u64>,
    pub slots_off: Vec<usize>,
    pub slots_len: Vec<usize>,
    pub slots_id: Vec<i32>,
    pub cap: usize,
    pub svc_off: Vec<usize>,
    pub svc_len: Vec<usize>,
    pub num_svcs: usize,
    pub max_svcs: usize,
}

#[derive(Clone, Copy)]
pub struct ServiceAgg {
    pub svc_id: i32,
    pub count: i64,
    pub error_count: i64,
    pub sum_lat: i64,
    pub max_lat: i64,
    pub sum_bytes: i64,
    pub hist: [i64; 16],
}

impl Default for ServiceAgg {
    fn default() -> Self {
        Self {
            svc_id: 0,
            count: 0,
            error_count: 0,
            sum_lat: 0,
            max_lat: 0,
            sum_bytes: 0,
            hist: [0; 16],
        }
    }
}

pub struct AggTable {
    pub items: Vec<ServiceAgg>,
    pub max_svcs: usize,
    pub total_lines: i64,
    pub kept_lines: i64,
}

#[inline(always)]
pub fn splitmix64(st: &mut u64) -> u64 {
    *st = st.wrapping_add(0x9E3779B97F4A7C15);
    let mut z = *st;
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
    z ^ (z >> 31)
}

pub fn hash_fnv1a(p: &[u8]) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    let prime: u64 = 0x00000100000001b3;
    for &b in p {
        h = (h ^ (b as u64)).wrapping_mul(prime);
    }
    h
}

pub fn push_i64(buf: &mut Vec<u8>, v: i64) {
    if v == 0 {
        buf.push(b'0');
        return;
    }
    let mut tmp = [0u8; 32];
    let neg = v < 0;
    let mut u: u64 = if neg { 0u64.wrapping_sub(v as u64) } else { v as u64 };
    let mut idx = 32usize;
    while u > 0 {
        idx -= 1;
        tmp[idx] = b'0' + (u % 10) as u8;
        u /= 10;
    }
    if neg {
        idx -= 1;
        tmp[idx] = b'-';
    }
    buf.extend_from_slice(&tmp[idx..]);
}
