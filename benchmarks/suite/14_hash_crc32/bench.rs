// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

#[inline(never)]
fn run_hashes(buf: &[u8], reps: usize, crc_tbl: &[u32; 256]) -> u64 {
    let mut acc: u64 = 0;
    let prime: u64 = 0x00000100000001b3;
    for _ in 0..reps {
        let mut h: u64 = 0xcbf29ce484222325;
        let mut crc: u32 = 0xFFFFFFFF;
        for &b in buf {
            h = (h ^ (b as u64)).wrapping_mul(prime);
            let idx = ((crc ^ (b as u32)) & 0xFF) as usize;
            crc = (crc >> 8) ^ crc_tbl[idx];
        }
        acc ^= h ^ ((crc ^ 0xFFFFFFFF) as u64);
    }
    acc
}

fn main() {
    let len: usize = 65536;
    let reps: usize = 2001;
    let mut buf = vec![0u8; len];
    let mut tbl = [0u32; 256];

    for i in 0..len {
        buf[i] = ((i * 31 + 17) & 255) as u8;
    }
    for i in 0..256 {
        let mut c = i as u32;
        for _ in 0..8 {
            c = if (c & 1) != 0 { (c >> 1) ^ 0xEDB88320 } else { c >> 1 };
        }
        tbl[i] = c;
    }

    let t0 = Instant::now();
    let digest = run_hashes(&buf, reps, &tbl);
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let chk = (digest & 0x7FFFFFFFFFFFFFFF) as i64;
    println!("time_ms={:.3} checksum={}", dt_ms, chk);
}
