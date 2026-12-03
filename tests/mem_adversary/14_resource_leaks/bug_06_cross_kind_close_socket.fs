// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_resource
// ADV: RT_MODES=fast,strict,full
// ADV: RT_TRAP=mismatch|resource

import std.os
import std.net
fn main() -> i64 {
    let s = net_tcp_socket()
    if s < 0 { return 1 }
    let _ = os_close(s)
    return 0
}
