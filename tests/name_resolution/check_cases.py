#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Runs every case directory under tests/name_resolution/cases/ against the name-resolution rule.

usage: check_cases.py <ficshc> <repo_root> <cases_dir>

A case directory holds the program's modules and an `expect` file, one directive per line:
  main <file>        entry file (default main.fsc)
  flags <args...>    extra ficshc arguments
  exit <n>           the program must exit with n (default 0); not used when `error` is given
  out <text>         one expected stdout line (repeatable; when absent stdout is not checked)
  error <text>       compilation must fail and the diagnostic must contain <text> (repeatable)
  warn <text>        compilation must succeed and stderr must contain <text> (repeatable)
  nowarn <text>      stderr must not contain <text> (repeatable)
  json <text>        compile with --diagnostics=json added; stdout must contain <text> (also for an `error` case)
Every case is built at -O0 and -O2 with --memory=fast and at -O2 with --memory=off; all three must agree.
"""
import os
import subprocess
import sys
import tempfile

C, REPO, CASES = sys.argv[1], sys.argv[2], sys.argv[3]
CONFIGS = [["-O0", "--memory=fast"], ["-O2", "--memory=fast"], ["-O2", "--memory=off"]]
failures = []
ran = 0


def parse(path):
    d = {"main": "main.fsc", "flags": [], "exit": 0, "out": [], "error": [], "warn": [], "nowarn": [], "json": []}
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
        elif key in d:
            d[key].append(val)
        else:
            raise SystemExit("bad directive in %s: %s" % (path, line))
    return d


def run_case(name, cdir, exp):
    global ran
    for cfg in CONFIGS:
        label = "%s [%s]" % (name, " ".join(cfg))
        ran += 1
        exe = os.path.join(tempfile.mkdtemp(prefix="nrcase_"), "a.out")
        flags = cfg + exp["flags"] + (["--diagnostics=json"] if exp["json"] else [])
        r = subprocess.run([C] + flags + ["-I", REPO, exp["main"], "-o", exe],
                           cwd=cdir, capture_output=True, text=True, timeout=120)
        err = r.stderr + (r.stdout if not exp["json"] else "")
        if exp["error"]:
            if r.returncode == 0:
                failures.append("%s: expected a compile error, but it compiled" % label)
                continue
            for s in exp["error"]:
                if s not in r.stderr + r.stdout:
                    failures.append("%s: diagnostic lacks %r; got: %s" % (label, s, (r.stderr + r.stdout).strip()[:300]))
            for s in exp["json"]:
                if s not in r.stdout:
                    failures.append("%s: JSON diagnostics lack %r; got: %s" % (label, s, r.stdout.strip()[:300]))
            continue
        if r.returncode != 0:
            failures.append("%s: compile failed: %s" % (label, (r.stderr + r.stdout).strip()[:300]))
            continue
        for s in exp["warn"]:
            if s not in err:
                failures.append("%s: stderr lacks %r; got: %s" % (label, s, err.strip()[:300]))
        for s in exp["nowarn"]:
            if s in err:
                failures.append("%s: stderr unexpectedly contains %r" % (label, s))
        for s in exp["json"]:
            if s not in r.stdout:
                failures.append("%s: JSON diagnostics lack %r; got: %s" % (label, s, r.stdout.strip()[:300]))
        if "--check" in exp["flags"]:
            continue
        p = subprocess.run([exe], capture_output=True, text=True, timeout=30, cwd=cdir)
        if p.returncode != exp["exit"]:
            failures.append("%s: exit %d, expected %d (stdout %r)" % (label, p.returncode, exp["exit"], p.stdout[:200]))
        if exp["out"] and p.stdout.splitlines() != exp["out"]:
            failures.append("%s: stdout %r, expected %r" % (label, p.stdout.splitlines(), exp["out"]))


for name in sorted(os.listdir(CASES)):
    cdir = os.path.join(CASES, name)
    ef = os.path.join(cdir, "expect")
    if os.path.isfile(ef):
        run_case(name, os.path.abspath(cdir), parse(ef))

for f in failures:
    print("FAIL " + f)
print("name_resolution cases: %d builds, %d failures" % (ran, len(failures)))
sys.exit(1 if failures else 0)
