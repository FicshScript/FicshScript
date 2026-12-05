// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::arch::x86_64::*;
use std::time::Instant;

#[inline(never)]
fn run_simd_f32x8(buf_x: &mut [f32], buf_v: &[f32], reps: usize) -> f64 {
    let n = buf_x.len();
    unsafe {
        let dt8 = _mm256_set1_ps(0.015625);
        for _ in 0..reps {
            let mut j = 0;
            while j < n {
                let px = _mm256_loadu_ps(buf_x.as_ptr().add(j));
                let vx = _mm256_loadu_ps(buf_v.as_ptr().add(j));
                let res = _mm256_fmadd_ps(vx, dt8, px);
                _mm256_storeu_ps(buf_x.as_mut_ptr().add(j), res);
                j += 8;
            }
        }
    }
    let mut sum: f64 = 0.0;
    for &x in buf_x.iter() {
        sum += x as f64;
    }
    sum
}

fn main() {
    let n: usize = 4096;
    let reps: usize = 200000;
    let mut bx = vec![0.0f32; n];
    let mut bv = vec![0.0f32; n];
    for i in 0..n {
        bx[i] = ((i & 255) as f32) * 0.25;
        bv[i] = 1.25;
    }
    let t0 = Instant::now();
    let chk = run_simd_f32x8(&mut bx, &bv, reps);
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;
    let chk_i = (chk * 100.0) as i64;
    println!("time_ms={:.3} checksum={}", dt_ms, chk_i);
}
