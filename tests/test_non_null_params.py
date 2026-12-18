# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Conservative CPU non-null propagation for private pointer-to-struct params."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(sys.argv.pop(1)).resolve()


class NonNullParams(unittest.TestCase):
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

    def assert_all_certified(self, source, fn):
        rows = self.nonnull_sites(source, fn)
        self.assertTrue(rows, (fn, rows))
        self.assertTrue(all(r["certificate"] and r["fact"] == "PRF_NONNULL" for r in rows), rows)

    def assert_none_certified(self, source, fn):
        rows = self.nonnull_sites(source, fn)
        self.assertTrue(rows, (fn, rows))
        self.assertTrue(all(not r["certificate"] for r in rows), rows)

    def ir_block(self, source, fn, *flags):
        p = self.compile(source, "-O0", "--dump-ir=pre", "--memory=fast", *flags)
        marker = "\nfn " + fn + " ["
        self.assertIn(marker, p.stderr)
        body = p.stderr.split(marker, 1)[1]
        if "\nfn " in body:
            body = body.split("\nfn ", 1)[0]
        return body

    def run_unchecked(self):
        p = subprocess.run([str(self.bin)], cwd=self.cwd, text=True,
                           capture_output=True, timeout=5)
        return p

    def assert_trap(self, source):
        self.compile(source, "-O0", "--memory=fast")
        p = self.run_unchecked()
        self.assertEqual(p.returncode, 134, p.stdout + p.stderr)
        self.assertIn("null pointer dereference", p.stderr)

    def assert_runs(self, source):
        self.compile(source, "-O0", "--memory=fast")
        p = self.run_unchecked()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_safe_direct_and_fixed_field_addresses(self):
        source = """struct Inner { v: i64, w: i64 }
struct Outer { a: Inner, b: i64, arr: [4]i64 }
@inline(never)
fn direct(p: *Inner) -> i64 { return p.v }

@inline(never)
fn fields(p: *Outer) -> i64 {
    p.b = p.a.v + p.arr[2]
    return p.a.w + p.b
}

@inline(never)
fn root() -> i64 {
    var i: Inner
    i.v = 3
    i.w = 4
    var o: Outer
    o.a.v = 1
    o.a.w = 2
    o.arr[2] = 5
    o.b = 0
    return direct(&i) + fields(&o)
}

fn main() -> i64 { return root() - 11 }
"""
        self.assert_all_certified(source, "direct")
        self.assert_all_certified(source, "fields")
        self.assertNotIn("null_trap", self.ir_block(source, "direct"))
        self.assertNotIn("null_trap", self.ir_block(source, "fields"))
        self.assertIn("null_trap", self.ir_block(source, "direct", "--no-proof-elision"))
        self.assertIn("null_trap", self.ir_block(source, "fields", "--no-proof-elision"))
        self.assert_runs(source)

    def test_forwarded_parameter_and_self_recursive_root(self):
        source = """struct Node { v: i64, next: *Node }
@inline(never)
fn leaf(p: *Node) -> i64 { return p.v }

@inline(never)
fn mid(p: *Node) -> i64 { return leaf(p) }

@inline(never)
fn walk(p: *Node, depth: i64) -> i64 {
    if depth <= 0 { return p.v }
    if p.next == null { return walk(p, depth - 1) }
    return p.v + walk(p, depth - 1)
}

fn main() -> i64 {
    var n: Node
    n.v = 3
    n.next = null as *Node
    var m: Node
    m.v = 5
    m.next = null as *Node
    return mid(&m) + walk(&n, 2) - 8
}
"""
        self.assert_all_certified(source, "leaf")
        self.assert_all_certified(source, "walk")
        self.assertNotIn("null_trap", self.ir_block(source, "leaf"))
        self.assertNotIn("null_trap", self.ir_block(source, "walk"))
        self.assertIn("null_trap", self.ir_block(source, "leaf", "--no-proof-elision"))
        self.assertIn("null_trap", self.ir_block(source, "walk", "--no-proof-elision"))
        self.assert_runs(source)

    def test_no_circular_assumptions_without_concrete_root(self):
        source = """struct S { v: i64 }
@inline(never)
fn self_only(p: *S) -> i64 {
    if p.v == 0 { return self_only(p) }
    return p.v
}

@inline(never)
fn mutual_a(p: *S) -> i64 {
    if p.v == 0 { return mutual_b(p) }
    return p.v
}

@inline(never)
fn mutual_b(p: *S) -> i64 {
    if p.v == 0 { return mutual_a(p) }
    return p.v
}

fn main() -> i64 { return 0 }
"""
        self.assert_none_certified(source, "self_only")
        self.assert_none_certified(source, "mutual_a")
        self.assert_none_certified(source, "mutual_b")
        self.assert_runs(source)

    def check_null_calls(self, source, expected):
        # An immediate dereference in a private leaf is now diagnosed at
        # every literal-null call, including calls in unused functions.
        p = self.compile(source, "--diagnostics=json", check=True, expect=1)
        rows = [json.loads(r) for r in p.stdout.splitlines() if r.startswith("{")]
        self.assertEqual({r["line"] for r in rows if r.get("code") == "mem_null"}, expected)
        # An opaque global still invalidates the all-callers proof. Keep
        # testing the residual trap on exactly the same paths.
        return source.replace("null as *S", "unknown") + "\nvar unknown: *S\n"

    def test_mixed_null_and_dead_caller_reject_proof(self):
        source = """struct S { v: i64 }
@inline(never)
fn readv(p: *S) -> i64 { return p.v }

@inline(never)
fn dead_bad() -> i64 { return readv(null as *S) }

fn main() -> i64 {
    var s: S
    s.v = 7
    let a = readv(&s)
    let b = readv(null as *S)
    return a + b
}
"""
        source = self.check_null_calls(source, {6, 12})
        self.assert_none_certified(source, "readv")
        self.assertIn("null_trap", self.ir_block(source, "readv"))
        self.assert_trap(source)

    def test_dead_caller_alone_still_blocks_proof(self):
        source = """struct S { v: i64 }
@inline(never)
fn readv(p: *S) -> i64 { return p.v }

@inline(never)
fn dead_bad() -> i64 { return readv(null as *S) }

@inline(never)
fn live_ok() -> i64 {
    var s: S
    s.v = 9
    return readv(&s)
}

fn main() -> i64 { return live_ok() - 9 }
"""
        source = self.check_null_calls(source, {6})
        self.assert_none_certified(source, "readv")
        self.assertIn("null_trap", self.ir_block(source, "readv"))
        self.assert_runs(source)

    def test_mutated_parameter_slot_rejected_and_traps(self):
        source = """struct S { v: i64, w: i64 }
@inline(never)
@allow(mem_null)
fn mutate(p: *S, other: *S) -> i64 {
    if other == null { p = null as *S }
    return p.v + p.w
}

@inline(never)
fn mut_caller() -> i64 {
    var s: S
    s.v = 1
    s.w = 2
    return mutate(&s, &s)
}

@inline(never)
fn mut_null() -> i64 {
    var s: S
    s.v = 1
    s.w = 2
    return mutate(&s, null as *S)
}

fn main() -> i64 {
    var which: i64 = 0
    if which != 0 { return mut_caller() }
    return mut_null()
}
"""
        self.assert_none_certified(source, "mutate")
        self.assertIn("null_trap", self.ir_block(source, "mutate"))
        self.assert_trap(source)

    def test_mutated_forwarded_caller_blocks_callee(self):
        source = """struct S { v: i64 }
@inline(never)
fn leaf(p: *S) -> i64 { return p.v }

@inline(never)
@allow(mem_null)
fn mid(p: *S, other: *S) -> i64 {
    if other == null { p = null as *S }
    return leaf(p)
}

@inline(never)
fn bad_root() -> i64 {
    var s: S
    s.v = 6
    return mid(&s, null as *S)
}

fn main() -> i64 { return bad_root() }
"""
        self.assert_none_certified(source, "leaf")
        self.assertIn("null_trap", self.ir_block(source, "leaf"))
        self.assert_trap(source)

    def test_address_taken_parameter_slot_rejected(self):
        source = """struct S { v: i64, w: i64 }
@inline(never)
fn addr_taken_param(p: *S) -> i64 {
    let q = &p
    return p.v + (*q).w
}

@inline(never)
fn root() -> i64 {
    var s: S
    s.v = 4
    s.w = 5
    return addr_taken_param(&s)
}

fn main() -> i64 { return root() - 9 }
"""
        self.assert_none_certified(source, "addr_taken_param")
        self.assertIn("null_trap", self.ir_block(source, "addr_taken_param"))
        self.assert_runs(source)

    def test_alias_and_nullable_field(self):
        source = """struct S { v: i64 }
struct Holder { child: *S }

@inline(never)
fn alias_read(p: *S) -> i64 {
    let q = p
    return q.v
}

@inline(never)
@allow(mem_null)
fn alias_trap(p: *S) -> i64 {
    var q: *S = p
    q = null as *S
    return q.v
}

@inline(never)
fn direct(p: *S) -> i64 { return p.v }

@inline(never)
fn nullable_field(p: *Holder) -> i64 {
    let c = p.child
    return c.v
}

@inline(never)
fn root() -> i64 {
    var s: S
    s.v = 2
    return alias_read(&s) + direct(&s)
}

@inline(never)
fn trap_root() -> i64 {
    var s: S
    s.v = 2
    return alias_trap(&s)
}

@inline(never)
fn field_root() -> i64 {
    var h: Holder
    h.child = null as *S
    return nullable_field(&h)
}

fn main() -> i64 {
    var which: i64 = 1
    if which == 0 { return root() - 4 }
    if which == 1 { return trap_root() }
    return field_root()
}
"""
        self.assert_none_certified(source, "alias_read")
        self.assert_all_certified(source, "direct")
        self.assertIn("null_trap", self.ir_block(source, "alias_read"))
        self.assertIn("null_trap", self.ir_block(source, "alias_trap"))
        field_rows = self.nonnull_sites(source, "nullable_field")
        self.assertEqual(len(field_rows), 2, field_rows)
        by_line = {r["line"]: r for r in field_rows}
        lines = source.splitlines()
        child_line = next(i + 1 for i, line in enumerate(lines) if "let c = p.child" in line)
        deref_line = next(i + 1 for i, line in enumerate(lines) if "return c.v" in line)
        self.assertTrue(by_line[child_line]["certificate"], by_line)
        self.assertFalse(by_line[deref_line]["certificate"], by_line)
        self.assertIn("null_trap", self.ir_block(source, "nullable_field"))
        self.assert_trap(source.replace("which: i64 = 1", "which: i64 = 2"))

    def test_address_taken_callback_rejected_and_traps(self):
        source = """struct S { v: i64 }
@inline(never)
fn cb(p: *S) -> i64 { return p.v }

fn main() -> i64 {
    var s: S
    s.v = 7
    let f: fn(*S) -> i64 = cb
    let a = f(&s)
    let b = f(null as *S)
    return a + b
}
"""
        self.assert_none_certified(source, "cb")
        self.assertIn("null_trap", self.ir_block(source, "cb"))
        self.assert_trap(source)

    def test_exported_abi_and_asm_callees_rejected(self):
        source = """struct S { v: i64 }
@export
@inline(never)
fn exported(p: *S) -> i64 { return p.v }

@abi("sysv")
@inline(never)
fn sysv(p: *S) -> i64 { return p.v }

@inline(never)
fn raw_asm(p: *S) -> i64 {
    asm { db 0x90 }
    return p.v
}

@inline(never)
fn root() -> i64 {
    var s: S
    s.v = 3
    return exported(&s) + sysv(&s) + raw_asm(&s)
}

fn main() -> i64 { return root() - 9 }
"""
        self.assert_none_certified(source, "exported")
        self.assert_none_certified(source, "sysv")
        self.assert_none_certified(source, "raw_asm")
        for fn in ("exported", "sysv", "raw_asm"):
            self.assertIn("null_trap", self.ir_block(source, fn))
        self.assert_runs(source)

    def test_shared_build_keeps_checks(self):
        source = """struct S { v: i64 }
@inline(never)
fn helper(p: *S) -> i64 { return p.v }

@inline(never)
fn root() -> i64 {
    var s: S
    s.v = 1
    return helper(&s)
}

fn main() -> i64 { return root() - 1 }
"""
        rows = self.nonnull_sites(source, "helper", "--shared")
        self.assertTrue(rows, rows)
        self.assertTrue(all(not r["certificate"] for r in rows), rows)



if __name__ == "__main__":
    unittest.main()
