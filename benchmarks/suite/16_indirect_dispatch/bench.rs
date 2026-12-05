// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

#[inline(never)] fn op0(a: u64, b: u64) -> u64  { a.wrapping_add(b).wrapping_add(1) }
#[inline(never)] fn op1(a: u64, b: u64) -> u64  { a ^ b.wrapping_mul(3) }
#[inline(never)] fn op2(a: u64, b: u64) -> u64  { (a << 1) ^ (b >> 1) }
#[inline(never)] fn op3(a: u64, b: u64) -> u64  { a.wrapping_sub(b).wrapping_add(7) }
#[inline(never)] fn op4(a: u64, b: u64) -> u64  { a.wrapping_mul(13) ^ b }
#[inline(never)] fn op5(a: u64, b: u64) -> u64  { (a >> 3).wrapping_add(b << 2) }
#[inline(never)] fn op6(a: u64, b: u64) -> u64  { a.wrapping_add(17) ^ b.wrapping_add(5) }
#[inline(never)] fn op7(a: u64, b: u64) -> u64  { (a ^ 0x5A5A).wrapping_add(b) }
#[inline(never)] fn op8(a: u64, b: u64) -> u64  { a.wrapping_add(b).wrapping_mul(3) }
#[inline(never)] fn op9(a: u64, b: u64) -> u64  { (a ^ (a >> 7)).wrapping_add(b) }
#[inline(never)] fn op10(a: u64, b: u64) -> u64 { a.wrapping_sub(b & 255) ^ 11 }
#[inline(never)] fn op11(a: u64, b: u64) -> u64 { a.wrapping_add(b << 3) ^ (a >> 5) }
#[inline(never)] fn op12(a: u64, b: u64) -> u64 { (a ^ b).wrapping_add(31) }
#[inline(never)] fn op13(a: u64, b: u64) -> u64 { a.wrapping_mul(7).wrapping_sub(b) }
#[inline(never)] fn op14(a: u64, b: u64) -> u64 { (a >> 2) ^ b.wrapping_mul(5) }
#[inline(never)] fn op15(a: u64, b: u64) -> u64 { a.wrapping_add(b ^ 19) }

#[inline(never)]
fn run_dispatch(tbl: &[fn(u64, u64) -> u64; 16], ops: &[u8], reps: usize) -> u64 {
    let mut acc: u64 = 0x123456789ABCDEF0;
    for r in 0..reps {
        for (i, &op_idx) in ops.iter().enumerate() {
            let f = tbl[op_idx as usize];
            acc = f(acc, (i + r) as u64);
        }
    }
    acc
}

fn main() {
    let tbl: [fn(u64, u64) -> u64; 16] = [
        op0, op1, op2, op3, op4, op5, op6, op7,
        op8, op9, op10, op11, op12, op13, op14, op15,
    ];
    let n: usize = 65536;
    let mut ops = vec![0u8; n];

    let mut st: u64 = 0x9E3779B97F4A7C15;
    for slot in ops.iter_mut() {
        st ^= st << 13; st ^= st >> 7; st ^= st << 17;
        *slot = ((st >> 12) & 15) as u8;
    }

    let t0 = Instant::now();
    let res = run_dispatch(&tbl, &ops, 300);
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let chk = (res & 0x7FFFFFFFFFFFFFFF) as i64;
    println!("time_ms={:.3} checksum={}", dt_ms, chk);
}
