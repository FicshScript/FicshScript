// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package main

import (
	"fmt"
	"sync"
	"time"
)

const (
	radixN       = 8388608
	radixThreads = 8
	radixChunk   = radixN / radixThreads
	radixRounds  = 2
)

type Barrier struct {
	mu      sync.Mutex
	cond    *sync.Cond
	target  int
	arrived int
	gen     int
}

func newBarrier(target int) *Barrier {
	b := &Barrier{target: target}
	b.cond = sync.NewCond(&b.mu)
	return b
}

func (b *Barrier) wait() {
	b.mu.Lock()
	myGen := b.gen
	b.arrived++
	if b.arrived >= b.target {
		b.arrived = 0
		b.gen++
		b.cond.Broadcast()
		b.mu.Unlock()
		return
	}
	for b.gen == myGen {
		b.cond.Wait()
	}
	b.mu.Unlock()
}

func radixBody(tid int, orig []uint64, src []uint64, dst []uint64, hist []uint64, offsets []uint64, bar *Barrier) {
	start := tid * radixChunk
	end := start + radixChunk
	hbase := tid * 256

	var localHist [256]uint64
	var localOff [256]uint64

	for round := 0; round < radixRounds; round++ {
		copy(src[start:end], orig[start:end])
		bar.wait()

		curSrc := src
		curDst := dst
		for pass := 0; pass < 8; pass++ {
			shift := uint(pass * 8)
			for b := 0; b < 256; b++ {
				localHist[b] = 0
			}
			for i := start; i < end; i++ {
				v := curSrc[i]
				localHist[(v>>shift)&0xFF]++
			}
			for b := 0; b < 256; b++ {
				hist[hbase+b] = localHist[b]
			}

			bar.wait()

			if tid == 0 {
				var pos uint64
				for b := 0; b < 256; b++ {
					for t := 0; t < radixThreads; t++ {
						idx := t*256 + b
						c := hist[idx]
						offsets[idx] = pos
						pos += c
					}
				}
			}

			bar.wait()

			for b := 0; b < 256; b++ {
				localOff[b] = offsets[hbase+b]
			}
			for i := start; i < end; i++ {
				v := curSrc[i]
				bucket := (v >> shift) & 0xFF
				dstIdx := localOff[bucket]
				localOff[bucket] = dstIdx + 1
				curDst[dstIdx] = v
			}

			curSrc, curDst = curDst, curSrc
			bar.wait()
		}
	}
}

func main() {
	orig := make([]uint64, radixN)
	state := uint64(0x123456789ABCDEF0)
	for i := 0; i < radixN; i++ {
		state += 0x9E3779B97F4A7C15
		z := state
		z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9
		z = (z ^ (z >> 27)) * 0x94D049BB133111EB
		orig[i] = z ^ (z >> 31)
	}

	src := make([]uint64, radixN)
	dst := make([]uint64, radixN)
	hist := make([]uint64, radixThreads*256)
	offsets := make([]uint64, radixThreads*256)
	bar := newBarrier(radixThreads)

	var wg sync.WaitGroup
	wg.Add(radixThreads - 1)
	for t := 1; t < radixThreads; t++ {
		tid := t
		go func() {
			defer wg.Done()
			bar.wait()
			radixBody(tid, orig, src, dst, hist, offsets, bar)
		}()
	}

	t0 := time.Now()
	bar.wait()
	radixBody(0, orig, src, dst, hist, offsets, bar)
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	wg.Wait()

	var violations uint64
	for i := 1; i < radixN; i++ {
		if src[i] < src[i-1] {
			violations++
		}
	}

	acc := violations * 0x9E3779B97F4A7C15
	for k := 0; k < 7; k++ {
		idx := (k * radixN) / 7
		acc ^= src[idx] * uint64(k+1)
		acc = (acc << 7) | (acc >> 57)
	}
	acc ^= src[radixN-1] * 8
	chk := int64(acc & 0x7FFFFFFFFFFFFFFF)

	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chk)
}
