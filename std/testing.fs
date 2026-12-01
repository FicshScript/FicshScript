// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
//
// This file is a Runtime Component under Section 5.2 of the License.

// =============================================================================
// std/testing.fs — Minimal Unit Test Runner
// =============================================================================

import std.io
import std.math

var g_test_pass: i64 = 0
var g_test_fail: i64 = 0

fn test_expect(cond: bool, name: *const u8) {
    if cond {
        g_test_pass += 1
    } else {
        g_test_fail += 1
        io_eprint("  [FAIL] ")
        io_eprintln(name)
    }
}

fn test_eq_i64(got: i64, want: i64, name: *const u8) {
    test_expect(got == want, name)
}

fn test_near_f64(got: f64, want: f64, eps: f64, name: *const u8) {
    test_expect(abs_f64(got - want) <= eps, name)
}

fn test_finish() -> i64 {
    io_print("Tests passed: ")
    io_print_i64(g_test_pass)
    io_print(", failed: ")
    io_print_i64(g_test_fail)
    io_println("")
    if g_test_fail > 0 {
        return 1
    }
    return 0
}
