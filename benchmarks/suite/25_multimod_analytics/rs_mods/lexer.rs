// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use crate::types::LogRecord;

#[inline(always)]
fn skip_to_eq(buf: &[u8], mut p: usize) -> usize {
    let len = buf.len();
    while p < len && buf[p] != b'=' && buf[p] != b'\n' {
        p += 1;
    }
    if p < len && buf[p] == b'=' {
        p += 1;
    }
    p
}

#[inline(always)]
fn parse_uint(buf: &[u8], mut p: usize) -> (usize, i64) {
    let len = buf.len();
    let mut v: i64 = 0;
    while p < len {
        let ch = buf[p];
        if ch >= b'0' && ch <= b'9' {
            v = v * 10 + (ch - b'0') as i64;
            p += 1;
        } else {
            break;
        }
    }
    (p, v)
}

pub fn lex_line(buf: &[u8], pos: &mut usize, rec: &mut LogRecord) -> bool {
    let len = buf.len();
    let mut p = *pos;
    if p >= len {
        return false;
    }

    p = skip_to_eq(buf, p);
    let (p1, ts) = parse_uint(buf, p);
    p = skip_to_eq(buf, p1);
    let svc_off = p;
    while p < len && buf[p] != b' ' && buf[p] != b'\n' {
        p += 1;
    }
    let svc_len = p - svc_off;

    p = skip_to_eq(buf, p);
    let (p2, code) = parse_uint(buf, p);
    p = skip_to_eq(buf, p2);
    let (p3, lat) = parse_uint(buf, p);
    p = skip_to_eq(buf, p3);
    let (mut p4, bytes) = parse_uint(buf, p);

    while p4 < len && buf[p4] != b'\n' {
        p4 += 1;
    }
    if p4 < len && buf[p4] == b'\n' {
        p4 += 1;
    }

    rec.ts = ts;
    rec.svc_off = svc_off;
    rec.svc_len = svc_len;
    rec.code = code;
    rec.lat_us = lat;
    rec.bytes = bytes;
    *pos = p4;
    true
}
