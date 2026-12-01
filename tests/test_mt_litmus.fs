// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// tests/test_mt_litmus.fs — Atomic Widths, Pointers & Memory-Ordering Litmus Tests
// Verifies:
//   1. All naturally aligned 8/16/32/64-bit integer, bool & *T pointer atomics
//   2. Message Passing (MP) Release-Acquire litmus test (200,000 iterations)
//   3. Fence Message Passing (Fence Release-Acquire) litmus test (100,000 iters)
//   4. Store Buffering / Dekker (seq_cst) litmus test (50,000 rounds -> 0 forbidden)
// =============================================================================

import std.sync
import std.io
import std.testing

struct LNode {
    id: i64,
    next: *LNode,
}

// --- Litmus 1 & 2: Message Passing (Release-Acquire & Fence Release-Acquire) ---
struct MpState {
    d0: i64,
    d1: i64,
    d2: i64,
    d3: i64,
    pad0: [8]i64,
    flag: i64,
    pad1: [8]i64,
    ack: i64,
    iters: i64,
    use_fence: bool,
    errors: AtomicI64,
}

fn mp_consumer(s: *MpState) {
    var it: i64 = 1
    while it <= s.iters {
        if s.use_fence {
            while atomic_load_ord(&s.flag, ORDER_RELAXED) != it {
                sync_pause()
            }
            atomic_fence_ord(ORDER_ACQUIRE)
        } else {
            while atomic_load_ord(&s.flag, ORDER_ACQUIRE) != it {
                sync_pause()
            }
        }
        let a = s.d0
        let b = s.d1
        let c = s.d2
        let d = s.d3
        if a != it || b != it * 3 + 1 || c != (it ^ 0x5A5A) || d != -it {
            ai64_fetch_add(&s.errors, 1)
        }
        atomic_store_ord(&s.ack, it, ORDER_RELEASE)
        it += 1
    }
}

// --- Litmus 3: Store Buffering (Dekker seq_cst) ---
// If seq_cst store were lowered as plain mov (without xchg/mfence), x86-64 store
// buffers allow BOTH threads to observe (r1 == 0 && r2 == 0). With seq_cst,
// (0, 0) is strictly forbidden!
struct SbState {
    pad0: [8]i64,
    x: i64,
    pad1: [8]i64,
    y: i64,
    pad2: [8]i64,
    go: i64,
    done: i64,
    r2: i64,
    rounds: i64,
}

fn sb_thread2(s: *SbState) {
    var r: i64 = 1
    while r <= s.rounds {
        while atomic_load_ord(&s.go, ORDER_ACQUIRE) != r {
            sync_pause()
        }
        // seq_cst store to y, then seq_cst load from x
        atomic_store(&s.y, 1)
        s.r2 = atomic_load(&s.x)
        atomic_store_ord(&s.done, r, ORDER_RELEASE)
        r += 1
    }
}

fn main() -> i64 {
    io_println("=== FicshScript Atomic & Memory-Ordering Litmus Suite ===")

    // 1. All 8/16/32/64-bit integer, bool & *T pointer atomic operations
    var vb: bool = false
    atomic_store_ord(&vb, true, ORDER_RELEASE)
    test_expect(atomic_load_ord(&vb, ORDER_ACQUIRE), "bool atomic store/load")
    var bexp: bool = true
    test_expect(atomic_cas(&vb, &bexp, false) && !atomic_load(&vb), "bool atomic_cas")

    var v8: i8 = -5 as i8
    test_eq_i64(atomic_fetch_add(&v8, 10 as i8) as i64, -5, "i8 fetch_add returns signed -5")
    test_eq_i64(atomic_load(&v8) as i64, 5, "i8 load == 5")
    test_eq_i64(atomic_fetch_sub(&v8, 12 as i8) as i64, 5, "i8 fetch_sub returns 5")
    test_eq_i64(atomic_load(&v8) as i64, -7, "i8 load == -7")

    var vu8: u8 = 0xF0 as u8
    test_eq_i64(atomic_fetch_and(&vu8, 0x3C as u8) as i64, 0xF0, "u8 fetch_and old")
    test_eq_i64(atomic_load(&vu8) as i64, 0x30, "u8 fetch_and result")
    test_eq_i64(atomic_fetch_or(&vu8, 0x05 as u8) as i64, 0x30, "u8 fetch_or old")
    test_eq_i64(atomic_fetch_xor(&vu8, 0xFF as u8) as i64, 0x35, "u8 fetch_xor old")
    test_eq_i64(atomic_load(&vu8) as i64, 0xCA, "u8 fetch_xor result")

    var v16: i16 = -1000 as i16
    test_eq_i64(atomic_xchg(&v16, 2000 as i16) as i64, -1000, "i16 xchg signed")
    test_eq_i64(atomic_fetch_add(&v16, -500 as i16) as i64, 2000, "i16 fetch_add")
    test_eq_i64(atomic_load(&v16) as i64, 1500, "i16 load == 1500")

    var vu16: u16 = 0x1234 as u16
    var exp16: u16 = 0x9999 as u16
    test_expect(!atomic_cas_ord(&vu16, &exp16, 0x5678 as u16, ORDER_ACQ_REL, ORDER_ACQUIRE), "u16 cas mismatch")
    test_eq_i64(exp16 as i64, 0x1234, "u16 cas updates *expected on failure")
    test_expect(atomic_cas_ord(&vu16, &exp16, 0x5678 as u16, ORDER_ACQ_REL, ORDER_ACQUIRE), "u16 cas match")
    test_eq_i64(atomic_load(&vu16) as i64, 0x5678, "u16 cas stored desired")

    var v32: i32 = -42 as i32
    test_eq_i64(atomic_fetch_add_ord(&v32, 100 as i32, ORDER_RELAXED) as i64, -42, "i32 fetch_add")
    test_eq_i64(atomic_load(&v32) as i64, 58, "i32 load == 58")

    var vu32: u32 = 0xABCD0000 as u32
    test_eq_i64(atomic_fetch_or(&vu32, 0x00001234 as u32) as i64, 0xABCD0000, "u32 fetch_or")
    test_eq_i64(atomic_load(&vu32) as i64, 0xABCD1234, "u32 load exact")

    var v64: i64 = 1000000000000
    test_eq_i64(atomic_fetch_sub(&v64, 123456789), 1000000000000, "i64 fetch_sub")
    test_eq_i64(atomic_load(&v64), 999876543211, "i64 load exact")

    // Atomic *T pointer operations
    var n1 = LNode { id: 11, next: null as *LNode }
    var n2 = LNode { id: 22, next: &n1 }
    var n3 = LNode { id: 33, next: &n2 }
    var head: *LNode = &n1
    test_expect(atomic_load_ord(&head, ORDER_ACQUIRE) == &n1, "atomic_load(*LNode)")
    let prev_p = atomic_xchg(&head, &n2)
    test_expect(prev_p == &n1 && atomic_load(&head) == &n2, "atomic_xchg(*LNode)")
    var pexp: *LNode = &n1
    test_expect(!atomic_cas(&head, &pexp, &n3) && pexp == &n2, "atomic_cas(*LNode) fail updates expected")
    test_expect(atomic_cas(&head, &pexp, &n3) && atomic_load(&head) == &n3, "atomic_cas(*LNode) success")
    test_expect(atomic_cas_val(&head, &n3, &n1) == &n3 && atomic_load(&head) == &n1, "atomic_cas_val(*LNode)")

    // Explicit fences (acquire, release, acq_rel, seq_cst)
    atomic_fence_ord(ORDER_ACQUIRE)
    atomic_fence_ord(ORDER_RELEASE)
    atomic_fence_ord(ORDER_ACQ_REL)
    atomic_fence()

    // 2. Litmus Test 1: Message Passing Release-Acquire (200,000 iterations)
    var mp: MpState
    mp.d0 = 0; mp.d1 = 0; mp.d2 = 0; mp.d3 = 0
    mp.flag = 0; mp.ack = 0; mp.iters = 200000; mp.use_fence = false; mp.errors.val = 0
    var tc = thread_spawn[MpState](mp_consumer, &mp)
    var it: i64 = 1
    while it <= mp.iters {
        mp.d0 = it
        mp.d1 = it * 3 + 1
        mp.d2 = it ^ 0x5A5A
        mp.d3 = -it
        atomic_store_ord(&mp.flag, it, ORDER_RELEASE)
        while atomic_load_ord(&mp.ack, ORDER_ACQUIRE) != it {
            sync_pause()
        }
        it += 1
    }
    thread_join(&tc)
    test_eq_i64(ai64_load(&mp.errors), 0, "MP Release-Acquire litmus (200k iters): 0 visibility errors")

    // 3. Litmus Test 2: Fence Release-Acquire Message Passing (100,000 iterations)
    mp.flag = 0; mp.ack = 0; mp.iters = 100000; mp.use_fence = true; mp.errors.val = 0
    var tf = thread_spawn[MpState](mp_consumer, &mp)
    it = 1
    while it <= mp.iters {
        mp.d0 = it
        mp.d1 = it * 3 + 1
        mp.d2 = it ^ 0x5A5A
        mp.d3 = -it
        atomic_fence_ord(ORDER_RELEASE)
        atomic_store_ord(&mp.flag, it, ORDER_RELAXED)
        while atomic_load_ord(&mp.ack, ORDER_ACQUIRE) != it {
            sync_pause()
        }
        it += 1
    }
    thread_join(&tf)
    test_eq_i64(ai64_load(&mp.errors), 0, "Fence MP Release-Acquire litmus (100k iters): 0 visibility errors")

    // 4. Litmus Test 3: Store Buffering / Dekker seq_cst (50,000 rounds)
    var sb: SbState
    sb.x = 0; sb.y = 0; sb.go = 0; sb.done = 0; sb.r2 = 0; sb.rounds = 50000
    var ts = thread_spawn[SbState](sb_thread2, &sb)
    var forbidden: i64 = 0
    var r: i64 = 1
    while r <= sb.rounds {
        atomic_store_ord(&sb.x, 0, ORDER_RELAXED)
        atomic_store_ord(&sb.y, 0, ORDER_RELAXED)
        atomic_store_ord(&sb.go, r, ORDER_RELEASE)
        // seq_cst store to x, then seq_cst load from y
        atomic_store(&sb.x, 1)
        let r1 = atomic_load(&sb.y)
        while atomic_load_ord(&sb.done, ORDER_ACQUIRE) != r {
            sync_pause()
        }
        if r1 == 0 && sb.r2 == 0 {
            forbidden += 1
        }
        r += 1
    }
    thread_join(&ts)
    test_eq_i64(forbidden, 0, "Store Buffering seq_cst litmus (50k rounds): 0 forbidden (0,0) outcomes")

    return test_finish()
}
