// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

const nk_lit = 0
const nk_var = 1
const nk_neg = 2
const nk_add = 3
const nk_sub = 4
const nk_mul = 5
const nk_div = 6
const nk_xor = 7
const nk_cond = 8

struct AstNode {
mut:
	kind i64
	val  u64
	a    int
	b    int
	c    int
}

struct Parser {
	src []u8
mut:
	pos   int
	arena []AstNode
	apos  int
}

@[inline]
fn (mut p Parser) alloc_node(kind i64, val u64, a int, b int, c int) int {
	idx := p.apos
	p.apos++
	p.arena[idx].kind = kind
	p.arena[idx].val = val
	p.arena[idx].a = a
	p.arena[idx].b = b
	p.arena[idx].c = c
	return idx
}

@[inline]
fn (mut p Parser) skip_ws() {
	for p.pos < p.src.len {
		ch := p.src[p.pos]
		if ch == ` ` || ch == `\t` || ch == `\n` {
			p.pos++
		} else {
			break
		}
	}
}

fn (mut p Parser) parse_expr() int {
	return p.parse_xor()
}

fn (mut p Parser) parse_xor() int {
	mut left := p.parse_add()
	for {
		p.skip_ws()
		if p.pos < p.src.len && p.src[p.pos] == `^` {
			p.pos++
			right := p.parse_add()
			left = p.alloc_node(nk_xor, 0, left, right, 0)
		} else {
			break
		}
	}
	return left
}

fn (mut p Parser) parse_add() int {
	mut left := p.parse_mul()
	for {
		p.skip_ws()
		if p.pos >= p.src.len {
			break
		}
		ch := p.src[p.pos]
		if ch == `+` {
			p.pos++
			right := p.parse_mul()
			left = p.alloc_node(nk_add, 0, left, right, 0)
		} else if ch == `-` {
			p.pos++
			right := p.parse_mul()
			left = p.alloc_node(nk_sub, 0, left, right, 0)
		} else {
			break
		}
	}
	return left
}

fn (mut p Parser) parse_mul() int {
	mut left := p.parse_unary()
	for {
		p.skip_ws()
		if p.pos >= p.src.len {
			break
		}
		ch := p.src[p.pos]
		if ch == `*` {
			p.pos++
			right := p.parse_unary()
			left = p.alloc_node(nk_mul, 0, left, right, 0)
		} else if ch == `/` {
			p.pos++
			right := p.parse_unary()
			left = p.alloc_node(nk_div, 0, left, right, 0)
		} else {
			break
		}
	}
	return left
}

fn (mut p Parser) parse_unary() int {
	p.skip_ws()
	if p.pos < p.src.len && p.src[p.pos] == `~` {
		p.pos++
		sub := p.parse_unary()
		return p.alloc_node(nk_neg, 0, sub, 0, 0)
	}
	return p.parse_atom()
}

fn (mut p Parser) parse_atom() int {
	p.skip_ws()
	if p.pos >= p.src.len {
		return p.alloc_node(nk_lit, 0, 0, 0, 0)
	}
	ch := p.src[p.pos]
	if ch == `(` {
		p.pos++
		inner := p.parse_expr()
		p.skip_ws()
		if p.pos < p.src.len && p.src[p.pos] == `)` {
			p.pos++
		}
		return inner
	}
	if ch == `?` {
		p.pos++
		p.skip_ws()
		if p.pos < p.src.len && p.src[p.pos] == `(` {
			p.pos++
		}
		cond := p.parse_expr()
		p.skip_ws()
		if p.pos < p.src.len && p.src[p.pos] == `,` {
			p.pos++
		}
		t_br := p.parse_expr()
		p.skip_ws()
		if p.pos < p.src.len && p.src[p.pos] == `,` {
			p.pos++
		}
		f_br := p.parse_expr()
		p.skip_ws()
		if p.pos < p.src.len && p.src[p.pos] == `)` {
			p.pos++
		}
		return p.alloc_node(nk_cond, 0, cond, t_br, f_br)
	}
	if ch == `v` {
		p.pos++
		mut idx := u64(0)
		if p.pos < p.src.len {
			idx = u64(p.src[p.pos] - `0`)
			p.pos++
		}
		return p.alloc_node(nk_var, idx & u64(7), 0, 0, 0)
	}
	mut num := u64(0)
	for p.pos < p.src.len {
		d := p.src[p.pos]
		if d >= `0` && d <= `9` {
			num = num * u64(10) + u64(d - `0`)
			p.pos++
		} else {
			break
		}
	}
	return p.alloc_node(nk_lit, num, 0, 0, 0)
}

fn eval_node(arena []AstNode, idx int, env []u64) u64 {
	n := arena[idx]
	match n.kind {
		nk_lit {
			return n.val
		}
		nk_var {
			return env[int(n.val)]
		}
		nk_neg {
			return ~eval_node(arena, n.a, env)
		}
		nk_add {
			return eval_node(arena, n.a, env) + eval_node(arena, n.b, env)
		}
		nk_sub {
			return eval_node(arena, n.a, env) - eval_node(arena, n.b, env)
		}
		nk_mul {
			return eval_node(arena, n.a, env) * eval_node(arena, n.b, env)
		}
		nk_div {
			lv := eval_node(arena, n.a, env)
			rv := (eval_node(arena, n.b, env) & u64(127)) + u64(1)
			return lv / rv
		}
		nk_xor {
			return eval_node(arena, n.a, env) ^ eval_node(arena, n.b, env)
		}
		nk_cond {
			cv := eval_node(arena, n.a, env)
			if (cv & u64(1)) != u64(0) {
				return eval_node(arena, n.b, env)
			}
			return eval_node(arena, n.c, env)
		}
		else {
			return u64(0)
		}
	}
}

fn gen_expr(mut sb []u8, mut st []u64, depth int) {
	st[0] = st[0] * u64(6364136223846793005) + u64(1442695040888963407)
	r := i64(st[0] >> 32)
	if depth <= 0 {
		if (r & 1) == 0 {
			sb << `v`
			sb << u8(`0` + ((r >> 1) & 7))
		} else {
			s := '${((r >> 1) & 4095) + 1}'
			for ch in s {
				sb << ch
			}
		}
		return
	}
	kind := r & 7
	if kind == 0 {
		sb << `?`
		sb << `(`
		gen_expr(mut sb, mut st, depth - 1)
		sb << `,`
		gen_expr(mut sb, mut st, depth - 1)
		sb << `,`
		gen_expr(mut sb, mut st, depth - 1)
		sb << `)`
	} else if kind == 1 {
		sb << `~`
		sb << `(`
		gen_expr(mut sb, mut st, depth - 1)
		sb << `)`
	} else {
		sb << `(`
		gen_expr(mut sb, mut st, depth - 1)
		mut op := `+`
		if kind == 3 {
			op = `-`
		} else if kind == 4 {
			op = `*`
		} else if kind == 5 {
			op = `/`
		} else if kind == 6 {
			op = `^`
		}
		sb << op
		gen_expr(mut sb, mut st, depth - 1)
		sb << `)`
	}
}

@[noinline]
fn run_arena_eval(src []u8, n_exprs int, reps int) u64 {
	mut p := Parser{
		src: src
		pos: 0
		arena: []AstNode{len: 131072}
		apos: 0
	}
	mut roots := []int{len: n_exprs}
	mut env := []u64{len: 8}
	mut acc := u64(0)

	for rep in 0 .. reps {
		p.pos = 0
		p.apos = 0
		mut count := 0
		for count < n_exprs && p.pos < p.src.len {
			roots[count] = p.parse_expr()
			p.skip_ws()
			if p.pos < p.src.len && p.src[p.pos] == `;` {
				p.pos++
			}
			count++
		}
		for pass in 0 .. 240 {
			for k in 0 .. 8 {
				env[k] = u64(rep * 131 + pass * 17 + k * 7 + 3)
			}
			for i in 0 .. count {
				acc ^= eval_node(p.arena, roots[i], env) + u64(i) * u64(2654435761)
			}
		}
	}
	return acc
}

fn main() {
	n_exprs := 32
	reps := 12
	mut sb := []u8{cap: 65536}
	mut seed := [u64(0x123456789ABCDEF0)]
	for _ in 0 .. n_exprs {
		gen_expr(mut sb, mut seed, 5)
		sb << `;`
	}

	sw := time.new_stopwatch()
	digest := run_arena_eval(sb, n_exprs, reps)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	chk := i64(digest & u64(0x7FFFFFFFFFFFFFFF))
	println('time_ms=${ms:.3f} checksum=${chk}')
}
