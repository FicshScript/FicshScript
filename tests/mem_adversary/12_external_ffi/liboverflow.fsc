// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// Shared library helper compiled via `ficshc --shared --memory=off` (zero external C compiler!)
@export
fn ext_smash_plus4(p: *u8, n: i64) {
    var i: i64 = 0
    while i < n + 4 {
        p[i] = 65 as u8
        i += 1
    }
}

@export
fn ext_fill_exact(p: *u8, n: i64) {
    var i: i64 = 0
    while i < n {
        p[i] = (i & 127) as u8
        i += 1
    }
}

@export
fn ext_read_n(p: *u8, n: i64) -> i64 {
    var s: i64 = 0
    var i: i64 = 0
    while i < n {
        s += p[i] as i64
        i += 1
    }
    return s
}
