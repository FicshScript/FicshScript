// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

struct Entity {
mut:
	x   f64
	y   f64
	vx  f64
	vy  f64
	hp  i64
	tag u32
}

struct Handle {
	idx u32
	gen u32
}

struct Pool {
mut:
	data      []Entity
	gens      []u32
	alive     []u8
	cap       int
	count     int
	next_free int
}

fn pool_init(cap int) Pool {
	mut gens := []u32{len: cap, init: u32(1)}
	return Pool{
		data: []Entity{len: cap}
		gens: gens
		alive: []u8{len: cap}
		cap: cap
	}
}

fn (mut p Pool) insert(val Entity) Handle {
	if p.count >= p.cap {
		return Handle{}
	}
	mut start := p.next_free
	if start < 0 || start >= p.cap {
		start = 0
	}
	for i := start; i < p.cap; i++ {
		if p.alive[i] == 0 {
			p.alive[i] = 1
			p.data[i] = val
			p.count++
			mut nf := i + 1
			if nf >= p.cap {
				nf = 0
			}
			p.next_free = nf
			return Handle{u32(i), p.gens[i]}
		}
	}
	for i := 0; i < start; i++ {
		if p.alive[i] == 0 {
			p.alive[i] = 1
			p.data[i] = val
			p.count++
			p.next_free = i + 1
			return Handle{u32(i), p.gens[i]}
		}
	}
	return Handle{}
}

fn (p &Pool) get_idx(h Handle) int {
	i := int(h.idx)
	if h.gen == 0 || i < 0 || i >= p.cap {
		return -1
	}
	if p.alive[i] == 0 || p.gens[i] != h.gen {
		return -1
	}
	return i
}

fn (mut p Pool) remove(h Handle) bool {
	i := int(h.idx)
	if h.gen == 0 || i < 0 || i >= p.cap {
		return false
	}
	if p.alive[i] == 0 || p.gens[i] != h.gen {
		return false
	}
	p.alive[i] = 0
	mut ng := p.gens[i] + 1
	if ng == 0 {
		ng = 1
	}
	p.gens[i] = ng
	p.count--
	if i < p.next_free {
		p.next_free = i
	}
	return true
}

@[noinline]
fn run_ecs_sim(cap int, n_live int, ticks int) i64 {
	mut p := pool_init(cap)
	mut active := []Handle{len: n_live}
	mut stale := []Handle{len: 200}

	for i in 0 .. n_live {
		e := Entity{
			x: f64(i) * 0.5
			y: f64(i) * 0.25
			vx: 0.125
			vy: -0.0625
			hp: 100 + i64(i & 63)
			tag: u32(i & 255)
		}
		active[i] = p.insert(e)
	}

	mut valid_cnt := i64(0)
	mut stale_ok := i64(0)
	for t in 0 .. ticks {
		for k in 0 .. 2000 {
			slot := (k * 19 + t * 31) % n_live
			if k < 200 {
				stale[k] = active[slot]
			}
			p.remove(active[slot])
		}
		for k in 0 .. 2000 {
			slot := (k * 19 + t * 31) % n_live
			e := Entity{
				x: f64(t) * 0.25
				y: f64(k) * 0.5
				vx: 0.25
				vy: 0.125
				hp: 50 + i64(k & 31)
				tag: u32((t + k) & 255)
			}
			active[slot] = p.insert(e)
		}
		for k in 0 .. 200 {
			if p.get_idx(stale[k]) < 0 {
				stale_ok++
			}
		}
		for i in 0 .. n_live {
			idx := p.get_idx(active[i])
			if idx >= 0 {
				p.data[idx].x += p.data[idx].vx
				p.data[idx].y += p.data[idx].vy
				p.data[idx].hp++
				valid_cnt++
			}
		}
	}

	mut hp_sum := i64(0)
	for i in 0 .. n_live {
		idx := p.get_idx(active[i])
		if idx >= 0 {
			hp_sum += p.data[idx].hp + i64(p.data[idx].x)
		}
	}
	return hp_sum + valid_cnt + stale_ok
}

fn main() {
	sw := time.new_stopwatch()
	chk := run_ecs_sim(65536, 40000, 400)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6
	println('time_ms=${ms:.3f} checksum=${chk}')
}
