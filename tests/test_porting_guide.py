#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Compile the examples of docs/porting.md and check the messages the guides quote.

Each `ficsh` block follows a comment with its outcome: `ok` (no errors, no warnings), `error: TEXT` or `warning: TEXT`.
"""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CC = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "build/ficshc"
errors = []


def examples():
    text = (ROOT / "docs/porting.md").read_text()
    marked = re.findall(r"<!-- (.+?) -->\n```ficsh\n(.*?)```", text, re.S)
    if len(marked) != text.count("```ficsh\n"):
        errors.append("docs/porting.md: a 'ficsh' block has no comment with its outcome")
    with tempfile.TemporaryDirectory() as tmp:
        for i, (want, code) in enumerate(marked):
            path = Path(tmp) / f"example{i}.fsc"
            path.write_text(code)
            r = subprocess.run([CC, "-I", ROOT, "--check", "--max-errors=0", path], cwd=tmp, text=True, capture_output=True)
            out = r.stdout + r.stderr
            kind, _, quote = want.partition(": ")
            if r.returncode != (kind == "error") or quote not in out or (kind == "ok" and out.strip()):
                errors.append(f"docs/porting.md: expected {want!r}, exit code {r.returncode} for\n{code}{out}")
    return len(marked)


def messages():
    """The first column of the tables under a heading that lists messages must quote the compiler or its runtime."""
    source = "".join(p.read_text() for p in sorted((ROOT / "compiler").rglob("*.fsc")))
    count = 0
    for name, head in (("porting.md", "| Message |"), ("agent_guide.md", "| Message contains |")):
        table = (ROOT / "docs" / name).read_text().split(head)
        if len(table) != 2:
            errors.append(f"docs/{name}: expected one table that starts with '{head}'")
            continue
        for row in table[1].split("\n\n")[0].split("\n")[2:]:
            for quote in re.findall(r"`([^`]+)`", row.split(" | ")[0]):
                count += 1
                if quote not in source:
                    errors.append(f"docs/{name}: no message contains '{quote}'")
    return count


n = examples()
m = messages()
if errors:
    print("\n\n".join(errors))
    sys.exit("FAIL [porting guide]")
print(f"  ok: {n} examples of the porting guide and {m} quoted messages")
