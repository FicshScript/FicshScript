// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
//
// S4 — Optimizer-Adversary Suite
// Targets ir_opt.fs passes (mem2reg, inlining, CSE, LICM, loop unrolling,
// autovec, check hoisting) across -O0/-O1/-O2/-O3/-Os/-Oz and --cpu=baseline/native.
// Usage: stress_opt_adversary <case_id: 0..9>
//   case_id == 0: clean control -> prints deterministic checksum and exits 0
//   case_id == 1..9: purposeful corruption -> MUST trap with exit 134 at EVERY opt level!

import std.mem
import std.io

fn parse_i64(s: *const u8) -> i64 {
    var i: i64 = 0; var v: i64 = 0
    while s[i] >= (48 as u8) && s[i] <= (57 as u8) {
        v = v * 10 + ((s[i] as i64) - 48)
        i += 1
    }
    return v
}

@inline(always) fn inlined_free(p: *u8) { heap_free(p) }
@inline(never) fn opaque_i64(x: i64) -> i64 { return x }
@inline(never) fn sink_i64(x: i64) { if x == -99999999 { io_print("s") } }

// Case 1: Inliner-hidden UAF (must NOT elide check when free is inlined)
fn case1_inliner_uaf() {
    let p = heap_alloc_zeroed(32)
    p[0] = 7 as u8
    inlined_free(p)
    let v = p[0] as i64
    sink_i64(v)
}

// Case 2: LICM loop-invariant OOB read (must NOT hoist/drop trap out of loop)
fn case2_licm_oob() {
    let p = heap_alloc_zeroed(32)
    let bad_idx = opaque_i64(40)
    var s: i64 = 0
    for i in 0..16 {
        s += p[bad_idx] as i64
        s += i
    }
    sink_i64(s)
    heap_free(p)
}

// Case 3: Unrolled-loop last-iteration off-by-one OOB write (-O2/-O3 unroller)
fn case3_unroll_oob() {
    let n = opaque_i64(16)
    let p = heap_alloc_zeroed(n * 8) as *i64
    var i: i64 = 0
    while i <= n {
        p[i] = i * 3
        i += 1
    }
    sink_i64(p[0])
    heap_free(p as *u8)
}

// Case 4: Autovec SIMD loop straddling end of heap buffer (-O3 autovec)
fn case4_autovec_oob() {
    let n = opaque_i64(17)
    let a = heap_alloc_zeroed(n * 4) as *f32
    let b = heap_alloc_zeroed(n * 4) as *f32
    let c = heap_alloc_zeroed(n * 4) as *f32
    for i in 0..n { a[i] = 1.0 as f32; b[i] = 2.0 as f32 }
    var i: i64 = 0
    while i < n + 4 {
        c[i] = a[i] + b[i]
        i += 1
    }
    sink_i64(c[0] as i64)
    heap_free(a as *u8); heap_free(b as *u8); heap_free(c as *u8)
}

// Case 5: CSE/GVN aliased realloc UAF (must NOT reuse pre-realloc check across realloc!)
fn case5_cse_realloc_uaf() {
    let p = heap_alloc_zeroed(32)
    p[0] = 11 as u8
    let q = p
    let v1 = q[0] as i64
    let np = heap_realloc(p, 128)
    let v2 = q[0] as i64
    sink_i64(v1 + v2)
    if np != null { heap_free(np) }
}

// Case 6: Dead-store / unused-value uninit read (read must NOT be DCE'd before trapping!)
fn case6_uninit_no_dce() {
    let p = heap_alloc(64)
    let v = p[19] as i64
    sink_i64(v)
    heap_free(p)
}

// Case 7: Constant-folding/strength-reduction alloc overflow (mul/shl trap preservation)
fn case7_strength_red_ovf() {
    let n = opaque_i64((1 << 60) + 1)
    let sz = n * 16
    let p = heap_alloc(sz)
    if p != null { heap_free(p) }
}

// Case 8: Check hoisting across conditional free in loop (check MUST NOT hoist past heap_free!)
fn case8_hoist_past_free() {
    let p = heap_alloc_zeroed(32)
    p[0] = 5 as u8
    let lim = opaque_i64(4)
    var s: i64 = 0
    for i in 0..lim {
        if i == 2 { heap_free(p) }
        s += p[0] as i64
    }
    sink_i64(s)
}

// Case 9: Indirect call devirtualization/CFI preservation on forged pointer
fn case9_forged_cfi() {
    let raw = opaque_i64(74565) as u64
    let f = (raw as *void) as fn()
    f()
}

fn case0_clean() -> i64 {
    let n: i64 = 64
    let a = heap_alloc_zeroed(n * 8) as *i64
    for i in 0..n { a[i] = (i * 7 + 3) }
    var sum: i64 = 0
    for i in 0..n { sum += a[i] }
    heap_free(a as *u8)
    return sum
}

fn main(argc: i64, argv: **u8) -> i64 {
    var cid: i64 = 0
    if argc >= 2 { cid = parse_i64(argv[1] as *const u8) }
    if cid == 0 {
        let s = case0_clean()
        io_print_i64(s); io_print("\n")
        if s == 14304 { return 0 }
        return 1
    }
    if cid == 1 { case1_inliner_uaf() }
    else if cid == 2 { case2_licm_oob() }
    else if cid == 3 { case3_unroll_oob() }
    else if cid == 4 { case4_autovec_oob() }
    else if cid == 5 { case5_cse_realloc_uaf() }
    else if cid == 6 { case6_uninit_no_dce() }
    else if cid == 7 { case7_strength_red_ovf() }
    else if cid == 8 { case8_hoist_past_free() }
    else if cid == 9 { case9_forged_cfi() }
    return 0
}
