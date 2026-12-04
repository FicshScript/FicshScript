// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.sync
struct FenceBox { payload: i64, flag: i64 }
fn prod(b: *FenceBox) {
    b.payload = 31415
    atomic_fence_ord(ORDER_RELEASE)
    atomic_store_ord(&b.flag, 1, ORDER_RELAXED)
}
fn cons(b: *FenceBox) {
    while atomic_load_ord(&b.flag, ORDER_RELAXED) == 0 { sync_pause() }
    atomic_fence_ord(ORDER_ACQUIRE)
    let v = b.payload
}
fn main() -> i64 {
    var b = FenceBox { payload: 0, flag: 0 }
    var t1 = thread_spawn[FenceBox](prod, &b)
    var t2 = thread_spawn[FenceBox](cons, &b)
    thread_join(&t1); thread_join(&t2)
    if b.payload != 31415 { return 1 }
    return 0
}
