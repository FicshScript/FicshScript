// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_uaf
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=use-after-free

@alloc extern "libc.so.6" fn malloc(n: i64) -> *u8
@realloc(0) extern "libc.so.6" fn realloc(p: *u8, n: i64) -> *u8
@free(0) extern "libc.so.6" fn free(p: *u8)
fn main() -> i64 {
    let p = malloc(32)
    let blocker = malloc(32)
    p[0] = 1 as u8
    blocker[0] = 2 as u8
    let q = p
    let np = realloc(p, 4096)
    q[0] = 2 as u8
    free(np)
    free(blocker)
    return 0
}
