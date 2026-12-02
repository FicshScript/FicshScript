// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
//
// This file is a Runtime Component under Section 5.2 of the License.

// =============================================================================
// std/io.fs — General-Purpose I/O & Formatting (Zero libc dependency!)
// =============================================================================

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

fn io_print_i64(v: i64) {
    var buf: [32]u8
    if v == 0 {
        io_print("0")
        return
    }
    var u: u64 = v as u64
    if v < 0 {
        io_print("-")
        u = (0 as u64) - (v as u64)
    }
    var idx: i64 = 31
    while u > (0 as u64) {
        buf[idx] = (((u % (10 as u64)) as i64) + 48) as u8
        u = u / (10 as u64)
        idx -= 1
    }
    io_write_all(OS_STDOUT, &buf[idx + 1], 31 - idx)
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

fn io_print_f64(v_in: f64, decimals: i64) {
    var v = v_in
    if v < 0.0 {
        io_print("-")
        v = -v
    }
    let whole = v as i64
    io_print_i64(whole)
    if decimals <= 0 { return }
    io_print(".")
    var frac = v - (whole as f64)
    var i: i64 = 0
    while i < decimals {
        frac = frac * 10.0
        var d = frac as i64
        if d < 0 { d = 0 }
        if d > 9 { d = 9 }
        var ch: [1]u8
        ch[0] = (d + 48) as u8
        io_write_all(OS_STDOUT, &ch[0], 1)
        frac = frac - (d as f64)
        i += 1
    }
}
