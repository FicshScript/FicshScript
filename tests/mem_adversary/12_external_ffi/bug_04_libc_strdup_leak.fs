// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_leak
// ADV: RT_MODES=strict,full
// ADV: RT_TRAP=memory leak

@alloc extern "libc.so.6" fn strdup(s: *const u8) -> *u8
fn main() -> i64 {
    let p = strdup("hello")
    let v = p[0] as i64
    if v == 0 { return 1 }
    return 0
}
