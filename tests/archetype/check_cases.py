#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Runs every tests/archetype/cases/*.fsc against the archetype check (generic templates checked where they are written).

usage: check_cases.py <ficshc> <repo_root> <cases_dir>

A case is one program. Its leading `//` lines (after the license header) hold the expectations, one per line:
  rc: <n>              exit code of `ficshc --check` (0 or 1)
  error: <line>: <t>   one expected error (repeatable, in output order): the line, and a substring of the message
  note: <text>         one expected "in ..." note line, in order, over all the errors (repeatable); a substring
  notes: skip          do not compare the notes (the long chains of the depth-limit error)
  layout: subset       with another placeholder layout the errors found may only be fewer (a statement whose
                       validity depends on the size of T ends the body), never different; the default is equal
  partly: a, b         the templates the report lists as only partly checked (sorted; empty = none)
  checked: <n>         the number of templates the check ran over
Every case is run
  1. as `--check --debug-archetype-state --debug-archetype-report` (the state hash must pass) and compared with the
     expectations;
  2. with the placeholder size and alignment set to 1, 2, 4, 16 and 64, and with the forced hash-table rebuild: the
     errors, the notes and the exit code must be those of run 1 (the layout of T cannot change what is found; see
     `layout: subset` for the one way it can hide an error);
  3. with --diagnostics=json: the same errors, and (when the case expects notes) the outermost instantiation entry
     of every error is the template itself, marked "placeholder": true, with the template's name from the note;
  4. with --max-errors=1: one error at most;
  5. as a plain compile: no output file when the check fails; when it passes, the program runs and exits with 0.
Every compiler run is under `timeout 5`.
"""
import json
import os
import re
import subprocess
import sys
import tempfile

C, REPO, CASES = sys.argv[1], sys.argv[2], sys.argv[3]
failures = []


def fail(case, msg):
    failures.append(f"{case}: {msg}")


def run(args, **kw):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=5, **kw)
    except subprocess.TimeoutExpired:
        return None


def split_diag(stderr):
    errors, notes, report = [], [], []
    for ln in stderr.splitlines():
        m = re.match(r"ficshc error \[[^:\]]+:(\d+):\d+\]: (.*)$", ln)
        if m:
            errors.append((int(m.group(1)), re.sub(r" \(near '.*'\)$", "", m.group(2))))
        elif ln.startswith("note: in "):
            notes.append(ln)
        elif ln.startswith("archetype check: "):
            report.append(ln)
    return errors, notes, report


def parse_expect(path):
    exp = {"error": [], "note": []}
    with open(path) as f:
        for ln in f:
            if not ln.strip():
                continue  # the blank line after the license header
            if not ln.startswith("//"):
                break
            m = re.match(r"// (rc|error|note|notes|layout|partly|checked):\s*(.*)$", ln.rstrip("\n"))
            if not m:
                continue
            k, v = m.group(1), m.group(2)
            if k == "error":
                mm = re.match(r"(\d+): (.*)$", v)
                exp["error"].append((int(mm.group(1)), mm.group(2)))
            elif k == "note":
                exp["note"].append(v)
            elif k == "notes":
                exp["notes_skip"] = v == "skip"
            elif k == "layout":
                exp["layout_subset"] = v == "subset"
            elif k == "partly":
                exp["partly"] = sorted(x.strip() for x in v.split(",") if x.strip())
            elif k == "rc":
                exp["rc"] = int(v)
            elif k == "checked":
                exp["checked"] = int(v)
    return exp


def check_case(path):
    name = os.path.basename(path)
    exp = parse_expect(path)
    base = [C, "--check", "-I", REPO]
    hashed = base + ["--debug-archetype-state", "--debug-archetype-report"]

    r = run(hashed + [path])
    if r is None:
        return fail(name, "timed out (5 s)")
    if r.returncode == 70 or "left compiler state changed" in r.stderr:
        return fail(name, "state hash failed: " + r.stderr.strip().splitlines()[0])
    errors, notes, report = split_diag(r.stderr)
    if r.returncode != exp["rc"]:
        fail(name, f"exit {r.returncode}, expected {exp['rc']}\n{r.stderr}")
    if len(errors) != len(exp["error"]):
        fail(name, f"{len(errors)} errors, expected {len(exp['error'])}\n{r.stderr}")
    for (ln, msg), (eln, emsg) in zip(errors, exp["error"]):
        if ln != eln or emsg not in msg:
            fail(name, f"error at line {ln} '{msg}', expected line {eln} containing '{emsg}'")
    if not errors and exp["error"]:
        fail(name, "no errors, expected " + str(exp["error"]))
    if not exp.get("notes_skip"):
        if len(notes) != len(exp["note"]):
            fail(name, f"{len(notes)} notes, expected {len(exp['note'])}\n{r.stderr}")
        for got, want in zip(notes, exp["note"]):
            if want not in got:
                fail(name, f"note '{got}' does not contain '{want}'")
    partly = sorted(re.match(r"archetype check: partly checked \(.*\): (\S+) at ", x).group(1)
                    for x in report if "partly checked" in x)
    if "partly" in exp and partly != exp["partly"]:
        fail(name, f"partly checked {partly}, expected {exp['partly']}")
    counts = [x for x in report if "templates checked" in x]
    if "checked" in exp:
        got = int(counts[0].split()[2]) if counts else -1
        if got != exp["checked"]:
            fail(name, f"{got} templates checked, expected {exp['checked']}")

    # 2. the layout of the placeholder types and the forced rebuild change nothing
    for extra in ("--debug-archetype-layout=1", "--debug-archetype-layout=2", "--debug-archetype-layout=4",
                  "--debug-archetype-layout=16", "--debug-archetype-layout=64", "--debug-archetype-rebuild"):
        r2 = run(hashed + [extra, path])
        if r2 is None:
            fail(name, f"{extra}: timed out")
            continue
        e2, n2, _ = split_diag(r2.stderr)
        if exp.get("layout_subset") and "layout" in extra:
            if r2.returncode not in (0, 1) or any(e not in errors for e in e2) or (e2 and r2.returncode != 1):
                fail(name, f"{extra}: reports an error the default layout does not\n{r2.stderr}")
        elif r2.returncode != r.returncode or e2 != errors or n2 != notes:
            fail(name, f"{extra}: output differs from the default run\n{r2.stderr}")

    # 3. JSON
    rj = run(base + ["--diagnostics=json", path])
    if rj is None:
        return fail(name, "--diagnostics=json: timed out")
    diags = [json.loads(x) for x in rj.stdout.splitlines() if x.strip()]
    if [(d["line"], d["message"]) for d in diags] != errors:
        fail(name, f"JSON errors {[(d['line'], d['message']) for d in diags]} differ from text errors {errors}")
    for d in diags:
        ins = d.get("instantiations")
        if not exp["note"] and not exp.get("notes_skip"):
            if ins:
                fail(name, f"JSON error at line {d['line']} carries instantiation entries, expected none: {d}")
            continue
        if not ins or not ins[-1].get("placeholder"):
            fail(name, f"JSON error at line {d['line']} lacks the placeholder instantiation entry: {d}")
            continue
        if not any(ins[-1]["name"] in n for n in notes) or any(i.get("placeholder") for i in ins[:-1]):
            fail(name, f"JSON root entry {ins[-1]['name']} does not match the notes {notes}")

    # 4. --max-errors=1
    r1 = run(base + ["--max-errors=1", path])
    if r1 is None:
        return fail(name, "--max-errors=1: timed out")
    e1, _, _ = split_diag(r1.stderr)
    if len(e1) > 1 or (exp["error"] and (r1.returncode != 1 or e1 != errors[:1])):
        fail(name, f"--max-errors=1 gave {e1} (rc {r1.returncode}), expected the first of {errors}")

    # 5. a plain compile
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "a.out")
        rp = run([C, "-I", REPO, path, "-o", out])
        if rp is None:
            return fail(name, "compile: timed out")
        if exp["rc"] == 1:
            if rp.returncode != 1 or os.path.exists(out):
                fail(name, f"compile: exit {rp.returncode}, output file exists: {os.path.exists(out)}")
        else:
            if rp.returncode != 0 or not os.path.exists(out):
                fail(name, f"compile: exit {rp.returncode}\n{rp.stderr}")
            else:
                rr = subprocess.run([out], capture_output=True, timeout=10)
                if rr.returncode != 0:
                    fail(name, f"the compiled program exited with {rr.returncode}, expected 0")


cases = sorted(f for f in os.listdir(CASES) if f.endswith(".fsc"))
for f in cases:
    check_case(os.path.join(CASES, f))
if failures:
    print("FAIL: archetype check cases")
    for x in failures:
        print("  " + x)
    sys.exit(1)
print(f"  ok: {len(cases)} archetype cases (errors, notes, text and JSON, layouts 1/2/4/16/64, forced rebuild, state hash)")
