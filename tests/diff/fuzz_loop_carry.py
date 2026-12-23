#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Loop-carried value differential fuzzer.

The loop passes of the checked memory modes run a check-free copy of a loop beside the checked one, and have to
hand every value that lives longer than one trip from one copy to the other. This generator writes the programs
where that is easy to get wrong: nests of one to three loops whose counters and parameters are only mentioned
inside the innermost loop, are changed in several places or only under a condition, count up or down, or are
read again after the loops. A second kind of kernel copies or sums over overlapping stretches of one buffer from a
counter whose start value is not the constant nearest above the loop. The buffers are reached through globals and pointer tables, so that the checks on
them cannot be proven away and the passes have something to version.

Every program stays in bounds. Each one is compiled at -O0 --memory=fast (the reference) and over a spread of
-O levels and memory modes (--all: every combination); exit code and output must match the reference.
"""

import argparse
import concurrent.futures
import itertools
import os
import random
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))

LEVELS = ["-O0", "-O1", "-O2", "-O3", "-Os", "-Oz"]
MODES = ["off", "fast", "verified", "strict", "provenance", "tsan", "full"]
CONFIGS = [
    ["-O2", "--memory=strict"],
    ["-O2", "--memory=verified"],
    ["-O3", "--memory=full"],
    ["-O2", "--memory=provenance"],
    ["-O3", "--memory=fast"],
    ["-O2", "--memory=off"],
    ["-Os", "--memory=strict"],
    ["-O1", "--memory=strict"],
]

TYPES = ["u8", "u8", "i32", "u32", "i64", "u64"]


class Kernel:
    """One @inline(never) function `kN(p0, p1, p2, n)` over the global tables."""

    def __init__(self, r, idx):
        self.r = r
        self.idx = idx
        self.uid = 0
        self.lines = []
        self.locals = ["c%d" % k for k in range(r.randint(1, 3))]
        self.params = ["p0", "p1", "p2"]
        self.vars = self.locals + self.params
        self.arr = r.random() < 0.5     # a local array written at an unmasked counter
        self.arr_open = self.arr        # by one statement only, so that the counter stays below 14 * 14 * 14
        self.tys = [r.choice(TYPES) for _ in range(3)]
        self.can_alloc = r.random() < 0.25
        self.can_return = r.random() < 0.2
        # Values that are printed after the loops; the others are only mentioned inside
        self.after = [v for v in self.vars if r.random() < 0.3]

    def emit(self, ind, s):
        self.lines.append("    " * ind + s)

    def new(self, p):
        self.uid += 1
        return "%s%d" % (p, self.uid)

    def cond(self, ivs):
        r = self.r
        v = r.choice(self.vars + ivs)
        k = r.randint(0, 4)
        if k == 0:
            return "(%s & %d) == %d" % (v, r.choice([1, 3, 7]), r.randint(0, 1))
        if k == 1:
            return "%s > %d" % (v, r.randint(-2, 20))
        if k == 2 and ivs:
            return "%s == %d" % (r.choice(ivs), r.randint(0, 5))
        if k == 3 and ivs:
            return "%s < %s" % (r.choice(ivs), r.choice(self.vars))
        return "%s != %d" % (v, r.randint(0, 6))

    def update(self, ivs):
        r = self.r
        v = r.choice(self.vars)
        k = r.randint(0, 9)
        if k <= 3:
            return "%s += %d" % (v, r.choice([1, 1, 1, 2, 3, 7]))
        if k <= 5:
            return "%s -= %d" % (v, r.choice([1, 1, 2, 5]))
        if k == 6:
            return "%s = (%s * 5 + 1) & 0xFFFF" % (v, v)
        if k == 7:
            return "%s = %s" % (v, r.choice(ivs + ["0", "3"]))
        if k == 8:
            return "%s = %s + 1" % (v, r.choice([x for x in self.vars if x != v] or [v]))
        return "%s = %s ^ %d" % (v, v, r.randint(1, 15))

    def index(self, ivs):
        r = self.r
        k = r.randint(0, 3)
        if k == 0 or not ivs:
            return "%s & 15" % r.choice(self.vars)
        if k == 1:
            return "(%s + %s) & 15" % (r.choice(self.vars), r.choice(ivs))
        if k == 2:
            return ivs[-1]              # every loop keeps its counter inside 0..15
        return r.choice(ivs)

    def stmt(self, ind, ivs, depth, in_for):
        r = self.r
        k = r.randint(0, 11)
        if k <= 2:
            t = r.randrange(3)
            self.emit(ind, "s = s * 31 + (t%d[%s] as u64)" % (t, self.index(ivs)))
        elif k <= 4:
            t = r.randrange(3)
            self.emit(ind, "t%d[%s] = %s as %s" % (t, self.index(ivs), r.choice(self.vars + ivs + ["s"]), self.tys[t]))
        elif k <= 7:
            self.emit(ind, self.update(ivs))
        elif k == 8:
            self.emit(ind, "if %s {" % self.cond(ivs))
            self.emit(ind + 1, self.update(ivs))
            if r.random() < 0.4:
                self.emit(ind, "} else {")
                self.emit(ind + 1, self.update(ivs))
            self.emit(ind, "}")
        elif k == 9 and depth > 0:
            kind = "break"
            if in_for and r.random() < 0.5:
                kind = "continue"
            if self.can_return and r.random() < 0.3:
                kind = "return s ^ 77"
            self.emit(ind, "if %s { %s }" % (self.cond(ivs), kind))
        elif k == 10 and self.arr_open:
            self.emit(ind, "buf[w] = %s as u8" % self.r.choice(self.vars + ivs))
            self.emit(ind, "w += 1")
            self.arr_open = False
        elif k == 11 and self.can_alloc:
            self.emit(ind, "if %s { touch(%s) }" % (self.cond(ivs), r.choice(self.vars)))
        else:
            self.emit(ind, "s = (s ^ (%s as u64)) * 1099511628211u64" % r.choice(self.vars + ivs))

    def loop(self, ind, ivs, depth):
        r = self.r
        i = self.new("i")
        k = r.randint(0, 9)
        in_for = False
        tail = []
        bound = r.choice(["n", "n", "lens[%s & 3]" % (ivs[-1] if ivs else "0"), str(r.randint(1, 9))])
        if k <= 3:
            self.emit(ind, "for %s in 0..%s {" % (i, bound))
            in_for = True
        elif k <= 5:
            self.emit(ind, "var %s: i64 = %d" % (i, r.randint(0, 2)))
            self.emit(ind, "while %s < %s {" % (i, bound))
            tail = ["%s += %d" % (i, r.choice([1, 1, 2, 3]))]
        elif k == 6:
            self.emit(ind, "var %s: i64 = %s" % (i, bound))
            self.emit(ind, "while %s > 0 {" % i)
            self.emit(ind + 1, "%s -= 1" % i)
        elif k == 7:
            self.emit(ind, "var %s: i64 = 0" % i)
            self.emit(ind, "while true {")
            tail = ["%s += 1" % i, "if %s >= %s { break }" % (i, bound)]
        else:
            q = self.new("q")
            self.emit(ind, "var %s: i64 = 0" % i)
            self.emit(ind, "for %s in [g_a, g_b, g_a] {" % q)
            self.emit(ind + 1, "s = s * 33 + (%s[%s & 15] as u64)" % (q, r.choice(self.vars)))
            tail = ["%s += 1" % i]
        self.body(ind + 1, ivs + [i], depth + 1, in_for)
        for t in tail:
            self.emit(ind + 1, t)
        self.emit(ind, "}")

    def body(self, ind, ivs, depth, in_for):
        r = self.r
        nested = depth < 3 and r.random() < (1.0 if depth == 0 else 0.75 if depth == 1 else 0.35)
        n = r.randint(1, 4)
        at = r.randint(0, n) if nested else -1
        if nested and r.random() < 0.4:
            n = at = 0                  # the inner loop is all there is: nothing else mentions its values
        for k in range(n + 1):
            if k == at:
                self.loop(ind, ivs, depth)
            elif k < n:
                self.stmt(ind, ivs, depth, in_for)

    def text(self):
        r = self.r
        self.emit(0, "@inline(never)")
        self.emit(0, "fn k%d(p0: i64, p1: i64, p2: i64, n: i64) -> u64 {" % self.idx)
        for t in range(3):
            self.emit(1, "let t%d = g_t%d_%s" % (t, t, self.tys[t]))
        self.emit(1, "let lens = g_lens")
        self.emit(1, "var s: u64 = 7")
        if self.arr:
            self.emit(1, "var buf: [4096]u8")
            self.emit(1, "var w: i64")
        for v in self.locals:
            self.emit(1, "var %s: i64 = %s" % (v, r.choice(["0", "0", "0", "5", "p1"])))
        for _ in range(r.randint(1, 2)):
            self.loop(1, [], 0)
        for v in self.after:
            self.emit(1, "s = s * 131 + (%s as u64)" % v)
        if self.arr:
            self.emit(1, "for z in 0..4096 { s = s * 137 + (buf[z] as u64) }")
        self.emit(1, "return s")
        self.emit(0, "}")
        return self.lines


def start_kernel(r, idx):
    """`oN(p, c, m, n, off)`: a counted loop over g_o whose counter starts at one of several values, some below 0."""
    ty = r.choice(["i32", "i32", "u8", "i64"])
    out = ["@inline(never)", "fn o%d(p: i64, c: bool, m: i64, n: i64, off: i64) -> u64 {" % idx,
           "    let src = (g_o as *%s) + 100" % ty,
           "    let dst = src + off",
           "    var s: u64 = 3"]
    q = r.choice(["p", "q"])
    first = r.choice([0, 0, 0, 4, 9])
    if q == "q":
        out.append("    var q: i64 = %d" % first)
    if r.random() < 0.6:
        out.append("    if c { %s = %d; g_x += 1 }" % (q, r.choice([0, 0, 2, 8])))
    outer = r.random() < 0.5
    ind = "    "
    if outer:
        out.append("    for o in 0..m {")
        ind = "        "
    out.append("%swhile %s < n%s {" % (ind, q, " + o * 3" if outer and r.random() < 0.5 else ""))
    k = r.randint(0, 4)
    if k <= 1:
        out.append("%s    dst[%s] = src[%s] + %d" % (ind, q, q, r.randint(1, 5)))
    elif k == 2:
        out.append("%s    dst[%s] = src[%s]" % (ind, q, q))
    elif k == 3:
        out.append("%s    s = s * 31 + (src[%s] as u64)" % (ind, q))
    else:
        out.append("%s    dst[%s] = %d" % (ind, q, r.randint(0, 9)))
    out.append("%s    %s += %d" % (ind, q, r.choice([1, 1, 1, 2])))
    out.append("%s}" % ind)
    if outer:
        if r.random() < 0.6:
            out.append("%s%s = %d" % (ind, q, r.choice([-30, -17, -5, 0, 3])))
        out.append("    }")
    out += ["    return s * 7 + (%s as u64)" % q, "}"]
    return out


def gen(seed):
    r = random.Random(seed)
    ks = [Kernel(r, i) for i in range(4)]
    out = ["import std.io", "import std.mem"]
    tys = ["u8", "i32", "u32", "i64", "u64"]
    for t in range(3):
        for ty in tys:
            out.append("var g_t%d_%s: *%s = null" % (t, ty, ty))
    out += ["var g_a: *u8 = null", "var g_b: *u8 = null", "var g_lens: *i64 = null"]
    out += ["@inline(never)",
            "fn touch(v: i64) {",
            "    let q = heap_alloc(16)",
            "    if q == null { return }",
            "    q[0] = v as u8",
            "    heap_free(q)",
            "}"]
    for k in ks:
        out += k.text()
    out += ["var g_o: *u8 = null", "var g_x: i64 = 0"]
    for i in range(2):
        out += start_kernel(r, i)
    out += ["fn main() -> i64 {"]
    for t in range(3):
        for ty in tys:
            out.append("    let m%d_%s = heap_alloc(16 * sizeof(%s)) as *%s" % (t, ty, ty, ty))
            out.append("    if m%d_%s == null { return 1 }" % (t, ty))
            out.append("    for i in 0..16 { m%d_%s[i] = (i * %d + %d) as %s }" % (t, ty, r.randint(1, 9), r.randint(0, 9), ty))
            out.append("    g_t%d_%s = m%d_%s" % (t, ty, t, ty))
    out += ["    g_a = m0_u8", "    g_b = m1_u8",
            "    let ln = heap_alloc(4 * sizeof(i64)) as *i64",
            "    if ln == null { return 1 }"]
    for i in range(4):
        out.append("    ln[%d] = %d" % (i, r.choice([0, 1, 2, 5, 7, 12])))
    out.append("    g_lens = ln")
    for i in range(4):
        for n in (r.choice([0, 1]), r.choice([2, 3, 5]), r.choice([8, 11, 14])):
            out.append("    io_print_i64((k%d(%d, %d, %d, %d) >> 1) as i64)" % (i, r.randint(0, 9), r.randint(-3, 9), r.randint(0, 40), n))
            out.append("    io_println(\"\")")
    out += ["    let ov = heap_alloc(256 * 8)", "    if ov == null { return 1 }", "    g_o = ov"]
    for i in range(2):
        for c in ("true", "false", "false"):
            out.append("    for i in 0..2048 { ov[i] = ((i * i + 3 * i) %% %d) as u8 }" % r.choice([61, 97, 127]))
            out.append("    io_print_i64((o%d(%d, %s, %d, %d, %d) >> 1) as i64)" % (
                i, r.randint(-30, 12), c, r.randint(1, 3), r.randint(5, 40), r.choice([-9, -3, -1, 0, 1, 2, 5, 40])))
            out.append("    var h%d: u64 = 0" % len(out))
            out.append("    for i in 0..2048 { h%d = h%d * 31 + (ov[i] as u64) }" % (len(out) - 1, len(out) - 1))
            out.append("    io_print_i64((h%d >> 1) as i64)" % (len(out) - 2))
            out.append("    io_println(\"\")")
    out.append("    heap_free(ov)")
    out.append("    heap_free(ln as *u8)")
    for t in range(3):
        out += ["    heap_free(m%d_%s as *u8)" % (t, ty) for ty in tys]
    out += ["    return 0", "}"]
    return "\n".join(out) + "\n"


def build_run(ficshc, path, out, flags):
    c = subprocess.run([ficshc, "-I", ROOT, "--no-mem-warnings"] + flags + [path, "-o", out],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if c.returncode != 0:
        return ("COMPILE", c.stderr[:400])
    try:
        p = subprocess.run([out], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        return ("TIMEOUT", "")
    finally:
        os.remove(out)
    return (p.returncode, p.stdout + "|" + p.stderr[:200])


def one(args):
    ficshc, seed, work, configs = args
    path = os.path.join(work, "lc%d.fsc" % seed)
    with open(path, "w") as f:
        f.write(gen(seed))
    out = path[:-4] + ".bin"
    base = build_run(ficshc, path, out, ["-O0", "--memory=fast"])
    if base[0] != 0:
        return seed, [("-O0 --memory=fast", base, "a clean run")]
    bad = []
    for flags in configs:
        res = build_run(ficshc, path, out, flags)
        if res != base:
            bad.append((" ".join(flags), res, base))
    if not bad:
        os.remove(path)
    return seed, bad


def main() -> int:
    ap = argparse.ArgumentParser(description="Loop-carried value differential fuzzer")
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    ap.add_argument("--seeds", type=int, default=100)
    ap.add_argument("--seed-offset", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=min(4, max(1, os.cpu_count() or 4)))
    ap.add_argument("--all", action="store_true", help="every -O level in every memory mode")
    ap.add_argument("--keep-dir", default="")
    args = ap.parse_args()
    configs = CONFIGS
    if args.all:
        configs = [[o, "--memory=" + m] for o, m in itertools.product(LEVELS, MODES)]
    work = args.keep_dir or tempfile.mkdtemp(prefix="lc_fuzz_")
    os.makedirs(work, exist_ok=True)
    nbad = 0
    jobs = [(args.ficshc, args.seed_offset + k, work, configs) for k in range(args.seeds)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as ex:
        for seed, bad in ex.map(one, jobs):
            if bad:
                nbad += 1
                print("MISMATCH seed %d (program kept in %s): %s" % (seed, work, ", ".join(b[0] for b in bad)))
                print("    got %r, expected %r" % (bad[0][1], bad[0][2]), flush=True)
    if not args.keep_dir and nbad == 0:
        shutil.rmtree(work, ignore_errors=True)
    print("=== Loop-carried value differential summary (%d programs, %d configurations each): %d mismatches ==="
          % (args.seeds, len(configs), nbad))
    return 1 if nbad else 0


if __name__ == "__main__":
    sys.exit(main())
