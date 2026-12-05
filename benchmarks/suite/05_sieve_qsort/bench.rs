// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

#[inline(never)]
fn run_sieve(flags: &mut [u8], limit: usize) -> i64 {
    for x in flags[..=limit].iter_mut() {
        *x = 1;
    }
    flags[0] = 0;
    flags[1] = 0;
    let mut p = 2;
    while p * p <= limit {
        if flags[p] != 0 {
            let mut m = p * p;
            while m <= limit {
                flags[m] = 0;
                m += p;
            }
        }
        p += 1;
    }
    let mut cnt: i64 = 0;
    for &f in &flags[2..=limit] {
        if f != 0 {
            cnt += 1;
        }
    }
    cnt
}

fn qsort_rec(arr: &mut [i64], lo: isize, hi: isize) {
    let mut l = lo;
    let mut r = hi;
    while l < r {
        let pivot = arr[((l + r) >> 1) as usize];
        let mut i = l;
        let mut j = r;
        while i <= j {
            while arr[i as usize] < pivot {
                i += 1;
            }
            while arr[j as usize] > pivot {
                j -= 1;
            }
            if i <= j {
                arr.swap(i as usize, j as usize);
                i += 1;
                j -= 1;
            }
        }
        if (j - l) < (r - i) {
            if l < j {
                qsort_rec(arr, l, j);
            }
            l = i;
        } else {
            if i < r {
                qsort_rec(arr, i, r);
            }
            r = j;
        }
    }
}

fn main() {
    let sieve_n: usize = 4_000_000;
    let sort_n: usize = 500_000;
    let mut flags = vec![0u8; sieve_n + 16];
    let mut arr = vec![0i64; sort_n];

    let mut st: u64 = 0x123456789ABCDEF0;
    for slot in arr.iter_mut() {
        st ^= st << 13;
        st ^= st >> 7;
        st ^= st << 17;
        *slot = (st & 0x7FFFFFFF) as i64;
    }

    let t0 = Instant::now();
    let primes = run_sieve(&mut flags, sieve_n);
    qsort_rec(&mut arr, 0, (sort_n - 1) as isize);
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let chk = primes + arr[0] + arr[sort_n / 2] + arr[sort_n - 1];
    println!("time_ms={:.3} primes={} checksum={}", dt_ms, primes, chk);
}
