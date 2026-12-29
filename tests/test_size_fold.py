# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Closed-form folding of a signed invariant parameter recurrence."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(sys.argv.pop(1)).resolve()
HI = (1 << 63) - 1
LO = -(1 << 63)

SOURCE = """import std.mem
@inline(never) fn work(delta: i64) -> i64 {
    var n: i64 = START
    var i: i64 = I0
    while i < BOUND {
        n += delta
        i += 1
    }
    let p = heap_alloc(n + FOOTER)
    if p != null { heap_free(p) }
    return 0
}
fn main(argc: i64, argv: **u8) -> i64 {
    return work(STEP_EXPR)
}
"""

OVF_RE = re.compile(r"\b((?:add|sub|mul|shl)_ovf) .* imm=(\d+)")


def literal(x):
    return str(x) if x != LO else "(-9223372036854775807 - 1)"


class SizeFold(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)
        self.src = self.cwd / "app.fsc"
        self.bin = self.cwd / "app"

    def make(self, start=12, trips=7, step=1, footer=8,
             i0=0, bound=None, step_expr=None, body=None, after=None,
             footer_expr=None):
        if bound is None:
            bound = i0 + trips
        src = SOURCE.replace("START", literal(start)).replace("I0", literal(i0))
        src = src.replace("BOUND", literal(bound))
        src = src.replace("FOOTER", literal(footer) if footer_expr is None else footer_expr)
        src = src.replace("STEP_EXPR", literal(step) if step_expr is None else step_expr)
        if body is not None:
            src = src.replace("        n += delta\n", body)
        if after is not None:
            src = src.replace("    let p = heap_alloc", after + "\n    let p = heap_alloc")
        self.src.write_text(src)
        return src

    def lines(self, src):
        lines = src.splitlines()
        upd = next(i for i, line in enumerate(lines, 1) if "n += " in line)
        foot = next(i for i, line in enumerate(lines, 1) if "heap_alloc(n +" in line)
        return upd, foot

    def compile(self, opt="-O3", extra=()):
        p = subprocess.run([COMPILER, opt, "-I", ROOT, "--memory=fast", *extra,
                            "app.fsc", "-o", self.bin],
                           cwd=self.cwd, text=True, capture_output=True, timeout=20)
        self.assertEqual(p.returncode, 0, p.stderr[-1200:])

    def pre_ir(self, opt="-O3", extra=()):
        p = subprocess.run([COMPILER, opt, "-I", ROOT, "--memory=fast", "--dump-ir=pre",
                            *extra, "app.fsc", "-o", self.bin],
                           cwd=self.cwd, text=True, capture_output=True, timeout=20)
        self.assertEqual(p.returncode, 0, p.stderr[-1200:])
        return p.stderr.split("fn work [", 1)[1].split("\nfn ", 1)[0]

    def ovf_lines(self, ir):
        return [(op, int(line)) for op, line in OVF_RE.findall(ir)]

    def run_bin(self, timeout=5):
        try:
            p = subprocess.run([str(self.bin)], cwd=self.cwd, text=True,
                               capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            self.fail("program did not finish in constant time")
        return p.returncode, p.stdout, p.stderr

    def assert_ok(self, timeout=5):
        rc, out, err = self.run_bin(timeout)
        self.assertEqual(rc, 0, out + err)

    def assert_trap(self, line, timeout=5):
        rc, out, err = self.run_bin(timeout)
        self.assertEqual(rc, 134, out + err)
        self.assertRegex(err, rf"\[[^\]]*(?:line |:){line}\]: allocation size integer overflow detected")

    def test_closed_form_ir_and_trap_lines(self):
        src = self.make(start=12, trips=7, step=1, footer=8)
        upd, foot = self.lines(src)
        ir = self.pre_ir("-O0")
        self.assertEqual(ir.count("mul_ovf"), 1, ir)
        self.assertEqual(ir.count("add_ovf"), 2, ir)
        ops = self.ovf_lines(ir)
        self.assertIn(("mul_ovf", upd), ops)
        self.assertIn(("add_ovf", upd), ops)
        self.assertIn(("add_ovf", foot), ops)
        self.compile("-O0")
        self.assert_ok()

    def test_update_footer_order_and_empty_loop(self):
        src = self.make(start=HI - 4, trips=7, step=0, footer=8)
        upd, foot = self.lines(src)
        self.compile()
        self.assert_trap(foot)
        src = self.make(start=HI - 4, trips=7, step=1, footer=8)
        upd, foot = self.lines(src)
        self.compile()
        self.assert_trap(upd)
        src = self.make(start=12, trips=7, step=(1 << 61), footer=8)
        upd, foot = self.lines(src)
        self.compile()
        self.assert_trap(upd)
        src = self.make(start=HI - 4, trips=0, step=(1 << 61), footer=8)
        upd, foot = self.lines(src)
        self.compile()
        self.assert_trap(foot)
        src = self.make(start=5, trips=0, step=(1 << 61), footer=8)
        self.compile()
        self.assert_ok()
        src = self.make(start=HI, trips=1, step=1, footer=0)
        upd, foot = self.lines(src)
        self.compile()
        self.assert_trap(upd)

    def test_near_boundary_cancellations(self):
        cases = [
            dict(start=41, trips=2, step=-(1 << 62) - 1, footer=HI),
            dict(start=40, trips=2, step=-(1 << 62) - 1, footer=HI),
            dict(start=-40, trips=2, step=(1 << 62), footer=LO + 108),
            dict(start=LO + 5, trips=2, step=(1 << 62), footer=0),
            dict(start=HI, trips=2, step=-(1 << 62), footer=8),
            dict(start=LO + 10, trips=2, step=(1 << 61), footer=(1 << 62)),
        ]
        for c in cases:
            with self.subTest(**c):
                self.make(**c)
                ir = self.pre_ir("-O3")
                self.assertGreaterEqual(ir.count("mul_ovf"), 1, ir)
                self.compile()
                self.assert_ok()

    def test_huge_constant_trip_is_constant_time(self):
        src = self.make(start=0, i0=-(1 << 62), bound=(1 << 62),
                        step=0, footer=12)
        upd, foot = self.lines(src)
        ir = self.pre_ir("-O3")
        self.assertEqual(ir.count("mul_ovf"), 1, ir)
        self.compile()
        self.assert_ok(timeout=3)
        src = self.make(start=0, i0=-(1 << 62), bound=(1 << 62),
                        step=1, footer=12)
        upd, foot = self.lines(src)
        self.compile()
        self.assert_trap(upd, timeout=3)
        src = self.make(start=0, i0=-HI, bound=HI, step=0, footer=12)
        upd, foot = self.lines(src)
        ir = self.pre_ir("-O3")
        self.assertEqual(ir.count("mul_ovf"), 1, ir)
        self.compile()
        self.assert_ok(timeout=3)

    def test_no_proof_elision_and_memory_off(self):
        src = self.make(start=0, trips=2, step=LO, footer=8)
        upd, foot = self.lines(src)
        self.compile("-O3")
        self.assert_trap(upd)
        ir = self.pre_ir("-O3", ("--no-proof-elision",))
        self.assertEqual(ir.count("mul_ovf"), 0, ir)
        self.assertIn(("add_ovf", upd), self.ovf_lines(ir))
        self.compile("-O3", ("--no-proof-elision",))
        self.assert_trap(upd)
        ir = self.pre_ir("-O3", ("--memory=off",))
        self.assertEqual(ir.count("mul_ovf"), 0, ir)
        self.assertEqual(ir.count("add_ovf"), 0, ir)
        self.compile("-O3", ("--memory=off",))
        self.assert_ok()

    def test_unmatched_shapes_fall_back(self):
        src = self.make(start=12, trips=7, step=1, footer=8,
                        body="        n += 1\n", footer_expr="8 + delta")
        upd, foot = self.lines(src)
        ir = self.pre_ir("-O3")
        self.assertEqual(ir.count("mul_ovf"), 0, ir)
        self.assertIn(("add_ovf", upd), self.ovf_lines(ir))
        self.compile()
        self.assert_ok()

        src = self.make(start=12, trips=7, step=(1 << 61), footer=8)
        src = src.replace("    var n: i64 = 12\n",
                          "    var d: i64 = delta\n    var n: i64 = 12\n")
        src = src.replace("        n += delta\n", "        n += d\n")
        self.src.write_text(src)
        upd, foot = self.lines(src)
        ir = self.pre_ir("-O3")
        self.assertEqual(ir.count("mul_ovf"), 0, ir)
        self.assertIn(("add_ovf", upd), self.ovf_lines(ir))
        self.compile()
        self.assert_trap(upd)

        src = self.make(start=12, trips=7, step=(1 << 61), footer=8,
                        body="        n += delta + 1\n")
        upd, foot = self.lines(src)
        ir = self.pre_ir("-O3")
        self.assertEqual(ir.count("mul_ovf"), 0, ir)
        self.compile()
        self.assert_trap(upd)

        src = self.make(start=12, trips=7, step=1, footer=8)
        src = src.replace("    var n: i64 = 12\n",
                          "    var n: i64 = 12\n    let q = &n\n")
        src = src.replace("    let p = heap_alloc",
                          "    if q == null { return 2 }\n    let p = heap_alloc")
        self.src.write_text(src)
        ir = self.pre_ir("-O3")
        self.assertEqual(ir.count("mul_ovf"), 0, ir)
        self.compile()
        self.assert_ok()

        src = self.make(start=12, trips=7, step=1, footer=8,
                        after="    let last = i")
        src = src.replace("    return 0\n}", "    if last != 7 { return 3 }\n    return 0\n}", 1)
        self.src.write_text(src)
        ir = self.pre_ir("-O3")
        self.assertEqual(ir.count("mul_ovf"), 0, ir)
        self.compile()
        self.assert_ok()

        src = self.make(start=12, trips=7, step=1, footer=8)
        src = src.replace("    var n: i64 = 12\n",
                          "    delta += 1\n    var n: i64 = 12\n")
        self.src.write_text(src)
        ir = self.pre_ir("-O3")
        self.assertEqual(ir.count("mul_ovf"), 0, ir)
        self.compile()
        self.assert_ok()


if __name__ == "__main__":
    unittest.main()
