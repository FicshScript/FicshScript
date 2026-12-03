// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
//
// This file is a Runtime Component under Section 5.2 of the License.

// std/fmt.fs - Zero-Dependency String Builder & Number Parsing/Formatting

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

@inline(never)
fn strbuf_grow(sb: *StrBuf, need: i64) {
    if need < 0 || need > HEAP_MAX_ALLOC {
        comptime if memory != "off" { rt_trap(8) }
        return
    }
    var ncap = checked_mul_i64(sb.cap, 2)
    if ncap < 32 { ncap = 32 }
    while ncap < need { ncap = checked_mul_i64(ncap, 2) }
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

fn strbuf_reserve(sb: *StrBuf, extra: i64) {
    let need = checked_add_i64(checked_add_i64(sb.len, extra), 1)
    if need > sb.cap {
        strbuf_grow(sb, need)
    }
}

fn strbuf_push_byte(sb: *StrBuf, b: u8) {
    let l = sb.len
    if l + 2 > sb.cap {
        strbuf_grow(sb, l + 2)
    }
    let d = sb.data
    d[l] = b
    d[l + 1] = 0 as u8
    sb.len = l + 1
}

fn strbuf_push_cstr(sb: *StrBuf, s: *const u8) {
    let n = str_len(s)
    strbuf_reserve(sb, n)
    mem_copy_bytes(sb.data + sb.len, s, n)
    sb.len += n
    sb.data[sb.len] = 0 as u8
}

@no_bounds_check
fn strbuf_push_i64(sb: *StrBuf, v: i64) {
    if v == 0 { strbuf_push_byte(sb, '0' as u8); return }
    let pairs = "00010203040506070809101112131415161718192021222324252627282930313233343536373839404142434445464748495051525354555657585960616263646566676869707172737475767778798081828384858687888990919293949596979899"
    var tmp: [32]u8
    var u: u64 = v as u64
    let neg = v < 0
    if neg { u = (0 as u64) - u }
    var idx: i64 = 32
    while u >= (100 as u64) {
        let q = u / (100 as u64)
        let r = ((u - q * (100 as u64)) as i64) * 2
        u = q
        idx -= 2
        tmp[idx]     = pairs[r]
        tmp[idx + 1] = pairs[r + 1]
    }
    if u >= (10 as u64) {
        let r = (u as i64) * 2
        idx -= 2
        tmp[idx]     = pairs[r]
        tmp[idx + 1] = pairs[r + 1]
    } else {
        idx -= 1
        tmp[idx] = ((u as i64) + 48) as u8
    }
    if neg {
        idx -= 1
        tmp[idx] = '-' as u8
    }
    let cnt = 32 - idx
    let l = sb.len
    if l + cnt + 1 > sb.cap {
        strbuf_grow(sb, l + cnt + 1)
    }
    let dst = sb.data + l
    var k: i64 = 0
    while k < cnt {
        dst[k] = tmp[idx + k]
        k += 1
    }
    dst[cnt] = 0 as u8
    sb.len = l + cnt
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
