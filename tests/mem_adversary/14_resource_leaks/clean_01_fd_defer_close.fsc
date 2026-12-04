// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.os
fn main() -> i64 {
    let fd = os_open("/dev/zero", OS_O_RDONLY, 0)
    if fd < 0 { return 1 }
    defer { let _ = os_close(fd) }
    var buf: [8]u8
    let n = os_read(fd, &buf[0], 8)
    if n == 8 && buf[0] == (0 as u8) { return 0 }
    return 1
}
