// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package main

import (
	"fmt"
	"time"
)

type Entity struct {
	x, y, vx, vy float64
	hp           int64
	tag          uint32
}

type Handle struct {
	idx uint32
	gen uint32
}

type Pool struct {
	data     []Entity
	gens     []uint32
	alive    []byte
	cap      int
	count    int
	nextFree int
}

func poolInit(cap int) Pool {
	gens := make([]uint32, cap)
	for i := 0; i < cap; i++ {
		gens[i] = 1
	}
	return Pool{
		data:  make([]Entity, cap),
		gens:  gens,
		alive: make([]byte, cap),
		cap:   cap,
	}
}

func (p *Pool) insert(val Entity) Handle {
	if p.count >= p.cap {
		return Handle{}
	}
	start := p.nextFree
	if start < 0 || start >= p.cap {
		start = 0
	}
	for i := start; i < p.cap; i++ {
		if p.alive[i] == 0 {
			p.alive[i] = 1
			p.data[i] = val
			p.count++
			nf := i + 1
			if nf >= p.cap {
				nf = 0
			}
			p.nextFree = nf
			return Handle{idx: uint32(i), gen: p.gens[i]}
		}
	}
	for i := 0; i < start; i++ {
		if p.alive[i] == 0 {
			p.alive[i] = 1
			p.data[i] = val
			p.count++
			p.nextFree = i + 1
			return Handle{idx: uint32(i), gen: p.gens[i]}
		}
	}
	return Handle{}
}

func (p *Pool) get(h Handle) *Entity {
	i := int(h.idx)
	if h.gen == 0 || i < 0 || i >= p.cap {
		return nil
	}
	if p.alive[i] == 0 || p.gens[i] != h.gen {
		return nil
	}
	return &p.data[i]
}

func (p *Pool) remove(h Handle) bool {
	i := int(h.idx)
	if h.gen == 0 || i < 0 || i >= p.cap {
		return false
	}
	if p.alive[i] == 0 || p.gens[i] != h.gen {
		return false
	}
	p.alive[i] = 0
	ng := p.gens[i] + 1
	if ng == 0 {
		ng = 1
	}
	p.gens[i] = ng
	p.count--
	if i < p.nextFree {
		p.nextFree = i
	}
	return true
}

//go:noinline
func runEcsSim(cap int, nLive int, ticks int) int64 {
	p := poolInit(cap)
	active := make([]Handle, nLive)
	var stale [200]Handle

	for i := 0; i < nLive; i++ {
		e := Entity{
			x: float64(i) * 0.5, y: float64(i) * 0.25,
			vx: 0.125, vy: -0.0625,
			hp: 100 + int64(i&63), tag: uint32(i & 255),
		}
		active[i] = p.insert(e)
	}

	var validCnt int64
	var staleOk int64
	for t := 0; t < ticks; t++ {
		for k := 0; k < 2000; k++ {
			slot := (k*19 + t*31) % nLive
			if k < 200 {
				stale[k] = active[slot]
			}
			p.remove(active[slot])
		}
		for k := 0; k < 2000; k++ {
			slot := (k*19 + t*31) % nLive
			e := Entity{
				x: float64(t) * 0.25, y: float64(k) * 0.5,
				vx: 0.25, vy: 0.125,
				hp: 50 + int64(k&31), tag: uint32((t + k) & 255),
			}
			active[slot] = p.insert(e)
		}
		for k := 0; k < 200; k++ {
			if p.get(stale[k]) == nil {
				staleOk++
			}
		}
		for i := 0; i < nLive; i++ {
			ep := p.get(active[i])
			if ep != nil {
				ep.x += ep.vx
				ep.y += ep.vy
				ep.hp++
				validCnt++
			}
		}
	}

	var hpSum int64
	for i := 0; i < nLive; i++ {
		ep := p.get(active[i])
		if ep != nil {
			hpSum += ep.hp + int64(ep.x)
		}
	}
	return hpSum + validCnt + staleOk
}

func main() {
	t0 := time.Now()
	chk := runEcsSim(65536, 40000, 400)
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chk)
}
