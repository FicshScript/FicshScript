// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_lock
// ADV: RT_MODES=fast,strict,full
// ADV: RT_TRAP=lock leak|lock

import std.sync
fn take_and_leak(m: *Mutex) -> i64 {
    mutex_lock(m)
    return 0
}
fn main() -> i64 {
    var m: Mutex
    return take_and_leak(&m)
}
