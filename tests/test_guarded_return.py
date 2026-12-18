# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Sign-only range for zero-argument constant i64 helper calls."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(sys.argv.pop(1)).resolve()
BASE = """import std.mem
HELPER
fn main(argc: i64, argv: **u8) -> i64 {
    BODY
}
"""
GUARDED = """let n = payload()
    if n > HEAP_MAX_ALLOC - 8 { return 0 }
    let p = heap_alloc(n + 8)
    if p != null { heap_free(p) }
    return 0"""
HELPER_ZERO = "@inline(never) fn payload() -> i64 { return 0 }"
HELPER_MAX = "@inline(never) fn payload() -> i64 { return 9223372036854775807 }"


class GuardedReturn(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)
        self.bin = self.cwd / "app"

    def build(self, helper, body, opt, ok=True):
        src = BASE.replace("HELPER", helper).replace("BODY", body)
        (self.cwd / "app.fsc").write_text(src)
        p = subprocess.run([COMPILER, opt, "--diagnostics=json", "-I", ROOT,
                            "--check", "--mem-strict-static", "app.fsc", "-o", self.bin],
                           cwd=self.cwd, text=True, capture_output=True, timeout=12)
        self.assertIn(p.returncode, (0,) if ok else (1,), p.stdout + p.stderr)
        return [json.loads(line) for line in p.stdout.splitlines() if line.startswith("{")]

    def reject(self, helper, body, opt):
        ds = self.build(helper, body, opt, ok=False)
        self.assertIn("mem_alloc_overflow", [d.get("code") for d in ds], ds)

    def test_safe_sign_with_dominating_bound(self):
        for opt in ("-O0", "-O2", "-O3"):
            with self.subTest(opt=opt):
                self.build(HELPER_ZERO, GUARDED, opt)
                self.build(HELPER_ZERO.replace("return 0", "return 96"), GUARDED, opt)

    def test_unreachable_guard_path(self):
        # The return value makes the guard always taken, but the audit does not
        # prune dead successors: the allocation path must still be checked with
        # sign + dominating upper bound.
        for opt in ("-O0", "-O2", "-O3"):
            with self.subTest(opt=opt):
                self.build(HELPER_MAX, GUARDED, opt)

    def test_negative_constant_rejected(self):
        helper = "@inline(never) fn payload() -> i64 { return -9 }"
        for opt in ("-O0", "-O2", "-O3"):
            with self.subTest(opt=opt):
                self.reject(helper, GUARDED, opt)

    def test_guarded_add_instrumentation(self):
        # Inspect the first instrumented IR before optimization can fold or
        # merge a check. Only the fully bounded case can omit the addition trap.
        helper = HELPER_ZERO.replace("return 0", "return 96")
        for bounded in (False, True):
            body = GUARDED if bounded else GUARDED.replace("if n > HEAP_MAX_ALLOC - 8 { return 0 }", "")
            source = BASE.replace("HELPER", helper).replace("BODY", body)
            (self.cwd / "app.fsc").write_text(source)
            for extra in ([], ["--no-proof-elision"]):
                with self.subTest(bounded=bounded, flags=extra):
                    p = subprocess.run([COMPILER, "-O3", "-I", ROOT, "--dump-ir=pre",
                                        "--memory=fast", *extra, "app.fsc", "-o", self.bin],
                                       cwd=self.cwd, text=True, capture_output=True, timeout=12)
                    self.assertEqual(p.returncode, 0, p.stderr[-500:])
                    main = p.stderr.split("fn main [", 1)[1].split("\nfn ", 1)[0]
                    self.assertEqual(main.count("add_ovf"), int(not bounded or bool(extra)))
                    subprocess.run([self.bin], cwd=self.cwd, check=True, timeout=3)

    def test_mutable_unknown_and_signature_near_misses(self):
        cases = {
            "reassigned": (HELPER_ZERO,
                           """var n = payload()
    if n > HEAP_MAX_ALLOC - 8 { return 0 }
    n = argc
    let p = heap_alloc(n + 8)
    if p != null { heap_free(p) }
    return 0"""),
            "aliased": (HELPER_ZERO,
                        """var n = payload()
    let a = &n
    a[0] = argc
    if n > HEAP_MAX_ALLOC - 8 { return 0 }
    let p = heap_alloc(n + 8)
    if p != null { heap_free(p) }
    return 0"""),
            "nested_call": ("@inline(never) fn inner() -> i64 { return 0 }\n"
                            "@inline(never) fn payload() -> i64 { return inner() }",
                            GUARDED),
            "parameterized": ("@inline(never) fn payload(x: i64) -> i64 { return 0 }",
                              """let n = payload(argc)
    if n > HEAP_MAX_ALLOC - 8 { return 0 }
    let p = heap_alloc(n + 8)
    if p != null { heap_free(p) }
    return 0"""),
            "mutable_body": ("@inline(never) fn payload() -> i64 { var x: i64 = 0; x = x + 1; return x }",
                             GUARDED),
            "exported": ("@export @inline(never) fn payload() -> i64 { return 0 }", GUARDED),
            "abi": ("@abi(\"sysv\")\n@inline(never)\nfn payload() -> i64 { return 0 }", GUARDED),
            "extra_body": ("@inline(never) fn payload() -> i64 { let x: i64 = 0; return x }", GUARDED),
        }
        for name, (helper, body) in cases.items():
            for opt in ("-O0", "-O2", "-O3"):
                with self.subTest(name=name, opt=opt):
                    self.reject(helper, body, opt)

    def test_no_upper_limit_near_misses(self):
        cases = {
            "unguarded": """let n = payload()
    let p = heap_alloc(n + 8)
    if p != null { heap_free(p) }
    return 0""",
            "lower_only": """let n = payload()
    if n < 0 { return 0 }
    let p = heap_alloc(n + 8)
    if p != null { heap_free(p) }
    return 0""",
            "tight_guard_off_by_one": """let n = payload()
    if n > HEAP_MAX_ALLOC - 7 { return 0 }
    let p = heap_alloc(n + 8)
    if p != null { heap_free(p) }
    return 0""",
            "product_unguarded": """let n = payload()
    let p = heap_alloc(n * 24)
    if p != null { heap_free(p) }
    return 0""",
        }
        for name, body in cases.items():
            for opt in ("-O0", "-O2", "-O3"):
                with self.subTest(name=name, opt=opt):
                    self.reject(HELPER_ZERO, body, opt)


if __name__ == "__main__":
    unittest.main()
