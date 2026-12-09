#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Loop-interleaving differential fuzzer.

Generates loop nests of the shape the outer-iteration interleaving pass (compiler/opt/interleave.fsc) takes:
a counted outer loop whose body is a pure setup (P), a pure inner recurrence loop over 2..6 states (L), and
a tail (E) of bounds-checked stores, a load, a division, a store that the next iteration reads, and a running
value updated in order. Random knobs: element type, outer start and step, inner start, step and comparison,
a constant or runtime inner trip count, and, in a third of the programs, two stores that go out of range at
chosen iterations (so the order of the checks decides which line traps).

Each program is compiled at -O0 (reference) and at -O2/-O3 with --interleave=2 and --interleave=4 forced, in
fast, strict and off memory modes. The exit code and the combined stdout/stderr (which carries the trap line)
must match the reference. Programs that trap are not compared in --memory=off, where the stores are unchecked.
"""

import argparse
import concurrent.futures
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))

CONFIGS = [
    ["-O2", "--memory=fast", "--interleave=2"],
    ["-O2", "--memory=fast", "--interleave=4"],
    ["-O3", "--memory=off", "--interleave=2"],
    ["-O2", "--memory=strict", "--interleave=4"],
    ["-O2", "--memory=off", "--interleave=4"],
    ["-O3", "--memory=fast", "--interleave=2"],
]


def gen(seed):
    r = random.Random(seed)
    ns = r.randint(2, 6)
    names = ["s%d" % k for k in range(ns)]
    consts = [r.getrandbits(63) | 1 for _ in range(4)]
    ty = r.choice(["u64", "u64", "u32", "i64"])

    def lit(v):
        if ty == "u64":
            return "%du64" % (v & ((1 << 64) - 1))
        if ty == "u32":
            return "%du32" % (v & 0xFFFFFFFF)
        return "%d" % (v & 0x3FFFFFFF)

    def pexpr(avail):
        k = r.choice(["add", "xor", "mul", "shr", "mulc", "addc"])
        a = r.choice(avail)
        b = r.choice(avail)
        if k == "add":
            return "%s + %s" % (a, b)
        if k == "xor":
            return "%s ^ %s" % (a, b)
        if k == "mul":
            return "%s * %s" % (a, b)
        if k == "shr":
            return "%s ^ (%s >> %d)" % (a, b, r.randint(1, 13))
        if k == "mulc":
            return "%s * %s" % (a, lit(consts[r.randrange(4)]))
        return "%s + %s" % (a, lit(consts[r.randrange(4)]))

    p_lines = []
    pav = ["iv", "seedv", "ctr"]
    for k in range(r.randint(1, 3)):
        p_lines.append("        let p%d: %s = %s" % (k, ty, pexpr(pav)))
        pav.append("p%d" % k)
    init = ["        var %s: %s = %s" % (n, ty, pexpr(pav)) for n in names]
    l_lines = ["            %s = %s" % (n, pexpr(names)) for n in names]
    rounds = str(r.randint(3, 40)) if r.choice(["const", "const", "runtime"]) == "const" else "rounds"
    i0 = r.choice([0, 0, 0, 1, 5])
    step = r.choice([1, 1, 1, 2, 3])
    j0 = r.choice([0, 0, 0, 1, 2])
    jstep = r.choice([1, 1, 1, 2])
    jcmp = r.choice(["<", "<", "<="])
    use_ld = r.random() < 0.4
    use_vdiv = r.random() < 0.2 and ty != "i64"
    trapv = r.random() < 0.35
    ta = r.choice(list(range(12)) + [99])
    tb = r.choice(list(range(12)) + [99])
    use_div = r.random() < 0.3
    use_memdep = r.random() < 0.3
    use_chain = r.random() < 0.6
    ctr_upd = r.random() < 0.7
    comb = " ^ ".join(names)
    e = []
    if trapv:
        use_memdep = use_div = use_vdiv = False
    if use_ld:
        e.append("        let ld: %s = srcv[(i * 5 + 3) & 63]" % ty)
        comb += " ^ ld"
    if trapv:
        e.append("        let da: i64 = 1 - ((((%d - i) | (i - %d)) >> 63) & 1)" % (ta, ta))
        e.append("        let db: i64 = 1 - ((((%d - i) | (i - %d)) >> 63) & 1)" % (tb, tb))
        e.append("        out[i + da * 1000] = %s" % comb)
        e.append("        out2[i + db * 1000] = %s" % comb)
    else:
        e.append("        out[i] = %s" % comb)
    if use_vdiv:
        e.append("        out3[i] = (%s) / (%s | %s)" % (comb, names[0], lit(1)))
    if use_memdep:
        e.append("        out2[i + 1] = out2[i] * %s + (%s)" % (lit(5), comb))
    if use_div and not use_vdiv:
        e.append(("        out3[i] = (%s) / dv" % comb.replace("^", "+")) if ty != "u32" else ("        out3[i] = (%s) / dvu" % comb))
    if use_chain:
        e.append("        acc = acc * %s + (%s)" % (lit(31), comb))
    if ctr_upd:
        e.append("        ctr = ctr * %s + %s" % (lit(consts[0]), lit(7)))
    src = ["import std.io"]
    src.append("@inline(never)")
    src.append("fn kernel(out: []%s, out2: []%s, out3: []%s, srcv: []%s, n: i64, rounds: i64, seedv: %s, dv: %s, dvu: %s) -> %s {"
               % (ty, ty, ty, ty, ty, ty, ty, ty))
    src.append("    var acc: %s = %s" % (ty, lit(17)))
    src.append("    var ctr: %s = seedv" % ty)
    src.append("    var i: i64 = %d" % i0)
    src.append("    while i < n {")
    src.append("        let iv: %s = i as %s" % (ty, ty))
    src.extend(p_lines)
    src.extend(init)
    src.append("        var j: i64 = %d" % j0)
    src.append("        while j %s %s {" % (jcmp, rounds))
    src.extend(l_lines)
    src.append("            j += %d" % jstep)
    src.append("        }")
    src.extend(e)
    src.append("        i += %d" % step)
    src.append("    }")
    src.append("    return acc ^ ctr")
    src.append("}")
    src.append("fn main() -> i64 {")
    src.append("    var h: %s = 0" % ty)
    src.append("    for n in 0..14 {")
    for nm, v in (("a", 3), ("b", 1), ("c", 2)):
        src.append("        var %s: [70]%s" % (nm, ty))
    src.append("        for q in 0..70 { a[q] = %s; b[q] = %s; c[q] = %s }" % (lit(3), lit(1), lit(2)))
    src.append("        var sv: [64]%s" % ty)
    src.append("        for q in 0..64 { sv[q] = %s * (q as %s) + %s }" % (lit(r.getrandbits(20)), ty, lit(9)))
    src.append("        let rr = kernel(a[0..n], b[0..(n + 1)], c[0..n], sv[..], n, %d, %s, %s, %s)"
               % (r.choice([1, 2, 5, 9]), lit(r.getrandbits(40)), lit(r.choice([3, 7, 1000003])), lit(r.choice([3, 7, 1000003]))))
    src.append("        h = h * %s + rr" % lit(1000003))
    src.append("        for q in 0..n { h = h * %s + a[q] + c[q] }" % lit(131))
    src.append("        for q in 0..(n + 1) { h = h * %s + b[q] }" % lit(137))
    src.append("    }")
    src.append("    io_print_i64((h as i64) & 0x7FFFFFFFFFFFFFFF)")
    src.append("    io_println(\"\")")
    src.append("    return 0")
    src.append("}")
    return "\n".join(src) + "\n", trapv


def build_run(ficshc, path, tag, flags):
    out = path[:-4] + "_" + tag
    c = subprocess.run([ficshc, "-I", ROOT] + flags + [path, "-o", out], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if c.returncode != 0:
        return ("COMPILE", c.stderr[:200], 0)
    rep = subprocess.run([ficshc, "-I", ROOT, "--opt-report"] + flags + [path, "-o", out], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True).stderr
    m = re.search(r"loops interleaved x2/x4:\s*(\d+) / (\d+)", rep)
    fired = int(m.group(1)) + int(m.group(2)) if m else 0
    try:
        p = subprocess.run([out], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        return ("TIMEOUT", "", fired)
    os.remove(out)
    return (p.returncode, p.stdout.strip() + "|" + p.stderr.strip()[:80], fired)


def one(args):
    ficshc, seed, work = args
    p = os.path.join(work, "f%d.fsc" % seed)
    text, trapv = gen(seed)
    with open(p, "w") as f:
        f.write(text)
    base = build_run(ficshc, p, "base", ["-O0", "--memory=fast"])
    bad = []
    fired_any = 0
    for flags in CONFIGS:
        if trapv and "--memory=off" in flags:
            continue
        res = build_run(ficshc, p, "t", flags)
        fired_any += res[2]
        if res[:2] != base[:2]:
            bad.append((" ".join(flags), res[:2], base[:2]))
    if not bad:
        os.remove(p)
    return seed, bad, fired_any, base[0] == 134


def main() -> int:
    ap = argparse.ArgumentParser(description="Loop-interleaving differential fuzzer")
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    ap.add_argument("--seeds", type=int, default=100)
    ap.add_argument("--seed-offset", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=min(8, max(1, os.cpu_count() or 4)))
    ap.add_argument("--keep-dir", default="")
    args = ap.parse_args()
    work = args.keep_dir or tempfile.mkdtemp(prefix="il_fuzz_")
    os.makedirs(work, exist_ok=True)
    total = fired = trap_fired = nbad = 0
    jobs = [(args.ficshc, args.seed_offset + k, work) for k in range(args.seeds)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as ex:
        for seed, bad, f, trapped in ex.map(one, jobs):
            total += 1
            fired += 1 if f else 0
            trap_fired += 1 if (f and trapped) else 0
            if bad:
                nbad += 1
                print("MISMATCH seed %d (program kept in %s): %s" % (seed, work, bad[:2]), flush=True)
    if not args.keep_dir and nbad == 0:
        shutil.rmtree(work, ignore_errors=True)
    print("=== Loop-interleaving differential summary (%d programs): %d interleaved a nest, %d of those trap at run time, %d mismatches ==="
          % (total, fired, trap_fired, nbad))
    if fired == 0:
        print("error: no program was interleaved, the generator no longer reaches the pass", file=sys.stderr)
        return 1
    return 1 if nbad else 0


if __name__ == "__main__":
    sys.exit(main())
