# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Static leak checks for fresh allocations returned in aggregate fields."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(sys.argv.pop(1)).resolve()

BAD = """import std.mem
struct Block { data: *u8, ok: bool }
fn read_block() -> Block {
    return Block { data: heap_alloc(64), ok: false }
}
fn main() -> i64 {
    let b = read_block()
    if b.data == null { return 2 }
    if !b.ok { return 0 }
    heap_free(b.data)
    return 0
}
"""

GOOD = BAD.replace("if !b.ok { return 0 }",
                   "if !b.ok { heap_free(b.data); return 0 }")


class AggregateReturn(unittest.TestCase):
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
        diags = [json.loads(line) for line in p.stdout.splitlines()
                 if line.startswith("{")]
        return p, diags

    def assert_clean(self, source):
        p, diags = self.check(source)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotIn("mem_leak", [d.get("code") for d in diags], diags)

    def test_leak_of_returned_field(self):
        for flags in ([], ["--mem-strict-static"]):
            with self.subTest(flags=flags):
                p, diags = self.check(BAD, *flags)
                self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
                self.assertTrue(any(d.get("code") == "mem_leak" and
                                    d.get("relatedLine") == 4 and
                                    d.get("line") in (4, 7, 9) for d in diags), diags)
                p, diags = self.check(GOOD, *flags)
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertNotIn("mem_leak", [d.get("code") for d in diags], diags)

    def test_private_helper_shapes(self):
        cases = {
            "local_binding": BAD.replace(
                "    return Block { data: heap_alloc(64), ok: false }",
                "    let p = heap_alloc(64)\n"
                "    return Block { data: p, ok: false }"),
            "second_field": """import std.mem
struct Ask { ok: bool, data: *u8 }
fn read_block() -> Ask {
    return Ask { ok: false, data: heap_alloc(64) }
}
fn main() -> i64 {
    let b = read_block()
    if b.data == null { return 2 }
    if !b.ok { return 0 }
    heap_free(b.data)
    return 0
}
""",
            "scalar_param": BAD.replace(
                "fn read_block() -> Block {\n"
                "    return Block { data: heap_alloc(64), ok: false }",
                "fn read_block(ok: bool) -> Block {\n"
                "    return Block { data: heap_alloc(64), ok: ok }").replace(
                    "read_block()", "read_block(false)"),
        }
        for name, source in cases.items():
            with self.subTest(name=name):
                p, diags = self.check(source)
                self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
                self.assertTrue(any(d.get("code") == "mem_leak" and
                                    d.get("relatedLine") == 4 for d in diags), diags)
                self.assert_clean(source.replace("if !b.ok { return 0 }",
                                                 "if !b.ok { heap_free(b.data); return 0 }"))

    def test_conditional_release(self):
        source = BAD.replace("if !b.ok { return 0 }\n    heap_free(b.data)",
                             "if b.ok { heap_free(b.data) }")
        p, diags = self.check(source)
        self.assertEqual(p.returncode, 1)
        self.assertIn(("mem_leak", 10, 4),
                      [(d.get("code"), d.get("line"), d.get("relatedLine")) for d in diags])
        self.assert_clean(source.replace("ok: false", "ok: true"))

    def test_impossible_exits(self):
        for source in [
            BAD.replace("ok: false", "ok: true"),
            BAD.replace("!b.ok", "b.ok"),
            BAD.replace("read_block() ->", "read_block(flag: bool) ->")
               .replace("ok: false", "ok: flag").replace("b = read_block()", "b = read_block(true)"),
            BAD.replace("if b.data == null { return 2 }",
                        "if b.data != null { heap_free(b.data); return 2 }"),
        ]:
            with self.subTest(source=source):
                self.assert_clean(source)

    def test_clean_controls(self):
        cases = {
            "copy_struct": GOOD.replace(
                "    heap_free(b.data)",
                "    let c = b\n    heap_free(c.data)"),
            "pointer_alias": GOOD.replace(
                "    heap_free(b.data)",
                "    let p = b.data\n    heap_free(p)"),
            "defer": GOOD.replace(
                "    heap_free(b.data)",
                "    defer heap_free(b.data)"),
            "return_field": """import std.mem
struct Block { data: *u8, ok: bool }
fn read_block() -> Block {
    return Block { data: heap_alloc(64), ok: false }
}
fn take() -> *u8 {
    let b = read_block()
    if b.data == null { return null }
    return b.data
}
fn main() -> i64 {
    let p = take()
    if p == null { return 2 }
    heap_free(p)
    return 0
}
""",
            "escape_global": """import std.mem
struct Block { data: *u8, ok: bool }
fn read_block() -> Block {
    return Block { data: heap_alloc(64), ok: false }
}
var saved: *u8 = null
fn main() -> i64 {
    let b = read_block()
    if b.data == null { return 2 }
    saved = b.data
    return 0
}
""",
        }
        for name, source in cases.items():
            with self.subTest(name=name):
                self.assert_clean(source)

    def test_conservative_negatives(self):
        cases = {
            "mixed_returns": """import std.mem
struct Block { data: *u8, ok: bool }
fn read_block(ok: bool) -> Block {
    if ok { return Block { data: heap_alloc(64), ok: true } }
    return Block { data: null, ok: false }
}
fn main() -> i64 {
    let b = read_block(false)
    if b.data == null { return 0 }
    heap_free(b.data)
    return 0
}
""",
            "escaped_in_helper": """import std.mem
struct Block { data: *u8, ok: bool }
var stolen: *u8 = null
fn read_block() -> Block {
    let p = heap_alloc(64)
    stolen = p
    return Block { data: p, ok: false }
}
fn main() -> i64 {
    let b = read_block()
    if b.data == null { return 0 }
    heap_free(b.data)
    return 0
}
""",
            "exported_helper": GOOD.replace(
                "fn read_block()", "@export fn read_block()"),

        }
        for name, source in cases.items():
            with self.subTest(name=name):
                p, diags = self.check(source)
                for d in diags:
                    if d.get("code") == "mem_leak":
                        self.assertNotEqual(d.get("message"),
                                            "definite memory leak before return", d)
                        self.assertNotEqual(d.get("severity"), "error", d)

    def test_runtime_semantics_unchanged(self):
        for src, rc in ((BAD, 134), (GOOD, 0)):
            with self.subTest(rc=rc):
                (self.cwd / "app.fsc").write_text(src)
                p = subprocess.run([str(COMPILER), "-O2", "--memory=fast",
                                    "--no-mem-audit", "-I", str(ROOT),
                                    "app.fsc", "-o", str(self.bin)],
                                   cwd=self.cwd, text=True, capture_output=True, timeout=30)
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                r = subprocess.run([str(self.bin)], cwd=self.cwd, text=True,
                                   capture_output=True, timeout=5)
                self.assertEqual(r.returncode, rc, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
