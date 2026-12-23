# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""What a call allocates and frees for its caller: conditional helpers, several allocations, error results."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(sys.argv.pop(1)).resolve()

PRELUDE = """import std.mem
struct B { p: *u8, n: i64, own: bool }
struct Q { p: *u8, q: *u8, r: *u8 }
struct W { a: Q, b: Q }
enum Res { Ok, Err(i32) }
enum P { Ok(*u8), Err(i32) }
fn mk(b: *B) -> bool {
    let p = heap_alloc(16)
    if p == null { return false }
    b.p = p; b.n = 16; b.own = true
    return true
}
fn two(b: *Q) -> bool {
    let p = heap_alloc(16)
    if p == null { return false }
    let q = heap_alloc(16)
    if q == null { heap_free(p); return false }
    b.p = p; b.q = q
    return true
}
fn two_status(b: *Q) -> @status(ok: 0) i32 {
    let p = heap_alloc(16)
    if p == null { return 1 }
    errdefer heap_free(p)
    let q = heap_alloc(16)
    if q == null { return 1 }
    b.p = p; b.q = q
    return 0
}
fn two_res(b: *Q) -> Res {
    let p = heap_alloc(16)
    if p == null { return Res.Err(1) }
    let q = heap_alloc(16)
    if q == null { heap_free(p); return Res.Err(2) }
    b.p = p; b.q = q
    return Res.Ok
}
fn one(n: i64) -> P {
    if n > 100 { return P.Err(3) }
    let p = heap_alloc(n)
    if p == null { return P.Err(1) }
    return P.Ok(p)
}
fn done(b: *Q) { heap_free(b.p); heap_free(b.q); b.p = null; b.q = null }
"""

# Correct programs that must build without any diagnostic and run clean under --memory=full
SOUND = {
    "in_struct": """enum BR { Ok(B), Err(i64) }
fn rec(n: i64) -> BR {
    let p = heap_alloc(n)
    if p == null { return BR.Err(1) }
    return BR.Ok(B { p: p, n: n, own: true })
}
fn main() -> i32 {
    match rec(4) { BR.Ok(b) => { heap_free(b.p); return 0 } BR.Err(_) => { return 1 } }
}""",
    "alias": """fn mka(b: *Q) -> bool { let p = heap_alloc(16); if p == null { return false } b.p = p; b.q = p; b.r = p + 8; return true }
fn main() -> i32 {
    var b: Q; if !mka(&b) { return 1 } heap_free(b.p); return 0 }""",
    "alloc": """fn fill(b: *B, want: bool) { if want { b.p = heap_alloc(16) } }
fn main() -> i32 {
    var b: B; b.p = null; fill(&b, false); return 0 }""",
    "escape": """var gq: Q
fn main() -> i32 {
    var b: Q; if !two(&b) { return 1 } gq = b; done(&gq); return 0 }""",
    "global_reg": """var g: *u8 = null
fn mkg(b: *Q) -> bool { let p = heap_alloc(16); if p == null { return false } let q = heap_alloc(16); if q == null { heap_free(p); return false } b.p = p; b.q = q; g = q; return true }
fn main() -> i32 {
    var b: Q; if !mkg(&b) { return 1 } heap_free(b.p); heap_free(g); return 0 }""",
    "int": """fn rel(b: *B, own: bool) -> i32 { if own { heap_free(b.p); b.p = null } return 0 }
fn main() -> i32 {
    var b: B; if !mk(&b) { return 1 } let _ = rel(&b, false); b.p[0] = 3u8; let r = b.p[0] as i32; let _ = rel(&b, true); return r - 3 }""",
    "m_b": """fn main() -> i32 {
    var b: Q; if !two(&b) { return 1 } heap_free(b.p); heap_free(b.q); return 0 }""",
    "m_defer_b": """fn main() -> i32 {
    var b: Q; if !two(&b) { return 1 } defer done(&b); b.q[0] = 0u8; return b.q[0] as i32 }""",
    "m_defer_s": """fn main() -> i32 {
    var b: Q; if two_status(&b) != 0 { return 1 } defer done(&b); b.q[0] = 0u8; return b.q[0] as i32 }""",
    "m_fin_b": """fn main() -> i32 {
    var b: Q; if !two(&b) { return 1 } done(&b); return 0 }""",
    "m_fin_s": """fn main() -> i32 {
    var b: Q; if two_status(&b) != 0 { return 1 } done(&b); return 0 }""",
    "m_s": """fn main() -> i32 {
    var b: Q; if two_status(&b) != 0 { return 1 } heap_free(b.p); heap_free(b.q); return 0 }""",
    "many": """struct M { a: *u8, b: *u8, c: *u8, d: *u8, e: *u8, f: *u8 }
fn mm(m: *M) { m.a = heap_alloc(8); m.b = heap_alloc(8); m.c = heap_alloc(8); m.d = heap_alloc(8); m.e = heap_alloc(8); m.f = heap_alloc(8) }
fn fm(m: *M) { heap_free(m.f); heap_free(m.e); heap_free(m.d); heap_free(m.c); heap_free(m.b); heap_free(m.a) }
fn main() -> i32 {
    var m: M; mm(&m); fm(&m); return 0 }""",
    "match": """fn main() -> i32 {
    var b: Q; let r = two_res(&b); match r { Res.Ok => { done(&b); return 0 } Res.Err(e) => { return e } } }""",
    "nested": """fn mkw(w: *W) -> bool { if !two(&w.a) { return false } if !two(&w.b) { done(&w.a); return false } return true }
fn main() -> i32 {
    var w: W; if !mkw(&w) { return 1 } done(&w.a); done(&w.b); return 0 }""",
    "p_both": """fn mk2(b: *Q) -> P { let p = heap_alloc(4); if p == null { return P.Err(1) } let q = heap_alloc(4); if q == null { heap_free(p); return P.Err(1) } b.p = p; return P.Ok(q) }
fn main() -> i32 {
    var b: Q; match mk2(&b) { P.Ok(q) => { heap_free(q); heap_free(b.p); return 0 } P.Err(e) => { return e } } }""",
    "p_cached": """var g: *u8 = null
fn w1() -> P { if g != null { return P.Ok(g) } let p = try one(4); g = p; return P.Ok(p) }
fn main() -> i32 {
    match w1() { P.Ok(p) => { p[0] = 1u8 } P.Err(e) => { return e } } heap_free(g); return 0 }""",
    "p_defer": """fn u() -> P { let p = try one(4); defer heap_free(p); p[0] = 3u8; return P.Err(p[0] as i32) }
fn main() -> i32 {
    match u() { P.Ok(p) => { heap_free(p); return 0 } P.Err(e) => { return e - 3 } } }""",
    "p_errfield": """fn main() -> i32 {
    let r = one(4); var e2: i32 = 0; match r { P.Ok(p) => { heap_free(p) } P.Err(e) => { e2 = e } } return e2 }""",
    "p_generic": """enum G[T] { Ok(T), Err(i64) }
fn dup[T](v: T) -> G[*T] { let p = heap_alloc(sizeof(T)) as *T; if p == null { return G.Err(1) } *p = v; return G.Ok(p) }
fn main() -> i32 {
    match dup(5i64) { G.Ok(p) => { heap_free(p as *u8); return 0 } G.Err(e) => { return 1 } } }""",
    "p_global": """var g: *u8 = null
fn w1() -> P { let p = try one(4); g = p; return P.Ok(p) }
fn main() -> i32 {
    match w1() { P.Ok(p) => { heap_free(g); return 0 } P.Err(e) => { return e } } }""",
    "p_rematch": """fn main() -> i32 {
    let r = one(4); match r { P.Ok(p) => { p[0] = 1u8 } P.Err(e) => { return e } } match r { P.Ok(p) => { heap_free(p) } P.Err(e) => { return e } } return 0 }""",
    "p_same": """fn mk2(b: *Q) -> P { let p = heap_alloc(4); if p == null { return P.Err(1) } b.p = p; return P.Ok(p) }
fn main() -> i32 {
    var b: Q; match mk2(&b) { P.Ok(q) => { heap_free(q); return 0 } P.Err(e) => { return e } } }""",
    "p_same2": """fn mk2(b: *Q) -> P { let p = heap_alloc(4); if p == null { return P.Err(1) } b.p = p; return P.Ok(p) }
fn main() -> i32 {
    var b: Q; match mk2(&b) { P.Ok(q) => { heap_free(b.p); return 0 } P.Err(e) => { return e } } }""",
    "p_store": """struct L { p: *u8, n: *L }
fn main() -> i32 {
    let l = heap_alloc(sizeof(L)) as *L; if l == null { return 1 } l.p = null; match one(4) { P.Ok(p) => { l.p = p } P.Err(e) => { heap_free(l as *u8); return e } } heap_free(l.p); heap_free(l as *u8); return 0 }""",
    "p_var": """fn main() -> i32 {
    var k: *u8 = null; match one(4) { P.Ok(p) => { k = p } P.Err(e) => { return e } } k[0] = 1u8; heap_free(k); return 0 }""",
    "p_vec": """import std.collections
fn u(v: *Vec[*u8]) -> P { let p = try one(4); let _ = vec_push(v, p); return P.Ok(null) }
fn main() -> i32 {
    var v: Vec[*u8]; vec_init(&v, 4); let _ = u(&v); for i in 0..v.len { heap_free(v.data[i]) } vec_free(&v); return 0 }""",
    "p_wrapvar": """fn w1() -> P { let r = one(4); return r }
fn main() -> i32 {
    match w1() { P.Ok(p) => { heap_free(p); return 0 } P.Err(e) => { return e } } }""",
    "param": """fn rel(b: *B, own: bool) { if own { heap_free(b.p); b.p = null } }
fn main() -> i32 {
    var b: B; if !mk(&b) { return 1 } rel(&b, false); b.p[0] = 3u8; let r = b.p[0] as i32; rel(&b, true); return r - 3 }""",
    "param_nonull": """fn rel(b: *B, own: bool) { if own { heap_free(b.p) } }
fn main() -> i32 {
    var b: B; if !mk(&b) { return 1 } rel(&b, false); b.p[0] = 3u8; let r = b.p[0] as i32; rel(&b, true); return r - 3 }""",
    "r_agg": """fn mkq() -> Q { var b: Q; b.p = heap_alloc(8); b.q = null; return b }
fn main() -> i32 {
    let b = mkq(); heap_free(b.p); return 0 }""",
    "r_copy": """fn main() -> i32 {
    var b: Q; let r = two_res(&b); let s = r; match s { Res.Ok => { done(&b); return 0 } Res.Err(e) => { return e } } }""",
    "r_default": """fn main() -> i32 {
    var b: Q; match two_res(&b) { Res.Err(e) => { return 1 } _ => { done(&b); return 0 } } }""",
    "r_loop": """fn use1() -> Res { for i in 0..3 { var b: Q; try two_res(&b); done(&b) } return Res.Ok }
fn main() -> i32 {
    match use1() { Res.Ok => { return 0 } Res.Err(e) => { return e } } }""",
    "r_loop2": """fn use1() -> Res { for i in 0..3 { var b: Q; match two_res(&b) { Res.Ok => { done(&b) } Res.Err(e) => { continue } } } return Res.Ok }
fn main() -> i32 {
    match use1() { Res.Ok => { return 0 } Res.Err(e) => { return e } } }""",
    "r_passres": """fn isok(r: Res) -> bool { match r { Res.Ok => { return true } Res.Err(e) => { return false } } }
fn main() -> i32 {
    var b: Q; let r = two_res(&b); if isok(r) { done(&b) } return 0 }""",
    "r_pay": """fn main() -> i32 {
    match one(4) { P.Ok(p) => { heap_free(p); return 0 } P.Err(e) => { return e } } }""",
    "r_paytry": """fn u() -> P { let p = try one(4); errdefer heap_free(p); let q = try one(4); heap_free(p); return P.Ok(q) }
fn main() -> i32 {
    match u() { P.Ok(p) => { heap_free(p); return 0 } P.Err(e) => { return e } } }""",
    "r_reassign": """fn main() -> i32 {
    var b: Q; var r = two_res(&b); match r { Res.Ok => { done(&b) } Res.Err(e) => { return e } } r = two_res(&b); match r { Res.Ok => { done(&b); return 0 } Res.Err(e) => { return e } } }""",
    "r_wild": """fn main() -> i32 {
    var b: Q; match two_res(&b) { Res.Ok => { done(&b); return 0 } _ => { return 1 } } }""",
    "r_wrap": """fn w1(b: *Q) -> Res { return two_res(b) }
fn use1() -> Res { var b: Q; try w1(&b); done(&b); return Res.Ok }
fn main() -> i32 {
    match use1() { Res.Ok => { return 0 } Res.Err(e) => { return e } } }""",
    "r_wraptry": """fn w1(b: *Q) -> Res { try two_res(b); return Res.Ok }
fn use1() -> Res { var b: Q; try w1(&b); done(&b); return Res.Ok }
fn main() -> i32 {
    match use1() { Res.Ok => { return 0 } Res.Err(e) => { return e } } }""",
    "retagg": """fn mkq() -> Q { var b: Q; b.p = null; b.q = null; if !two(&b) { return b } return b }
fn main() -> i32 {
    var b = mkq(); if b.p == null { return 1 } done(&b); return 0 }""",
    "try": """fn use1() -> Res { var b: Q; try two_res(&b); done(&b); return Res.Ok }
fn main() -> i32 {
    match use1() { Res.Ok => { return 0 } Res.Err(e) => { return e } } }""",
    "try_twice": """fn use1() -> Res { var b: Q; var c: Q; try two_res(&b); errdefer done(&b); try two_res(&c); done(&c); done(&b); return Res.Ok }
fn main() -> i32 {
    match use1() { Res.Ok => { return 0 } Res.Err(e) => { return e } } }""",
}

# The checker cannot tell whether the memory is released: warnings, never errors
MAYBE = {
    "bad_cap_dfree": """fn rel(b: *B) { if b.n > 0 { heap_free(b.p) } }
fn main() -> i32 {
    var b: B; if !mk(&b) { return 1 } rel(&b); rel(&b); return 0 }""",
    "bad_cap_uaf": """fn rel(b: *B) { if b.n > 0 { heap_free(b.p) } }
fn main() -> i32 {
    var b: B; if !mk(&b) { return 1 } rel(&b); b.p[0] = 1u8; return 0 }""",
    "bad_r_loop": """fn use1() -> Res { for i in 0..3 { var b: Q; try two_res(&b); b.p[0] = i as u8 } return Res.Ok }
fn main() -> i32 {
    match use1() { Res.Ok => { return 0 } Res.Err(e) => { return e } } }""",
    "ok_field": """fn rel(b: *B) { if b.own { heap_free(b.p); b.p = null } }
fn main() -> i32 {
    var b: B; if !mk(&b) { return 1 } b.own = false; rel(&b); b.p[0] = 3u8; let r = b.p[0] as i32; b.own = true; rel(&b); return r - 3 }""",
    "ok_global": """var g: i64 = 0
fn rel(b: *B) { if g > 0 { heap_free(b.p); b.p = null } }
fn main() -> i32 {
    var b: B; if !mk(&b) { return 1 } rel(&b); b.p[0] = 3u8; let r = b.p[0] as i32; g = 1; rel(&b); return r - 3 }""",
    "ok_loop": """fn rel(b: *B, k: i64) { for i in 0..k { heap_free(b.p); b.p = null } }
fn main() -> i32 {
    var b: B; if !mk(&b) { return 1 } rel(&b, 0); b.p[0] = 3u8; let r = b.p[0] as i32; rel(&b, 1); return r - 3 }""",
    "ok_nest": """fn rel(b: *B, own: bool) { if own { heap_free(b.p); b.p = null } }
fn rel2(b: *B, own: bool) { rel(b, own) }
fn main() -> i32 {
    var b: B; if !mk(&b) { return 1 } rel2(&b, false); b.p[0] = 3u8; let r = b.p[0] as i32; rel2(&b, true); return r - 3 }""",
    "ok_p_loop": """fn u() -> P { var last: *u8 = null; for i in 0..4 { let p = try one(4); if last != null { heap_free(last) } last = p } return P.Ok(last) }
fn main() -> i32 {
    match u() { P.Ok(p) => { heap_free(p); return 0 } P.Err(e) => { return e } } }""",
    "ok_ptrparam": """fn rel(p: *u8, own: bool) { if own { heap_free(p) } }
fn main() -> i32 {
    let p = heap_alloc(8); if p == null { return 1 } rel(p, false); p[0] = 3u8; let r = p[0] as i32; rel(p, true); return r - 3 }""",
    "ok_result0": """fn rel(b: *B, own: bool) -> i32 { if own { heap_free(b.p) } return 0 }
fn main() -> i32 {
    var b: B; if !mk(&b) { return 1 } if b.own { if rel(&b, b.n == 3) == 0 { heap_free(b.p) } } return 0 }""",
}

# Proven mistakes, with the code of the first error
WRONG = {
    "alloc_leak": ("mem_leak", """fn fill(b: *B, want: bool) { if want { b.p = heap_alloc(16) } }
fn main() -> i32 {
    var b: B; b.p = null; fill(&b, true); return 0 }"""),
    "alloc_neg": ("mem_leak", """fn fill(b: *B, n: i64) { if n <= 0 { return } b.p = heap_alloc(n) }
fn main() -> i32 {
    var b: B; b.p = null; fill(&b, 10); return 0 }"""),
    "dfree": ("mem_double_free", """fn rel(b: *B, own: bool) { if own { heap_free(b.p) } }
fn main() -> i32 {
    var b: B; if !mk(&b) { return 1 } rel(&b, true); rel(&b, true); return 0 }"""),
    "leak": ("mem_leak", """fn rel(b: *B, own: bool) { if own { heap_free(b.p); b.p = null } }
fn main() -> i32 {
    var b: B; if !mk(&b) { return 1 } rel(&b, false); return 0 }"""),
    "m_dfree_b": ("mem_double_free", """fn main() -> i32 {
    var b: Q; if !two(&b) { return 1 } heap_free(b.p); heap_free(b.q); heap_free(b.q); return 0 }"""),
    "m_dfree_s": ("mem_double_free", """fn main() -> i32 {
    var b: Q; if two_status(&b) != 0 { return 1 } heap_free(b.p); heap_free(b.q); heap_free(b.q); return 0 }"""),
    "m_none_b": ("mem_leak", """fn main() -> i32 {
    var b: Q; if !two(&b) { return 1 } return 0 }"""),
    "m_none_s": ("mem_leak", """fn main() -> i32 {
    var b: Q; if two_status(&b) != 0 { return 1 } return 0 }"""),
    "m_p_b": ("mem_leak", """fn main() -> i32 {
    var b: Q; if !two(&b) { return 1 } heap_free(b.p); return 0 }"""),
    "m_p_s": ("mem_leak", """fn main() -> i32 {
    var b: Q; if two_status(&b) != 0 { return 1 } heap_free(b.p); return 0 }"""),
    "m_q_b": ("mem_leak", """fn main() -> i32 {
    var b: Q; if !two(&b) { return 1 } heap_free(b.q); return 0 }"""),
    "m_q_s": ("mem_leak", """fn main() -> i32 {
    var b: Q; if two_status(&b) != 0 { return 1 } heap_free(b.q); return 0 }"""),
    "match": ("mem_leak", """fn main() -> i32 {
    var b: Q; let r = two_res(&b); match r { Res.Ok => { return 0 } Res.Err(e) => { return e } } }"""),
    "match_two": ("mem_leak", """fn main() -> i32 {
    var b: Q; match two_res(&b) { Res.Ok => { heap_free(b.p); return 0 } Res.Err(e) => { return e } } }"""),
    "nested": ("mem_leak", """fn mkw(w: *W) -> bool { if !two(&w.a) { return false } if !two(&w.b) { done(&w.a); return false } return true }
fn main() -> i32 {
    var w: W; if !mkw(&w) { return 1 } done(&w.a); return 0 }"""),
    "null_dfree": ("mem_double_free", """fn rel(b: *B) { if b.p != null { heap_free(b.p) } }
fn main() -> i32 {
    var b: B; if !mk(&b) { return 1 } rel(&b); rel(&b); return 0 }"""),
    "p_both1": ("mem_leak", """fn mk2(b: *Q) -> P { let p = heap_alloc(4); if p == null { return P.Err(1) } let q = heap_alloc(4); if q == null { heap_free(p); return P.Err(1) } b.p = p; return P.Ok(q) }
fn main() -> i32 {
    var b: Q; match mk2(&b) { P.Ok(q) => { heap_free(q); return 0 } P.Err(e) => { return e } } }"""),
    "p_both2": ("mem_leak", """fn mk2(b: *Q) -> P { let p = heap_alloc(4); if p == null { return P.Err(1) } let q = heap_alloc(4); if q == null { heap_free(p); return P.Err(1) } b.p = p; return P.Ok(q) }
fn main() -> i32 {
    var b: Q; match mk2(&b) { P.Ok(q) => { heap_free(b.p); return 0 } P.Err(e) => { return e } } }"""),
    "p_dropres": ("mem_leak", """fn main() -> i32 {
    let _ = one(4); return 0 }"""),
    "p_generic": ("mem_leak", """enum G[T] { Ok(T), Err(i64) }
fn dup[T](v: T) -> G[*T] { let p = heap_alloc(sizeof(T)) as *T; if p == null { return G.Err(1) } *p = v; return G.Ok(p) }
fn main() -> i32 {
    match dup(5i64) { G.Ok(p) => { return 0 } G.Err(e) => { return 1 } } }"""),
    "p_var": ("mem_leak", """fn main() -> i32 {
    var k: *u8 = null; match one(4) { P.Ok(p) => { k = p } P.Err(e) => { return e } } k[0] = 1u8; return 0 }"""),
    "p_wrapvar": ("mem_leak", """fn w1() -> P { let r = one(4); return r }
fn main() -> i32 {
    match w1() { P.Ok(p) => { return 0 } P.Err(e) => { return e } } }"""),
    "r_default": ("mem_leak", """fn main() -> i32 {
    var b: Q; match two_res(&b) { Res.Err(e) => { return 1 } _ => { return 0 } } }"""),
    "r_pay": ("mem_leak", """fn main() -> i32 {
    match one(4) { P.Ok(p) => { p[0] = 1u8; return 0 } P.Err(e) => { return e } } }"""),
    "r_paytry": ("mem_leak", """fn u() -> P { let p = try one(4); let q = try one(4); heap_free(p); return P.Ok(q) }
fn main() -> i32 {
    match u() { P.Ok(p) => { heap_free(p); return 0 } P.Err(e) => { return e } } }"""),
    "r_payuaf": ("mem_uaf", """fn main() -> i32 {
    match one(4) { P.Ok(p) => { heap_free(p); return p[0] as i32 } P.Err(e) => { return e } } }"""),
    "r_swapped": ("mem_leak", """fn main() -> i32 {
    var b: Q; match two_res(&b) { Res.Err(e) => { done(&b); return 1 } _ => { return 0 } } }"""),
    "r_wrap": ("mem_leak", """fn w1(b: *Q) -> Res { return two_res(b) }
fn use1() -> Res { var b: Q; try w1(&b); return Res.Ok }
fn main() -> i32 {
    match use1() { Res.Ok => { return 0 } Res.Err(e) => { return e } } }"""),
    "r_wraptry": ("mem_leak", """fn w1(b: *Q) -> Res { try two_res(b); return Res.Ok }
fn use1() -> Res { var b: Q; try w1(&b); return Res.Ok }
fn main() -> i32 {
    match use1() { Res.Ok => { return 0 } Res.Err(e) => { return e } } }"""),
    "result0": ("mem_double_free", """fn rel(b: *B, own: bool) -> i32 { if own { heap_free(b.p) } return 0 }
fn main() -> i32 {
    var b: B; if !mk(&b) { return 1 } if rel(&b, true) == 0 { heap_free(b.p) } return 0 }"""),
    "try": ("mem_leak", """fn use1() -> Res { var b: Q; try two_res(&b); return Res.Ok }
fn main() -> i32 {
    match use1() { Res.Ok => { return 0 } Res.Err(e) => { return e } } }"""),
    "try_second": ("mem_leak", """fn use1() -> Res { var b: Q; var c: Q; try two_res(&b); try two_res(&c); done(&c); done(&b); return Res.Ok }
fn main() -> i32 {
    match use1() { Res.Ok => { return 0 } Res.Err(e) => { return e } } }"""),
    "uaf": ("mem_uaf", """fn rel(b: *B, own: bool) { if own { heap_free(b.p) } }
fn main() -> i32 {
    var b: B; if !mk(&b) { return 1 } rel(&b, true); b.p[0] = 1u8; return 0 }"""),
}

# A callee stored memory without checking it: the caller's null check must stay
UNCHECKED = {
    "field": """@inline(never)
fn init(b: *B, n: i64) { b.p = heap_alloc(n) }
fn main() -> i32 {
    var b: B; init(&b, 1 << 46); b.p[0] = 1u8; heap_free(b.p); return 0 }""",
    "second_field": """@inline(never)
fn init(b: *Q, n: i64) { b.p = heap_alloc(16); b.p[0] = 1u8; b.q = heap_alloc(n) }
fn main() -> i32 {
    var b: Q; init(&b, 1 << 46); b.q[0] = 1u8; heap_free(b.q); heap_free(b.p); return 0 }""",
    "after_failure": """@inline(never)
fn init(b: *B, n: i64) -> bool { b.p = heap_alloc(n); if b.p == null { return false } return true }
fn main() -> i32 {
    var b: B; let ok = init(&b, 1 << 46); b.p[0] = 1u8; if ok { heap_free(b.p) } return 0 }""",
    "replaced": """@inline(never)
fn init(b: *B, n: i64) { b.p = heap_alloc(16); b.p[0] = 1u8; heap_free(b.p); b.p = heap_alloc(n) }
fn main() -> i32 {
    var b: B; init(&b, 1 << 46); b.p[0] = 1u8; heap_free(b.p); return 0 }""",
    "one_path": """@inline(never)
fn init(b: *B, n: i64) { b.p = heap_alloc(n); if n < 100 { b.p[0] = 1u8 } }
fn main() -> i32 {
    var b: B; init(&b, 1 << 46); b.p[0] = 1u8; heap_free(b.p); return 0 }""",
    "payload": """@inline(never)
fn make(n: i64) -> P { return P.Ok(heap_alloc(n)) }
fn go() -> P { let p = try make(1 << 46); p[0] = 1u8; return P.Ok(p) }
fn main() -> i32 { match go() { P.Ok(p) => { heap_free(p); return 0 } P.Err(e) => { return e } } }""",
}


class CallOwnership(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / "app.fsc"
        self.app = Path(tmp.name) / "app"

    def build(self, body, *opts):
        self.src.write_text(PRELUDE + body + "\n")
        p = subprocess.run([COMPILER, *opts, "-I", ROOT, self.src, "-o", self.app],
                           text=True, capture_output=True, timeout=30)
        out = p.stdout + p.stderr
        self.assertIn(p.returncode, (0, 1), out)
        self.assertNotIn("ficshc error", out)
        return p.returncode, re.findall(r"mem-audit (error|warning).*?\[(mem_\w+)\]", out), out

    def test_sound(self):
        for name, body in SOUND.items():
            for opt in ("-O0", "-O2"):
                with self.subTest(name=name, opt=opt):
                    rc, found, out = self.build(body, opt, "--memory=full")
                    self.assertEqual((rc, found), (0, []), out)
                    p = subprocess.run([self.app], capture_output=True, timeout=10)
                    self.assertEqual(p.returncode, 0, p.stderr)

    def test_null_check_kept(self):
        for name, body in UNCHECKED.items():
            for mode in ("fast", "verified", "strict"):
                with self.subTest(name=name, mode=mode):
                    rc, _, out = self.build(body, "-O2", "--memory=" + mode)
                    self.assertEqual(rc, 0, out)
                    p = subprocess.run([self.app], capture_output=True, timeout=10)
                    self.assertEqual(p.returncode, 134, p.stderr)

    def test_maybe(self):
        for name, body in MAYBE.items():
            with self.subTest(name=name):
                rc, found, out = self.build(body, "--check")
                self.assertEqual(rc, 0, out)
                self.assertEqual({k for k, _ in found}, {"warning"}, out)

    def test_wrong(self):
        for name, (code, body) in WRONG.items():
            with self.subTest(name=name):
                rc, found, out = self.build(body, "--check")
                self.assertEqual(rc, 1, out)
                self.assertIn(("error", code), found, out)


if __name__ == "__main__":
    unittest.main()
