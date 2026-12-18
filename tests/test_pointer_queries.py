# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Call-site diagnoses must follow a known path to the actual effect."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CC = Path(sys.argv.pop(1)).resolve()


class PointerQueries(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)

    def check(self, source, code=None, lines=(), flags=()):
        (self.cwd / "case.fsc").write_text(source)
        result = subprocess.run([CC, "--check", "--diagnostics=json", *flags, "case.fsc"],
                                cwd=self.cwd, capture_output=True, text=True, timeout=10)
        expected = 1 if code else 0
        self.assertEqual(result.returncode, expected, (source, result.stdout, result.stderr))
        reports = [json.loads(s) for s in result.stdout.splitlines() if s.startswith("{")]
        if code:
            self.assertTrue(any(d.get("code") == code and d["line"] in lines for d in reports), reports)
        else:
            self.assertFalse(reports, reports)

    def test_publishing_stack_address(self):
        src = """var current: *i64
var shared: i64
fn remember(p: *i64) { current = p }
fn main() -> i64 {
    var local: i64 = 0
    remember(&local)
    return 0
}
"""
        self.check(src, "mem_escape", [6])
        self.check(src.replace("remember(&local)", "remember(&shared)"))
        self.check(src, flags=["--no-mem-audit"])

    def test_field_reload_after_clear(self):
        src = """struct Box { data: *i64 }
fn clear(box: *Box) { box.data = null }
fn main() -> i64 {
    var value: i64 = 11
    var box = Box { data: &value }
    let saved = box.data
    if saved == null { return 1 }
    clear(&box)
    return box.data[0]
}
"""
        self.check(src, "mem_null", [9])
        self.check(src.replace("return box.data[0]", "return saved[0]"))
        self.check(src, flags=["--no-mem-audit"])

    def test_null_return_on_known_branch(self):
        src = """@inline(never) fn lookup(key: i64, p: *i64) -> *i64 {
    if key == 0 { return null }
    return p
}
fn main() -> i64 {
    var value: i64 = 9
    let ptr = lookup(0, &value)
    return *ptr
}
"""
        self.check(src, "mem_null", [8])
        self.check(src.replace("return *ptr", "if ptr == null { return 1 }; return *ptr"))
        self.check(src, flags=["--no-mem-audit"])

    def test_null_argument_forwarded_by_selector(self):
        src = """fn select_ptr(ok: bool, p: *u8) -> *u8 {
    if ok { return p }
    return null as *u8
}
fn main() -> i64 {
    let arg = null as *u8
    let ptr = select_ptr(true, arg)
    ptr[0] = 42
    return 0
}
"""
        self.check(src, "mem_null", [8])
        self.check(src.replace("let arg = null as *u8", "var byte: u8 = 0; let arg = &byte")
                   .replace("ptr[0] = 42", "if ptr == null { return 1 }; ptr[0] = 42"))

    def test_null_argument_at_read(self):
        src = """fn read_byte(p: *const u8, limit: *const u8) -> u8 {
    if p == limit { return 0 }
    return p[0]
}
fn main() -> i64 {
    var data: [2]u8 = [7, 8]
    let x = read_byte(null as *const u8, &data[0])
    return x as i64
}
"""
        self.check(src, "mem_null", [3, 7])
        self.check(src.replace("null as *const u8, &data[0]", "&data[0], &data[1]"))

    def test_unknown_conditions_and_reassignment(self):
        prefix = """fn choose(flag:bool, p:*i64) -> *i64 {
    if flag { return p }
    return null
}
fn main(argc:i64, argv:**u8) -> i64 {
    var n:i64 = 0
"""
        self.check(prefix + "    return *choose(argc > 1, &n)\n}")
        self.check(prefix + "    var p = choose(false, &n)\n    p = &n\n    return *p\n}")
        self.check(prefix + "    let p = choose(false, &n)\n    if p == null { return 0 }\n    return *p\n}")
        self.check(prefix + "    return *choose(true, &n)\n}")
        self.check(prefix + "    return *choose(false, &n)\n}", "mem_null", [7])

    def test_distinct_field_and_escaped_storage(self):
        reset = """struct A { p:*i64 }
fn clear(a:*A) { a.p = null }
fn main() -> i64 {
    var x:i64 = 0
    var a = A { p: &x }
    var b = A { p: &x }
    clear(&a)
    return *b.p
}"""
        self.check(reset)
        self.check(reset.replace("return *b.p", "a.p = &x; return *a.p"))
        self.check("""var root:*i64
fn keep(p:*i64, yes:bool) { if yes { root = p } }
fn main() -> i64 { var x:i64 = 0; keep(&x, false); return 0 }""")
        self.check("""var root:*i64
fn temporary(p:*i64) { root = p; root = null }
fn main() -> i64 { var n:i64 = 1; temporary(&n); return 0 }""")
        self.check("""fn set(out:**i64, x:*i64) { out[0] = x }
fn main() -> i64 { var a:i64 = 0; var p:*i64; set(&p,&a); return *p }""")

if __name__ == "__main__":
    unittest.main()
