#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Compare compile-time f64 constant folding against exact IEEE-754 results."""

import argparse
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))


def f64_bits(v: float) -> int:
    return struct.unpack("<Q", struct.pack("<d", v))[0]


def fmt_lit(v: float) -> str:
    s = repr(v)
    if "e" in s and "." not in s:
        a, b = s.split("e")
        s = a + ".0e" + b
    return s.replace("e+", "e")


def rand_val(rng: random.Random, kind: str) -> float:
    if kind == "typical":
        return rng.choice([
            round(rng.uniform(-100, 100), rng.choice([0, 1, 2, 3])),
            rng.choice([0.1, 0.2, 0.3, 3.0, 1.1, 9.81, 3.14159265358979, 1e-3, 1e6, 2.5]),
        ]) + 0.0
    bits = rng.getrandbits(52) | (rng.randint(1023 - 60, 1023 + 60) << 52) | (rng.getrandbits(1) << 63)
    return struct.unpack("<d", struct.pack("<Q", bits))[0]


def run_kind(ficshc: str, seed: int, count: int, kind: str, work: str) -> int:
    rng = random.Random(seed)
    lines = [
        "import std.io",
        "union BF { d: f64, u: u64 }",
        "fn bits(v: f64) -> u64 { var b: BF; b.d = v; return b.u }",
    ]
    body = []
    expected = []
    for i in range(count):
        a = rand_val(rng, kind)
        b = rand_val(rng, kind)
        op = rng.choice("+-*/")
        if op == "/" and b == 0.0:
            b = 1.0
        exp = a + b if op == "+" else a - b if op == "-" else a * b if op == "*" else a / b
        lines.append(f"const C{i} = ({fmt_lit(a)}) {op} ({fmt_lit(b)})")
        body.append(f'    io_print_hex(bits(C{i})); io_println("")')
        expected.append((a, op, b, exp))
    lines += ["fn main() -> i64 {"] + body + ["    return 0", "}"]

    src = os.path.join(work, f"cf_{kind}.fsc")
    binp = os.path.join(work, f"cf_{kind}.bin")
    with open(src, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    c = subprocess.run([ficshc, "-I", ROOT, "-O0", src, "-o", binp], capture_output=True, text=True, timeout=30)
    if c.returncode != 0:
        print(f"FAIL [const_f64 {kind}] compile rc={c.returncode}: {c.stderr[:300]}", file=sys.stderr)
        return 1
    r = subprocess.run([binp], capture_output=True, text=True, timeout=15)
    if r.returncode != 0:
        print(f"FAIL [const_f64 {kind}] run rc={r.returncode}: {r.stderr[:200]}", file=sys.stderr)
        return 1
    got = r.stdout.split()
    if len(got) != len(expected):
        print(f"FAIL [const_f64 {kind}] output lines {len(got)} != {len(expected)}", file=sys.stderr)
        return 1
    bad = 0
    for idx, ((a, op, b, exp), g) in enumerate(zip(expected, got)):
        if int(g, 16) != f64_bits(exp):
            bad += 1
            if bad <= 6:
                print(f"FAIL [const_f64 {kind}] C{idx}: ({a!r} {op} {b!r}) got={g} want={hex(f64_bits(exp))}", file=sys.stderr)
    print(f"const_f64 ({kind}, seed={seed}): {count - bad}/{count} exact")
    return bad


def main() -> int:
    ap = argparse.ArgumentParser(description="Compile-time f64 constant-folding IEEE-754 oracle")
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    ap.add_argument("--seed-offset", type=int, default=0)
    ap.add_argument("--count", type=int, default=200, help="Expressions per distribution (typical + random)")
    args = ap.parse_args()
    work = tempfile.mkdtemp(prefix="ficsh_constf_")
    try:
        bad = 0
        bad += run_kind(args.ficshc, 1 + args.seed_offset, args.count, "typical", work)
        bad += run_kind(args.ficshc, 100001 + args.seed_offset, args.count, "random", work)
        if bad:
            print(f"FAIL [const_f64]: {bad} constant-folding bit mismatch(es)", file=sys.stderr)
            return 1
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
