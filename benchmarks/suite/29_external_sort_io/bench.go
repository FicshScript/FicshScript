// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package main

import (
	"encoding/binary"
	"fmt"
	"io"
	"os"
	"time"
)

const (
	kRuns          = 16
	runRecs        = 131072
	totalRecs      = 2097152
	writeChunkRecs = 4096
	readBufRecs    = 2048
	recBytes       = 16
)

type Rec struct {
	key uint64
	val uint64
}

type HeapItem struct {
	key    uint64
	val    uint64
	runIdx int
}

func splitmix64(state *uint64) uint64 {
	*state += 0x9E3779B97F4A7C15
	z := *state
	z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9
	z = (z ^ (z >> 27)) * 0x94D049BB133111EB
	return z ^ (z >> 31)
}

func recLt(a, b Rec) bool {
	return a.key < b.key || (a.key == b.key && a.val < b.val)
}

func heapLt(a, b HeapItem) bool {
	return a.key < b.key || (a.key == b.key && a.val < b.val)
}

func sortRecs(arr []Rec, lo, hi int) {
	l := lo
	r := hi
	for l < r {
		pivot := arr[(l+r)>>1]
		i := l
		j := r
		for i <= j {
			for recLt(arr[i], pivot) {
				i++
			}
			for recLt(pivot, arr[j]) {
				j--
			}
			if i <= j {
				arr[i], arr[j] = arr[j], arr[i]
				i++
				j--
			}
		}
		if (j - l) < (r - i) {
			if l < j {
				sortRecs(arr, l, j)
			}
			l = i
		} else {
			if i < r {
				sortRecs(arr, i, r)
			}
			r = j
		}
	}
}

func siftDown(heap []HeapItem, n, idx int) {
	i := idx
	item := heap[i]
	for {
		left := (i << 1) + 1
		if left >= n {
			break
		}
		best := left
		right := left + 1
		if right < n && heapLt(heap[right], heap[left]) {
			best = right
		}
		if !heapLt(heap[best], item) {
			break
		}
		heap[i] = heap[best]
		i = best
	}
	heap[i] = item
}

func writeAllFile(f *os.File, buf []byte) error {
	off := 0
	for off < len(buf) {
		n, err := f.Write(buf[off:])
		if err != nil {
			return err
		}
		if n == 0 {
			return io.ErrShortWrite
		}
		off += n
	}
	return nil
}

func readFullChunk(f *os.File, buf []byte) (int, error) {
	off := 0
	for off < len(buf) {
		n, err := f.Read(buf[off:])
		off += n
		if err == io.EOF {
			break
		}
		if err != nil {
			return off, err
		}
		if n == 0 {
			break
		}
	}
	return off, nil
}

func packRecs(recs []Rec, raw []byte) {
	for idx, r := range recs {
		o := idx * recBytes
		binary.LittleEndian.PutUint64(raw[o:o+8], r.key)
		binary.LittleEndian.PutUint64(raw[o+8:o+16], r.val)
	}
}

func unpackRecs(raw []byte, recs []Rec, count int) {
	for idx := 0; idx < count; idx++ {
		o := idx * recBytes
		recs[idx] = Rec{
			key: binary.LittleEndian.Uint64(raw[o : o+8]),
			val: binary.LittleEndian.Uint64(raw[o+8 : o+16]),
		}
	}
}

func runPath(r int) string {
	return fmt.Sprintf("/tmp/fsbench_extsort_r%02d.bin", r)
}

func main() {
	runBuf := make([]Rec, runRecs)
	readBufs := make([]Rec, kRuns*readBufRecs)
	rawRead := make([]byte, readBufRecs*recBytes)
	outRecs := make([]Rec, writeChunkRecs)
	rawWrite := make([]byte, writeChunkRecs*recBytes)

	const outPath = "/tmp/fsbench_extsort_out.bin"
	var rng uint64 = 0x123456789ABCDEF0

	t0 := time.Now()

	// Phase 1: generate, sort, and write 16 runs in 64 KB chunks
	for r := 0; r < kRuns; r++ {
		for i := 0; i < runRecs; i++ {
			runBuf[i].key = splitmix64(&rng)
			runBuf[i].val = splitmix64(&rng)
		}
		sortRecs(runBuf, 0, runRecs-1)
		f, err := os.OpenFile(runPath(r), os.O_WRONLY|os.O_CREATE|os.O_TRUNC, 0o644)
		if err != nil {
			os.Exit(2)
		}
		for off := 0; off < runRecs; off += writeChunkRecs {
			packRecs(runBuf[off:off+writeChunkRecs], rawWrite)
			if err := writeAllFile(f, rawWrite); err != nil {
				f.Close()
				os.Exit(3)
			}
		}
		f.Close()
	}

	// Phase 2: 16-way binary min-heap merge with 32 KB read buffers and 64 KB write chunks
	files := make([]*os.File, kRuns)
	var rpos [kRuns]int
	var rlen [kRuns]int
	var heap [kRuns]HeapItem
	heapSz := 0

	for r := 0; r < kRuns; r++ {
		f, err := os.Open(runPath(r))
		if err != nil {
			for k := 0; k < r; k++ {
				files[k].Close()
			}
			os.Exit(4)
		}
		files[r] = f
		got, err := readFullChunk(f, rawRead)
		if err != nil {
			for k := 0; k <= r; k++ {
				files[k].Close()
			}
			os.Exit(5)
		}
		cnt := got / recBytes
		unpackRecs(rawRead[:cnt*recBytes], readBufs[r*readBufRecs:(r+1)*readBufRecs], cnt)
		rlen[r] = cnt
		if cnt > 0 {
			first := readBufs[r*readBufRecs]
			heap[heapSz] = HeapItem{key: first.key, val: first.val, runIdx: r}
			heapSz++
		}
	}
	for i := (heapSz >> 1) - 1; i >= 0; i-- {
		siftDown(heap[:], heapSz, i)
	}

	outF, err := os.OpenFile(outPath, os.O_WRONLY|os.O_CREATE|os.O_TRUNC, 0o644)
	if err != nil {
		for r := 0; r < kRuns; r++ {
			files[r].Close()
		}
		os.Exit(6)
	}

	outLen := 0
	mergedCnt := 0
	var prevKey uint64
	hasPrev := false
	var chk uint64

	for heapSz > 0 {
		top := heap[0]
		if hasPrev && top.key < prevKey {
			outF.Close()
			for r := 0; r < kRuns; r++ {
				files[r].Close()
			}
			os.Exit(7)
		}
		prevKey = top.key
		hasPrev = true
		chk = chk*31 + (top.key ^ top.val)

		outRecs[outLen] = Rec{key: top.key, val: top.val}
		outLen++
		mergedCnt++

		if outLen == writeChunkRecs {
			packRecs(outRecs, rawWrite)
			if err := writeAllFile(outF, rawWrite); err != nil {
				outF.Close()
				for r := 0; r < kRuns; r++ {
					files[r].Close()
				}
				os.Exit(8)
			}
			outLen = 0
		}

		r := top.runIdx
		rpos[r]++
		if rpos[r] == rlen[r] {
			got, err := readFullChunk(files[r], rawRead)
			if err != nil {
				outF.Close()
				for k := 0; k < kRuns; k++ {
					files[k].Close()
				}
				os.Exit(9)
			}
			cnt := got / recBytes
			unpackRecs(rawRead[:cnt*recBytes], readBufs[r*readBufRecs:(r+1)*readBufRecs], cnt)
			rlen[r] = cnt
			rpos[r] = 0
		}
		if rpos[r] < rlen[r] {
			nxt := readBufs[r*readBufRecs+rpos[r]]
			heap[0] = HeapItem{key: nxt.key, val: nxt.val, runIdx: r}
			siftDown(heap[:], heapSz, 0)
		} else {
			heapSz--
			if heapSz > 0 {
				heap[0] = heap[heapSz]
				siftDown(heap[:], heapSz, 0)
			}
		}
	}

	if outLen > 0 {
		packRecs(outRecs[:outLen], rawWrite[:outLen*recBytes])
		if err := writeAllFile(outF, rawWrite[:outLen*recBytes]); err != nil {
			outF.Close()
			for r := 0; r < kRuns; r++ {
				files[r].Close()
			}
			os.Exit(10)
		}
	}

	outF.Close()
	for r := 0; r < kRuns; r++ {
		files[r].Close()
	}

	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	for r := 0; r < kRuns; r++ {
		_ = os.Remove(runPath(r))
	}
	_ = os.Remove(outPath)

	if mergedCnt != totalRecs {
		os.Exit(11)
	}

	chkI := int64(chk & 0x7FFFFFFFFFFFFFFF)
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chkI)
}
