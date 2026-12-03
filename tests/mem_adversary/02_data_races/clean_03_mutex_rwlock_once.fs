// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.sync
var g_m: Mutex
var g_rw: RWLock
var g_once: Once
var g_cnt: i64 = 0
var g_cfg: i64 = 0
fn init_cfg() { g_cfg = 42 }
fn worker(x: *i64) {
    once_run(&g_once, init_cfg)
    mutex_lock(&g_m); g_cnt += 1; mutex_unlock(&g_m)
    rwlock_rdlock(&g_rw); let c = g_cfg; rwlock_rdunlock(&g_rw)
}
fn main() -> i64 {
    var x: i64 = 0
    var t1 = thread_spawn[i64](worker, &x)
    var t2 = thread_spawn[i64](worker, &x)
    thread_join(&t1); thread_join(&t2)
    if g_cnt != 2 || g_cfg != 42 { return 1 }
    return 0
}
