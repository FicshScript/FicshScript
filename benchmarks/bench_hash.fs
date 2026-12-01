// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// benchmarks/bench_hash.fs — FNV-1a + Table-Driven IEEE CRC32 (128 MB hashed)
// =============================================================================

import std.os
import std.mem
import std.io

@inline(never)
fn run_hashes(buf: *const u8, len: i64, reps: i64, crc_tbl: *const u32) -> u64 {
    var acc: u64 = 0 as u64
    var r: i64 = 0
    while r < reps {
        // FNV-1a 64-bit
        var h: u64 = 0xcbf29ce484222325 as u64
        let prime: u64 = 0x00000100000001b3 as u64
        // IEEE CRC32
        var crc: u32 = 0xFFFFFFFF as u32
        var i: i64 = 0
        while i < len {
            let b = buf[i]
            h = (h ^ (b as u64)) * prime
            let idx = ((crc ^ (b as u32)) & (0xFF as u32)) as i64
            crc = (crc >> 8) ^ crc_tbl[idx]
            i += 1
        }
        acc = acc ^ h ^ ((crc ^ (0xFFFFFFFF as u32)) as u64)
        r += 1
    }
    return acc
}

fn main() -> i64 {
    let len: i64 = 65536
    let reps: i64 = 2001
    var arena: Arena
    arena_init(&arena, 131072)
    defer arena_destroy(&arena)

    let buf = arena_push(&arena, len, 16)
    let tbl = arena_push(&arena, 256 * 4, 16) as *u32

    for i in 0..len {
        buf[i] = ((i * 31 + 17) & 255) as u8
    }
    for i in 0..256 {
        var c: u32 = i as u32
        for b in 0..8 {
            if (c & (1 as u32)) != 0 {
                c = (c >> 1) ^ (0xEDB88320 as u32)
            } else {
                c = c >> 1
            }
        }
        tbl[i] = c
    }

    let t0 = os_clock_ns()
    let digest = run_hashes(buf, len, reps, tbl)
    let dt_ns = os_clock_ns() - t0

    io_print("time_ms=")
    io_print_f64((dt_ns as f64) / 1000000.0, 3)
    io_print(" digest=")
    io_print_hex(digest)
    io_println("")
    return 0
}
