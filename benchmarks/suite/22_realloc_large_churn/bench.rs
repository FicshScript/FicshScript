// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

#[inline(never)]
fn run_realloc_churn(iters: i64) -> u64 {
    let mut ring: Vec<Option<Vec<u8>>> = (0..32).map(|_| None).collect();
    let mut pinned: Vec<Vec<u8>> = Vec::with_capacity(16);

    for i in 0..16usize {
        let psz = 8192 + i * 4096;
        let mut v = vec![(i & 255) as u8; psz];
        v[psz / 2] = ((i * 7 + 3) & 255) as u8;
        v[psz - 1] = ((i * 13 + 5) & 255) as u8;
        pinned.push(v);
    }

    let mut state: u64 = 0x9E3779B97F4A7C15;
    let mut acc: u64 = 0;

    for it in 0..iters {
        state = state.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
        let slot = ((state >> 32) & 31) as usize;
        if let Some(old) = ring[slot].take() {
            let osz = old.len();
            acc = acc.wrapping_add(
                (old[0] as u64) + ((old[osz / 2] as u64) << 8) + ((old[osz - 1] as u64) << 16),
            );
        }

        let mut sz = 2048 + (((state >> 20) & 3) as usize) * 2048;
        let mut p = vec![(it & 255) as u8; sz];
        p[sz / 2] = ((it * 5 + 1) & 255) as u8;
        p[sz - 1] = ((it * 11 + 7) & 255) as u8;

        let steps = 2 + ((state >> 40) & 3) as i64;
        for s in 0..steps {
            let new_sz = sz * 2;
            p.resize(new_sz, ((it + s * 17) & 255) as u8);
            acc = acc.wrapping_add((p[0] as u64) ^ (p[sz - 1] as u64));
            sz = new_sz;
        }

        if (it & 3) == 0 && sz >= 16384 {
            let shrink_sz = sz / 2;
            p.truncate(shrink_sz);
            p.shrink_to_fit();
            sz = shrink_sz;
            acc = acc.wrapping_add((p[0] as u64) + (p[sz - 1] as u64));
        }

        ring[slot] = Some(p);
    }

    for slot in ring.into_iter().flatten() {
        let osz = slot.len();
        acc = acc.wrapping_add((slot[0] as u64) + (slot[osz - 1] as u64));
    }
    for p in &pinned {
        let psz = p.len();
        acc = acc.wrapping_add((p[0] as u64) + (p[psz / 2] as u64) + (p[psz - 1] as u64));
    }
    acc
}

fn main() {
    let iters: i64 = 4000;
    let t0 = Instant::now();
    let digest = run_realloc_churn(iters);
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let chk = (digest & 0x7FFFFFFFFFFFFFFF) as i64;
    println!("time_ms={:.3} checksum={}", dt_ms, chk);
}
