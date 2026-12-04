// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=bug
// ADV: STATIC=skip
// ADV: RT_MODES=strict,provenance,full
// ADV: RT_TRAP=CFI|indirect|provenance|forged

import std.mem
@inline(never) fn forge_fn() -> fn() {
    return ((74565 as u64) as *void) as fn()
}
fn main() -> i64 {
    let f = forge_fn()
    f()
    return 0
}
