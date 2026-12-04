// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

extern "libc.so.6" fn getenv(name: *const u8) -> *u8
fn main() -> i64 {
    let p = getenv("PATH")
    if p != null {
        let c = p[0] as i64
        if c == 0 { return 1 }
    }
    return 0
}
