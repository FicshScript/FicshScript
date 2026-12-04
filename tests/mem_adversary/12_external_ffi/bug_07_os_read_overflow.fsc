// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_ffi
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=buffer overflow|out-of-bounds

import std.os
import std.mem
fn main() -> i64 {
    let fd = os_open("/dev/zero", OS_O_RDONLY, 0)
    if fd < 0 { return 1 }
    let buf = heap_alloc_zeroed(16)
    let _ = os_read(fd, buf, 64)
    heap_free(buf)
    let _ = os_close(fd)
    return 0
}
