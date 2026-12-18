# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Static proof tests for constant-trip additive allocation-size recurrences."""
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


def program(body, consumer="n + 8", main_sig="fn main() -> i64", extra=""):
    return HEAD + extra + main_sig + " {\n" + body + TAIL.replace("CONSUMER", consumer)


SAFE = program("""
    var n: i64 = 12
    var i: i64 = 0
    while i < 7 {
        n += 32
        i += 1
    }
""")

ZERO = program("""
    var n: i64 = 12
    var i: i64 = 10
    while i < 7 {
        n += 32
        i += 1
    }
""")

DESCENDING = program("""
    var n: i64 = 300
    var i: i64 = 7
    while i > 0 {
        n -= 32
        i -= 1
    }
""")

NEGATIVE = program("""
    var n: i64 = -100
    var i: i64 = 0
    while i <= 2 {
        n += 40
        i += 1
    }
""")

LIMIT_EXACT = program("""
    var n: i64 = 281474976710640
    var i: i64 = 0
    while i < 2 {
        n += 4
        i += 1
    }
""")

OVER_LIMIT = program("""
    var n: i64 = 281474976710640
    var i: i64 = 0
    while i < 2 {
        n += 4
        i += 1
    }
""", consumer="n + 9")

FOOTER_OVERFLOW = program("""
    var n: i64 = 9223372036854771807
    var i: i64 = 0
    while i < 4 {
        n += 1000
        i += 1
    }
""")

WRAP = program("""
    var n: i64 = 12
    var i: i64 = 0
    while i < 4 {
        n += 4611686018427387904
        i += 1
    }
""")

REASSIGN_BODY = program("""
    var n: i64 = 12
    var i: i64 = 0
    while i < 7 {
        n += 32
        n += 1
        i += 1
    }
""")

REASSIGN_PREFIX = program("""
    var n: i64 = 1
    n = 12
    var i: i64 = 0
    while i < 7 {
        n += 32
        i += 1
    }
""")

ALIAS = program("""
    var n: i64 = 12
    var i: i64 = 0
    let pn = &n
    while i < 7 {
        n += 32
        i += 1
    }
""", consumer="pn[0] + 8")

UNSUPPORTED_COND = program("""
    var n: i64 = 12
    var i: i64 = 0
    while i != 7 {
        n += 32
        i += 1
    }
""")

UNSUPPORTED_PARAM = program("""
    var n: i64 = 12
    var i: i64 = 0
    while i < argc {
        n += 32
        i += 1
    }
""", main_sig="fn main(argc: i64, argv: **u8) -> i64")

UNSUPPORTED_UNSIGNED = program("""
    var n: u64 = 12u64
    var i: i64 = 0
    while i < 7 {
        n += 32u64
        i += 1
    }
""", consumer="(n as i64) + 8")

EARLY_BREAK = program("""
    var n: i64 = 12
    var i: i64 = 0
    while i < 7 {
        if i == 3 { break }
        n += 32
        i += 1
    }
""")

NO_IND_STEP = program("""
    var n: i64 = 12
    var i: i64 = 0
    while i < 7 {
        n += 32
    }
""")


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


def compile_run(compiler_path, source, cwd, *extra):
    run(compiler_path, source, "-O2", "--cpu=baseline", "--memory=fast",
        "--mem-strict-static", *extra, cwd=cwd)
    result = subprocess.run([str(Path(cwd) / "prog")], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, timeout=30)
    assert result.returncode == 0, (result.returncode, result.stdout)


def suite(compiler_path):
    with tempfile.TemporaryDirectory() as tmp:
        for name, source in [
            ("safe", SAFE), ("zero", ZERO), ("descending", DESCENDING),
            ("negative", NEGATIVE),
        ]:
            case = Path(tmp) / name
            case.mkdir()
            strict_check(compiler_path, source, case)
            compile_run(compiler_path, source, case)
        limit_case = Path(tmp) / "limit_exact"
        limit_case.mkdir()
        strict_check(compiler_path, LIMIT_EXACT, limit_case)

        for name, source, message in [
            ("wrap", WRAP, "compile-time integer overflow in allocation size"),
            ("footer_overflow", FOOTER_OVERFLOW, "compile-time integer overflow in allocation size"),
            ("over_limit", OVER_LIMIT, "allocation size exceeds maximum allowed limit"),
            ("reassign_body", REASSIGN_BODY, "unbounded arithmetic in allocation size may overflow"),
            ("reassign_prefix", REASSIGN_PREFIX, "unbounded arithmetic in allocation size may overflow"),
            ("alias", ALIAS, "unbounded arithmetic in allocation size may overflow"),
            ("unsupported_cond", UNSUPPORTED_COND, "unbounded arithmetic in allocation size may overflow"),
            ("unsupported_param", UNSUPPORTED_PARAM, "unbounded arithmetic in allocation size may overflow"),
            ("unsupported_unsigned", UNSUPPORTED_UNSIGNED, "unbounded arithmetic in allocation size may overflow"),
            ("early_break", EARLY_BREAK, "unbounded arithmetic in allocation size may overflow"),
            ("no_ind_step", NO_IND_STEP, "unbounded arithmetic in allocation size may overflow"),
        ]:
            case = Path(tmp) / name
            case.mkdir()
            strict_check(compiler_path, source, case, error=message)

        default_case = Path(tmp) / "elision_on"
        default_case.mkdir()
        out_on, _ = run(compiler_path, SAFE, "-O2", "--cpu=baseline", "--memory=fast",
                        "--mem-strict-static", "--dump-ir=post", cwd=default_case)
        assert "imm=244" in out_on, out_on
        result = subprocess.run([str(default_case / "prog")], stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, timeout=30)
        assert result.returncode == 0, (result.returncode, result.stdout)

        no_elide_case = Path(tmp) / "elision_off"
        no_elide_case.mkdir()
        out_off, _ = run(compiler_path, SAFE, "-O2", "--cpu=baseline", "--memory=fast",
                         "--mem-strict-static", "--no-proof-elision", "--dump-ir=post",
                         cwd=no_elide_case)
        assert "imm=244" not in out_off, out_off
        result = subprocess.run([str(no_elide_case / "prog")], stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, timeout=30)
        assert result.returncode == 0, (result.returncode, result.stdout)
        strict_check(compiler_path, WRAP, no_elide_case,
                     error="compile-time integer overflow in allocation size")
        run(compiler_path, WRAP, "--check", "--memory=strict", "--mem-strict-static",
            "--no-proof-elision", cwd=no_elide_case,
            error="compile-time integer overflow in allocation size")
    print("  ok: size recurrence proofs")


if __name__ == "__main__":
    suite(compiler)
