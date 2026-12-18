# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Static proof tests for bounded struct-field allocation-size recurrences."""
from pathlib import Path
import subprocess
import sys
import tempfile

compiler = Path(sys.argv[1] if len(sys.argv) > 1 else "build/ficshc").resolve()

# The accumulator and induction variable are both record fields.
FIELD_BAD = """import std.mem

struct SizeAcc { total: i64, step: i64 }

fn main() -> i64 {
    var acc = SizeAcc { total: 12, step: 0 }
    while acc.step < 3 {
        acc.total += 4611686018427387904
        acc.step += 1
    }
    let p = heap_alloc(acc.total)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
"""

FIELD_GOOD = """import std.mem

struct SizeAcc { total: i64, step: i64 }

fn main() -> i64 {
    var acc = SizeAcc { total: 12, step: 0 }
    while acc.step < 3 {
        acc.total += 32
        acc.step += 1
    }
    let p = heap_alloc(acc.total)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
"""

# Accumulator at a non-zero byte offset inside the local struct.
OFFSET_GOOD = """import std.mem

struct PadAcc { pad: i64, total: i64, step: i64 }

fn main() -> i64 {
    var acc = PadAcc { pad: 7, total: 12, step: 0 }
    while acc.step < 3 {
        acc.total += 32
        acc.step += 1
    }
    let p = heap_alloc(acc.total)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
"""

# Struct field accumulator with a scalar induction slot.
MIXED_GOOD = """import std.mem

struct SizeAcc { total: i64, step: i64 }

fn main() -> i64 {
    var acc = SizeAcc { total: 12, step: 0 }
    var i: i64 = 0
    while i < 3 {
        acc.total += 32
        i += 1
    }
    let p = heap_alloc(acc.total)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
"""

FOOTER_GOOD = """import std.mem

struct SizeAcc { total: i64, step: i64 }

fn main() -> i64 {
    var acc = SizeAcc { total: 12, step: 0 }
    while acc.step < 3 {
        acc.total += 32
        acc.step += 1
    }
    let p = heap_alloc(acc.total + 8)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
"""

FOOTER_BAD = """import std.mem

struct SizeAcc { total: i64, step: i64 }

fn main() -> i64 {
    var acc = SizeAcc { total: 9223372036854775800, step: 0 }
    while acc.step < 2 {
        acc.total += 3
        acc.step += 1
    }
    let p = heap_alloc(acc.total + 8)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
"""

DESC_GOOD = """import std.mem

struct SizeAcc { total: i64, step: i64 }

fn main() -> i64 {
    var acc = SizeAcc { total: 300, step: 7 }
    while acc.step > 0 {
        acc.total -= 32
        acc.step -= 1
    }
    let p = heap_alloc(acc.total)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
"""

NEG_GOOD = """import std.mem

struct SizeAcc { total: i64, step: i64 }

fn main() -> i64 {
    var acc = SizeAcc { total: -100, step: 0 }
    while acc.step <= 2 {
        acc.total += 40
        acc.step += 1
    }
    let p = heap_alloc(acc.total + 8)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
"""

MUTATE_BODY = """import std.mem

struct SizeAcc { total: i64, step: i64 }

fn main() -> i64 {
    var acc = SizeAcc { total: 12, step: 0 }
    while acc.step < 3 {
        acc.total += 32
        acc.total += 1
        acc.step += 1
    }
    let p = heap_alloc(acc.total)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
"""

REASSIGN_PREFIX = """import std.mem

struct SizeAcc { total: i64, step: i64 }

fn main() -> i64 {
    var acc = SizeAcc { total: 12, step: 0 }
    acc.total = 5
    while acc.step < 3 {
        acc.total += 32
        acc.step += 1
    }
    let p = heap_alloc(acc.total)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
"""

MUTATE_BEFORE_ALLOC = """import std.mem

struct SizeAcc { total: i64, step: i64 }

fn main() -> i64 {
    var acc = SizeAcc { total: 12, step: 0 }
    while acc.step < 3 {
        acc.total += 32
        acc.step += 1
    }
    acc.total += 1
    let p = heap_alloc(acc.total)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
"""

MUTATE_AFTER_ALLOC = """import std.mem

struct SizeAcc { total: i64, step: i64 }

fn main() -> i64 {
    var acc = SizeAcc { total: 12, step: 0 }
    while acc.step < 3 {
        acc.total += 32
        acc.step += 1
    }
    let p = heap_alloc(acc.total)
    if p == null { return 1 }
    acc.total += 1
    heap_free(p)
    return 0
}
"""

ALIAS_FIELD = """import std.mem

struct SizeAcc { total: i64, step: i64 }

fn main() -> i64 {
    var acc = SizeAcc { total: 12, step: 0 }
    let pa = &acc.total
    while acc.step < 3 {
        pa[0] = pa[0] + 32
        acc.step += 1
    }
    let p = heap_alloc(acc.total)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
"""

ALIAS_STRUCT = """import std.mem

struct SizeAcc { total: i64, step: i64 }

fn main() -> i64 {
    var acc = SizeAcc { total: 12, step: 0 }
    let pa = &acc
    while acc.step < 3 {
        acc.total += 32
        acc.step += 1
    }
    let p = heap_alloc(pa.total)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
"""

PARTIAL_WRITE = """import std.mem

struct SizeAcc { total: i64, step: i64 }

fn main() -> i64 {
    var acc = SizeAcc { total: 12, step: 0 }
    while acc.step < 3 {
        acc.total += 32
        acc.step += 1
    }
    let pb = &acc.total as *u32
    pb[0] = 5
    let p = heap_alloc(acc.total)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
"""

ESCAPE_CALL = """import std.mem

struct SizeAcc { total: i64, step: i64 }

@inline(never)
fn touch(p: *SizeAcc) {
    p.total += 0
}

fn main() -> i64 {
    var acc = SizeAcc { total: 12, step: 0 }
    touch(&acc)
    while acc.step < 3 {
        acc.total += 32
        acc.step += 1
    }
    let p = heap_alloc(acc.total)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
"""

FUTURE_GUARD = """import std.mem

struct SizeAcc { total: i64, step: i64 }

fn main() -> i64 {
    var acc = SizeAcc { total: 12, step: 0 }
    while acc.step < 3 {
        acc.total += 4611686018427387904
        acc.step += 1
    }
    if acc.total < 0 { return 1 }
    let p = heap_alloc(acc.total)
    if p == null { return 1 }
    heap_free(p)
    return 0
}
"""


def run(source, cwd, error=None, expect_rc=0):
    src = Path(cwd) / "case.fsc"
    src.write_text(source)
    exe = Path(cwd) / "prog"
    cmd = [str(compiler), "--check", "--memory=strict",
           "--mem-strict-static", str(src), "-o", str(exe)]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, timeout=120)
    if error is None:
        assert result.returncode == expect_rc, (cmd, source, result.stdout)
    else:
        assert result.returncode == 1 and error in result.stdout, (
            cmd, source, error, result.stdout)
    return result.stdout


def suite(compiler_path):
    with tempfile.TemporaryDirectory() as tmp:
        for name, source in [
            ("field_good", FIELD_GOOD), ("offset_good", OFFSET_GOOD),
            ("mixed_good", MIXED_GOOD), ("footer_good", FOOTER_GOOD),
            ("desc_good", DESC_GOOD), ("neg_good", NEG_GOOD),
        ]:
            case = Path(tmp) / name
            case.mkdir()
            out = run(source, case)
            assert "mem-audit" not in out, (name, out)

        for name, source, message in [
            ("field_bad", FIELD_BAD, "compile-time integer overflow in allocation size"),
            ("footer_bad", FOOTER_BAD, "compile-time integer overflow in allocation size"),
            ("mutate_body", MUTATE_BODY, "unbounded arithmetic in allocation size may overflow"),
            ("reassign_prefix", REASSIGN_PREFIX, "unbounded arithmetic in allocation size may overflow"),
            ("mutate_before_alloc", MUTATE_BEFORE_ALLOC, "unbounded arithmetic in allocation size may overflow"),
            ("mutate_after_alloc", MUTATE_AFTER_ALLOC, "unbounded arithmetic in allocation size may overflow"),
            ("alias_field", ALIAS_FIELD, "unbounded arithmetic in allocation size may overflow"),
            ("alias_struct", ALIAS_STRUCT, "unbounded arithmetic in allocation size may overflow"),
            ("partial_write", PARTIAL_WRITE, "unbounded arithmetic in allocation size may overflow"),
            ("escape_call", ESCAPE_CALL, "unbounded arithmetic in allocation size may overflow"),
            ("future_guard", FUTURE_GUARD, "unbounded arithmetic in allocation size may overflow"),
        ]:
            case = Path(tmp) / name
            case.mkdir()
            run(source, case, error=message)

        # Default tier and no-proof-elision retain the diagnostic.
        case = Path(tmp) / "default_bad"
        case.mkdir()
        src = case / "case.fsc"
        src.write_text(FIELD_BAD)
        cmd = [str(compiler), "--check", str(src)]
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, timeout=120)
        assert result.returncode == 1 and \
            "compile-time integer overflow in allocation size" in result.stdout, result.stdout
        cmd = [str(compiler), "--check", "--memory=strict", "--mem-strict-static",
               "--no-proof-elision", str(src)]
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, timeout=120)
        assert result.returncode == 1 and \
            "compile-time integer overflow in allocation size" in result.stdout, result.stdout
    print("  ok: field recurrence proofs")


if __name__ == "__main__":
    suite(compiler)
