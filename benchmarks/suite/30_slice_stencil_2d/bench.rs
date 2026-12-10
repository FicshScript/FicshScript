// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

const IMG_W: usize = 1024;
const IMG_H: usize = 1024;
const IMG_CNT: usize = IMG_W * IMG_H;
const STENCIL_ITERS: usize = 20;

#[inline(always)]
fn splitmix64(state: &mut u64) -> u64 {
    *state = state.wrapping_add(0x9E3779B97F4A7C15);
    let mut z = *state;
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
    z ^ (z >> 31)
}

#[inline(never)]
fn stencil_step(src: &[f32], dst: &mut [f32], w: usize, h: usize) {
    for r in 1..(h - 1) {
        let prev_row = &src[(r - 1) * w..r * w];
        let cur_row = &src[r * w..(r + 1) * w];
        let next_row = &src[(r + 1) * w..(r + 2) * w];
        let out_row = &mut dst[r * w..(r + 1) * w];
        for c in 1..(w - 1) {
            out_row[c] =
                (cur_row[c] + prev_row[c] + next_row[c] + cur_row[c - 1] + cur_row[c + 1]) * 0.2f32;
        }
    }
}

fn main() {
    let mut buf_a = vec![0.0f32; IMG_CNT];
    let mut rng: u64 = 0x123456789ABCDEF0;
    for i in 0..IMG_CNT {
        let x = splitmix64(&mut rng);
        let v = ((x & 1023) as i64) - 512;
        buf_a[i] = (v as f32) * 0.0625f32;
    }
    let mut buf_b = buf_a.clone();

    let t0 = Instant::now();
    for it in 0..STENCIL_ITERS {
        if (it & 1) == 0 {
            stencil_step(&buf_a, &mut buf_b, IMG_W, IMG_H);
        } else {
            stencil_step(&buf_b, &mut buf_a, IMG_W, IMG_H);
        }
    }
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let mut sum: f64 = 0.0;
    let mut r = 16;
    while r < IMG_H - 1 {
        let mut c = 16;
        while c < IMG_W - 1 {
            let av = (buf_a[r * IMG_W + c] as f64).abs();
            let wt = (((((r * 7 + c * 13) & 15) + 1) as f64)) * 0.0625;
            sum += av * wt;
            c += 16;
        }
        r += 16;
    }
    let chk_i = (sum * 100.0) as i64;
    println!("time_ms={:.3} checksum={}", dt_ms, chk_i);
}
