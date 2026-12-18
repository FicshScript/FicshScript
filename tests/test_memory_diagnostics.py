# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Compiler regressions for allocation proofs, callback effects and reporting."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(sys.argv.pop(1)).resolve()
SYNC = "import std.sync\nfn main() -> i64 { return 0 }\n"
SIZE = """import std.mem
@inline(never) fn bytes(n: i64) -> i64 { return n * 24 }
fn main(argc: i64, argv: **u8) -> i64 {
    let p = heap_alloc(bytes(3))
    if p == null { return 1 }
    p[2] = 1u8
    heap_free(p)
    return 0
}
"""
DISPATCH = """import std.mem
fn drop(p: *u8) { heap_free(p) }
fn keep(p: *u8) {}
@inline(never) fn apply(p: *u8, f: fn(*u8)) { f(p) }
fn main(argc: i64, argv: **u8) -> i64 {
    let p = heap_alloc(32)
    if p == null { return 0 }
    apply(p, drop)
    heap_free(p)
    return 0
}
"""
GUARDED = """import std.mem
struct Entry { key: i64, val: i64, tag: i64 }
fn main(argc: i64, argv: **u8) -> i64 {
    let n = argc
    if n < 0 || n > BOUND { return 0 }
    let p = heap_alloc(EXPR)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
"""
EXTREME = """import std.mem
@inline(never) fn payload() -> i64 { return 9223372036854775807 }
fn main() -> i64 {
    let n = payload()
    if n > HEAP_MAX_ALLOC - 8 { return 0 }
    let p = heap_alloc(n + 8)
    if p != null { heap_free(p) }
    return 0
}
"""
OVERFLOW = """import std.mem
fn main(argc: i64, argv: **u8) -> i64 {
    let n = (1 << 60) + argc
    let p = heap_alloc(n * 24)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
"""


class MemoryDiagnostics(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)
        self.bin = self.cwd / "app"

    def build(self, source, *opts, ok=True, opt="-O3"):
        (self.cwd / "app.fsc").write_text(source)
        p = subprocess.run([COMPILER, opt, "--diagnostics=json", "-I", ROOT, *opts,
                            "app.fsc", "-o", self.bin], cwd=self.cwd, text=True,
                           capture_output=True, timeout=12)
        self.assertIn(p.returncode, (0,) if ok else (1,), p.stdout + p.stderr)
        return [json.loads(line) for line in p.stdout.splitlines() if line.startswith("{")]

    def test_pool(self):
        self.build(SYNC, "--check", "--mem-strict-static")
        for expr in ("HEAP_MAX_ALLOC / sizeof(Thread) + 1, 16",
                     "1, HEAP_MAX_ALLOC / sizeof(PoolTask) + 1"):
            src = """import std.sync
import std.mem
fn main() -> i64 {
    var tp: ThreadPool
    if tpool_init(&tp, ARGS) { return 1 }
    if tp.workers != null || tp.queue != null { return 2 }
    return 0
}
""".replace("ARGS", expr)
            self.build(src, "--memory=off")
            subprocess.run([self.bin], check=True, cwd=self.cwd, timeout=3)
            self.build(src, "--memory=fast")
            p = subprocess.run([self.bin], cwd=self.cwd, capture_output=True, timeout=3)
            self.assertEqual(p.returncode, 134, p.stderr)
            self.assertIn(b"overflow", p.stderr)

    def test_unbounded(self):
        ds = self.build(SIZE.replace("bytes(3)", "argc * 24"), "--check",
                        "--mem-strict-static", ok=False)
        self.assertIn("mem_alloc_overflow", [d.get("code") for d in ds])

    def test_constant_sizes(self):
        for opt in ("-O0", "-O2", "-O3"):
            self.build(SIZE, "--check", "--mem-strict-static", opt=opt)
            for mode in ("fast", "verified", "strict", "full"):
                for flags in ([], ["--no-proof-elision"]):
                    self.build(SIZE, "--memory=" + mode, *flags, opt=opt)
                    subprocess.run([self.bin], cwd=self.cwd, check=True, timeout=3)

    def test_size_overflow(self):
        for expr, arg in [("n * 24", "1152921504606846977"), ("n + 1", "9223372036854775807"),
                          ("0 - n", "-9223372036854775808")]:
            with self.subTest(expr=expr):
                src = SIZE.replace("n * 24", expr).replace("bytes(3)", "bytes(" + arg + ")")
                ds = self.build(src, "--check", ok=False)
                self.assertTrue(any(d.get("code") == "mem_alloc_overflow" and
                                    d["line"] == 4 and "compile-time" in d["message"] for d in ds), ds)

    def test_guarded_size(self):
        # A literal helper may also be used behind a terminating branch.
        src = SIZE.replace("bytes(n: i64) -> i64 { return n * 24 }",
                           "bytes() -> i64 { return 9223372036854775807 }")
        src = src.replace("let p =", "let n = bytes(); if n > HEAP_MAX_ALLOC - 8 { return 0 }; let p =")
        self.build(src.replace("bytes(3)", "n + 8"), "--check")

    def test_unknown_sizes(self):
        for src in (SIZE.replace("bytes(3)", "bytes(argc)"),
                    SIZE.replace("return n * 24", "if n == 0 { return 1 }; return n * 24"),
                    SIZE.replace("return n * 24", "return (n as i32) as i64"),
                    SIZE.replace("let p =", "var x = 3; let a = &x; a[0] = argc; let p =")
                        .replace("bytes(3)", "bytes(x)")):
            with self.subTest(src=src):
                ds = self.build(src, "--check", "--mem-strict-static", ok=False)
                self.assertTrue(any("unbounded" in d.get("message", "") for d in ds), ds)

    def test_guarded_products(self):
        for opt in ("-O0", "-O2", "-O3"):
            for bound, expr in (("HEAP_MAX_ALLOC / 24", "n * 24"),
                                ("(HEAP_MAX_ALLOC - 8) / 24", "n * 24 + 8"),
                                ("HEAP_MAX_ALLOC / sizeof(Entry)", "n * sizeof(Entry)"),
                                ("(HEAP_MAX_ALLOC - 16) / sizeof(Entry)",
                                 "n * sizeof(Entry) + 16")):
                with self.subTest(opt=opt, expr=expr):
                    src = GUARDED.replace("BOUND", bound).replace("EXPR", expr)
                    self.build(src, "--check", "--mem-strict-static", opt=opt)

    def test_guarded_mutation(self):
        for mutation in ("n = argc", "var a = &n; a[0] = argc"):
            src = """import std.mem
fn main(argc: i64, argv: **u8) -> i64 {
    var n = argc
    if n < 0 || n > HEAP_MAX_ALLOC / 24 { return 0 }
    MUTATION
    let p = heap_alloc(n * 24)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
""".replace("MUTATION", mutation)
            with self.subTest(mutation=mutation):
                ds = self.build(src, "--check", "--mem-strict-static", ok=False)
                self.assertTrue(any(d.get("code") == "mem_alloc_overflow" and
                                    "unbounded" in d.get("message", "") for d in ds), ds)

    def test_guarded_unproven(self):
        for setup, expr in (("", "argc * 24"), ("let n = argc", "n * 24")):
            src = """import std.mem
fn main(argc: i64, argv: **u8) -> i64 {
    SETUP
    let p = heap_alloc(EXPR)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
""".replace("SETUP", setup).replace("EXPR", expr)
            with self.subTest(expr=expr):
                ds = self.build(src, "--check", "--mem-strict-static", ok=False)
                self.assertTrue(any(d.get("code") == "mem_alloc_overflow" and
                                    "unbounded" in d.get("message", "") for d in ds), ds)

    def test_guarded_boundary(self):
        for flags in ([], ["--no-proof-elision"]):
            with self.subTest(flags=flags):
                self.build(EXTREME, *flags, opt="-O2")
                p = subprocess.run([self.bin], cwd=self.cwd, capture_output=True, timeout=3)
                self.assertEqual(p.returncode, 0, p.stderr)

    def test_guarded_runtime(self):
        good = GUARDED.replace("BOUND", "HEAP_MAX_ALLOC / 24").replace("EXPR", "n * 24")
        for mode in ("fast", "strict"):
            for flags in ([], ["--no-proof-elision"]):
                with self.subTest(mode=mode, flags=flags):
                    for src, rc, err in ((good, 0, None),
                                         (OVERFLOW, 134,
                                          b"allocation size integer overflow detected")):
                        self.build(src, "--memory=" + mode, *flags, opt="-O2")
                        p = subprocess.run([self.bin], cwd=self.cwd, capture_output=True, timeout=3)
                        self.assertEqual(p.returncode, rc, p.stderr)
                        if err:
                            self.assertIn(err, p.stderr)

    def test_effects(self):
        for flags in ([], ["--check"]):
            ds = self.build(DISPATCH, *flags, ok=False)
            self.assertTrue(any(d.get("code") == "mem_double_free" and d["line"] == 9 and
                                d["relatedLine"] == 8 for d in ds), ds)
            self.build(DISPATCH.replace("apply(p, drop)", "apply(p, keep)"), *flags)
            mixed = DISPATCH.replace("apply(p, drop)", """if argc > 1 {
        apply(null, drop)
    }
    apply(p, keep)""")
            self.build(mixed, *flags)

    def test_report(self):
        ds = self.build(SYNC, "--mem-report=all")
        totals, = [d for d in ds if d.get("kind") == "proof_totals"]
        self.assertEqual((totals["live_functions"], totals["live_zero_residual"],
                          totals["live_checks"]), (1, 1, 0))
        self.assertGreater(totals["functions"], 1)
        ds = self.build(SIZE.replace("bytes(3)", "argc * 24"), "--mem-report=all")
        totals, = [d for d in ds if d.get("kind") == "proof_totals"]
        self.assertEqual(totals["live_overflow"], 1)
        self.assertEqual(totals["live_checks"], sum(d["live"] for d in ds if d.get("kind") == "proof_missed"))
        self.assertIn("MulOvfTrap", [d.get("check") for d in ds])


if __name__ == "__main__":
    unittest.main()
