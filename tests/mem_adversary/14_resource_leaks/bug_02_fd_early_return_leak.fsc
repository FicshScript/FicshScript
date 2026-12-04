// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_resource
// ADV: RT_MODES=fast,strict,full
// ADV: RT_TRAP=resource leak

import std.os
@inline(never) fn should_bail() -> i64 { return 1 }
fn main() -> i64 {
    let fd = os_open("/dev/null", OS_O_RDONLY, 0)
    if fd < 0 { return 1 }
    if should_bail() != 0 { return 0 }
    let _ = os_close(fd)
    return 0
}
