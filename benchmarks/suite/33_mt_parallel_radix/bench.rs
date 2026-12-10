// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Barrier;
use std::thread;
use std::time::Instant;

const RADIX_N: usize = 8_388_608;
const RADIX_THREADS: usize = 8;
const RADIX_CHUNK: usize = RADIX_N / RADIX_THREADS;
const RADIX_ROUNDS: usize = 2;

fn radix_body(
    tid: usize,
    orig: &[u64],
    src: &[AtomicU64],
    dst: &[AtomicU64],
    hist: &[AtomicU64],
    offsets: &[AtomicU64],
    bar: &Barrier,
) {
    let start = tid * RADIX_CHUNK;
    let end = start + RADIX_CHUNK;
    let hbase = tid * 256;

    let mut local_hist = [0u64; 256];
    let mut local_off = [0u64; 256];

    for _round in 0..RADIX_ROUNDS {
        for i in start..end {
            src[i].store(orig[i], Ordering::Relaxed);
        }
        bar.wait();

        let mut src_is_a = true;
        for pass in 0..8 {
            let shift = (pass * 8) as u32;
            let (cur_src, cur_dst) = if src_is_a { (src, dst) } else { (dst, src) };

            local_hist.fill(0);
            for i in start..end {
                let v = cur_src[i].load(Ordering::Relaxed);
                let bucket = ((v >> shift) & 0xFF) as usize;
                local_hist[bucket] += 1;
            }
            for b in 0..256 {
                hist[hbase + b].store(local_hist[b], Ordering::Relaxed);
            }

            bar.wait();

            if tid == 0 {
                let mut pos: u64 = 0;
                for b in 0..256 {
                    for t in 0..RADIX_THREADS {
                        let idx = t * 256 + b;
                        let c = hist[idx].load(Ordering::Relaxed);
                        offsets[idx].store(pos, Ordering::Relaxed);
                        pos += c;
                    }
                }
            }

            bar.wait();

            for b in 0..256 {
                local_off[b] = offsets[hbase + b].load(Ordering::Relaxed);
            }
            for i in start..end {
                let v = cur_src[i].load(Ordering::Relaxed);
                let bucket = ((v >> shift) & 0xFF) as usize;
                let dst_idx = local_off[bucket];
                local_off[bucket] = dst_idx + 1;
                cur_dst[dst_idx as usize].store(v, Ordering::Relaxed);
            }

            src_is_a = !src_is_a;
            bar.wait();
        }
    }
}

fn main() {
    let mut orig = Vec::with_capacity(RADIX_N);
    let mut state: u64 = 0x123456789ABCDEF0;
    for _ in 0..RADIX_N {
        state = state.wrapping_add(0x9E3779B97F4A7C15);
        let mut z = state;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
        orig.push(z ^ (z >> 31));
    }

    let src: Vec<AtomicU64> = (0..RADIX_N).map(|_| AtomicU64::new(0)).collect();
    let dst: Vec<AtomicU64> = (0..RADIX_N).map(|_| AtomicU64::new(0)).collect();
    let hist: Vec<AtomicU64> = (0..(RADIX_THREADS * 256)).map(|_| AtomicU64::new(0)).collect();
    let offsets: Vec<AtomicU64> = (0..(RADIX_THREADS * 256)).map(|_| AtomicU64::new(0)).collect();
    let bar = Barrier::new(RADIX_THREADS);

    let dt_ms = thread::scope(|sc| {
        for tid in 1..RADIX_THREADS {
            let orig_ref = &orig;
            let src_ref = &src;
            let dst_ref = &dst;
            let hist_ref = &hist;
            let offsets_ref = &offsets;
            let bar_ref = &bar;
            sc.spawn(move || {
                bar_ref.wait();
                radix_body(tid, orig_ref, src_ref, dst_ref, hist_ref, offsets_ref, bar_ref);
            });
        }

        let t0 = Instant::now();
        bar.wait();
        radix_body(0, &orig, &src, &dst, &hist, &offsets, &bar);
        t0.elapsed().as_secs_f64() * 1000.0
    });

    let mut violations: u64 = 0;
    let mut prev = src[0].load(Ordering::Relaxed);
    for i in 1..RADIX_N {
        let cur = src[i].load(Ordering::Relaxed);
        if cur < prev {
            violations += 1;
        }
        prev = cur;
    }

    let mut acc: u64 = violations.wrapping_mul(0x9E3779B97F4A7C15);
    for k in 0..7 {
        let idx = (k * RADIX_N) / 7;
        acc ^= src[idx].load(Ordering::Relaxed).wrapping_mul((k + 1) as u64);
        acc = acc.rotate_left(7);
    }
    acc ^= src[RADIX_N - 1].load(Ordering::Relaxed).wrapping_mul(8);
    let chk = (acc & 0x7FFFFFFFFFFFFFFF) as i64;

    println!("time_ms={:.3} checksum={}", dt_ms, chk);
}
