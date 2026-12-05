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

const (
	opHalt int64 = iota
	opPush
	opPop
	opDup
	opSwap
	opAdd
	opSub
	opMul
	opDiv
	opMod
	opAnd
	opOr
	opXor
	opLt
	opEq
	opJmp
	opJz
	opLoad
	opStore
)

//go:noinline
func runVM(code []int64) int64 {
	var stack [64]int64
	var locals [16]int64
	sp := 0
	ip := 0

	for {
		op := code[ip]
		ip++
		switch op {
		case opHalt:
			return stack[sp-1]
		case opPush:
			stack[sp] = code[ip]
			sp++
			ip++
		case opPop:
			sp--
		case opDup:
			stack[sp] = stack[sp-1]
			sp++
		case opSwap:
			stack[sp-1], stack[sp-2] = stack[sp-2], stack[sp-1]
		case opAdd:
			sp--
			stack[sp-1] += stack[sp]
		case opSub:
			sp--
			stack[sp-1] -= stack[sp]
		case opMul:
			sp--
			stack[sp-1] *= stack[sp]
		case opDiv:
			sp--
			stack[sp-1] /= stack[sp]
		case opMod:
			sp--
			stack[sp-1] %= stack[sp]
		case opAnd:
			sp--
			stack[sp-1] &= stack[sp]
		case opOr:
			sp--
			stack[sp-1] |= stack[sp]
		case opXor:
			sp--
			stack[sp-1] ^= stack[sp]
		case opLt:
			sp--
			if stack[sp-1] < stack[sp] {
				stack[sp-1] = 1
			} else {
				stack[sp-1] = 0
			}
		case opEq:
			sp--
			if stack[sp-1] == stack[sp] {
				stack[sp-1] = 1
			} else {
				stack[sp-1] = 0
			}
		case opJmp:
			ip = int(code[ip])
		case opJz:
			target := int(code[ip])
			ip++
			sp--
			if stack[sp] == 0 {
				ip = target
			}
		case opLoad:
			slot := int(code[ip])
			ip++
			stack[sp] = locals[slot]
			sp++
		case opStore:
			slot := int(code[ip])
			ip++
			sp--
			locals[slot] = stack[sp]
		default:
			return -1
		}
	}
}

func buildProgram() []int64 {
	c := make([]int64, 128)
	c[0] = opPush; c[1] = 1
	c[2] = opStore; c[3] = 0
	c[4] = opPush; c[5] = 305419896
	c[6] = opStore; c[7] = 1
	c[8] = opPush; c[9] = 7
	c[10] = opStore; c[11] = 2

	c[12] = opLoad; c[13] = 0
	c[14] = opPush; c[15] = 3000000
	c[16] = opLt
	c[17] = opJz; c[18] = 72

	c[19] = opLoad; c[20] = 2
	c[21] = opPush; c[22] = 1664525
	c[23] = opMul
	c[24] = opPush; c[25] = 1013904223
	c[26] = opAdd
	c[27] = opPush; c[28] = 2147483647
	c[29] = opAnd
	c[30] = opDup
	c[31] = opStore; c[32] = 2
	c[33] = opPush; c[34] = 97
	c[35] = opMod
	c[36] = opLoad; c[37] = 0
	c[38] = opPush; c[39] = 7
	c[40] = opOr
	c[41] = opXor
	c[42] = opLoad; c[43] = 1
	c[44] = opSwap
	c[45] = opSub
	c[46] = opDup
	c[47] = opPush; c[48] = 3
	c[49] = opAnd
	c[50] = opPush; c[51] = 0
	c[52] = opEq
	c[53] = opJz; c[54] = 61
	c[55] = opLoad; c[56] = 2
	c[57] = opPush; c[58] = 17
	c[59] = opDiv
	c[60] = opAdd

	c[61] = opStore; c[62] = 1
	c[63] = opLoad; c[64] = 0
	c[65] = opPush; c[66] = 1
	c[67] = opAdd
	c[68] = opStore; c[69] = 0
	c[70] = opJmp; c[71] = 12

	c[72] = opLoad; c[73] = 1
	c[74] = opHalt
	return c
}

func main() {
	code := buildProgram()
	t0 := time.Now()
	chk := runVM(code)
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chk)
}
