// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// tests/test_strict_stack_registry.fs - --memory=strict stack-object registry regression test
//
// Strict mode registers address-taken local arrays in a runtime registry and checks ranged writes
// (mem_set_bytes, Memcpy, ...) against it. Every entry must disappear when its frame returns: a stale
// entry makes a later, larger, unregistered object at the same address trap as a false
// "buffer overflow". Run without arguments it must exit 0. It covers:
//   1. frames that straddle a 1 MiB registry-bucket boundary (26.1.2.1 leaked one entry per straddle);
//   2. more than 32 registered arrays inside one 1 MiB window (bucket capacity);
//   3. eight threads registering and popping concurrently (stress);
//   4. two threads whose stacks share a bucket, interleaved so one pops while the other's array is live.
// After the parts that sweep the stack, "scrub" writes checked chunks across the dead stack through an
// unregistered struct: any leftover registry entry there makes it trap.
// Run with the argument "cross-thread-overflow" it must instead trap ("stack buffer overflow", exit 134):
// part 4's second thread overflows its live array after the first thread's pop.
// Run by tests/run_all.sh (step 7b) under --memory=strict, provenance and full at -O0 and -O2.

import std.io
import std.mem
import std.sync

@inline(never)
fn sink(p: *u8) -> i64 {
    if p == null { return 0 }
    return p[0] as i64
}

// ---------------------------------------------------------------------------------------------------
// Part 1: 1 MiB bucket-boundary straddles (main thread, 64 KiB steps)
// ---------------------------------------------------------------------------------------------------

// A small array above an 80 KiB one: the frame (and the gap between its arrays and its epilogue) is
// wider than one descend64 step, so sweeping the depth moves a 1 MiB boundary through it every 16 steps.
@inline(never)
fn victim80() -> i64 {
    var a: [16]u8
    var pad: [81920]u8
    a[0] = 1 as u8
    pad[0] = 2 as u8
    return sink(&a[0]) + sink(&pad[0])
}

@inline(never)
fn descend64(depth: i64) -> i64 {
    var spacer: [65536]u8
    spacer[0] = depth as u8
    if depth <= 0 { return victim80() + sink(&spacer[0]) }
    return descend64(depth - 1) + sink(&spacer[0])
}

// Unregistered (a struct, not an array) and larger than the deepest sweep, so it covers every dead frame.
struct Shadow3M {
    b: [3145728]u8,
}

struct Shadow640K {
    b: [655360]u8,
}

@inline(never)
fn scrub(base: *u8, n: i64, stride: i64, width: i64) -> i64 {
    var off: i64 = 0
    var cnt: i64 = 0
    while off + width <= n {
        mem_set_bytes(base + off, 0 as u8, width)
        off += stride
        cnt += 1
    }
    // A registry that files an entry only under the 1 MiB bucket of its first byte cannot see a stale entry
    // that straddles a boundary from pointers above that boundary. Start one long write 8 bytes below every
    // boundary in the region too: that start lies inside any entry crossing the boundary.
    let mib: i64 = 1048576
    let base_i = base as i64
    var bnd = (base_i + mib) & (-mib)
    while bnd < base_i + n {
        let p_off = bnd - 8 - base_i
        if p_off >= 0 {
            var w: i64 = 131072
            if p_off + w > n { w = n - p_off }
            mem_set_bytes(base + p_off, 0 as u8, w)
            cnt += 1
        }
        bnd += mib
    }
    return cnt
}

@inline(never)
fn scrub_dead_stack_3m() -> i64 {
    var s: Shadow3M
    return scrub(&s.b[0], sizeof(Shadow3M), 8, 24)
}

fn part1_straddle() -> i64 {
    var t: i64 = 0
    for d in 0..40 {
        t += descend64(d)
        t += scrub_dead_stack_3m()
    }
    return t
}

// ---------------------------------------------------------------------------------------------------
// Part 2: more than 32 registered arrays in one 1 MiB window
// ---------------------------------------------------------------------------------------------------

@inline(never)
fn nest(depth: i64) -> i64 {
    var cell: [64]u8
    cell[0] = depth as u8
    if depth <= 0 { return sink(&cell[0]) }
    return nest(depth - 1) + sink(&cell[0])
}

@inline(never)
fn fill(p: *u8, n: i64) {
    mem_set_bytes(p, 7 as u8, n)
}

fn part2_capacity() -> i64 {
    var keep: [256]u8
    var t = sink(&keep[0])
    for d in 30..70 {
        t += nest(d)
        // In-bounds writes to a still-registered outer array must never trap.
        fill(&keep[0], 256)
        t += scrub_dead_stack_3m()
    }
    if keep[255] != (7 as u8) { return -1 }
    return t
}

// ---------------------------------------------------------------------------------------------------
// Part 3: eight threads (16 KiB steps, < 1 MiB of stack per thread)
// ---------------------------------------------------------------------------------------------------

@inline(never)
fn victim20() -> i64 {
    var a: [64]u8
    var pad: [20480]u8
    a[0] = 1 as u8
    pad[0] = 2 as u8
    return sink(&a[0]) + sink(&pad[0])
}

@inline(never)
fn descend16(depth: i64) -> i64 {
    var spacer: [16384]u8
    spacer[0] = depth as u8
    if depth <= 0 { return victim20() + sink(&spacer[0]) }
    return descend16(depth - 1) + sink(&spacer[0])
}

@inline(never)
fn scrub_dead_stack_640k() -> i64 {
    var s: Shadow640K
    // Coarser stride keeps the shared-lock traffic of eight threads small; every entry here is >= 64 bytes.
    return scrub(&s.b[0], sizeof(Shadow640K), 64, 72)
}

struct MtCtx {
    rounds: i64,
    sum: i64,
}

fn mt_worker(c: *MtCtx) {
    var keep: [128]u8
    var t = sink(&keep[0])
    for r in 0..c.rounds {
        for d in 0..32 {
            t += descend16(d)
            fill(&keep[0], 128)
        }
        t += nest(40)
        t += scrub_dead_stack_640k()
    }
    c.sum = t
}

fn part3_threads() -> i64 {
    var ctx: [8]MtCtx
    var th: [8]Thread
    for i in 0..8 {
        ctx[i].rounds = 3
        ctx[i].sum = 0
    }
    for i in 0..8 { th[i] = thread_spawn[MtCtx](mt_worker, &ctx[i]) }
    var ok: bool = true
    for i in 0..8 {
        if !thread_join(&th[i]) { ok = false }
    }
    if !ok { return -1 }
    var t: i64 = 0
    for i in 0..8 { t += ctx[i].sum }
    return t
}

// ---------------------------------------------------------------------------------------------------
// Part 4: two threads whose stacks share a registry bucket, interleaved deterministically
//   A registers `a` and waits; B registers `b`; A returns (its epilogue pops). Only `a` may go away:
//   26.1.2.1 popped the newest entry of the bucket instead (B's), leaving A's dead `a` registered.
//   Mode 0 (default): A then writes 64 bytes over its dead 32-byte `a` through an unregistered struct and
//                     must NOT trap.
//   Mode 1 ("cross-thread-overflow" argument): B then overflows its still-live `b`, which MUST trap.
// ---------------------------------------------------------------------------------------------------

const PAIR_THREADS = 48

struct PairShared {
    mode: i64,
    ready: i64,
    go: i64,
    a_idx: i64,
    b_idx: i64,
    a_pushed: i64,
    b_pushed: i64,
    a_popped: i64,
    a_done: i64,
    a_addr: u64,
    result: i64,
    buckets: [48]i64,
}

struct PairCtx {
    sh: *PairShared,
    idx: i64,
}

struct Gap512 {
    b: [512]u8,
}

struct Shadow8K {
    b: [8192]u8,
}

@inline(never)
fn spin_until(p: *i64, v: i64) {
    while atomic_load_ord(p, 1) < v { thread_yield() }
}

@inline(never)
fn touch_gap(g: *Gap512) -> i64 {
    return g.b[0] as i64
}

@inline(never)
fn a_frame(sh: *PairShared) -> i64 {
    var a: [32]u8
    a[0] = 1 as u8
    let r = sink(&a[0])
    atomic_store_ord(&sh.a_addr, (&a[0]) as u64, 2)
    atomic_store_ord(&sh.a_pushed, 1, 2)
    spin_until(&sh.b_pushed, 1)
    return r
}

// The gap keeps a_frame's `a` well below a_wrap's entry sp, so a_check's struct (same entry sp) covers it.
@inline(never)
fn a_wrap(sh: *PairShared) -> i64 {
    var gap: Gap512
    let r = a_frame(sh)
    return r + touch_gap(&gap)
}

@inline(never)
fn a_check(sh: *PairShared) -> i64 {
    var s: Shadow8K
    let lo = (&s.b[0]) as u64
    let p = atomic_load_ord(&sh.a_addr, 1)
    if p < lo || p + (64 as u64) > lo + (8192 as u64) { return 2 }
    fill(&s.b[0] + ((p - lo) as i64), 64)
    return 1
}

@inline(never)
fn b_frame(sh: *PairShared) -> i64 {
    var b: [32]u8
    b[0] = 2 as u8
    let r = sink(&b[0])
    atomic_store_ord(&sh.b_pushed, 1, 2)
    spin_until(&sh.a_popped, 1)
    if sh.mode == 1 { fill(&b[0], 64) }
    spin_until(&sh.a_done, 1)
    return r
}

fn pair_worker(c: *PairCtx) {
    let sh = c.sh
    var probe: i64 = 0
    let addr = (&probe) as u64
    // Only threads whose next 64 KiB of stack stay inside one 1 MiB bucket take part.
    var bk: i64 = -1
    if (addr & (1048575 as u64)) >= (65536 as u64) { bk = ((addr >> (20 as u64)) as i64) & 31 }
    sh.buckets[c.idx] = bk
    atomic_fetch_add_ord(&sh.ready, 1, 3)
    spin_until(&sh.go, 1)
    if c.idx == atomic_load_ord(&sh.a_idx, 1) {
        probe = a_wrap(sh)
        atomic_store_ord(&sh.a_popped, 1, 2)
        if sh.mode == 0 { sh.result = a_check(sh) }
        atomic_store_ord(&sh.a_done, 1, 2)
    } else if c.idx == atomic_load_ord(&sh.b_idx, 1) {
        spin_until(&sh.a_pushed, 1)
        probe = b_frame(sh)
    }
}

// Returns 1 when the pair ran, 0 when no two threads shared a bucket (nothing to test), -1 on error.
fn part4_shared_bucket(mode: i64) -> i64 {
    var sh: PairShared
    sh.mode = mode
    sh.a_idx = -1
    sh.b_idx = -1
    var ctx: [48]PairCtx
    var th: [48]Thread
    for i in 0..PAIR_THREADS {
        ctx[i].sh = &sh
        ctx[i].idx = i
    }
    for i in 0..PAIR_THREADS { th[i] = thread_spawn[PairCtx](pair_worker, &ctx[i]) }
    spin_until(&sh.ready, PAIR_THREADS)
    for i in 0..PAIR_THREADS {
        if sh.a_idx < 0 && sh.buckets[i] >= 0 {
            for j in (i + 1)..PAIR_THREADS {
                if sh.b_idx < 0 && sh.buckets[j] == sh.buckets[i] { sh.a_idx = i; sh.b_idx = j }
            }
        }
    }
    atomic_store_ord(&sh.go, 1, 4)
    var ok: bool = true
    for i in 0..PAIR_THREADS {
        if !thread_join(&th[i]) { ok = false }
    }
    if !ok { return -1 }
    if sh.a_idx < 0 { return 0 }
    if mode == 0 && sh.result != 1 { return -1 }
    return 1
}

fn main(argc: i64, argv: **u8) -> i64 {
    if argc > 1 && str_equal(argv[1], "cross-thread-overflow") {
        // Expected to trap inside part 4 (B's genuine overflow); falling through is a failure.
        if part4_shared_bucket(1) == 1 { io_eprintln("part 4: overflow of a live stack array was not detected") }
        else { io_eprintln("part 4: no two threads shared a registry bucket") }
        return 4
    }
    if part1_straddle() < 0 { io_eprintln("part 1 failed"); return 1 }
    if part2_capacity() < 0 { io_eprintln("part 2 failed"); return 2 }
    if part3_threads() < 0 { io_eprintln("part 3 failed"); return 3 }
    let p4 = part4_shared_bucket(0)
    if p4 < 0 { io_eprintln("part 4 failed"); return 4 }
    if p4 == 0 { io_println("note: part 4 skipped (no two threads shared a registry bucket)") }
    io_println("ok: strict stack-object registry (straddle, capacity, threads, shared bucket)")
    return 0
}
