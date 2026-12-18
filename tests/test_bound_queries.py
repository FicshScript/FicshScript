# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Check the proof origin and fallback for signed, unit-step loops."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CC = Path(sys.argv.pop(1)).resolve()
LOCAL = """fn limit(x:i64) -> i64 { return (x + 1) * 2 }
fn main() -> i64 {
    var data: [8]i64
    for i in 0..limit(ARG) {
        ACTION
        data[i] = i
    }
    return data[0]
}
"""
SLICE = """@inline(never) fn sum(x: []i64, y: []i64) -> i64 {
    if x.len < 3 { return 0 }
    var total: i64 = 0
    for i in 1..x.len - 1 {
        total += x[i - 1] + x[i] + x[i + 1]
    }
    return total
}
fn main() -> i64 {
    var data: [4]i64 = [1, 2, 3, 4]
    if sum(data[..], data[..]) != 15 { return 1 }
    return 0
}
"""

REVERSE = """fn main() -> i64 {
    var items: [__N__]i64
    var k: i64 = __K__
    var total: i64 = 0
    while __COND__ {
        k -= 1
        total += items[__IDX__]
    }
    return total
}
"""
REVERSE_EXTRA = """fn main() -> i64 {
    var items: [__N__]i64
    var k: i64 = __K__
    var total: i64 = 0
    while __COND__ {
        k -= 1
__EXTRA__        total += items[__IDX__]
    }
    return total
}
"""

def make_reverse(t, n, k, cond, idx, extra=""):
    return (t.replace("__N__", n).replace("__K__", k).replace("__COND__", cond)
             .replace("__IDX__", idx).replace("__EXTRA__", extra))


class Bounds(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)

    def compile(self, src, *flags, expect=0):
        (self.cwd / "app.fsc").write_text(src)
        proc = subprocess.run([CC, "--diagnostics=json", "--mem-report=sites",
                               *flags, "app.fsc", "-o", "app"], cwd=self.cwd,
                              timeout=10, text=True, capture_output=True)
        self.assertEqual(proc.returncode, expect, (src, proc.stdout[:600], proc.stderr[-300:]))
        return [json.loads(x) for x in proc.stdout.splitlines() if x.startswith("{")], proc.stderr

    def bounds(self, rows, fn, line):
        return [d["certificate"] for d in rows if d.get("kind") == "proof_site" and
                d["fn"] == fn and d["line"] == line and d["property"] == "inbounds"]

    def test_helper_limits(self):
        for opt in ("-O0", "-O2", "-O3"):
            for n, bad in [("3", False), ("4", True)]:
                with self.subTest(n=n, opt=opt):
                    src = LOCAL.replace("ARG", n).replace("ACTION", "")
                    rows, _ = self.compile(src, opt, "--check", expect=int(bad))
                    if bad:
                        self.assertIn(("mem_oob", 6), [(d.get("code"), d.get("line")) for d in rows])
                    else:
                        self.assertEqual(self.bounds(rows, "main", 6), [True])

    def test_early_exit_and_overflowing_bound(self):
        for arg, action in [("4", "if i == 8 { break }"),
                            ("4", "if i >= 8 { continue }"),
                            ("-1", ""), ("9223372036854775807", "")]:
            src = LOCAL.replace("ARG", arg).replace("ACTION", action)
            self.compile(src, "--check")

    def test_slice_window(self):
        for opt in ("-O0", "-O3"):
            for extra in ([], ["--no-proof-elision"]):
                rows, ir = self.compile(SLICE, opt, "--dump-ir=pre", *extra)
                self.assertEqual(self.bounds(rows, "sum", 5), [True] * 3)
                body = ir.split("fn sum [")[1].split("\nfn ")[0]
                self.assertEqual(body.count("bounds_trap"), 3 if extra else 0)
                subprocess.run([self.cwd / "app"], cwd=self.cwd, check=True, timeout=5)

    def test_distinct_lengths_and_offsets(self):
        for before, after in [("x[i + 1]", "y[i + 1]"), ("x[i + 1]", "x[i + 2]"),
                              ("x[i - 1]", "x[i - 2]"), ("1..x.len", "0..x.len"),
                              ("if x.len < 3 { return 0 }", ""),
                              ("total +=", "var z = &total; z[0] = 0; total +=")]:
            with self.subTest(after=after):
                rows, _ = self.compile(SLICE.replace(before, after), "--check")
                self.assertIn(False, self.bounds(rows, "sum", 5))

    def test_reverse_index_endpoints(self):
        bad = make_reverse(REVERSE, "5", "4", "k >= 0", "k")
        good = make_reverse(REVERSE, "5", "4", "k > 0", "k")
        for opt in ("-O0", "-O2", "--no-proof-elision"):
            with self.subTest(opt=opt):
                rows, _ = self.compile(good, opt, "--check")
                self.assertEqual(self.bounds(rows, "main", 7), [True])
                rows, _ = self.compile(bad, opt, "--check", expect=1)
                self.assertIn(("mem_oob", 7), [(d.get("code"), d.get("line")) for d in rows])

    def test_reverse_endpoints(self):
        good = [("5", "4", "k > 0", "k"), ("5", "5", "k > 0", "k"),
                ("5", "4", "k >= 0", "k + 1"), ("8", "8", "k > 0", "k"),
                ("5", "5", "k > 2", "k"), ("6", "4", "k > -2", "k + 2")]
        for n, k, cond, idx in good:
            with self.subTest(n=n, k=k, cond=cond, idx=idx):
                src = make_reverse(REVERSE, n, k, cond, idx)
                rows, _ = self.compile(src, "--no-proof-elision", "--check")
                self.assertEqual(self.bounds(rows, "main", 7), [True])
        bad = [("16", "4", "k > 1", "k - 3"), ("16", "4", "k > 0", "k + 32"), ("16", "4", "k > 0", "k - 32"),
               ("5", "4", "k >= 0", "k"), ("5", "6", "k > 0", "k"),
               ("5", "5", "k > 0", "k + 1"), ("5", "4", "k > 0", "k - 2"),
               ("4", "5", "k > 2", "k")]
        for n, k, cond, idx in bad:
            with self.subTest(bad=(n, k, cond, idx)):
                src = make_reverse(REVERSE, n, k, cond, idx)
                rows, _ = self.compile(src, "--check", expect=1)
                self.assertIn(("mem_oob", 7), [(d.get("code"), d.get("line")) for d in rows])

    def test_reverse_constant_stop_slot(self):
        src = """fn main() -> i64 {
    var items: [4]i64
    var k: i64 = 4
    var stop: i64 = 0
    var total: i64 = 0
    while k > stop {
        k -= 1
        total += items[k]
    }
    return total
}
"""
        rows, _ = self.compile(src, "--no-proof-elision", "--check")
        self.assertEqual(self.bounds(rows, "main", 8), [True])

    def test_reverse_conservative(self):
        cases = [
            make_reverse(REVERSE, "1", "0", "k > 0", "k"),
            make_reverse(REVERSE, "1", "-1", "k > 0", "k"),
            make_reverse(REVERSE_EXTRA, "1", "4", "k > 0", "k", "        if k > 2 { break }\n"),
            make_reverse(REVERSE_EXTRA, "3", "4", "k > 0", "k", "        k -= 1\n"),
            make_reverse(REVERSE, "5", "4", "k >= -9223372036854775808", "k"),
            make_reverse(REVERSE, "5", "4", "k > 0", "k + 9223372036854775807"),
        ]
        for src in cases:
            rows, _ = self.compile(src, "--check")
            self.assertNotIn("mem_oob", [d.get("code") for d in rows])
        call = """@inline(never) fn helper() -> i64 { return 0 }
fn main() -> i64 {
    var items: [1]i64
    var k: i64 = 4
    var total: i64 = 0
    while k > 0 {
        k -= 1
        let extra = helper()
        total += items[k] + extra
    }
    return total
}
"""
        rows, _ = self.compile(call, "--check")
        self.assertNotIn("mem_oob", [d.get("code") for d in rows])

if __name__ == "__main__":
    unittest.main()
