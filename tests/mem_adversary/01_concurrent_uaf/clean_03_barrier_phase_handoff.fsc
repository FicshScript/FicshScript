// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.mem
import std.sync
struct PhaseCtx { bar: Barrier, data: *i64 }
fn worker(c: *PhaseCtx) {
    c.data[0] = 55
    barrier_wait(&c.bar)
}
fn main() -> i64 {
    var ctx: PhaseCtx
    barrier_init(&ctx.bar, 2)
    ctx.data = heap_alloc(64) as *i64
    ctx.data[0] = 0
    var t = thread_spawn[PhaseCtx](worker, &ctx)
    barrier_wait(&ctx.bar)
    let v = ctx.data[0]
    thread_join(&t)
    heap_free(ctx.data as *u8)
    if v != 55 { return 1 }
    return 0
}
