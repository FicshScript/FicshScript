// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

const FFT_N: usize = 262_144;
const FFT_LOG_N: usize = 18;
const FFT_HALF_N: usize = 131_072;
const FFT_PI: f64 = 3.14159265358979323846;

#[inline(always)]
fn splitmix64(state: &mut u64) -> u64 {
    *state = state.wrapping_add(0x9E3779B97F4A7C15);
    let mut z = *state;
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
    z ^ (z >> 31)
}

#[inline(always)]
fn u64_to_unit_f64(z: u64) -> f64 {
    (((z >> 11) as i64) as f64) * (1.0 / 4503599627370496.0) - 1.0
}

#[inline(never)]
fn fft_radix2(
    re: &mut [f64],
    im: &mut [f64],
    rev: &[i32],
    cos_tbl: &[f64],
    sin_tbl: &[f64],
    n: usize,
    inverse: i64,
) {
    for i in 0..n {
        let j = rev[i] as usize;
        if i < j {
            re.swap(i, j);
            im.swap(i, j);
        }
    }

    let sign: f64 = if inverse != 0 { 1.0 } else { -1.0 };
    let mut len: usize = 2;
    while len <= n {
        let half = len >> 1;
        let step = n / len;
        let mut i: usize = 0;
        while i < n {
            for k in 0..half {
                let idx1 = i + k;
                let idx2 = idx1 + half;
                let tw = k * step;
                let wr = cos_tbl[tw];
                let wi = sign * sin_tbl[tw];
                let xr = re[idx2];
                let xi = im[idx2];
                let tr = wr * xr - wi * xi;
                let ti = wr * xi + wi * xr;
                let ur = re[idx1];
                let ui = im[idx1];
                re[idx1] = ur + tr;
                im[idx1] = ui + ti;
                re[idx2] = ur - tr;
                im[idx2] = ui - ti;
            }
            i += len;
        }
        len <<= 1;
    }

    if inverse != 0 {
        let inv_n = 1.0 / (n as f64);
        for i in 0..n {
            re[i] = re[i] * inv_n;
            im[i] = im[i] * inv_n;
        }
    }
}

fn main() {
    let n = FFT_N;
    let half_n = FFT_HALF_N;

    let mut re = vec![0.0f64; n];
    let mut im = vec![0.0f64; n];
    let mut rev = vec![0i32; n];
    let mut cos_tbl = vec![0.0f64; half_n];
    let mut sin_tbl = vec![0.0f64; half_n];

    let mut rng: u64 = 0x123456789ABCDEF1;
    for i in 0..n {
        re[i] = u64_to_unit_f64(splitmix64(&mut rng));
        im[i] = u64_to_unit_f64(splitmix64(&mut rng));
    }

    for i in 1..n {
        rev[i] = (rev[i >> 1] >> 1) | (((i & 1) << (FFT_LOG_N - 1)) as i32);
    }

    let two_pi_over_n = (2.0 * FFT_PI) / (n as f64);
    for k in 0..half_n {
        let angle = (k as f64) * two_pi_over_n;
        cos_tbl[k] = angle.cos();
        sin_tbl[k] = angle.sin();
    }

    let t0 = Instant::now();
    for _ in 0..3 {
        fft_radix2(&mut re, &mut im, &rev, &cos_tbl, &sin_tbl, n, 0);
        fft_radix2(&mut re, &mut im, &rev, &cos_tbl, &sin_tbl, n, 1);
    }
    fft_radix2(&mut re, &mut im, &rev, &cos_tbl, &sin_tbl, n, 0);
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let mut sampled: f64 = 0.0;
    let mut k: usize = 0;
    while k < n {
        sampled += re[k].abs() + im[k].abs();
        k += 257;
    }
    let mut total_energy: f64 = 0.0;
    for i in 0..n {
        total_energy += re[i] * re[i] + im[i] * im[i];
    }
    let chk_i = ((sampled + total_energy * 1.0e-6) * 100.0) as i64;

    println!("time_ms={:.3} checksum={}", dt_ms, chk_i);
}
