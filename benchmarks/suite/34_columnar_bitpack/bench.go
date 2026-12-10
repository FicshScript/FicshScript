// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package main

import (
	"fmt"
	"math"
	"time"
)

const (
	colN       = 8388608
	colChunk   = 1024
	colRegions = 64
	colPasses  = 3
)

type RegionAgg struct {
	count int64
	sum   int64
	min   int64
	max   int64
}

func boolToI64(b bool) int64 {
	if b {
		return 1
	}
	return 0
}

//go:noinline
func runColumnar(tsStream []uint8, valStream []uint8, metaCol []uint16, agg []RegionAgg) {
	var tsBuf [colChunk]uint64
	var valBuf [colChunk]int64

	for pass := 0; pass < colPasses; pass++ {
		tsPos := 0
		valPos := 0
		var tsAcc uint64
		var valAcc int64

		for base := 0; base < colN; base += colChunk {
			for j := 0; j < colChunk; j++ {
				var v uint64
				var sh uint
				for {
					b := tsStream[tsPos]
					tsPos++
					v |= uint64(b&0x7F) << sh
					if (b & 0x80) == 0 {
						break
					}
					sh += 7
				}
				tsAcc += v
				tsBuf[j] = tsAcc
			}

			for j := 0; j < colChunk; j++ {
				var zz uint64
				var sh uint
				for {
					b := valStream[valPos]
					valPos++
					zz |= uint64(b&0x7F) << sh
					if (b & 0x80) == 0 {
						break
					}
					sh += 7
				}
				d := int64((zz >> 1) ^ (0 - (zz & 1)))
				valAcc += d
				valBuf[j] = valAcc
			}

			for j := 0; j < colChunk; j++ {
				m := uint64(metaCol[base+j])
				flags := m & 0xF
				cat := (m >> 4) & 0x3F
				region := int((m >> 10) & 0x3F)
				val := valBuf[j]
				ts := tsBuf[j]

				pFlags := boolToI64((flags & 5) == 1)
				pCat := boolToI64(cat >= 8) & boolToI64(cat <= 42)
				pVal := boolToI64(val > -500) & boolToI64(val < 5000)
				pTs := boolToI64((ts & 3) != 0)
				passRow := pFlags & pCat & pVal & pTs
				mask := -passRow

				agg[region].count += passRow
				agg[region].sum += val & mask
				curMin := agg[region].min
				curMax := agg[region].max
				cmin := (val & mask) | (curMin & ^mask)
				cmax := (val & mask) | (curMax & ^mask)
				if cmin < curMin {
					agg[region].min = cmin
				}
				if cmax > curMax {
					agg[region].max = cmax
				}
			}
		}
	}
}

func main() {
	tsStream := make([]uint8, 0, colN*2)
	valStream := make([]uint8, 0, colN*2)
	metaCol := make([]uint16, colN)

	state := uint64(0x243F6A8885A308D3)
	prevVal := int64(1000)

	for i := 0; i < colN; i++ {
		state += 0x9E3779B97F4A7C15
		z := state
		z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9
		z = (z ^ (z >> 27)) * 0x94D049BB133111EB
		r := z ^ (z >> 31)

		sel := r & 15
		var tsDelta uint64
		if sel == 0 {
			tsDelta = 16384 + ((r >> 8) & 0x7FFF)
		} else if (sel & 3) == 0 {
			tsDelta = 128 + ((r >> 8) & 0x3FFF)
		} else {
			tsDelta = 1 + ((r >> 8) & 0x7E)
		}

		tv := tsDelta
		for {
			b := uint8(tv & 0x7F)
			tv >>= 7
			if tv == 0 {
				tsStream = append(tsStream, b)
				break
			}
			tsStream = append(tsStream, b|0x80)
		}

		var curVal int64
		if ((r >> 20) & 7) == 0 {
			curVal = int64((r>>23)%16000) - 1500
		} else {
			curVal = prevVal + int64((r>>23)%120) - 60
		}
		if curVal < -2000 || curVal > 15000 {
			curVal = int64((r>>32)%6000) - 1000
		}
		vdelta := curVal - prevVal
		prevVal = curVal

		uv := uint64(vdelta)
		var neg uint64
		if vdelta < 0 {
			neg = ^uint64(0)
		}
		zz := (uv << 1) ^ neg
		for {
			b := uint8(zz & 0x7F)
			zz >>= 7
			if zz == 0 {
				valStream = append(valStream, b)
				break
			}
			valStream = append(valStream, b|0x80)
		}

		flags := uint16((r >> 40) & 0xF)
		cat := uint16((r >> 44) & 0x3F)
		region := uint16((r >> 50) & 0x3F)
		metaCol[i] = (flags & 0xF) | ((cat & 0x3F) << 4) | ((region & 0x3F) << 10)
	}

	agg := make([]RegionAgg, colRegions)
	for r := 0; r < colRegions; r++ {
		agg[r].min = math.MaxInt64
		agg[r].max = math.MinInt64
	}

	t0 := time.Now()
	runColumnar(tsStream, valStream, metaCol, agg)
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	chkAcc := uint64(0x9E3779B97F4A7C15)
	for r := 0; r < colRegions; r++ {
		chkAcc ^= uint64(agg[r].count) * 0xBF58476D1CE4E5B9
		chkAcc = (chkAcc << 11) | (chkAcc >> 53)
		chkAcc ^= uint64(agg[r].sum) * 0x94D049BB133111EB
		chkAcc = (chkAcc << 7) | (chkAcc >> 57)
		chkAcc ^= uint64(agg[r].min)
		chkAcc ^= uint64(agg[r].max) << 13
	}
	chk := int64(chkAcc & 0x7FFFFFFFFFFFFFFF)

	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chk)
}
