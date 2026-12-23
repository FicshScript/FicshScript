#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Differential soundness and completeness generator for T-dependent statements in the archetype check.

Generates random generic templates mixing T-dependent operations (arithmetic, bitwise, shifts, comparisons,
literal adaptation, mixed operands, field access, indexing, slicing, dereference, calls through T, casts,
compound assignments, T-dependent if/while/for conditions and ranges, defer, array literals, inferred
generic calls, atomics, offsetof, and multi-parameter templates) with code that stores and uses their results.

Two differential oracles:
  * Oracle 1 (no false positives): substitute T with each concrete candidate type (i64, u8, f64, Rec, *Rec,
    *i64, []i64, [4]i64, fn(i64) -> i64, bool, u64) to produce plain non-generic functions and check them with
    `ficshc --check`. Whenever at least one concrete instantiation compiles cleanly, the uninstantiated generic
    template MUST pass `ficshc --check --debug-archetype-state` with rc=0 and zero errors.
  * Oracle 2 (completeness): for every template with a valid concrete instantiation, inject a T-independent
    error (undefined name, wrong arity, concrete type mismatch, or syntax error) after the T-dependent
    statements (or inside a T-dependent control-flow/defer block). The uninstantiated generic template MUST
    fail with rc=1, reporting exactly that error at the injected line with the placeholder note, and passing
    `--debug-archetype-state`.

Usage:
    gen_t_dependent.py <ficshc> [--seed N] [--count N] [--jobs J] [--layouts] [--verbose]
"""

import argparse
import concurrent.futures
import os
import random
import re
import subprocess
import sys
import tempfile

PRELUDE = """\
struct Rec { x: i64, y: i64, flag: bool, next: *Rec, cb: fn(i64) -> i64 }
struct Box[U] { v: U }
fn cb_impl(n: i64) -> i64 { return n + 1 }
fn take_i64(n: i64) -> i64 { return n }
fn take_u8(n: u8) -> i64 { return n as i64 }
fn take_f64(n: f64) -> f64 { return n }
fn take_ptr_i64(p: *i64) -> i64 { return *p }
fn take_two(a: i64, b: i64) -> i64 { return a + b }
fn gen_id[U](x: U) -> U { return x }
fn gen_same[U](a: U, b: U) -> U { return a }
fn gen_deref[U](p: *U) -> U { return *p }
fn gen_slice_len[U](s: []U) -> i64 { return s.len }
fn gen_unbox[U](b: Box[U]) -> U { return b.v }
fn gen_apply[A, B](f: fn(A) -> B, x: A) -> B { return f(x) }
fn gen_two[U](a: U, b: U) -> U { return a }
"""

# Concrete types used to probe whether a generated template has a valid instantiation.
CONCRETE_TYPES = [
    "i64",
    "u8",
    "u64",
    "f64",
    "bool",
    "Rec",
    "*Rec",
    "*i64",
    "[]i64",
    "[4]i64",
    "fn(i64) -> i64",
    "Box[i64]",
]

# T-independent errors injected for Oracle 2: (code_line, expected_msg_substring)
INJECTED_ERRORS = [
    ("let _err_u = nope_injected_ident", "undefined identifier"),
    ("let _err_a = take_two(1)", "wrong number of arguments in function call"),
    ("let _err_ga = gen_two(1)", "wrong number of arguments in generic function call"),
    ('let _err_tm: i64 = "not_an_int"', "type mismatch in variable initializer"),
    ("let = = ;", "expected a name after 'let' or 'var'"),
]

# Statement templates grouped by the concrete families that make them valid, so random combinations frequently
# produce templates with real valid instantiations while also testing cross-family mixes.
# Each entry is (stmt_lines, defined_vars_with_kind) where kind is 'T' or 'U' (unknown) or 'B' (bool) or 'I' (i64).
FAMILIES = {
    "num_int": [
        ("var {v} = a + b", "T"),
        ("var {v} = a - b", "T"),
        ("var {v} = a * b", "T"),
        ("var {v} = a / b", "T"),
        ("var {v} = a % b", "T"),
        ("var {v} = a | b", "T"),
        ("var {v} = a ^ b", "T"),
        ("var {v} = a & b", "T"),
        ("var {v} = a << 1", "T"),
        ("var {v} = a >> 1", "T"),
        ("var {v} = a << b", "T"),
        ("var {v} = -a", "T"),
        ("var {v} = ~a", "T"),
        ("var {v} = a + 1", "T"),
        ("var {v} = 1 + a", "T"),
        ("var {v}: T = 0", "T"),
        ("var {v} = a; {v} += b; {v} += 1", "T"),
        ("var {v} = a; {v} <<= 1", "T"),
        ("var {v} = a > b", "B"),
        ("var {v} = a == 0", "B"),
        ("var {v} = a != b", "B"),
        ("var {v} = a as i64", "I"),
        ("var {v} = 1 as T", "T"),
        ("var {v} = gen_id(a + b)", "T"),
        ("var {v} = [a, b][0]", "T"),
        ("var {v} = [a, 1][1]", "T"),
        ("var {v}: T = a; var _al = @atomic_load(&{v}, relaxed)", "T"),
        ("var {v}: T = a; var _af = @atomic_fetch_add(&{v}, 1, relaxed)", "T"),
    ],
    "num_i64": [
        ("var {v} = a + 1i64", "U"),
        ("var {v} = a - 2i64", "U"),
        ("var {v} = take_i64(a)", "I"),
        ("var {v}: i64 = a", "I"),
        ("var _acc_{v}: i64 = 0; _acc_{v} += a; var {v} = _acc_{v}", "I"),
        ("var {v} = gen_same(a, 1i64)", "U"),
        ("var _sum_{v}: i64 = 0\n    for _i_{v} in 0..a {{ _sum_{v} += _i_{v} }}\n    var {v} = _sum_{v}", "I"),
        ("var {v}: T = a; var _p_{v}: *i64 = &{v}", "T"),
        ("var _arr_{v}: [4]i64 = [1, 2, 3, 4]; var _q_{v} = &_arr_{v}[0] + a; var {v} = _q_{v}[0]", "I"),
        ("var _arr_{v}: [4]i64 = [1, 2, 3, 4]; var _q_{v} = &_arr_{v}[2] - a; var {v} = _q_{v}[0]", "U"),
    ],
    "num_u8": [
        ("var {v} = a + 1u8", "U"),
        ("var {v} = take_u8(a)", "I"),
        ("var {v}: u8 = a", "U"),
        ("var {v}: T = 255", "T"),
        ("var {v} = a as i64", "I"),
    ],
    "num_float": [
        ("var {v} = a + b", "T"),
        ("var {v} = a - b", "T"),
        ("var {v} = a * b", "T"),
        ("var {v} = a / b", "T"),
        ("var {v} = -a", "T"),
        ("var {v} = a + 1.5", "T"),
        ("var {v} = 2.5 * a", "T"),
        ("var {v}: T = 0.5", "T"),
        ("var {v} = a < 1.0", "B"),
        ("var {v} = a == b", "B"),
        ("var {v} = a as i64", "I"),
        ("var {v} = take_f64(a)", "U"),
    ],
    "struct_val": [
        ("var {v} = a.x", "U"),
        ("var {v} = a.x + a.y", "U"),
        ("var {v} = a.x + 1", "U"),
        ("var {v} = a.x > a.y", "B"),
        ("var {v} = a.next.x", "U"),
        ("var {v} = a.cb(1)", "U"),
        ("var {v} = a.x as u64", "U"),
        ("var {v} = take_i64(a.x)", "I"),
        ("var {v} = gen_id(a.x)", "U"),
        ("var {v} = gen_same(a.x, 1i64)", "U"),
        ("var _o_{v} = offsetof(T, x); var {v} = _o_{v}", "I"),
        ("var _s_{v}: i64 = 0\n    for _i_{v} in 0..a.x {{ _s_{v} += _i_{v} }}\n    var {v} = _s_{v}", "I"),
        ("var _m_{v} = a; _m_{v}.x = 7; _m_{v}.y += 1; var {v} = _m_{v}.x", "U"),
        ("var _m_{v} = a; var {v} = take_ptr_i64(&_m_{v}.x)", "I"),
        ("var {v} = [a.x, 2][0]", "U"),
    ],
    "struct_ptr": [
        ("var {v} = a.x", "U"),
        ("var {v} = a[0].x", "U"),
        ("var {v} = (*a).y", "U"),
        ("var {v} = a.next.x", "U"),
        ("var {v} = a.cb(2)", "U"),
        ("var {v} = a == null", "B"),
        ("var {v} = a == b", "B"),
        ("var {v} = a < b", "B"),
        ("var {v} = a - b", "T"),
        ("var {v} = a + 1", "T"),
        ("a.x = 3; var {v} = a.x", "U"),
        ("a.x += 1; var {v} = a.x", "U"),
        ("let _lp_{v} = a; _lp_{v}.x = 4; var {v} = _lp_{v}.x", "U"),
        ("var {v} = gen_deref(a)", "U"),
        ("var {v} = a[0..1].len", "I"),
        ("var _d_{v} = a - b; var {v}: i64 = _d_{v} + 1i64", "I"),
    ],
    "ptr_i64": [
        ("var {v} = *a", "U"),
        ("var {v} = a[0]", "U"),
        ("var {v} = a[0] + 1", "U"),
        ("var {v} = a[0] + *b", "U"),
        ("a[0] = 4; var {v} = a[0]", "U"),
        ("*a = 5; var {v} = *a", "U"),
        ("let _lp_{v} = a; _lp_{v}[0] = 6; *_lp_{v} = 7; var {v} = *_lp_{v}", "U"),
        ("var {v} = a - b", "T"),
        ("var {v}: i64 = a - b", "I"),
        ("var _d_{v} = a - b; var {v} = take_i64(_d_{v})", "I"),
        ("var {v} = a + 1", "T"),
        ("var {v} = a + 1i64", "U"),
        ("var {v} = a == null", "B"),
        ("var {v} = a < b", "B"),
        ("var {v} = a[0..1]", "U"),
        ("var {v} = take_i64(*a)", "I"),
        ("var {v} = take_i64(a[0])", "I"),
        ("var {v} = gen_deref(a)", "U"),
        ("var {v} = @atomic_load(a, acquire)", "U"),
        ("var {v} = @atomic_fetch_add(a, 1, relaxed)", "U"),
    ],
    "slice": [
        ("var {v} = a.len", "U"),
        ("var {v} = a.ptr", "U"),
        ("var {v} = a[0]", "U"),
        ("a[0] = 9; var {v} = a[0]", "U"),
        ("var {v} = a[0..1]", "U"),
        ("var {v} = a[..]", "U"),
        ("var {v} = a[0..]", "U"),
        ("var {v} = a[..1]", "U"),
        ("var {v} = a[..].len", "I"),
        ("var {v} = gen_slice_len(a)", "I"),
        ("var _s_{v}: i64 = 0\n    for _e_{v} in a {{ _s_{v} += _e_{v} }}\n    var {v} = _s_{v}", "I"),
        ("var _s_{v}: i64 = 0\n    for _i_{v}, &_e_{v} in a {{ _s_{v} += _i_{v} + *_e_{v} }}\n    var {v} = _s_{v}", "I"),
    ],
    "array": [
        ("var {v} = a[0]", "U"),
        ("var {v} = a[0..2]", "U"),
        ("var {v} = a[..]", "U"),
        ("var {v} = a[..].len", "I"),
        ("var _s_{v}: i64 = 0\n    for _e_{v} in a {{ _s_{v} += _e_{v} }}\n    var {v} = _s_{v}", "I"),
        ("var _m_{v} = a; _m_{v}[0] = 7; var {v} = _m_{v}[0]", "U"),
    ],
    "fnptr": [
        ("var {v} = a(1)", "U"),
        ("var {v} = a(1) + b(2)", "U"),
        ("var {v} = take_i64(a(3))", "I"),
        ("var {v} = a == null", "B"),
        ("var {v} = a == b", "B"),
        ("var {v} = gen_apply(a, 1i64)", "U"),
        ("var {v} = gen_id(a(4))", "U"),
    ],
    "box": [
        ("var {v} = a.v", "U"),
        ("var {v} = a.v + 1", "U"),
        ("var {v} = gen_unbox(a)", "U"),
        ("var {v} = take_i64(gen_unbox(a))", "I"),
    ],
    "bool_t": [
        ("var {v} = !a", "B"),
        ("var {v} = a && b", "B"),
        ("var {v} = a || b", "B"),
        ("var {v} = a == b", "B"),
        ("var {v} = a == true", "B"),
    ],
}

FAMILY_TO_CONCRETE = {
    "num_int": ["i64", "u8", "u64"],
    "num_i64": ["i64"],
    "num_u8": ["u8"],
    "num_float": ["f64"],
    "struct_val": ["Rec"],
    "struct_ptr": ["*Rec"],
    "ptr_i64": ["*i64"],
    "slice": ["[]i64"],
    "array": ["[4]i64"],
    "fnptr": ["fn(i64) -> i64"],
    "box": ["Box[i64]"],
    "bool_t": ["bool"],
}


def gen_one_template(rng, idx):
    """Return (tmpl_src, concrete_candidates, name_sig) for one generated template.
    Generates 1-param [T](a: T, b: T), pointer-param [T](p: *T, q: *T), and 2-param [T, U](a: T, b: U)
    templates, each with an `#INJECT#` marker for Oracle 2.
    """
    mode_roll = rng.random()
    if mode_roll < 0.12:
        # Pointer-param template: fn tmpl_k[T](p: *T, q: *T)
        ptr_stmts = [
            "var {v} = p.x",
            "var {v} = p[0].x + q.y",
            "p.x = 5; var {v} = p.x",
            "p.x += 1; var {v} = p.x",
            "var {v} = p.next.x",
            "var {v} = p.cb(1)",
            "var {v} = p[0] + q[0]",
            "var {v} = p[0] > q[0]",
            "var {v} = p - q",
            "var {v} = p == q",
            "var {v} = p < q",
            "var {v} = @atomic_load(p, acquire)",
            "var {v} = @atomic_fetch_add(p, 1, relaxed)",
            "var {v} = offsetof(T, x)",
        ]
        # Pick either struct-ptr or int-ptr compatible group
        if rng.random() < 0.5:
            pool = ptr_stmts[:6] + ptr_stmts[8:11] + ptr_stmts[13:]
            cands = [("Rec",)]
        else:
            pool = ptr_stmts[6:13]
            cands = [("i64",), ("u64",)]
        n_stmts = rng.randint(2, 4)
        body_lines = []
        for si in range(n_stmts):
            stmt = rng.choice(pool).format(v=f"v{si}")
            if rng.random() < 0.15:
                body_lines.append("    defer { " + stmt + " }")
            else:
                body_lines.append("    " + stmt)
        body_lines.append("    #INJECT#")
        tmpl = (
            f"fn tmpl_{idx}[T](p: *T, q: *T) -> i64 {{\n"
            + "\n".join(body_lines)
            + "\n    return 0\n}\n"
        )
        return tmpl, cands, f"tmpl_{idx}[T]"

    if mode_roll < 0.24:
        # 2-parameter template: fn tmpl_k[T, U](a: T, b: U)
        pair_kind = rng.choice(["same_int", "ptr_idx", "fn_arg", "struct_int"])
        if pair_kind == "same_int":
            pool = [
                "var {v} = a + b",
                "var {v} = a - b",
                "var {v} = a * b",
                "var {v} = a == b",
                "var {v} = a < b",
                "var {v}: U = a",
                "var {v}: T = b",
                "var {v} = a << b",
                "var {v} = gen_same(a, b)",
            ]
            cands = [("i64", "i64"), ("u8", "u8")]
        elif pair_kind == "ptr_idx":
            pool = [
                "var {v} = a + b",
                "var {v} = a - b",
                "var {v} = a[b]",
                "a[b] = 3; var {v} = a[b]",
                "var {v} = a[0..b]",
                "var {v} = *a + b",
            ]
            cands = [("*i64", "i64"), ("[]i64", "i64")]
        elif pair_kind == "fn_arg":
            pool = [
                "var {v} = a(b)",
                "var {v} = gen_apply(a, b)",
                "var {v} = a(b) + 1",
                "var {v} = a == null",
            ]
            cands = [("fn(i64) -> i64", "i64")]
        else:
            pool = [
                "var {v} = a.x + b",
                "var {v} = a.cb(b)",
                "a.x = b; var {v} = a.x",
                "var {v} = a.x == b",
            ]
            cands = [("Rec", "i64"), ("*Rec", "i64")]
        n_stmts = rng.randint(2, 4)
        body_lines = []
        for si in range(n_stmts):
            stmt = rng.choice(pool).format(v=f"v{si}")
            body_lines.append("    " + stmt)
        body_lines.append("    #INJECT#")
        tmpl = (
            f"fn tmpl_{idx}[T, U](a: T, b: U) -> i64 {{\n"
            + "\n".join(body_lines)
            + "\n    return 0\n}\n"
        )
        return tmpl, cands, f"tmpl_{idx}[T, U]"

    fam_names = sorted(FAMILIES.keys())
    # 80% pick a single family (high chance of valid concrete instantiation); 20% mix two families
    if rng.random() < 0.80:
        f1 = rng.choice(fam_names)
        pool = FAMILIES[f1]
        cands_1 = list(FAMILY_TO_CONCRETE[f1])
        if "i64" not in cands_1:
            cands_1.append("i64")
    else:
        f1, f2 = rng.sample(fam_names, 2)
        pool = FAMILIES[f1] + FAMILIES[f2]
        cands_1 = list(dict.fromkeys(FAMILY_TO_CONCRETE[f1] + FAMILY_TO_CONCRETE[f2] + ["i64", "*Rec", "*i64"]))
    cands = [(c,) for c in cands_1]

    n_stmts = rng.randint(2, 5)
    body_lines = []
    defined = []  # list of (var_name, kind)

    for si in range(n_stmts):
        vname = f"v{si}"
        tpl, kind = rng.choice(pool)
        stmt = tpl.format(v=vname)
        wrap_roll = rng.random()
        if wrap_roll < 0.12:
            body_lines.append("    defer { " + stmt.replace("\n", "; ") + " }")
        elif wrap_roll < 0.22 and f1 in ("num_int", "num_i64", "num_u8", "num_float", "struct_ptr", "ptr_i64"):
            body_lines.append(f"    if a == b {{ {stmt.replace(chr(10), '; ')} }}")
        elif wrap_roll < 0.30 and f1 in ("num_int", "num_i64", "num_u8", "num_float", "struct_ptr", "ptr_i64"):
            body_lines.append(f"    while a < b {{ {stmt.replace(chr(10), '; ')}; break }}")
        else:
            body_lines.append("    " + stmt)
            defined.append((vname, kind))

    if defined:
        lv, lk = rng.choice(defined)
        if lk == "T":
            body_lines.append(f"    let _use = gen_id({lv})")
        elif lk == "U":
            body_lines.append(f"    let _use = {lv}")
        elif lk == "B":
            body_lines.append(f"    if {lv} {{ let _ok = 1 }}")
        elif lk == "I":
            body_lines.append(f"    let _use: i64 = {lv} + 1")

    inject_kind = rng.choice([0, 0, 0, 1, 2, 3])
    if inject_kind == 1 and f1 in ("num_int", "num_i64", "num_u8", "num_float", "struct_ptr", "ptr_i64"):
        body_lines.append("    if a == b {")
        body_lines.append("        #INJECT#")
        body_lines.append("    }")
    elif inject_kind == 2 and f1 in ("num_int", "num_i64", "num_u8", "num_float", "struct_ptr", "ptr_i64"):
        body_lines.append("    while a != b {")
        body_lines.append("        #INJECT#")
        body_lines.append("        break")
        body_lines.append("    }")
    elif inject_kind == 3:
        body_lines.append("    defer {")
        body_lines.append("        #INJECT#")
        body_lines.append("    }")
    else:
        body_lines.append("    #INJECT#")

    if rng.random() < 0.5:
        ret_ty = "T"
        ret_stmt = "    return a"
    else:
        ret_ty = "i64"
        ret_stmt = "    return 0"

    tmpl = (
        f"fn tmpl_{idx}[T](a: T, b: T) -> {ret_ty} {{\n"
        + "\n".join(body_lines)
        + "\n"
        + ret_stmt
        + "\n}\n"
    )
    return tmpl, cands, f"tmpl_{idx}[T]"


def subst_concrete(tmpl, ctypes, idx):
    """Turn generic template into a plain non-generic function with T (and U) replaced by concrete types."""
    s = tmpl.replace("#INJECT#", "let _noop_ok: i64 = 1")
    if len(ctypes) == 2:
        s = s.replace(f"fn tmpl_{idx}[T, U]", f"fn conc_{idx}")
        s = re.sub(r"\bT\b", ctypes[0], s)
        s = re.sub(r"\bU\b", ctypes[1], s)
    else:
        s = s.replace(f"fn tmpl_{idx}[T]", f"fn conc_{idx}")
        s = re.sub(r"\bT\b", ctypes[0], s)
    return s


def run_ficshc(ficshc, args, path):
    return subprocess.run([ficshc] + args + [path], capture_output=True, text=True, timeout=15)


def parse_errors(stderr):
    errs, notes, partly = [], [], []
    for ln in stderr.splitlines():
        m = re.match(r"ficshc error \[[^:\]]+:(\d+):\d+\]: (.*)$", ln)
        if m:
            errs.append((int(m.group(1)), re.sub(r" \(near '.*'\)$", "", m.group(2))))
        elif ln.startswith("note: "):
            notes.append(ln)
        elif "partly checked" in ln:
            partly.append(ln)
    return errs, notes, partly


def check_batch(ficshc, batch_items, check_layouts, tmpdir):
    """Evaluate a batch of generated templates. Returns stats dict + list of failure strings."""
    stats = {
        "generated": len(batch_items),
        "concrete_valid": 0,
        "concrete_invalid": 0,
        "oracle1_pass": 0,
        "oracle1_fail": 0,
        "oracle1_partly": 0,
        "oracle2_pass": 0,
        "oracle2_fail": 0,
        "layout_pass": 0,
        "layout_fail": 0,
    }
    failures = []
    p = os.path.join(tmpdir, f"prog_{os.getpid()}_{batch_items[0][0]}.fsc")

    for idx, tmpl, cands, name_sig, err_code, err_sub in batch_items:
        # 1. Probe concrete instantiations as plain non-generic functions (no archetype check runs)
        valid_c = None
        for ct in cands:
            src = PRELUDE + subst_concrete(tmpl, ct, idx) + "fn main() -> i64 { return 0 }\n"
            with open(p, "w") as f:
                f.write(src)
            r = run_ficshc(ficshc, ["--check"], p)
            if r.returncode == 0:
                valid_c = ct
                break

        if valid_c is None:
            stats["concrete_invalid"] += 1
            continue

        stats["concrete_valid"] += 1

        # 2. Oracle 1: uninstantiated generic template MUST pass archetype check with rc=0
        clean_src = PRELUDE + tmpl.replace("#INJECT#", "let _noop_ok: i64 = 1") + "fn main() -> i64 { return 0 }\n"
        with open(p, "w") as f:
            f.write(clean_src)
        r1 = run_ficshc(ficshc, ["--check", "--debug-archetype-state", "--debug-archetype-report"], p)
        e1, n1, pt1 = parse_errors(r1.stderr)
        if r1.returncode != 0 or e1 or "left compiler state changed" in r1.stderr:
            stats["oracle1_fail"] += 1
            failures.append(
                f"ORACLE 1 FALSE POSITIVE (idx={idx}, valid for {valid_c}, rc={r1.returncode}):\n"
                f"--- template ---\n{tmpl}--- stderr ---\n{r1.stderr}"
            )
            continue
        stats["oracle1_pass"] += 1
        if pt1:
            stats["oracle1_partly"] += 1

        # 3. Oracle 2: inject T-independent error -> MUST report exactly that error on the injected line
        inj_src = PRELUDE + tmpl.replace("#INJECT#", err_code) + "fn main() -> i64 { return 0 }\n"
        inj_line = None
        for lno, ln in enumerate(inj_src.splitlines(), 1):
            if err_code in ln:
                inj_line = lno
                break
        with open(p, "w") as f:
            f.write(inj_src)
        r2 = run_ficshc(ficshc, ["--check", "--debug-archetype-state"], p)
        e2, n2, _ = parse_errors(r2.stderr)
        ok2 = (
            r2.returncode == 1
            and "left compiler state changed" not in r2.stderr
            and len(e2) == 1
            and e2[0][0] == inj_line
            and err_sub in e2[0][1]
            and any(f"in generic template {name_sig}, checked with placeholder types" in nt for nt in n2)
        )
        if not ok2:
            stats["oracle2_fail"] += 1
            failures.append(
                f"ORACLE 2 MISS (idx={idx}, valid for {valid_c}, expected line {inj_line} '{err_sub}', got rc={r2.returncode} errs={e2} notes={n2}):\n"
                f"--- template ---\n{inj_src}--- stderr ---\n{r2.stderr}"
            )
            continue
        stats["oracle2_pass"] += 1

        # 4. Optional layout check (1 and 64)
        if check_layouts:
            for lay in ("--debug-archetype-layout=1", "--debug-archetype-layout=64"):
                rl = run_ficshc(ficshc, ["--check", "--debug-archetype-state", lay], p)
                el, _, _ = parse_errors(rl.stderr)
                if rl.returncode != 1 or el != e2 or "left compiler state changed" in rl.stderr:
                    stats["layout_fail"] += 1
                    failures.append(
                        f"LAYOUT DIFF (idx={idx}, {lay}, rc={rl.returncode}, errs={el} vs {e2}):\n{rl.stderr}"
                    )
                else:
                    stats["layout_pass"] += 1

    try:
        os.unlink(p)
    except OSError:
        pass
    return stats, failures


def main():
    ap = argparse.ArgumentParser(description="Differential soundness & completeness fuzzer for T-dependent archetype check")
    ap.add_argument("ficshc", help="path to ficshc compiler")
    ap.add_argument("--seed", type=int, default=20261209, help="PRNG seed")
    ap.add_argument("--count", type=int, default=60, help="number of templates to generate")
    ap.add_argument("--jobs", type=int, default=4, help="parallel workers")
    ap.add_argument("--layouts", action="store_true", help="also check --debug-archetype-layout=1 and 64")
    ap.add_argument("--verbose", action="store_true", help="print summary details")
    args = ap.parse_args()

    rng = random.Random(args.seed)
    items = []
    for i in range(args.count):
        tmpl, cands, name_sig = gen_one_template(rng, i)
        err_code, err_sub = INJECTED_ERRORS[i % len(INJECTED_ERRORS)]
        items.append((i, tmpl, cands, name_sig, err_code, err_sub))

    # Split into chunks across workers
    nworkers = max(1, min(args.jobs, len(items)))
    chunks = [items[i::nworkers] for i in range(nworkers)]
    totals = {}
    all_failures = []

    with tempfile.TemporaryDirectory(prefix="ficsh_gen_td_") as td:
        if nworkers == 1:
            st, fl = check_batch(args.ficshc, chunks[0], args.layouts, td)
            totals = st
            all_failures = fl
        else:
            with concurrent.futures.ProcessPoolExecutor(max_workers=nworkers) as ex:
                futs = [ex.submit(check_batch, args.ficshc, ch, args.layouts, td) for ch in chunks if ch]
                for fut in concurrent.futures.as_completed(futs):
                    st, fl = fut.result()
                    for k, v in st.items():
                        totals[k] = totals.get(k, 0) + v
                    all_failures.extend(fl)

    if all_failures:
        print(f"FAIL: gen_t_dependent (seed={args.seed}, count={args.count}): {len(all_failures)} failure(s)")
        for f in all_failures[:10]:
            print(f)
        if len(all_failures) > 10:
            print(f"... and {len(all_failures) - 10} more failure(s)")
        sys.exit(1)

    if totals.get("concrete_valid", 0) == 0:
        print("FAIL: gen_t_dependent produced 0 concrete-valid templates")
        sys.exit(1)

    print(
        f"  ok: gen_t_dependent (seed={args.seed}, generated={totals['generated']}, "
        f"concrete_valid={totals['concrete_valid']}, oracle1_pass={totals['oracle1_pass']}/{totals['concrete_valid']} "
        f"[partly={totals['oracle1_partly']}], oracle2_pass={totals['oracle2_pass']}/{totals['concrete_valid']}"
        + (f", layouts_pass={totals['layout_pass']}" if args.layouts else "")
        + ")"
    )


if __name__ == "__main__":
    main()
