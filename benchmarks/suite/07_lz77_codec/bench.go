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

//go:noinline
func lz77Compress(src []byte, n int, dst []byte, head []int32) int {
	for i := 0; i < 4096; i++ {
		head[i] = -1
	}
	pos := 0
	outPos := 0
	for pos < n {
		flagPos := outPos
		outPos++
		var flags uint32
		for bit := 0; bit < 8 && pos < n; bit++ {
			matched := false
			if pos+3 <= n {
				b0 := uint32(src[pos])
				b1 := uint32(src[pos+1])
				b2 := uint32(src[pos+2])
				h := ((b0 << 10) ^ (b1 << 5) ^ b2) & 4095
				cand := int(head[h])
				head[h] = int32(pos)
				if cand >= 0 {
					dist := pos - cand
					if dist >= 1 && dist <= 4096 {
						maxLen := n - pos
						if maxLen > 18 {
							maxLen = 18
						}
						mlen := 0
						for mlen < maxLen && src[cand+mlen] == src[pos+mlen] {
							mlen++
						}
						if mlen >= 3 {
							tok := uint32(((dist - 1) << 4) | (mlen - 3))
							dst[outPos] = byte(tok & 255)
							dst[outPos+1] = byte((tok >> 8) & 255)
							outPos += 2
							flags |= 1 << uint32(bit)
							pos += mlen
							matched = true
						}
					}
				}
			}
			if !matched {
				dst[outPos] = src[pos]
				outPos++
				pos++
			}
		}
		dst[flagPos] = byte(flags)
	}
	return outPos
}

//go:noinline
func lz77Decompress(comp []byte, out []byte, n int) {
	ip := 0
	op := 0
	for op < n {
		flags := uint32(comp[ip])
		ip++
		for bit := 0; bit < 8 && op < n; bit++ {
			if (flags & (1 << uint32(bit))) == 0 {
				out[op] = comp[ip]
				op++
				ip++
			} else {
				tok := int(comp[ip]) | (int(comp[ip+1]) << 8)
				ip += 2
				dist := (tok >> 4) + 1
				mlen := (tok & 15) + 3
				base := op - dist
				for k := 0; k < mlen; k++ {
					out[op+k] = out[base+k]
				}
				op += mlen
			}
		}
	}
}

func fnv1a(p []byte) uint64 {
	var h uint64 = 0xcbf29ce484222325
	const prime uint64 = 0x00000100000001b3
	for _, b := range p {
		h = (h ^ uint64(b)) * prime
	}
	return h
}

func main() {
	const n = 4194304
	const dstCap = n + (n / 4) + 256
	src := make([]byte, n)
	comp := make([]byte, dstCap)
	out := make([]byte, n)
	head := make([]int32, 4096)

	var dict [256]byte
	var st uint64 = 0x9E3779B97F4A7C15
	for i := 0; i < 256; i++ {
		st ^= st << 13; st ^= st >> 7; st ^= st << 17
		dict[i] = byte(32 + (st & 63))
	}
	p := 0
	for p < n {
		st ^= st << 13; st ^= st >> 7; st ^= st << 17
		if (st & 3) != 0 {
			slot := int((st>>4)&15) * 16
			for k := 0; k < 16 && p < n; k++ {
				src[p] = dict[slot+k]
				p++
			}
		} else {
			for k := 0; k < 16 && p < n; k++ {
				st ^= st << 13; st ^= st >> 7; st ^= st << 17
				src[p] = byte(65 + (st % 26))
				p++
			}
		}
	}

	t0 := time.Now()
	compLen := 0
	for rep := 0; rep < 2; rep++ {
		compLen = lz77Compress(src, n, comp, head)
		lz77Decompress(comp, out, n)
	}
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	h := fnv1a(out)
	chk := int64((h ^ uint64(compLen)) & 0x7FFFFFFFFFFFFFFF)
	fmt.Printf("time_ms=%.3f comp_bytes=%d checksum=%d\n", dtMs, compLen, chk)
}
