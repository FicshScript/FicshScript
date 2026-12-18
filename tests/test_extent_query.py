# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Concrete byte extents at direct calls, including record fields and slices."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CC = Path(sys.argv.pop(1)).resolve()
ROOT = Path(__file__).resolve().parents[1]

CURSOR = """struct Cursor { head: *u8, end: *u8 }
@inline(never)
fn peek(p: *Cursor) -> u8 {
    return p.head[0]
}
fn main() -> i64 {
    var data: [4]u8 = [1,2,3,4]
    let tail = &data[0] + 4
    var c = Cursor { head: tail, end: tail }
    return peek(&c) as i64
}
"""
ARRAY = """@inline(never)
fn peek(p: *const u8, i: i64) -> u8 {
    return p[i]
}
fn main() -> i64 {
    let bytes: [4]u8 = [3,4,5,6]
    return peek(&bytes[0], 4) as i64
}
"""
HEAP = """import std.mem
@inline(never)
fn peek(p: *u8, i: i64) -> i64 {
    return p[i] as i64
}
fn main() -> i64 {
    let p = heap_alloc_zeroed(21)
    if p == null { return 2 }
    defer heap_free(p)
    return peek(p, 21)
}
"""
SLICE = """@inline(never)
fn peek(s: []u8, i: i64) -> i64 {
    if i < 0 || i > s.len { return 0 }
    return s[i] as i64
}
fn main() -> i64 {
    var data: [8]u8
    return peek(data[..], 8)
}
"""


CLEAR = """struct Parser { cur: *u8, end: *u8 }

fn advance(p: *Parser) {
    if p.cur == p.end {
        p.cur = null as *u8
        return
    }
    p.cur = p.cur + 1
}

fn main() -> i64 {
    var buf: [4]u8 = [1, 2, 3, 4]
    var parser = Parser { cur: &buf[0], end: &buf[0] }
    advance(&parser)
    return parser.cur[0] as i64
}
"""
ALIAS = """struct Holder { p: *i64 }

fn main() -> i64 {
    var x: i64 = 3
    var h = Holder { p: &x }
    let alias = &h
    if x > 0 {
        alias.p = null as *i64
    }
    return h.p[0] as i64
}
"""


class ExtentQuery(unittest.TestCase):
    def check(self, source, line=None, *flags, code="mem_oob"):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, 'case.fsc').write_text(source)
            r = subprocess.run([CC, '-I', ROOT, '--diagnostics=json', '--check', *flags,
                                'case.fsc'], cwd=tmp, text=True, capture_output=True, timeout=10)
        rows = [json.loads(s) for s in r.stdout.splitlines() if s.startswith('{')]
        errors = [d for d in rows if d.get('code') == code]
        if line is None:
            self.assertEqual(r.returncode, 0, (source, r.stdout, r.stderr))
            self.assertFalse(errors)
        else:
            self.assertEqual(r.returncode, 1, (source, r.stdout, r.stderr))
            self.assertTrue(any(line in (d.get('line'), d.get('relatedLine')) for d in errors), rows)

    def test_null_after_update(self):
        for src in (CLEAR, ALIAS):
            with self.subTest(src=src):
                line = next(i for i, row in enumerate(src.splitlines(), 1) if row.strip().startswith("return ") and "[0]" in row)
                self.check(src, line, code="mem_null")
        for src in [ALIAS.replace("x > 0", "x < 0"),
                    ALIAS.replace("    return h", "    h.p = &x\n    return h"),
                    ALIAS.replace("    return h", "    if h.p == null { return 0 }\n    return h"),
                    ALIAS.replace("x > 0", "x != 3"),
                    CLEAR.replace("end: &buf[0]", "end: &buf[0] + 4"),
                    CLEAR.replace("    return parser", "    parser.cur = &buf[0]\n    return parser"),
                    CLEAR.replace("    return parser", "    if parser.cur == null { return 0 }\n    return parser")]:
            with self.subTest(src=src):
                self.check(src, code="mem_null")

    def test_definite_overrun(self):
        for source, line in [(ARRAY, 3), (HEAP, 4), (CURSOR, 4), (SLICE, 4)]:
            for flag in ('-O0', '-O2', '--mem-strict-static'):
                with self.subTest(source=source, flag=flag):
                    self.check(source, line, flag)

    def test_valid_paths(self):
        for source in [
            ARRAY.replace('], 4)', '], 3)'),
            HEAP.replace('p, 21)', 'p, 20)'),
            CURSOR.replace('head: tail', 'head: &data[0]'),
            CURSOR.replace('    return p.head', '    if p.head == p.end { return 0 }\n    return p.head'),
            CURSOR.replace('    return peek', '    c.head = &data[0]\n    return peek'),
            CURSOR.replace('    return peek', '    reset(&c, &data[0])\n    return peek')
                  + 'fn reset(c:*Cursor, data:*u8) { c.head = data }\n',
            CURSOR.replace('p.head[0]', '(p.head - 1)[0]'),
            SLICE.replace('i > s.len', 'i >= s.len'),
            SLICE.replace('], 8)', '], 7)'),
            SLICE.replace('], 8)', '], 9)'),
            SLICE.replace('], 8)', '], -1)'),
        ]:
            with self.subTest(source=source):
                self.check(source)

    def test_guards_and_multiple_callers(self):
        self.check(ARRAY.replace('    return p[i]', '    if i >= 4 { return 0 }\n    return p[i]'))
        self.check(ARRAY.replace('    return peek', '    let valid = peek(&bytes[0], 3)\n    return peek'), 3)
        self.check(ARRAY.replace('    return p[i]', '    if i == 4 { return 1 }\n    return p[i]'))

    def test_unknown_and_nonlocal(self):
        for source in [
            ARRAY.replace('fn main()', 'fn main(argc:i64, argv:**u8)').replace('], 4)', '], argc)'),
            ARRAY.replace('fn peek', '@export fn peek').replace('], 4)', '], 2)'),
            HEAP.replace('21)', '32)').replace('peek(p, 32)', 'peek(p, 21)'),
            CURSOR.replace('head: tail', 'head: &data[0]').replace('end: tail', 'end: &data[0]'),
        ]:
            with self.subTest(source=source):
                self.check(source)


if __name__ == '__main__':
    unittest.main()
