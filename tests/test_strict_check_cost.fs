// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// tests/test_strict_check_cost.fs - --memory=strict runtime check cost and check-elision regression test
//
// Up to 26.1.2.2 a strict check on memory the runtime does not track (a thread's stack, typically) cost a
// registry lock plus a scan of every allocation record as soon as that memory lay between two heap
// mappings, which is where thread stacks live. Field arithmetic on small stack arrays ran about 200x slower
// than in --memory=fast. Three things fixed it, and this file guards each of them:
//   - the runtime answers "untracked page" from a lock-free page filter (part 1 is the timing guard: the
//     suite runs it under a timeout that the old runtime misses by a wide margin);
//   - the optimizer drops in-loop checks that a range check hoisted into the loop preheader already proves
//     (cc_gf_car, cc_chain_ok, cc_sym_ok), and hoists the range check of an inner loop out of the outer one
//     (cc_gf_mul);
//   - the hoister accepts any index that is affine in the loop counter (cc_xor_off, cc_lag_sum).
// tests/run_all.sh (step 7c) also checks with --dump-ir that those functions keep no per-access mem_check
// at -O2 --memory=strict, and that their off-by-one twins below keep theirs.
//
// Run without arguments it must exit 0: parts 2 to 4 are exact-fit accesses and allocation churn that must
// not trap. `quick` runs the same with a short part 1, for the configurations where only the absence of a
// false trap is being tested (-O0, provenance, full). Run with one of the case names in trap_case() it must
// trap (exit 134): each case is an access that the elision logic has to leave checked, or an allocation
// history that the page filter has to keep tracked. A case that returns instead prints "not detected" and
// exits 9.
//
// Build with --no-mem-audit: the trap cases are bugs the static auditor reports at compile time.

import std.io
import std.mem
import std.sync

struct Gf {
    v: [16]i64,
}

// ---------------------------------------------------------------------------------------------------
// Field arithmetic on fixed-size limbs (the shape of an Ed25519 / X25519 field multiplication)
// ---------------------------------------------------------------------------------------------------

@inline(never)
fn cc_gf_car(o: *Gf) {
    for i in 0..16 {
        o.v[i] = o.v[i] + 65536
        let c = o.v[i] >> 16
        if i < 15 {
            o.v[i + 1] = o.v[i + 1] + (c - 1)
        } else {
            o.v[0] = o.v[0] + (c - 1) * 38
        }
        o.v[i] = o.v[i] - (c << 16)
    }
}

@inline(never)
fn cc_gf_mul(o: *Gf, a: *const Gf, b: *const Gf) {
    var t: [31]i64
    for i in 0..31 { t[i] = 0 }
    for i in 0..16 {
        let ai = a.v[i]
        for j in 0..16 {
            t[i + j] = t[i + j] + ai * b.v[j]
        }
    }
    for i in 0..15 {
        t[i] = t[i] + 38 * t[i + 16]
    }
    for i in 0..16 { o.v[i] = t[i] }
    cc_gf_car(o)
    cc_gf_car(o)
}

@inline(never)
fn cc_gf_work(rounds: i64) -> i64 {
    var a: Gf
    var b: Gf
    var c: Gf
    for i in 0..16 { a.v[i] = i + 1; b.v[i] = 2 * i + 3; c.v[i] = 0 }
    for k in 0..rounds {
        cc_gf_mul(&c, &a, &b)
        cc_gf_mul(&a, &c, &b)
    }
    var s: i64 = 0
    for i in 0..16 { s = s * 31 + a.v[i] + c.v[i] }
    return s
}

// ---------------------------------------------------------------------------------------------------
// Loops whose index is affine in the counter, with an invariant offset
// ---------------------------------------------------------------------------------------------------

@inline(never)
fn cc_xor_off(dst: *u8, src: *const u8, ks: *const u8, off: i64, n: i64) {
    for i in 0..n {
        dst[off + i] = src[off + i] ^ ks[i]
    }
}

@inline(never)
fn cc_lag_sum(a: *const i64, b: *const i64, start: i64, n: i64, lag: i64) -> i64 {
    var s: i64 = 0
    for i in 0..n {
        s += a[start + i - lag] - b[start + i]
    }
    return s
}

// ---------------------------------------------------------------------------------------------------
// Accesses after the hoisted first access: covered ones (ok) and ones that reach outside (must trap)
// ---------------------------------------------------------------------------------------------------

// Everything stays inside p[0..16): i + 1 only under i < 15, i - 1 only under i > 0.
@inline(never)
fn cc_chain_ok(p: *i64) -> i64 {
    var s: i64 = 0
    for i in 0..16 {
        p[i] = p[i] + 1
        if i < 15 { p[i + 1] = p[i + 1] + (p[i] >> 4) }
        if i > 0 { s += p[i - 1] }
        s += p[i]
    }
    return s
}

// i + 2 under i < 15 reads p[16] when i == 14.
@inline(never)
fn cc_chain_plus2(p: *i64) -> i64 {
    var s: i64 = 0
    for i in 0..16 {
        p[i] = p[i] + 1
        if i < 15 { s += p[i + 2] }
    }
    return s
}

// The else arm runs with i == 15 and reads p[16].
@inline(never)
fn cc_chain_else(p: *i64) -> i64 {
    var s: i64 = 0
    for i in 0..16 {
        p[i] = p[i] + 1
        if i < 15 { s += p[i] } else { s += p[i + 1] }
    }
    return s
}

// i - 2 under i > 0 reads p[-1] when i == 1.
@inline(never)
fn cc_chain_minus2(p: *i64) -> i64 {
    var s: i64 = 0
    for i in 0..16 {
        p[i] = p[i] + 1
        if i > 0 { s += p[i - 2] }
    }
    return s
}

// Runtime bound: the read after the store is covered by the hoisted [p, p + 8n) range.
@inline(never)
fn cc_sym_ok(p: *i64, n: i64) -> i64 {
    var s: i64 = 0
    for i in 0..n {
        p[i] = p[i] + 1
        s += p[i]
    }
    return s
}

// Runtime bound: p[i + 1] reads p[n] on the last iteration.
@inline(never)
fn cc_sym_plus1(p: *i64, n: i64) -> i64 {
    var s: i64 = 0
    for i in 0..n {
        p[i] = p[i] + 1
        s += p[i + 1]
    }
    return s
}

// ---------------------------------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------------------------------

@inline(never)
fn cc_fill_u8(p: *u8, n: i64, seed: i64) {
    for i in 0..n { p[i] = ((i * 7 + seed) & 255) as u8 }
}

@inline(never)
fn cc_fill_i64(p: *i64, n: i64, seed: i64) {
    for i in 0..n { p[i] = i * 3 + seed }
}

@inline(never)
fn cc_release(p: *u8) {
    heap_free(p)
}

@inline(never)
fn cc_peek(p: *const u8, i: i64) -> i64 {
    return p[i] as i64
}

@inline(never)
fn cc_poke_run(p: *u8, n: i64) {
    for i in 0..n { p[i] = 1 as u8 }
}

// Writes p[from .. from + n) through the block's own base pointer
@inline(never)
fn cc_poke_from(p: *u8, from: i64, n: i64) {
    for i in 0..n { p[from + i] = 1 as u8 }
}

const CC_KEEP = 3000

// Live records that the old runtime had to scan on every check of untracked memory, and that put the
// spawned threads' stacks between two heap mappings.
var g_cc_keep: [3000]*u8

fn cc_keep_alloc() {
    for i in 0..CC_KEEP {
        g_cc_keep[i] = heap_alloc(40000 + (i & 63) * 512)
        g_cc_keep[i][0] = 1 as u8
    }
}

fn cc_keep_free() {
    for i in 0..CC_KEEP { heap_free(g_cc_keep[i]) }
}

// ---------------------------------------------------------------------------------------------------
// Part 1: field arithmetic on a thread stack that lies inside the heap address span
// ---------------------------------------------------------------------------------------------------

struct StackJob {
    rounds: i64,
    out: i64,
    low_blk: *u8,
    heap_case: i64,
}

fn stack_job_main(j: *StackJob) {
    // Allocated after this thread's stack was mapped: with the main thread's earlier blocks above the
    // stack, the stack now sits inside [min tracked address, max tracked address).
    j.low_blk = heap_alloc(300000)
    j.low_blk[0] = 1 as u8
    if j.heap_case == 1 {
        let blk = heap_alloc(128) as *i64
        cc_fill_i64(blk, 16, 5)
        j.out = cc_chain_plus2(blk)
        return
    }
    j.out = cc_gf_work(j.rounds)
}

fn part1_thread_stack(rounds: i64) -> i64 {
    let want = cc_gf_work(rounds)
    var jobs: [4]StackJob
    var th: [4]Thread
    for i in 0..4 {
        jobs[i].rounds = rounds
        jobs[i].out = 0
        jobs[i].low_blk = null
        jobs[i].heap_case = 0
    }
    for i in 0..4 { th[i] = thread_spawn[StackJob](stack_job_main, &jobs[i]) }
    var ok: i64 = 0
    for i in 0..4 {
        thread_join(&th[i])
        if jobs[i].out != want { ok = -1 }
        if jobs[i].low_blk != null { heap_free(jobs[i].low_blk) }
    }
    return ok
}

// ---------------------------------------------------------------------------------------------------
// Part 2: exact-fit accesses must not trap (no false positive from a hoisted or elided check)
// ---------------------------------------------------------------------------------------------------

fn part2_exact_fit() -> i64 {
    let blk = heap_alloc(128) as *i64
    cc_fill_i64(blk, 16, 1)
    var s = cc_chain_ok(blk)
    s += cc_sym_ok(blk, 16)

    let n: i64 = 4096
    let off: i64 = 96
    let dst = heap_alloc(off + n)
    let src = heap_alloc(off + n)
    let ks = heap_alloc(n)
    cc_fill_u8(dst, off + n, 1)
    cc_fill_u8(src, off + n, 2)
    cc_fill_u8(ks, n, 3)
    cc_xor_off(dst, src, ks, off, n)                // last byte written is dst[off + n - 1]
    s += cc_peek(dst, off + n - 1)

    let la = heap_alloc(20 * 8) as *i64
    let lb = heap_alloc(20 * 8) as *i64
    cc_fill_i64(la, 20, 7)
    cc_fill_i64(lb, 20, 9)
    s += cc_lag_sum(la, lb, 4, 16, 4)               // a[0 .. 16), b[4 .. 20)
    s += cc_lag_sum(la, lb, 4, 16, 0)               // a[4 .. 20), b[4 .. 20)

    var g: Gf
    var h: Gf
    for i in 0..16 { g.v[i] = i; h.v[i] = 16 - i }
    let hg = heap_alloc(128) as *Gf
    cc_gf_mul(hg, &g, &h)                           // heap output, stack inputs
    s += hg.v[3]

    heap_free(blk as *u8); heap_free(dst); heap_free(src); heap_free(ks)
    heap_free(la as *u8); heap_free(lb as *u8); heap_free(hg as *u8)
    if s == 0 { return -1 }
    return 0
}

// ---------------------------------------------------------------------------------------------------
// Part 3: allocation churn (large blocks come and go, grow and move) with exact-fit accesses in between
// ---------------------------------------------------------------------------------------------------

fn part3_churn() -> i64 {
    var s: i64 = 0
    var keep_small: [32]*u8
    for i in 0..32 {
        keep_small[i] = heap_alloc(48 + i)
        cc_fill_u8(keep_small[i], 48 + i, i)
    }
    for r in 0..200 {
        let sz = 33000 + ((r * 7919) & 0x3FFFF)
        var p = heap_alloc(sz)
        cc_poke_run(p, sz)                           // exactly [p, p + sz)
        if (r & 3) == 0 {
            let nsz = sz * 2 + 4096
            p = heap_realloc(p, nsz)
            s += cc_peek(p, sz - 1)                  // content survived the move
            cc_poke_from(p, sz, nsz - sz)            // the new tail, exactly to the end
        }
        let q = heap_alloc(40000)
        cc_poke_run(q, 40000)
        s += cc_peek(keep_small[r & 31], 47)
        heap_free(p)
        heap_free(q)
    }
    for i in 0..32 {
        s += cc_peek(keep_small[i], 48 + i - 1)
        heap_free(keep_small[i])
    }
    if s == 0 { return -1 }
    return 0
}

// ---------------------------------------------------------------------------------------------------
// Part 4: heap buffers used from worker threads
// ---------------------------------------------------------------------------------------------------

struct HeapJob {
    out: i64,
}

fn heap_job_main(j: *HeapJob) {
    let n: i64 = 8192
    let dst = heap_alloc(64 + n)
    let src = heap_alloc(64 + n)
    let ks = heap_alloc(n)
    cc_fill_u8(dst, 64 + n, 4)
    cc_fill_u8(src, 64 + n, 5)
    cc_fill_u8(ks, n, 6)
    var s: i64 = 0
    for r in 0..50 {
        cc_xor_off(dst, src, ks, 64, n)
        s += cc_peek(dst, 64 + (r * 37) % n)
    }
    let big = heap_alloc(70000) as *i64
    cc_fill_i64(big, 8750, 2)
    s += cc_sym_ok(big, 8750)
    heap_free(big as *u8)
    heap_free(dst); heap_free(src); heap_free(ks)
    j.out = s
}

fn part4_thread_heap() -> i64 {
    var jobs: [4]HeapJob
    var th: [4]Thread
    for i in 0..4 { jobs[i].out = 0 }
    for i in 0..4 { th[i] = thread_spawn[HeapJob](heap_job_main, &jobs[i]) }
    var ok: i64 = 0
    for i in 0..4 {
        thread_join(&th[i])
        if jobs[i].out == 0 || jobs[i].out != jobs[0].out { ok = -1 }
    }
    return ok
}

// ---------------------------------------------------------------------------------------------------
// Cases that must trap
// ---------------------------------------------------------------------------------------------------

fn trap_case(name: *u8) -> i64 {
    if str_equal(name, "affine-overflow") {
        let n: i64 = 1000
        let dst = heap_alloc(32 + n)
        let src = heap_alloc(32 + n)
        let ks = heap_alloc(n + 8)
        cc_fill_u8(dst, 32 + n, 1); cc_fill_u8(src, 32 + n, 2); cc_fill_u8(ks, n + 8, 3)
        cc_xor_off(dst, src, ks, 32, n + 1)          // one byte past both blocks
        return 9
    }
    if str_equal(name, "affine-underflow") {
        let la = heap_alloc(20 * 8) as *i64
        let lb = heap_alloc(20 * 8) as *i64
        cc_fill_i64(la, 20, 7); cc_fill_i64(lb, 20, 9)
        cc_lag_sum(la, lb, 4, 16, 5)                 // a[-1] on the first iteration
        return 9
    }
    if str_equal(name, "guard-plus2") {
        let blk = heap_alloc(128) as *i64
        cc_fill_i64(blk, 16, 1)
        cc_chain_plus2(blk)
        return 9
    }
    if str_equal(name, "guard-else") {
        let blk = heap_alloc(128) as *i64
        cc_fill_i64(blk, 16, 1)
        cc_chain_else(blk)
        return 9
    }
    if str_equal(name, "guard-minus2") {
        let blk = heap_alloc(128) as *i64
        cc_fill_i64(blk, 16, 1)
        cc_chain_minus2(blk)
        return 9
    }
    if str_equal(name, "sym-plus1") {
        let blk = heap_alloc(24 * 8) as *i64
        cc_fill_i64(blk, 24, 1)
        cc_sym_plus1(blk, 24)
        return 9
    }
    if str_equal(name, "short-object") {
        // A Gf-sized loop over a block half that size: the hoisted [o, o + 128) range must trap.
        let blk = heap_alloc(64)
        cc_fill_u8(blk, 64, 1)
        cc_gf_car(blk as *Gf)
        return 9
    }
    if str_equal(name, "freed-object") {
        let blk = heap_alloc(128)
        cc_fill_u8(blk, 128, 1)
        cc_release(blk)
        cc_gf_car(blk as *Gf)
        return 9
    }
    if str_equal(name, "churn-overflow") {
        // Large blocks freed and reallocated (their pages leave and re-enter the tracked set), then a
        // one-byte overflow of the latest one.
        for r in 0..40 {
            let p = heap_alloc(100000 + r * 4096)
            cc_poke_run(p, 100000 + r * 4096)
            cc_release(p)
        }
        let q = heap_alloc(50000)
        cc_poke_run(q, 50001)
        return 9
    }
    if str_equal(name, "churn-uaf") {
        // A small block freed before the churn is still quarantined, and still tracked, after it.
        let small = heap_alloc(64)
        cc_fill_u8(small, 64, 1)
        cc_release(small)
        for r in 0..40 {
            let p = heap_alloc(100000 + r * 4096)
            cc_poke_run(p, 100000 + r * 4096)
            cc_release(p)
        }
        cc_peek(small, 8)
        return 9
    }
    if str_equal(name, "realloc-overflow") {
        var p = heap_alloc(40000)
        cc_poke_run(p, 40000)
        p = heap_realloc(p, 200000)
        cc_poke_run(p, 200001)
        return 9
    }
    if str_equal(name, "thread-overflow") {
        var j: StackJob
        j.rounds = 0; j.out = 0; j.low_blk = null; j.heap_case = 1
        var t = thread_spawn[StackJob](stack_job_main, &j)
        thread_join(&t)
        return 9
    }
    io_eprintln("unknown case")
    return 2
}

fn main(argc: i64, argv: **u8) -> i64 {
    cc_keep_alloc()
    var rounds: i64 = 20000
    if argc > 1 {
        if str_equal(argv[1], "quick") {
            rounds = 200
        } else {
            let rc = trap_case(argv[1])
            if rc == 9 { io_eprint(argv[1]); io_eprintln(": not detected") }
            return rc
        }
    }
    if part1_thread_stack(rounds) < 0 { io_eprintln("part 1 failed"); return 1 }
    if part2_exact_fit() < 0 { io_eprintln("part 2 failed"); return 2 }
    if part3_churn() < 0 { io_eprintln("part 3 failed"); return 3 }
    if part4_thread_heap() < 0 { io_eprintln("part 4 failed"); return 4 }
    cc_keep_free()
    io_println("ok: strict check cost (thread stack, exact fit, churn, thread heap)")
    return 0
}
