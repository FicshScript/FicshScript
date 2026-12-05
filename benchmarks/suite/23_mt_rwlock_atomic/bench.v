// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import sync
import sync.stdatomic
import time

const tbl_len = 1024
const inv_sum = u64(1000000)
const q_cap = u64(1024)
const q_mask = u64(1023)

struct PairSlot {
mut:
	a u64
	b u64
}

struct RwShared {
mut:
	rw  &sync.RwMutex
	tbl []PairSlot
}

fn rw_worker(mut sh RwShared, tid int, ops i64) u64 {
	mut acc := u64(0)
	mut st := u64(tid + 1) * u64(0x9E3779B97F4A7C15)
	for i in 0 .. ops {
		st = st * u64(6364136223846793005) + u64(1442695040888963407)
		idx := int((st >> 32) & u64(1023))
		if (i % 10) == 0 {
			delta := u64((tid + 1) * 17 + int(i & 63))
			sh.rw.lock()
			sh.tbl[idx].a += delta
			sh.tbl[idx].b -= delta
			sh.rw.unlock()
		} else {
			sh.rw.rlock()
			s0 := sh.tbl[idx].a + sh.tbl[idx].b
			idx2 := (idx + 7) & 1023
			s1 := sh.tbl[idx2].a + sh.tbl[idx2].b
			sh.rw.runlock()
			acc += s0 + s1
		}
	}
	return acc
}

struct MpmcCell {
mut:
	seq &stdatomic.AtomicVal[u64]
	val &stdatomic.AtomicVal[u64]
}

struct MpmcQueue {
mut:
	enq_pos &stdatomic.AtomicVal[u64]
	deq_pos &stdatomic.AtomicVal[u64]
	cells   []MpmcCell
}

fn new_mpmc_queue() &MpmcQueue {
	mut cells := []MpmcCell{cap: int(q_cap)}
	for i in 0 .. int(q_cap) {
		cells << MpmcCell{
			seq: stdatomic.new_atomic[u64](u64(i))
			val: stdatomic.new_atomic[u64](u64(0))
		}
	}
	return &MpmcQueue{
		enq_pos: stdatomic.new_atomic[u64](u64(0))
		deq_pos: stdatomic.new_atomic[u64](u64(0))
		cells: cells
	}
}

fn (mut q MpmcQueue) enq(val u64) {
	mut pos := q.enq_pos.load()
	for {
		mut cell := q.cells[int(pos & q_mask)]
		seq := cell.seq.load()
		dif := i64(seq) - i64(pos)
		if dif == 0 {
			if q.enq_pos.compare_and_swap(pos, pos + 1) {
				cell.val.store(val)
				cell.seq.store(pos + 1)
				return
			}
			pos = q.enq_pos.load()
		} else {
			pos = q.enq_pos.load()
		}
	}
}

fn (mut q MpmcQueue) deq() u64 {
	mut pos := q.deq_pos.load()
	for {
		mut cell := q.cells[int(pos & q_mask)]
		seq := cell.seq.load()
		dif := i64(seq) - i64(pos + 1)
		if dif == 0 {
			if q.deq_pos.compare_and_swap(pos, pos + 1) {
				v := cell.val.load()
				cell.seq.store(pos + q_cap)
				return v
			}
			pos = q.deq_pos.load()
		} else {
			pos = q.deq_pos.load()
		}
	}
	return u64(0)
}

fn mpmc_prod(mut q MpmcQueue, tid int, count int) {
	base := (u64(tid) << 20) + u64(1)
	for i in 0 .. count {
		q.enq(base + u64(i))
	}
}

fn mpmc_cons(mut q MpmcQueue, count int) u64 {
	mut acc := u64(0)
	for _ in 0 .. count {
		acc += q.deq()
	}
	return acc
}

fn main() {
	mut tbl := []PairSlot{len: tbl_len}
	for i in 0 .. tbl_len {
		a := u64(i * 13 + 7)
		tbl[i] = PairSlot{
			a: a
			b: inv_sum - a
		}
	}
	mut sh := &RwShared{
		rw: sync.new_rwmutex()
		tbl: tbl
	}
	mut q := new_mpmc_queue()

	sw := time.new_stopwatch()

	mut rw_ths := []thread u64{cap: 8}
	for k in 0 .. 8 {
		rw_ths << spawn rw_worker(mut sh, k, 30000)
	}
	mut phase_a_sum := u64(0)
	for t in rw_ths {
		phase_a_sum += t.wait()
	}
	mut tbl_sum_a := u64(0)
	for i in 0 .. tbl_len {
		tbl_sum_a += sh.tbl[i].a
	}

	mut cths := []thread u64{cap: 4}
	for _ in 0 .. 4 {
		cths << spawn mpmc_cons(mut q, 200000)
	}
	mut pths := []thread{cap: 4}
	for k in 0 .. 4 {
		pths << spawn mpmc_prod(mut q, k, 200000)
	}
	pths.wait()
	mut phase_b_sum := u64(0)
	for t in cths {
		phase_b_sum += t.wait()
	}

	ms := f64(sw.elapsed().nanoseconds()) / 1e6
	digest := phase_a_sum ^ (tbl_sum_a * u64(2654435761)) ^ phase_b_sum
	chk := i64(digest & u64(0x7FFFFFFFFFFFFFFF))
	println('time_ms=${ms:.3f} checksum=${chk}')
}
