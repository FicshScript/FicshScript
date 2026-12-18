# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Demand-driven signed arithmetic on the path to an allocation."""
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CC = Path(sys.argv.pop(1)).resolve()
LIMIT = 1 << 48

def program(expr, arg="argc", guard="", params="n: i64"):
    return f"""import std.mem
@inline(never) fn bytes({params}) -> i64 {{ return {expr} }}
fn main(argc: i64, argv: **u8) -> i64 {{
    {guard}
    let p = heap_alloc(bytes({arg}))
    if p != null {{ heap_free(p) }}
    return 0
}}
"""

class Queries(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)

    def compile(self, source, status, *flags):
        (self.cwd / "q.fsc").write_text(source)
        proc = subprocess.run([CC, "-I", ROOT, "--diagnostics=json", *flags,
                               "q.fsc", "-o", "app"], cwd=self.cwd, text=True,
                              timeout=15, capture_output=True)
        self.assertEqual(proc.returncode, status, (source, proc.stdout[-600:], proc.stderr[-400:]))
        return [json.loads(line) for line in proc.stdout.splitlines() if line.startswith("{")]

    def test_overflow_after_local_copy(self):
        bad = """import std.mem
@inline(never) fn payload() -> i64 { return 9223372036854775803 }
fn main() -> i64 {
    let n = payload()
    let data = heap_alloc(n + 16)
    if data != null { heap_free(data) }
    return 0
}
"""
        good = bad.replace("let data =", "if n > HEAP_MAX_ALLOC - 16 { return 0 }; let data =")
        for opt in ("-O0", "-O3"):
            rows = self.compile(bad, 1, "--check", opt)
            self.assertTrue(any(d.get("code") == "mem_alloc_overflow" and d["line"] == 5
                                for d in rows), rows)
            self.compile(good, 0, "--check", opt)
            self.compile(bad.replace("let n = payload()", "var n = payload(); n = 8"), 0, "--check", opt)
            self.compile(bad.replace("n + 16", "n - 16").replace("9223372036854775803", "32"),
                         0, "--check", opt)

    def test_definite_allocation_errors(self):
        for expr, arg, params in [
            ("(n - 1) * 16", "0", "n: i64"),
            ("(n + 1) * 0", "9223372036854775807", "n: i64"),
            ("n * m", "1099511627776, 17179869184", "n: i64, m: i64"),
            ("m - n", "9, 8", "n: i64, m: i64"),
            ("n + m", "9223372036854775807, 1", "n: i64, m: i64"),
        ]:
            for opt in ("-O0", "-O3"):
                with self.subTest(expr=expr, opt=opt):
                    ds = self.compile(program(expr, arg, params=params), 1, opt, "--check")
                    self.assertIn(("mem_alloc_overflow", 5), [(d["code"], d["line"]) for d in ds])

    def test_signed_ranges(self):
        for expr, low, high in [
            ("(n - 1) * 16", 1, LIMIT // 16 + 1),
            ("(3 - n) * 5", 3 - LIMIT // 5, 3),
            ("11 - (n * -3)", -3, (LIMIT - 11) // 3),
            ("(n * -3) - 2", -((LIMIT + 2) // 3), -1),
            ("((n + 4) * 3 - 1) * -1", -((LIMIT - 1) // 3) - 4, -4),
            ("(n + 9223372036854775807) * 0", -5, 0),
        ]:
            for a, b, ok in [(low, high, True), (low, high + 1, False)]:
                with self.subTest(expr=expr, a=a, b=b):
                    source = program(expr, guard=f"if argc < {a} || argc > {b} {{ return 0 }}")
                    ds = self.compile(source, 0, "-O2", "--mem-report=sites")
                    row, = [d for d in ds if d.get("kind") == "proof_site" and
                            d["fn"] == "main" and d["property"] == "no_overflow"]
                    self.assertEqual(bool(row["certificate"]), ok, row)
                    self.compile(source, int(not ok), "--check", "--mem-strict-static")

    def test_generated_signed_intervals(self):
        # Every intermediate must fit even when a later multiplier is zero.
        # A monotone chain maps an interval to extrema at its two endpoints.
        rng = random.Random(479)
        lo, hi = -(1 << 63), (1 << 63) - 1
        constants = [lo + 1, hi, -LIMIT, -31, -3, -1, 0, 1, 2, 7, LIMIT]
        answers = {}
        lines = ["import std.mem"]
        for i in range(400):
            expr = "n"
            a, b = rng.randint(-16, 0), rng.randint(1, 1000)
            x, y, fits = a, b, True
            for _ in range(rng.randint(2, 8)):
                op, c = rng.randrange(4), rng.choice(constants)
                expr = (f"({expr} + {c})", f"({expr} - {c})",
                        f"({c} - {expr})", f"({expr} * {c})")[op]
                x, y = sorted((v + c, v - c, c - v, v * c)[op] for v in (x, y))
                fits &= lo <= x <= y <= hi
            if fits and (y < 0 or x > LIMIT):
                continue  # Definite errors prevent the compiler emitting sites.
            answers[f"use{i}"] = fits and 0 <= x <= y <= LIMIT
            lines += [f"fn size{i}(n: i64) -> i64 {{ return {expr} }}",
                      f"fn use{i}(n: i64) {{",
                      f"    if n < {a} || n > {b} {{ return }}",
                      f"    let p = heap_alloc(size{i}(n))",
                      "    if p != null { heap_free(p) }", "}"]
        lines.append("fn main() -> i64 { return 0 }")
        rows = self.compile("\n".join(lines), 0, "--check", "--mem-report=sites")
        actual = {d["fn"]: d["certificate"] for d in rows if d.get("kind") == "proof_site"
                  and d["fn"] in answers and d["property"] == "no_overflow"}
        self.assertGreater(sum(answers.values()), 10)
        self.assertEqual(actual, answers)

    def test_controls(self):
        for src in [program("n * m", "argc, 3", params="n: i64, m: i64"),
                    program("(n + 1) * 2", guard="if argc < 0 { return 0 }"),
                    program("n * n + 1", guard="if argc < 0 || argc > 10 { return 0 }"),
                    program("n + 1" + " + 1" * 8, "1"),
                    program("(n + 1) * 3", "n", "var n = argc; let a = &n; a[0] = 2")]:
            with self.subTest(src=src):
                self.compile(src, 0, "--check")
                ds = self.compile(src, 1, "--check", "--mem-strict-static")
                self.assertIn("mem_alloc_overflow", [d["code"] for d in ds])

    def test_ordinary_wrap_and_valid_products(self):
        self.compile(program("(n + 1) * 0", "9223372036854775807").replace(
            "heap_alloc(bytes(9223372036854775807))", "heap_alloc(8)\n    let ignored = bytes(9223372036854775807)"),
            0, "--check")
        for tier in ("fast", "strict", "off"):
            for extra in ([], ["--no-proof-elision"]):
                self.compile(program("m * n", "4, 8", params="n: i64, m: i64"), 0,
                             "--memory=" + tier, "--mem-strict-static", *extra)
                subprocess.run([self.cwd / "app"], cwd=self.cwd, check=True, timeout=3)

if __name__ == "__main__":
    unittest.main()
