// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.os
import std.mem
extern "libc.so.6" fn memcpy(dst: *u8, src: *u8, n: i64) -> *u8
extern "libc.so.6" fn memset(dst: *u8, c: i32, n: i64) -> *u8
fn main() -> i64 {
    let a = heap_alloc(32)
    let b = heap_alloc(32)
    let _ = memset(a, 7 as i32, 32)
    let _ = memcpy(b, a, 32)
    let fd = os_open("/dev/zero", OS_O_RDONLY, 0)
    if fd >= 0 {
        let _ = os_read(fd, a, 16)
        let _ = os_close(fd)
    }
    let ok = (b[0] == (7 as u8))
    heap_free(a); heap_free(b)
    if ok { return 0 }
    return 1
}
