// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// tests/test_strict_arena_destroy.fs - no false "use-after-free" when a destroyed arena's range is reused
//
// arena_destroy marks the arena's runtime records freed, so that a later access through a dangling pointer
// traps. Up to 26.1.2.2 those records stayed forever while the range went back to the kernel: a mapping the
// runtime is never told about (a thread stack, a raw mmap, foreign malloc) that landed there then trapped as
// "strict use-after-free" on legitimate accesses. In strict and stricter modes std now keeps a destroyed
// arena's mapping PROT_NONE in a 16-entry ring and drops its records (rt_forget_range) when it leaves.
// Run without arguments it must print "ok" lines and exit 0. It covers:
//   1. an arena evicted from the ring by 16 later destroys, its range then taken by a raw mmap;
//   2. the same with records already freed by an earlier arena_reset;
//   3. an arena over 8 MiB, which skips the ring and is unmapped (records dropped) at once.
// Each part then maps the arena's old address with MAP_FIXED_NOREPLACE; if something else got there first (or
// the kernel predates the flag) the part prints "inconclusive" and does not fail. Parts 1 and 2 also check
// that the range cannot be mapped over before the 16 destroys push the arena out of the ring.
// Run with the argument "uaf-in-ring" it must instead trap ("use-after-free", exit 134): an access through
// a pointer into an arena that 15 later destroys have not yet pushed out of the ring.
// Run by tests/run_all.sh (step 7d) under --memory=strict, provenance and full at -O0 and -O2.

import std.io
import std.os
import std.mem

struct Node { next: *Node, val: [8]i64, }
var g_head: *Node = null
var g_keep: *u8 = null

@inline(never)
fn build(a: *Arena, n: i64) {
    for i in 0..n {
        let v = arena_push(a, sizeof(Node), alignof(Node)) as *Node
        if v == null { return }
        v.next = g_head
        for k in 0..8 { v.val[k] = i + k }
        g_head = v
    }
    g_head = null
}

// Writes and reads one byte every 8 across the first n * 8 bytes of an untracked mapping.
@inline(never)
fn touch(p: *u8, n: i64) -> i64 {
    var s: i64 = 0
    for i in 0..n { p[i * 8] = 1 as u8; s += p[i * 8] as i64 }
    return s
}

// Destroys `n` small arenas, pushing older entries out of the 16-entry quarantine ring.
@inline(never)
fn churn(n: i64) {
    for i in 0..n {
        var b: Arena
        arena_init(&b, 4096)
        let p = arena_push(&b, 64, 8)
        if p != null { p[0] = 1 as u8 }
        arena_destroy(&b)
    }
}

// mmap(adr, len, RW, PRIVATE | ANON | FIXED_NOREPLACE): the runtime is not told about it. Returns adr, or a
// negative errno (-17 EEXIST while anything is still mapped there), or another address on kernels before 4.17,
// which treat the flag as a plain hint.
fn raw_mmap_at(adr: u64, len: i64) -> i64 {
    comptime if arch == "aarch64" {
        return syscall(222, adr, len, 3, 0x100022, -1, 0)
    } else {
        return syscall(9, adr, len, 3, 0x100022, -1, 0)
    }
}

fn raw_munmap(p: *u8, len: i64) {
    comptime if arch == "aarch64" {
        syscall(215, p, len)
    } else {
        syscall(11, p, len)
    }
}

// One part: an arena of `cap` bytes between two large heap blocks (so it lies inside the tracked span),
// filled, optionally reset and refilled, destroyed, then `evict` more destroys, then a raw mmap of the
// same size asked for at the arena's old address. Returns 0 on success or an inconclusive placement, 1 on a
// wrong sum, 4 if the range could be mapped over while the destroyed arena should still be quarantined.
@inline(never)
fn part(name: *u8, cap: i64, with_reset: bool, evict: i64) -> i64 {
    let hi_blk = heap_alloc(300000)
    hi_blk[0] = 1 as u8
    var a: Arena
    arena_init(&a, cap)
    let base = a.base as u64
    let lo_blk = heap_alloc(300000)
    lo_blk[0] = 1 as u8
    build(&a, 64)
    if with_reset {
        arena_reset(&a)
        build(&a, 16)
    }
    arena_destroy(&a)
    if evict > 0 {
        let q = raw_mmap_at(base, cap)
        if q > 0 { raw_munmap(q as *u8, cap) }
        if (q as u64) == base {
            io_print(name)
            io_println(": FAIL: destroyed arena's range was free before it left the quarantine ring")
            heap_free(hi_blk)
            heap_free(lo_blk)
            return 4
        }
    }
    churn(evict)
    let mi = raw_mmap_at(base, cap)
    let m = mi as *u8
    var rc: i64 = 0
    if (m as u64) != base {
        io_print(name)
        io_println(": inconclusive (mapping landed elsewhere)")
    } else {
        if touch(m, 1024) != 1024 { rc = 1 }
        else {
            io_print(name)
            io_println(": ok")
        }
    }
    if mi > 0 { raw_munmap(m, cap) }
    heap_free(hi_blk)
    heap_free(lo_blk)
    return rc
}

@inline(never)
fn uaf_in_ring() -> i64 {
    var a: Arena
    arena_init(&a, 4096)
    let p = arena_push(&a, 64, 8)
    p[0] = 11 as u8
    g_keep = p
    arena_destroy(&a)
    churn(15)
    return g_keep[0] as i64
}

fn main(argc: i64, argv: **u8) -> i64 {
    if argc > 1 { return uaf_in_ring() }
    var rc = part("evicted", 1048576, false, 16)
    if rc == 0 { rc = part("evicted-after-reset", 1048576, true, 16) }
    if rc == 0 { rc = part("over-8MiB", 16777216, false, 0) }
    return rc
}
