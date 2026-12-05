// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

type OpFn = fn (u64, u64) u64

@[noinline] fn op0(a u64, b u64) u64  { return a + b + 1 }
@[noinline] fn op1(a u64, b u64) u64  { return a ^ (b * 3) }
@[noinline] fn op2(a u64, b u64) u64  { return (a << 1) ^ (b >> 1) }
@[noinline] fn op3(a u64, b u64) u64  { return a - b + 7 }
@[noinline] fn op4(a u64, b u64) u64  { return (a * 13) ^ b }
@[noinline] fn op5(a u64, b u64) u64  { return (a >> 3) + (b << 2) }
@[noinline] fn op6(a u64, b u64) u64  { return (a + 17) ^ (b + 5) }
@[noinline] fn op7(a u64, b u64) u64  { return (a ^ 0x5A5A) + b }
@[noinline] fn op8(a u64, b u64) u64  { return (a + b) * 3 }
@[noinline] fn op9(a u64, b u64) u64  { return (a ^ (a >> 7)) + b }
@[noinline] fn op10(a u64, b u64) u64 { return (a - (b & 255)) ^ 11 }
@[noinline] fn op11(a u64, b u64) u64 { return (a + (b << 3)) ^ (a >> 5) }
@[noinline] fn op12(a u64, b u64) u64 { return (a ^ b) + 31 }
@[noinline] fn op13(a u64, b u64) u64 { return (a * 7) - b }
@[noinline] fn op14(a u64, b u64) u64 { return (a >> 2) ^ (b * 5) }
@[noinline] fn op15(a u64, b u64) u64 { return a + (b ^ 19) }

@[noinline]
fn run_dispatch(tbl []OpFn, ops []u8, n int, reps int) u64 {
	mut acc := u64(0x123456789ABCDEF0)
	for r in 0 .. reps {
		for i in 0 .. n {
			f := tbl[ops[i]]
			acc = f(acc, u64(i + r))
		}
	}
	return acc
}

fn main() {
	tbl := [
		OpFn(op0), OpFn(op1), OpFn(op2), OpFn(op3),
		OpFn(op4), OpFn(op5), OpFn(op6), OpFn(op7),
		OpFn(op8), OpFn(op9), OpFn(op10), OpFn(op11),
		OpFn(op12), OpFn(op13), OpFn(op14), OpFn(op15),
	]
	n := 65536
	mut ops := []u8{len: n}

	mut st := u64(0x9E3779B97F4A7C15)
	for i in 0 .. n {
		st ^= st << 13; st ^= st >> 7; st ^= st << 17
		ops[i] = u8((st >> 12) & 15)
	}

	sw := time.new_stopwatch()
	res := run_dispatch(tbl, ops, n, 300)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	chk := i64(res & u64(0x7FFFFFFFFFFFFFFF))
	println('time_ms=${ms:.3f} checksum=${chk}')
}
