#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Differential test of the stale-view pass.

Generates programs that take slices of Vecs and then free, grow, swap, move or
reset the Vecs, directly and through helpers. Each program is run without the
static audit under --memory=strict, which traps on every access to a freed
buffer. Then:
  - a program that traps must have a diagnostic, unless the buffer changed
    owner through a helper or a branch (the pass does not follow it there)
  - a program with a definite stale-view error must trap
Every generated statement runs, so both directions are exact.
"""
import argparse
import os
import random
import re
import subprocess
import sys
import tempfile

PRELUDE = """import std.collections
struct Two { a: Vec[i64], b: Vec[i64] }
@inline(never) fn fill(v: *Vec[i64]) { vec_init(v, 4)
 vec_push(v, 7) }
@inline(never) fn grow(v: *Vec[i64]) { for i in 0..9 { vec_push(v, i) } }
@inline(never) fn drop1(v: *Vec[i64]) { vec_free(v) }
@inline(never) fn drop_if(v: *Vec[i64], c: i64) { if c > 0 { drop1(v) } }
@inline(never) fn regrow(v: *Vec[i64]) { vec_free(v)
 fill(v) }
@inline(never) fn swap(x: *Vec[i64], y: *Vec[i64]) { let t = *x
 *x = *y
 *y = t }
@inline(never) fn take(v: *Vec[i64]) -> Vec[i64] { let t = *v
 v.data = null as *i64
 v.len = 0
 v.cap = 0
 return t }
@inline(never) fn view(v: *Vec[i64]) -> []i64 { return vec_slice(v) }
@inline(never) fn same(s: []i64) -> []i64 { return s }
@inline(never) fn at(v: *Vec[i64]) -> *i64 { if v.len == 0 { return null }
 return v.data }
@inline(never) fn first(s: []i64) -> i64 { return s[0] }
@inline(never) fn drop_two(t: *Two) { vec_free(&t.a)
 vec_free(&t.b) }
"""


class Gen:
    def __init__(self, seed):
        self.r = random.Random(seed)
        self.n = 0
        self.out = []

    def line(self, s, ind=1):
        self.out.append(" " * ind + s)

    def build(self):
        r = self.r
        vecs = ["v0", "v1", "t.a", "t.b"]
        self.line("var v0: Vec[i64]")
        self.line("var v1: Vec[i64]")
        self.line("var t: Two")
        self.line("var r: i64 = 0")
        for v in vecs:
            self.line(f"fill(&{v})")
        views = []
        for _ in range(r.randint(3, 9)):
            ind = 1
            branch = r.random() < 0.2
            if branch:
                self.line("if argc > 0 {")
                ind = 2
            v, w = r.sample(vecs, 2)
            k = r.randrange(12)
            if k <= 3 or not views:
                i = self.n
                self.n += 1
                ref = f"&{v}"
                expr = r.choice([f"vec_slice({ref})", f"view({ref})", f"same(view({ref}))", f"{v}.data[0..{v}.len]"])
                if branch:
                    self.out.pop()
                self.line(f"var s{i} = {expr}")
                views.append(i)
                continue
            if k == 4:
                self.line(f"drop1(&{v})", ind)
                self.line(f"fill(&{v})", ind)
            elif k == 5:
                self.line(f"swap(&{v}, &{w})", ind)
            elif k == 6:
                self.line(f"regrow(&{v})", ind)
            elif k == 7:
                self.line(f"let m{self.n} = {v}", ind)
                self.line(f"{v} = {w}", ind)
                self.line(f"{w} = m{self.n}", ind)
                self.n += 1
            elif k == 8:
                self.line(r.choice([f"vec_push(&{v}, 1)", f"grow(&{v})"]), ind)
            elif k == 9:
                self.line(f"var m{self.n} = take(&{v})", ind)
                if r.random() < 0.5:
                    self.line(f"vec_free(&m{self.n})", ind)
                self.line(f"fill(&{v})", ind)
                self.n += 1
            elif k == 10:
                self.line(f"drop_if(&{v}, argc)", ind)
                self.line(f"fill(&{v})", ind)
            else:
                self.line("drop_two(&t)", ind)
                self.line("fill(&t.a)", ind)
                self.line("fill(&t.b)", ind)
            if branch:
                self.line("}")
        s = r.choice(views)
        self.line(r.choice([f"if s{s}.len > 0 {{ r += s{s}[0] }}", f"if s{s}.len > 0 {{ r += first(s{s}) }}"]))
        self.line("return r & 1")
        return PRELUDE + "fn main(argc: i64, argv: **u8) -> i64 {\n" + "\n".join(self.out) + "\n}\n"


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout + p.stderr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ficshc")
    ap.add_argument("--count", type=int, default=150)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--keep", help="directory for failing programs")
    a = ap.parse_args()
    bad = traps = errors = warns = 0
    missed = []
    with tempfile.TemporaryDirectory() as d:
        src, exe = os.path.join(d, "p.fsc"), os.path.join(d, "p")
        for seed in range(a.seed, a.seed + a.count):
            text = Gen(seed).build()
            with open(src, "w") as f:
                f.write(text)
            _, diag = run([a.ficshc, "--check", src])
            rc, out = run([a.ficshc, "--no-mem-audit", "--memory=strict", src, "-o", exe])
            if rc != 0 or "ficshc error" in diag:
                print(f"seed {seed}: does not compile\n{out}{diag}")
                bad += 1
                continue
            rc, _ = run([exe])
            trapped = rc not in (0, 1)
            uaf = [l for l in diag.splitlines() if "[mem_uaf]" in l]
            err = any("definite use of a stale" in l for l in uaf)
            warn = any("potential use of a stale" in l for l in uaf)
            traps += trapped
            errors += err
            warns += warn
            why = None
            if trapped and not uaf and not re.search(r"swap\(&|take\(&| = m\d", text[len(PRELUDE):]):
                # A buffer replaced on one branch only is not followed past the join
                missed.append(seed)
            elif err and not trapped:
                why = "has a definite error but does not trap"
            if why:
                bad += 1
                print(f"seed {seed}: {why}\n{diag}")
                if a.keep:
                    os.makedirs(a.keep, exist_ok=True)
                    with open(os.path.join(a.keep, f"{seed}.fsc"), "w") as f:
                        f.write(text)
    print(f"stale views: {a.count} programs, {traps} trap, {errors} errors, {warns} warnings, "
          f"{len(missed)} missed, {bad} failures")
    if len(missed) > 1 + a.count // 200:
        print(f"too many stale uses without a diagnostic: seeds {missed}")
        bad += 1
    if a.count >= 100 and (traps == 0 or errors == 0 or traps == a.count):
        print("the generator no longer covers both outcomes")
        bad += 1
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
