// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package main

import (
	"fmt"
	"strconv"
	"time"
)

const (
	nkLit  = 0
	nkVar  = 1
	nkNeg  = 2
	nkAdd  = 3
	nkSub  = 4
	nkMul  = 5
	nkDiv  = 6
	nkXor  = 7
	nkCond = 8
)

type AstNode struct {
	kind int64
	val  uint64
	a    *AstNode
	b    *AstNode
	c    *AstNode
}

type Arena struct {
	nodes []AstNode
	pos   int
}

func (ar *Arena) alloc(kind int64, val uint64, a, b, c *AstNode) *AstNode {
	n := &ar.nodes[ar.pos]
	ar.pos++
	n.kind = kind
	n.val = val
	n.a = a
	n.b = b
	n.c = c
	return n
}

type Parser struct {
	src   []byte
	pos   int
	arena *Arena
}

func (p *Parser) skipWS() {
	for p.pos < len(p.src) {
		ch := p.src[p.pos]
		if ch == ' ' || ch == '\t' || ch == '\n' {
			p.pos++
		} else {
			break
		}
	}
}

func (p *Parser) parseExpr() *AstNode { return p.parseXor() }

func (p *Parser) parseXor() *AstNode {
	left := p.parseAdd()
	for {
		p.skipWS()
		if p.pos < len(p.src) && p.src[p.pos] == '^' {
			p.pos++
			right := p.parseAdd()
			left = p.arena.alloc(nkXor, 0, left, right, nil)
		} else {
			break
		}
	}
	return left
}

func (p *Parser) parseAdd() *AstNode {
	left := p.parseMul()
	for {
		p.skipWS()
		if p.pos >= len(p.src) {
			break
		}
		ch := p.src[p.pos]
		if ch == '+' {
			p.pos++
			right := p.parseMul()
			left = p.arena.alloc(nkAdd, 0, left, right, nil)
		} else if ch == '-' {
			p.pos++
			right := p.parseMul()
			left = p.arena.alloc(nkSub, 0, left, right, nil)
		} else {
			break
		}
	}
	return left
}

func (p *Parser) parseMul() *AstNode {
	left := p.parseUnary()
	for {
		p.skipWS()
		if p.pos >= len(p.src) {
			break
		}
		ch := p.src[p.pos]
		if ch == '*' {
			p.pos++
			right := p.parseUnary()
			left = p.arena.alloc(nkMul, 0, left, right, nil)
		} else if ch == '/' {
			p.pos++
			right := p.parseUnary()
			left = p.arena.alloc(nkDiv, 0, left, right, nil)
		} else {
			break
		}
	}
	return left
}

func (p *Parser) parseUnary() *AstNode {
	p.skipWS()
	if p.pos < len(p.src) && p.src[p.pos] == '~' {
		p.pos++
		sub := p.parseUnary()
		return p.arena.alloc(nkNeg, 0, sub, nil, nil)
	}
	return p.parseAtom()
}

func (p *Parser) parseAtom() *AstNode {
	p.skipWS()
	if p.pos >= len(p.src) {
		return p.arena.alloc(nkLit, 0, nil, nil, nil)
	}
	ch := p.src[p.pos]
	if ch == '(' {
		p.pos++
		inner := p.parseExpr()
		p.skipWS()
		if p.pos < len(p.src) && p.src[p.pos] == ')' {
			p.pos++
		}
		return inner
	}
	if ch == '?' {
		p.pos++
		p.skipWS()
		if p.pos < len(p.src) && p.src[p.pos] == '(' {
			p.pos++
		}
		cond := p.parseExpr()
		p.skipWS()
		if p.pos < len(p.src) && p.src[p.pos] == ',' {
			p.pos++
		}
		tBr := p.parseExpr()
		p.skipWS()
		if p.pos < len(p.src) && p.src[p.pos] == ',' {
			p.pos++
		}
		fBr := p.parseExpr()
		p.skipWS()
		if p.pos < len(p.src) && p.src[p.pos] == ')' {
			p.pos++
		}
		return p.arena.alloc(nkCond, 0, cond, tBr, fBr)
	}
	if ch == 'v' {
		p.pos++
		var idx uint64
		if p.pos < len(p.src) {
			idx = uint64(p.src[p.pos] - '0')
			p.pos++
		}
		return p.arena.alloc(nkVar, idx&7, nil, nil, nil)
	}
	var num uint64
	for p.pos < len(p.src) {
		d := p.src[p.pos]
		if d >= '0' && d <= '9' {
			num = num*10 + uint64(d-'0')
			p.pos++
		} else {
			break
		}
	}
	return p.arena.alloc(nkLit, num, nil, nil, nil)
}

func evalNode(n *AstNode, env *[8]uint64) uint64 {
	switch n.kind {
	case nkLit:
		return n.val
	case nkVar:
		return env[n.val]
	case nkNeg:
		return ^evalNode(n.a, env)
	case nkAdd:
		return evalNode(n.a, env) + evalNode(n.b, env)
	case nkSub:
		return evalNode(n.a, env) - evalNode(n.b, env)
	case nkMul:
		return evalNode(n.a, env) * evalNode(n.b, env)
	case nkDiv:
		lv := evalNode(n.a, env)
		rv := (evalNode(n.b, env) & 127) + 1
		return lv / rv
	case nkXor:
		return evalNode(n.a, env) ^ evalNode(n.b, env)
	case nkCond:
		cv := evalNode(n.a, env)
		if (cv & 1) != 0 {
			return evalNode(n.b, env)
		}
		return evalNode(n.c, env)
	default:
		return 0
	}
}

func genExpr(sb *[]byte, st *uint64, depth int) {
	*st = (*st)*6364136223846793005 + 1442695040888963407
	r := int64((*st) >> 32)
	if depth <= 0 {
		if (r & 1) == 0 {
			*sb = append(*sb, 'v', byte('0'+((r>>1)&7)))
		} else {
			*sb = strconv.AppendInt(*sb, ((r>>1)&4095)+1, 10)
		}
		return
	}
	kind := r & 7
	if kind == 0 {
		*sb = append(*sb, '?', '(')
		genExpr(sb, st, depth-1)
		*sb = append(*sb, ',')
		genExpr(sb, st, depth-1)
		*sb = append(*sb, ',')
		genExpr(sb, st, depth-1)
		*sb = append(*sb, ')')
	} else if kind == 1 {
		*sb = append(*sb, '~', '(')
		genExpr(sb, st, depth-1)
		*sb = append(*sb, ')')
	} else {
		*sb = append(*sb, '(')
		genExpr(sb, st, depth-1)
		op := byte('+')
		switch kind {
		case 3:
			op = '-'
		case 4:
			op = '*'
		case 5:
			op = '/'
		case 6:
			op = '^'
		}
		*sb = append(*sb, op)
		genExpr(sb, st, depth-1)
		*sb = append(*sb, ')')
	}
}

//go:noinline
func runArenaEval(src []byte, nExprs, reps int) uint64 {
	arena := Arena{nodes: make([]AstNode, 131072)}
	roots := make([]*AstNode, nExprs)
	var env [8]uint64
	var acc uint64

	for rep := 0; rep < reps; rep++ {
		arena.pos = 0
		p := Parser{src: src, pos: 0, arena: &arena}
		count := 0
		for count < nExprs && p.pos < len(p.src) {
			roots[count] = p.parseExpr()
			p.skipWS()
			if p.pos < len(p.src) && p.src[p.pos] == ';' {
				p.pos++
			}
			count++
		}
		for pass := 0; pass < 240; pass++ {
			for k := 0; k < 8; k++ {
				env[k] = uint64(rep*131 + pass*17 + k*7 + 3)
			}
			for i := 0; i < count; i++ {
				acc ^= evalNode(roots[i], &env) + uint64(i)*2654435761
			}
		}
	}
	return acc
}

func main() {
	const nExprs = 32
	const reps = 12
	sb := make([]byte, 0, 65536)
	var seed uint64 = 0x123456789ABCDEF0
	for i := 0; i < nExprs; i++ {
		genExpr(&sb, &seed, 5)
		sb = append(sb, ';')
	}

	t0 := time.Now()
	digest := runArenaEval(sb, nExprs, reps)
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	chk := int64(digest & 0x7FFFFFFFFFFFFFFF)
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chk)
}
