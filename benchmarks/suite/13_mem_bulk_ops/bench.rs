// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

#[inline(never)]
fn run_bulk_round(a: &[u8], b: &mut [u8], c: &mut [u8], sz: usize, reps: usize) -> i64 {
    let mut acc: i64 = 0;
    let mask = sz - 1;
    let a_sl = &a[..sz];
    let b_sl = &mut b[..sz];
    let c_sl = &mut c[..sz];
    for r in 0..reps {
        b_sl.copy_from_slice(a_sl);
        c_sl.fill(0);
        if a_sl == b_sl {
            acc += 1;
        }
        if a_sl != c_sl {
            acc += 2;
        }
        acc += (b_sl[(r * 7) & mask] as i64) + (c_sl[r & mask] as i64);
    }
    acc
}

#[inline(never)]
fn run_strlen_bench(s64: &mut [u8], s4k: &mut [u8]) -> i64 {
    let mut acc: i64 = 0;
    for r in 0..500_000 {
        s64[0] = (65 + (r & 15)) as u8;
        if let Some(pos) = s64.iter().position(|&b| b == 0) {
            acc += pos as i64;
        }
    }
    for r in 0..50_000 {
        s4k[0] = (65 + (r & 15)) as u8;
        if let Some(pos) = s4k.iter().position(|&b| b == 0) {
            acc += pos as i64;
        }
    }
    acc
}

fn main() {
    let max_sz: usize = 1_048_576;
    let mut a = vec![0u8; max_sz];
    let mut b = vec![0u8; max_sz];
    let mut c = vec![0u8; max_sz];
    let mut s64 = vec![0u8; 64];
    let mut s4k = vec![0u8; 4096];

    for i in 0..max_sz {
        a[i] = (65 + ((i * 17 + 5) % 26)) as u8;
    }
    for i in 0..63 {
        s64[i] = (65 + (i % 26)) as u8;
    }
    s64[63] = 0;
    for i in 0..4095 {
        s4k[i] = (65 + (i % 26)) as u8;
    }
    s4k[4095] = 0;

    let t0 = Instant::now();
    let mut chk: i64 = 0;
    chk += run_bulk_round(&a, &mut b, &mut c, 64, 200_000);
    chk += run_bulk_round(&a, &mut b, &mut c, 4096, 16_000);
    chk += run_bulk_round(&a, &mut b, &mut c, 65536, 1200);
    chk += run_bulk_round(&a, &mut b, &mut c, 1_048_576, 100);
    chk += run_strlen_bench(&mut s64, &mut s4k);
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    println!("time_ms={:.3} checksum={}", dt_ms, chk);
}
