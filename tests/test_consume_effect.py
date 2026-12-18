# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Definite-free body-effect checks for direct private @consume wrappers."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(sys.argv.pop(1)).resolve()

BAD = """import std.mem
fn finish(@consume p: *u8) { heap_free(p) }
fn main() -> i64 {
    let p = heap_alloc_zeroed(32)
    if p == null { return 2 }
    let q = p as *i64
    finish(p)
    return q[1]
}
"""

GOOD = BAD.replace("finish(p)", "defer finish(p)")


class ConsumeEffect(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)
        self.bin = self.cwd / "app"

    def check(self, source, *flags, name="app.fsc"):
        path = self.cwd / name
        path.write_text(source)
        p = subprocess.run([str(COMPILER), "--check", "--diagnostics=json",
                            "-I", str(ROOT), *flags, name],
                           cwd=self.cwd, text=True, capture_output=True, timeout=30)
        diagnostics = [json.loads(line) for line in p.stdout.splitlines()
                       if line.startswith("{")]
        return p, diagnostics

    def assert_uaf_at(self, source, line=8):
        p, diagnostics = self.check(source)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn((line, "mem_uaf"),
                      [(d.get("line"), d.get("code")) for d in diagnostics],
                      diagnostics)

    def assert_no_uaf(self, source):
        p, diagnostics = self.check(source)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotIn("mem_uaf", [d.get("code") for d in diagnostics], diagnostics)

    def test_release_wrapper_evidence(self):
        self.assert_uaf_at(BAD)
        self.assert_no_uaf(GOOD)

    def test_copy_and_every_return_path(self):
        copy_wrapper = BAD.replace(
            "fn finish(@consume p: *u8) { heap_free(p) }",
            "fn finish(@consume p: *u8) { let q = p; heap_free(q) }")
        self.assert_uaf_at(copy_wrapper)
        branch_wrapper = BAD.replace(
            "fn finish(@consume p: *u8) { heap_free(p) }",
            "fn finish(@consume p: *u8, flag: bool) {"
            " if flag { heap_free(p) } else { heap_free(p) } }").replace(
                "finish(p)", "finish(p, false)")
        self.assert_uaf_at(branch_wrapper)

    def test_conservative_negatives(self):
        cases = {
            "storing_globally": BAD.replace(
                "fn finish(@consume p: *u8) { heap_free(p) }",
                "var g: *u8 = null\n"
                "fn finish(@consume p: *u8) { g = p; heap_free(p) }"),
            "conditional_free": BAD.replace(
                "fn finish(@consume p: *u8) { heap_free(p) }",
                "fn finish(@consume p: *u8, flag: bool) {"
                " if flag { heap_free(p) } }").replace(
                    "finish(p)", "finish(p, false)"),
            "early_return": BAD.replace(
                "fn finish(@consume p: *u8) { heap_free(p) }",
                "fn finish(@consume p: *u8, flag: bool) {"
                " if flag { return }; heap_free(p) }").replace(
                    "finish(p)", "finish(p, false)"),
            "callback": BAD.replace(
                "fn finish(@consume p: *u8) { heap_free(p) }",
                "fn drop(p: *u8) { heap_free(p) }\n"
                "fn finish(@consume p: *u8, cb: fn(*u8)) { cb(p) }").replace(
                    "finish(p)", "finish(p, drop)"),
            "unknown_consume": BAD.replace(
                "fn finish(@consume p: *u8) { heap_free(p) }",
                "fn finish(@consume p: *u8) { }"),
            "exported_wrapper": BAD.replace(
                "fn finish(@consume p: *u8)",
                "@export fn finish(@consume p: *u8)"),
            "indirect_call": BAD.replace(
                "    finish(p)",
                "    let cb: fn(@consume *u8) = finish\n    cb(p)"),
        }
        for name, source in cases.items():
            with self.subTest(name=name):
                self.assert_no_uaf(source)

    def test_only_selected_allocation_is_freed(self):
        # After the join, the actual is one of two allocations. Even a
        # definite free in the wrapper cannot mark both allocations dead.
        self.assert_no_uaf("""import std.mem
fn finish(@consume p:*u8) { heap_free(p) }
fn main(argc:i64,argv:**u8) -> i64 {
    let p = heap_alloc_zeroed(32)
    if p == null { return 2 }
    let other = heap_alloc_zeroed(32)
    if other == null { heap_free(p); return 3 }
    var q = p
    if argc > 1 { q = other }
    finish(q)
    if argc > 1 { let a = p[0]; heap_free(p); return a as i64 }
    heap_free(other)
    return 0
}
""")

    def test_nullable_selection(self):
        self.assert_no_uaf(BAD.replace("fn main()", "fn main(argc: i64, argv: **u8)")
                           .replace("    finish(p)", """    var actual = p
    if argc > 1 { actual = null }
    finish(actual)
    if argc <= 1 { return 0 }"""))

    def test_runtime_semantics_unchanged(self):
        (self.cwd / "app.fsc").write_text(GOOD)
        p = subprocess.run([str(COMPILER), "-O2", "--memory=fast",
                            "-I", str(ROOT), "app.fsc", "-o", str(self.bin)],
                           cwd=self.cwd, text=True, capture_output=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        r = subprocess.run([str(self.bin)], cwd=self.cwd, text=True,
                           capture_output=True, timeout=5)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
