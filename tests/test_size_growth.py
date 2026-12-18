# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Static proof tests for exact positive allocation-size doubling loops."""
from pathlib import Path
import subprocess
import sys
import tempfile

compiler = Path(sys.argv[1] if len(sys.argv) > 1 else "build/ficshc").resolve()

HEAD = "import std.mem\n"
TAIL = """
    let p = heap_alloc(CONSUMER)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
"""


def program(body, consumer="cap", main_sig="fn main() -> i64", extra=""):
    return HEAD + extra + main_sig + " {\n" + body + TAIL.replace("CONSUMER", consumer)


SAFE = {
    "basic": program("""
    var cap: i64 = 16
    while cap < 100 {
        cap = cap * 2
    }
"""),
    "local_need": program("""
    var cap: i64 = 16
    var need: i64 = 100
    while cap < need {
        cap = cap * 2
    }
"""),
    "operand_order": program("""
    var cap: i64 = 16
    while cap < 100 {
        cap = 2 * cap
    }
"""),
    "compound_mul": program("""
    var cap: i64 = 16
    while cap < 100 {
        cap *= 2
    }
"""),
    "shift_one": program("""
    var cap: i64 = 16
    while cap < 100 {
        cap = cap << 1
    }
"""),
    "add_self": program("""
    var cap: i64 = 16
    while cap < 100 {
        cap += cap
    }
"""),
    "reversed_cond": program("""
    var cap: i64 = 16
    while 100 > cap {
        cap *= 2
    }
"""),
    "skip_equal": program("""
    var cap: i64 = 64
    while cap < 64 {
        cap = cap * 2
    }
"""),
    "skip_below": program("""
    var cap: i64 = 64
    while cap < 10 {
        cap = cap * 2
    }
"""),
    "start_one": program("""
    var cap: i64 = 1
    while cap < 5 {
        cap = cap * 2
    }
"""),
    "less_equal": program("""
    var cap: i64 = 16
    var need: i64 = 16
    while cap <= need {
        cap = cap * 2
    }
"""),
    "less_equal_boundary": program("""
    var cap: i64 = 16
    while cap <= 128 {
        cap = cap * 2
    }
"""),
    "strict_boundary": program("""
    var cap: i64 = 16
    while cap < 128 {
        cap = cap * 2
    }
"""),
    "footer_add": program("""
    var cap: i64 = 16
    while cap < 100 {
        cap = cap * 2
    }
""", consumer="cap + 8"),
    "footer_sub": program("""
    var cap: i64 = 16
    while cap < 100 {
        cap = cap * 2
    }
""", consumer="cap - 8"),
    "limit_exact": program("""
    var cap: i64 = 1
    while cap < 281474976710656 {
        cap = cap * 2
    }
"""),
    "limit_exact_footer_sub": program("""
    var cap: i64 = 1
    while cap < 281474976710656 {
        cap = cap * 2
    }
""", consumer="cap - 8"),
    "field_growth": HEAD + """
struct Grow { cap: i64, need: i64 }
fn main() -> i64 {
    var g = Grow { cap: 16, need: 100 }
    while g.cap < g.need {
        g.cap = g.cap * 2
    }
    let p = heap_alloc(g.cap)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
""",
}

UNCHANGED = {
    "start_zero": program("""
    var cap: i64 = 0
    while cap < 100 {
        cap = cap * 2
    }
"""),
    "need_negative": program("""
    var cap: i64 = 16
    while cap < -1 {
        cap = cap * 2
    }
"""),
}

UNSAFE = {
    "start_negative": (program("""
    var cap: i64 = -16
    while cap < 100 {
        cap = cap * 2
    }
"""), "unbounded arithmetic in allocation size may overflow"),
    "dynamic_need": (program("""
    var cap: i64 = 16
    while cap < argc {
        cap = cap * 2
    }
""", main_sig="fn main(argc: i64, argv: **u8) -> i64"),
                      "unbounded arithmetic in allocation size may overflow"),
    "dynamic_start": (program("""
    var cap: i64 = argc
    while cap < 100 {
        cap = cap * 2
    }
""", main_sig="fn main(argc: i64, argv: **u8) -> i64"),
                      "unbounded arithmetic in allocation size may overflow"),
    "multiplier_three": (program("""
    var cap: i64 = 16
    while cap < 100 {
        cap = cap * 3
    }
"""), "unbounded arithmetic in allocation size may overflow"),
    "shift_two": (program("""
    var cap: i64 = 16
    while cap < 100 {
        cap = cap << 2
    }
"""), "unbounded arithmetic in allocation size may overflow"),
    "add_step": (program("""
    var cap: i64 = 16
    while cap < 100 {
        cap = cap + 2
    }
"""), "unbounded arithmetic in allocation size may overflow"),
    "reversed_shift": (program("""
    var cap: i64 = 16
    while cap < 100 {
        cap = 1 << cap
    }
"""), "unbounded arithmetic in allocation size may overflow"),
    "double_update": (program("""
    var cap: i64 = 16
    while cap < 100 {
        cap = cap * 2
        cap = cap * 2
    }
"""), "unbounded arithmetic in allocation size may overflow"),
    "double_prefix": (program("""
    var cap: i64 = 16
    cap = 32
    while cap < 100 {
        cap = cap * 2
    }
"""), "unbounded arithmetic in allocation size may overflow"),
    "alias": (program("""
    var cap: i64 = 16
    let pc = &cap
    while cap < 100 {
        cap = cap * 2
    }
""", consumer="pc[0]"), "unbounded arithmetic in allocation size may overflow"),
    "early_break": (program("""
    var cap: i64 = 16
    while cap < 100 {
        cap = cap * 2
        if cap == 64 { break }
    }
"""), "unbounded arithmetic in allocation size may overflow"),
    "post_mutation": (program("""
    var cap: i64 = 16
    while cap < 100 {
        cap = cap * 2
    }
    cap += 1
"""), "unbounded arithmetic in allocation size may overflow"),
    "limit_plus_one": (program("""
    var cap: i64 = 1
    while cap < 281474976710657 {
        cap = cap * 2
    }
"""), "allocation size exceeds maximum allowed limit (possible overflow)"),
    "start_over_limit": (program("""
    var cap: i64 = 281474976710657
    while cap < 281474976710657 {
        cap = cap * 2
    }
"""), "allocation size exceeds maximum allowed limit (possible overflow)"),
    "footer_over_limit": (program("""
    var cap: i64 = 1
    while cap < 281474976710656 {
        cap = cap * 2
    }
""", consumer="cap + 1"), "unbounded arithmetic in allocation size may overflow"),
    "huge_need": (program("""
    var cap: i64 = 1
    while cap < 9223372036854775807 {
        cap = cap * 2
    }
"""), "allocation size exceeds maximum allowed limit (possible overflow)"),
}


def run(compiler_path, source, *flags, cwd, error=None, expect_rc=0):
    src = Path(cwd) / "case.fsc"
    src.write_text(source)
    exe = Path(cwd) / "prog"
    cmd = [str(compiler_path), *flags, str(src), "-o", str(exe)]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, timeout=120)
    if error is None:
        assert result.returncode == expect_rc, (cmd, source, result.stdout)
    else:
        assert result.returncode == 1 and error in result.stdout, (
            cmd, source, error, result.stdout)
    return result.stdout, exe


def strict_check(compiler_path, source, cwd, error=None):
    return run(compiler_path, source, "--check", "--memory=strict",
               "--mem-strict-static", cwd=cwd, error=error)


def compile_run(compiler_path, source, cwd):
    run(compiler_path, source, "-O2", "--cpu=baseline", "--memory=fast",
        "--mem-strict-static", cwd=cwd)
    result = subprocess.run([str(Path(cwd) / "prog")], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, timeout=30)
    assert result.returncode == 0, (result.returncode, result.stdout)


def suite(compiler_path):
    with tempfile.TemporaryDirectory() as tmp:
        for name, source in SAFE.items():
            case = Path(tmp) / name
            case.mkdir()
            strict_check(compiler_path, source, case)
            if not name.startswith("limit_"):
                compile_run(compiler_path, source, case)
        for name, source in UNCHANGED.items():
            case = Path(tmp) / name
            case.mkdir()
            strict_check(compiler_path, source, case)
        for name, (source, message) in UNSAFE.items():
            case = Path(tmp) / name
            case.mkdir()
            strict_check(compiler_path, source, case, error=message)
            run(compiler_path, source, "--check", "--memory=strict",
                "--mem-strict-static", "--no-proof-elision",
                cwd=case, error=message)
    print("  ok: size growth proofs")


if __name__ == "__main__":
    suite(compiler)
