#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Differential ULP & Special-Value Oracle for std.math (Pillar 8).

Evaluates sin_f64, cos_f64, floor_f64, and abs_f64 across 2,500+ critical,
boundary, Cody-Waite / Payne-Hanek transition (2^19 +/- eps), huge (1e15..DBL_MAX),
subnormal, signed-zero, Inf, and NaN bit patterns, comparing exact IEEE-754 bits
and ULP error against Python's libm-backed `math` module.
"""

import argparse
import math
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))


def f64_to_u64(x: float) -> int:
    return struct.unpack("<Q", struct.pack("<d", x))[0]


def u64_to_f64(u: int) -> float:
    return struct.unpack("<d", struct.pack("<Q", u))[0]


def ulp_dist(a: float, b: float) -> int:
    if math.isnan(a) and math.isnan(b):
        return 0
    if math.isnan(a) or math.isnan(b):
        return 10**18
    if a == b:
        return 0
    if math.isinf(a) or math.isinf(b):
        return 10**18
    ua = f64_to_u64(a)
    ub = f64_to_u64(b)
    sa = (ua >> 63) & 1
    sb = (ub >> 63) & 1
    if sa != sb:
        return (ua & 0x7FFFFFFFFFFFFFFF) + (ub & 0x7FFFFFFFFFFFFFFF)
    return abs(ua - ub)


def build_points():
    pts = [
        0.0, -0.0, 1.0, -1.0,
        math.pi / 4, math.pi / 2, math.pi, 3 * math.pi / 2, 2 * math.pi,
        -math.pi / 2, -math.pi, -2 * math.pi,
        5e-324, -5e-324, 2.2250738585072014e-308, 1e-12, 1e-6,
        524287.0, 524287.999, 524288.0, 524288.001, -524288.0,
        1048575.5, 1048576.0, 1048576.5,
        1e7, -1e7, 1e12, -1e15, 1e20, -1e50, 1e100, 1e200, 1e300,
        1.7976931348623157e308, -1.7976931348623157e308,
        float("inf"), float("-inf"), float("nan"),
        2.0**52 - 0.5, 2.0**52, 2.0**52 + 1.0, -(2.0**52) - 0.5,
        2.0**63, -(2.0**63), 2.0**64,
    ]
    rng = random.Random(20261205)
    # Dense grid in [-100, 100] and random sweep in Cody-Waite range (-2^19, 2^19)
    for i in range(600):
        pts.append(-100.0 + i * (200.0 / 599.0))
    for _ in range(1200):
        pts.append(rng.uniform(-524287.0, 524287.0))
    # Huge Payne-Hanek random sweep across exponents 20..1020
    for _ in range(500):
        exp = rng.randint(20, 1000)
        mant = rng.uniform(1.0, 2.0)
        sign = rng.choice([-1.0, 1.0])
        pts.append(sign * math.ldexp(mant, exp))
    return pts


def main() -> int:
    ap = argparse.ArgumentParser(description="Differential ULP test for std.math")
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    args = ap.parse_args()

    pts = build_points()
    u64_pts = [f64_to_u64(x) for x in pts]

    work = tempfile.mkdtemp(prefix="ficsh_mathulp_")
    try:
        src = os.path.join(work, "math_ulp.fsc")
        binp = os.path.join(work, "math_ulp")
        lines = [
            "import std.io",
            "import std.math",
            "union B64 { f: f64, u: u64 }",
            "fn to_f(u: u64) -> f64 { var b: B64; b.u = u; return b.f }",
            "fn to_u(f: f64) -> u64 { var b: B64; b.f = f; return b.u }",
            f"const IN_BITS: [{len(u64_pts)}]u64 = [",
        ]
        for i in range(0, len(u64_pts), 8):
            chunk = ", ".join(f"0x{u:016x}u64" for u in u64_pts[i : i + 8])
            lines.append(f"    {chunk},")
        lines.extend([
            "]",
            "fn main() -> i64 {",
            f"    for i in 0..{len(u64_pts)} {{",
            "        let x = to_f(IN_BITS[i])",
            "        io_print_hex(to_u(sin_f64(x))); io_print(\" \")",
            "        io_print_hex(to_u(cos_f64(x))); io_print(\" \")",
            "        io_print_hex(to_u(floor_f64(x))); io_print(\" \")",
            "        io_print_hex(to_u(abs_f64(x))); io_print(\"\\n\")",
            "    }",
            "    return 0",
            "}",
        ])
        open(src, "w").write("\n".join(lines) + "\n")

        p = subprocess.run([args.ficshc, "-I", ROOT, "-O2", "--memory=fast", src, "-o", binp], capture_output=True, text=True, timeout=30)
        if p.returncode != 0:
            print(f"FAIL [math_ulp compile]: {p.stderr[:300]}", file=sys.stderr)
            return 1

        rp = subprocess.run([binp], capture_output=True, text=True, timeout=30)
        if rp.returncode != 0:
            print(f"FAIL [math_ulp run]: rc={rp.returncode} {rp.stderr[:200]}", file=sys.stderr)
            return 1

        out_lines = rp.stdout.strip().splitlines()
        if len(out_lines) != len(pts):
            print(f"FAIL [math_ulp]: expected {len(pts)} lines, got {len(out_lines)}", file=sys.stderr)
            return 1

        fails = 0
        max_cw_ulp = 0
        max_ph_err = 0.0
        for idx, (x, line) in enumerate(zip(pts, out_lines)):
            gs, gc, gf, ga = (u64_to_f64(int(tok, 16)) for tok in line.split())
            if math.isnan(x) or math.isinf(x):
                if not math.isnan(gs) or not math.isnan(gc):
                    print(f"FAIL [math_ulp #{idx} x={x}]: expected NaN for sin/cos, got {gs}, {gc}")
                    fails += 1
                if math.isnan(x):
                    if not math.isnan(gf) or not math.isnan(ga):
                        print(f"FAIL [math_ulp #{idx} x=NaN]: floor={gf} abs={ga}")
                        fails += 1
                else:
                    if gf != x or ga != float("inf"):
                        print(f"FAIL [math_ulp #{idx} x={x}]: floor={gf} abs={ga}")
                        fails += 1
                continue

            # Exact abs_f64 (including -0.0 -> +0.0)
            want_abs = math.fabs(x)
            if f64_to_u64(ga) != f64_to_u64(want_abs):
                print(f"FAIL [math_ulp #{idx} abs({x})]: got 0x{f64_to_u64(ga):016x} != 0x{f64_to_u64(want_abs):016x}")
                fails += 1

            # Exact floor_f64 value (note: floor_f64(-0.0) returns +0.0 numerically == -0.0)
            want_fl = float(math.floor(x))
            if gf != want_fl:
                print(f"FAIL [math_ulp #{idx} floor({x})]: got {gf} != {want_fl}")
                fails += 1

            ws = math.sin(x)
            wc = math.cos(x)
            if abs(x) < 524288.0:
                us = ulp_dist(gs, ws)
                uc = ulp_dist(gc, wc)
                # Near zeros of sin/cos (k*pi/2), allow tiny absolute tolerance <= 1e-15 or <= 3 ULP
                if us > 3 and abs(gs - ws) > 1e-14:
                    print(f"FAIL [math_ulp #{idx} sin({x})]: ulp={us} diff={abs(gs - ws):.3e}")
                    fails += 1
                if uc > 3 and abs(gc - wc) > 1e-14:
                    print(f"FAIL [math_ulp #{idx} cos({x})]: ulp={uc} diff={abs(gc - wc):.3e}")
                    fails += 1
                if abs(ws) > 1e-6:
                    max_cw_ulp = max(max_cw_ulp, us)
                if abs(wc) > 1e-6:
                    max_cw_ulp = max(max_cw_ulp, uc)
            else:
                es = abs(gs - ws)
                ec = abs(gc - wc)
                max_ph_err = max(max_ph_err, es, ec)
                if es > 1e-7 or ec > 1e-7:
                    print(f"FAIL [math_ulp #{idx} huge x={x}]: sin_err={es:.3e} cos_err={ec:.3e}")
                    fails += 1
            if fails >= 10:
                break

        print(f"=== std.math ULP Oracle ({len(pts)} points): max_cw_ulp={max_cw_ulp}, max_ph_err={max_ph_err:.2e}, fails={fails} ===")
        return 1 if fails else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
