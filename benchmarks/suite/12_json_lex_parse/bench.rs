// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::fmt::Write;
use std::time::Instant;

fn build_json(n_recs: i64) -> String {
    let mut s = String::with_capacity(8 * 1024 * 1024);
    s.push('[');
    for i in 0..n_recs {
        if i > 0 {
            s.push(',');
        }
        let val = ((i * 7919) % 200001) - 100000;
        let _ = write!(
            s,
            "{{\"id\":{},\"val\":{},\"tag\":\"item_{}\",\"arr\":[{},{},{},{}]}}",
            i, val, i % 997, i & 255, (i * 3) & 255, (i * 7) & 255, (i * 11) & 255
        );
    }
    s.push(']');
    s
}

fn push_i64(buf: &mut Vec<u8>, v: i64) {
    if v == 0 {
        buf.push(b'0');
        return;
    }
    let neg = v < 0;
    let mut u = if neg { (0u64).wrapping_sub(v as u64) } else { v as u64 };
    let mut tmp = [0u8; 32];
    let mut idx = 32;
    while u > 0 {
        idx -= 1;
        tmp[idx] = b'0' + ((u % 10) as u8);
        u /= 10;
    }
    if neg {
        idx -= 1;
        tmp[idx] = b'-';
    }
    buf.extend_from_slice(&tmp[idx..32]);
}

fn fnv1a(p: &[u8]) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    let prime: u64 = 0x00000100000001b3;
    for &b in p {
        h = (h ^ (b as u64)).wrapping_mul(prime);
    }
    h
}

#[inline(never)]
fn parse_json_pass(data: &[u8], out_sb: &mut Vec<u8>) -> i64 {
    out_sb.clear();
    let len = data.len();
    let mut tok_cnt: i64 = 0;
    let mut str_acc: i64 = 0;
    let mut num_cnt: i64 = 0;
    let mut num_sum: i64 = 0;

    let mut i: usize = 0;
    while i < len {
        let ch = data[i];
        if ch == b' ' || ch == b'\n' || ch == b'\r' || ch == b'\t' {
            i += 1;
            continue;
        }
        if ch == b'{' || ch == b'}' || ch == b'[' || ch == b']' || ch == b':' || ch == b',' {
            tok_cnt += 1;
            i += 1;
        } else if ch == b'"' {
            i += 1;
            let start = i;
            while i < len && data[i] != b'"' {
                i += 1;
            }
            str_acc += (i - start) as i64;
            if i < len {
                i += 1;
            }
        } else if ch == b'-' || (ch >= b'0' && ch <= b'9') {
            let mut neg = false;
            if ch == b'-' {
                neg = true;
                i += 1;
            }
            let mut v: i64 = 0;
            while i < len && data[i] >= b'0' && data[i] <= b'9' {
                v = v * 10 + ((data[i] - b'0') as i64);
                i += 1;
            }
            if neg {
                v = -v;
            }
            num_sum += v;
            num_cnt += 1;
            if (num_cnt & 63) == 0 {
                if !out_sb.is_empty() {
                    out_sb.push(b',');
                }
                push_i64(out_sb, v);
            }
        } else {
            i += 1;
        }
    }
    let h = fnv1a(out_sb);
    let hu = (h & 0x7FFFFFFFFFFFFFFF) as i64;
    (num_sum ^ ((tok_cnt + str_acc) * 131) ^ hu) & 0x7FFFFFFFFFFFFFFF
}

fn main() {
    let doc = build_json(120_000);
    let doc_bytes = doc.as_bytes();
    let mut out_sb: Vec<u8> = Vec::with_capacity(131072);

    let t0 = Instant::now();
    let mut chk: i64 = 0;
    for _ in 0..3 {
        chk ^= parse_json_pass(doc_bytes, &mut out_sb);
    }
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    println!("time_ms={:.3} json_bytes={} checksum={}", dt_ms, doc_bytes.len(), chk);
}
