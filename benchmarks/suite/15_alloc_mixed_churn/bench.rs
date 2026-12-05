// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

struct Rec {
    k: i64,
    v: i64,
    w: i64,
}

#[inline(never)]
fn bench_mixed_churn(cycles: usize) -> i64 {
    let sizes: [usize; 8] = [24, 48, 96, 192, 384, 768, 1536, 4096];
    let mut ring: Vec<Option<Box<[u8]>>> = vec![None; 1024];

    let mut acc: i64 = 0;
    let mut st: u64 = 0xCAFEBABE12345678;
    for c in 0..cycles {
        st ^= st << 13; st ^= st >> 7; st ^= st << 17;
        let slot = (st & 1023) as usize;
        if let Some(old_p) = ring[slot].take() {
            let old_sz = old_p.len();
            acc += (old_p[0] as i64) + (old_p[old_sz >> 1] as i64) + (old_p[old_sz - 1] as i64);
        }
        let sz = sizes[((st >> 10) & 7) as usize];
        let mut buf = vec![0u8; sz].into_boxed_slice();
        buf[0] = (c & 255) as u8;
        buf[sz >> 1] = ((c * 3) & 255) as u8;
        buf[sz - 1] = ((c * 7) & 255) as u8;
        ring[slot] = Some(buf);
    }
    for item in ring.into_iter().flatten() {
        let sz = item.len();
        acc += (item[0] as i64) + (item[sz >> 1] as i64) + (item[sz - 1] as i64);
    }
    acc
}

#[inline(never)]
fn bench_vec_scan(n: usize, reps: usize) -> i64 {
    let mut v: Vec<Rec> = Vec::with_capacity(16);
    for i in 0..n {
        let ii = i as i64;
        v.push(Rec { k: ii, v: (ii * 7 + 3) & 1023, w: (ii * 13 + 5) & 1023 });
    }
    let mut sum: i64 = 0;
    for _ in 0..reps {
        for r in v.iter() {
            sum += (r.k + r.v + r.w) & 1023;
        }
    }
    sum
}

fn main() {
    let t0 = Instant::now();
    let c1 = bench_mixed_churn(500_000);
    let c2 = bench_vec_scan(65_536, 250);
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;
    println!("time_ms={:.3} checksum={}", dt_ms, c1 + c2);
}
