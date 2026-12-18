# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Bounded loop-carried allocation-size recurrence instrumentation."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(sys.argv.pop(1)).resolve()

BASE = """import std.mem
fn main(argc: i64, argv: **u8) -> i64 {
    BODY
}
"""

SAFE = """var total: i64 = 0
    var k: i64 = 0
    while k < 4 { total += 1; k += 1 }
    let p = heap_alloc(total + argc + 8)
    if p == null { return 1 }
    heap_free(p)
    return 0"""

OVERFLOW = """var total: i64 = 0
    var k: i64 = 0
    while k < 8 { total += (1 << 61) + argc - 1; k += 1 }
    let p = heap_alloc(total + 8)
    if p == null { return 1 }
    heap_free(p)
    return 0"""

ZERO_TRIPS = """var total: i64 = 0
    var k: i64 = 0
    while k < 0 { total += (1 << 61) + argc - 1; k += 1 }
    let p = heap_alloc(total + argc + 8)
    if p == null { return 1 }
    heap_free(p)
    return 0"""

NON_ALLOC = """var total: i64 = 0
    var k: i64 = 0
    while k < 8 { total += (1 << 61) + argc - 1; k += 1 }
    let p = heap_alloc(64)
    if p == null { return 1 }
    heap_free(p)
    return total & 1"""

RESET = """var total: i64 = 0
    var k: i64 = 0
    while k < 8 { total += (1 << 61) + argc - 1; k += 1 }
    total = 8
    let p = heap_alloc(total + 8)
    if p == null { return 1 }
    heap_free(p)
    return 0"""

UNRELATED = """var total: i64 = 0
    var noise: i64 = 0
    var k: i64 = 0
    while k < 8 {
        total += 1
        noise += (1 << 61) + argc - 1
        k += 1
    }
    let p = heap_alloc(total + argc + 8)
    if p == null { return 1 }
    heap_free(p)
    return noise & 1"""

GUARD_EXIT = """var total: i64 = 0
    var k: i64 = 0
    while k < 8 { total += (1 << 61) + argc - 1; k += 1 }
    if argc > 1 { return 0 }
    let p = heap_alloc(total + 8)
    if p == null { return 1 }
    heap_free(p)
    return 0"""

ALIAS = """var total: i64 = 0
    let q: *i64 = &total
    var k: i64 = 0
    while k < 8 { total += (1 << 61) + argc - 1; k += 1 }
    if q == null { return 2 }
    let p = heap_alloc(total + 8)
    if p == null { return 1 }
    heap_free(p)
    return 0"""


class SizeLoop(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)
        self.src = self.cwd / "app.fsc"
        self.bin = self.cwd / "app"

    def build(self, body, opt, extra=()):
        self.src.write_text(BASE.replace("BODY", body))
        p = subprocess.run([COMPILER, opt, "-I", ROOT, "--memory=fast", *extra,
                            "app.fsc", "-o", self.bin],
                           cwd=self.cwd, text=True, capture_output=True, timeout=20)
        self.assertEqual(p.returncode, 0, p.stderr[-800:])

    def pre_ir(self, body, opt, extra=()):
        self.src.write_text(BASE.replace("BODY", body))
        p = subprocess.run([COMPILER, opt, "-I", ROOT, "--memory=fast", "--dump-ir=pre",
                            *extra, "app.fsc", "-o", self.bin],
                           cwd=self.cwd, text=True, capture_output=True, timeout=20)
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        return p.stderr.split("fn main [", 1)[1].split("\nfn ", 1)[0]

    def run_bin(self):
        p = subprocess.run([str(self.bin)], cwd=self.cwd, text=True,
                           capture_output=True, timeout=5)
        return p.returncode, p.stderr

    def test_safe_recurrence(self):
        for opt in ("-O0", "-O2", "-O3"):
            for extra in ((), ("--no-proof-elision",)):
                with self.subTest(opt=opt, extra=extra):
                    ir = self.pre_ir(SAFE, opt, extra)
                    self.assertGreaterEqual(ir.count("add_ovf"), 2, ir)
                    rc, err = self.run_bin()
                    self.assertEqual(rc, 0, err)

    def test_overflow_recurrence(self):
        for opt in ("-O0", "-O2", "-O3"):
            for extra in ((), ("--no-proof-elision",)):
                with self.subTest(opt=opt, extra=extra):
                    self.build(OVERFLOW, opt, extra)
                    rc, err = self.run_bin()
                    self.assertEqual(rc, 134, err)
                    self.assertIn("allocation size integer overflow detected", err)

    def test_update_opcodes_and_off_mode(self):
        for op, rhs, mnemonic in (("-", "4611686018427387904 + argc - 1", "sub_ovf"),
                                  ("*", "4294967296 + argc - 1", "mul_ovf"),
                                  ("<<", "31 + argc", "shl_ovf")):
            body = OVERFLOW.replace("total: i64 = 0", "total: i64 = 1").replace(
                "total += (1 << 61) + argc - 1", f"total = total {op} ({rhs})")
            with self.subTest(op=op):
                ir = self.pre_ir(body, "-O3")
                self.assertIn(mnemonic, ir)
                rc, err = self.run_bin()
                self.assertEqual(rc, 134, err)
                self.assertIn("allocation size integer overflow detected", err)
                ir = self.pre_ir(body, "-O3", ("--memory=off",))
                self.assertNotIn(mnemonic, ir)
                rc, err = self.run_bin()
                self.assertEqual(rc, 0, err)

    def test_zero_trips(self):
        for opt in ("-O0", "-O2", "-O3"):
            for extra in ((), ("--no-proof-elision",)):
                with self.subTest(opt=opt, extra=extra):
                    self.build(ZERO_TRIPS, opt, extra)
                    rc, err = self.run_bin()
                    self.assertEqual(rc, 0, err)

    def test_non_alloc_wrapping_not_marked(self):
        for opt in ("-O0", "-O2", "-O3"):
            for extra in ((), ("--no-proof-elision",)):
                with self.subTest(opt=opt, extra=extra):
                    ir = self.pre_ir(NON_ALLOC, opt, extra)
                    self.assertEqual(ir.count("add_ovf"), 0, ir)
                    rc, err = self.run_bin()
                    self.assertEqual(rc, 0, err)

    def test_reset_not_marked(self):
        for opt in ("-O0", "-O2", "-O3"):
            for extra in ((), ("--no-proof-elision",)):
                with self.subTest(opt=opt, extra=extra):
                    ir = self.pre_ir(RESET, opt, extra)
                    expected = 1 if extra else 0
                    self.assertEqual(ir.count("add_ovf"), expected, ir)
                    rc, err = self.run_bin()
                    self.assertEqual(rc, 0, err)

    def test_unrelated_arithmetic_not_marked(self):
        for opt in ("-O0", "-O2", "-O3"):
            for extra in ((), ("--no-proof-elision",)):
                with self.subTest(opt=opt, extra=extra):
                    ir = self.pre_ir(UNRELATED, opt, extra)
                    self.assertEqual(ir.count("add_ovf"), 3, ir)
                    rc, err = self.run_bin()
                    self.assertEqual(rc, 0, err)

    def test_guard_exit_not_marked(self):
        for opt in ("-O0", "-O2", "-O3"):
            for extra in ((), ("--no-proof-elision",)):
                with self.subTest(opt=opt, extra=extra):
                    ir = self.pre_ir(GUARD_EXIT, opt, extra)
                    self.assertEqual(ir.count("add_ovf"), 1, ir)
                    rc, err = self.run_bin()
                    self.assertEqual(rc, 0, err)

    def test_alias_not_marked(self):
        for opt in ("-O0", "-O2", "-O3"):
            for extra in ((), ("--no-proof-elision",)):
                with self.subTest(opt=opt, extra=extra):
                    ir = self.pre_ir(ALIAS, opt, extra)
                    self.assertEqual(ir.count("add_ovf"), 1, ir)
                    rc, err = self.run_bin()
                    self.assertEqual(rc, 0, err)


if __name__ == "__main__":
    unittest.main()
