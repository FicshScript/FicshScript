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
func op0(a, b uint64) uint64  { return a + b + 1 }
//go:noinline
func op1(a, b uint64) uint64  { return a ^ (b * 3) }
//go:noinline
func op2(a, b uint64) uint64  { return (a << 1) ^ (b >> 1) }
//go:noinline
func op3(a, b uint64) uint64  { return a - b + 7 }
//go:noinline
func op4(a, b uint64) uint64  { return (a * 13) ^ b }
//go:noinline
func op5(a, b uint64) uint64  { return (a >> 3) + (b << 2) }
//go:noinline
func op6(a, b uint64) uint64  { return (a + 17) ^ (b + 5) }
//go:noinline
func op7(a, b uint64) uint64  { return (a ^ 0x5A5A) + b }
//go:noinline
func op8(a, b uint64) uint64  { return (a + b) * 3 }
//go:noinline
func op9(a, b uint64) uint64  { return (a ^ (a >> 7)) + b }
//go:noinline
func op10(a, b uint64) uint64 { return (a - (b & 255)) ^ 11 }
//go:noinline
func op11(a, b uint64) uint64 { return (a + (b << 3)) ^ (a >> 5) }
//go:noinline
func op12(a, b uint64) uint64 { return (a ^ b) + 31 }
//go:noinline
func op13(a, b uint64) uint64 { return (a * 7) - b }
//go:noinline
func op14(a, b uint64) uint64 { return (a >> 2) ^ (b * 5) }
//go:noinline
func op15(a, b uint64) uint64 { return a + (b ^ 19) }

//go:noinline
func runDispatch(tbl *[16]func(uint64, uint64) uint64, ops []byte, n int, reps int) uint64 {
	var acc uint64 = 0x123456789ABCDEF0
	for r := 0; r < reps; r++ {
		for i := 0; i < n; i++ {
			acc = tbl[ops[i]](acc, uint64(i+r))
		}
	}
	return acc
}

func main() {
	tbl := [16]func(uint64, uint64) uint64{
		op0, op1, op2, op3, op4, op5, op6, op7,
		op8, op9, op10, op11, op12, op13, op14, op15,
	}
	const n = 65536
	ops := make([]byte, n)

	var st uint64 = 0x9E3779B97F4A7C15
	for i := 0; i < n; i++ {
		st ^= st << 13; st ^= st >> 7; st ^= st << 17
		ops[i] = byte((st >> 12) & 15)
	}

	t0 := time.Now()
	res := runDispatch(&tbl, ops, n, 300)
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	chk := int64(res & 0x7FFFFFFFFFFFFFFF)
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chk)
}
