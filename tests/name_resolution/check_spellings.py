#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Builds multi-file cases from different working directories and with different spellings of the entry file and of
the -I directories; every spelling must behave the same.

usage: check_spellings.py <ficshc> <repo_root> <cases_dir>

A module is named by the way its file is reached (the entry file by the path typed on the command line, an imported
file by its import stem), so a file reached under another spelling than its import stem used to get no import edge.
For each case in CASES the spellings are:
  own dir      cwd = the case directory, `main.fsc` and `./main.fsc`
  repo root    cwd = the repository root, `tests/name_resolution/cases/<case>/main.fsc`, with and without `./`
  inside ..    cwd = the cases directory, `<case>/../<case>/main.fsc`
  unrelated    cwd = an empty directory, the absolute path; and cwd = a directory two levels down, the relative
               path made of `..` components
A case that must run exits with the code of its `expect` file in every spelling, and its `--dump-ir=pre` output is
the same in every spelling. A case with `error` lines must fail in every spelling with those diagnostics, so the
module named after `add 'import ...'` is the same stem everywhere. `flags -I <dir>` is spelled like the entry file.
"""
import os
import subprocess
import sys
import tempfile

C, REPO, CASES = sys.argv[1], sys.argv[2], sys.argv[3]
NAMES = ["md_dup", "md_selfimp", "spell_plain", "spell_inc", "spell_stems", "spell_err", "spell_inc_err",
         "main_import_own", "main_import_deep"]
failures = []
ran = 0


def parse(path):
    d = {"main": "main.fsc", "flags": [], "exit": 0, "error": []}
    for line in open(path).read().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        key, _, val = line.partition(" ")
        if key == "flags":
            d["flags"] += val.split()
        elif key == "exit":
            d["exit"] = int(val)
        elif key == "main":
            d["main"] = val.strip()
        elif key == "error":
            d["error"].append(val)
    return d


def spelled(path, cwd, dot=False):
    rel = os.path.relpath(path, cwd)
    return "./" + rel if dot else rel


def variants(case_dir, main, tmp):
    """(label, cwd, entry, mapper) where mapper spells a path inside the case directory the way the entry is."""
    name = os.path.basename(case_dir)
    entry_abs = os.path.join(case_dir, main)
    out = []
    out.append(("own dir", case_dir, main, lambda p: os.path.relpath(p, case_dir)))
    out.append(("own dir ./", case_dir, "./" + main, lambda p: "./" + os.path.relpath(p, case_dir)))
    out.append(("repo root", REPO, spelled(entry_abs, REPO), lambda p: spelled(p, REPO)))
    out.append(("repo root ./", REPO, spelled(entry_abs, REPO, True), lambda p: spelled(p, REPO, True)))
    inside = os.path.join(name, "..", name, main)
    out.append(("inside ..", CASES, inside, lambda p: os.path.join(name, "..", name, os.path.relpath(p, case_dir))))
    wd = os.path.join(tmp, "work")
    os.makedirs(wd, exist_ok=True)
    out.append(("absolute, unrelated cwd", wd, entry_abs, lambda p: p))
    deep = os.path.join(tmp, "a", "b")
    os.makedirs(deep, exist_ok=True)
    out.append(("relative with .., unrelated cwd", deep, spelled(entry_abs, deep), lambda p: spelled(p, deep)))
    return out


def run_case(name):
    global ran
    case_dir = os.path.abspath(os.path.join(CASES, name))
    exp = parse(os.path.join(case_dir, "expect"))
    tmp = tempfile.mkdtemp(prefix="nrspell_")
    base_ir = None
    for label, cwd, entry, mapper in variants(case_dir, exp["main"], tmp):
        ran += 1
        what = "%s [%s]" % (name, label)
        flags = []
        it = iter(exp["flags"])
        for f in it:
            flags.append(f)
            if f == "-I":
                flags.append(mapper(os.path.join(case_dir, next(it))))
        exe = os.path.join(tmp, "a.out")
        if os.path.exists(exe):
            os.remove(exe)
        cmd = [C, "-O2", "--memory=fast"] + flags + ["--dump-ir=pre", entry, "-o", exe]
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=120)
        out = r.stderr + r.stdout
        if exp["error"]:
            if r.returncode == 0:
                failures.append("%s: expected a compile error, but it compiled" % what)
                continue
            for s in exp["error"]:
                if s not in out:
                    failures.append("%s: diagnostic lacks %r; got: %s" % (what, s, out.strip()[:400]))
            continue
        if r.returncode != 0:
            failures.append("%s: compile failed: %s" % (what, out.strip()[:400]))
            continue
        p = subprocess.run([exe], capture_output=True, text=True, timeout=60)
        if p.returncode != exp["exit"]:
            failures.append("%s: exit %d, expected %d" % (what, p.returncode, exp["exit"]))
        # the lowered IR does not depend on how the files were spelled
        ir = r.stderr
        if base_ir is None:
            base_ir = ir
        elif ir != base_ir:
            failures.append("%s: --dump-ir=pre differs from the first spelling" % what)


for n in NAMES:
    run_case(n)

if failures:
    for f in failures:
        print("FAIL:", f)
    print("name_resolution spellings: %d builds, %d failures" % (ran, len(failures)))
    sys.exit(1)
print("name_resolution spellings: %d builds, 0 failures" % ran)
