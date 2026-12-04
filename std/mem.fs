// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
//
// This file is a Runtime Component under Section 5.2 of the License.

// std/mem.fs - Explicit Heap Allocator (@alloc/@free), Arena, Pool[T] & Bytes

import std.os

// --- Cross-Platform Zero-Libc Heap Allocator (Static + Runtime Tracked) ---
// Fine-grained size-class slab / free-list allocator backed by os_mmap/VirtualAlloc.
// Block header (16 bytes immediately before returned user pointer):
//   [0..7]  : req_size (exact user-requested byte size)
//   [8..15] : class_idx (0..21 for pooled small blocks up to 32KB, or -map_sz for large mmap)
// Size classes:
//   0..14  : 32, 48, 64, 80, ..., 256 (16-byte steps -> O(1) cls = (total >> 4) - 2)
//   15..21 : 512, 1024, 2048, 4096, 8192, 16384, 32768 (3-step binary split)
const HEAP_NUM_CLASSES = 22
const HEAP_NUM_SHARDS  = 64
const HEAP_MAX_ALLOC: i64 = 281474976710656

// Overflow-checked size arithmetic for container and allocator callers
@inline(always)
fn checked_mul_i64(a: i64, b: i64) -> i64 {
    if a < 0 || b < 0 || (b > 0 && a > (HEAP_MAX_ALLOC / b)) {
        comptime if memory != "off" { rt_trap(8) }
        return -1
    }
    return a * b
}

@inline(always)
fn checked_add_i64(a: i64, b: i64) -> i64 {
    if a < 0 || b < 0 || a > (HEAP_MAX_ALLOC - b) {
        comptime if memory != "off" { rt_trap(8) }
        return -1
    }
    return a + b
}

// 128-byte aligned per-shard allocator state (256 bytes = 4 exact 64B cache lines = 2 L2 spatial pairs -> zero false sharing)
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

@cfg(memory != "off" && memory != "fast")
struct HeapBibopShard {
    slab_ptr: [22]*u8,
    slab_end: [22]*u8,
}

@cfg(memory != "off" && memory != "fast")
var g_heap_bibop: [64]HeapBibopShard
@cfg(memory != "off" && memory != "fast")
var g_bibop_pool_ptr: *u8 = 0
@cfg(memory != "off" && memory != "fast")
var g_bibop_pool_end: *u8 = 0
@cfg(memory != "off" && memory != "fast")
var g_bibop_pool_lock: u32 = 0 as u32

// Per-shard FIFO quarantine ring & large-block PROT_NONE quarantine (strict/provenance/tsan/full only)
@cfg(memory != "off" && memory != "fast")
struct HeapQuarantine {
    ring: [64]*u8,
    cls: [64]u8,
    head: i32,
    cnt: i32,
}

@cfg(memory != "off" && memory != "fast")
var g_heap_quarantine: [64]HeapQuarantine

@cfg(memory != "off" && memory != "fast")
var g_large_q_ptr: [16]*u8
@cfg(memory != "off" && memory != "fast")
var g_large_q_sz: [16]i64
@cfg(memory != "off" && memory != "fast")
var g_large_q_head: i32 = 0
@cfg(memory != "off" && memory != "fast")
var g_large_q_lock: u32 = 0 as u32
@cfg(memory != "off" && memory != "fast")
var g_arena_q_adr: [16]i64
@cfg(memory != "off" && memory != "fast")
var g_arena_q_sz: [16]i64
@cfg(memory != "off" && memory != "fast")
var g_arena_q_head: i32 = 0
@cfg(memory != "off" && memory != "fast")
var g_arena_q_lock: u32 = 0 as u32
// Read-mostly MT flag isolated on its own 64-byte cache line (zero false sharing with shards)
// In --shared libraries (.so / .dylib) with multithreading enabled, initialize to 1 directly in .data
// so externally spawned host/JNI/pthread threads are immediately MT-safe with zero DT_INIT constructors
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
@allow(mem_leak)
fn heap_slab_grow(sh: i64, block_sz: i64) -> *u8 {
    // 1MB virtual reservation per shard (demand-paged by OS): ensures consecutive thread slabs
    // occupy disjoint 512KB ((p >> 19) & 63) verifier shard pairs even with arbitrary 4KB mmap offsets
    let chunk: i64 = 1024 * 1024
    let mem = os_mmap(chunk)
    if mem == null { return null as *u8 }
    comptime if memory != "off" && memory != "fast" {
        rt_reg_slab(mem, mem + chunk)
    }
    g_heap_shards[sh].slab_ptr = mem + block_sz
    g_heap_shards[sh].slab_end = mem + chunk
    return mem
}

@cfg(memory != "off" && memory != "fast")
@inline(never)
@no_bounds_check
@allow(mem_all)
fn heap_bibop_grow(sh: i64, cls: i64, block_sz: i64) -> *u8 {
    // Carve a 64KB-aligned single-size-class BiBOP slab from a 1MB (16-slab) super-chunk
    var pheld: bool = false
    comptime if threading == "multi" {
        if atomic_load_ord(&g_mem_mt_enabled, 1) != 0 {
            while atomic_cas_val_ord(&g_bibop_pool_lock, 0 as u32, 1 as u32, 1, 0) != 0 {
                while atomic_load_ord(&g_bibop_pool_lock, 0) != 0 { asm { "pause" } }
            }
            pheld = true
        }
    }
    var aligned = g_bibop_pool_ptr
    if aligned == null || (aligned + 65536) > g_bibop_pool_end {
        comptime if os == "windows" {
            let raw = os_mmap(1048576)
            if raw == null {
                comptime if threading == "multi" { if pheld { atomic_store_ord(&g_bibop_pool_lock, 0 as u32, 2) } }
                return null as *u8
            }
            if ((raw as u64) & (65535 as u64)) == (0 as u64) {
                aligned = raw
                g_bibop_pool_end = raw + 1048576
            } else {
                let raw2 = os_mmap(1114112)
                if raw2 == null {
                    comptime if threading == "multi" { if pheld { atomic_store_ord(&g_bibop_pool_lock, 0 as u32, 2) } }
                    return null as *u8
                }
                let au = ((raw2 as u64) + (65535 as u64)) & (~(65535 as u64))
                aligned = au as *u8
                g_bibop_pool_end = aligned + 1048576
            }
        } else {
            let raw = os_mmap(1114112)
            if raw == null {
                comptime if threading == "multi" { if pheld { atomic_store_ord(&g_bibop_pool_lock, 0 as u32, 2) } }
                return null as *u8
            }
            let ru = raw as u64
            let au = (ru + (65535 as u64)) & (~(65535 as u64))
            let lead = (au - ru) as i64
            if lead > 0 { os_munmap(raw, lead) }
            let trail = (ru + (1114112 as u64) - (au + (1048576 as u64))) as i64
            if trail > 0 { os_munmap((au + (1048576 as u64)) as *u8, trail) }
            aligned = au as *u8
            g_bibop_pool_end = aligned + 1048576
        }
    }
    g_bibop_pool_ptr = aligned + 65536
    comptime if threading == "multi" {
        if pheld { atomic_store_ord(&g_bibop_pool_lock, 0 as u32, 2) }
    }
    let max_slots = (65536 - 64) / (block_sz + 8)
    let data_off = (64 + max_slots * 8 + 15) & (-16)
    var slot_cnt = (65536 - data_off) / block_sz
    if slot_cnt > max_slots { slot_cnt = max_slots }
    let bh = aligned as *u64
    bh[0] = 0x46534249424F5031 as u64
    bh[1] = block_sz as u64
    bh[2] = data_off as u64
    bh[3] = slot_cnt as u64
    bh[4] = cls as u64
    bh[5] = ((4294967296 as u64) + (block_sz as u64) - (1 as u64)) / (block_sz as u64)
    rt_reg_slab(aligned, aligned + 65536)
    let base = aligned + data_off
    g_heap_bibop[sh].slab_ptr[cls] = base + block_sz
    g_heap_bibop[sh].slab_end[cls] = base + slot_cnt * block_sz
    return base
}

@cfg(memory != "off" && memory != "fast")
@inline(always)
@no_bounds_check
@allow(mem_all)
fn heap_bibop_set_meta(raw: *u8, req: i64, st: i64, init_all: i64) {
    let ru = raw as u64
    let slab = ru & (~(65535 as u64))
    let bh = slab as *u64
    let doff = bh[2]
    let recip = bh[5]
    if recip != (0 as u64) && ru >= slab + doff {
        let idx = ((ru - (slab + doff)) * recip) >> (32 as u64)
        let word: u64 = ((req as u64) & (4294967295 as u64)) | (((st as u64) & (255 as u64)) << (32 as u64)) | (((init_all as u64) & (255 as u64)) << (40 as u64))
        atomic_store_ord((slab + (64 as u64) + idx * (8 as u64)) as *u64, word, 2)
    }
}

@cfg(memory != "off" && memory != "fast")
@inline(never)
@no_bounds_check
fn heap_quarantine_flush(sh: i64, s: *HeapShard, raw: *u8, cls: i64) {
    let q = &g_heap_quarantine[sh]
    let idx = q.head as i64
    if q.cnt >= 64 {
        let old_raw = q.ring[idx]
        let old_cls = q.cls[idx] as i64
        if old_raw != null && (old_cls as u64) < (HEAP_NUM_CLASSES as u64) {
            let link = old_raw as **u8
            link[0] = s.free_lists[old_cls]
            s.free_lists[old_cls] = old_raw
        }
    } else {
        q.cnt = q.cnt + (1 as i32)
    }
    q.ring[idx] = raw
    q.cls[idx] = cls as u8
    q.head = ((idx + 1) & 63) as i32
}

@cfg(memory != "off" && memory != "fast")
@inline(never)
@no_bounds_check
@allow(mem_all)
fn heap_large_q_push(raw: *u8, map_sz: i64) {
    // Quarantine freed large blocks with PROT_NONE before os_munmap (cap at 8MB per block to avoid hoarding)
    if map_sz > 8388608 {
        os_munmap(raw, map_sz)
        return
    }
    os_mprotect_none(raw, map_sz)
    var held: bool = false
    comptime if threading == "multi" {
        if atomic_load_ord(&g_mem_mt_enabled, 1) != 0 {
            while atomic_cas_val_ord(&g_large_q_lock, 0 as u32, 1 as u32, 1, 0) != 0 {
                while atomic_load_ord(&g_large_q_lock, 0) != 0 { asm { "pause" } }
            }
            held = true
        }
    }
    let idx = g_large_q_head as i64
    let old_p = g_large_q_ptr[idx]
    let old_s = g_large_q_sz[idx]
    g_large_q_ptr[idx] = raw
    g_large_q_sz[idx] = map_sz
    g_large_q_head = ((idx + 1) & 15) as i32
    comptime if threading == "multi" {
        if held { atomic_store_ord(&g_large_q_lock, 0 as u32, 2) }
    }
    if old_p != null && old_s > 0 {
        os_munmap(old_p, old_s)
    }
}

// A destroyed arena's runtime records stay "freed" so that a later access traps as use-after-free. That is only
// true while nothing else can be mapped over the range, so the mapping waits PROT_NONE in a 16-entry ring (as
// large heap blocks do); when it leaves the ring the runtime drops its records, then the range is unmapped.
// Mappings over 8MB skip the ring: records dropped and range unmapped at once (a later access faults instead).
// The ring keeps addresses as integers: in provenance mode storing a pointer to freed memory is itself a trap,
// and an integer turns back into a pointer only after rt_forget_range has dropped the records.
// Known limit: a user @region_destroy allocator that unmaps its own memory gets none of this, so its freed
// records can still match an untracked mapping that later reuses the range.
@cfg(memory != "off" && memory != "fast")
@inline(never)
@no_bounds_check
@allow(mem_all)
fn arena_q_push(base: *u8, cap: i64) {
    let adr = base as i64
    if cap > 8388608 {
        rt_forget_range(adr, cap)
        os_munmap(base, cap)
        return
    }
    os_mprotect_none(base, cap)
    var held: bool = false
    comptime if threading == "multi" {
        if atomic_load_ord(&g_mem_mt_enabled, 1) != 0 {
            while atomic_cas_val_ord(&g_arena_q_lock, 0 as u32, 1 as u32, 1, 0) != 0 {
                while atomic_load_ord(&g_arena_q_lock, 0) != 0 { asm { "pause" } }
            }
            held = true
        }
    }
    let idx = g_arena_q_head as i64
    let old_a = g_arena_q_adr[idx]
    let old_s = g_arena_q_sz[idx]
    g_arena_q_adr[idx] = adr
    g_arena_q_sz[idx] = cap
    g_arena_q_head = ((idx + 1) & 15) as i32
    comptime if threading == "multi" {
        if held { atomic_store_ord(&g_arena_q_lock, 0 as u32, 2) }
    }
    if old_a != 0 && old_s > 0 {
        rt_forget_range(old_a, old_s)
        os_munmap(old_a as *u8, old_s)
    }
}

@inline(never)
@allow(mem_all)
fn arena_unmap(base: *u8, cap: i64) {
    comptime if memory != "off" && memory != "fast" {
        arena_q_push(base, cap)
    } else {
        os_munmap(base, cap)
    }
}

@inline(never)
@allow(mem_all)
fn heap_mmap_raw(map_sz: i64) -> *u8 {
    return os_mmap(map_sz)
}

@inline(never)
@allow(mem_all)
fn heap_free_large(raw: *u8, map_sz: i64) {
    comptime if memory != "off" && memory != "fast" {
        heap_large_q_push(raw, map_sz)
    } else {
        os_munmap(raw, map_sz)
    }
}

@inline(always)
fn heap_shard_ptr_lock(s: *HeapShard) {
    while atomic_cas_val_ord(&s.lock, 0 as u32, 1 as u32, 1, 0) != 0 {
        while atomic_load_ord(&s.lock, 0) != 0 {
            asm { "pause" }
        }
    }
}

@inline(always)
fn heap_shard_ptr_unlock(s: *HeapShard) {
    atomic_store_ord(&s.lock, 0 as u32, 2)
}

@inline(never)
@no_bounds_check
fn heap_alloc_slow(req: i64, cls: i64, sh: i64, held: bool) -> *u8 {
    if cls >= 0 {
        var block_sz: i64 = 0
        if cls < 15 {
            block_sz = (cls + 2) << 4
        } else {
            block_sz = 512 << (cls - 15)
        }
        let s = &g_heap_shards[sh]
        var raw = null as *u8
        comptime if memory != "off" && memory != "fast" {
            let bs = &g_heap_bibop[sh]
            raw = bs.slab_ptr[cls]
            if raw == null || (raw + block_sz) > bs.slab_end[cls] {
                raw = heap_bibop_grow(sh, cls, block_sz)
                if raw == null {
                    comptime if threading == "multi" {
                        if held { heap_shard_ptr_unlock(s) }
                    }
                    return null as *u8
                }
            } else {
                bs.slab_ptr[cls] = raw + block_sz
            }
        } else {
            raw = s.slab_ptr
            if raw == null || (raw + block_sz) > s.slab_end {
                raw = heap_slab_grow(sh, block_sz)
                if raw == null {
                    comptime if threading == "multi" {
                        if held { heap_shard_ptr_unlock(s) }
                    }
                    return null as *u8
                }
            } else {
                s.slab_ptr = raw + block_sz
            }
        }
        comptime if threading == "multi" {
            if held { heap_shard_ptr_unlock(s) }
        }
        let hdr = raw as *i64
        hdr[0] = req
        hdr[1] = (sh << 8) | cls
        let uptr = raw + 16
        comptime if memory != "off" && memory != "fast" {
            // Poison freshly allocated slab bytes with 0xAA (up to 4096B)
            var plim = req
            if plim > 4096 { plim = 4096 }
            let pw = uptr as *u64
            let wcnt = plim >> 3
            var wi: i64 = 0
            while wi < wcnt { pw[wi] = 0xAAAAAAAAAAAAAAAA as u64; wi += 1 }
            var pi = wcnt << 3
            while pi < plim { uptr[pi] = 0xAA as u8; pi += 1 }
            let rz = block_sz - 16 - req
            if rz >= 32 {
                let rzp = (uptr + req) as *u64
                rzp[0] = 0xFEFEFEFEFEFEFEFE as u64
                rzp[1] = 0xFEFEFEFEFEFEFEFE as u64
                rzp[2] = 0xFEFEFEFEFEFEFEFE as u64
                rzp[3] = 0xFEFEFEFEFEFEFEFE as u64
            } else if rz > 0 {
                var ri: i64 = 0
                while ri < rz { (uptr + req)[ri] = 0xFE as u8; ri += 1 }
            }
            heap_bibop_set_meta(raw, req, 1, 0)
        }
        return uptr
    }
    // Large allocation (> 32 KB): direct runtime-page-aligned os_mmap (4KB / 16KB / 64KB safe)
    var total = (req + 31) & (-16)
    comptime if memory != "off" && memory != "fast" {
        total = (req + 63) & (-16)
    }
    let ps = os_page_size()
    let map_sz = (total + ps - 1) & (-ps)
    let raw = heap_mmap_raw(map_sz)
    if raw == null { return null as *u8 }
    let hdr = raw as *i64
    hdr[0] = req
    hdr[1] = -map_sz
    let uptr = raw + 16
    comptime if memory != "off" && memory != "fast" {
        let rzp = (uptr + req) as *u64
        rzp[0] = 0xFEFEFEFEFEFEFEFE as u64
        rzp[1] = 0xFEFEFEFEFEFEFEFE as u64
        rzp[2] = 0xFEFEFEFEFEFEFEFE as u64
        rzp[3] = 0xFEFEFEFEFEFEFEFE as u64
    }
    return uptr
}

@alloc(domain="heap", size=0)
@no_bounds_check
fn heap_alloc(size: i64) -> *u8 {
    if size < 0 || size > HEAP_MAX_ALLOC {
        comptime if memory != "off" { rt_trap(8) }
        return null as *u8
    }
    let req = size
    var alloc_req = req
    comptime if memory != "off" && memory != "fast" {
        // Reserve 32-byte trailing redzone for all slab allocations up to 32720B (preserving 32752B slab boundary)
        if alloc_req <= 32720 { alloc_req = alloc_req + 32 }
    }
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
    if cls < 0 {
        return heap_alloc_slow(req, -1, 0, false)
    }
    comptime if threading == "multi" {
        if atomic_load_ord(&g_mem_mt_enabled, 1) == 0 {
            let s = &g_heap_shards[0]
            let head = s.free_lists[cls]
            if head != null {
                s.free_lists[cls] = (head as **u8)[0]
                let hdr = head as *i64
                hdr[0] = req
                hdr[1] = cls
                let uptr = head + 16
                comptime if memory != "off" && memory != "fast" {
                    var plim = req
                    if plim > 4096 { plim = 4096 }
                    let pw = uptr as *u64
                    let wcnt = plim >> 3
                    var wi: i64 = 0
                    while wi < wcnt { pw[wi] = 0xAAAAAAAAAAAAAAAA as u64; wi += 1 }
                    var pi = wcnt << 3
                    while pi < plim { uptr[pi] = 0xAA as u8; pi += 1 }
                    if req <= 32720 {
                        let rzp = (uptr + req) as *u64
                        rzp[0] = 0xFEFEFEFEFEFEFEFE as u64; rzp[1] = 0xFEFEFEFEFEFEFEFE as u64
                        rzp[2] = 0xFEFEFEFEFEFEFEFE as u64; rzp[3] = 0xFEFEFEFEFEFEFEFE as u64
                    }
                    heap_bibop_set_meta(head, req, 1, 0)
                }
                return uptr
            }
            return heap_alloc_slow(req, cls, 0, false)
        }
        var sp_probe: i64 = 0
        let sp = (&sp_probe) as u64
        let h = ((sp >> (14 as u64)) ^ (sp >> (20 as u64))) * (2654435761 as u64)
        let sh = ((h >> (26 as u64)) as i64) & 63
        let s = &g_heap_shards[sh]
        heap_shard_ptr_lock(s)
        let head = s.free_lists[cls]
        if head != null {
            s.free_lists[cls] = (head as **u8)[0]
            heap_shard_ptr_unlock(s)
            let hdr = head as *i64
            hdr[0] = req
            hdr[1] = (sh << 8) | cls
            let uptr = head + 16
            comptime if memory != "off" && memory != "fast" {
                var plim = req
                if plim > 4096 { plim = 4096 }
                let pw = uptr as *u64
                let wcnt = plim >> 3
                var wi: i64 = 0
                while wi < wcnt { pw[wi] = 0xAAAAAAAAAAAAAAAA as u64; wi += 1 }
                var pi = wcnt << 3
                while pi < plim { uptr[pi] = 0xAA as u8; pi += 1 }
                if req <= 32720 {
                    let rzp = (uptr + req) as *u64
                    rzp[0] = 0xFEFEFEFEFEFEFEFE as u64; rzp[1] = 0xFEFEFEFEFEFEFEFE as u64
                    rzp[2] = 0xFEFEFEFEFEFEFEFE as u64; rzp[3] = 0xFEFEFEFEFEFEFEFE as u64
                }
                heap_bibop_set_meta(head, req, 1, 0)
            }
            return uptr
        }
        return heap_alloc_slow(req, cls, sh, true)
    } else {
        let s = &g_heap_shards[0]
        let head = s.free_lists[cls]
        if head != null {
            s.free_lists[cls] = (head as **u8)[0]
            let hdr = head as *i64
            hdr[0] = req
            hdr[1] = cls
            let uptr = head + 16
            comptime if memory != "off" && memory != "fast" {
                var plim = req
                if plim > 4096 { plim = 4096 }
                let pw = uptr as *u64
                let wcnt = plim >> 3
                var wi: i64 = 0
                while wi < wcnt { pw[wi] = 0xAAAAAAAAAAAAAAAA as u64; wi += 1 }
                var pi = wcnt << 3
                while pi < plim { uptr[pi] = 0xAA as u8; pi += 1 }
                if req <= 32720 {
                    let rzp = (uptr + req) as *u64
                    rzp[0] = 0xFEFEFEFEFEFEFEFE as u64; rzp[1] = 0xFEFEFEFEFEFEFEFE as u64
                    rzp[2] = 0xFEFEFEFEFEFEFEFE as u64; rzp[3] = 0xFEFEFEFEFEFEFEFE as u64
                }
                heap_bibop_set_meta(head, req, 1, 0)
            }
            return uptr
        }
        return heap_alloc_slow(req, cls, 0, false)
    }
}

@free(ptr=0, domain="heap")
@no_bounds_check
fn heap_free(ptr: *u8) {
    if ptr == null { return }
    let raw = ptr - 16
    let tag = (raw as *i64)[1]
    if tag >= 0 {
        let cls = tag & 255
        if (cls as u64) < (HEAP_NUM_CLASSES as u64) {
            comptime if memory != "off" && memory != "fast" {
                heap_bibop_set_meta(raw, 0, 2, 0)
            }
            comptime if threading == "multi" {
                if atomic_load_ord(&g_mem_mt_enabled, 1) == 0 {
                    let s = &g_heap_shards[0]
                    comptime if memory != "off" && memory != "fast" {
                        heap_quarantine_flush(0, s, raw, cls)
                    } else {
                        let link = raw as **u8
                        link[0] = s.free_lists[cls]
                        s.free_lists[cls] = raw
                    }
                    return
                }
                let sh = (tag >> 8) & 63
                let s = &g_heap_shards[sh]
                heap_shard_ptr_lock(s)
                comptime if memory != "off" && memory != "fast" {
                    heap_quarantine_flush(sh, s, raw, cls)
                } else {
                    let link = raw as **u8
                    link[0] = s.free_lists[cls]
                    s.free_lists[cls] = raw
                }
                heap_shard_ptr_unlock(s)
            } else {
                let s = &g_heap_shards[0]
                comptime if memory != "off" && memory != "fast" {
                    heap_quarantine_flush(0, s, raw, cls)
                } else {
                    let link = raw as **u8
                    link[0] = s.free_lists[cls]
                    s.free_lists[cls] = raw
                }
            }
            return
        }
    }
    if tag < 0 {
        heap_free_large(raw, -tag)
    }
}

@realloc(ptr=0, size=1, domain="heap")
fn heap_realloc(ptr: *u8, new_size: i64) -> *u8 {
    if new_size < 0 || new_size > HEAP_MAX_ALLOC {
        comptime if memory != "off" { rt_trap(8) }
        return null as *u8
    }
    if ptr == null { return heap_alloc(new_size) }
    let req = new_size
    let raw = ptr - 16
    let hdr = raw as *i64
    let old_req = hdr[0]
    let tag = hdr[1]
    // In strict/provenance/tsan/full, ALWAYS move on realloc so aliases to old ptr deterministically trap UAF
    comptime if memory == "off" || memory == "fast" {
        if tag >= 0 {
            let cls = tag & 255
            if (cls as u64) < (HEAP_NUM_CLASSES as u64) {
                var block_sz: i64 = 0
                if cls < 15 {
                    block_sz = (cls + 2) << 4
                } else {
                    block_sz = 512 << (cls - 15)
                }
                if req <= block_sz - 16 {
                    hdr[0] = req
                    return ptr
                }
            }
        }
    }
    let np = heap_alloc(req)
    if np == null { return null as *u8 }
    var copy_n = old_req
    if req < copy_n { copy_n = req }
    if copy_n > 0 {
        // Inline byte copy avoids triggering uninit checks on partially-initialized tail bytes during realloc
        var ci: i64 = 0
        while ci + 8 <= copy_n {
            ((np + ci) as *u64)[0] = ((ptr + ci) as *const u64)[0]
            ci += 8
        }
        while ci < copy_n {
            np[ci] = ptr[ci]
            ci += 1
        }
        comptime if memory != "off" && memory != "fast" {
            rt_copy_init(np, ptr, copy_n)
        }
    }
    heap_free(ptr)
    return np
}

@alloc(domain="heap", size=0, zeroed=true)
@no_bounds_check
@allow(mem_uninit)
fn heap_alloc_zeroed(size: i64) -> *u8 {
    let p = heap_alloc(size)
    if p == null || size <= 0 { return p }
    // Large allocations (>32KB) come directly from demand-zeroed OS mmap
    let tag = ((p - 16) as *i64)[1]
    if tag >= 0 {
        var i: i64 = 0
        if size >= 16 {
            let zv = u8x16.splat(0 as u8)
            while i + 16 <= size {
                u8x16.store(p + i, zv)
                i += 16
            }
        }
        while i + 8 <= size {
            ((p + i) as *u64)[0] = 0 as u64
            i += 8
        }
        while i < size {
            p[i] = 0 as u8
            i += 1
        }
        comptime if memory != "off" && memory != "fast" {
            heap_bibop_set_meta(p - 16, size, 1, 1)
        }
    }
    return p
}

// Proof-guided unguarded fast-path for statically proven PRF_LOCAL_LIFECYCLE allocations in strict/provenance.
// Skips 0xAA/0xFE poison loops & FIFO quarantine while keeping BiBOP slot metadata 100% consistent.
@cfg(memory != "off" && memory != "fast")
@inline(never)
@no_bounds_check
@allow(mem_all)
fn heap_alloc_slow_ug(req: i64, cls: i64, sh: i64, held: bool) -> *u8 {
    if cls >= 0 {
        var block_sz: i64 = 0
        if cls < 15 { block_sz = (cls + 2) << 4 } else { block_sz = 512 << (cls - 15) }
        let s = &g_heap_shards[sh]
        let bs = &g_heap_bibop[sh]
        var raw = bs.slab_ptr[cls]
        if raw == null || (raw + block_sz) > bs.slab_end[cls] {
            raw = heap_bibop_grow(sh, cls, block_sz)
            if raw == null {
                comptime if threading == "multi" {
                    if held { heap_shard_ptr_unlock(s) }
                }
                return null as *u8
            }
        } else {
            bs.slab_ptr[cls] = raw + block_sz
        }
        comptime if threading == "multi" {
            if held { heap_shard_ptr_unlock(s) }
        }
        let hdr = raw as *i64
        hdr[0] = req
        hdr[1] = (sh << 8) | cls
        return raw + 16
    }
    let total = (req + 31) & (-16)
    let ps = os_page_size()
    let map_sz = (total + ps - 1) & (-ps)
    let raw = heap_mmap_raw(map_sz)
    if raw == null { return null as *u8 }
    let hdr = raw as *i64
    hdr[0] = req
    hdr[1] = -map_sz
    return raw + 16
}

@cfg(memory != "off" && memory != "fast")
@no_bounds_check
@allow(mem_all)
fn heap_alloc_unguarded(size: i64) -> *u8 {
    if size < 0 || size > HEAP_MAX_ALLOC {
        rt_trap(8)
        return null as *u8
    }
    let req = size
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
    if cls < 0 { return heap_alloc_slow_ug(req, -1, 0, false) }
    comptime if threading == "multi" {
        if atomic_load_ord(&g_mem_mt_enabled, 1) == 0 {
            let s = &g_heap_shards[0]
            let head = s.free_lists[cls]
            if head != null {
                s.free_lists[cls] = (head as **u8)[0]
                let hdr = head as *i64
                hdr[0] = req
                hdr[1] = cls
                return head + 16
            }
            return heap_alloc_slow_ug(req, cls, 0, false)
        }
        var sp_probe: i64 = 0
        let sp = (&sp_probe) as u64
        let h = ((sp >> (14 as u64)) ^ (sp >> (20 as u64))) * (2654435761 as u64)
        let sh = ((h >> (26 as u64)) as i64) & 63
        let s = &g_heap_shards[sh]
        heap_shard_ptr_lock(s)
        let head = s.free_lists[cls]
        if head != null {
            s.free_lists[cls] = (head as **u8)[0]
            heap_shard_ptr_unlock(s)
            let hdr = head as *i64
            hdr[0] = req
            hdr[1] = (sh << 8) | cls
            return head + 16
        }
        return heap_alloc_slow_ug(req, cls, sh, true)
    } else {
        let s = &g_heap_shards[0]
        let head = s.free_lists[cls]
        if head != null {
            s.free_lists[cls] = (head as **u8)[0]
            let hdr = head as *i64
            hdr[0] = req
            hdr[1] = cls
            return head + 16
        }
        return heap_alloc_slow_ug(req, cls, 0, false)
    }
}

@cfg(memory != "off" && memory != "fast")
@no_bounds_check
@allow(mem_all)
fn heap_free_unguarded(ptr: *u8) {
    if ptr == null { return }
    let raw = ptr - 16
    let tag = (raw as *i64)[1]
    if tag >= 0 {
        let cls = tag & 255
        if (cls as u64) < (HEAP_NUM_CLASSES as u64) {
            comptime if threading == "multi" {
                if atomic_load_ord(&g_mem_mt_enabled, 1) == 0 {
                    let s = &g_heap_shards[0]
                    let link = raw as **u8
                    link[0] = s.free_lists[cls]
                    s.free_lists[cls] = raw
                    return
                }
                let sh = (tag >> 8) & 63
                let s = &g_heap_shards[sh]
                heap_shard_ptr_lock(s)
                let link = raw as **u8
                link[0] = s.free_lists[cls]
                s.free_lists[cls] = raw
                heap_shard_ptr_unlock(s)
            } else {
                let s = &g_heap_shards[0]
                let link = raw as **u8
                link[0] = s.free_lists[cls]
                s.free_lists[cls] = raw
            }
            return
        }
    }
    if tag < 0 {
        os_munmap(raw, -tag)
    }
}

// --- Bump Arena Allocator ---
struct Arena {
    base: *u8,
    pos: i64,
    cap: i64,
}

@region_init(region=0)
fn arena_init(a: *Arena, cap: i64) {
    if cap < 0 || cap > HEAP_MAX_ALLOC {
        comptime if memory != "off" { rt_trap(8) }
        a.base = null as *u8
        a.pos = 0
        a.cap = 0
        return
    }
    a.base = os_mmap(cap)
    a.pos = 0
    a.cap = cap
}

@region_destroy(region=0)
fn arena_destroy(a: *Arena) {
    if a.base != null && a.cap > 0 {
        arena_unmap(a.base, a.cap)
        a.base = null as *u8
        a.pos = 0
        a.cap = 0
    }
}

@region_reset(region=0)
fn arena_reset(a: *Arena) {
    a.pos = 0
}

@region_alloc(region=0, size=1)
fn arena_push(a: *Arena, size: i64, align: i64) -> *u8 {
    if size < 0 || size > HEAP_MAX_ALLOC {
        comptime if memory != "off" { rt_trap(8) }
        return null as *u8
    }
    var al = align
    if al < 1 { al = 1 }
    if al > 1073741824 { return null as *u8 }
    var p: i64 = 0
    if (al & (al - 1)) == 0 {
        p = (a.pos + al - 1) & (-al)
    } else {
        p = ((a.pos + al - 1) / al) * al
    }
    if p < a.pos || p > a.cap || size > a.cap - p {
        return null as *u8
    }
    a.pos = p + size
    return a.base + p
}

// --- Generational Handle[T] & Pool[T] (Zero-Cost Generational Slot Storage) ---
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
    next_free: i64,
}

fn pool_init[T](p: *Pool[T], cap: i64) {
    if cap < 0 {
        comptime if memory != "off" { rt_trap(8) }
        p.data = null as *T; p.gens = null as *u32; p.alive = null as *u8
        p.cap = 0; p.count = 0; p.next_free = 0
        return
    }
    let data_bytes = checked_mul_i64(cap, sizeof(T))
    let gens_bytes = checked_mul_i64(cap, sizeof(u32))
    p.data  = heap_alloc(data_bytes) as *T
    p.gens  = heap_alloc(gens_bytes) as *u32
    p.alive = heap_alloc(cap)
    p.cap   = cap
    p.count = 0
    p.next_free = 0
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
    p.next_free = 0
}

fn pool_insert[T](p: *Pool[T], val: T) -> Handle[T] {
    if p.count >= p.cap {
        return Handle[T] { idx: 0 as u32, gen: 0 as u32 }
    }
    let cap = p.cap
    let alive = p.alive
    var start = p.next_free
    if start < 0 || start >= cap { start = 0 }
    var i = start
    while i < cap {
        if alive[i] == 0 {
            alive[i] = 1 as u8
            p.data[i] = val
            p.count += 1
            var nf = i + 1
            if nf >= cap { nf = 0 }
            p.next_free = nf
            return Handle[T] { idx: i as u32, gen: p.gens[i] }
        }
        i += 1
    }
    i = 0
    while i < start {
        if alive[i] == 0 {
            alive[i] = 1 as u8
            p.data[i] = val
            p.count += 1
            p.next_free = i + 1
            return Handle[T] { idx: i as u32, gen: p.gens[i] }
        }
        i += 1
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
    var ng = (p.gens[i] + (1 as u32)) as u32
    if ng == 0 { ng = 1 as u32 }
    p.gens[i] = ng
    p.count -= 1
    if i < p.next_free { p.next_free = i }
    return true
}

// --- Byte, String & Hash Utilities ---
@no_bounds_check
@writes(ptr=0, len=2)
@reads(ptr=1, len=2)
fn mem_copy_bytes(dst: *u8, src: *const u8, len: i64) {
    var i: i64 = 0
    if len >= 32 {
        let lim32 = len - 32
        while i <= lim32 {
            let sp = src + i
            let dp = dst + i
            let v0 = u8x16.load(sp)
            let v1 = u8x16.load(sp + 16)
            u8x16.store(dp, v0)
            u8x16.store(dp + 16, v1)
            i += 32
        }
    }
    if i + 16 <= len {
        let v0 = u8x16.load(src + i)
        u8x16.store(dst + i, v0)
        i += 16
    }
    if i + 8 <= len {
        ((dst + i) as *u64)[0] = ((src + i) as *const u64)[0]
        i += 8
    }
    while i < len {
        dst[i] = src[i]
        i += 1
    }
}

@no_bounds_check
@writes(ptr=0, len=2)
fn mem_set_bytes(dst: *u8, val: u8, len: i64) {
    var i: i64 = 0
    if len >= 16 {
        let vv = u8x16.splat(val)
        if len >= 32 {
            let lim32 = len - 32
            while i <= lim32 {
                let dp = dst + i
                u8x16.store(dp, vv)
                u8x16.store(dp + 16, vv)
                i += 32
            }
        }
        if i + 16 <= len {
            u8x16.store(dst + i, vv)
            i += 16
        }
    }
    if i + 8 <= len {
        let w = (val as u64) * (0x0101010101010101 as u64)
        ((dst + i) as *u64)[0] = w
        i += 8
    }
    while i < len {
        dst[i] = val
        i += 1
    }
}

@no_bounds_check
@reads(ptr=0, len=2)
@reads(ptr=1, len=2)
fn mem_cmp_bytes(a: *const u8, b: *const u8, len: i64) -> i64 {
    var i: i64 = 0
    let lim8 = len - 8
    while i <= lim8 {
        if ((a + i) as *const u64)[0] != ((b + i) as *const u64)[0] {
            break
        }
        i += 8
    }
    while i < len {
        let ca = a[i]
        let cb = b[i]
        if ca != cb {
            return (ca as i64) - (cb as i64)
        }
        i += 1
    }
    return 0
}

@no_bounds_check
fn str_len(s: *const u8) -> i64 {
    comptime if memory == "off" || memory == "fast" {
        var p = s
        // Align up to 8-byte boundary (page-safe: never crosses a 4KB page)
        while ((p as u64) & (7 as u64)) != (0 as u64) {
            if p[0] == 0 { return (p as i64) - (s as i64) }
            p = p + 1
        }
        let lo: u64 = 0x0101010101010101 as u64
        let hi: u64 = 0x8080808080808080 as u64
        while true {
            let w = (p as *const u64)[0]
            if ((w - lo) & (~w) & hi) != (0 as u64) { break }
            p = p + 8
        }
        while p[0] != 0 { p = p + 1 }
        return (p as i64) - (s as i64)
    } else {
        var n: i64 = 0
        while s[n] != 0 {
            n += 1
        }
        return n
    }
}

@no_bounds_check
fn str_equal(a: *const u8, b: *const u8) -> bool {
    if a == b { return true }
    var i: i64 = 0
    while true {
        let ca = a[i]
        let cb = b[i]
        if ca != cb { return false }
        if ca == 0 { return true }
        i += 1
    }
    return true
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
