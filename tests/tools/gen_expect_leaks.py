#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Generate valid programs that probe how an expected type flows into an expression.

An annotation such as `let c: [2]i64 = E` hands the expected type `[2]i64` to the expression `E`. The expected type
describes the value of the *whole* expression, so it must reach an array literal only when the literal is the whole
expression (or an element or argument that has its own expectation), never when the literal is the base of a postfix
(`[[1, 2], [3, 4]][1]`, `([..])[1]`, `S { .. }.a`, `[f, g][0]()`, ...).

Every case is `<producer> x <context>`: a producer is an expression whose value is the 2-element array `[3, 4]`, a
context is a place that expects that array type (let, var, assignment, return, call argument, struct field, array
element, assignment to an element or a field, explicit generic argument). Each case is one function that returns 0
when the value is right, so the whole program compiles with no error and exits 0 when no expectation leaks.

With --control every case is emitted without its annotation (`let c = E`), which finds the producers that are not
valid on their own, so a failure of the annotated program can be told apart from a bad producer.

Usage:
    gen_expect_leaks.py [--elem i64|u8] [--control] [--random N [--seed S]] [-o out.fsc]
Compile with `--max-errors=0` to list every failing case; each case function names its producer and context.
"""

import argparse
import sys


def producers(elem):
    """(name, prelude statements, expression). Every expression evaluates to the array [3, 4] of `elem`."""
    L = (lambda n: f"{n}u8") if elem == "u8" else (lambda n: f"{n}")
    one, two, three, four, five, six, seven, eight = (L(n) for n in range(1, 9))
    T = f"[2]{elem}"
    mk12, mk34 = f"mk12_{elem}", f"mk34_{elem}"
    ps = [
        ("lit", [], f"[{three}, {four}]"),
        ("paren_lit", [], f"([{three}, {four}])"),
        ("paren2_lit", [], f"(([{three}, {four}]))"),
        ("lit_idx", [], f"[[{one}, {two}], [{three}, {four}]][1]"),
        ("lit_idx3", [], f"[[{one}, {two}], [{three}, {four}], [{five}, {six}]][1]"),
        ("lit_idx_first", [], f"[[{three}, {four}], [{five}, {six}]][0]"),
        ("lit_idx_single", [], f"[[{three}, {four}]][0]"),
        ("paren_lit_idx", [], f"([[{one}, {two}], [{three}, {four}]])[1]"),
        ("paren2_lit_idx", [], f"(([[{one}, {two}], [{three}, {four}]]))[1]"),
        ("lit_idx_expr", [], f"[[{one}, {two}], [{three}, {four}]][1 + 0]"),
        ("lit_idx_lit", [], f"[[{one}, {two}], [{three}, {four}]][[0, 1][1]]"),
        ("lit3_idx_idx", [], f"[[[{one}, {two}], [{three}, {four}]], [[{five}, {six}], [{seven}, {eight}]]][0][1]"),
        ("lit_call_elems", [], f"[{mk12}(), {mk34}()][1]"),
        ("lit_call_single", [], f"[{mk34}()][0]"),
        ("lit_mixed_elems", [], f"[[{one}, {two}], {mk34}()][1]"),
        ("paren_lit_call_elems", [], f"([{mk12}(), {mk34}()])[1]"),
        ("lit_fnptr_call", [], f"[{mk12}, {mk34}][1]()"),
        ("paren_lit_fnptr_call", [], f"([{mk12}, {mk34}])[1]()"),
        ("call", [], f"{mk34}()"),
        ("paren_call", [], f"({mk34}())"),
        ("call_grid_idx", [], f"mk_grid_{elem}()[1]"),
        ("call_grid_paren_idx", [], f"(mk_grid_{elem}())[1]"),
        ("struct_field", [], f"Holder_{elem} {{ a: [{three}, {four}], n: 0 }}.a"),
        ("struct_field_lit_idx", [], f"Holder_{elem} {{ a: [[{one}, {two}], [{three}, {four}]][1], n: 0 }}.a"),
        ("paren_struct_field", [], f"(Holder_{elem} {{ a: [{three}, {four}], n: 0 }}).a"),
        ("struct_grid_idx", [], f"Grid_{elem} {{ rows: [[{one}, {two}], [{three}, {four}]] }}.rows[1]"),
        ("paren_struct_grid_idx", [], f"(Grid_{elem} {{ rows: [[{one}, {two}], [{three}, {four}]] }}).rows[1]"),
        ("generic_explicit", [], f"ident[{T}]([{three}, {four}])"),
        ("generic_explicit_lit_idx", [], f"ident[{T}]([[{one}, {two}], [{three}, {four}]][1])"),
        ("generic_inferred_call", [], f"ident({mk34}())"),
        ("generic_inferred_lit_idx", [], f"ident([[{one}, {two}], [{three}, {four}]][1])"),
        ("generic_inferred_lit_call_elems", [], f"ident([{mk12}(), {mk34}()][1])"),
        ("generic_inferred_lit", [], f"ident([{three}, {four}])"),
        ("generic_inferred_paren_lit", [], f"ident(([{three}, {four}]))"),
        ("generic_struct_field", [], f"Box[{T}] {{ v: [{three}, {four}] }}.v"),
        ("generic_struct_field_lit_idx", [], f"Box[{T}] {{ v: [[{one}, {two}], [{three}, {four}]][1] }}.v"),
        ("cast_lit", [], f"[{three}, {four}] as {T}"),
        ("cast_lit_idx", [], f"[[{one}, {two}], [{three}, {four}]][1] as {T}"),
        ("paren_cast_lit", [], f"([{three}, {four}] as {T})"),
        ("local_idx", [f"let grid = [[{one}, {two}], [{three}, {four}]]"], "grid[1]"),
        ("local_paren_idx", [f"let grid = [[{one}, {two}], [{three}, {four}]]"], "(grid)[1]"),
        ("local_idx_lit", [f"let grid = [[{one}, {two}], [{three}, {four}]]"], "grid[[0, 1][1]]"),
        ("local_deref_addr", [f"var row: {T} = [{three}, {four}]"], f"*((&row) as *{T})"),
        ("local_deref_ptr_idx", [f"var rows: [2]{T} = [[{one}, {two}], [{three}, {four}]]", f"let rp = (&rows[0]) as *{T}"], "rp[1]"),
    ]
    return ps


def random_producers(elem, count, seed):
    """Random nests of postfix wrappers around array-valued expressions, all evaluating to [3, 4]."""
    import random
    rng = random.Random(seed)
    L = (lambda n: f"{n}u8") if elem == "u8" else (lambda n: f"{n}")
    T = f"[2]{elem}"
    mk12, mk34 = f"mk12_{elem}", f"mk34_{elem}"

    def leaf():
        return rng.choice([f"[{L(3)}, {L(4)}]", f"{mk34}()", f"[{L(3)}, {L(4)}]"])

    def filler():
        return rng.choice([f"[{L(1)}, {L(2)}]", f"{mk12}()"])

    def wrap(e, depth):
        if depth == 0:
            return e
        kind = rng.randrange(12)
        if kind == 0:
            r = f"[{filler()}, {e}][1]"
        elif kind == 1:
            r = f"[{e}, {filler()}][0]"
        elif kind == 2:
            r = f"([{e}])[0]"
        elif kind == 3:
            r = f"({e})"
        elif kind == 4:
            r = f"ident({e})"
        elif kind == 5:
            r = f"ident[{T}]({e})"
        elif kind == 6:
            r = f"Holder_{elem} {{ a: {e}, n: 0 }}.a"
        elif kind == 7:
            r = f"(Holder_{elem} {{ a: {e}, n: 0 }}).a"
        elif kind == 8:
            r = f"[[{L(1)}, {L(2)}], {e}][[0, 1][1]]"
        elif kind == 9:
            r = f"Box[{T}] {{ v: {e} }}.v"
        elif kind == 10:
            r = f"({e}) as {T}"
        else:
            r = f"[{e}][0]"
        return wrap(r, depth - 1)

    out = []
    seen = set()
    while len(out) < count:
        e = wrap(leaf(), rng.randrange(1, 4))
        if e in seen:
            continue
        seen.add(e)
        out.append((f"rand{len(out)}", [], e))
    return out


def contexts(elem):
    """(name, builder). builder(E, pre, k) -> function text for case number k (the case function is `t_<k>`)."""
    T = f"[2]{elem}"
    L = (lambda n: f"{n}u8") if elem == "u8" else (lambda n: f"{n}")
    ok = f"c[0] == {L(3)} && c[1] == {L(4)}"

    def fn(k, name, body):
        return f"fn t_{k}() -> i64 {{  // {name}\n{body}\n    return {k + 1}\n}}\n"

    def mk(pre, lines, check):
        out = [f"    {p}" for p in pre] + [f"    {l}" for l in lines]
        out.append(f"    if {check} {{ return 0 }}")
        return "\n".join(out)

    cs = []
    cs.append(("let", lambda E, pre, k, n: fn(k, n, mk(pre, [f"let c: {T} = {E}"], ok))))
    cs.append(("var", lambda E, pre, k, n: fn(k, n, mk(pre, [f"var c: {T} = {E}"], ok))))
    cs.append(("assign", lambda E, pre, k, n: fn(k, n, mk(pre, [f"var c: {T}", f"c = {E}"], ok))))
    cs.append(("reassign", lambda E, pre, k, n: fn(k, n, mk(pre, [f"var c: {T} = [{L(0)}, {L(0)}]", f"c = {E}"], ok))))
    cs.append(("elem_assign", lambda E, pre, k, n: fn(k, n, mk(pre, [f"var m: [2]{T}", f"m[1] = {E}", "let c = m[1]"], ok))))
    cs.append(("field_assign", lambda E, pre, k, n: fn(k, n, mk(pre, [f"var h: Holder_{elem}", f"h.a = {E}", "let c = h.a"], ok))))
    cs.append(("arg", lambda E, pre, k, n: fn(k, n, mk(pre, [f"let c = take_{elem}({E})"], "c == 34"))))
    cs.append(("arg_generic_explicit", lambda E, pre, k, n: fn(k, n, mk(pre, [f"let c = take_g[{T}]({E})"], "c == 34"))))
    cs.append(("struct_field_init", lambda E, pre, k, n: fn(k, n, mk(pre, [f"let h = Holder_{elem} {{ a: {E}, n: 0 }}", "let c = h.a"], ok))))
    cs.append(("arg_fnptr", lambda E, pre, k, n: fn(k, n, mk(pre, [f"let fp: fn({T}) -> i64 = take_{elem}", f"let c = fp({E})"], "c == 34"))))
    cs.append(("array_elem_both", lambda E, pre, k, n: fn(k, n, mk(pre, [f"let m: [2]{T} = [{E}, {E}]", "let c = m[1]"], ok))))
    cs.append(("array_elem_after_lit", lambda E, pre, k, n: fn(k, n, mk(pre, [f"let m: [2]{T} = [[{L(1)}, {L(2)}], {E}]", "let c = m[1]"], ok))))
    cs.append(("array_elem_before_lit", lambda E, pre, k, n: fn(k, n, mk(pre, [f"let m: [2]{T} = [{E}, [{L(1)}, {L(2)}]]", "let c = m[0]"], ok))))
    cs.append(("return", lambda E, pre, k, n: (
        f"fn r_{k}() -> {T} {{\n" + "\n".join(f"    {p}" for p in pre) + f"\n    return {E}\n}}\n"
        + fn(k, n, f"    let c = r_{k}()\n    if {ok} {{ return 0 }}"))))
    cs.append(("return_in_loop", lambda E, pre, k, n: (
        f"fn r_{k}() -> {T} {{\n" + "\n".join(f"    {p}" for p in pre)
        + f"\n    var i: i64 = 0\n    while i < 3 {{\n        if i == 1 {{ return {E} }}\n        i += 1\n    }}\n    return [{L(0)}, {L(0)}]\n}}\n"
        + fn(k, n, f"    let c = r_{k}()\n    if {ok} {{ return 0 }}"))))
    return cs


def generate(elem, control, nrandom, seed):
    out = []
    emit = out.append
    emit(f"// Generated by tests/tools/gen_expect_leaks.py --elem {elem}{' --control' if control else ''}")
    emit(f"struct Holder_{elem} {{ a: [2]{elem}, n: i64 }}")
    emit(f"struct Grid_{elem} {{ rows: [2][2]{elem} }}")
    emit("struct Box[T] { v: T }")
    L = (lambda n: f"{n}u8") if elem == "u8" else (lambda n: f"{n}")
    emit(f"fn mk12_{elem}() -> [2]{elem} {{ return [{L(1)}, {L(2)}] }}")
    emit(f"fn mk34_{elem}() -> [2]{elem} {{ return [{L(3)}, {L(4)}] }}")
    emit(f"fn mk_grid_{elem}() -> [2][2]{elem} {{ return [[{L(1)}, {L(2)}], [{L(3)}, {L(4)}]] }}")
    emit(f"fn take_{elem}(a: [2]{elem}) -> i64 {{ return (a[0] as i64) * 10 + (a[1] as i64) }}")
    emit("fn take_g[T](a: T) -> i64 { return (a[0] as i64) * 10 + (a[1] as i64) }")
    emit("fn ident[T](x: T) -> T { return x }")
    emit("")
    cases = []
    ctxs = contexts(elem)
    for pn, pre, E in producers(elem):
        for cn, build in ctxs:
            cases.append((pn, cn, pre, E, build))
    for i, (pn, pre, E) in enumerate(random_producers(elem, nrandom, seed)):
        # Each random producer goes into every context: the context decides who hands out the expected type.
        for cn, build in ctxs:
            cases.append((pn, cn, pre, E, build))
    for k, (pn, cn, pre, E, build) in enumerate(cases):
        name = f"{pn} x {cn}"
        if control:
            # `let c = E` is the whole context; only the producer is under test.
            text = f"fn t_{k}() -> i64 {{  // {name} (control)\n"
            text += "".join(f"    {p}\n" for p in pre)
            text += f"    let c = {E}\n    return 0 * take_{elem}(c)\n}}\n"
            emit(text)
        else:
            emit(build(E, pre, k, name))
    emit("fn main() -> i64 {")
    emit("    var fails: i64 = 0")
    for k in range(len(cases)):
        emit(f"    if t_{k}() != 0 {{ fails += 1 }}")
    emit("    return fails")
    emit("}")
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--elem", choices=["i64", "u8"], default="i64")
    ap.add_argument("--control", action="store_true")
    ap.add_argument("--random", type=int, default=0, help="also generate this many random postfix nests (deterministic for --seed)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("-o", "--output")
    a = ap.parse_args()
    text = generate(a.elem, a.control, a.random, a.seed)
    if a.output:
        with open(a.output, "w") as f:
            f.write(text)
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
