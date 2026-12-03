// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
//
// S2 — 16-Thread Soak & Needle-in-a-Haystack Fault Injection (Blindspots #1..#14)
// Usage: stress_mt_fault_inject <inject_id: 0..14> <iters_per_thread>
//   inject_id == 0: 100% clean concurrent soak (heap, realloc, Arena, Pool, Mutex, RWLock, FD) -> exit 0
//   inject_id == 1..14: after clean concurrent warmup across 16 threads, injects ONE subtle
//                       bug for blind spot #k -> MUST trap with exit 134!

import std.os
import std.mem
import std.sync
import std.io

@alloc extern "libc.so.6" fn malloc(n: i64) -> *u8
@free(0) extern "libc.so.6" fn free(p: *u8)
extern "libc.so.6" fn memcpy(dst: *u8, src: *u8, n: i64) -> *u8

fn parse_i64(s: *const u8) -> i64 {
    var i: i64 = 0
    var v: i64 = 0
    while s[i] >= (48 as u8) && s[i] <= (57 as u8) {
        v = v * 10 + ((s[i] as i64) - 48)
        i += 1
    }
    return v
}

struct SharedState {
    mtx: Mutex,
    rw: RWLock,
    bar1: Barrier,
    bar2: Barrier,
    total_ops: i64,
    rw_val: i64,
    race_target: i64,
    cuaf_buf: *i64,
    cuaf_go: i64,
    race_go: i64,
}

struct WorkerArg {
    tid: i64,
    iters: i64,
    inject: i64,
    sh: *SharedState,
}

struct Holder {
    p: *u8,
}

@inline(never) fn get_huge_base() -> i64 { return (1 << 61) + 1 }
@inline(never) fn make_escape(a: *u8, b: *u8) -> *u8 { return a + ((b as i64) - (a as i64)) }
@inline(never) fn noop_free(p: *u8) { let _ = p }

fn rec_leak_chain(p: *u8, d: i64) -> i64 {
    if d <= 0 { return p[0] as i64 }
    return rec_leak_chain(p, d - 1)
}

fn worker_fn(wa: *WorkerArg) {
    let tid = wa.tid
    let iters = wa.iters
    let inj = wa.inject
    let sh = wa.sh

    var arena: Arena
    arena_init(&arena, 8192)
    var pool: Pool[i64]
    pool_init[i64](&pool, 32)

    var rng: u64 = ((tid + 1) * 2654435761) as u64
    var local_ops: i64 = 0

    var i: i64 = 0
    while i < iters {
        rng = rng * (6364136223846793005 as u64) + (1442695040888963407 as u64)
        let sz = 16 + (((rng >> (16 as u64)) & (63 as u64)) as i64)
        let p = heap_alloc_zeroed(sz)
        if p != null {
            p[0] = (tid & 127) as u8
            p[sz - 1] = (i & 127) as u8
            if (i & 15) == 0 {
                let np = heap_realloc(p, sz + 32)
                if np != null {
                    np[sz + 31] = 7 as u8
                    heap_free(np)
                } else {
                    heap_free(p)
                }
            } else {
                heap_free(p)
            }
        }
        if (i & 31) == 0 {
            let ap = arena_push(&arena, 64, 8)
            if ap != null { ap[0] = 3 as u8 }
            if (i & 127) == 0 { arena_reset(&arena) }
        }
        if (i & 63) == 0 {
            let h = pool_insert[i64](&pool, i)
            let gp = pool_get[i64](&pool, h)
            if gp != null { gp[0] = gp[0] + 1 }
            let _ = pool_remove[i64](&pool, h)
        }
        if (i & 127) == 0 {
            mutex_lock(&sh.mtx)
            sh.total_ops += 1
            mutex_unlock(&sh.mtx)
            if (i & 511) == 0 {
                rwlock_wrlock(&sh.rw)
                sh.rw_val += 1
                rwlock_wrunlock(&sh.rw)
            } else {
                rwlock_rdlock(&sh.rw)
                let _ = sh.rw_val
                rwlock_rdunlock(&sh.rw)
            }
        }
        local_ops += 1
        i += 1
    }

    // Synchronize all 16 threads after clean warmup before needle-in-a-haystack injection!
    barrier_wait(&sh.bar1)

    if inj == 1 {
        // #1 Concurrent UAF: thread 0 frees shared buffer while thread 1 writes it (relaxed handshake!)
        if tid == 0 {
            heap_free(sh.cuaf_buf as *u8)
            atomic_store_ord(&sh.cuaf_go, 1, ORDER_RELAXED)
        } else if tid == 1 {
            while atomic_load_ord(&sh.cuaf_go, ORDER_RELAXED) == 0 { sync_pause() }
            sh.cuaf_buf[0] = 999
        }
    } else if inj == 2 {
        // #2 Data Race: thread 0 and thread 1 both write sh.race_target unsynchronized
        if tid == 0 {
            sh.race_target = 111
            atomic_store_ord(&sh.race_go, 1, ORDER_RELAXED)
        } else if tid == 1 {
            while atomic_load_ord(&sh.race_go, ORDER_RELAXED) == 0 { sync_pause() }
            sh.race_target = 222
        }
    } else if tid == 7 && inj >= 3 {
        if inj == 3 {
            // #3 Uninitialized memory read
            let u = heap_alloc(64)
            let v = u[17] as i64
            if v == 123456 { io_print("x") }
            heap_free(u)
        } else if inj == 4 {
            // #4 Dynamic OOB (far-jump past slab)
            let b = heap_alloc_zeroed(32)
            b[500] = 1 as u8
            heap_free(b)
        } else if inj == 5 {
            // #5 Allocation-size integer overflow
            let p = heap_alloc(get_huge_base() * 8)
            if p != null { heap_free(p) }
        } else if inj == 6 {
            // #6 Heap-field alias UAF
            let h = heap_alloc_zeroed(sizeof(Holder)) as *Holder
            let p = heap_alloc_zeroed(32)
            h.p = p
            heap_free(p)
            h.p[0] = 5 as u8
            heap_free(h as *u8)
        } else if inj == 7 {
            // #7 Ptr-int-ptr / cross-object spatial provenance escape
            let a = heap_alloc_zeroed(32)
            let b = heap_alloc_zeroed(32)
            let q = make_escape(a, b)
            q[0] = 9 as u8
            heap_free(a); heap_free(b)
        } else if inj == 8 {
            // #8 Indirect function call UAF
            let p = heap_alloc_zeroed(32)
            let f: fn(*u8) = heap_free
            f(p)
            p[0] = 3 as u8
        } else if inj == 9 {
            // #9 Use-after-realloc through alias (same-class 16 -> 24)
            let p = heap_alloc_zeroed(16)
            let q = p
            let np = heap_realloc(p, 24)
            q[0] = 8 as u8
            if np != null { heap_free(np) }
        } else if inj == 10 {
            // #10 Freeing interior pointer
            let p = heap_alloc_zeroed(64)
            heap_free(p + 8)
        } else if inj == 11 {
            // #11 Custom allocator domain mismatch
            let m = malloc(64)
            m[0] = 1 as u8
            heap_free(m)
        } else if inj == 12 {
            // #12 External FFI memcpy buffer overflow
            let dst = heap_alloc_zeroed(16)
            let src = heap_alloc_zeroed(64)
            let _ = memcpy(dst, src, 64)
            heap_free(dst); heap_free(src)
        } else if inj == 13 {
            // #13 Recursive ownership handoff leak (detected at exit)
            let p = heap_alloc_zeroed(32)
            p[0] = 1 as u8
            let _ = rec_leak_chain(p, 64)
        } else if inj == 14 {
            // #14 Non-memory resource leak (unclosed FD detected at exit)
            let fd = os_open("/dev/null", OS_O_RDONLY, 0)
            if fd < 0 { io_print("open fail\n") }
        }
    }

    barrier_wait(&sh.bar2)
    pool_destroy[i64](&pool)
    arena_destroy(&arena)
    let _ = local_ops
}

fn main(argc: i64, argv: **u8) -> i64 {
    var inj: i64 = 0
    var iters: i64 = 2000
    if argc >= 2 { inj = parse_i64(argv[1] as *const u8) }
    if argc >= 3 { iters = parse_i64(argv[2] as *const u8) }
    if iters < 10 { iters = 10 }

    var sh: SharedState
    barrier_init(&sh.bar1, 16)
    barrier_init(&sh.bar2, 16)
    sh.total_ops = 0
    sh.race_target = 0
    sh.cuaf_go = 0
    sh.race_go = 0
    sh.cuaf_buf = heap_alloc_zeroed(64) as *i64
    sh.cuaf_buf[0] = 42

    var args: [16]WorkerArg
    var ths: [16]Thread
    for t in 0..16 {
        args[t] = WorkerArg { tid: t, iters: iters, inject: inj, sh: &sh }
        ths[t] = thread_spawn[WorkerArg](worker_fn, &args[t])
    }
    for t in 0..16 {
        thread_join(&ths[t])
    }

    if inj != 1 && sh.cuaf_buf != null {
        heap_free(sh.cuaf_buf as *u8)
    }
    if sh.total_ops < 16 { return 1 }
    return 0
}
