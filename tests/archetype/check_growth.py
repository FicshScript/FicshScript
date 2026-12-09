#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""The rollback when a compiler hash table grows during a template check (see gen_growth.py).

usage: check_growth.py <ficshc> <repo_root>

For each family (generic-instance and function tables, the struct table, the type table) the program size n is swept
across the point where the table doubles during the check. Every compile must pass the state hash with the same
output as a plain `--check`; and some n of every family must have made the compiler rebuild a table that grew
(--debug-archetype-report says so), so that the path is known to have run.
"""
import os
import re
import subprocess
import sys
import tempfile

C, REPO = sys.argv[1], sys.argv[2]
GEN = os.path.join(REPO, "tests", "archetype", "gen_growth.py")
FAMILIES = [("fn", range(4072, 4101)), ("struct", range(4072, 4101)), ("type", range(16352, 16385))]
bad = []
with tempfile.TemporaryDirectory() as td:
    path = os.path.join(td, "g.fsc")
    for kind, ns in FAMILIES:
        grew = 0
        for n in ns:
            with open(path, "w") as f:
                subprocess.run([sys.executable, GEN, kind, str(n)], stdout=f, check=True)
            r = subprocess.run([C, "--check", "--debug-archetype-state", "--debug-archetype-report", path],
                               capture_output=True, text=True, timeout=30)
            plain = subprocess.run([C, "--check", path], capture_output=True, text=True, timeout=30)
            if r.returncode != 0 or plain.returncode != 0 or plain.stderr != "" or "left compiler state" in r.stderr:
                bad.append(f"{kind} n={n}: exit {r.returncode}/{plain.returncode}\n{r.stderr[:300]}{plain.stderr[:300]}")
            if re.search(r"hash table\(s\) grew during a check", r.stderr):
                grew += 1
        if grew == 0:
            bad.append(f"{kind}: no n in {ns.start}..{ns.stop - 1} made a table grow during the check; move the range")
if bad:
    print("FAIL: table growth during a template check")
    for b in bad:
        print("  " + b)
    sys.exit(1)
print("  ok: tables that grow during a template check are rebuilt at their old size (generic instances/functions, structs, types)")
