// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module intern

import types

pub fn new_table(cap_val int, arena_cap int, max_svcs int) types.InternTable {
	return types.InternTable{
		arena: []u8{cap: arena_cap}
		slots_hash: []u64{len: cap_val}
		slots_off: []int{len: cap_val}
		slots_len: []int{len: cap_val}
		slots_id: []int{len: cap_val, init: -1}
		cap: cap_val
		svc_off: []int{len: max_svcs}
		svc_len: []int{len: max_svcs}
		num_svcs: 0
		max_svcs: max_svcs
	}
}

pub fn reset_table(mut t types.InternTable) {
	t.arena.clear()
	t.num_svcs = 0
	for i := 0; i < t.cap; i++ {
		t.slots_id[i] = -1
	}
}

pub fn intern_str(mut t types.InternTable, buf []u8, off int, slen int) int {
	h := types.hash_fnv1a(buf, off, slen)
	mask := t.cap - 1
	mut idx := int(h) & mask

	for {
		sid := t.slots_id[idx]
		if sid < 0 {
			id := t.num_svcs
			if id >= t.max_svcs || t.arena.len + slen + 1 > t.arena.cap {
				return -1
			}
			dst_off := t.arena.len
			for k := 0; k < slen; k++ {
				t.arena << buf[off + k]
			}
			t.arena << u8(0)
			t.slots_hash[idx] = h
			t.slots_off[idx] = dst_off
			t.slots_len[idx] = slen
			t.slots_id[idx] = id
			t.svc_off[id] = dst_off
			t.svc_len[id] = slen
			t.num_svcs = id + 1
			return id
		}
		if t.slots_hash[idx] == h && t.slots_len[idx] == slen {
			aoff := t.slots_off[idx]
			mut eq := true
			for k := 0; k < slen; k++ {
				if t.arena[aoff + k] != buf[off + k] {
					eq = false
					break
				}
			}
			if eq {
				return sid
			}
		}
		idx = (idx + 1) & mask
	}
	return -1
}
