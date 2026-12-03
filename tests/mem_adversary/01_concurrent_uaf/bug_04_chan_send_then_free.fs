// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=error:mem_concurrent
// ADV: RT_MODES=fast,strict
// ADV: RT_TRAP=double-free|use-after-free|data race

import std.mem
import std.sync
fn consumer(ch: *Channel[*i64]) {
    var p = null as *i64
    if chan_recv[*i64](ch, &p) {
        let v = p[0]
        heap_free(p as *u8)
    }
}
fn main() -> i64 {
    var ch: Channel[*i64]
    chan_init[*i64](&ch, 4)
    var t = thread_spawn[Channel[*i64]](consumer, &ch)
    let p = heap_alloc(32) as *i64
    p[0] = 77
    chan_send[*i64](&ch, p)
    heap_free(p as *u8)
    thread_join(&t)
    chan_free[*i64](&ch)
    return 0
}
