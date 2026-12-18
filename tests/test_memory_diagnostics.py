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
