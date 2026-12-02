// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
//
// This file is a Runtime Component under Section 5.2 of the License.

// =============================================================================
// std/mem.fs — Explicit Heap Allocator (@alloc/@free), Arena, Pool[T] & Bytes
// =============================================================================

import std.os

// --- Cross-Platform Zero-Libc Heap Allocator (Static + Runtime Tracked!) ---
// Fine-grained size-class slab / free-list allocator backed by os_mmap/VirtualAlloc.
// Block header (16 bytes immediately before returned user pointer):
//   [0..7]  : req_size (exact user-requested byte size)
//   [8..15] : class_idx (0..21 for pooled small blocks up to 32KB, or -map_sz for large mmap)
// Size classes:
//   0..14  : 32, 48, 64, 80, ..., 256 (16-byte steps -> O(1) cls = (total >> 4) - 2!)
//   15..21 : 512, 1024, 2048, 4096, 8192, 16384, 32768 (3-step binary split!)
const HEAP_NUM_CLASSES = 22
const HEAP_NUM_SHARDS  = 64

// 128-byte aligned per-shard allocator state (256 bytes = 4 exact 64B cache lines = 2 L2 spatial pairs -> zero false sharing!)
@align(128)
struct HeapShard {
    lock: u32,
    _pad0: u32,
    slab_ptr: *u8,
    slab_end: *u8,
    free_lists: [22]*u8,
    _pad1: [7]u64,
}

var g_heap_shards: [64]HeapShard
// Read-mostly MT flag isolated on its own 64-byte cache line (zero false sharing with shards!)
// In --shared libraries (.so / .dylib) with multithreading enabled, initialize to 1 directly in .data
// so externally spawned host/JNI/pthread threads are immediately MT-safe with zero DT_INIT constructors!
var g_mem_mt_pad0: [8]u64
@cfg(output == "shared" && threading == "multi")
var g_mem_mt_enabled: i32 = 1
@cfg(output != "shared" || threading == "single")
var g_mem_mt_enabled: i32 = 0
var g_mem_mt_pad1: [8]u64

// Publish multithreaded mode for both the heap allocator and runtime memory verifier.
// Called automatically before thread creation; must be called once during single-threaded
// init if externally created threads or C/FFI callbacks will execute FicshScript code.
fn mem_enable_mt() {
    comptime if threading == "multi" {
        atomic_store_ord(&g_mem_mt_enabled, 1 as i32, 4)
        rt_enable_mt()
    }
}

fn mem_is_mt() -> bool {
    comptime if threading == "multi" {
        return atomic_load_ord(&g_mem_mt_enabled, 1) != 0
    } else {
        return false
    }
}

@inline(always)
fn heap_shard_lock(sh: i64) {
    while atomic_cas_val_ord(&g_heap_shards[sh].lock, 0 as u32, 1 as u32, 1, 0) != 0 {
        while atomic_load_ord(&g_heap_shards[sh].lock, 0) != 0 {
            asm { "pause" }
        }
    }
}

@inline(always)
fn heap_shard_unlock(sh: i64) {
    atomic_store_ord(&g_heap_shards[sh].lock, 0 as u32, 2)
}

@inline(never)
fn heap_slab_grow(sh: i64, block_sz: i64) -> *u8 {
    // 1MB virtual reservation per shard (demand-paged by OS): ensures consecutive thread slabs
    // occupy disjoint 512KB ((p >> 19) & 63) verifier shard pairs even with arbitrary 4KB mmap offsets!
    let chunk: i64 = 1024 * 1024
    let mem = os_mmap(chunk)
    if mem == null { return null as *u8 }
    g_heap_shards[sh].slab_ptr = mem + block_sz
    g_heap_shards[sh].slab_end = mem + chunk
    return mem
}

@inline(never)
fn heap_mmap_raw(map_sz: i64) -> *u8 {
    return os_mmap(map_sz)
}

@inline(never)
fn heap_free_large(raw: *u8, map_sz: i64) {
    os_munmap(raw, map_sz)
}

@alloc
fn heap_alloc(size: i64) -> *u8 {
    var req = size
    if req < 0 { req = 0 }
    var alloc_req = req
    if alloc_req < 16 { alloc_req = 16 }
    let total = (alloc_req + 31) & (-16)
    var cls: i64 = -1
    if total <= 256 {
        cls = (total >> 4) - 2
    } else if total <= 32768 {
        if total <= 2048 {
            if total <= 512 { cls = 15 }
            else if total <= 1024 { cls = 16 }
            else { cls = 17 }
        } else if total <= 8192 {
            if total <= 4096 { cls = 18 }
            else { cls = 19 }
        } else if total <= 16384 {
            cls = 20
        } else {
            cls = 21
        }
    }
    if cls >= 0 {
        comptime if threading == "multi" {
            let mt = (atomic_load_ord(&g_mem_mt_enabled, 1) != 0)
            var sh: i64 = 0
            if mt {
                // OS-independent thread-stack shard hash (zero syscalls; works cleanly with arbitrary
                // Linux/Windows/macOS/Android JNI stack sizes and avoids hardcoded per-OS shifts!)
                var sp_probe: i64 = 0
                let sp = (&sp_probe) as u64
                let h = ((sp >> (14 as u64)) ^ (sp >> (20 as u64))) * (2654435761 as u64)
                sh = ((h >> (26 as u64)) as i64) & 63
                heap_shard_lock(sh)
            }
            let head = g_heap_shards[sh].free_lists[cls]
            if head != null {
                g_heap_shards[sh].free_lists[cls] = (head as **u8)[0]
                if mt { heap_shard_unlock(sh) }
                let hdr = head as *i64
                hdr[0] = req
                hdr[1] = (sh << 8) | cls
                return head + 16
            }
            var block_sz: i64 = 0
            if cls < 15 {
                block_sz = (cls + 2) << 4
            } else {
                block_sz = 512 << (cls - 15)
            }
            var raw = g_heap_shards[sh].slab_ptr
            if raw == null || (raw + block_sz) > g_heap_shards[sh].slab_end {
                raw = heap_slab_grow(sh, block_sz)
                if raw == null {
                    if mt { heap_shard_unlock(sh) }
                    return null as *u8
                }
            } else {
                g_heap_shards[sh].slab_ptr = raw + block_sz
            }
            if mt { heap_shard_unlock(sh) }
            let hdr = raw as *i64
            hdr[0] = req
            hdr[1] = (sh << 8) | cls
            return raw + 16
        } else {
            let head = g_heap_shards[0].free_lists[cls]
            if head != null {
                g_heap_shards[0].free_lists[cls] = (head as **u8)[0]
                let hdr = head as *i64
                hdr[0] = req
                hdr[1] = cls
                return head + 16
            }
            var block_sz: i64 = 0
            if cls < 15 {
                block_sz = (cls + 2) << 4
            } else {
                block_sz = 512 << (cls - 15)
            }
            var raw = g_heap_shards[0].slab_ptr
            if raw == null || (raw + block_sz) > g_heap_shards[0].slab_end {
                raw = heap_slab_grow(0, block_sz)
                if raw == null { return null as *u8 }
            } else {
                g_heap_shards[0].slab_ptr = raw + block_sz
            }
            let hdr = raw as *i64
            hdr[0] = req
            hdr[1] = cls
            return raw + 16
        }
    }
    // Large allocation (> 32 KB): direct runtime-page-aligned os_mmap (4KB / 16KB / 64KB safe!)
    let ps = os_page_size()
    let map_sz = (total + ps - 1) & (-ps)
    let raw = heap_mmap_raw(map_sz)
    if raw == null { return null as *u8 }
    let hdr = raw as *i64
    hdr[0] = req
    hdr[1] = -map_sz
    return raw + 16
}

@free(0)
fn heap_free(ptr: *u8) {
    if ptr == null { return }
    let raw = ptr - 16
    let tag = (raw as *i64)[1]
    if tag >= 0 {
        let cls = tag & 255
        if (cls as u64) < (HEAP_NUM_CLASSES as u64) {
            comptime if threading == "multi" {
                let sh = (tag >> 8) & 63
                let mt = (atomic_load_ord(&g_mem_mt_enabled, 1) != 0)
                if mt { heap_shard_lock(sh) }
                let link = raw as **u8
                link[0] = g_heap_shards[sh].free_lists[cls]
                g_heap_shards[sh].free_lists[cls] = raw
                if mt { heap_shard_unlock(sh) }
            } else {
                let link = raw as **u8
                link[0] = g_heap_shards[0].free_lists[cls]
                g_heap_shards[0].free_lists[cls] = raw
            }
            return
        }
    }
    if tag < 0 {
        heap_free_large(raw, -tag)
    }
}

@realloc(0)
fn heap_realloc(ptr: *u8, new_size: i64) -> *u8 {
    if ptr == null { return heap_alloc(new_size) }
    let raw = ptr - 16
    let old_req = (raw as *i64)[0]
    let np = heap_alloc(new_size)
    if np == null { return null as *u8 }
    var copy_n = old_req
    if new_size < copy_n { copy_n = new_size }
    if copy_n > 0 {
        mem_copy_bytes(np, ptr, copy_n)
    }
    heap_free(ptr)
    return np
}

// --- Bump Arena Allocator ---
struct Arena {
    base: *u8,
    pos: i64,
    cap: i64,
}

fn arena_init(a: *Arena, cap: i64) {
    a.base = os_mmap(cap)
    a.pos = 0
    a.cap = cap
}

fn arena_destroy(a: *Arena) {
    if a.base != null && a.cap > 0 {
        os_munmap(a.base, a.cap)
        a.base = null as *u8
        a.pos = 0
        a.cap = 0
    }
}

fn arena_reset(a: *Arena) {
    a.pos = 0
}

fn arena_push(a: *Arena, size: i64, align: i64) -> *u8 {
    var al = align
    if al < 1 { al = 1 }
    var p: i64 = 0
    if (al & (al - 1)) == 0 {
        p = (a.pos + al - 1) & (-al)
    } else {
        p = ((a.pos + al - 1) / al) * al
    }
    if p + size > a.cap {
        return null as *u8
    }
    a.pos = p + size
    return a.base + p
}

// --- Generational Handle[T] & Pool[T] (Zero-Cost Generational Slot Storage!) ---
struct Handle[T] {
    idx: u32,
    gen: u32,
}

struct Pool[T] {
    data: *T,
    gens: *u32,
    alive: *u8,
    cap: i64,
    count: i64,
}

fn pool_init[T](p: *Pool[T], cap: i64) {
    p.data  = heap_alloc(cap * sizeof(T)) as *T
    p.gens  = heap_alloc(cap * sizeof(u32)) as *u32
    p.alive = heap_alloc(cap)
    p.cap   = cap
    p.count = 0
    for i in 0..cap {
        p.gens[i] = 1 as u32
        p.alive[i] = 0 as u8
    }
}

fn pool_destroy[T](p: *Pool[T]) {
    if p.data != null  { heap_free(p.data as *u8); p.data = null as *T }
    if p.gens != null  { heap_free(p.gens as *u8); p.gens = null as *u32 }
    if p.alive != null { heap_free(p.alive); p.alive = null as *u8 }
    p.cap = 0
    p.count = 0
}

fn pool_insert[T](p: *Pool[T], val: T) -> Handle[T] {
    for i in 0..p.cap {
        if p.alive[i] == 0 {
            p.alive[i] = 1 as u8
            p.data[i] = val
            p.count += 1
            return Handle[T] { idx: i as u32, gen: p.gens[i] }
        }
    }
    return Handle[T] { idx: 0 as u32, gen: 0 as u32 }
}

fn pool_get[T](p: *Pool[T], h: Handle[T]) -> *T {
    let i = h.idx as i64
    if h.gen == 0 || i < 0 || i >= p.cap { return null as *T }
    if p.alive[i] == 0 || p.gens[i] != h.gen { return null as *T }
    return &p.data[i]
}

fn pool_remove[T](p: *Pool[T], h: Handle[T]) -> bool {
    let i = h.idx as i64
    if h.gen == 0 || i < 0 || i >= p.cap { return false }
    if p.alive[i] == 0 || p.gens[i] != h.gen { return false }
    p.alive[i] = 0 as u8
    p.gens[i] = (p.gens[i] + (1 as u32)) as u32
    if p.gens[i] == 0 { p.gens[i] = 1 as u32 }
    p.count -= 1
    return true
}

// --- Byte, String & Hash Utilities ---
fn mem_copy_bytes(dst: *u8, src: *const u8, len: i64) {
    var i: i64 = 0
    let wlen = len & (-8)
    let wd = dst as *u64
    let ws = src as *const u64
    var wi: i64 = 0
    let wcnt = wlen >> 3
    while wi < wcnt {
        wd[wi] = ws[wi]
        wi += 1
    }
    i = wlen
    while i < len {
        dst[i] = src[i]
        i += 1
    }
}

fn mem_set_bytes(dst: *u8, val: u8, len: i64) {
    var i: i64 = 0
    while i < len {
        dst[i] = val
        i += 1
    }
}

fn mem_cmp_bytes(a: *const u8, b: *const u8, len: i64) -> i64 {
    var i: i64 = 0
    while i < len {
        if a[i] != b[i] {
            return (a[i] as i64) - (b[i] as i64)
        }
        i += 1
    }
    return 0
}

fn str_len(s: *const u8) -> i64 {
    var n: i64 = 0
    while s[n] != 0 {
        n += 1
    }
    return n
}

fn str_equal(a: *const u8, b: *const u8) -> bool {
    let la = str_len(a)
    let lb = str_len(b)
    if la != lb { return false }
    return mem_cmp_bytes(a, b, la) == 0
}

fn hash_fnv1a(p: *const u8, len: i64) -> u64 {
    var h: u64 = 0xcbf29ce484222325 as u64
    let prime: u64 = 0x00000100000001b3 as u64
    var i: i64 = 0
    while i < len {
        h = (h ^ (p[i] as u64)) * prime
        i += 1
    }
    return h
}
