// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

const NK_LIT: i64 = 0;
const NK_VAR: i64 = 1;
const NK_NEG: i64 = 2;
const NK_ADD: i64 = 3;
const NK_SUB: i64 = 4;
const NK_MUL: i64 = 5;
const NK_DIV: i64 = 6;
const NK_XOR: i64 = 7;
const NK_COND: i64 = 8;

#[derive(Clone, Copy)]
struct AstNode {
    kind: i64,
    val: u64,
    a: u32,
    b: u32,
    c: u32,
}

struct Parser<'a> {
    src: &'a [u8],
    pos: usize,
    arena: &'a mut Vec<AstNode>,
}

#[inline(always)]
fn alloc_node(arena: &mut Vec<AstNode>, kind: i64, val: u64, a: u32, b: u32, c: u32) -> u32 {
    let idx = arena.len() as u32;
    arena.push(AstNode { kind, val, a, b, c });
    idx
}

#[inline(always)]
fn skip_ws(p: &mut Parser) {
    while p.pos < p.src.len() {
        let ch = p.src[p.pos];
        if ch == b' ' || ch == b'\t' || ch == b'\n' {
            p.pos += 1;
        } else {
            break;
        }
    }
}

fn parse_expr(p: &mut Parser) -> u32 {
    parse_xor(p)
}

fn parse_xor(p: &mut Parser) -> u32 {
    let mut left = parse_add(p);
    loop {
        skip_ws(p);
        if p.pos < p.src.len() && p.src[p.pos] == b'^' {
            p.pos += 1;
            let right = parse_add(p);
            left = alloc_node(p.arena, NK_XOR, 0, left, right, 0);
        } else {
            break;
        }
    }
    left
}

fn parse_add(p: &mut Parser) -> u32 {
    let mut left = parse_mul(p);
    loop {
        skip_ws(p);
        if p.pos >= p.src.len() { break; }
        let ch = p.src[p.pos];
        if ch == b'+' {
            p.pos += 1;
            let right = parse_mul(p);
            left = alloc_node(p.arena, NK_ADD, 0, left, right, 0);
        } else if ch == b'-' {
            p.pos += 1;
            let right = parse_mul(p);
            left = alloc_node(p.arena, NK_SUB, 0, left, right, 0);
        } else {
            break;
        }
    }
    left
}

fn parse_mul(p: &mut Parser) -> u32 {
    let mut left = parse_unary(p);
    loop {
        skip_ws(p);
        if p.pos >= p.src.len() { break; }
        let ch = p.src[p.pos];
        if ch == b'*' {
            p.pos += 1;
            let right = parse_unary(p);
            left = alloc_node(p.arena, NK_MUL, 0, left, right, 0);
        } else if ch == b'/' {
            p.pos += 1;
            let right = parse_unary(p);
            left = alloc_node(p.arena, NK_DIV, 0, left, right, 0);
        } else {
            break;
        }
    }
    left
}

fn parse_unary(p: &mut Parser) -> u32 {
    skip_ws(p);
    if p.pos < p.src.len() && p.src[p.pos] == b'~' {
        p.pos += 1;
        let sub = parse_unary(p);
        return alloc_node(p.arena, NK_NEG, 0, sub, 0, 0);
    }
    parse_atom(p)
}

fn parse_atom(p: &mut Parser) -> u32 {
    skip_ws(p);
    if p.pos >= p.src.len() {
        return alloc_node(p.arena, NK_LIT, 0, 0, 0, 0);
    }
    let ch = p.src[p.pos];
    if ch == b'(' {
        p.pos += 1;
        let inner = parse_expr(p);
        skip_ws(p);
        if p.pos < p.src.len() && p.src[p.pos] == b')' { p.pos += 1; }
        return inner;
    }
    if ch == b'?' {
        p.pos += 1;
        skip_ws(p);
        if p.pos < p.src.len() && p.src[p.pos] == b'(' { p.pos += 1; }
        let cond = parse_expr(p);
        skip_ws(p);
        if p.pos < p.src.len() && p.src[p.pos] == b',' { p.pos += 1; }
        let t_br = parse_expr(p);
        skip_ws(p);
        if p.pos < p.src.len() && p.src[p.pos] == b',' { p.pos += 1; }
        let f_br = parse_expr(p);
        skip_ws(p);
        if p.pos < p.src.len() && p.src[p.pos] == b')' { p.pos += 1; }
        return alloc_node(p.arena, NK_COND, 0, cond, t_br, f_br);
    }
    if ch == b'v' {
        p.pos += 1;
        let mut idx: u64 = 0;
        if p.pos < p.src.len() {
            idx = (p.src[p.pos] - b'0') as u64;
            p.pos += 1;
        }
        return alloc_node(p.arena, NK_VAR, idx & 7, 0, 0, 0);
    }
    let mut num: u64 = 0;
    while p.pos < p.src.len() {
        let d = p.src[p.pos];
        if d >= b'0' && d <= b'9' {
            num = num.wrapping_mul(10).wrapping_add((d - b'0') as u64);
            p.pos += 1;
        } else {
            break;
        }
    }
    alloc_node(p.arena, NK_LIT, num, 0, 0, 0)
}

fn eval_node(arena: &[AstNode], idx: u32, env: &[u64; 8]) -> u64 {
    let n = arena[idx as usize];
    match n.kind {
        NK_LIT => n.val,
        NK_VAR => env[n.val as usize],
        NK_NEG => !eval_node(arena, n.a, env),
        NK_ADD => eval_node(arena, n.a, env).wrapping_add(eval_node(arena, n.b, env)),
        NK_SUB => eval_node(arena, n.a, env).wrapping_sub(eval_node(arena, n.b, env)),
        NK_MUL => eval_node(arena, n.a, env).wrapping_mul(eval_node(arena, n.b, env)),
        NK_DIV => {
            let lv = eval_node(arena, n.a, env);
            let rv = (eval_node(arena, n.b, env) & 127) + 1;
            lv / rv
        }
        NK_XOR => eval_node(arena, n.a, env) ^ eval_node(arena, n.b, env),
        NK_COND => {
            let cv = eval_node(arena, n.a, env);
            if (cv & 1) != 0 { eval_node(arena, n.b, env) } else { eval_node(arena, n.c, env) }
        }
        _ => 0,
    }
}

fn gen_expr(sb: &mut Vec<u8>, st: &mut u64, depth: i64) {
    *st = st.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
    let r = (*st >> 32) as i64;
    if depth <= 0 {
        if (r & 1) == 0 {
            sb.push(b'v');
            sb.push(b'0' + ((r >> 1) & 7) as u8);
        } else {
            let s = (((r >> 1) & 4095) + 1).to_string();
            sb.extend_from_slice(s.as_bytes());
        }
        return;
    }
    let kind = r & 7;
    if kind == 0 {
        sb.extend_from_slice(b"?(");
        gen_expr(sb, st, depth - 1);
        sb.push(b',');
        gen_expr(sb, st, depth - 1);
        sb.push(b',');
        gen_expr(sb, st, depth - 1);
        sb.push(b')');
    } else if kind == 1 {
        sb.extend_from_slice(b"~(");
        gen_expr(sb, st, depth - 1);
        sb.push(b')');
    } else {
        sb.push(b'(');
        gen_expr(sb, st, depth - 1);
        let op = match kind { 3 => b'-', 4 => b'*', 5 => b'/', 6 => b'^', _ => b'+' };
        sb.push(op);
        gen_expr(sb, st, depth - 1);
        sb.push(b')');
    }
}

#[inline(never)]
fn run_arena_eval(src: &[u8], n_exprs: usize, reps: usize) -> u64 {
    let mut arena: Vec<AstNode> = Vec::with_capacity(131072);
    let mut roots: Vec<u32> = vec![0; n_exprs];
    let mut env = [0u64; 8];
    let mut acc: u64 = 0;

    for rep in 0..reps {
        arena.clear();
        let mut p = Parser { src, pos: 0, arena: &mut arena };
        let mut count = 0;
        while count < n_exprs && p.pos < p.src.len() {
            roots[count] = parse_expr(&mut p);
            skip_ws(&mut p);
            if p.pos < p.src.len() && p.src[p.pos] == b';' { p.pos += 1; }
            count += 1;
        }
        for pass in 0..240usize {
            for k in 0..8usize {
                env[k] = (rep * 131 + pass * 17 + k * 7 + 3) as u64;
            }
            for i in 0..count {
                let v = eval_node(&arena, roots[i], &env);
                acc ^= v.wrapping_add((i as u64).wrapping_mul(2654435761));
            }
        }
    }
    acc
}

fn main() {
    let n_exprs = 32usize;
    let reps = 12usize;
    let mut sb = Vec::with_capacity(65536);
    let mut seed: u64 = 0x123456789ABCDEF0;
    for _ in 0..n_exprs {
        gen_expr(&mut sb, &mut seed, 5);
        sb.push(b';');
    }

    let t0 = Instant::now();
    let digest = run_arena_eval(&sb, n_exprs, reps);
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let chk = (digest & 0x7FFFFFFFFFFFFFFF) as i64;
    println!("time_ms={:.3} checksum={}", dt_ms, chk);
}
