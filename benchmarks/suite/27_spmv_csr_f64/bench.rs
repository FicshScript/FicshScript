// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

const SPMV_ROWS: usize = 131_072;
const SPMV_DEG: usize = 16;
const SPMV_NNZ: usize = SPMV_ROWS * SPMV_DEG;
const SPMV_ITERS: usize = 25;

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
fn spmv_csr(
    n_rows: usize,
    row_ptr: &[i32],
    col_idx: &[i32],
    vals: &[f64],
    x: &[f64],
    y: &mut [f64],
) {
    for r in 0..n_rows {
        let start = row_ptr[r] as usize;
        let end = row_ptr[r + 1] as usize;
        let mut sum: f64 = 0.0;
        for k in start..end {
            sum += vals[k] * x[col_idx[k] as usize];
        }
        y[r] = sum;
    }
}

fn main() {
    let n_rows = SPMV_ROWS;
    let nnz = SPMV_NNZ;
    let mask = n_rows - 1;

    let mut row_ptr = vec![0i32; n_rows + 1];
    let mut col_idx = vec![0i32; nnz];
    let mut vals = vec![0.0f64; nnz];
    let mut x = vec![0.0f64; n_rows];
    let mut y = vec![0.0f64; n_rows];

    let mut rng: u64 = 0x243F6A8885A308D3;
    for r in 0..n_rows {
        let base = r * SPMV_DEG;
        row_ptr[r] = base as i32;
        for j in 0..8 {
            let col = (r + n_rows - 16 + j * 5) & mask;
            col_idx[base + j] = col as i32;
            let mut v = u64_to_unit_f64(splitmix64(&mut rng));
            if v.abs() < 1.0e-6 {
                v = 0.5;
            }
            vals[base + j] = v;
        }
        for j in 8..16 {
            let col = ((splitmix64(&mut rng) >> 16) as usize) & mask;
            col_idx[base + j] = col as i32;
            let mut v = u64_to_unit_f64(splitmix64(&mut rng));
            if v.abs() < 1.0e-6 {
                v = 0.5;
            }
            vals[base + j] = v;
        }
    }
    row_ptr[n_rows] = nnz as i32;

    for i in 0..n_rows {
        x[i] = u64_to_unit_f64(splitmix64(&mut rng));
    }

    let t0 = Instant::now();
    for _ in 0..SPMV_ITERS {
        spmv_csr(n_rows, &row_ptr, &col_idx, &vals, &x, &mut y);
        for i in 0..n_rows {
            x[i] = y[i] * 0.0625 + 0.001;
        }
    }
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let mut chk: f64 = 0.0;
    for i in 0..n_rows {
        chk += y[i].abs() * (1.0 + ((i & 7) as f64) * 0.1);
    }
    let chk_i = (chk * 1000.0) as i64;

    println!("time_ms={:.3} checksum={}", dt_ms, chk_i);
}
