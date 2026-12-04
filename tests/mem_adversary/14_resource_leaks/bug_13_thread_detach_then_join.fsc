// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_resource
// ADV: RT_MODES=fast,strict,full
// ADV: RT_TRAP=double|resource|thread

import std.sync
var g_d: i64 = 0
fn w(p: *i64) { atomic_store_ord(p, 1, ORDER_RELEASE) }
fn main() -> i64 {
    var t = thread_spawn[i64](w, &g_d)
    thread_detach(&t)
    while atomic_load_ord(&g_d, ORDER_ACQUIRE) == 0 { sync_pause() }
    thread_join(&t)
    return 0
}
