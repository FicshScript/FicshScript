#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Hierarchical delta-debugging (ddmin) test-case minimizer for FicshScript.

Given a failing `.fsc` file and an oracle shell command (with `{src}` placeholder)
that exits 0 when the failure STILL reproduces, shrinks the program across:
  1. Top-level declaration blocks (balanced brace chunks)
  2. Line-level ddmin
  3. Balanced `{ ... }` block emptying
  4. Single-line / statement pruning to fixpoint

Example:
  python3 tests/tools/reduce.py \
    --src crash.fsc --out min_crash.fsc \
    --cmd './build/ficshc -O2 {src} -o /tmp/r.out; test $? -eq 139'
"""

import argparse
import os
import re
import subprocess
import sys
import tempfile


class Oracle:
    def __init__(self, cmd_tmpl: str, timeout: float):
        self.cmd_tmpl = cmd_tmpl
        self.timeout = timeout
        self.calls = 0
        self.work = tempfile.mkdtemp(prefix="ficsh_reduce_")
        self.cache = {}

    def close(self):
        try:
            for fn in os.listdir(self.work):
                os.remove(os.path.join(self.work, fn))
            os.rmdir(self.work)
        except OSError:
            pass

    def reproduces(self, text: str) -> bool:
        h = hash(text)
        if h in self.cache:
            return self.cache[h]
        self.calls += 1
        src = os.path.join(self.work, "cand.fsc")
        with open(src, "w", encoding="utf-8") as f:
            f.write(text)
        cmd = self.cmd_tmpl.replace("{src}", src)
        try:
            p = subprocess.run(cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=self.timeout)
            ok = p.returncode == 0
        except subprocess.TimeoutExpired:
            ok = False
        self.cache[h] = ok
        return ok


def split_top_decls(text: str):
    """Split source into top-level balanced chunks (decl + preceding comments/attrs)."""
    chunks = []
    cur = []
    depth = 0
    for line in text.splitlines(keepends=True):
        cur.append(line)
        # Lightweight brace balance outside simple string literals
        in_str = False
        esc = False
        for ch in line:
            if esc:
                esc = False
                continue
            if ch == "\\" and in_str:
                esc = True
            elif ch == '"':
                in_str = not in_str
            elif not in_str:
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth = max(0, depth - 1)
        s = line.strip()
        if depth == 0 and s and not s.startswith("@") and not s.startswith("//"):
            chunks.append("".join(cur))
            cur = []
    if cur:
        chunks.append("".join(cur))
    return chunks


def ddmin_seq(items, join_fn, oracle: Oracle):
    n = 2
    cur = list(items)
    while len(cur) >= 2:
        chunk_sz = max(1, len(cur) // n)
        reduced = False
        # 1. Try single chunk (keep only chunk i)
        for i in range(0, len(cur), chunk_sz):
            cand = cur[i : i + chunk_sz]
            if len(cand) < len(cur) and oracle.reproduces(join_fn(cand)):
                cur = cand
                n = 2
                reduced = True
                break
        if reduced:
            continue
        # 2. Try complement (delete chunk i)
        for i in range(0, len(cur), chunk_sz):
            cand = cur[:i] + cur[i + chunk_sz :]
            if cand and oracle.reproduces(join_fn(cand)):
                cur = cand
                n = max(n - 1, 2)
                reduced = True
                break
        if not reduced:
            if n >= len(cur):
                break
            n = min(len(cur), n * 2)
    return cur


def empty_brace_blocks(text: str, oracle: Oracle) -> str:
    """Try replacing non-empty balanced `{ ... }` bodies with `{}`."""
    cur = text
    idx = 0
    while idx < len(cur):
        pos = cur.find("{", idx)
        if pos < 0:
            break
        depth = 0
        end = -1
        for j in range(pos, len(cur)):
            if cur[j] == "{":
                depth += 1
            elif cur[j] == "}":
                depth -= 1
                if depth == 0:
                    end = j
                    break
        if end > pos + 1 and cur[pos + 1 : end].strip():
            cand = cur[: pos + 1] + cur[end:]
            if oracle.reproduces(cand):
                cur = cand
                idx = pos + 2
                continue
        idx = pos + 1
    return cur


def minimize_text(text: str, oracle: Oracle) -> str:
    # Phase 1: top-level declaration chunks
    chunks = split_top_decls(text)
    if len(chunks) > 1:
        chunks = ddmin_seq(chunks, lambda xs: "".join(xs), oracle)
        text = "".join(chunks)

    # Phase 2: iterative fixpoint over lines and balanced block emptying
    while True:
        prev = text
        lines = text.splitlines(keepends=True)
        if len(lines) > 1:
            lines = ddmin_seq(lines, lambda xs: "".join(xs), oracle)
            text = "".join(lines)
        text = empty_brace_blocks(text, oracle)
        # Strip comment-only / blank lines
        stripped = "".join(l for l in text.splitlines(keepends=True) if l.strip() and not l.strip().startswith("//"))
        if stripped != text and oracle.reproduces(stripped):
            text = stripped
        if text == prev:
            break

    # Phase 3: token-level pruning inside each remaining line
    lines = text.splitlines()
    for i in range(len(lines)):
        # Try simplifying numeric literals or removing trailing `;`
        cand_line = re.sub(r"\s+", " ", lines[i]).strip()
        if cand_line != lines[i]:
            tmp = list(lines)
            tmp[i] = cand_line
            cand = "\n".join(tmp) + "\n"
            if oracle.reproduces(cand):
                lines = tmp
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Hierarchical ddmin reproducer minimizer for FicshScript")
    ap.add_argument("--src", required=True, help="Input failing .fsc file")
    ap.add_argument("--out", required=True, help="Output minimized .fsc path")
    ap.add_argument("--cmd", required=True, help="Oracle command with {src} placeholder (exit 0 = reproduces)")
    ap.add_argument("--timeout", type=float, default=15.0)
    args = ap.parse_args()

    with open(args.src, "r", encoding="utf-8", errors="ignore") as f:
        orig = f.read()

    oracle = Oracle(args.cmd, args.timeout)
    try:
        if not oracle.reproduces(orig):
            print("error: initial input does not reproduce failure under oracle command", file=sys.stderr)
            return 1
        reduced = minimize_text(orig, oracle)
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(reduced)
        print(
            f"ok: minimized {len(orig.splitlines())} -> {len(reduced.splitlines())} lines "
            f"({len(orig)} -> {len(reduced)} bytes) in {oracle.calls} oracle runs -> {args.out}"
        )
        return 0
    finally:
        oracle.close()


if __name__ == "__main__":
    sys.exit(main())
