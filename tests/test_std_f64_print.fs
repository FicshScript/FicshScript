// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// tests/test_std_f64_print.fs - Golden-output test for io_print_f64 (nan, inf, |v| >= 2^63).
// run_all.sh compares stdout with tests/test_std_f64_print.expected. Inputs are bit
// patterns so the expectations do not depend on decimal literal parsing.

import std.io

union _PrintBits { f: f64, u: u64 }

const N_CASES: i64 = 22
const CASE_BITS: [22]u64 = [
    0x3FF8000000000000,  // 1.5
    0xC004000000000000,  // -2.5
    0x0000000000000000,  // 0.0
    0x3FC0000000000000,  // 0.125
    0x405EDD2F1A9FBE77,  // 123.456
    0xBFE8000000000000,  // -0.75
    0x4045000000000000,  // 42.0, 0 decimals
    0x4340000000000000,  // 2^53+1
    0x43DFFFFFFFFFFFFF,  // 2^63-1024
    0x43E0000000000000,  // 2^63
    0xC3E0000000000000,  // -2^63
    0x43E158E460913D00,  // 1e19
    0xC3E158E460913D00,  // -1e19
    0x4480F0CF064DD592,  // 1e22
    0x43F0000000000000,  // 2^64
    0x7E37E43C8800759C,  // 1e300
    0xFE37E43C8800759C,  // -1e300
    0x7FEFFFFFFFFFFFFF,  // DBL_MAX
    0x7FF0000000000000,  // +inf
    0xFFF0000000000000,  // -inf
    0x7FF8000000000000,  // nan
    0xFFF8000000000000,  // -nan
]
const CASE_DECIMALS: [22]i64 = [2, 2, 2, 3, 3, 1, 0, 1, 1, 1, 1, 2, 2, 0, 3, 1, 0, 2, 2, 2, 2, 2]

fn main() -> i64 {
    var i: i64 = 0
    while i < N_CASES {
        var b: _PrintBits
        b.u = CASE_BITS[i]
        io_print_f64(b.f, CASE_DECIMALS[i])
        io_println("")
        i += 1
    }
    return 0
}
