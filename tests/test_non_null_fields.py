# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Conservative non-null proofs for pointer fields in private local structs."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(sys.argv.pop(1)).resolve()


class NonNullFields(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)
        self.bin = self.cwd / "app"

    def write(self, source, name="app.fsc"):
        path = self.cwd / name
        path.write_text(source)
        return path

    def compile(self, source, *flags, check=False, expect=0):
        self.write(source)
        args = [str(COMPILER), *flags, "-I", str(ROOT)]
        if check:
            args.append("--check")
        args += ["app.fsc", "-o", str(self.bin)]
        p = subprocess.run(args, cwd=self.cwd, text=True, capture_output=True, timeout=30)
        self.assertEqual(p.returncode, expect, p.stdout + p.stderr)
        return p

    def sites(self, source, *flags):
        p = self.compile(source, "--mem-report=sites", "--diagnostics=json", *flags, check=True)
        return [json.loads(line) for line in p.stdout.splitlines() if line.startswith("{")
                and json.loads(line).get("kind") == "proof_site"]

    def nonnull_sites(self, source, fn, *flags):
        return [r for r in self.sites(source, *flags)
                if r["fn"] == fn and r["property"] == "nonnull"]

    def assert_all_certified(self, source, fn, *flags):
        rows = self.nonnull_sites(source, fn, *flags)
        self.assertTrue(rows, (fn, rows))
        self.assertTrue(all(r["certificate"] and r["fact"] == "PRF_NONNULL" for r in rows), rows)

    def line_number(self, source, fn, needle):
        lines = source.splitlines()
        start = next(i for i, line in enumerate(lines) if ("fn " + fn + "(") in line)
        for i in range(start, len(lines)):
            if i > start and (lines[i].startswith("fn ") or lines[i].startswith("extern ")):
                break
            if needle in lines[i]:
                return i + 1
        self.fail((fn, needle))

    def assert_line_not_certified(self, source, fn, needle, *flags):
        line = self.line_number(source, fn, needle)
        rows = [r for r in self.nonnull_sites(source, fn, *flags) if r["line"] == line]
        self.assertTrue(rows, (fn, line, needle))
        self.assertTrue(all(not r["certificate"] for r in rows), (fn, line, needle, rows))

    def ir_block(self, source, fn, *flags):
        p = self.compile(source, "-O0", "--dump-ir=pre", "--memory=fast", *flags)
        marker = "\nfn " + fn + " ["
        self.assertIn(marker, p.stderr)
        body = p.stderr.split(marker, 1)[1]
        if "\nfn " in body:
            body = body.split("\nfn ", 1)[0]
        return body

    def assert_runs(self, source):
        self.compile(source, "-O0", "--memory=fast")
        p = subprocess.run([str(self.bin)], cwd=self.cwd, text=True,
                           capture_output=True, timeout=5)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_loaded_field_value_direct_and_let(self):
        source = """struct S { v: i64 }
struct Holder { child: *S, x: i64 }

@inline(never)
fn peek(h: *Holder) -> i64 {
    let c = h.child
    return c.v + h.x
}

@inline(never)
fn direct(h: *Holder) -> i64 {
    return h.child.v + h.x
}

@inline(never)
fn root() -> i64 {
    var s: S
    s.v = 7
    var h: Holder
    h.child = &s
    h.x = 3
    return peek(&h) + direct(&h)
}

fn main() -> i64 { return root() - 20 }
"""
        self.assert_all_certified(source, "peek")
        self.assert_all_certified(source, "direct")
        self.assertNotIn("null_trap", self.ir_block(source, "peek"))
        self.assertNotIn("null_trap", self.ir_block(source, "direct"))
        self.assertIn("null_trap", self.ir_block(source, "peek", "--no-proof-elision"))
        self.assertIn("null_trap", self.ir_block(source, "direct", "--no-proof-elision"))
        self.assert_runs(source)

    def test_disjoint_stores_multiple_calls_and_stable_loop(self):
        source = """struct S { v: i64 }
struct Holder { x: i64, child: *S, y: i64 }

@inline(never)
fn use_disjoint(h: *Holder) -> i64 {
    h.x = 4
    let c = h.child
    h.y = 5
    return c.v + h.x + h.y
}

@inline(never)
fn wrap(h: *Holder) -> i64 {
    return use_disjoint(h)
}

@inline(never)
fn touch(h: *Holder) {
    h.x = 7
}

@inline(never)
fn root_a() -> i64 {
    var s: S
    s.v = 1
    var h: Holder
    h.child = &s
    h.x = 2
    h.y = 3
    let a = wrap(&h)
    h.x = 8
    touch(&h)
    h.y = 9
    let b = wrap(&h)
    return a + b
}

@inline(never)
fn root_b() -> i64 {
    var s: S
    s.v = 2
    var h: Holder
    h.child = &s
    h.x = 1
    h.y = 1
    var i: i64 = 0
    var acc: i64 = 0
    while i < 2 {
        h.x = i
        acc += use_disjoint(&h)
        i += 1
    }
    return acc
}

fn main() -> i64 { return root_a() + root_b() - 42 }
"""
        self.assert_all_certified(source, "use_disjoint")
        self.assertNotIn("null_trap", self.ir_block(source, "use_disjoint"))
        self.assert_runs(source)

    def test_field_identity_and_sibling_calls(self):
        source = """struct Child { n:i64 }
struct Holder { pad:i64, child:*Child }
@inline(never) fn read(h:*Holder) -> i64 {
    let ptr = h.child
    return ptr.n
}
fn update(h:*Holder) -> i64 {
    h.pad = 7
    return 0
}
fn main(argc:i64, argv:**u8) -> i64 {
    var c:Child
    c.n = 0
    var x:Holder
    x.child = &c
    update(&x)
    return read(&x)
}"""
        self.assert_all_certified(source, "read")
        self.assert_runs(source)
        for change in [
            source.replace("h.pad = 7", "h.child = null"),
            source.replace("h.pad = 7", "h.child = null").replace(
                "update(&x)", "let before = read(&x); update(&x)"),
            source.replace("x.child = &c", "if argc == 1 { x.child = &c }"),
            source.replace("let ptr = h.child", "var ptr = h.child; ptr = other") + "\nvar other:*Child\n",
            source.replace("h.pad = 7", "let q = &h.child as *u32; q[0] = 0"),
        ]:
            with self.subTest(case=change):
                self.assert_line_not_certified(change, "read", "return ptr.n")

    def test_null_caller_rejects(self):
        source = """struct S { v: i64 }
struct Holder { child: *S, x: i64 }

@inline(never)
fn peek(h: *Holder) -> i64 {
    let c = h.child
    return c.v
}

@inline(never)
fn good_root() -> i64 {
    var s: S
    s.v = 3
    var h: Holder
    h.child = &s
    h.x = 0
    return peek(&h)
}

@inline(never)
fn dead_null_root() -> i64 {
    var s: S
    s.v = 4
    var h: Holder
    h.child = null as *S
    h.x = 0
    return peek(&h)
}

fn main() -> i64 { return good_root() - 3 }
"""
        self.assert_line_not_certified(source, "peek", "return c.v")
        self.assertIn("null_trap", self.ir_block(source, "peek"))
        self.assert_runs(source)

    def test_unsupported_aliases_reject(self):
        source = """struct S { v: i64 }
struct Holder { child: *S, x: i64 }

@inline(never)
fn peek(h: *Holder) -> i64 {
    let c = h.child
    return c.v
}

@inline(never)
fn alias_root() -> i64 {
    var s: S
    s.v = 5
    var h: Holder
    h.child = &s
    h.x = 0
    let q = &h
    q.x = 2
    return peek(&h)
}

@inline(never)
fn alias_callee(h: *Holder) -> i64 {
    let q = h
    let c = q.child
    return c.v
}

@inline(never)
fn root_callee() -> i64 {
    var s: S
    s.v = 6
    var h: Holder
    h.child = &s
    h.x = 0
    return alias_callee(&h)
}

@inline(never)
fn two_params(a: *Holder, b: *Holder) -> i64 {
    b.child = null as *S
    let c = a.child
    return c.v
}

@inline(never)
fn two_root() -> i64 {
    var s: S
    s.v = 7
    var h: Holder
    h.child = &s
    h.x = 0
    return two_params(&h, &h)
}

fn main() -> i64 { return 0 }
"""
        self.assert_line_not_certified(source, "peek", "return c.v")
        self.assert_line_not_certified(source, "alias_callee", "return c.v")
        self.assert_line_not_certified(source, "two_params", "return c.v")

    def test_overlapping_mutation_rejects(self):
        source = """struct S { v: i64 }
struct Holder { child: *S, x: i64 }

@inline(never)
fn peek(h: *Holder) -> i64 {
    let c = h.child
    return c.v
}

@inline(never)
fn clobber_callee(h: *Holder) -> i64 {
    var s: S
    s.v = 9
    h.child = &s
    let c = h.child
    return c.v
}

@inline(never)
fn copy_root() -> i64 {
    var s: S
    s.v = 1
    var h: Holder
    h.child = &s
    h.x = 0
    var s2: S
    s2.v = 2
    h.child = &s2
    return peek(&h)
}

@inline(never)
fn root_callee() -> i64 {
    var s: S
    s.v = 2
    var h: Holder
    h.child = &s
    h.x = 0
    return clobber_callee(&h)
}

fn main() -> i64 { return 0 }
"""
        self.assert_line_not_certified(source, "peek", "return c.v")
        self.assert_line_not_certified(source, "clobber_callee", "return c.v")

    def test_multiple_calls_with_later_null_reject(self):
        source = """struct S { v: i64 }
struct Holder { child: *S, x: i64 }

@inline(never)
fn peek(h: *Holder) -> i64 {
    let c = h.child
    return c.v
}

@inline(never)
fn mixed() -> i64 {
    var s: S
    s.v = 1
    var h: Holder
    h.child = &s
    h.x = 0
    let a = peek(&h)
    h.child = null as *S
    return a + peek(&h)
}

@inline(never)
fn root() -> i64 {
    var s: S
    s.v = 2
    var h: Holder
    h.child = &s
    h.x = 0
    return peek(&h)
}

fn main() -> i64 { return 0 }
"""
        self.assert_line_not_certified(source, "peek", "return c.v")

    def test_loop_mutation_rejects(self):
        source = """struct S { v: i64 }
struct Holder { child: *S, x: i64 }

@inline(never)
fn peek(h: *Holder) -> i64 {
    let c = h.child
    return c.v
}

@inline(never)
fn loop_bad() -> i64 {
    var s: S
    s.v = 1
    var h: Holder
    h.child = &s
    h.x = 0
    var i: i64 = 0
    var acc: i64 = 0
    while i < 2 {
        acc += peek(&h)
        h.child = null as *S
        i += 1
    }
    return acc
}

fn main() -> i64 { return 0 }
"""
        self.assert_line_not_certified(source, "peek", "return c.v")

    def test_call_escape_and_callback_extern_reject(self):
        source = """struct S { v: i64 }
struct Holder { child: *S, x: i64 }

@inline(never)
fn peek(h: *Holder) -> i64 {
    let c = h.child
    return c.v
}

@inline(never)
fn clobber(h: *Holder) {
    h.child = null as *S
}

@inline(never)
fn escape_root() -> i64 {
    var s: S
    s.v = 1
    var h: Holder
    h.child = &s
    h.x = 0
    clobber(&h)
    return peek(&h)
}

@inline(never)
fn callback_root() -> i64 {
    var s: S
    s.v = 2
    var h: Holder
    h.child = &s
    h.x = 0
    let f: fn(*Holder) -> i64 = peek
    let a = f(&h)
    let b = peek(&h)
    return a + b
}

extern "libc.so.6" fn ext_clobber(h: *Holder)

@inline(never)
fn extern_root() -> i64 {
    var s: S
    s.v = 3
    var h: Holder
    h.child = &s
    h.x = 0
    ext_clobber(&h)
    return peek(&h)
}

fn main() -> i64 { return 0 }
"""
        self.assert_line_not_certified(source, "peek", "return c.v")
        self.assert_line_not_certified(source, "peek", "return c.v", "--shared")

    def test_extern_callee_unknown_control(self):
        source = """struct S { v: i64 }
struct Holder { child: *S, x: i64 }

extern "libc.so.6" fn ext_unknown(h: *Holder)

@inline(never)
fn peek_ext(h: *Holder) -> i64 {
    ext_unknown(h)
    let c = h.child
    return c.v
}

@inline(never)
fn root() -> i64 {
    var s: S
    s.v = 1
    var h: Holder
    h.child = &s
    h.x = 0
    return peek_ext(&h)
}

fn main() -> i64 { return 0 }
"""
        self.assert_line_not_certified(source, "peek_ext", "return c.v")


if __name__ == "__main__":
    unittest.main()
