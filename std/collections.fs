// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
//
// This file is a Runtime Component under Section 5.2 of the License.

// =============================================================================
// std/collections.fs — Generic Vec[T], RingBuf[T], and MapI64[V]
// =============================================================================

import std.mem

// --- Generic Growable Dynamic Array: Vec[T] ---
struct Vec[T] {
    data: *T,
    len: i64,
    cap: i64,
}

fn vec_init[T](v: *Vec[T], initial_cap: i64) {
    var c = initial_cap
    if c < 4 { c = 4 }
    v.data = heap_alloc(c * sizeof(T)) as *T
    v.len  = 0
    v.cap  = c
}

fn vec_free[T](v: *Vec[T]) {
    if v.data != null {
        heap_free(v.data as *u8)
        v.data = null as *T
    }
    v.len = 0
    v.cap = 0
}

fn vec_push[T](v: *Vec[T], item: T) {
    if v.len >= v.cap {
        var ncap = v.cap * 2
        if ncap < 4 { ncap = 4 }
        let ndata = heap_alloc(ncap * sizeof(T)) as *T
        if v.data != null {
            if v.len > 0 {
                mem_copy_bytes(ndata as *u8, v.data as *const u8, v.len * sizeof(T))
            }
            heap_free(v.data as *u8)
        }
        v.data = ndata
        v.cap  = ncap
    }
    v.data[v.len] = item
    v.len += 1
}

fn vec_pop[T](v: *Vec[T]) -> T {
    v.len -= 1
    return v.data[v.len]
}

fn vec_slice[T](v: *Vec[T]) -> []T {
    return v.data[0..v.len]
}

// --- Generic Circular Queue: RingBuf[T] ---
struct RingBuf[T] {
    data: *T,
    cap: i64,
    head: i64,
    tail: i64,
    len: i64,
}

fn ring_init[T](r: *RingBuf[T], cap: i64) {
    var c = cap
    if c < 4 { c = 4 }
    r.data = heap_alloc(c * sizeof(T)) as *T
    r.cap  = c
    r.head = 0
    r.tail = 0
    r.len  = 0
}

fn ring_free[T](r: *RingBuf[T]) {
    if r.data != null {
        heap_free(r.data as *u8)
        r.data = null as *T
    }
    r.cap = 0; r.head = 0; r.tail = 0; r.len = 0
}

fn ring_push[T](r: *RingBuf[T], item: T) -> bool {
    if r.len >= r.cap { return false }
    r.data[r.tail] = item
    r.tail = (r.tail + 1) % r.cap
    r.len += 1
    return true
}

fn ring_pop[T](r: *RingBuf[T], out: *T) -> bool {
    if r.len <= 0 { return false }
    out[0] = r.data[r.head]
    r.head = (r.head + 1) % r.cap
    r.len -= 1
    return true
}

// --- Generic Open-Addressing Hash Map: MapI64[V] (u64/i64 keys -> V) ---
struct MapI64[V] {
    keys: *i64,
    vals: *V,
    used: *u8,
    cap: i64,
    len: i64,
}

fn map_init[V](m: *MapI64[V], cap_pow2: i64) {
    var c: i64 = 16
    while c < cap_pow2 { c = c << 1 }
    m.keys = heap_alloc(c * sizeof(i64)) as *i64
    m.vals = heap_alloc(c * sizeof(V)) as *V
    m.used = heap_alloc(c)
    mem_set_bytes(m.used, 0 as u8, c)
    m.cap = c
    m.len = 0
}

fn map_free[V](m: *MapI64[V]) {
    if m.keys != null { heap_free(m.keys as *u8); m.keys = null as *i64 }
    if m.vals != null { heap_free(m.vals as *u8); m.vals = null as *V }
    if m.used != null { heap_free(m.used); m.used = null as *u8 }
    m.cap = 0; m.len = 0
}

fn map_put[V](m: *MapI64[V], key: i64, val: V) -> bool {
    let mask = m.cap - 1
    var h: u64 = (key as u64) * (0x9E3779B97F4A7C15 as u64)
    var slot = ((h ^ (h >> 30)) as i64) & mask
    var probes: i64 = 0
    while probes < m.cap {
        if m.used[slot] == 0 {
            m.used[slot] = 1 as u8
            m.keys[slot] = key
            m.vals[slot] = val
            m.len += 1
            return true
        }
        if m.keys[slot] == key {
            m.vals[slot] = val
            return true
        }
        slot = (slot + 1) & mask
        probes += 1
    }
    return false
}

fn map_get[V](m: *MapI64[V], key: i64, out: *V) -> bool {
    let mask = m.cap - 1
    var h: u64 = (key as u64) * (0x9E3779B97F4A7C15 as u64)
    var slot = ((h ^ (h >> 30)) as i64) & mask
    var probes: i64 = 0
    while probes < m.cap {
        if m.used[slot] == 0 { return false }
        if m.keys[slot] == key {
            out[0] = m.vals[slot]
            return true
        }
        slot = (slot + 1) & mask
        probes += 1
    }
    return false
}
