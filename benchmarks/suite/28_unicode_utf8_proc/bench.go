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

func splitmix64(st *uint64) uint64 {
	*st += 0x9E3779B97F4A7C15
	z := *st
	z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9
	z = (z ^ (z >> 27)) * 0x94D049BB133111EB
	return z ^ (z >> 31)
}

func encodeCP(buf []byte, pos int, cp uint32) int {
	if cp < 0x80 {
		buf[pos] = byte(cp)
		return pos + 1
	} else if cp < 0x800 {
		buf[pos] = byte(0xC0 | (cp >> 6))
		buf[pos+1] = byte(0x80 | (cp & 0x3F))
		return pos + 2
	} else if cp < 0x10000 {
		buf[pos] = byte(0xE0 | (cp >> 12))
		buf[pos+1] = byte(0x80 | ((cp >> 6) & 0x3F))
		buf[pos+2] = byte(0x80 | (cp & 0x3F))
		return pos + 3
	} else {
		buf[pos] = byte(0xF0 | (cp >> 18))
		buf[pos+1] = byte(0x80 | ((cp >> 12) & 0x3F))
		buf[pos+2] = byte(0x80 | ((cp >> 6) & 0x3F))
		buf[pos+3] = byte(0x80 | (cp & 0x3F))
		return pos + 4
	}
}

func generateUTF8Corpus(buf []byte, targetBytes int) int {
	var st uint64 = 0x285554463850524F
	pos := 0
	limit := targetBytes - 4
	for pos < limit {
		r := splitmix64(&st)
		cat := r % 100
		r2 := r >> 8
		var cp uint32 = 0x20
		if cat < 45 {
			sub := r2 % 100
			v := r2 >> 8
			if sub < 18 {
				s := sub % 8
				if s < 3 {
					cp = 0x20
				} else if s == 3 {
					cp = 0x2C
				} else if s == 4 {
					cp = 0x2E
				} else if s == 5 {
					cp = 0x2D
				} else if s == 6 {
					cp = 0x3A
				} else {
					cp = 0x0A
				}
			} else if sub < 55 {
				cp = 0x41 + uint32(v%26)
			} else if sub < 88 {
				cp = 0x61 + uint32(v%26)
			} else {
				cp = 0x30 + uint32(v%10)
			}
		} else if cat < 65 {
			script := (r2 >> 4) % 6
			v := r2 >> 8
			if script == 0 {
				cp = 0xC0 + uint32(v%23)
			} else if script == 1 {
				cp = 0xE0 + uint32(v%23)
			} else if script == 2 {
				idx := uint32(v % 26)
				if idx < 17 {
					cp = 0x391 + idx
				} else {
					cp = 0x3A3 + (idx - 17)
				}
			} else if script == 3 {
				idx := uint32(v % 26)
				if idx < 17 {
					cp = 0x3B1 + idx
				} else {
					cp = 0x3C3 + (idx - 17)
				}
			} else if script == 4 {
				cp = 0x410 + uint32(v%32)
			} else {
				cp = 0x430 + uint32(v%32)
			}
		} else if cat < 90 {
			sel := r2 & 7
			v := r2 >> 8
			if sel == 0 {
				cp = 0x2010 + uint32(v%24)
			} else if sel == 1 {
				cp = 0x2190 + uint32(v%80)
			} else {
				cp = 0x4E00 + uint32(v%20902)
			}
		} else {
			v := r2 >> 8
			if (r2 & 1) == 0 {
				cp = 0x1F600 + uint32(v%80)
			} else {
				cp = 0x1D400 + uint32(v%512)
			}
		}
		pos = encodeCP(buf, pos, cp)
	}
	return pos
}

func hashFNV1a(p []byte) uint64 {
	var h uint64 = 0xcbf29ce484222325
	const prime uint64 = 0x00000100000001b3
	for _, b := range p {
		h = (h ^ uint64(b)) * prime
	}
	return h
}

//go:noinline
func processUTF8(inBuf []byte, outBuf []byte) uint64 {
	inLen := len(inBuf)
	i := 0
	o := 0
	var totalCP uint64
	var words uint64
	var c1, c2, c3, c4 uint64
	inWord := false

	for i < inLen {
		b0 := uint32(inBuf[i])
		var cp uint32
		if b0 < 0x80 {
			cp = b0
			i += 1
			c1 += 1
		} else if (b0 & 0xE0) == 0xC0 {
			if i+1 >= inLen || b0 < 0xC2 {
				return 0
			}
			b1 := uint32(inBuf[i+1])
			if (b1 & 0xC0) != 0x80 {
				return 0
			}
			cp = ((b0 & 0x1F) << 6) | (b1 & 0x3F)
			i += 2
			c2 += 1
		} else if (b0 & 0xF0) == 0xE0 {
			if i+2 >= inLen {
				return 0
			}
			b1 := uint32(inBuf[i+1])
			b2 := uint32(inBuf[i+2])
			if (b1&0xC0) != 0x80 || (b2&0xC0) != 0x80 {
				return 0
			}
			if (b0 == 0xE0 && b1 < 0xA0) || (b0 == 0xED && b1 >= 0xA0) {
				return 0
			}
			cp = ((b0 & 0x0F) << 12) | ((b1 & 0x3F) << 6) | (b2 & 0x3F)
			i += 3
			c3 += 1
		} else if (b0 & 0xF8) == 0xF0 {
			if i+3 >= inLen || b0 > 0xF4 {
				return 0
			}
			b1 := uint32(inBuf[i+1])
			b2 := uint32(inBuf[i+2])
			b3 := uint32(inBuf[i+3])
			if (b1&0xC0) != 0x80 || (b2&0xC0) != 0x80 || (b3&0xC0) != 0x80 {
				return 0
			}
			if (b0 == 0xF0 && b1 < 0x90) || (b0 == 0xF4 && b1 > 0x8F) {
				return 0
			}
			cp = ((b0 & 0x07) << 18) | ((b1 & 0x3F) << 12) | ((b2 & 0x3F) << 6) | (b3 & 0x3F)
			i += 4
			c4 += 1
		} else {
			return 0
		}

		if cp >= 0x41 && cp <= 0x5A {
			cp += 32
		} else if (cp >= 0xC0 && cp <= 0xD6) || (cp >= 0xD8 && cp <= 0xDE) {
			cp += 32
		} else if (cp >= 0x391 && cp <= 0x3A1) || (cp >= 0x3A3 && cp <= 0x3AB) {
			cp += 32
		} else if cp >= 0x410 && cp <= 0x42F {
			cp += 32
		}

		totalCP += 1
		isWord := (cp >= 0x61 && cp <= 0x7A) || (cp >= 0x30 && cp <= 0x39) ||
			cp == 0x5F || (cp >= 0xC0 && cp <= 0x24F) ||
			(cp >= 0x370 && cp <= 0x4FF) || (cp >= 0x4E00 && cp <= 0x9FFF) ||
			cp >= 0x10000
		if isWord && !inWord {
			words += 1
		}
		inWord = isWord

		o = encodeCP(outBuf, o, cp)
	}

	h := hashFNV1a(outBuf[:o])
	return h ^ (totalCP * 0x9E3779B97F4A7C15) ^ (words << 17) ^
		(c1*31 + c2*131 + c3*1313 + c4*13131)
}

func main() {
	const target = 16 * 1024 * 1024
	inBuf := make([]byte, target)
	outBuf := make([]byte, target+64)
	inLen := generateUTF8Corpus(inBuf, target)
	input := inBuf[:inLen]

	t0 := time.Now()
	var chk uint64
	for iter := 0; iter < 3; iter++ {
		step := processUTF8(input, outBuf)
		chk = ((chk << 5) | (chk >> 59)) ^ step
	}
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	finalChk := int64(chk & 0x7FFFFFFFFFFFFFFF)
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, finalChk)
}
