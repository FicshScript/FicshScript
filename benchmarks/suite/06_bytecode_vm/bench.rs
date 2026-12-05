// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

const OP_HALT: i64 = 0;
const OP_PUSH: i64 = 1;
const OP_POP: i64 = 2;
const OP_DUP: i64 = 3;
const OP_SWAP: i64 = 4;
const OP_ADD: i64 = 5;
const OP_SUB: i64 = 6;
const OP_MUL: i64 = 7;
const OP_DIV: i64 = 8;
const OP_MOD: i64 = 9;
const OP_AND: i64 = 10;
const OP_OR: i64 = 11;
const OP_XOR: i64 = 12;
const OP_LT: i64 = 13;
const OP_EQ: i64 = 14;
const OP_JMP: i64 = 15;
const OP_JZ: i64 = 16;
const OP_LOAD: i64 = 17;
const OP_STORE: i64 = 18;

#[inline(never)]
fn run_vm(code: &[i64]) -> i64 {
    let mut stack = [0i64; 64];
    let mut locals = [0i64; 16];
    let mut sp: usize = 0;
    let mut ip: usize = 0;

    loop {
        let op = code[ip];
        ip += 1;
        match op {
            OP_HALT => return stack[sp - 1],
            OP_PUSH => {
                stack[sp] = code[ip];
                sp += 1;
                ip += 1;
            }
            OP_POP => sp -= 1,
            OP_DUP => {
                stack[sp] = stack[sp - 1];
                sp += 1;
            }
            OP_SWAP => {
                stack.swap(sp - 1, sp - 2);
            }
            OP_ADD => {
                sp -= 1;
                stack[sp - 1] = stack[sp - 1].wrapping_add(stack[sp]);
            }
            OP_SUB => {
                sp -= 1;
                stack[sp - 1] = stack[sp - 1].wrapping_sub(stack[sp]);
            }
            OP_MUL => {
                sp -= 1;
                stack[sp - 1] = stack[sp - 1].wrapping_mul(stack[sp]);
            }
            OP_DIV => {
                sp -= 1;
                stack[sp - 1] = stack[sp - 1] / stack[sp];
            }
            OP_MOD => {
                sp -= 1;
                stack[sp - 1] = stack[sp - 1] % stack[sp];
            }
            OP_AND => {
                sp -= 1;
                stack[sp - 1] &= stack[sp];
            }
            OP_OR => {
                sp -= 1;
                stack[sp - 1] |= stack[sp];
            }
            OP_XOR => {
                sp -= 1;
                stack[sp - 1] ^= stack[sp];
            }
            OP_LT => {
                sp -= 1;
                stack[sp - 1] = if stack[sp - 1] < stack[sp] { 1 } else { 0 };
            }
            OP_EQ => {
                sp -= 1;
                stack[sp - 1] = if stack[sp - 1] == stack[sp] { 1 } else { 0 };
            }
            OP_JMP => {
                ip = code[ip] as usize;
            }
            OP_JZ => {
                let target = code[ip] as usize;
                ip += 1;
                sp -= 1;
                if stack[sp] == 0 {
                    ip = target;
                }
            }
            OP_LOAD => {
                let slot = code[ip] as usize;
                ip += 1;
                stack[sp] = locals[slot];
                sp += 1;
            }
            OP_STORE => {
                let slot = code[ip] as usize;
                ip += 1;
                sp -= 1;
                locals[slot] = stack[sp];
            }
            _ => return -1,
        }
    }
}

fn build_program() -> Vec<i64> {
    let mut c = vec![0i64; 128];
    c[0] = OP_PUSH;  c[1] = 1;
    c[2] = OP_STORE; c[3] = 0;
    c[4] = OP_PUSH;  c[5] = 305419896;
    c[6] = OP_STORE; c[7] = 1;
    c[8] = OP_PUSH;  c[9] = 7;
    c[10] = OP_STORE; c[11] = 2;

    c[12] = OP_LOAD; c[13] = 0;
    c[14] = OP_PUSH; c[15] = 3000000;
    c[16] = OP_LT;
    c[17] = OP_JZ;   c[18] = 72;

    c[19] = OP_LOAD; c[20] = 2;
    c[21] = OP_PUSH; c[22] = 1664525;
    c[23] = OP_MUL;
    c[24] = OP_PUSH; c[25] = 1013904223;
    c[26] = OP_ADD;
    c[27] = OP_PUSH; c[28] = 2147483647;
    c[29] = OP_AND;
    c[30] = OP_DUP;
    c[31] = OP_STORE; c[32] = 2;
    c[33] = OP_PUSH; c[34] = 97;
    c[35] = OP_MOD;
    c[36] = OP_LOAD; c[37] = 0;
    c[38] = OP_PUSH; c[39] = 7;
    c[40] = OP_OR;
    c[41] = OP_XOR;
    c[42] = OP_LOAD; c[43] = 1;
    c[44] = OP_SWAP;
    c[45] = OP_SUB;
    c[46] = OP_DUP;
    c[47] = OP_PUSH; c[48] = 3;
    c[49] = OP_AND;
    c[50] = OP_PUSH; c[51] = 0;
    c[52] = OP_EQ;
    c[53] = OP_JZ;   c[54] = 61;
    c[55] = OP_LOAD; c[56] = 2;
    c[57] = OP_PUSH; c[58] = 17;
    c[59] = OP_DIV;
    c[60] = OP_ADD;

    c[61] = OP_STORE; c[62] = 1;
    c[63] = OP_LOAD;  c[64] = 0;
    c[65] = OP_PUSH;  c[66] = 1;
    c[67] = OP_ADD;
    c[68] = OP_STORE; c[69] = 0;
    c[70] = OP_JMP;   c[71] = 12;

    c[72] = OP_LOAD; c[73] = 1;
    c[74] = OP_HALT;
    c
}

fn main() {
    let code = build_program();
    let t0 = Instant::now();
    let chk = run_vm(&code);
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;
    println!("time_ms={:.3} checksum={}", dt_ms, chk);
}
