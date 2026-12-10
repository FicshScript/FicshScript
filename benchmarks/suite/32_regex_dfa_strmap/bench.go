// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package main

import (
	"bytes"
	"fmt"
	"time"
)

const (
	corpusBytes = 12 * 1024 * 1024
	numClasses  = 13
	numStates   = 18
	dfaDead     = 255

	tokNone  = 0
	tokIdent = 1
	tokHex   = 2
	tokInt   = 3
	tokIPv4  = 4
	tokOp    = 5
	tokWS    = 6
)

type DfaTables struct {
	cls    [256]uint8
	accept [numStates]uint8
	trans  [numStates * numClasses]uint8
}

type StrEntry struct {
	hash  uint64
	off   uint32
	len   uint32
	count uint64
}

type StrMap struct {
	entries []StrEntry
	length  int
	arena   []byte
}

func splitmix64(state *uint64) uint64 {
	*state += 0x9E3779B97F4A7C15
	z := *state
	z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9
	z = (z ^ (z >> 27)) * 0x94D049BB133111EB
	return z ^ (z >> 31)
}

func mix64(x uint64) uint64 {
	z := x + 0x9E3779B97F4A7C15
	z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9
	z = (z ^ (z >> 27)) * 0x94D049BB133111EB
	return z ^ (z >> 31)
}

func initDfa(t *DfaTables) {
	for i := 0; i < 256; i++ {
		c := uint8(12)
		if i == ' ' || i == '\t' || i == '\n' || i == '\r' {
			c = 0
		} else if i == '0' {
			c = 1
		} else if i >= '1' && i <= '9' {
			c = 2
		} else if (i >= 'a' && i <= 'f') || (i >= 'A' && i <= 'F') {
			c = 3
		} else if i == 'x' || i == 'X' {
			c = 4
		} else if (i >= 'g' && i <= 'z') || (i >= 'G' && i <= 'Z') || i == '_' {
			c = 5
		} else if i == '.' {
			c = 6
		} else if i == '+' || i == '-' {
			c = 7
		} else if i == '=' {
			c = 8
		} else if i == '!' || i == '<' || i == '>' {
			c = 9
		} else if i == '&' {
			c = 10
		} else if i == '|' {
			c = 11
		}
		t.cls[i] = c
	}

	t.accept[1] = tokWS
	t.accept[2] = tokInt
	t.accept[3] = tokInt
	t.accept[4] = tokIdent
	t.accept[5] = tokOp
	t.accept[11] = tokHex
	t.accept[17] = tokIPv4

	for i := range t.trans {
		t.trans[i] = dfaDead
	}

	t.trans[0*numClasses+0] = 1
	t.trans[0*numClasses+1] = 2
	t.trans[0*numClasses+2] = 3
	t.trans[0*numClasses+3] = 4
	t.trans[0*numClasses+4] = 4
	t.trans[0*numClasses+5] = 4
	t.trans[0*numClasses+7] = 5
	t.trans[0*numClasses+8] = 6
	t.trans[0*numClasses+9] = 7
	t.trans[0*numClasses+10] = 8
	t.trans[0*numClasses+11] = 9

	t.trans[1*numClasses+0] = 1

	t.trans[2*numClasses+1] = 3
	t.trans[2*numClasses+2] = 3
	t.trans[2*numClasses+4] = 10
	t.trans[2*numClasses+6] = 12

	t.trans[3*numClasses+1] = 3
	t.trans[3*numClasses+2] = 3
	t.trans[3*numClasses+6] = 12

	t.trans[4*numClasses+1] = 4
	t.trans[4*numClasses+2] = 4
	t.trans[4*numClasses+3] = 4
	t.trans[4*numClasses+4] = 4
	t.trans[4*numClasses+5] = 4

	t.trans[6*numClasses+8] = 5
	t.trans[7*numClasses+8] = 5
	t.trans[8*numClasses+10] = 5
	t.trans[9*numClasses+11] = 5

	t.trans[10*numClasses+1] = 11
	t.trans[10*numClasses+2] = 11
	t.trans[10*numClasses+3] = 11
	t.trans[11*numClasses+1] = 11
	t.trans[11*numClasses+2] = 11
	t.trans[11*numClasses+3] = 11

	t.trans[12*numClasses+1] = 13
	t.trans[12*numClasses+2] = 13
	t.trans[13*numClasses+1] = 13
	t.trans[13*numClasses+2] = 13
	t.trans[13*numClasses+6] = 14
	t.trans[14*numClasses+1] = 15
	t.trans[14*numClasses+2] = 15
	t.trans[15*numClasses+1] = 15
	t.trans[15*numClasses+2] = 15
	t.trans[15*numClasses+6] = 16
	t.trans[16*numClasses+1] = 17
	t.trans[16*numClasses+2] = 17
	t.trans[17*numClasses+1] = 17
	t.trans[17*numClasses+2] = 17
}

func writeU64Dec(dst []byte, v uint64) int {
	if v == 0 {
		dst[0] = '0'
		return 1
	}
	var tmp [24]byte
	n := 0
	for v > 0 {
		tmp[n] = byte('0' + (v % 10))
		n++
		v /= 10
	}
	for i := 0; i < n; i++ {
		dst[i] = tmp[n-1-i]
	}
	return n
}

func writeIdent(dst []byte, id uint64) int {
	const first = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_"
	const cont = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_"
	h := mix64(id + 1)
	l := 5 + int(h&7)
	dst[0] = first[(h>>3)%53]
	for i := 1; i < l; i++ {
		h2 := mix64(h ^ uint64(i))
		dst[i] = cont[h2%63]
	}
	return l
}

func writeIPv4(dst []byte, id uint64) int {
	h := mix64(id + 0x9E3779B97F4A7C15)
	p := 0
	p += writeU64Dec(dst[p:], h&255)
	dst[p] = '.'
	p++
	p += writeU64Dec(dst[p:], (h>>8)&255)
	dst[p] = '.'
	p++
	p += writeU64Dec(dst[p:], (h>>16)&255)
	dst[p] = '.'
	p++
	p += writeU64Dec(dst[p:], (h>>24)&255)
	return p
}

func writeHex(dst []byte, h uint64) int {
	const hexChars = "0123456789abcdefABCDEF"
	dst[0] = '0'
	dst[1] = 'x'
	digits := 4 + int(h&7)
	v := h >> 3
	for i := 0; i < digits; i++ {
		if i == 6 {
			v = mix64(h)
		}
		dst[2+i] = hexChars[v%22]
		v = (v >> 4) ^ (v*5 + 1)
	}
	return 2 + digits
}

var opsTable = [8]string{"+", "-", "==", "!=", "<=", ">=", "&&", "||"}

func writeOp(dst []byte, opID uint64) int {
	s := opsTable[opID&7]
	copy(dst, s)
	return len(s)
}

func generateCorpus(buf []byte) {
	totalLen := len(buf)
	var rng uint64 = 0x5A17C0FFEE123456
	pos := 0
	lineNo := 0
	var scratch [128]byte

	for pos < totalLen {
		p := 0
		p += writeIdent(scratch[p:], splitmix64(&rng)%8192)
		scratch[p] = ' '
		p++
		p += writeOp(scratch[p:], splitmix64(&rng))
		scratch[p] = ' '
		p++
		r1 := splitmix64(&rng)
		if (r1 & 1) == 0 {
			p += writeIPv4(scratch[p:], (r1>>1)%4096)
		} else {
			p += writeHex(scratch[p:], r1)
		}
		scratch[p] = ' '
		p++
		p += writeOp(scratch[p:], splitmix64(&rng))
		scratch[p] = ' '
		p++
		p += writeU64Dec(scratch[p:], splitmix64(&rng)%100000000)
		scratch[p] = ' '
		p++
		p += writeIdent(scratch[p:], splitmix64(&rng)%8192)
		if (lineNo & 1) == 0 {
			scratch[p] = '\n'
		} else {
			scratch[p] = ' '
		}
		p++
		lineNo++

		if pos+p <= totalLen {
			copy(buf[pos:pos+p], scratch[:p])
			pos += p
		} else {
			for pos < totalLen {
				buf[pos] = ' '
				pos++
			}
		}
	}
}

func fnv1a(p []byte) uint64 {
	var h uint64 = 14695981039346656037
	for _, b := range p {
		h ^= uint64(b)
		h *= 1099511628211
	}
	return h
}

func newStrMap() StrMap {
	return StrMap{
		entries: make([]StrEntry, 1024),
		arena:   make([]byte, 0, 262144),
	}
}

func (m *StrMap) rehash() {
	newCap := len(m.entries) * 2
	newEntries := make([]StrEntry, newCap)
	mask := uint64(newCap - 1)
	for i := range m.entries {
		e := m.entries[i]
		if e.len > 0 {
			slot := e.hash & mask
			for newEntries[slot].len > 0 {
				slot = (slot + 1) & mask
			}
			newEntries[slot] = e
		}
	}
	m.entries = newEntries
}

func (m *StrMap) inc(sl []byte) {
	h := fnv1a(sl)
	if (m.length+1)*10 >= len(m.entries)*7 {
		m.rehash()
	}
	mask := uint64(len(m.entries) - 1)
	slot := int(h & mask)
	for {
		e := &m.entries[slot]
		if e.len == 0 {
			off := len(m.arena)
			m.arena = append(m.arena, sl...)
			e.hash = h
			e.off = uint32(off)
			e.len = uint32(len(sl))
			e.count = 1
			m.length++
			return
		}
		off := int(e.off)
		l := int(e.len)
		if e.hash == h && l == len(sl) && bytes.Equal(m.arena[off:off+l], sl) {
			e.count++
			return
		}
		slot = int((uint64(slot) + 1) & mask)
	}
}

func (m *StrMap) probe(sl []byte) uint64 {
	h := fnv1a(sl)
	mask := uint64(len(m.entries) - 1)
	slot := int(h & mask)
	for {
		e := &m.entries[slot]
		if e.len == 0 {
			return 0
		}
		off := int(e.off)
		l := int(e.len)
		if e.hash == h && l == len(sl) && bytes.Equal(m.arena[off:off+l], sl) {
			return e.count
		}
		slot = int((uint64(slot) + 1) & mask)
	}
}

//go:noinline
func runDfaStrmap(dfa *DfaTables, buf []byte) int64 {
	m := newStrMap()
	var counts [7]uint64
	n := len(buf)
	pos := 0

	for pos < n {
		tokStart := pos
		var state uint8 = 0
		var lastTok uint8 = tokNone
		lastEnd := pos
		cur := pos
		for cur < n {
			c := dfa.cls[buf[cur]]
			ns := dfa.trans[int(state)*numClasses+int(c)]
			if ns == dfaDead {
				break
			}
			state = ns
			cur++
			acc := dfa.accept[state]
			if acc != tokNone {
				lastTok = acc
				lastEnd = cur
			}
		}
		if lastTok == tokNone {
			pos++
			continue
		}
		pos = lastEnd
		counts[lastTok]++
		if lastTok == tokIdent || lastTok == tokIPv4 {
			m.inc(buf[tokStart:lastEnd])
		}
	}

	var freqHash uint64 = 0xCBF29CE484222325
	for i := range m.entries {
		e := &m.entries[i]
		if e.len > 0 {
			off := int(e.off)
			l := int(e.len)
			freq := m.probe(m.arena[off : off+l])
			freqHash = freqHash*0x9E3779B97F4A7C15 + (e.hash ^ (freq << 7) ^ (uint64(e.len) << 3))
		}
	}

	chk := freqHash ^ uint64(m.length) ^ uint64(len(m.arena))
	for t := 1; t <= 6; t++ {
		chk = (chk * 131) ^ counts[t]
	}
	return int64(chk & 0x7FFFFFFFFFFFFFFF)
}

func main() {
	var dfa DfaTables
	initDfa(&dfa)
	corpus := make([]byte, corpusBytes)
	generateCorpus(corpus)

	t0 := time.Now()
	chk := runDfaStrmap(&dfa, corpus)
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chk)
}
