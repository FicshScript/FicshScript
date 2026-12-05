// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

const op_halt = i64(0)
const op_push = i64(1)
const op_pop = i64(2)
const op_dup = i64(3)
const op_swap = i64(4)
const op_add = i64(5)
const op_sub = i64(6)
const op_mul = i64(7)
const op_div = i64(8)
const op_mod = i64(9)
const op_and = i64(10)
const op_or = i64(11)
const op_xor = i64(12)
const op_lt = i64(13)
const op_eq = i64(14)
const op_jmp = i64(15)
const op_jz = i64(16)
const op_load = i64(17)
const op_store = i64(18)

@[noinline]
fn run_vm(code []i64) i64 {
	mut stack := []i64{len: 64}
	mut locals := []i64{len: 16}
	mut sp := 0
	mut ip := 0

	for {
		op := code[ip]
		ip++
		match op {
			op_halt {
				return stack[sp - 1]
			}
			op_push {
				stack[sp] = code[ip]
				sp++
				ip++
			}
			op_pop {
				sp--
			}
			op_dup {
				stack[sp] = stack[sp - 1]
				sp++
			}
			op_swap {
				t := stack[sp - 1]
				stack[sp - 1] = stack[sp - 2]
				stack[sp - 2] = t
			}
			op_add {
				sp--
				stack[sp - 1] += stack[sp]
			}
			op_sub {
				sp--
				stack[sp - 1] -= stack[sp]
			}
			op_mul {
				sp--
				stack[sp - 1] *= stack[sp]
			}
			op_div {
				sp--
				stack[sp - 1] /= stack[sp]
			}
			op_mod {
				sp--
				stack[sp - 1] %= stack[sp]
			}
			op_and {
				sp--
				stack[sp - 1] &= stack[sp]
			}
			op_or {
				sp--
				stack[sp - 1] |= stack[sp]
			}
			op_xor {
				sp--
				stack[sp - 1] ^= stack[sp]
			}
			op_lt {
				sp--
				stack[sp - 1] = if stack[sp - 1] < stack[sp] { 1 } else { 0 }
			}
			op_eq {
				sp--
				stack[sp - 1] = if stack[sp - 1] == stack[sp] { 1 } else { 0 }
			}
			op_jmp {
				ip = int(code[ip])
			}
			op_jz {
				target := int(code[ip])
				ip++
				sp--
				if stack[sp] == 0 {
					ip = target
				}
			}
			op_load {
				slot := int(code[ip])
				ip++
				stack[sp] = locals[slot]
				sp++
			}
			op_store {
				slot := int(code[ip])
				ip++
				sp--
				locals[slot] = stack[sp]
			}
			else {
				return -1
			}
		}
	}
	return 0
}

fn build_program() []i64 {
	mut c := []i64{len: 128}
	c[0] = op_push; c[1] = 1
	c[2] = op_store; c[3] = 0
	c[4] = op_push; c[5] = 305419896
	c[6] = op_store; c[7] = 1
	c[8] = op_push; c[9] = 7
	c[10] = op_store; c[11] = 2

	c[12] = op_load; c[13] = 0
	c[14] = op_push; c[15] = 3000000
	c[16] = op_lt
	c[17] = op_jz; c[18] = 72

	c[19] = op_load; c[20] = 2
	c[21] = op_push; c[22] = 1664525
	c[23] = op_mul
	c[24] = op_push; c[25] = 1013904223
	c[26] = op_add
	c[27] = op_push; c[28] = 2147483647
	c[29] = op_and
	c[30] = op_dup
	c[31] = op_store; c[32] = 2
	c[33] = op_push; c[34] = 97
	c[35] = op_mod
	c[36] = op_load; c[37] = 0
	c[38] = op_push; c[39] = 7
	c[40] = op_or
	c[41] = op_xor
	c[42] = op_load; c[43] = 1
	c[44] = op_swap
	c[45] = op_sub
	c[46] = op_dup
	c[47] = op_push; c[48] = 3
	c[49] = op_and
	c[50] = op_push; c[51] = 0
	c[52] = op_eq
	c[53] = op_jz; c[54] = 61
	c[55] = op_load; c[56] = 2
	c[57] = op_push; c[58] = 17
	c[59] = op_div
	c[60] = op_add

	c[61] = op_store; c[62] = 1
	c[63] = op_load; c[64] = 0
	c[65] = op_push; c[66] = 1
	c[67] = op_add
	c[68] = op_store; c[69] = 0
	c[70] = op_jmp; c[71] = 12

	c[72] = op_load; c[73] = 1
	c[74] = op_halt
	return c
}

fn main() {
	code := build_program()
	sw := time.new_stopwatch()
	chk := run_vm(code)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6
	println('time_ms=${ms:.3f} checksum=${chk}')
}
