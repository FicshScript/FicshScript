// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// ADV: KIND=clean
// ADV: STATIC=clean

import std.mem
struct Expr { kind: i64, sub: *Stmt }
struct Stmt { kind: i64, expr: *Expr }
fn free_stmt(s: *Stmt) {
    if s == null { return }
    free_expr(s.expr)
    heap_free(s as *u8)
}
fn free_expr(e: *Expr) {
    if e == null { return }
    free_stmt(e.sub)
    heap_free(e as *u8)
}
fn main() -> i64 {
    let e1 = heap_alloc_zeroed(sizeof(Expr)) as *Expr
    let s1 = heap_alloc_zeroed(sizeof(Stmt)) as *Stmt
    let e2 = heap_alloc_zeroed(sizeof(Expr)) as *Expr
    e1.sub = s1; s1.expr = e2; e2.sub = null as *Stmt
    free_expr(e1)
    return 0
}
