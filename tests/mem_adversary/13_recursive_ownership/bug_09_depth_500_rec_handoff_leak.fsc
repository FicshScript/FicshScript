// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: RT_MODES=strict,full
// ADV: RT_TRAP=memory leak

import std.mem
fn handoff_leak(p: *u8, d: i64) -> i64 {
    if d <= 0 {
        return p[0] as i64
    }
    return handoff_leak(p, d - 1)
}
fn main() -> i64 {
    let p = heap_alloc_zeroed(32)
    p[0] = 1 as u8
    let _ = handoff_leak(p, 500)
    return 0
}
