# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Guarded dynamic ranges for pure signed-i64 allocation-size helpers."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(sys.argv.pop(1)).resolve()

H_MUL = "@inline(never) fn storage(count: i64) -> i64 { return count * 24 }"
H_MUL_REV = "@inline(never) fn storage(count: i64) -> i64 { return 24 * count }"
H_ADD = "@inline(never) fn storage(count: i64) -> i64 { return count + 8 }"
H_ADD_REV = "@inline(never) fn storage(count: i64) -> i64 { return 8 + count }"
H_SUB = "@inline(never) fn storage(count: i64) -> i64 { return count - 8 }"
H_RSUB = "@inline(never) fn storage(count: i64) -> i64 { return 1000 - count }"
H_NEGMUL = "@inline(never) fn storage(count: i64) -> i64 { return count * -24 }"
H_NEGMUL_REV = "@inline(never) fn storage(count: i64) -> i64 { return -24 * count }"

MUL_GUARD = "if argc < 1 || argc > HEAP_MAX_ALLOC / 24 { return 0 }"
ADD_GUARD = "if argc < 0 || argc > HEAP_MAX_ALLOC - 8 { return 0 }"
SUB_GUARD = "if argc < 9 || argc > HEAP_MAX_ALLOC + 8 { return 0 }"
RSUB_GUARD = "if argc < 1 || argc > 999 { return 0 }"
SIGNED_GUARD = "if argc < -10 || argc > -1 { return 0 }"


def alloc_body(size: str) -> str:
    return (
        f"let p = heap_alloc({size})\n"
        "if p == null { return 1 }\n"
        "heap_free(p)\n"
        "return 0"
    )


def make_source(helper: str, body: str) -> str:
    indented = "\n".join("    " + line for line in body.strip("\n").splitlines())
    return f"import std.mem\n{helper}\nfn main(argc: i64, argv: **u8) -> i64 {{\n{indented}\n}}\n"


GOOD = {
    "guarded_mul": (H_MUL, MUL_GUARD + "\n" + alloc_body("storage(argc)")),
    "guarded_mul_reversed_operands": (H_MUL_REV, MUL_GUARD + "\n" + alloc_body("storage(argc)")),
    "guarded_add": (H_ADD, ADD_GUARD + "\n" + alloc_body("storage(argc)")),
    "guarded_add_reversed_operands": (H_ADD_REV, ADD_GUARD + "\n" + alloc_body("storage(argc)")),
    "guarded_sub": (H_SUB, SUB_GUARD + "\n" + alloc_body("storage(argc)")),
    "guarded_constant_minus_n": (H_RSUB, RSUB_GUARD + "\n" + alloc_body("storage(argc)")),
    "guarded_negative_mul_signed_range": (H_NEGMUL, SIGNED_GUARD + "\n" + alloc_body("storage(argc)")),
    "guarded_negative_mul_reversed_signed_range": (H_NEGMUL_REV, SIGNED_GUARD + "\n" + alloc_body("storage(argc)")),
    "guarded_add_signed_range": (H_ADD, "if argc < -7 || argc > 100 { return 0 }\n" + alloc_body("storage(argc)")),
    "guarded_singleton_equality": (H_MUL, "if argc != 3 { return 0 }\n" + alloc_body("storage(argc)")),
}

BAD = {
    "missing_guard": (H_MUL, alloc_body("storage(argc)")),
    "weak_lower_only": (H_MUL, "if argc < 1 { return 0 }\n" + alloc_body("storage(argc)")),
    "weak_upper_only": (H_MUL, "if argc > HEAP_MAX_ALLOC / 24 { return 0 }\n" + alloc_body("storage(argc)")),
    "off_by_one_upper": (H_MUL, "if argc < 1 || argc > HEAP_MAX_ALLOC / 24 + 1 { return 0 }\n" + alloc_body("storage(argc)")),
    "negative_endpoint": (H_NEGMUL, "if argc < -10 || argc > 1 { return 0 }\n" + alloc_body("storage(argc)")),
    "endpoint_mul_overflow": (
        "@inline(never) fn storage(count: i64) -> i64 { return count * 1000000000000000000 }",
        "if argc < 1 || argc > 100 { return 0 }\n" + alloc_body("storage(argc)"),
    ),
    "endpoint_negative_mul_overflow": (
        "@inline(never) fn storage(count: i64) -> i64 { return count * -1000000000000000000 }",
        "if argc < -100 || argc > -1 { return 0 }\n" + alloc_body("storage(argc)"),
    ),
    "endpoint_add_overflow": (
        "@inline(never) fn storage(count: i64) -> i64 { return count + 9223372036854775800 }",
        "if argc < 1 || argc > 100 { return 0 }\n" + alloc_body("storage(argc)"),
    ),
    "endpoint_constant_minus_overflow": (
        "@inline(never) fn storage(count: i64) -> i64 { return -9223372036854775800 - count }",
        "if argc < 1 || argc > 100 { return 0 }\n" + alloc_body("storage(argc)"),
    ),
    "aliased_slot_write": (
        H_MUL,
        "var n = argc\n"
        "if n < 1 || n > HEAP_MAX_ALLOC / 24 { return 0 }\n"
        "let a = &n\n"
        "a[0] = argc\n"
        + alloc_body("storage(n)"),
    ),
    "aliased_slot_even_constant_write": (
        H_MUL,
        "var n = argc\n"
        "if n < 1 || n > HEAP_MAX_ALLOC / 24 { return 0 }\n"
        "let a = &n\n"
        "a[0] = 1\n"
        + alloc_body("storage(n)"),
    ),
    "mutated_after_guard": (
        H_MUL,
        "var n = argc\n"
        "if n < 1 || n > HEAP_MAX_ALLOC / 24 { return 0 }\n"
        "n = argc\n"
        + alloc_body("storage(n)"),
    ),
    "join_with_unbounded_path": (
        H_MUL,
        "var n = argc\n"
        "if argc > 0 {\n"
        "    if n < 1 || n > HEAP_MAX_ALLOC / 24 { return 0 }\n"
        "}\n"
        + alloc_body("storage(n)"),
    ),
    "cast_actual_operand": (H_MUL, MUL_GUARD + "\n" + alloc_body("storage(argc as i32 as i64)")),
    "cast_in_helper": (
        "@inline(never) fn storage(count: i64) -> i64 { return ((count as i32) as i64) * 24 }",
        MUL_GUARD + "\n" + alloc_body("storage(argc)"),
    ),
    "mutable_helper_slot": (
        "@inline(never) fn storage(count: i64) -> i64 { var x = count\nx = x * 24\nreturn x }",
        MUL_GUARD + "\n" + alloc_body("storage(argc)"),
    ),
    "nested_unknown_call": (
        "@inline(never) fn inner(count: i64) -> i64 { return count * 24 }\n"
        "@inline(never) fn storage(count: i64) -> i64 { return inner(count) }",
        MUL_GUARD + "\n" + alloc_body("storage(argc)"),
    ),
    "unknown_call_chain": (
        "@inline(never) fn inner(count: i64) -> i64 { return count * 24 }\n"
        "@inline(never) fn middle(count: i64) -> i64 { return inner(count) }\n"
        "@inline(never) fn storage(count: i64) -> i64 { return middle(count) }",
        MUL_GUARD + "\n" + alloc_body("storage(argc)"),
    ),
    "unknown_actual_call": (
        "@inline(never) fn bump(count: i64) -> i64 { return count + 1 }\n" + H_MUL,
        MUL_GUARD + "\n" + alloc_body("storage(bump(argc))"),
    ),
    "indirect_call": (
        H_MUL,
        MUL_GUARD + "\nlet f: fn(i64) -> i64 = storage\n" + alloc_body("f(argc)"),
    ),
    "recursive_helper": (
        "@inline(never) fn storage(count: i64) -> i64 { if count <= 0 { return 0 }\nreturn storage(count - 1) * 24 }",
        MUL_GUARD + "\n" + alloc_body("storage(argc)"),
    ),
    "contradictory_unreachable_bound": (
        H_MUL,
        "if argc < 10 && argc > 100 { return 0 }\n" + alloc_body("storage(argc)"),
    ),
}


class SizeRanges(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)
        self.src = self.cwd / "app.fsc"
        self.bin = self.cwd / "app"

    def check(self, helper, body, opt, flags=(), ok=True):
        self.src.write_text(make_source(helper, body))
        cmd = [str(COMPILER), opt, *flags, "-I", str(ROOT), "--diagnostics=json",
               "--check", "--mem-strict-static", "app.fsc"]
        p = subprocess.run(cmd, cwd=self.cwd, text=True, capture_output=True, timeout=12)
        self.assertIn(p.returncode, (0,) if ok else (1,), p.stdout + p.stderr)
        return [json.loads(line) for line in p.stdout.splitlines() if line.startswith("{")]

    def reject(self, helper, body, opt, flags=()):
        ds = self.check(helper, body, opt, flags=flags, ok=False)
        self.assertIn("mem_alloc_overflow", [d.get("code") for d in ds], ds)

    def test_good_guarded_and_signed_callee_ranges(self):
        for name, (helper, body) in GOOD.items():
            for opt in ("-O0", "-O2", "-O3"):
                with self.subTest(name=name, opt=opt):
                    self.check(helper, body, opt)

    def test_good_guarded_without_proof_elision(self):
        for name, (helper, body) in GOOD.items():
            with self.subTest(name=name):
                self.check(helper, body, "-O2", flags=("--no-proof-elision",))
                self.src.write_text(make_source(helper, body))
                p = subprocess.run(
                    [str(COMPILER), "-O2", "-I", str(ROOT), "--memory=fast",
                     "--no-proof-elision", "app.fsc", "-o", str(self.bin)],
                    cwd=self.cwd, text=True, capture_output=True, timeout=20,
                )
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                subprocess.run([str(self.bin)], cwd=self.cwd, check=True, timeout=5)

    def test_bad_and_unproven_near_misses(self):
        for name, (helper, body) in BAD.items():
            for opt in ("-O0", "-O2", "-O3"):
                with self.subTest(name=name, opt=opt):
                    self.reject(helper, body, opt)

    def test_literal_diagnostics_preserved(self):
        cases = {
            "negative": (
                "@inline(never) fn compute(n: i64) -> i64 { return n - 1 }",
                "compute(0)",
                "negative constant allocation size",
            ),
            "limit": (
                "@inline(never) fn compute(n: i64) -> i64 { return n * 1000000000000000 }",
                "compute(1000)",
                "exceeds maximum allowed limit",
            ),
            "overflow": (
                "@inline(never) fn compute(n: i64) -> i64 { return n + 1 }",
                "compute(9223372036854775807)",
                "compile-time integer overflow in allocation size",
            ),
        }
        for name, (helper, size, message) in cases.items():
            for opt in ("-O0", "-O2", "-O3"):
                with self.subTest(name=name, opt=opt):
                    ds = self.check(helper, alloc_body(size), opt, ok=False)
                    self.assertTrue(
                        any(d.get("code") == "mem_alloc_overflow" and message in d.get("message", "")
                            for d in ds),
                        ds,
                    )


if __name__ == "__main__":
    unittest.main()
