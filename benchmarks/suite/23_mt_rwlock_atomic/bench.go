// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package main

import (
	"fmt"
	"runtime"
	"sync"
	"sync/atomic"
	"time"
)

const (
	tblLen = 1024
	invSum = uint64(1000000)
	qCap   = uint64(1024)
	qMask  = uint64(1023)
)

type PairSlot struct {
	a uint64
	b uint64
}

type MpmcCell struct {
	seq atomic.Uint64
	val atomic.Uint64
	pad [6]uint64
}

type MpmcQueue struct {
	enqPos atomic.Uint64
	padA   [7]uint64
	deqPos atomic.Uint64
	padB   [7]uint64
	cells  []MpmcCell
}

func newMpmcQueue() *MpmcQueue {
	cells := make([]MpmcCell, qCap)
	for i := uint64(0); i < qCap; i++ {
		cells[i].seq.Store(i)
	}
	return &MpmcQueue{cells: cells}
}

func (q *MpmcQueue) enq(val uint64) {
	pos := q.enqPos.Load()
	for {
		cell := &q.cells[pos&qMask]
		seq := cell.seq.Load()
		dif := int64(seq) - int64(pos)
		if dif == 0 {
			if q.enqPos.CompareAndSwap(pos, pos+1) {
				cell.val.Store(val)
				cell.seq.Store(pos + 1)
				return
			}
			pos = q.enqPos.Load()
		} else if dif < 0 {
			runtime.Gosched()
			pos = q.enqPos.Load()
		} else {
			pos = q.enqPos.Load()
		}
	}
}

func (q *MpmcQueue) deq() uint64 {
	pos := q.deqPos.Load()
	for {
		cell := &q.cells[pos&qMask]
		seq := cell.seq.Load()
		dif := int64(seq) - int64(pos+1)
		if dif == 0 {
			if q.deqPos.CompareAndSwap(pos, pos+1) {
				v := cell.val.Load()
				cell.seq.Store(pos + qCap)
				return v
			}
			pos = q.deqPos.Load()
		} else if dif < 0 {
			runtime.Gosched()
			pos = q.deqPos.Load()
		} else {
			pos = q.deqPos.Load()
		}
	}
}

func main() {
	tbl := make([]PairSlot, tblLen)
	for i := 0; i < tblLen; i++ {
		a := uint64(i*13 + 7)
		tbl[i] = PairSlot{a: a, b: invSum - a}
	}
	var rw sync.RWMutex
	q := newMpmcQueue()

	t0 := time.Now()

	var wgA sync.WaitGroup
	readSums := make([]uint64, 8)
	for tid := 0; tid < 8; tid++ {
		wgA.Add(1)
		go func(id int) {
			defer wgA.Done()
			var acc uint64
			st := uint64(id+1) * 0x9E3779B97F4A7C15
			for i := int64(0); i < 30000; i++ {
				st = st*6364136223846793005 + 1442695040888963407
				idx := int((st >> 32) & 1023)
				if i%10 == 0 {
					delta := uint64((id+1)*17 + int(i&63))
					rw.Lock()
					tbl[idx].a += delta
					tbl[idx].b -= delta
					rw.Unlock()
				} else {
					rw.RLock()
					s0 := tbl[idx].a + tbl[idx].b
					idx2 := (idx + 7) & 1023
					s1 := tbl[idx2].a + tbl[idx2].b
					rw.RUnlock()
					acc += s0 + s1
				}
			}
			readSums[id] = acc
		}(tid)
	}
	wgA.Wait()
	var phaseASum uint64
	for _, s := range readSums {
		phaseASum += s
	}
	var tblSumA uint64
	for i := 0; i < tblLen; i++ {
		tblSumA += tbl[i].a
	}

	var wgP, wgC sync.WaitGroup
	consSums := make([]uint64, 4)
	for k := 0; k < 4; k++ {
		wgC.Add(1)
		go func(id int) {
			defer wgC.Done()
			var acc uint64
			for i := 0; i < 200000; i++ {
				acc += q.deq()
			}
			consSums[id] = acc
		}(k)
	}
	for k := 0; k < 4; k++ {
		wgP.Add(1)
		go func(id int) {
			defer wgP.Done()
			base := (uint64(id) << 20) + 1
			for i := uint64(0); i < 200000; i++ {
				q.enq(base + i)
			}
		}(k)
	}
	wgP.Wait()
	wgC.Wait()
	var phaseBSum uint64
	for _, s := range consSums {
		phaseBSum += s
	}

	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6
	digest := phaseASum ^ (tblSumA * 2654435761) ^ phaseBSum
	chk := int64(digest & 0x7FFFFFFFFFFFFFFF)
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chk)
}
