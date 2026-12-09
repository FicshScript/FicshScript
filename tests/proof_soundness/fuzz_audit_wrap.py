#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Randomized transfer-function harness for the static auditor's integer intervals (in the style of Agni).

The auditor reasons about integers as intervals, but the machine wraps (D1: overflow is a violation that `fast`
does not trap on, so a wrapped result must always be treated as possible). This tool generates small programs
that apply random operations (+ - * unary - ~ << >> & | ^ / %, casts) to random-width integers (i8..u64) with
inputs near the type boundaries, then use the results as indices into slices and local arrays, in guards that
dominate an index, and as loop induction variables.

Oracle: each program is built twice at the same -O level and --memory mode, once with proofs on (the default)
and once with --no-proof-elision, and run on a list of boundary-value inputs. The two builds must behave
identically (exit status and output). A run that does not trap where the reference traps means an unsound
proof deleted a bounds check. A run that traps where the reference does not is reported too (a false trap).
Any exit status other than 0 and 134 (a trap) is reported as a crash.

  python3 tests/proof_soundness/fuzz_audit_wrap.py --ficshc build/ficshc --seeds 24
  python3 tests/proof_soundness/fuzz_audit_wrap.py --seeds 2000 --seed-offset 1000 --jobs 4 --keep /tmp/wrapfail
  python3 tests/proof_soundness/fuzz_audit_wrap.py --seed 17 --print     # show program 17 and its cases

With --check-o0 the reference is also built at -O0 and compared. A mismatch between the two references is an
optimizer or code generation difference, not an auditor proof: it is reported as OPT-HOLE (the optimized build does
not trap where -O0 does), OPT-FALSE-TRAP or OPT-MISMATCH and counts as a failure.

Besides the classic shapes the generator adds, from a second random stream, narrow index operands without `as i64`
(an Add that wraps at its own width feeding a bounds check), pointer arithmetic, struct fields, lockstep counters
and `i + b` with a bounded `b`; --classic leaves those out and reproduces the original programs for a seed.
"""

import argparse
import concurrent.futures
import os
import random
import re
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

LITERAL_RE = re.compile(r"^\(*-?\d+[iu]\d+\)*$")

# name -> (bits, signed)
TYPES = {
    "i8": (8, True), "u8": (8, False),
    "i16": (16, True), "u16": (16, False),
    "i32": (32, True), "u32": (32, False),
    "i64": (64, True), "u64": (64, False),
}
TYPE_NAMES = list(TYPES)
# weights: 64-bit types dominate real code, narrow ones are where wrap is easiest to hit
TYPE_WEIGHTS = [2, 2, 2, 2, 4, 3, 8, 4]


def tmin(t):
    bits, signed = TYPES[t]
    return -(1 << (bits - 1)) if signed else 0


def tmax(t):
    bits, signed = TYPES[t]
    return (1 << (bits - 1)) - 1 if signed else (1 << bits) - 1


def to_i64(v):
    """Representation passed on the command line: the value as a signed 64-bit integer."""
    v &= (1 << 64) - 1
    return v - (1 << 64) if v >= (1 << 63) else v


def boundary_values(t, rng):
    """Values near the edges of t, plus a few small ones and indices that land in a 16-element array."""
    lo, hi = tmin(t), tmax(t)
    bits, signed = TYPES[t]
    pool = {lo, lo + 1, lo + 2, hi, hi - 1, hi - 2, 0, 1, 2, 3, 4, 5, 7, 8, 9, 15, 16, 17}
    if signed:
        pool |= {-1, -2, -3, -8, -9, -16}
    for sh in (bits - 1, bits - 2, bits // 2, bits // 2 - 1, 31, 32, 62, 63):
        if 0 < sh < bits or (sh == bits - 1):
            v = 1 << sh
            for d in (-1, 0, 1):
                w = v + d
                if lo <= w <= hi:
                    pool.add(w)
    if not signed:
        pool |= {hi // 2, hi // 2 + 1}
    pool = sorted(w for w in pool if lo <= w <= hi)
    return pool


class Gen:
    def __init__(self, seed, classic=False):
        self.rng = random.Random(seed)
        # The extended shapes draw from their own generator so that a seed produces the same classic program with
        # or without them (--classic switches them off)
        self.rng2 = random.Random(seed * 7919 + 13)
        self.classic = classic
        self.seed = seed
        self.fn_count = 0
        self.uid = 0

    # ----- expressions -------------------------------------------------------------------------------------
    def lit(self, t, v=None):
        r = self.rng
        lo, hi = tmin(t), tmax(t)
        if v is None:
            kind = r.random()
            if kind < 0.45:
                v = r.choice([0, 1, 2, 3, 4, 7, 8, 9, 16, 255, 256, 1000])
            elif kind < 0.7:
                v = r.choice([lo, lo + 1, hi, hi - 1, -1, 1, hi // 2, hi // 2 + 1, 4])
            else:
                v = r.choice([5, 6, 10, 12, 100, 127, 128, 30000, 65535, 65536, 2147483647])
            v = max(lo, min(hi, v))
        if t == "i64" and v == lo:
            return "((-9223372036854775807i64) - 1i64)"
        if t == "u64" and v > (1 << 62):
            return f"({1 << 62}u64 + {v - (1 << 62)}u64)"
        if v < 0:
            return f"(-{-v}{t})"
        return f"{v}{t}"

    def leaf(self, t, env):
        r = self.rng
        same = [n for n, nt in env if nt == t]
        other = [(n, nt) for n, nt in env if nt != t]
        c = r.random()
        if same and c < 0.55:
            return r.choice(same)
        if other and c < 0.8:
            n, nt = r.choice(other)
            return f"({n} as {t})"
        if same and c < 0.9:
            return r.choice(same)
        return self.lit(t)

    def expr(self, t, env, depth):
        r = self.rng
        if depth <= 0 or r.random() < 0.18:
            return self.leaf(t, env)
        c = r.random()
        if c < 0.52:
            op = r.choice(["+", "+", "-", "-", "*", "*", "&", "|", "^"])
            return f"({self.expr(t, env, depth - 1)} {op} {self.expr(t, env, depth - 1)})"
        if c < 0.62:
            return f"(-{self.nonlit(t, env, depth - 1)})"
        if c < 0.67:
            return f"(~{self.nonlit(t, env, depth - 1)})"
        if c < 0.75:
            sh = r.choice(["<<", "<<", ">>"])
            k = r.choice([1, 2, 3, 4, 7, 8, 15, 16, 31, 32, 33, 60, 62, 63])
            k = min(k, TYPES[t][0] - 1)
            return f"({self.expr(t, env, depth - 1)} {sh} {k})"
        if c < 0.80:
            d = r.choice([2, 3, 7, 8, 10, 16])
            op = r.choice(["/", "%"])
            return f"({self.expr(t, env, depth - 1)} {op} {self.lit(t, d)})"
        # cast from another type
        st = r.choices(TYPE_NAMES, TYPE_WEIGHTS)[0]
        inner = self.expr(st, env, depth - 1)
        return f"({inner} as {t})"

    def nonlit(self, t, env, depth):
        """An expression that is not a bare literal (the language rejects negating an unsigned literal)."""
        e = self.expr(t, env, depth)
        if LITERAL_RE.match(e):
            same = [n for n, nt in env if nt == t]
            return self.rng.choice(same) if same else f"({e} + {e})"
        return e

    def simple(self, t, env):
        """A short expression over one or two variables: the shapes that real index arithmetic takes."""
        r = self.rng
        a = self.leaf(t, env)
        c = r.random()
        if c < 0.18:
            return a
        if c < 0.40:
            return f"({a} + {self.lit(t, r.choice([1, 1, 2, 3, 4, 8, 16]))})"
        if c < 0.52:
            return f"({a} - {self.lit(t, r.choice([1, 2, 8]))})"
        if c < 0.68:
            return f"({a} * {self.lit(t, r.choice([2, 3, 4, 8, 16]))})"
        if c < 0.76:
            return f"(-{self.nonlit(t, env, 0)})"
        if c < 0.88:
            return f"({a} {r.choice(['+', '-', '*'])} {self.leaf(t, env)})"
        return f"({a} << {r.choice([1, 2, 3, 4, 8])})"

    def idx(self, env, depth=2):
        """An i64 index expression: a typed expression cast to i64 (or an i64 expression)."""
        r = self.rng
        t = r.choices(TYPE_NAMES, TYPE_WEIGHTS)[0]
        if r.random() < 0.6:
            e = self.simple(t, env)
            if r.random() < 0.3:
                # narrow and widen again through another type
                t2 = r.choice(["i8", "u8", "i16", "u16", "i32", "u32"])
                e = f"({e} as {t2})"
                t = t2
        else:
            e = self.expr(t, env, depth)
        if t == "i64":
            return e
        return f"({e} as i64)"

    # ----- sinks -------------------------------------------------------------------------------------------
    def typed_guard_sink(self, env, ind):
        """Operands are bounded by guards in their own (narrow) type, then combined with typed arithmetic that can wrap."""
        r = self.rng
        p = "    " * ind
        t = r.choice(["i8", "i16", "i32", "i64", "i64", "i32"])
        a = self.leaf(t, env)
        b = self.leaf(t, env)
        z = self.lit(t, 0)
        nm = f"w{r.randrange(1000)}"
        form = r.randrange(4)
        o = []
        if form == 0:
            # a >= 0 and b >= 0: a + b or a * b looks non-negative until it wraps
            op = r.choice(["+", "+", "*", "<<"])
            rhs = self.lit(t, r.choice([1, 2, 3])) if op == "<<" else b
            o.append(f"{p}if {a} >= {z} && {b} >= {z} {{")
            o.append(f"{p}    let {nm} = {a} {op} {rhs}")
            o.append(f"{p}    if ({nm} as i64) < s.len {{ acc += s[({nm} as i64)] }}")
            o.append(f"{p}}}")
        elif form == 1:
            # a >= 0 and b < 0: a - b looks positive until it wraps
            o.append(f"{p}if {a} >= {z} && {b} < {z} {{")
            o.append(f"{p}    let {nm} = {a} - {b}")
            o.append(f"{p}    if ({nm} as i64) < s.len {{ acc += s[({nm} as i64)] }}")
            o.append(f"{p}}}")
        elif form == 2:
            # a bounded on both sides by small constants, b a free value: the sum is only as known as b
            k = r.choice([1, 2, 4, 8])
            op = r.choice(["+", "-"])
            o.append(f"{p}if {a} >= {z} && {a} < {self.lit(t, k)} && {b} >= {z} {{")
            o.append(f"{p}    let {nm} = {b} {op} {a}")
            o.append(f"{p}    if ({nm} as i64) >= 0 && ({nm} as i64) < s.len {{ acc += s[({nm} as i64)] }}")
            o.append(f"{p}}}")
        else:
            # lower bound on the operand, upper bound and index on the derived value
            k = r.choice([1, 2, 3, 8])
            op = r.choice(["+", "*"])
            o.append(f"{p}if {a} >= {z} {{")
            o.append(f"{p}    let {nm} = {a} {op} {self.lit(t, k)}")
            o.append(f"{p}    if ({nm} as i64) < s.len {{ acc += s[({nm} as i64)] }}")
            o.append(f"{p}}}")
        return o

    def sink(self, env, ind):
        r = self.rng
        p = "    " * ind
        if r.random() < 0.10:
            return self.typed_guard_sink(env, ind)
        c = r.random()
        o = []
        if c < 0.05:
            # the sign guard makes `-v` look positive; it is not at the type's minimum (neg_wrap shape)
            t = r.choice(["i8", "i16", "i32", "i64", "i64"])
            v = self.leaf(t, env)
            nm = f"w{r.randrange(1000)}"
            o.append(f"{p}if {v} < {self.lit(t, 0)} {{")
            o.append(f"{p}    let {nm} = -{v}")
            o.append(f"{p}    if ({nm} as i64) < s.len {{ acc += s[({nm} as i64)] }}")
            o.append(f"{p}}}")
        elif c < 0.14:
            x = self.idx(env)
            o.append(f"{p}if {x} >= 0 && {x} < s.len {{ acc += s[{x}] }}")
        elif c < 0.22:
            x = self.idx(env)
            o.append(f"{p}if {x} < s.len {{ acc += s[{x}] }}")
        elif c < 0.30:
            x = self.idx(env)
            o.append(f"{p}acc += s[{x}]")
        elif c < 0.40:
            # guard on a derived value, index with the original (rel_wrap / wrap_oob shape)
            x = self.idx(env)
            k = r.choice([1, 1, 2, 3, 8])
            nm = f"w{r.randrange(1000)}"
            op = r.choice(["+", "+", "-", "*"])
            o.append(f"{p}if {x} >= 0 {{")
            o.append(f"{p}    let {nm} = {x} {op} {k}")
            o.append(f"{p}    if {nm} < s.len {{ acc += s[{x}] }}")
            o.append(f"{p}}}")
        elif c < 0.44:
            # lower bound from the original, upper bound and index on the derived value (wrap_oob64 / wrap_mul shape)
            x = self.idx(env)
            k = r.choice([1, 1, 2, 4, 8])
            nm = f"w{r.randrange(1000)}"
            op = r.choice(["+", "+", "*", "<<"])
            kk = r.choice([1, 2, 3, 4]) if op == "<<" else k
            o.append(f"{p}if {x} >= 0 {{")
            o.append(f"{p}    let {nm} = {x} {op} {kk}")
            o.append(f"{p}    if {nm} < s.len {{ acc += s[{nm}] }}")
            o.append(f"{p}}}")
        elif c < 0.48:
            # guard on the derived value, index with the derived value
            x = self.idx(env)
            k = r.choice([1, 2, 4, 8])
            nm = f"w{r.randrange(1000)}"
            op = r.choice(["+", "-", "*"])
            o.append(f"{p}let {nm} = {x} {op} {k}")
            o.append(f"{p}if {nm} >= 0 && {nm} < s.len {{ acc += s[{nm}] }}")
        elif c < 0.56:
            # two-variable relation: x + y < len proves x < len only without wrap
            x = self.idx(env)
            y = self.idx(env)
            o.append(f"{p}if {x} >= 0 && {y} >= 0 {{")
            o.append(f"{p}    if {x} + {y} < s.len {{ acc += s[{x}] }}")
            o.append(f"{p}}}")
        elif c < 0.62:
            x = self.idx(env)
            o.append(f"{p}if {x} >= 0 && {x} < 8 {{ acc += la[{x}] }}")
        elif c < 0.67:
            x = self.idx(env)
            o.append(f"{p}la[{x}] = acc")
        elif c < 0.77:
            # while loop with a variable step
            st = self.idx(env, 1)
            a = self.idx(env, 1)
            iv = f"i{r.randrange(1000)}"
            gv = f"g{r.randrange(1000)}"
            o.append(f"{p}var {iv}: i64 = {a}")
            o.append(f"{p}var {gv}: i64 = 0")
            o.append(f"{p}while {iv} < s.len {{")
            if r.random() < 0.6:
                o.append(f"{p}    if {iv} >= 0 {{ acc += s[{iv}] }}")
            else:
                o.append(f"{p}    acc += s[{iv}]")
            o.append(f"{p}    {iv} += {st}")
            o.append(f"{p}    {gv} += 1")
            o.append(f"{p}    if {gv} > 5 {{ break }}")
            o.append(f"{p}}}")
        elif c < 0.83:
            st = self.idx(env, 1)
            a = self.idx(env, 1)
            o.append(f"{p}if {st} > 0 && {a} >= 0 {{")
            o.append(f"{p}    var cnt{ind}: i64 = 0")
            o.append(f"{p}    for k in {a}..s.len by {st} {{")
            o.append(f"{p}        acc += s[k]")
            o.append(f"{p}        cnt{ind} += 1")
            o.append(f"{p}        if cnt{ind} > 5 {{ break }}")
            o.append(f"{p}    }}")
            o.append(f"{p}}}")
        elif c < 0.93:
            # narrow induction variable
            t = r.choice(["i8", "u8", "i16", "u16", "i32", "u32"])
            a = self.expr(t, env, 1)
            b = self.expr(t, env, 1)
            st = self.expr(t, env, 1)
            iv = f"j{r.randrange(1000)}"
            gv = f"h{r.randrange(1000)}"
            o.append(f"{p}var {iv}: {t} = {a}")
            o.append(f"{p}var {gv}: i64 = 0")
            o.append(f"{p}while {iv} < {b} {{")
            o.append(f"{p}    if ({iv} as i64) >= 0 && ({iv} as i64) < s.len {{ acc += s[({iv} as i64)] }}")
            o.append(f"{p}    {iv} += {st}")
            o.append(f"{p}    {gv} += 1")
            o.append(f"{p}    if {gv} > 6 {{ break }}")
            o.append(f"{p}}}")
        else:
            # value merged across a branch, then used as an index
            t = r.choices(TYPE_NAMES, TYPE_WEIGHTS)[0]
            nm = f"m{r.randrange(1000)}"
            c1 = self.expr(t, env, 1)
            c2 = self.expr(t, env, 1)
            c3 = self.expr(t, env, 1)
            o.append(f"{p}var {nm}: {t} = {c1}")
            o.append(f"{p}if {c2} < {c3} {{ {nm} = {nm} + {self.lit(t, 1)} }} else {{ {nm} = {nm} * {self.lit(t, 2)} }}")
            xi = f"({nm} as i64)" if t != "i64" else nm
            o.append(f"{p}if {xi} >= 0 && {xi} < s.len {{ acc += s[{xi}] }}")
        return o

    # ----- extended shapes: implicit narrow operands, pointer arithmetic, struct fields, counters ---------------
    def fresh(self, base):
        self.uid += 1
        return f"{base}{self.uid}"

    def ext_sink(self, env, ind):
        saved = self.rng
        self.rng = self.rng2
        try:
            return self.ext_sink_inner(env, ind)
        finally:
            self.rng = saved

    def ext_sink_inner(self, env, ind):
        r = self.rng
        p = "    " * ind
        o = []
        kind = r.choices(["narrow", "narrow_iv", "ptr", "field", "lockstep", "relA", "counted", "counted_ptr", "blocked"],
                         [6, 2, 3, 3, 4, 2, 5, 2, 3])[0]
        t = r.choice(["i8", "u8", "i16", "u16", "i32", "u32", "i32", "u16"])
        k1 = self.lit(t, r.choice([1, 1, 2, 3, 8]))
        k2 = self.lit(t, r.choice([1, 2, 4, 5]))
        kw = r.choice([1, 2, 3, 8])
        if kind == "narrow":
            # the index is a narrow value used without `as i64`: the optimizer sees a narrow Add feeding the bounds check
            ne = self.fresh("ne")
            o.append(f"{p}let {ne}: {t} = {self.simple(t, env)}")
            form = r.randrange(9)
            if form == 0:
                o.append(f"{p}acc += s[{ne}]")
            elif form == 1:
                o.append(f"{p}if ({ne} as i64) < s.len {{ acc += s[{ne}] }}")
            elif form == 2:
                o.append(f"{p}acc += s[{ne}]")
                o.append(f"{p}acc += s[({ne} as i64) + {kw}]")
            elif form == 3:
                o.append(f"{p}acc += s[{ne} + {k1}]")
                o.append(f"{p}acc += s[{ne} + {k2}]")
            elif form == 4:
                o.append(f"{p}acc += s[{ne} + {k1}]")
                o.append(f"{p}acc += s[{ne}]")
            elif form == 5:
                o.append(f"{p}if {ne} >= {self.lit(t, 0)} && {ne} < {self.lit(t, 8)} {{ acc += la[{ne} + {k1}] }}")
            elif form == 6:
                o.append(f"{p}if ({ne} as i64) < s.len {{ acc += s[{ne} + {k1}] }}")
            elif form == 7:
                o.append(f"{p}acc += s[({ne} as i64) + {kw}]")
                o.append(f"{p}acc += s[{ne} + {k1}]")
            else:
                o.append(f"{p}if ({ne} as i64) >= 0 && ({ne} as i64) + {kw} < s.len {{ acc += s[{ne} + {k1}] + s[{ne}] }}")
        elif kind == "narrow_iv":
            iv = self.fresh("j")
            gv = self.fresh("h")
            o.append(f"{p}var {iv}: {t} = {self.expr(t, env, 1)}")
            o.append(f"{p}var {gv}: i64 = 0")
            o.append(f"{p}while {iv} < {self.expr(t, env, 1)} {{")
            o.append(f"{p}    acc += s[{iv}]")
            if r.random() < 0.5:
                o.append(f"{p}    acc += s[{iv} + {k1}]")
            o.append(f"{p}    {iv} += {self.expr(t, env, 1)}")
            o.append(f"{p}    {gv} += 1")
            o.append(f"{p}    if {gv} > 6 {{ break }}")
            o.append(f"{p}}}")
        elif kind == "ptr":
            pb = self.fresh("pb")
            o.append(f"{p}let {pb}: *i64 = &g_arr[0]")
            form = r.randrange(5)
            if form == 0:
                x = self.idx(env)
                o.append(f"{p}if {x} >= 0 && {x} < s.len {{ acc += *({pb} + {x}) }}")
            elif form == 1:
                ne = self.fresh("ne")
                o.append(f"{p}let {ne}: {t} = {self.simple(t, env)}")
                o.append(f"{p}if ({ne} as i64) >= 0 && ({ne} as i64) < s.len {{ acc += *({pb} + {ne}) }}")
            elif form == 2:
                ne = self.fresh("ne")
                o.append(f"{p}let {ne}: {t} = {self.simple(t, env)}")
                o.append(f"{p}if ({ne} as i64) >= 0 && ({ne} as i64) + {kw} < s.len {{ acc += *({pb} + ({ne} + {k1})) }}")
            elif form == 3:
                x = self.idx(env)
                y = self.idx(env)
                q = self.fresh("pq")
                o.append(f"{p}if {x} >= 0 && {x} < 8 && {y} >= 0 && {y} < 8 {{")
                o.append(f"{p}    let {q} = {pb} + {x}")
                o.append(f"{p}    acc += *({q} + {y}) + {pb}[{y}]")
                o.append(f"{p}}}")
            else:
                ne = self.fresh("ne")
                o.append(f"{p}let {ne}: {t} = {self.simple(t, env)}")
                o.append(f"{p}if {ne} >= {self.lit(t, 0)} && {ne} < {self.lit(t, 8)} {{ acc += {pb}[{ne} + {k1}] }}")
        elif kind == "field":
            q = self.fresh("q")
            o.append(f"{p}var {q}: Q")
            o.append(f"{p}{q}.a = {self.idx(env)}")
            o.append(f"{p}{q}.b = ({self.simple('i32', env)})")
            o.append(f"{p}{q}.c = ({self.simple('u8', env)})")
            form = r.randrange(6)
            if form == 0:
                o.append(f"{p}if {q}.b >= 0 && {q}.b < 8 {{ acc += {q}.v[{q}.b] }}")
            elif form == 1:
                o.append(f"{p}if {q}.a >= 0 && {q}.a < 8 {{ acc += {q}.v[{q}.a] }}")
            elif form == 2:
                o.append(f"{p}acc += {q}.v[{q}.c & 7u8]")
            elif form == 3:
                o.append(f"{p}if {q}.b < 8 {{ acc += {q}.v[{q}.b + {self.lit('i32', kw)}] }}")
            elif form == 4:
                o.append(f"{p}acc += {q}.v[{q}.c]")
            else:
                o.append(f"{p}if {q}.b >= 0 && {q}.b < s.len {{ acc += s[{q}.b] + s[{q}.b + {self.lit('i32', kw)}] }}")
        elif kind == "lockstep":
            # a counter stepped once per iteration beside the driver: sound to bound only if nothing breaks the pairing
            iv = self.fresh("li")
            cv = self.fresh("lc")
            gv = self.fresh("lg")
            c0 = r.choice(["0", "0", "1", "-1", "2", self.idx(env, 1), "9223372036854775800", "(-9223372036854775800)"])
            i0 = r.choice(["0", "0", "1", "2", self.idx(env, 1), "9223372036854775800"])
            o.append(f"{p}var {iv}: i64 = {i0}")
            o.append(f"{p}var {cv}: i64 = {c0}")
            o.append(f"{p}var {gv}: i64 = 0")
            o.append(f"{p}while {iv} < s.len {{")
            use = r.randrange(4)
            if use == 0:
                o.append(f"{p}    if {cv} >= 0 && {cv} < s.len {{ acc += s[{cv}] }}")
            elif use == 1:
                o.append(f"{p}    if {cv} >= 0 {{ acc += s[{cv}] }}")
            elif use == 2:
                o.append(f"{p}    if {cv} < s.len {{ acc += s[{cv}] }}")
            else:
                o.append(f"{p}    acc += s[{cv}]")
            shape = r.randrange(5)
            if shape == 0:
                o.append(f"{p}    {cv} += 1")
                o.append(f"{p}    {iv} += 1")
            elif shape == 1:
                o.append(f"{p}    {iv} += 1")
                o.append(f"{p}    {cv} += 1")
            elif shape == 2:
                o.append(f"{p}    {cv} += 1")
                o.append(f"{p}    if acc > 3 {{ {cv} += 1 }}")
                o.append(f"{p}    {iv} += 1")
            elif shape == 3:
                o.append(f"{p}    if acc > 3 {{ {cv} += 1 }}")
                o.append(f"{p}    {iv} += {self.idx(env, 1)}")
            else:
                o.append(f"{p}    {cv} += 1")
                o.append(f"{p}    {cv} += 1")
                o.append(f"{p}    {iv} += 2")
            o.append(f"{p}    {gv} += 1")
            o.append(f"{p}    if {gv} > 6 {{ break }}")
            o.append(f"{p}}}")
        elif kind in ("counted", "counted_ptr"):
            # counted loops the optimizer recognizes (constant or parameter start, invariant bound, power-of-two step):
            # the bounds check on the induction variable is removed or hoisted into the preheader
            k = self.fresh("ck")
            if kind == "counted":
                # an unguarded `s[k]` traps at the first out-of-range k, so any start ends the loop quickly
                lo = r.choice(["0", "0", "1", "3", "(-1)", self.idx(env, 1), self.idx(env, 1), "9223372036854775800"])
            else:
                # the guarded body never traps: only starts from which the loop is short
                lo = r.choice(["0", "0", "1", "3", "(-1)", "(s.len - 3)", "9223372036854775800"])
            his = ["s.len", "s.len", "s.len", "8", "(s.len - 1)"]
            if kind == "counted":
                his.append(self.idx(env, 1))
            if kind == "counted" or lo != "9223372036854775800":
                # near i64 max `lo + 5` wraps and a guarded loop would then run for ~2^62 steps at -O0
                his.append(f"({lo}) + 5")
            hi = r.choice(his)
            step = r.choice([1, 1, 1, 2, 4, 8])
            by = f" by {step}" if step != 1 else ""
            rng = r.choice(["..", "..", ".."])
            o.append(f"{p}for {k} in {lo}{rng}{hi}{by} {{")
            if kind == "counted":
                o.append(f"{p}    acc += s[{k}]")
                if r.random() < 0.5:
                    o.append(f"{p}    acc += s[{k} + {kw}]")
                if r.random() < 0.3:
                    o.append(f"{p}    acc += la[{k} & 7]")
                if r.random() < 0.3:
                    o.append(f"{p}    la[{k} & 7] = acc")
            else:
                pb = self.fresh("pb")
                # raw pointer arithmetic is not trapped in any mode: keep every dereference inside g_arr
                o.append(f"{p}    let {pb}: *i64 = &g_arr[0]")
                o.append(f"{p}    if {k} >= 0 && {k} + {kw} < 16 {{ acc += *({pb} + {k}) + {pb}[{k} + {kw}] }}")
            o.append(f"{p}}}")
        elif kind == "blocked":
            # a loop that handles K elements per step under `i + K <= n`, then a tail: the shape that unrolling and
            # vectorization turn into a trip count; `i + K` wraps for a start near i64 max
            iv = self.fresh("bi")
            kk = r.choice([2, 4, 4, 8])
            lo = r.choice(["0", "0", "1", self.idx(env, 1), self.idx(env, 1), "9223372036854775800"])
            hi = r.choice(["s.len", "s.len", self.idx(env, 1)])
            o.append(f"{p}var {iv}: i64 = {lo}")
            o.append(f"{p}while {iv} + {kk} <= {hi} {{")
            terms = " + ".join(f"s[{iv} + {j}]" if j else f"s[{iv}]" for j in range(kk))
            o.append(f"{p}    acc += {terms}")
            o.append(f"{p}    {iv} += {kk}")
            o.append(f"{p}}}")
            o.append(f"{p}while {iv} < s.len {{")
            o.append(f"{p}    acc += s[{iv}]")
            o.append(f"{p}    {iv} += 1")
            o.append(f"{p}}}")
        else:
            # i + b with b bounded above by a small constant cannot pass i64 max when i < len
            i = self.idx(env, 1)
            b = self.idx(env, 1)
            j = self.fresh("rj")
            kk = r.choice([0, 1, 1, 2])
            o.append(f"{p}if {i} >= 0 && {i} < s.len && {b} <= {kk} {{")
            o.append(f"{p}    let {j} = {i} + {b}")
            f2 = r.randrange(3)
            if f2 == 0:
                o.append(f"{p}    if {j} < s.len {{ acc += s[{j}] }}")
            elif f2 == 1:
                o.append(f"{p}    if {j} >= 0 && {j} < s.len {{ acc += s[{j}] }}")
            else:
                o.append(f"{p}    if {j} >= 0 {{ acc += s[{j}] }}")
            o.append(f"{p}}}")
        return o

    # ----- functions and the whole program -----------------------------------------------------------------
    def function(self, k):
        r = self.rng
        nparams = r.randint(2, 4)
        params = []
        for i in range(nparams):
            params.append((f"p{i}", r.choices(TYPE_NAMES, TYPE_WEIGHTS)[0]))
        env = list(params)
        body = []
        for i in range(r.randint(0, 3)):
            t = r.choices(TYPE_NAMES, TYPE_WEIGHTS)[0]
            nm = f"v{i}"
            body.append(f"    let {nm}: {t} = {self.expr(t, env, r.randint(1, 3))}")
            env.append((nm, t))
        for i in range(r.randint(1, 3)):
            body.extend(self.sink(env, 1))
        if not self.classic:
            for i in range(self.rng2.choice([0, 1, 1, 2])):
                body.extend(self.ext_sink(env, 1))
        sig = ", ".join(f"{n}: {t}" for n, t in params)
        lines = ["@inline(never)", f"fn f{k}(s: []i64, {sig}) -> i64 {{", "    var acc: i64 = 0", "    var la: [8]i64"]
        lines.extend(body)
        lines.append("    return acc")
        lines.append("}")
        return params, lines

    def program(self, nfns):
        out = [
            "import std.io",
            "var g_arr: [16]i64 = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]",
            "struct Q { a: i64, b: i32, c: u8, v: [8]i64 }",
            "fn parse(p: *u8) -> i64 {",
            "    var i: i64 = 0",
            "    var neg: bool = false",
            "    if p[0] == 45u8 { neg = true; i = 1 }",
            "    var v: i64 = 0",
            "    while p[i] != 0u8 { v = v * 10 + ((p[i] as i64) - 48); i += 1 }",
            "    if neg { return 0 - v }",
            "    return v",
            "}",
        ]
        sigs = []
        for k in range(nfns):
            params, lines = self.function(k)
            sigs.append(params)
            out.extend(lines)
        out.append("fn main(argc: i64, argv: **u8) -> i64 {")
        out.append("    if argc < 7 { return 0 }")
        out.append("    let sel = parse(argv[1])")
        out.append("    let n = parse(argv[2])")
        out.append("    let a0 = parse(argv[3])")
        out.append("    let a1 = parse(argv[4])")
        out.append("    let a2 = parse(argv[5])")
        out.append("    let a3 = parse(argv[6])")
        out.append("    if n < 0 || n > 16 { return 0 }")
        out.append("    var r: i64 = 0")
        for k, params in enumerate(sigs):
            args = ", ".join(f"(a{i} as {t})" for i, (_, t) in enumerate(params))
            out.append(f"    if sel == {k} {{ r = f{k}(g_arr[0..n], {args}) }}")
        out.append("    io_print_i64(r); io_println(\"\")")
        out.append("    return 0")
        out.append("}")
        return "\n".join(out) + "\n", sigs

    def cases(self, sigs, per_fn):
        r = self.rng
        cases = []
        for k, params in enumerate(sigs):
            pools = [boundary_values(t, r) for _, t in params]
            for _ in range(per_fn):
                n = r.choice([0, 1, 2, 3, 4, 8, 9, 15, 16, 5, 6, 7])
                vals = [to_i64(r.choice(pool)) for pool in pools]
                while len(vals) < 4:
                    vals.append(0)
                cases.append((k, n, vals))
        return cases


def run(cmd, timeout=20):
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return p.returncode, p.stdout.decode(errors="replace"), p.stderr.decode(errors="replace")
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"


def build(ficshc, src, out, flags):
    return run([ficshc, "-I", ROOT, *flags, src, "-o", out], timeout=60)


def one_seed(args, seed):
    g = Gen(seed, args.classic)
    nfns = g.rng.randint(args.min_fns, args.max_fns)
    text, sigs = g.program(nfns)
    cases = g.cases(sigs, args.cases_per_fn)
    res = {"seed": seed, "cases": len(cases), "fail": [], "skip": None, "crash": [], "o0": [], "text": text}
    d = tempfile.mkdtemp(prefix=f"wrapfz{seed}_")
    try:
        src = os.path.join(d, "t.fsc")
        with open(src, "w") as f:
            f.write(text)
        flags = [args.opt, f"--memory={args.memory}"]
        proof_bin = os.path.join(d, "proof")
        ref_bin = os.path.join(d, "ref")
        rc1, o1, e1 = build(args.ficshc, src, proof_bin, flags)
        rc2, o2, e2 = build(args.ficshc, src, ref_bin, flags + ["--no-proof-elision"])
        if rc1 != 0 or rc2 != 0:
            if rc1 == 1 and rc2 == 1 and ("ficshc error" in (e1 + e2) or "static memory audit failed" in (e1 + e2)):
                # both builds reject the program the same way (a constant fold, a static finding): not a valid case
                res["skip"] = "static-error"
                return res
            res["fail"].append(("COMPILE", f"proof rc={rc1} ref rc={rc2}: {(e1 or e2).strip()[:300]}", None))
            return res
        o0_bin = None
        if args.check_o0:
            o0_bin = os.path.join(d, "ref0")
            rc3, _, e3 = build(args.ficshc, src, o0_bin, ["-O0", f"--memory={args.memory}", "--no-proof-elision"])
            if rc3 != 0:
                o0_bin = None
        for (k, n, vals) in cases:
            argv = [str(k), str(n)] + [str(v) for v in vals]
            pr, po, pe = run([proof_bin] + argv)
            rr, ro, re_ = run([ref_bin] + argv)
            cmdline = " ".join(argv)
            if rr not in (0, 134) or pr not in (0, 134):
                res["crash"].append((cmdline, f"proof rc={pr} ref rc={rr}"))
                if pr != rr:
                    res["fail"].append(("MISMATCH", cmdline, f"proof rc={pr} ref rc={rr}"))
                else:
                    # a program built with every check kept must either finish or trap: anything else is a harness
                    # or compiler fault, not an auditor proof
                    res["fail"].append(("CRASH", cmdline, f"both builds exit rc={pr}"))
                continue
            if pr != rr or (pr == 0 and po != ro):
                if rr == 134 and pr == 0:
                    kind = "UNSOUND-ELISION"
                elif rr == 0 and pr == 134:
                    kind = "FALSE-TRAP"
                else:
                    kind = "MISMATCH"
                res["fail"].append((kind, cmdline, f"proof rc={pr} out={po.strip()!r} ref rc={rr} out={ro.strip()!r}"))
            if o0_bin:
                zr, zo, ze = run([o0_bin] + argv)
                if zr != rr or (zr == 0 and zo != ro):
                    # -O0 keeps every check and does no reassociation: a difference means the optimizer removed a check
                    # (the check-removal passes in compiler/opt/) or changed a result
                    if zr == 134 and rr == 0:
                        kind = "OPT-HOLE"
                    elif zr == 0 and rr == 134:
                        kind = "OPT-FALSE-TRAP"
                    else:
                        kind = "OPT-MISMATCH"
                    res["o0"].append((cmdline, f"-O0 rc={zr} out={zo.strip()!r} vs ref rc={rr} out={ro.strip()!r}"))
                    res["fail"].append((kind, cmdline, f"-O0 rc={zr} out={zo.strip()!r} vs {args.opt} rc={rr} out={ro.strip()!r}"))
        if res["fail"] and args.keep:
            os.makedirs(args.keep, exist_ok=True)
            with open(os.path.join(args.keep, f"seed{seed}.fsc"), "w") as f:
                f.write(text)
        return res
    finally:
        subprocess.run(["rm", "-rf", d])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ficshc", default=os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc")))
    ap.add_argument("--seeds", type=int, default=24, help="number of programs (seeds seed-offset .. seed-offset+seeds-1)")
    ap.add_argument("--seed-offset", type=int, default=1)
    ap.add_argument("--seed", type=int, default=None, help="run exactly one seed")
    ap.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1))
    ap.add_argument("--opt", default="-O2")
    ap.add_argument("--memory", default="fast")
    ap.add_argument("--min-fns", type=int, default=3)
    ap.add_argument("--max-fns", type=int, default=6)
    ap.add_argument("--cases-per-fn", type=int, default=14)
    ap.add_argument("--keep", default=None, help="directory to save the source of failing programs")
    ap.add_argument("--print", action="store_true", help="print the program for --seed and exit")
    ap.add_argument("--check-o0", action="store_true",
                    help="also build the reference at -O0 and report a difference as OPT-HOLE / OPT-FALSE-TRAP / OPT-MISMATCH")
    ap.add_argument("--classic", action="store_true", help="only the original shapes (no implicit narrow operands, pointers, fields, counters)")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    if not os.access(args.ficshc, os.X_OK):
        print(f"error: compiler not found at {args.ficshc} (run ./build.sh first)", file=sys.stderr)
        return 2
    if args.print:
        g = Gen(args.seed if args.seed is not None else args.seed_offset, args.classic)
        nfns = g.rng.randint(args.min_fns, args.max_fns)
        text, sigs = g.program(nfns)
        print(text)
        for c in g.cases(sigs, args.cases_per_fn)[:12]:
            print("//", c)
        return 0

    seeds = [args.seed] if args.seed is not None else list(range(args.seed_offset, args.seed_offset + args.seeds))
    total_cases = 0
    fails = []
    crashes = 0
    skips = 0
    o0 = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
        for r in ex.map(lambda s: one_seed(args, s), seeds):
            total_cases += r["cases"]
            if r["skip"]:
                skips += 1
            crashes += len(r["crash"])
            o0.extend((r["seed"], c) for c in r["o0"])
            for kind, cmdline, detail in r["fail"]:
                fails.append((r["seed"], kind, cmdline, detail))
            if args.verbose:
                print(f"seed {r['seed']}: {r['cases']} cases, {len(r['fail'])} fail")
    for seed, kind, cmdline, detail in fails:
        print(f"FAIL [{kind}] seed {seed}: ./t {cmdline}  {detail or ''}")
    for seed, (cmdline, detail) in o0[:20]:
        print(f"NOTE [O0-DIFF] seed {seed}: ./t {cmdline}  {detail}")
    status = "FAIL" if fails else "ok"
    print(f"wrap fuzz: {status}: {len(seeds)} programs ({skips} skipped), {total_cases} cases, "
          f"{len(fails)} failures, {crashes} crashes, {len(o0)} -O0 diffs "
          f"({args.opt} --memory={args.memory}, seeds {seeds[0]}..{seeds[-1]})")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
