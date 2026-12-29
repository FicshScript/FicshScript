#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Import-permutation test: name resolution must not depend on the order of the `import` lines.

usage: perm_check.py <ficshc> <repo_root> <perm_dir> [permutations_per_program] [seed]

Each program directory holds modules and an `expect` file (exit N / out LINE / error TEXT, as in check_cases.py).
The leading block of `import` lines of every file is permuted (the identity, the reverse, and seeded random
orders, the same for every run). For each order the program is built at -O0 and must:
  * produce the expected stdout and exit status (or, for an error program, the identical diagnostic), and
  * lower to the same IR: the set of functions, compared by name, with the operands that are table indices
    (`call`, `lea_global`, `lea_rodata`) and the type ids (`tid=`, the target of a `cast`) masked: function, global and type numbering follows
    load order, which the import order legitimately changes.
Binaries are not compared byte for byte: function layout follows load order.
"""
import hashlib
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile

C, REPO, PERM = sys.argv[1], sys.argv[2], sys.argv[3]
N = int(sys.argv[4]) if len(sys.argv) > 4 else 12
SEED = int(sys.argv[5]) if len(sys.argv) > 5 else 20261208
failures = []
builds = 0


def split_imports(text):
    """Returns (lines, indexes of the leading import lines)."""
    lines = text.split("\n")
    idx = []
    for i, ln in enumerate(lines):
        s = ln.strip()
        if s.startswith("import "):
            idx.append(i)
        elif s == "" or s.startswith("//"):
            continue
        else:
            break
    return lines, idx


def canonical_ir(dump):
    """Order-independent signature of an IR dump. Functions of different modules can share a name (the dump
    prints bare names), so each function is (name, masked body) and the list is sorted as a whole."""
    funcs = []
    for ln in dump.splitlines():
        m = re.match(r"^fn (\S+) \[", ln)
        if m:
            funcs.append((m.group(1), []))
            continue
        if not funcs or not ln.startswith(" "):
            continue
        ln = re.sub(r"\b(call|call_ext|lea_global|lea_rodata|lea_func)( imm=\d+)?", r"\1", ln)
        ln = re.sub(r" \(tid=\d+\)", "", ln)
        ln = re.sub(r"\b(cast v\d+) imm=\d+", r"\1", ln)
        # Trap sites carry the file number (assigned in order of first use) above the 20 line bits
        ln = re.sub(r"\b(\w+_trap|const_i)\b(.*? imm=)(\d+)", lambda k: k[1] + k[2] + str(int(k[3]) & 1048575), ln)
        funcs[-1][1].append(ln)
    h = hashlib.sha256()
    for name, body in sorted((n, "\n".join(b)) for n, b in funcs):
        h.update(name.encode() + b"\n" + body.encode() + b"\n")
    return h.hexdigest()[:16], len(funcs)


def parse_expect(path):
    e = {"exit": 0, "out": [], "error": []}
    for line in open(path).read().splitlines():
        k, _, v = line.partition(" ")
        if k == "exit":
            e["exit"] = int(v)
        elif k in ("out", "error"):
            e[k].append(v)
    return e


for prog in sorted(os.listdir(PERM)):
    pdir = os.path.join(PERM, prog)
    if not os.path.isfile(os.path.join(pdir, "expect")):
        continue
    exp = parse_expect(os.path.join(pdir, "expect"))
    files = {f: open(os.path.join(pdir, f)).read() for f in sorted(os.listdir(pdir)) if f.endswith(".fsc")}
    parsed = {f: split_imports(t) for f, t in files.items()}
    rng = random.Random(SEED)
    orders = []
    for k in range(N):
        order = {}
        for f, (lines, idx) in parsed.items():
            imps = [lines[i] for i in idx]
            if k == 0:
                p = imps[:]
            elif k == 1:
                p = imps[::-1]
            else:
                p = imps[:]
                rng.shuffle(p)
            order[f] = p
        orders.append(order)
    ref_ir = None
    for k, order in enumerate(orders):
        wd = tempfile.mkdtemp(prefix="nrperm_")
        for f, (lines, idx) in parsed.items():
            new = lines[:]
            for slot, ln in zip(idx, order[f]):
                new[slot] = ln
            with open(os.path.join(wd, f), "w") as fh:
                fh.write("\n".join(new))
        exe = os.path.join(wd, "a.out")
        r = subprocess.run([C, "-O0", "--dump-ir=pre", "-I", REPO, "main.fsc", "-o", exe],
                           cwd=wd, capture_output=True, text=True, timeout=120)
        builds += 1
        label = "%s order #%d (%s)" % (prog, k, "; ".join(",".join(x.split()[1] for x in order[f]) for f in sorted(order) if len(order[f]) > 1)[:90])
        if exp["error"]:
            diag = [ln for ln in r.stderr.splitlines() if "ficshc error" in ln]
            if r.returncode == 0 or not diag:
                failures.append("%s: expected a compile error" % label)
                continue
            msg = re.sub(r"^ficshc error \[[^\]]*\]: ", "", diag[0])
            for s in exp["error"]:
                if s not in msg:
                    failures.append("%s: diagnostic %r lacks %r" % (label, msg[:200], s))
            if ref_ir is None:
                ref_ir = msg
            elif msg != ref_ir:
                failures.append("%s: diagnostic differs from the first order: %r vs %r" % (label, msg[:200], ref_ir[:200]))
            shutil.rmtree(wd, ignore_errors=True)
            continue
        if r.returncode != 0:
            failures.append("%s: compile failed: %s" % (label, r.stderr.strip().splitlines()[-1][:200] if r.stderr.strip() else "?"))
            continue
        p = subprocess.run([exe], capture_output=True, text=True, timeout=30, cwd=wd)
        if p.returncode != exp["exit"] or p.stdout.splitlines() != exp["out"]:
            failures.append("%s: exit %d stdout %r, expected exit %d stdout %r" % (label, p.returncode, p.stdout.splitlines(), exp["exit"], exp["out"]))
        sig = canonical_ir(r.stderr)
        if ref_ir is None:
            ref_ir = sig
        elif sig != ref_ir:
            failures.append("%s: canonical IR %s differs from the first order's %s" % (label, sig, ref_ir))
        shutil.rmtree(wd, ignore_errors=True)

for f in failures:
    print("FAIL " + f)
print("name_resolution permutations: %d builds, %d failures" % (builds, len(failures)))
sys.exit(1 if failures else 0)
