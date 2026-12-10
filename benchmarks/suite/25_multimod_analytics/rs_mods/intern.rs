// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use crate::types::{hash_fnv1a, InternTable};

pub fn intern_new(cap: usize, arena_cap: usize, max_svcs: usize) -> InternTable {
    InternTable {
        arena: Vec::with_capacity(arena_cap),
        slots_hash: vec![0; cap],
        slots_off: vec![0; cap],
        slots_len: vec![0; cap],
        slots_id: vec![-1; cap],
        cap,
        svc_off: vec![0; max_svcs],
        svc_len: vec![0; max_svcs],
        num_svcs: 0,
        max_svcs,
    }
}

pub fn intern_reset(t: &mut InternTable) {
    t.arena.clear();
    t.num_svcs = 0;
    t.slots_id.fill(-1);
}

pub fn intern_str(t: &mut InternTable, buf: &[u8], off: usize, slen: usize) -> i32 {
    let sp = &buf[off..off + slen];
    let h = hash_fnv1a(sp);
    let mask = t.cap - 1;
    let mut idx = (h as usize) & mask;

    loop {
        let sid = t.slots_id[idx];
        if sid < 0 {
            let id = t.num_svcs;
            if id >= t.max_svcs || t.arena.len() + slen + 1 > t.arena.capacity() {
                return -1;
            }
            let dst_off = t.arena.len();
            t.arena.extend_from_slice(sp);
            t.arena.push(0);
            t.slots_hash[idx] = h;
            t.slots_off[idx] = dst_off;
            t.slots_len[idx] = slen;
            t.slots_id[idx] = id as i32;
            t.svc_off[id] = dst_off;
            t.svc_len[id] = slen;
            t.num_svcs = id + 1;
            return id as i32;
        }
        if t.slots_hash[idx] == h && t.slots_len[idx] == slen {
            let aoff = t.slots_off[idx];
            if &t.arena[aoff..aoff + slen] == sp {
                return sid;
            }
        }
        idx = (idx + 1) & mask;
    }
}

pub fn intern_name<'a>(t: &'a InternTable, id: i32) -> &'a [u8] {
    let uid = id as usize;
    let off = t.svc_off[uid];
    let len = t.svc_len[uid];
    &t.arena[off..off + len]
}
