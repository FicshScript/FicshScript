// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.sync
fn main() -> i64 {
    var m: Mutex
    if mutex_try_lock(&m) {
        mutex_unlock(&m)
    }
    var rw: RWLock
    rwlock_rdlock(&rw)
    rwlock_rdunlock(&rw)
    rwlock_wrlock(&rw)
    rwlock_wrunlock(&rw)
    return 0
}
