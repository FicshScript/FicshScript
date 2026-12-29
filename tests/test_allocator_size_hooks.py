# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Custom allocator size hooks must survive lifecycle proof elision when size is unproven."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(sys.argv.pop(1)).resolve()
CHECKED = ("fast", "verified", "strict", "provenance", "tsan", "full")
TRAP = "allocation size integer overflow detected"
LIMIT = 1 << 48
ELIDE = re.compile(r"Proof-elide n/b/m/a/u/r:\s*(\d+)/(\d+)/(\d+)/(\d+)/(\d+)/(\d+)")
INLINE_IMM = re.compile(r"\bimm=(-?\d+)\b")

CUSTOM = """fn retire(@free("custom_hooks") p: *u8) {}
@inline(never)
fn carve(n: i64) -> @alloc("custom_hooks", n) *u8 {
    return null
}
__HELPER__fn main(argc: i64, argv: **u8) -> i64 {
__GUARD__    let p = carve(__SIZE__)
    if p != null { retire(p); return 1 }
    return 0
}
"""

NULL_RETURN = """fn retire(@free("custom_hooks") p: *u8) {}
@inline(never)
fn carve(n: i64) -> @alloc("custom_hooks", n) *u8 {
    if n >= 0 { return null }
    return null
}
fn main(argc: i64, argv: **u8) -> i64 {
    let p = carve(argc - 2)
    if p != null { retire(p); return 1 }
    return 0
}
"""

KNOWN_INDEX = """fn retire(@free("custom_hooks") p: *u8) {}
@inline(never)
fn carve(tag: i64, n: i64) -> @alloc("custom_hooks", n) *u8 {
    return null
}
fn main(argc: i64, argv: **u8) -> i64 {
    let p = carve(1, argc - 2)
    if p != null { retire(p); return 1 }
    return 0
}
"""

U64_FALLBACK = """fn retire(@free("custom_hooks") p: *u8) {}
@inline(never)
fn carve(n: u64) -> @alloc("custom_hooks", n) *u8 {
    return null
}
fn main(argc: i64, argv: **u8) -> i64 {
    let p = carve(((argc - 2) as u64))
    if p != null { retire(p); return 1 }
    return 0
}
"""

DEFERRED = """fn retire(@free("custom_hooks") p: *u8) {}
@inline(never)
fn carve(n: i64) -> @alloc("custom_hooks", n) *u8 {
    return null
}
@inline(never)
fn touch(p: *u8) -> i64 {
    if p == null { return 1 }
    return 0
}
fn main(argc: i64, argv: **u8) -> i64 {
    let p = carve(__SIZE__)
    if p != null {
        let v = touch(p)
        retire(p)
        return v
    }
    return 0
}
"""

REPRO = """fn release(@free("measure") p: *u8) {}
var seen: i64 = 0
@inline(never)
fn capture(n: i64) -> @alloc("measure", n) *u8 {
    seen = n
    return null
}
@inline(never)
fn work(delta: i64) -> i64 {
    var n: i64 = -1
    var i: i64 = 0
    while i < 0 {
        n += delta
        i += 1
    }
    let p = capture(n + 0)
    if p != null { release(p); return 3 }
    return seen
}
fn main(argc: i64, argv: **u8) -> i64 {
    let x = work(((-9223372036854775807 - 1)) + (argc - 1))
    if x != -1 { return 4 }
    return 0
}
"""


def custom_source(size, guard="", helper=""):
    return CUSTOM.replace("__SIZE__", size).replace("__GUARD__", guard).replace("__HELPER__", helper)


def deferred_source(size):
    return DEFERRED.replace("__SIZE__", size)


class AllocatorSizeHooks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)
        self.bin = self.cwd / "app"

    def build(self, source, *flags, ok=True):
        (self.cwd / "app.fsc").write_text(source)
        p = subprocess.run([str(COMPILER), "-O2", "--diagnostics=json", "-I", str(ROOT),
                            *flags, "app.fsc", "-o", str(self.bin)],
                           cwd=self.cwd, text=True, capture_output=True, timeout=30)
        self.assertIn(p.returncode, (0,) if ok else (1,), p.stdout + p.stderr)
        return p

    def run_bin(self):
        return subprocess.run([str(self.bin)], cwd=self.cwd, capture_output=True, timeout=5)

    def alloc_elisions(self, p):
        m = ELIDE.search(p.stdout + p.stderr)
        self.assertIsNotNone(m, p.stdout + p.stderr)
        return int(m.group(4))

    def trap_line(self, source, needle):
        return next(i for i, line in enumerate(source.splitlines(), 1) if needle in line)

    def inline_size_lines(self, p):
        lines = []
        for text in p.stderr.splitlines():
            if "sub_ovf" not in text or "aux=1" not in text:
                continue
            m = INLINE_IMM.search(text)
            if m is not None:
                lines.append(int(m.group(1)))
        return lines

    def assert_inline_size_check(self, p, line, present):
        lines = self.inline_size_lines(p)
        if present:
            self.assertIn(line, lines, p.stderr[-2000:])
            self.assertIn("const_i imm=281474976710656", p.stderr, p.stderr[-2000:])
        else:
            self.assertNotIn(line, lines, p.stderr[-2000:])

    def assert_runtime_trap(self, p, line):
        run = self.run_bin()
        self.assertEqual(run.returncode, 134, run.stderr)
        err = run.stderr.decode("utf-8", "replace")
        self.assertIn(TRAP, err)
        self.assertRegex(err, rf"\[[^\]]*(?:line |:){line}\]")

    def assert_checked_trap(self, source, label, needle, expected_elide=2, inline_check=True):
        line = self.trap_line(source, needle)
        inline_check = inline_check and expected_elide != 0
        for mode in CHECKED:
            with self.subTest(shape=label, mode=mode, flags="on"):
                p = self.build(source, "--memory=" + mode, "--opt-report", "--dump-ir=pre")
                self.assertEqual(self.alloc_elisions(p), expected_elide)
                self.assert_inline_size_check(p, line, inline_check)
                self.assert_runtime_trap(p, line)
            with self.subTest(shape=label, mode=mode, flags="no-proof-elision"):
                p = self.build(source, "--memory=" + mode, "--opt-report", "--dump-ir=pre",
                               "--no-proof-elision")
                self.assertEqual(self.alloc_elisions(p), 0)
                self.assert_inline_size_check(p, line, False)
                self.assert_runtime_trap(p, line)
        with self.subTest(shape=label, mode="off"):
            self.build(source, "--memory=off")
            run = self.run_bin()
            self.assertEqual(run.returncode, 0, run.stderr)

    def assert_valid_ok(self, source, label, expected_elide, needle, inline_check):
        line = self.trap_line(source, needle)
        inline_check = inline_check and expected_elide != 0
        for mode in CHECKED:
            with self.subTest(shape=label, mode=mode, flags="on"):
                p = self.build(source, "--memory=" + mode, "--opt-report", "--dump-ir=pre")
                self.assertEqual(self.alloc_elisions(p), expected_elide)
                self.assert_inline_size_check(p, line, inline_check)
                run = self.run_bin()
                self.assertEqual(run.returncode, 0, run.stderr)
            with self.subTest(shape=label, mode=mode, flags="no-proof-elision"):
                p = self.build(source, "--memory=" + mode, "--opt-report", "--dump-ir=pre",
                               "--no-proof-elision")
                self.assertEqual(self.alloc_elisions(p), 0)
                self.assert_inline_size_check(p, line, False)
                run = self.run_bin()
                self.assertEqual(run.returncode, 0, run.stderr)
        with self.subTest(shape=label, mode="off"):
            self.build(source, "--memory=off")
            run = self.run_bin()
            self.assertEqual(run.returncode, 0, run.stderr)

    def test_unproven_negative_keeps_inline_size_trap(self):
        self.assert_checked_trap(custom_source("argc - 2"), "negative", "let p = carve(")

    def test_unproven_null_return_keeps_inline_size_trap(self):
        self.assert_checked_trap(NULL_RETURN, "null-return", "let p = carve(")

    def test_unproven_over_limit_keeps_inline_size_trap(self):
        self.assert_checked_trap(custom_source("argc + 281474976710656"), "over", "let p = carve(")

    def test_exact_limit_boundary_is_valid_with_inline_trap(self):
        self.assert_valid_ok(custom_source("argc + 281474976710655"), "limit", 2,
                             "let p = carve(", True)

    def test_known_index_parameter_lowers_size_check(self):
        self.assert_checked_trap(KNOWN_INDEX, "index-1", "let p = carve(1, argc - 2)")

    def test_user_functions_named_like_the_standard_allocator(self):
        src = custom_source("argc - 2").replace("carve", "heap_alloc").replace("retire", "heap_free")
        self.assert_checked_trap(src, "same_names", "let p = heap_alloc(",
                                 expected_elide=0, inline_check=False)

    def test_non_i64_size_parameter_keeps_hooks(self):
        self.assert_checked_trap(U64_FALLBACK, "u64-fallback", "let p = carve(",
                                 expected_elide=0, inline_check=False)

    def test_proven_constant_still_elides_pair(self):
        self.assert_valid_ok(custom_source("64"), "constant", 2, "let p = carve(", False)

    def test_valid_guarded_elides_pair(self):
        src = custom_source("argc", "    if argc < 0 || argc > 64 { return 0 }\n")
        self.assert_valid_ok(src, "guarded", 2, "let p = carve(", False)

    def test_valid_unproven_keeps_inline_trap(self):
        self.assert_valid_ok(custom_source("argc"), "unproven", 2, "let p = carve(", True)

    def test_deferred_borrow_unproven_negative_keeps_size_trap(self):
        self.assert_checked_trap(deferred_source("argc - 2"), "deferred-negative", "let p = carve(")

    def test_deferred_borrow_unproven_over_limit_keeps_size_trap(self):
        self.assert_checked_trap(deferred_source("argc + 281474976710656"), "deferred-over",
                                 "let p = carve(")

    def test_deferred_borrow_proven_constant_still_elides_pair(self):
        self.assert_valid_ok(deferred_source("64"), "deferred-constant", 2, "let p = carve(", False)

    def test_deferred_borrow_valid_unproven_keeps_inline_trap(self):
        self.assert_valid_ok(deferred_source("argc"), "deferred-unproven", 2, "let p = carve(", True)

    def test_loop_recurrence_repro(self):
        self.assert_checked_trap(REPRO, "loop-recurrence", "let p = capture(n + 0)")

    def test_constant_invalid_diagnoses_unchanged(self):
        cases = ((-1, "negative constant allocation size"),
                 (LIMIT + 1, "allocation size exceeds maximum allowed limit (possible overflow)"))
        for size, message in cases:
            with self.subTest(size=size):
                source = custom_source(str(size))
                p = self.build(source, "--check", "--memory=fast", ok=False)
                recs = [json.loads(line) for line in p.stdout.splitlines() if line.startswith("{")]
                line = self.trap_line(source, "let p = carve(")
                self.assertTrue(any(r.get("code") == "mem_alloc_overflow" and
                                    r.get("message") == message and r.get("line") == line
                                    for r in recs), recs)

    def test_standard_heap_fast_path_keeps_size_validation(self):
        template = """import std.mem
fn main(argc: i64, argv: **u8) -> i64 {
    let p = heap_alloc(__SIZE__)
    if p != null { heap_free(p); return 1 }
    return 0
}
"""
        for expr in ("argc - 2", "argc + 281474976710657"):
            source = template.replace("__SIZE__", expr)
            for mode in CHECKED:
                with self.subTest(expr=expr, mode=mode, flags="on"):
                    p = self.build(source, "--memory=" + mode, "--opt-report", "--dump-ir=pre")
                    self.assertEqual(self.alloc_elisions(p), 2)
                    self.assertNotIn(3, self.inline_size_lines(p))
                    self.assertEqual(self.inline_size_lines(p), [])
                    run = self.run_bin()
                    self.assertEqual(run.returncode, 134, run.stderr)
                    self.assertIn(TRAP, run.stderr.decode("utf-8", "replace"))
                with self.subTest(expr=expr, mode=mode, flags="no-proof-elision"):
                    p = self.build(source, "--memory=" + mode, "--opt-report", "--dump-ir=pre",
                                   "--no-proof-elision")
                    self.assertEqual(self.alloc_elisions(p), 0)
                    self.assertEqual(self.inline_size_lines(p), [])
                    run = self.run_bin()
                    self.assertEqual(run.returncode, 134, run.stderr)
                    self.assertIn(TRAP, run.stderr.decode("utf-8", "replace"))
            with self.subTest(expr=expr, mode="off"):
                self.build(source, "--memory=off")
                run = self.run_bin()
                self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == "__main__":
    unittest.main()
