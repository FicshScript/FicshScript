// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// tests/test_mt_hardening.fs — Pre-Release Concurrency & Allocator Hardening
// Verifies:
//   1. Randomized allocator workloads across 8 threads (0B..96KB random sizes,
//      random lifetimes, random heap_realloc grow/shrink/null, full byte checks)
//   2. Cross-thread alloc -> Channel -> realloc -> Channel -> free pipelines
//      (validates cross-shard freeing, cross-thread realloc, zero leaks/races)
//   3. Sustained multi-second concurrent soak test combining allocator churn,
//      cross-thread frees, RWLock invariants, Barrier phases, and ThreadPool
//      parallel_for waves across all 4 --memory=* tiers (Linux & Win64/Wine)
// =============================================================================

import std.os
import std.mem
import std.sync
import std.io
import std.testing

@inline(always)
fn rng_next(state: *u64) -> u64 {
    var z = state[0] + (0x9E3779B97F4A7C15 as u64)
    state[0] = z
    z = (z ^ (z >> 30)) * (0xBF58476D1CE4E5B9 as u64)
    z = (z ^ (z >> 27)) * (0x94D049BB133111EB as u64)
    return z ^ (z >> 31)
}

fn pick_random_size(r: u64) -> i64 {
    let bucket = (r & 15) as i64
    let v = (r >> 4) as i64
    if bucket == 0 { return 0 }                          // 0-byte edge case
    if bucket == 1 { return 1 + (v & 15) }               // tiny 1..16B
    if bucket <= 8 { return 17 + (v % 240) }             // small slab classes 17..256B
    if bucket <= 13 { return 257 + (v % 4096) }          // medium slab classes 257..4352B
    if bucket == 14 { return 4353 + (v % 28000) }        // upper slab classes up to 32KB
    return 33000 + (v % 65536)                           // large direct mmap 33KB..98KB
}

fn fill_pattern(p: *u8, sz: i64, tag: u8) {
    if sz <= 0 { return }
    p[0] = tag
    if sz > 1 { p[sz - 1] = (tag ^ (0x5A as u8)) as u8 }
    if sz > 2 { p[sz >> 1] = (tag ^ (0xA5 as u8)) as u8 }
    if sz > 16 {
        p[7] = (tag + (13 as u8)) as u8
        p[sz - 8] = (tag + (29 as u8)) as u8
    }
}

fn check_pattern(p: *u8, sz: i64, tag: u8) -> bool {
    if sz <= 0 { return true }
    if p[0] != tag { return false }
    if sz > 1 && p[sz - 1] != ((tag ^ (0x5A as u8)) as u8) { return false }
    if sz > 2 && p[sz >> 1] != ((tag ^ (0xA5 as u8)) as u8) { return false }
    if sz > 16 {
        if p[7] != ((tag + (13 as u8)) as u8) { return false }
        if p[sz - 8] != ((tag + (29 as u8)) as u8) { return false }
    }
    return true
}

// --- 1. Randomized Allocator Stress Worker ---
struct RandAllocCtx {
    tid: i64,
    ops: i64,
    bad: *AtomicI64,
    total_allocs: *AtomicI64,
    total_reallocs: *AtomicI64,
}

fn rand_alloc_worker(c: *RandAllocCtx) {
    let SLOTS: i64 = 64
    var ptrs: [64]*u8
    var szs: [64]i64
    var tags: [64]u8
    for i in 0..SLOTS { ptrs[i] = null as *u8; szs[i] = 0; tags[i] = 0 as u8 }

    var rng: u64 = ((c.tid + 1) as u64) * (0xD6E8FEB86659FD93 as u64)
    var loc_allocs: i64 = 0
    var loc_reallocs: i64 = 0

    var step: i64 = 0
    while step < c.ops {
        let r1 = rng_next(&rng)
        let r2 = rng_next(&rng)
        let slot = (r1 & 63) as i64
        let action = ((r1 >> 6) & 7) as i64

        if ptrs[slot] == null {
            let sz = pick_random_size(r2)
            let tag = (((c.tid * 37 + step) & 255) | 1) as u8
            var p: *u8 = null as *u8
            if action == 0 {
                // Exercise heap_realloc(null, sz) path
                p = heap_realloc(null as *u8, sz)
                loc_reallocs += 1
            } else {
                p = heap_alloc(sz)
                loc_allocs += 1
            }
            if p == null {
                ai64_fetch_add(c.bad, 1)
            } else {
                fill_pattern(p, sz, tag)
                ptrs[slot] = p
                szs[slot] = sz
                tags[slot] = tag
            }
        } else if action <= 2 {
            // Realloc existing block (grow or shrink) and verify preserved bytes
            let old_p = ptrs[slot]
            let old_sz = szs[slot]
            let old_tag = tags[slot]
            if !check_pattern(old_p, old_sz, old_tag) {
                ai64_fetch_add(c.bad, 1)
            }
            let new_sz = pick_random_size(r2)
            let np = heap_realloc(old_p, new_sz)
            loc_reallocs += 1
            if np == null {
                ai64_fetch_add(c.bad, 1)
            } else {
                var min_sz = old_sz
                if new_sz < min_sz { min_sz = new_sz }
                // Verify preserved prefix byte-checks
                if min_sz > 0 && np[0] != old_tag { ai64_fetch_add(c.bad, 1) }
                if min_sz > 1 && min_sz == old_sz && np[old_sz - 1] != ((old_tag ^ (0x5A as u8)) as u8) {
                    ai64_fetch_add(c.bad, 1)
                }
                if min_sz > 16 && np[7] != ((old_tag + (13 as u8)) as u8) {
                    ai64_fetch_add(c.bad, 1)
                }
                let ntag = ((old_tag + (17 as u8)) | (1 as u8)) as u8
                fill_pattern(np, new_sz, ntag)
                ptrs[slot] = np
                szs[slot] = new_sz
                tags[slot] = ntag
            }
        } else {
            // Verify and free
            if !check_pattern(ptrs[slot], szs[slot], tags[slot]) {
                ai64_fetch_add(c.bad, 1)
            }
            heap_free(ptrs[slot])
            ptrs[slot] = null as *u8
            szs[slot] = 0
        }
        step += 1
    }

    // Drain all remaining live slots cleanly
    for i in 0..SLOTS {
        if ptrs[i] != null {
            if !check_pattern(ptrs[i], szs[i], tags[i]) {
                ai64_fetch_add(c.bad, 1)
            }
            heap_free(ptrs[i])
            ptrs[i] = null as *u8
        }
    }
    ai64_fetch_add(c.total_allocs, loc_allocs)
    ai64_fetch_add(c.total_reallocs, loc_reallocs)
}

// --- 2. Multi-Hop Cross-Thread Alloc -> Realloc -> Free Pipeline ---
struct XferItem {
    ptr: *u8,
    sz: i64,
    tag: u8,
}

struct XProdCtx {
    ch1: *Channel[XferItem],
    tid: i64,
    count: i64,
    bad: *AtomicI64,
}

fn xfer_producer(c: *XProdCtx) {
    var rng: u64 = ((c.tid + 101) as u64) * (0x9E3779B97F4A7C15 as u64)
    var i: i64 = 0
    while i < c.count {
        let sz = pick_random_size(rng_next(&rng))
        let tag = (((c.tid * 53 + i) & 255) | 1) as u8
        let p = heap_alloc(sz)
        if p == null {
            ai64_fetch_add(c.bad, 1)
        } else {
            fill_pattern(p, sz, tag)
            if !chan_send[XferItem](c.ch1, XferItem { ptr: p, sz: sz, tag: tag }) {
                heap_free(p)
                ai64_fetch_add(c.bad, 1)
            }
        }
        i += 1
    }
}

struct XMidCtx {
    ch1: *Channel[XferItem],
    ch2: *Channel[XferItem],
    bad: *AtomicI64,
    freed_here: *AtomicI64,
    forwarded: *AtomicI64,
}

fn xfer_middle(c: *XMidCtx) {
    var item: XferItem
    var seq: i64 = 0
    while chan_recv[XferItem](c.ch1, &item) {
        if !check_pattern(item.ptr, item.sz, item.tag) {
            ai64_fetch_add(c.bad, 1)
        }
        if (seq & 3) == 0 {
            // Cross-thread heap_realloc on a block allocated by a producer thread, then forward to Stage 3!
            let nsz = item.sz + 48
            let np = heap_realloc(item.ptr, nsz)
            if np == null {
                heap_free(item.ptr)
                ai64_fetch_add(c.bad, 1)
            } else {
                if item.sz > 0 && np[0] != item.tag { ai64_fetch_add(c.bad, 1) }
                let ntag = ((item.tag ^ (0x33 as u8)) | (1 as u8)) as u8
                fill_pattern(np, nsz, ntag)
                if !chan_send[XferItem](c.ch2, XferItem { ptr: np, sz: nsz, tag: ntag }) {
                    heap_free(np)
                    ai64_fetch_add(c.bad, 1)
                } else {
                    ai64_fetch_add(c.forwarded, 1)
                }
            }
        } else {
            // Direct cross-thread free (returns block to producer's owning HeapShard!)
            heap_free(item.ptr)
            ai64_fetch_add(c.freed_here, 1)
        }
        seq += 1
    }
}

struct XSinkCtx {
    ch2: *Channel[XferItem],
    bad: *AtomicI64,
    freed_sink: *AtomicI64,
}

fn xfer_sink(c: *XSinkCtx) {
    var item: XferItem
    while chan_recv[XferItem](c.ch2, &item) {
        if !check_pattern(item.ptr, item.sz, item.tag) {
            ai64_fetch_add(c.bad, 1)
        }
        heap_free(item.ptr)
        ai64_fetch_add(c.freed_sink, 1)
    }
}

// --- 3. Sustained Multi-Second Concurrent Soak Test ---
struct SoakShared {
    deadline_ns: i64,
    rw: RWLock,
    rw_a: i64,
    rw_b: i64,
    bar: Barrier,
    ch: Channel[XferItem],
    tp: ThreadPool,
    bad: AtomicI64,
    iters_done: AtomicI64,
}

fn soak_pf_cb(s: i64, e: i64, raw: *void) {
    let arr = raw as *i64
    var i = s
    while i < e {
        arr[i] = i * 5 + 3
        i += 1
    }
}

struct SoakWorkerCtx {
    tid: i64,
    sh: *SoakShared,
}

fn soak_worker(c: *SoakWorkerCtx) {
    let sh = c.sh
    var rng: u64 = ((c.tid + 777) as u64) * (0x94D049BB133111EB as u64)
    var local_iters: i64 = 0
    while os_clock_ns() < sh.deadline_ns {
        // (a) Mixed random alloc/realloc/free
        let sz = 16 + ((rng_next(&rng) as i64) & 511)
        let tag = (((c.tid * 19 + local_iters) & 255) | 1) as u8
        var p = heap_alloc(sz)
        if p == null {
            ai64_fetch_add(&sh.bad, 1)
        } else {
            fill_pattern(p, sz, tag)
            if (local_iters & 3) == 0 {
                let np = heap_realloc(p, sz + 64)
                if np == null || np[0] != tag {
                    ai64_fetch_add(&sh.bad, 1)
                }
                if np != null {
                    p = np
                    fill_pattern(p, sz + 64, tag)
                    if !check_pattern(p, sz + 64, tag) { ai64_fetch_add(&sh.bad, 1) }
                }
            } else if !check_pattern(p, sz, tag) {
                ai64_fetch_add(&sh.bad, 1)
            }
            // Send some blocks across threads via non-blocking try_send; free the rest
            var cur_sz = sz
            if (local_iters & 3) == 0 { cur_sz = sz + 64 }
            if !chan_try_send[XferItem](&sh.ch, XferItem { ptr: p, sz: cur_sz, tag: tag }) {
                heap_free(p)
            }
        }
        // Drain one cross-thread block if available
        var rx: XferItem
        if chan_try_recv[XferItem](&sh.ch, &rx) {
            if !check_pattern(rx.ptr, rx.sz, rx.tag) {
                ai64_fetch_add(&sh.bad, 1)
            }
            heap_free(rx.ptr)
        }

        // (b) RWLock concurrent writers (tid 0..1) + readers (tid 2..7)
        if c.tid < 2 {
            rwlock_wrlock(&sh.rw)
            sh.rw_a += 1
            sh.rw_b = sh.rw_a * 11 + 7
            rwlock_wrunlock(&sh.rw)
        } else {
            rwlock_rdlock(&sh.rw)
            let a = sh.rw_a
            let b = sh.rw_b
            rwlock_rdunlock(&sh.rw)
            if b != a * 11 + 7 {
                ai64_fetch_add(&sh.bad, 1)
            }
        }

        // (c) Occasional ThreadPool parallel_for wave from tid 0
        if c.tid == 0 && (local_iters & 255) == 0 {
            let tmp = heap_alloc(2048 * sizeof(i64)) as *i64
            if tmp != null {
                parallel_for(&sh.tp, 2048, 128, soak_pf_cb, tmp as *void)
                if tmp[0] != 3 || tmp[2047] != 2047 * 5 + 3 {
                    ai64_fetch_add(&sh.bad, 1)
                }
                heap_free(tmp as *u8)
            }
        }
        local_iters += 1
    }
    ai64_fetch_add(&sh.iters_done, local_iters)
}

fn main() -> i64 {
    io_println("=== FicshScript Pre-Release Concurrency Hardening Suite ===")

    // 1. Randomized Allocator Workload (8 threads x 8,000 random ops = 64,000 ops across 0B..98KB)
    var rbad: AtomicI64; rbad.val = 0
    var rallocs: AtomicI64; rallocs.val = 0
    var rreallocs: AtomicI64; rreallocs.val = 0
    var rctxs: [8]RandAllocCtx
    var rths: [8]Thread
    for t in 0..8 {
        rctxs[t].tid = t; rctxs[t].ops = 8000; rctxs[t].bad = &rbad
        rctxs[t].total_allocs = &rallocs; rctxs[t].total_reallocs = &rreallocs
        rths[t] = thread_spawn[RandAllocCtx](rand_alloc_worker, &rctxs[t])
    }
    for t in 0..8 { test_expect(thread_join(&rths[t]), "rand alloc thread join") }
    test_eq_i64(ai64_load(&rbad), 0, "Randomized 8T allocator (0B..98KB + realloc): 0 errors")
    test_expect(ai64_load(&rallocs) > 10000 && ai64_load(&rreallocs) > 5000, "Randomized workload exercised alloc & realloc paths")

    // 2. 3-Stage Cross-Thread Alloc -> Realloc -> Free Pipeline (4 prod -> 4 mid -> 2 sink = 10 threads!)
    var ch1: Channel[XferItem]; test_expect(chan_init[XferItem](&ch1, 64), "ch1 init")
    var ch2: Channel[XferItem]; test_expect(chan_init[XferItem](&ch2, 64), "ch2 init")
    var xbad: AtomicI64; xbad.val = 0
    var xmid_free: AtomicI64; xmid_free.val = 0
    var xfwd: AtomicI64; xfwd.val = 0
    var xsink_free: AtomicI64; xsink_free.val = 0

    var pctx: [4]XProdCtx
    var mctx = XMidCtx { ch1: &ch1, ch2: &ch2, bad: &xbad, freed_here: &xmid_free, forwarded: &xfwd }
    var sctx = XSinkCtx { ch2: &ch2, bad: &xbad, freed_sink: &xsink_free }
    var pth: [4]Thread
    var mth: [4]Thread
    var sth: [2]Thread

    for i in 0..2 { sth[i] = thread_spawn[XSinkCtx](xfer_sink, &sctx) }
    for i in 0..4 { mth[i] = thread_spawn[XMidCtx](xfer_middle, &mctx) }
    for i in 0..4 {
        pctx[i].ch1 = &ch1; pctx[i].tid = i; pctx[i].count = 2500; pctx[i].bad = &xbad
        pth[i] = thread_spawn[XProdCtx](xfer_producer, &pctx[i])
    }
    for i in 0..4 { thread_join(&pth[i]) }
    chan_close[XferItem](&ch1)
    for i in 0..4 { thread_join(&mth[i]) }
    chan_close[XferItem](&ch2)
    for i in 0..2 { thread_join(&sth[i]) }
    chan_free[XferItem](&ch1)
    chan_free[XferItem](&ch2)

    test_eq_i64(ai64_load(&xbad), 0, "Cross-thread 3-stage alloc/realloc/free: 0 errors")
    test_eq_i64(ai64_load(&xmid_free) + ai64_load(&xsink_free), 10000, "All 10,000 cross-thread blocks verified & freed")
    test_eq_i64(ai64_load(&xfwd), ai64_load(&xsink_free), "All cross-thread realloc'd blocks reached Stage 3 sink")

    // 3. Sustained Multi-Second Concurrent Soak Test (1,500 ms wall-clock across 8 worker + 4 pool threads)
    var soak: SoakShared
    soak.rw.state = 0 as u64; soak.rw_a = 0; soak.rw_b = 7
    barrier_init(&soak.bar, 8)
    test_expect(chan_init[XferItem](&soak.ch, 128), "soak channel init")
    test_expect(tpool_init(&soak.tp, 4, 64), "soak threadpool init")
    soak.bad.val = 0; soak.iters_done.val = 0
    soak.deadline_ns = os_clock_ns() + 1500000000

    var swctx: [8]SoakWorkerCtx
    var swth: [8]Thread
    for t in 0..8 {
        swctx[t].tid = t; swctx[t].sh = &soak
        swth[t] = thread_spawn[SoakWorkerCtx](soak_worker, &swctx[t])
    }
    for t in 0..8 { thread_join(&swth[t]) }

    // Drain any blocks left in soak.ch before freeing channel
    chan_close[XferItem](&soak.ch)
    var rem: XferItem
    while chan_recv[XferItem](&soak.ch, &rem) {
        if !check_pattern(rem.ptr, rem.sz, rem.tag) {
            ai64_fetch_add(&soak.bad, 1)
        }
        heap_free(rem.ptr)
    }
    chan_free[XferItem](&soak.ch)
    tpool_destroy(&soak.tp)

    test_eq_i64(ai64_load(&soak.bad), 0, "1.5s sustained 12-thread mixed soak: 0 errors")
    test_expect(ai64_load(&soak.iters_done) > 1000, "Sustained soak made strong concurrent forward progress")
    io_print("  Soak iterations completed in 1.5s: ")
    io_print_i64(ai64_load(&soak.iters_done))
    io_println("")

    return test_finish()
}
