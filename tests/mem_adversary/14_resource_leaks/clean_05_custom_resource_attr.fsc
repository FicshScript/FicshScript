// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

var g_ctx_slot: i64 = 42
@resource_acquire(kind="ctx", fail=null)
fn ctx_open() -> *i64 { return &g_ctx_slot }
@resource_release(arg=0, kind="ctx")
fn ctx_close(c: *i64) { let _ = c }
fn main() -> i64 {
    let c = ctx_open()
    if c == null { return 1 }
    let v = c[0]
    ctx_close(c)
    if v == 42 { return 0 }
    return 1
}
