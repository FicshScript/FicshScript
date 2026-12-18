# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Static double-free checks for two aliases passed to a releasing wrapper."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(sys.argv.pop(1)).resolve()

BAD = """import std.mem

fn release_pair(a: *u8, b: *u8) {
    heap_free(a)
    heap_free(b)
}

fn main() -> i64 {
    let p = heap_alloc(16)
    if p == null { return 1 }
    let q = p
    release_pair(p, q)
    return 0
}
"""

GOOD = """import std.mem

fn release_one(a: *u8) {
    heap_free(a)
}

fn main() -> i64 {
    let p = heap_alloc(16)
    if p == null { return 1 }
    let q = p
    q[0] = 1
    release_one(p)
    return 0
}
"""

DISTINCT = """import std.mem

fn release_pair(a: *u8, b: *u8) {
    heap_free(a)
    heap_free(b)
}

fn main() -> i64 {
    let p = heap_alloc(16)
    if p == null { return 1 }
    let q = heap_alloc(24)
    if q == null { heap_free(p); return 2 }
    release_pair(p, q)
    return 0
}
"""

REVERSE = """import std.mem

fn drop_both(x: *u8, y: *u8) {
    heap_free(y)
    heap_free(x)
}

fn main() -> i64 {
    let p = heap_alloc(16)
    if p == null { return 1 }
    let q = p
    let r = q
    drop_both(p, r)
    return 0
}
"""

SINGLE_FREE = """import std.mem

fn release_first(a: *u8, b: *u8) {
    heap_free(a)
}

fn main() -> i64 {
    let p = heap_alloc(16)
    if p == null { return 1 }
    let q = heap_alloc(16)
    if q == null { heap_free(p); return 2 }
    defer heap_free(q)
    release_first(p, q)
    return 0
}
"""

CONDITIONAL_OK = """import std.mem

fn release_if_distinct(a: *u8, b: *u8) {
    if a != b {
        heap_free(a)
        heap_free(b)
    }
}

fn main() -> i64 {
    let p = heap_alloc(16)
    if p == null { return 1 }
    let q = heap_alloc(24)
    if q == null { heap_free(p); return 2 }
    release_if_distinct(p, q)
    return 0
}
"""

STATUS_OK = """import std.mem

fn release_status(a: *u8, b: *u8) -> bool {
    heap_free(a)
    heap_free(b)
    return true
}

fn main() -> i64 {
    let p = heap_alloc(16)
    if p == null { return 1 }
    let q = heap_alloc(24)
    if q == null { heap_free(p); return 2 }
    if !release_status(p, q) { return 3 }
    return 0
}
"""

ADDR_WRAPPER_OK = """import std.mem

fn release_pair(a: *u8, b: *u8) {
    heap_free(a)
    heap_free(b)
}

fn main() -> i64 {
    let cb: fn(*u8, *u8) = release_pair
    let p = heap_alloc(16)
    if p == null { return 1 }
    let q = heap_alloc(24)
    if q == null { heap_free(p); return 2 }
    release_pair(p, q)
    if cb == null { return 3 }
    return 0
}
"""

ADDR_PARAM_OK = """import std.mem

fn release_pair(a: *u8, b: *u8) {
    var pa: **u8 = &a
    if pa == null { return }
    heap_free(a)
    heap_free(b)
}

fn main() -> i64 {
    let p = heap_alloc(16)
    if p == null { return 1 }
    let q = heap_alloc(24)
    if q == null { heap_free(p); return 2 }
    release_pair(p, q)
    return 0
}
"""

MUTABLE_ALIAS = """import std.mem

fn release_pair(a: *u8, b: *u8) {
    heap_free(a)
    heap_free(b)
}

fn main() -> i64 {
    var p = heap_alloc(16)
    if p == null { return 1 }
    var q = p
    release_pair(p, q)
    return 0
}
"""

CONDITIONAL_ALIAS = """import std.mem

fn release_maybe(a: *u8, b: *u8) {
    if a != null {
        heap_free(a)
        heap_free(b)
    }
}

fn main() -> i64 {
    let p = heap_alloc(16)
    if p == null { return 1 }
    let q = p
    release_maybe(p, q)
    return 0
}
"""

ADDR_WRAPPER_ALIAS = """import std.mem

fn release_pair(a: *u8, b: *u8) {
    heap_free(a)
    heap_free(b)
}

fn main() -> i64 {
    let cb: fn(*u8, *u8) = release_pair
    let p = heap_alloc(16)
    if p == null { return 1 }
    let q = p
    release_pair(p, q)
    if cb == null { return 3 }
    return 0
}
"""

ADDR_PARAM_ALIAS = """import std.mem

fn release_pair(a: *u8, b: *u8) {
    var pa: **u8 = &a
    if pa == null { return }
    heap_free(a)
    heap_free(b)
}

fn main() -> i64 {
    let p = heap_alloc(16)
    if p == null { return 1 }
    let q = p
    release_pair(p, q)
    return 0
}
"""

STATUS_ALIAS = """import std.mem

fn release_status(a: *u8, b: *u8) -> bool {
    heap_free(a)
    heap_free(b)
    return true
}

fn main() -> i64 {
    let p = heap_alloc(16)
    if p == null { return 1 }
    let q = p
    if !release_status(p, q) { return 3 }
    return 0
}
"""

MAY_ALIAS_PICK = """import std.mem

fn pick(flag: bool, a: *u8, b: *u8) -> *u8 {
    if flag { return a }
    return b
}

fn release_pair(a: *u8, b: *u8) {
    heap_free(a)
    heap_free(b)
}

fn main() -> i64 {
    let p = heap_alloc(16)
    if p == null { return 1 }
    let q = heap_alloc(16)
    if q == null { heap_free(p); return 2 }
    let r = pick(true, p, q)
    release_pair(p, r)
    return 0
}
"""

NULL_MIXED = """import std.mem

fn release_pair(a: *u8, b: *u8) {
    heap_free(a)
    heap_free(b)
}

fn main() -> i64 {
    let p = heap_alloc(16)
    if p == null { return 1 }
    release_pair(p, null as *u8)
    return 0
}
"""

MIXED_DOMAIN = """import std.mem

fn other_free(@free("other") p: *u8) {
    heap_free(p)
}

fn release_pair(a: *u8, b: *u8) {
    heap_free(a)
    other_free(b)
}

fn main() -> i64 {
    let p = heap_alloc(16)
    if p == null { return 1 }
    let q = p
    release_pair(p, q)
    return 0
}
"""

ESCAPED_ALIAS = """import std.mem

var saved: *u8 = null

fn release_pair(a: *u8, b: *u8) {
    heap_free(a)
    heap_free(b)
}

fn main() -> i64 {
    let p = heap_alloc(16)
    if p == null { return 1 }
    let q = p
    saved = p
    release_pair(p, q)
    return 0
}
"""

REALLOC_ALIAS = """import std.mem

fn release_pair(a: *u8, b: *u8) {
    heap_free(a)
    heap_free(b)
}

fn main() -> i64 {
    let p = heap_alloc(16)
    if p == null { return 1 }
    let r = heap_realloc(p, 32)
    if r == null { return 2 }
    let q = r
    release_pair(r, q)
    return 0
}
"""


def line_of(source, needle):
    for number, line in enumerate(source.splitlines(), 1):
        if needle in line:
            return number
    raise AssertionError(needle)


class AliasRelease(unittest.TestCase):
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
        self.assertNotIn("mem_double_free", [d.get("code") for d in diags], diags)

    def assert_vetoed(self, source):
        p, diags = self.check(source)
        self.assertIn(p.returncode, (0, 1), p.stdout + p.stderr)
        self.assertNotIn("mem_double_free", [d.get("code") for d in diags], diags)

    def test_aliased_arguments_diagnosed(self):
        line = line_of(BAD, "release_pair(p, q)")
        for flags in ([], ["--mem-strict-static"]):
            with self.subTest(flags=flags):
                p, diags = self.check(BAD, *flags)
                self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
                self.assertTrue(any(d.get("code") == "mem_double_free" and
                                    d.get("line") == line for d in diags), diags)
                self.assert_clean(GOOD)

    def test_renamed_reverse_wrapper(self):
        line = line_of(REVERSE, "drop_both(p, r)")
        p, diags = self.check(REVERSE)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertTrue(any(d.get("code") == "mem_double_free" and
                            d.get("line") == line for d in diags), diags)

    def test_repeated_same_pointer_argument(self):
        source = BAD.replace("let q = p\n    release_pair(p, q)",
                             "release_pair(p, p)")
        line = line_of(source, "release_pair(p, p)")
        p, diags = self.check(source)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertTrue(any(d.get("code") == "mem_double_free" and
                            d.get("line") == line for d in diags), diags)

    def test_hard_valid_controls(self):
        cases = {
            "write_via_alias_then_free_once": GOOD,
            "distinct_allocations": DISTINCT,
            "single_free_wrapper": SINGLE_FREE,
            "conditional_distinct": CONDITIONAL_OK,
            "status_distinct": STATUS_OK,
            "address_taken_wrapper": ADDR_WRAPPER_OK,
            "address_taken_param": ADDR_PARAM_OK,
        }
        for name, source in cases.items():
            with self.subTest(name=name):
                self.assert_clean(source)

    def test_conservative_vetoes(self):
        cases = {
            "mutable_bindings": MUTABLE_ALIAS,
            "conditional_free": CONDITIONAL_ALIAS,
            "address_taken_wrapper": ADDR_WRAPPER_ALIAS,
            "address_taken_param": ADDR_PARAM_ALIAS,
            "fallible_status": STATUS_ALIAS,
            "may_alias_pick": MAY_ALIAS_PICK,
            "mixed_null": NULL_MIXED,
            "mixed_domains": MIXED_DOMAIN,
            "escaped_before_call": ESCAPED_ALIAS,
            "reallocated_before_call": REALLOC_ALIAS,
        }
        for name, source in cases.items():
            with self.subTest(name=name):
                self.assert_vetoed(source)

    def test_runtime_semantics_unchanged(self):
        for source, rc in ((BAD, 134), (GOOD, 0)):
            with self.subTest(rc=rc):
                (self.cwd / "app.fsc").write_text(source)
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
