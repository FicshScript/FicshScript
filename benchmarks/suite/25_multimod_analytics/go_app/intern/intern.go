// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package intern

import (
	"bytes"
	"ficshbench/25_multimod_analytics/go_app/types"
)

func New(capVal, arenaCap, maxSvcs int) types.InternTable {
	slotsID := make([]int32, capVal)
	for i := range slotsID {
		slotsID[i] = -1
	}
	return types.InternTable{
		Arena:     make([]byte, 0, arenaCap),
		SlotsHash: make([]uint64, capVal),
		SlotsOff:  make([]int, capVal),
		SlotsLen:  make([]int, capVal),
		SlotsID:   slotsID,
		Cap:       capVal,
		SvcOff:    make([]int, maxSvcs),
		SvcLen:    make([]int, maxSvcs),
		NumSvcs:   0,
		MaxSvcs:   maxSvcs,
	}
}

func Reset(t *types.InternTable) {
	t.Arena = t.Arena[:0]
	t.NumSvcs = 0
	for i := range t.SlotsID {
		t.SlotsID[i] = -1
	}
}

func InternStr(t *types.InternTable, buf []byte, off, slen int) int32 {
	sp := buf[off : off+slen]
	h := types.HashFNV1a(sp)
	mask := t.Cap - 1
	idx := int(h) & mask

	for {
		sid := t.SlotsID[idx]
		if sid < 0 {
			id := t.NumSvcs
			if id >= t.MaxSvcs || len(t.Arena)+slen+1 > cap(t.Arena) {
				return -1
			}
			dstOff := len(t.Arena)
			t.Arena = append(t.Arena, sp...)
			t.Arena = append(t.Arena, 0)
			t.SlotsHash[idx] = h
			t.SlotsOff[idx] = dstOff
			t.SlotsLen[idx] = slen
			t.SlotsID[idx] = int32(id)
			t.SvcOff[id] = dstOff
			t.SvcLen[id] = slen
			t.NumSvcs = id + 1
			return int32(id)
		}
		if t.SlotsHash[idx] == h && t.SlotsLen[idx] == slen {
			aoff := t.SlotsOff[idx]
			if bytes.Equal(t.Arena[aoff:aoff+slen], sp) {
				return sid
			}
		}
		idx = (idx + 1) & mask
	}
}

func Name(t *types.InternTable, id int32) []byte {
	uid := int(id)
	off := t.SvcOff[uid]
	slen := t.SvcLen[uid]
	return t.Arena[off : off+slen]
}
