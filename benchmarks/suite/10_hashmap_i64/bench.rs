// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::collections::HashMap;
use std::time::Instant;

#[inline(never)]
fn run_hashmap_round(ins_keys: &[i64], qry_keys: &[i64]) -> i64 {
    let mut m: HashMap<i64, i64> = HashMap::with_capacity(ins_keys.len());
    for (i, &k) in ins_keys.iter().enumerate() {
        m.insert(k, (i as i64) * 31 + 7);
    }
    let mut sum: i64 = 0;
    let mut hits: i64 = 0;
    for &qk in qry_keys.iter() {
        if let Some(&val) = m.get(&qk) {
            sum += val;
            hits += 1;
        }
    }
    sum + hits
}

fn main() {
    let n_ins: usize = 500_000;
    let n_qry: usize = 2_000_000;
    let mut ins_keys = vec![0i64; n_ins];
    let mut qry_keys = vec![0i64; n_qry];

    let mut st: u64 = 0x123456789ABCDEF0;
    for slot in ins_keys.iter_mut() {
        st ^= st << 13; st ^= st >> 7; st ^= st << 17;
        *slot = st as i64;
    }
    let mut st2: u64 = 0xFEDCBA9876543210;
    for (q, slot) in qry_keys.iter_mut().enumerate() {
        st2 ^= st2 << 13; st2 ^= st2 >> 7; st2 ^= st2 << 17;
        if (q & 1) == 0 {
            let idx = ((st2 >> 8) % (n_ins as u64)) as usize;
            *slot = ins_keys[idx];
        } else {
            *slot = (st2 ^ 0x5555555555555555) as i64;
        }
    }

    let t0 = Instant::now();
    let mut acc: i64 = 0;
    for _ in 0..3 {
        acc += run_hashmap_round(&ins_keys, &qry_keys);
    }
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;
    println!("time_ms={:.3} checksum={}", dt_ms, acc);
}
