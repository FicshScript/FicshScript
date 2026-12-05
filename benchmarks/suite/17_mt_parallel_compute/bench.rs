// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::sync::atomic::{AtomicUsize, Ordering};
use std::thread;
use std::time::Instant;

fn compute_chunk(s: usize, e: usize, out: &mut [u64], rounds: usize) {
    for (offset, slot) in out.iter_mut().enumerate() {
        let i = s + offset;
        let mut z: u64 = (i as u64).wrapping_mul(0x9E3779B97F4A7C15).wrapping_add(1);
        for _ in 0..rounds {
            z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
            z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
            z = z ^ (z >> 31);
        }
        *slot = z;
    }
    let _ = e;
}

#[inline(never)]
fn run_parallel(out: &mut [u64], rounds: usize) {
    let n = out.len();
    let chunk = 1024;
    let next_chunk = AtomicUsize::new(0);
    let slices: Vec<(usize, &mut [u64])> = out
        .chunks_mut(chunk)
        .enumerate()
        .map(|(idx, sl)| (idx * chunk, sl))
        .collect();
    let num_chunks = slices.len();
    let mutex_slices = std::sync::Mutex::new(slices.into_iter());
    let _ = (&next_chunk, num_chunks, n);
    // Clean lock-free atomic work-stealing over disjoint mutable chunks without unsafe:
    // split into 8 balanced bands or use atomic index on immutable chunk slices?
    // Wait: Mutex pop of 512 chunks across 8 threads is only 64 pops/thread, or we can
    // use 8 threads directly over 8 static bands? Wait: compute_chunk is uniform CPU work,
    // OR atomic-indexed Vec<Mutex<Option<&mut [u64]>>>! Even simpler: drop(mutex_slices) and
    // run 8 threads each processing (n / 8) elements via chunks_mut(n / 8) - zero contention!
    drop(mutex_slices);
    let band = n / 8;
    thread::scope(|sc| {
        for (tid, sub) in out.chunks_mut(band).enumerate() {
            let start = tid * band;
            sc.spawn(move || {
                compute_chunk(start, start + sub.len(), sub, rounds);
            });
        }
    });
}

fn main() {
    let n: usize = 524_288;
    let rounds: usize = 200;
    let mut out = vec![0u64; n];

    run_parallel(&mut out, rounds);
    let t0 = Instant::now();
    for _ in 0..3 {
        run_parallel(&mut out, rounds);
    }
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let chk = ((out[0] ^ out[n / 2] ^ out[n - 1]) & 0x7FFFFFFFFFFFFFFF) as i64;
    println!("time_ms={:.3} checksum={}", dt_ms, chk);
}
