// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

fn splitmix64(state: &mut u64) -> u64 {
    *state = state.wrapping_add(0x9E3779B97F4A7C15);
    let mut z = *state;
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
    z ^ (z >> 31)
}

#[inline(never)]
fn cholesky_solve(a: &[f64], l: &mut [f64], b: &[f64], y: &mut [f64], x: &mut [f64], n: usize) {
    l.copy_from_slice(a);

    for i in 0..n {
        let row_i = i * n;
        for j in 0..i {
            let row_j = j * n;
            let mut sum = 0.0f64;
            for k in 0..j {
                sum += l[row_i + k] * l[row_j + k];
            }
            l[row_i + j] = (l[row_i + j] - sum) / l[row_j + j];
        }
        let mut dsum = 0.0f64;
        for k in 0..i {
            let v = l[row_i + k];
            dsum += v * v;
        }
        l[row_i + i] = (l[row_i + i] - dsum).sqrt();
    }

    for i in 0..n {
        let row_i = i * n;
        let mut sum = b[i];
        for j in 0..i {
            sum -= l[row_i + j] * y[j];
        }
        y[i] = sum / l[row_i + i];
    }

    for i in (0..n).rev() {
        let mut sum = y[i];
        for j in (i + 1)..n {
            sum -= l[j * n + i] * x[j];
        }
        x[i] = sum / l[i * n + i];
    }
}

fn main() {
    let n: usize = 1024;
    let iters: usize = 2;

    let mut a = vec![0.0f64; n * n];
    let mut l = vec![0.0f64; n * n];
    let mut b = vec![0.0f64; n];
    let mut y = vec![0.0f64; n];
    let mut x = vec![0.0f64; n];

    for i in 0..n {
        for j in 0..n {
            let min_ij = if i < j { i } else { j };
            let max_ij = if i > j { i } else { j };
            let diff = max_ij - min_ij;
            let pert = (((min_ij * 13 + max_ij * 7) & 31) as i64 - 16) as f64;
            let mut val = 1.0 / (1.0 + diff as f64) + 0.001 * pert * 0.01;
            if i == j {
                val += 16.0;
            }
            a[i * n + j] = val;
        }
    }

    let mut rng: u64 = 0x123456789ABCDEF0;
    for i in 0..n {
        let r = splitmix64(&mut rng);
        let signed_v = (r & 0xFFFF) as i64 - 32768;
        b[i] = (signed_v as f64) * 0.001;
    }

    let t0 = Instant::now();
    for _ in 0..iters {
        cholesky_solve(&a, &mut l, &b, &mut y, &mut x, n);
    }
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let mut chk = 0.0f64;
    for i in 0..n {
        let w = 1.0 + ((i & 15) as f64) * 0.1;
        chk += x[i].abs() * w;
    }
    let chk_i = (chk * 10000.0) as i64;
    println!("time_ms={:.3} checksum={}", dt_ms, chk_i);
}
