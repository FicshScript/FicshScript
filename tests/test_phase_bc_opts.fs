// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// tests/test_phase_bc_opts.fs — Verification of Phase B & C Optimizations
// Tests: 64-bit signed & unsigned magic constant division/modulo across all
// boundary values, unrolled loop trip counts 0..33, and 0-trip loop null safety.
// =============================================================================

import std.io
import std.testing

@inline(never)
fn dyn_sdiv(a: i64, d: i64) -> i64 { return a / d }
@inline(never)
fn dyn_srem(a: i64, d: i64) -> i64 { return a % d }
@inline(never)
fn dyn_udiv(a: u64, d: u64) -> u64 { return a / d }
@inline(never)
fn dyn_urem(a: u64, d: u64) -> u64 { return a % d }

@inline(never)
fn check_sval(a: i64) {
    test_eq_i64(a / 3,    dyn_sdiv(a, 3),    "sdiv /3")
    test_eq_i64(a % 3,    dyn_srem(a, 3),    "srem %3")
    test_eq_i64(a / 5,    dyn_sdiv(a, 5),    "sdiv /5")
    test_eq_i64(a % 5,    dyn_srem(a, 5),    "srem %5")
    test_eq_i64(a / 7,    dyn_sdiv(a, 7),    "sdiv /7")
    test_eq_i64(a % 7,    dyn_srem(a, 7),    "srem %7")
    test_eq_i64(a / 10,   dyn_sdiv(a, 10),   "sdiv /10")
    test_eq_i64(a % 10,   dyn_srem(a, 10),   "srem %10")
    test_eq_i64(a / 13,   dyn_sdiv(a, 13),   "sdiv /13")
    test_eq_i64(a % 13,   dyn_srem(a, 13),   "srem %13")
    test_eq_i64(a / 100,  dyn_sdiv(a, 100),  "sdiv /100")
    test_eq_i64(a % 100,  dyn_srem(a, 100),  "srem %100")
    test_eq_i64(a / 1000, dyn_sdiv(a, 1000), "sdiv /1000")
    test_eq_i64(a % 1000, dyn_srem(a, 1000), "srem %1000")
}

@inline(never)
fn check_uval(a: u64) {
    test_expect(a / (3 as u64)    == dyn_udiv(a, 3 as u64),    "udiv /3")
    test_expect(a % (3 as u64)    == dyn_urem(a, 3 as u64),    "urem %3")
    test_expect(a / (7 as u64)    == dyn_udiv(a, 7 as u64),    "udiv /7 (add-ind)")
    test_expect(a % (7 as u64)    == dyn_urem(a, 7 as u64),    "urem %7 (add-ind)")
    test_expect(a / (10 as u64)   == dyn_udiv(a, 10 as u64),   "udiv /10")
    test_expect(a % (10 as u64)   == dyn_urem(a, 10 as u64),   "urem %10")
    test_expect(a / (1000 as u64) == dyn_udiv(a, 1000 as u64), "udiv /1000")
    test_expect(a % (1000 as u64) == dyn_urem(a, 1000 as u64), "urem %1000")
}

@inline(never)
fn sum_array(p: *i64, n: i64) -> i64 {
    var s: i64 = 0
    var i: i64 = 0
    while i < n {
        s += p[i]
        i += 1
    }
    return s
}

@inline(never)
fn sdiv_pow2_check(x: i64) -> i64 {
    return (x / 2) + (x % 2) + (x / 16) + (x % 16) + (x / 64) + (x % 64)
}

@inline(never)
fn ifconv_ops(a: i64, b: i64) -> i64 {
    var r = a
    if r < 0 { r = 0 }
    if r < 16 { r = 16 }
    var m: i64 = 0
    if a > b { m = a } else { m = b }
    var cnt: i64 = 0
    if (a & 1) != 0 { cnt += 1 }
    return r + m + cnt
}

@inline(never)
fn sum_inclusive(p: *i64, lim: i64) -> i64 {
    var acc: i64 = 0
    var i: i64 = 0
    while i <= lim {
        acc += p[i]
        i += 1
    }
    return acc
}

fn main() -> i64 {
    // 1. Exhaustive signed boundary values (incl. INT64_MAX and INT64_MIN!)
    check_sval(0)
    check_sval(1)
    check_sval(-1)
    check_sval(6)
    check_sval(7)
    check_sval(8)
    check_sval(-7)
    check_sval(10)
    check_sval(-10)
    check_sval(123456789012345)
    check_sval(-123456789012345)
    check_sval(9223372036854775807)         // INT64_MAX
    check_sval((-9223372036854775807) - 1)  // INT64_MIN

    // 1b. Signed power-of-2 division & remainder (incl. negative odd, exact multiples, INT64_MIN!)
    var p2_vals: [7]i64
    p2_vals[0] = 0
    p2_vals[1] = 1
    p2_vals[2] = -1
    p2_vals[3] = -16
    p2_vals[4] = -17
    p2_vals[5] = 127
    p2_vals[6] = (-9223372036854775807) - 1
    for pi in 0..7 {
        let v = p2_vals[pi]
        let ref_v = dyn_sdiv(v, 2) + dyn_srem(v, 2) + dyn_sdiv(v, 16) + dyn_srem(v, 16) + dyn_sdiv(v, 64) + dyn_srem(v, 64)
        test_eq_i64(sdiv_pow2_check(v), ref_v, "signed pow2 div/rem exact")
    }

    // 2. Exhaustive unsigned boundary values (incl. UINT64_MAX!)
    check_uval(0 as u64)
    check_uval(1 as u64)
    check_uval(6 as u64)
    check_uval(7 as u64)
    check_uval(8 as u64)
    check_uval(10 as u64)
    check_uval(9223372036854775808 as u64)  // 2^63
    check_uval(18446744073709551615 as u64) // UINT64_MAX

    // 3. 0-trip loop with NULL pointer MUST NOT false-trap under --memory=fast!
    test_eq_i64(sum_array(null as *i64, 0), 0, "0-trip null loop does not false-trap")
    test_eq_i64(sum_inclusive(null as *i64, -1), 0, "0-trip SLe null loop does not false-trap")

    // 4. Unrolled loop trip counts 0..33 (tests both SLt and SLe across every remainder mod 2 & mod 4!)
    var arr: [40]i64
    for k in 0..40 { arr[k] = k + 1 }
    for n in 0..34 {
        let want = (n * (n + 1)) / 2
        test_eq_i64(sum_array(&arr[0], n), want, "unrolled sum trip count exact")
        if n > 0 {
            test_eq_i64(sum_inclusive(&arr[0], n - 1), want, "unrolled SLe sum exact")
        }
    }

    // 5. Branchless if-conversion (Select / cmovcc) exactness
    test_eq_i64(ifconv_ops(-5, -10), 16 + (-5) + 1, "ifconv negative clamp + max + odd")
    test_eq_i64(ifconv_ops(4, 20), 16 + 20 + 0, "ifconv small clamp + max + even")
    test_eq_i64(ifconv_ops(51, 30), 51 + 51 + 1, "ifconv unclamped + max + odd")

    return test_finish()
}
