// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// tests/test_mt_stress.fs — High-Contention Multithreading & Allocator Stress Suite
// Covers: SpinLock, Mutex, RWLock, CondVar (lost wakeups), Semaphore, Barrier,
//         Once, Channel[T], ThreadPool shutdown, parallel_for edge cases,
//         thread_detach, and 8-thread concurrent heap_alloc/realloc/free
//         (>=12,000 live allocations forcing dynamic mem_rt metadata growth).
// Runs cleanly across --memory=off/fast/strict/provenance on Linux & Win64/Wine!
// =============================================================================

import std.mem
import std.sync
import std.io
import std.testing

// --- 1. SpinLock & Mutex Contention ---
struct LockStressCtx {
    sl: *SpinLock,
    mtx: *Mutex,
    scnt: *i64,
    mcnt: *i64,
    iters: i64,
}
fn lock_stress_worker(c: *LockStressCtx) {
    var i: i64 = 0
    while i < c.iters {
        spin_lock(c.sl)
        c.scnt[0] += 1
        spin_unlock(c.sl)

        mutex_lock(c.mtx)
        c.mcnt[0] += 1
        mutex_unlock(c.mtx)
        i += 1
    }
}

// --- 2. RWLock (6 Readers + 2 Writers) ---
struct RwStress {
    rw: RWLock,
    a: i64,
    b: i64,
    c: i64,
    bad: AtomicI64,
    iters: i64,
}
fn rw_stress_writer(s: *RwStress) {
    var i: i64 = 0
    while i < s.iters {
        rwlock_wrlock(&s.rw)
        s.a += 1
        s.b = s.a * 5
        s.c = s.a * 7 + 1
        rwlock_wrunlock(&s.rw)
        i += 1
    }
}
fn rw_stress_reader(s: *RwStress) {
    var i: i64 = 0
    while i < s.iters * 3 {
        rwlock_rdlock(&s.rw)
        let la = s.a
        let lb = s.b
        let lc = s.c
        rwlock_rdunlock(&s.rw)
        if lb != la * 5 || lc != la * 7 + 1 {
            ai64_fetch_add(&s.bad, 1)
        }
        i += 1
    }
}

// --- 3. CondVar Lost-Wakeup Ping-Pong (10,000 rounds) ---
struct CvPingPong {
    mtx: Mutex,
    cv: CondVar,
    turn: i64,
    rounds: i64,
}
fn cv_pong(p: *CvPingPong) {
    var r: i64 = 0
    while r < p.rounds {
        mutex_lock(&p.mtx)
        while p.turn != 1 {
            cond_wait(&p.cv, &p.mtx)
        }
        p.turn = 0
        cond_notify_one(&p.cv)
        mutex_unlock(&p.mtx)
        r += 1
    }
}

// --- 4. Semaphore & Barrier ---
struct SemStressCtx { sem: *Semaphore, got: *AtomicI64, n: i64 }
fn sem_stress_worker(c: *SemStressCtx) {
    var i: i64 = 0
    while i < c.n {
        sem_wait(c.sem)
        ai64_fetch_add(c.got, 1)
        i += 1
    }
}

struct BarStressCtx {
    bar: *Barrier,
    leaders: *AtomicI64,
    phase_sum: *AtomicI64,
    gens: i64,
}
fn bar_stress_worker(c: *BarStressCtx) {
    var g: i64 = 0
    while g < c.gens {
        ai64_fetch_add(c.phase_sum, 1)
        if barrier_wait(c.bar) {
            ai64_fetch_add(c.leaders, 1)
        }
        g += 1
    }
}

// --- 5. Once ---
var g_st_once: Once
var g_st_once_runs: AtomicI64
var g_st_once_val: i64 = 0
fn st_once_fn() {
    ai64_fetch_add(&g_st_once_runs, 1)
    g_st_once_val = 0x55AA33CC
}
struct OnceStressCtx { bad: *AtomicI64 }
fn once_stress_worker(c: *OnceStressCtx) {
    once_run(&g_st_once, st_once_fn)
    if g_st_once_val != 0x55AA33CC {
        ai64_fetch_add(c.bad, 1)
    }
}

// --- 6. MPMC Channel[i64] ---
struct ChProd { ch: *Channel[i64], base: i64, count: i64 }
fn ch_prod_fn(p: *ChProd) {
    var i: i64 = 0
    while i < p.count {
        chan_send[i64](p.ch, p.base + i)
        i += 1
    }
}
struct ChCons { ch: *Channel[i64], sum: *AtomicI64, cnt: *AtomicI64 }
fn ch_cons_fn(c: *ChCons) {
    var v: i64 = 0
    while chan_recv[i64](c.ch, &v) {
        ai64_fetch_add(c.sum, v)
        ai64_fetch_add(c.cnt, 1)
    }
}

// --- 7. ThreadPool & parallel_for ---
struct TpArg { acc: *AtomicI64 }
fn tp_inc(raw: *void) {
    let a = raw as *TpArg
    ai64_fetch_add(a.acc, 1)
}
struct PfArg { arr: *i64, calls: *AtomicI64 }
fn pf_fill(s: i64, e: i64, raw: *void) {
    let a = raw as *PfArg
    ai64_fetch_add(a.calls, 1)
    var i = s
    while i < e {
        a.arr[i] = i * 7 - 3
        i += 1
    }
}

// --- 8. 8-Thread Concurrent Allocator + Realloc + Large mmap + Dynamic mem_rt Growth ---
struct AllocStressCtx {
    tid: i64,
    iters: i64,
    batch: i64,
    bad: *AtomicI64,
}
fn alloc_stress_worker(c: *AllocStressCtx) {
    let ptrs = heap_alloc(c.batch * sizeof(*u8)) as **u8
    let szs = heap_alloc(c.batch * sizeof(i64)) as *i64
    var it: i64 = 0
    while it < c.iters {
        var i: i64 = 0
        while i < c.batch {
            var sz = ((i * 41 + c.tid * 23 + it * 17) % 512) + 16
            if (i & 255) == 127 { sz = 49152 }
            let p = heap_alloc(sz)
            if p == null {
                ai64_fetch_add(c.bad, 1)
            } else {
                let tag = ((c.tid * 29 + i + it) & 255) as u8
                p[0] = tag
                p[sz - 1] = (tag ^ (0xA5 as u8)) as u8
            }
            ptrs[i] = p
            szs[i] = sz
            i += 1
        }
        i = 0
        while i < c.batch {
            if (i & 15) == 0 && ptrs[i] != null {
                let osz = szs[i]
                let nsz = osz + 80
                let tag = ((c.tid * 29 + i + it) & 255) as u8
                let np = heap_realloc(ptrs[i], nsz)
                if np == null || np[0] != tag || np[osz - 1] != ((tag ^ (0xA5 as u8)) as u8) {
                    ai64_fetch_add(c.bad, 1)
                }
                if np != null {
                    np[nsz - 1] = (tag ^ (0xA5 as u8)) as u8
                    ptrs[i] = np
                    szs[i] = nsz
                }
            }
            i += 1
        }
        i = 0
        while i < c.batch {
            let p = ptrs[i]
            let sz = szs[i]
            if p != null {
                let tag = ((c.tid * 29 + i + it) & 255) as u8
                if p[0] != tag || p[sz - 1] != ((tag ^ (0xA5 as u8)) as u8) {
                    ai64_fetch_add(c.bad, 1)
                }
                heap_free(p)
            }
            i += 1
        }
        it += 1
    }
    heap_free(ptrs as *u8)
    heap_free(szs as *u8)
}

fn main() -> i64 {
    io_println("=== FicshScript Multithreading High-Contention Stress Suite ===")

    test_expect(cpu_count() >= 1, "cpu_count() >= 1")
    test_expect(thread_id() != 0, "thread_id() != 0")

    // 1. SpinLock + Mutex (8 threads x 15,000 = 120,000)
    var sl: SpinLock; sl.state = 0 as u32
    var mtx: Mutex; mtx.state = 0 as u64
    var scnt: i64 = 0
    var mcnt: i64 = 0
    var lctx = LockStressCtx { sl: &sl, mtx: &mtx, scnt: &scnt, mcnt: &mcnt, iters: 15000 }
    var lt: [8]Thread
    for i in 0..8 { lt[i] = thread_spawn[LockStressCtx](lock_stress_worker, &lctx) }
    test_expect(mem_is_mt(), "mem_is_mt() true after thread creation")
    for i in 0..8 { test_expect(thread_join(&lt[i]), "lock stress join") }
    test_eq_i64(scnt, 120000, "SpinLock 8x15000 == 120000")
    test_eq_i64(mcnt, 120000, "Mutex 8x15000 == 120000")

    // 2. RWLock (2 writers x 5000 + 6 readers x 15000)
    var rws: RwStress
    rws.rw.state = 0 as u64; rws.a = 0; rws.b = 0; rws.c = 1; rws.bad.val = 0; rws.iters = 5000
    var rw_w: [2]Thread
    var rw_r: [6]Thread
    for i in 0..2 { rw_w[i] = thread_spawn[RwStress](rw_stress_writer, &rws) }
    for i in 0..6 { rw_r[i] = thread_spawn[RwStress](rw_stress_reader, &rws) }
    for i in 0..2 { thread_join(&rw_w[i]) }
    for i in 0..6 { thread_join(&rw_r[i]) }
    test_eq_i64(rws.a, 10000, "RWLock 2x5000 writes")
    test_eq_i64(ai64_load(&rws.bad), 0, "RWLock 6 readers observed 0 torn invariants")

    // 3. CondVar lost-wakeup stress (10,000 ping-pong rounds)
    var pp: CvPingPong
    pp.mtx.state = 0 as u64; pp.cv.state = 0 as u64; pp.turn = 0; pp.rounds = 10000
    var ppt = thread_spawn[CvPingPong](cv_pong, &pp)
    var r: i64 = 0
    while r < pp.rounds {
        mutex_lock(&pp.mtx)
        while pp.turn != 0 { cond_wait(&pp.cv, &pp.mtx) }
        pp.turn = 1
        cond_notify_one(&pp.cv)
        mutex_unlock(&pp.mtx)
        r += 1
    }
    thread_join(&ppt)
    test_eq_i64(r, 10000, "CondVar 10,000 ping-pong rounds: 0 lost wakeups")

    // 4. Semaphore (8 threads x 250 = 2000)
    var sem: Semaphore; sem_init(&sem, 0)
    var sgot: AtomicI64; sgot.val = 0
    var semc = SemStressCtx { sem: &sem, got: &sgot, n: 250 }
    var semt: [8]Thread
    for i in 0..8 { semt[i] = thread_spawn[SemStressCtx](sem_stress_worker, &semc) }
    for k in 0..1000 { sem_post(&sem) }
    sem_post_n(&sem, 1000)
    for i in 0..8 { thread_join(&semt[i]) }
    test_eq_i64(ai64_load(&sgot), 2000, "Semaphore 8x250 == 2000")

    // 5. Barrier (8 threads x 300 reusable generations = 300 leaders)
    var bar: Barrier; barrier_init(&bar, 8)
    var lead: AtomicI64; lead.val = 0
    var psum: AtomicI64; psum.val = 0
    var barc = BarStressCtx { bar: &bar, leaders: &lead, phase_sum: &psum, gens: 300 }
    var bart: [8]Thread
    for i in 0..8 { bart[i] = thread_spawn[BarStressCtx](bar_stress_worker, &barc) }
    for i in 0..8 { thread_join(&bart[i]) }
    test_eq_i64(ai64_load(&lead), 300, "Barrier 8T x 300 gens == 300 exact leaders")
    test_eq_i64(ai64_load(&psum), 2400, "Barrier 8T x 300 arrivals == 2400")

    // 6. Once (8 racing threads)
    var obad: AtomicI64; obad.val = 0
    var octx = OnceStressCtx { bad: &obad }
    var ot: [8]Thread
    for i in 0..8 { ot[i] = thread_spawn[OnceStressCtx](once_stress_worker, &octx) }
    for i in 0..8 { thread_join(&ot[i]) }
    test_eq_i64(ai64_load(&g_st_once_runs), 1, "Once ran exactly once across 8 racing threads")
    test_eq_i64(ai64_load(&obad), 0, "Once published state visible to all 8 threads")

    // 7. MPMC Channel[i64] (4 producers x 10,000 = 40,000 items, 4 consumers, cap=32)
    var ch: Channel[i64]
    test_expect(chan_init[i64](&ch, 32), "chan_init(32)")
    var csum: AtomicI64; csum.val = 0
    var ccnt: AtomicI64; ccnt.val = 0
    var cctx = ChCons { ch: &ch, sum: &csum, cnt: &ccnt }
    var pctx: [4]ChProd
    var pth: [4]Thread
    var cth: [4]Thread
    for i in 0..4 { cth[i] = thread_spawn[ChCons](ch_cons_fn, &cctx) }
    for i in 0..4 {
        pctx[i].ch = &ch; pctx[i].base = i * 10000 + 1; pctx[i].count = 10000
        pth[i] = thread_spawn[ChProd](ch_prod_fn, &pctx[i])
    }
    for i in 0..4 { thread_join(&pth[i]) }
    chan_close[i64](&ch)
    for i in 0..4 { thread_join(&cth[i]) }
    chan_free[i64](&ch)
    // Sum 1..40000 = 40000 * 40001 / 2 = 800020000
    test_eq_i64(ai64_load(&ccnt), 40000, "MPMC Channel received all 40,000 items")
    test_eq_i64(ai64_load(&csum), 800020000, "MPMC Channel exact sum 800020000")

    // 8. ThreadPool + parallel_for edge cases & shutdown drain
    var tp: ThreadPool
    test_expect(tpool_init(&tp, 6, 64), "tpool_init(6, 64)")
    var tp_acc: AtomicI64; tp_acc.val = 0
    var tp_arg = TpArg { acc: &tp_acc }
    for k in 0..3000 { tpool_submit(&tp, tp_inc, (&tp_arg) as *void) }
    tpool_wait_idle(&tp)
    test_eq_i64(ai64_load(&tp_acc), 3000, "ThreadPool 3000 tasks via wait_idle")

    let N: i64 = 100000
    let arr = heap_alloc(N * sizeof(i64)) as *i64
    var pf_calls: AtomicI64; pf_calls.val = 0
    var pfa = PfArg { arr: arr, calls: &pf_calls }
    parallel_for(&tp, 0, 16, pf_fill, (&pfa) as *void)
    test_eq_i64(ai64_load(&pf_calls), 0, "parallel_for count=0 -> 0 calls")
    parallel_for(&tp, 1, 16, pf_fill, (&pfa) as *void)
    test_eq_i64(arr[0], -3, "parallel_for count=1")
    parallel_for(null as *ThreadPool, 9, 4, pf_fill, (&pfa) as *void)
    test_eq_i64(arr[8], 53, "parallel_for null pool fallback")
    parallel_for(&tp, N, 313, pf_fill, (&pfa) as *void)
    var pf_ok: bool = true
    for i in 0..N { if arr[i] != i * 7 - 3 { pf_ok = false } }
    test_expect(pf_ok, "parallel_for 100k items prime chunk=313 exact")
    heap_free(arr as *u8)

    for k in 0..500 { tpool_submit(&tp, tp_inc, (&tp_arg) as *void) }
    tpool_destroy(&tp)
    test_eq_i64(ai64_load(&tp_acc), 3500, "tpool_destroy drained 500 pending tasks")
    test_expect(!tpool_submit(&tp, tp_inc, (&tp_arg) as *void), "tpool_submit after destroy fails")

    // 9. 8-Thread Concurrent Allocator + Realloc + Dynamic Verifier Table Growth (>12,000 live)
    var abad: AtomicI64; abad.val = 0
    var actxs: [8]AllocStressCtx
    var ath: [8]Thread
    for t in 0..8 {
        actxs[t].tid = t; actxs[t].iters = 2; actxs[t].batch = 1500; actxs[t].bad = &abad
        ath[t] = thread_spawn[AllocStressCtx](alloc_stress_worker, &actxs[t])
    }
    for t in 0..8 { thread_join(&ath[t]) }
    test_eq_i64(ai64_load(&abad), 0, "8-thread concurrent alloc/realloc/free (12k live): 0 errors")

    return test_finish()
}
