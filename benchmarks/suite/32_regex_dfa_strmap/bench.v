// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

const corpus_bytes = 12 * 1024 * 1024
const num_classes = 13
const num_states = 18
const dfa_dead = u8(255)

const tok_none = u8(0)
const tok_ident = u8(1)
const tok_hex = u8(2)
const tok_int = u8(3)
const tok_ipv4 = u8(4)
const tok_op = u8(5)
const tok_ws = u8(6)

const first_chars = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_'
const cont_chars = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_'
const hex_chars = '0123456789abcdefABCDEF'

struct DfaTables {
mut:
	cls    [256]u8
	accept [18]u8
	trans  [234]u8
}

struct StrEntry {
mut:
	hash  u64
	off   u32
	len   u32
	count u64
}

struct StrMap {
mut:
	entries []StrEntry
	len     int
	arena   []u8
}

@[inline]
fn splitmix64(mut state &u64) u64 {
	unsafe {
		*state += u64(0x9E3779B97F4A7C15)
		mut z := *state
		z = (z ^ (z >> 30)) * u64(0xBF58476D1CE4E5B9)
		z = (z ^ (z >> 27)) * u64(0x94D049BB133111EB)
		return z ^ (z >> 31)
	}
}

@[inline]
fn mix64(x u64) u64 {
	mut z := x + u64(0x9E3779B97F4A7C15)
	z = (z ^ (z >> 30)) * u64(0xBF58476D1CE4E5B9)
	z = (z ^ (z >> 27)) * u64(0x94D049BB133111EB)
	return z ^ (z >> 31)
}

fn init_dfa(mut t DfaTables) {
	for i := 0; i < 256; i++ {
		mut c := u8(12)
		if i == int(` `) || i == int(`\t`) || i == int(`\n`) || i == int(`\r`) {
			c = 0
		} else if i == int(`0`) {
			c = 1
		} else if i >= int(`1`) && i <= int(`9`) {
			c = 2
		} else if (i >= int(`a`) && i <= int(`f`)) || (i >= int(`A`) && i <= int(`F`)) {
			c = 3
		} else if i == int(`x`) || i == int(`X`) {
			c = 4
		} else if (i >= int(`g`) && i <= int(`z`)) || (i >= int(`G`) && i <= int(`Z`))
			|| i == int(`_`) {
			c = 5
		} else if i == int(`.`) {
			c = 6
		} else if i == int(`+`) || i == int(`-`) {
			c = 7
		} else if i == int(`=`) {
			c = 8
		} else if i == int(`!`) || i == int(`<`) || i == int(`>`) {
			c = 9
		} else if i == int(`&`) {
			c = 10
		} else if i == int(`|`) {
			c = 11
		}
		t.cls[i] = c
	}

	for i := 0; i < num_states; i++ {
		t.accept[i] = tok_none
	}
	t.accept[1] = tok_ws
	t.accept[2] = tok_int
	t.accept[3] = tok_int
	t.accept[4] = tok_ident
	t.accept[5] = tok_op
	t.accept[11] = tok_hex
	t.accept[17] = tok_ipv4

	for i := 0; i < num_states * num_classes; i++ {
		t.trans[i] = dfa_dead
	}

	t.trans[0 * num_classes + 0] = 1
	t.trans[0 * num_classes + 1] = 2
	t.trans[0 * num_classes + 2] = 3
	t.trans[0 * num_classes + 3] = 4
	t.trans[0 * num_classes + 4] = 4
	t.trans[0 * num_classes + 5] = 4
	t.trans[0 * num_classes + 7] = 5
	t.trans[0 * num_classes + 8] = 6
	t.trans[0 * num_classes + 9] = 7
	t.trans[0 * num_classes + 10] = 8
	t.trans[0 * num_classes + 11] = 9

	t.trans[1 * num_classes + 0] = 1

	t.trans[2 * num_classes + 1] = 3
	t.trans[2 * num_classes + 2] = 3
	t.trans[2 * num_classes + 4] = 10
	t.trans[2 * num_classes + 6] = 12

	t.trans[3 * num_classes + 1] = 3
	t.trans[3 * num_classes + 2] = 3
	t.trans[3 * num_classes + 6] = 12

	t.trans[4 * num_classes + 1] = 4
	t.trans[4 * num_classes + 2] = 4
	t.trans[4 * num_classes + 3] = 4
	t.trans[4 * num_classes + 4] = 4
	t.trans[4 * num_classes + 5] = 4

	t.trans[6 * num_classes + 8] = 5
	t.trans[7 * num_classes + 8] = 5
	t.trans[8 * num_classes + 10] = 5
	t.trans[9 * num_classes + 11] = 5

	t.trans[10 * num_classes + 1] = 11
	t.trans[10 * num_classes + 2] = 11
	t.trans[10 * num_classes + 3] = 11
	t.trans[11 * num_classes + 1] = 11
	t.trans[11 * num_classes + 2] = 11
	t.trans[11 * num_classes + 3] = 11

	t.trans[12 * num_classes + 1] = 13
	t.trans[12 * num_classes + 2] = 13
	t.trans[13 * num_classes + 1] = 13
	t.trans[13 * num_classes + 2] = 13
	t.trans[13 * num_classes + 6] = 14
	t.trans[14 * num_classes + 1] = 15
	t.trans[14 * num_classes + 2] = 15
	t.trans[15 * num_classes + 1] = 15
	t.trans[15 * num_classes + 2] = 15
	t.trans[15 * num_classes + 6] = 16
	t.trans[16 * num_classes + 1] = 17
	t.trans[16 * num_classes + 2] = 17
	t.trans[17 * num_classes + 1] = 17
	t.trans[17 * num_classes + 2] = 17
}

fn write_u64_dec(mut dst []u8, pos int, v_in u64) int {
	if v_in == 0 {
		dst[pos] = u8(`0`)
		return 1
	}
	mut tmp := [24]u8{}
	mut n := 0
	mut v := v_in
	for v > 0 {
		tmp[n] = u8(`0`) + u8(v % 10)
		n++
		v /= 10
	}
	for i := 0; i < n; i++ {
		dst[pos + i] = tmp[n - 1 - i]
	}
	return n
}

fn write_ident(mut dst []u8, pos int, id u64) int {
	h := mix64(id + 1)
	l := 5 + int(h & 7)
	dst[pos] = first_chars[int((h >> 3) % 53)]
	for i := 1; i < l; i++ {
		h2 := mix64(h ^ u64(i))
		dst[pos + i] = cont_chars[int(h2 % 63)]
	}
	return l
}

fn write_ipv4(mut dst []u8, pos int, id u64) int {
	h := mix64(id + u64(0x9E3779B97F4A7C15))
	mut p := 0
	p += write_u64_dec(mut dst, pos + p, h & 255)
	dst[pos + p] = u8(`.`)
	p++
	p += write_u64_dec(mut dst, pos + p, (h >> 8) & 255)
	dst[pos + p] = u8(`.`)
	p++
	p += write_u64_dec(mut dst, pos + p, (h >> 16) & 255)
	dst[pos + p] = u8(`.`)
	p++
	p += write_u64_dec(mut dst, pos + p, (h >> 24) & 255)
	return p
}

fn write_hex(mut dst []u8, pos int, h u64) int {
	dst[pos] = u8(`0`)
	dst[pos + 1] = u8(`x`)
	digits := 4 + int(h & 7)
	mut v := h >> 3
	for i := 0; i < digits; i++ {
		if i == 6 {
			v = mix64(h)
		}
		dst[pos + 2 + i] = hex_chars[int(v % 22)]
		v = (v >> 4) ^ (v * 5 + 1)
	}
	return 2 + digits
}

fn write_op(mut dst []u8, pos int, op_id u64) int {
	k := int(op_id & 7)
	match k {
		0 {
			dst[pos] = u8(`+`)
			return 1
		}
		1 {
			dst[pos] = u8(`-`)
			return 1
		}
		2 {
			dst[pos] = u8(`=`)
			dst[pos + 1] = u8(`=`)
			return 2
		}
		3 {
			dst[pos] = u8(`!`)
			dst[pos + 1] = u8(`=`)
			return 2
		}
		4 {
			dst[pos] = u8(`<`)
			dst[pos + 1] = u8(`=`)
			return 2
		}
		5 {
			dst[pos] = u8(`>`)
			dst[pos + 1] = u8(`=`)
			return 2
		}
		6 {
			dst[pos] = u8(`&`)
			dst[pos + 1] = u8(`&`)
			return 2
		}
		else {
			dst[pos] = u8(`|`)
			dst[pos + 1] = u8(`|`)
			return 2
		}
	}
}

fn generate_corpus(mut buf []u8) {
	total_len := buf.len
	mut rng := u64(0x5A17C0FFEE123456)
	mut pos := 0
	mut line_no := 0
	mut scratch := []u8{len: 128}

	for pos < total_len {
		mut p := 0
		p += write_ident(mut scratch, p, splitmix64(mut &rng) % 8192)
		scratch[p] = u8(` `)
		p++
		p += write_op(mut scratch, p, splitmix64(mut &rng))
		scratch[p] = u8(` `)
		p++
		r1 := splitmix64(mut &rng)
		if (r1 & 1) == 0 {
			p += write_ipv4(mut scratch, p, (r1 >> 1) % 4096)
		} else {
			p += write_hex(mut scratch, p, r1)
		}
		scratch[p] = u8(` `)
		p++
		p += write_op(mut scratch, p, splitmix64(mut &rng))
		scratch[p] = u8(` `)
		p++
		p += write_u64_dec(mut scratch, p, splitmix64(mut &rng) % 100000000)
		scratch[p] = u8(` `)
		p++
		p += write_ident(mut scratch, p, splitmix64(mut &rng) % 8192)
		if (line_no & 1) == 0 {
			scratch[p] = u8(`\n`)
		} else {
			scratch[p] = u8(` `)
		}
		p++
		line_no++

		if pos + p <= total_len {
			for i := 0; i < p; i++ {
				buf[pos + i] = scratch[i]
			}
			pos += p
		} else {
			for pos < total_len {
				buf[pos] = u8(` `)
				pos++
			}
		}
	}
}

@[inline]
fn fnv1a_slice(buf []u8, start int, slen int) u64 {
	mut h := u64(14695981039346656037)
	for i := 0; i < slen; i++ {
		h = (h ^ u64(buf[start + i])) * u64(1099511628211)
	}
	return h
}

@[inline]
fn bytes_eq(a []u8, a_off int, b []u8, b_off int, slen int) bool {
	for i := 0; i < slen; i++ {
		if a[a_off + i] != b[b_off + i] {
			return false
		}
	}
	return true
}

fn new_strmap() StrMap {
	return StrMap{
		entries: []StrEntry{len: 1024}
		len: 0
		arena: []u8{cap: 262144}
	}
}

fn (mut m StrMap) rehash() {
	new_cap := m.entries.len * 2
	mut new_entries := []StrEntry{len: new_cap}
	mask := u64(new_cap - 1)
	for e in m.entries {
		if e.len > 0 {
			mut slot := e.hash & mask
			for new_entries[int(slot)].len > 0 {
				slot = (slot + 1) & mask
			}
			new_entries[int(slot)] = e
		}
	}
	m.entries = new_entries
}

@[inline]
fn (mut m StrMap) inc(buf []u8, start int, slen int) {
	h := fnv1a_slice(buf, start, slen)
	if (m.len + 1) * 10 >= m.entries.len * 7 {
		m.rehash()
	}
	mask := u64(m.entries.len - 1)
	mut slot := int(h & mask)
	for {
		if m.entries[slot].len == 0 {
			off := m.arena.len
			for i := 0; i < slen; i++ {
				m.arena << buf[start + i]
			}
			m.entries[slot] = StrEntry{
				hash: h
				off: u32(off)
				len: u32(slen)
				count: 1
			}
			m.len++
			return
		}
		if m.entries[slot].hash == h && int(m.entries[slot].len) == slen
			&& bytes_eq(m.arena, int(m.entries[slot].off), buf, start, slen) {
			m.entries[slot].count++
			return
		}
		slot = int((u64(slot) + 1) & mask)
	}
}

@[inline]
fn (m &StrMap) probe(buf []u8, start int, slen int) u64 {
	h := fnv1a_slice(buf, start, slen)
	mask := u64(m.entries.len - 1)
	mut slot := int(h & mask)
	for {
		e := m.entries[slot]
		if e.len == 0 {
			return 0
		}
		if e.hash == h && int(e.len) == slen
			&& bytes_eq(m.arena, int(e.off), buf, start, slen) {
			return e.count
		}
		slot = int((u64(slot) + 1) & mask)
	}
	return 0
}

@[noinline]
fn run_dfa_strmap(dfa &DfaTables, buf []u8) i64 {
	mut m := new_strmap()
	mut counts := [7]u64{}
	n := buf.len
	mut pos := 0

	for pos < n {
		tok_start := pos
		mut state := 0
		mut last_tok := tok_none
		mut last_end := pos
		mut cur := pos
		for cur < n {
			c := int(dfa.cls[buf[cur]])
			ns := dfa.trans[state * num_classes + c]
			if ns == dfa_dead {
				break
			}
			state = int(ns)
			cur++
			acc := dfa.accept[state]
			if acc != tok_none {
				last_tok = acc
				last_end = cur
			}
		}
		if last_tok == tok_none {
			pos++
			continue
		}
		pos = last_end
		counts[int(last_tok)]++
		if last_tok == tok_ident || last_tok == tok_ipv4 {
			m.inc(buf, tok_start, last_end - tok_start)
		}
	}

	mut freq_hash := u64(0xCBF29CE484222325)
	for e in m.entries {
		if e.len > 0 {
			freq := m.probe(m.arena, int(e.off), int(e.len))
			freq_hash = freq_hash * u64(0x9E3779B97F4A7C15) +
				(e.hash ^ (freq << 7) ^ (u64(e.len) << 3))
		}
	}

	mut chk := freq_hash ^ u64(m.len) ^ u64(m.arena.len)
	for t := 1; t <= 6; t++ {
		chk = (chk * 131) ^ counts[t]
	}
	return i64(chk & u64(0x7FFFFFFFFFFFFFFF))
}

fn main() {
	mut dfa := DfaTables{}
	init_dfa(mut dfa)
	mut corpus := []u8{len: corpus_bytes}
	generate_corpus(mut corpus)

	sw := time.new_stopwatch()
	chk := run_dfa_strmap(&dfa, corpus)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6
	println('time_ms=${ms:.3f} checksum=${chk}')
}
