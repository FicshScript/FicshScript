// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

#[inline(never)]
fn matmul_ikj(a: &[f32], b: &[f32], c: &mut [f32], n: usize) {
    for i in 0..n {
        let a_row = &a[i * n..(i + 1) * n];
        let c_row = &mut c[i * n..(i + 1) * n];
        for k in 0..n {
            let aik = a_row[k];
            let b_row = &b[k * n..(k + 1) * n];
            for j in 0..n {
                c_row[j] += aik * b_row[j];
            }
        }
    }
}

fn main() {
    let n: usize = 512;
    let reps: usize = 4;
    let cnt = n * n;
    let mut a = vec![0.0f32; cnt];
    let mut b = vec![0.0f32; cnt];
    let mut c = vec![0.0f32; cnt];

    for i in 0..cnt {
        a[i] = (((i * 17 + 3) & 31) as f32) * 0.03125;
        b[i] = (((i * 13 + 7) & 31) as f32) * 0.03125;
    }

    let t0 = Instant::now();
    for _ in 0..reps {
        c.fill(0.0);
        matmul_ikj(&a, &b, &mut c, n);
    }
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let chk = (c[0] as f64) + (c[cnt / 2] as f64) + (c[cnt - 1] as f64);
    let chk_i = (chk * 1000.0) as i64;
    println!("time_ms={:.3} checksum={}", dt_ms, chk_i);
}
