// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
//
// This file is a Runtime Component under Section 5.2 of the License.

// std/io.fs - General-Purpose I/O & Formatting (Zero libc dependency)

import std.os
import std.mem

fn io_write_all(fd: i64, ptr: *const u8, len: i64) {
    var off: i64 = 0
    while off < len {
        let n = os_write(fd, ptr + off, len - off)
        if n <= 0 { break }
        off += n
    }
}

fn io_print(s: *const u8) {
    io_write_all(OS_STDOUT, s, str_len(s))
}

fn io_println(s: *const u8) {
    io_print(s)
    io_write_all(OS_STDOUT, "\n", 1)
}

fn io_eprint(s: *const u8) {
    io_write_all(OS_STDERR, s, str_len(s))
}

fn io_eprintln(s: *const u8) {
    io_eprint(s)
    io_write_all(OS_STDERR, "\n", 1)
}

@no_bounds_check
fn io_print_i64(v: i64) {
    if v == 0 {
        io_write_all(OS_STDOUT, "0", 1)
        return
    }
    let pairs = "00010203040506070809101112131415161718192021222324252627282930313233343536373839404142434445464748495051525354555657585960616263646566676869707172737475767778798081828384858687888990919293949596979899"
    var buf: [32]u8
    var u: u64 = v as u64
    let neg = v < 0
    if neg { u = (0 as u64) - u }
    var idx: i64 = 32
    while u >= (100 as u64) {
        let q = u / (100 as u64)
        let r = ((u - q * (100 as u64)) as i64) * 2
        u = q
        idx -= 2
        buf[idx]     = pairs[r]
        buf[idx + 1] = pairs[r + 1]
    }
    if u >= (10 as u64) {
        let r = (u as i64) * 2
        idx -= 2
        buf[idx]     = pairs[r]
        buf[idx + 1] = pairs[r + 1]
    } else {
        idx -= 1
        buf[idx] = ((u as i64) + 48) as u8
    }
    if neg {
        idx -= 1
        buf[idx] = '-' as u8
    }
    io_write_all(OS_STDOUT, &buf[idx], 32 - idx)
}

fn io_print_hex(v: u64) {
    let digits = "0123456789abcdef"
    var buf: [20]u8
    buf[0] = '0' as u8
    buf[1] = 'x' as u8
    var i: i64 = 0
    while i < 16 {
        let shift = (15 - i) * 4
        let nib = ((v >> shift) & (0xF as u64)) as i64
        buf[2 + i] = digits[nib]
        i += 1
    }
    io_write_all(OS_STDOUT, &buf[0], 18)
}

@no_bounds_check
fn io_print_f64(v_in: f64, decimals: i64) {
    var v = v_in
    if v < 0.0 {
        io_write_all(OS_STDOUT, "-", 1)
        v = -v
    }
    let whole = v as i64
    io_print_i64(whole)
    if decimals <= 0 { return }
    var frac = v - (whole as f64)
    var fbuf: [64]u8
    fbuf[0] = '.' as u8
    var pos: i64 = 1
    var i: i64 = 0
    while i < decimals {
        frac = frac * 10.0
        var d = frac as i64
        if d < 0 { d = 0 }
        if d > 9 { d = 9 }
        fbuf[pos] = (d + 48) as u8
        pos += 1
        if pos == 64 {
            io_write_all(OS_STDOUT, &fbuf[0], 64)
            pos = 0
        }
        frac = frac - (d as f64)
        i += 1
    }
    if pos > 0 {
        io_write_all(OS_STDOUT, &fbuf[0], pos)
    }
}
