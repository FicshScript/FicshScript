// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package types

const (
	NumLines    = 120000
	NumPasses   = 3
	MaxSvcs     = 128
	InternCap   = 512
	ArenaCap    = 65536
	HistBuckets = 16
)

type LogRecord struct {
	Ts     int64
	SvcOff int
	SvcLen int
	Code   int64
	LatUs  int64
	Bytes  int64
}

type InternTable struct {
	Arena     []byte
	SlotsHash []uint64
	SlotsOff  []int
	SlotsLen  []int
	SlotsID   []int32
	Cap       int
	SvcOff    []int
	SvcLen    []int
	NumSvcs   int
	MaxSvcs   int
}

type ServiceAgg struct {
	SvcID      int32
	Count      int64
	ErrorCount int64
	SumLat     int64
	MaxLat     int64
	SumBytes   int64
	Hist       [16]int64
}

type AggTable struct {
	Items      []ServiceAgg
	MaxSvcs    int
	TotalLines int64
	KeptLines  int64
}

func SplitMix64(st *uint64) uint64 {
	*st += 0x9E3779B97F4A7C15
	z := *st
	z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9
	z = (z ^ (z >> 27)) * 0x94D049BB133111EB
	return z ^ (z >> 31)
}

func HashFNV1a(p []byte) uint64 {
	var h uint64 = 0xcbf29ce484222325
	const prime uint64 = 0x00000100000001b3
	for _, b := range p {
		h = (h ^ uint64(b)) * prime
	}
	return h
}

func PushI64(buf []byte, v int64) []byte {
	if v == 0 {
		return append(buf, '0')
	}
	var tmp [32]byte
	neg := v < 0
	var u uint64
	if neg {
		u = 0 - uint64(v)
	} else {
		u = uint64(v)
	}
	idx := 32
	for u > 0 {
		idx--
		tmp[idx] = byte('0' + (u % 10))
		u /= 10
	}
	if neg {
		idx--
		tmp[idx] = '-'
	}
	return append(buf, tmp[idx:]...)
}
