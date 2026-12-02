// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
//
// This file is a Runtime Component under Section 5.2 of the License.

// =============================================================================
// std/fmt.fs — Zero-Dependency String Builder & Number Parsing/Formatting
// =============================================================================

import std.mem

struct StrBuf {
    data: *u8,
    len: i64,
    cap: i64,
}

fn strbuf_init(sb: *StrBuf, initial_cap: i64) {
    var c = initial_cap
    if c < 32 { c = 32 }
    sb.data = heap_alloc(c)
    sb.len  = 0
    sb.cap  = c
    sb.data[0] = 0 as u8
}

fn strbuf_free(sb: *StrBuf) {
    if sb.data != null {
        heap_free(sb.data)
        sb.data = null as *u8
    }
    sb.len = 0
    sb.cap = 0
}

fn strbuf_reserve(sb: *StrBuf, extra: i64) {
    if sb.len + extra + 1 <= sb.cap { return }
    var ncap = sb.cap * 2
    while ncap < sb.len + extra + 1 { ncap = ncap * 2 }
    let nd = heap_alloc(ncap)
    if sb.data != null {
        if sb.len > 0 {
            mem_copy_bytes(nd, sb.data, sb.len)
        }
        heap_free(sb.data)
    }
    sb.data = nd
    sb.cap  = ncap
    sb.data[sb.len] = 0 as u8
}

fn strbuf_push_byte(sb: *StrBuf, b: u8) {
    strbuf_reserve(sb, 1)
    sb.data[sb.len] = b
    sb.len += 1
    sb.data[sb.len] = 0 as u8
}

fn strbuf_push_cstr(sb: *StrBuf, s: *const u8) {
    let n = str_len(s)
    strbuf_reserve(sb, n)
    mem_copy_bytes(sb.data + sb.len, s, n)
    sb.len += n
    sb.data[sb.len] = 0 as u8
}

fn strbuf_push_i64(sb: *StrBuf, v: i64) {
    var tmp: [32]u8
    if v == 0 { strbuf_push_byte(sb, '0' as u8); return }
    var u: u64 = v as u64
    if v < 0 {
        strbuf_push_byte(sb, '-' as u8)
        u = (0 as u64) - (v as u64)
    }
    var idx: i64 = 31
    while u > (0 as u64) {
        tmp[idx] = (((u % (10 as u64)) as i64) + 48) as u8
        u = u / (10 as u64)
        idx -= 1
    }
    let cnt = 31 - idx
    strbuf_reserve(sb, cnt)
    mem_copy_bytes(sb.data + sb.len, &tmp[idx + 1], cnt)
    sb.len += cnt
    sb.data[sb.len] = 0 as u8
}

fn strbuf_cstr(sb: *StrBuf) -> *u8 {
    return sb.data
}

fn fmt_parse_i64(s: *const u8, out: *i64) -> bool {
    if s == null || s[0] == 0 { return false }
    var i: i64 = 0
    var neg: bool = false
    if s[0] == '-' { neg = true; i = 1 }
    else if s[0] == '+' { i = 1 }
    if s[i] == 0 { return false }
    var acc: i64 = 0
    while s[i] != 0 {
        let ch = s[i]
        if ch < '0' || ch > '9' { return false }
        acc = acc * 10 + ((ch - '0') as i64)
        i += 1
    }
    if neg { acc = -acc }
    out[0] = acc
    return true
}
