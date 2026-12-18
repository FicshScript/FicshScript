# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Path-sensitive diagnostics and byte initialization on short helpers."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CC = Path(sys.argv.pop(1)).resolve()
ROOT = Path(__file__).resolve().parents[1]

WALK = """struct Node { value: i64, next: *Node }
fn main() -> i64 {
    var first: Node
    var cursor = &first
    for i in 0..2 {
        if cursor.value > 0 { return 1 }
        cursor = cursor.next
    }
    return 0
}
"""
LOCK = """import std.sync
fn finish(active: bool) {
    var m: Mutex
    if active { mutex_lock(&m) }
    mutex_unlock(&m)
}
fn main() -> i64 { finish(false); return 0 }
"""
WRITE = """import std.mem
struct Reply { code:i64, count:i64 }
@inline(never) fn fill(r:*Reply, ready:bool) {
    r.code = 1
    if ready { r.count = 7 }
}
fn main() -> i64 {
    let p = heap_alloc(sizeof(Reply)) as *Reply
    if p == null { return 2 }
    defer heap_free(p as *u8)
    fill(p, true)
    return p.count
}
"""


class Paths(unittest.TestCase):
    def check(self, src, code=None, line=None, flags=()):
        with tempfile.TemporaryDirectory() as wd:
            Path(wd, 'case.fsc').write_text(src)
            proc = subprocess.run([CC, '-I', ROOT, '--diagnostics=json', '--check', *flags, 'case.fsc'],
                                  cwd=wd, capture_output=True, text=True, timeout=20)
            rows = [d for d in map(json.loads, proc.stdout.splitlines()) if 'code' in d]
            if code is None:
                self.assertEqual((proc.returncode, rows), (0, []), (src, proc.stderr, rows))
            else:
                self.assertTrue(any(r['code'] == code and r['line'] == line for r in rows),
                                (src, proc.stderr, rows))

    def test_zero_link(self):
        for src in (WALK, WALK.replace('0..2', '5..9'), WALK.replace('> 0', '!= 0')):
            self.check(src, 'mem_null', 6)

    def test_zero_link_veto(self):
        for src in [WALK.replace('0..2', '0..1'), WALK.replace('0..2', '0..0'),
                    WALK.replace('> 0', '>= 0'),
                    WALK.replace('    var cursor', '    first.next = &first\n    var cursor'),
                    WALK.replace('        if cursor', '        if cursor == null { break }\n        if cursor'),
                    WALK.replace('        cursor = cursor.next', '        cursor = &first'),
                    WALK.replace('    var cursor', '    first.value = 1\n    var cursor')]:
            with self.subTest(src=src):
                self.check(src)

    def test_conditional_lock(self):
        good = LOCK.replace('    mutex_unlock(&m)', '    if active { mutex_unlock(&m) }')
        for flags in ((), ('--mem-strict-static',)):
            with self.subTest(flags=flags):
                self.check(LOCK, 'mem_lock', 5, flags)
                self.check(good, flags=flags)
                self.check(LOCK.replace('finish(false)', 'finish(true)'), flags=flags)
                self.check(good.replace('finish(false)', 'finish(true)'), flags=flags)

    def test_mixed_lock_callers(self):
        both = LOCK.replace('finish(false)', 'finish(true); finish(false)')
        self.check(both)
        self.check(both.replace('finish(true); finish(false)', 'finish(false); finish(true)'))

    def test_initialized(self):
        for src in (WRITE, WRITE.replace('r.count = 7', 'r.count = -1'),
                    WRITE.replace('r.code = 1', 'r.code = 3')):
            with self.subTest(src=src):
                self.check(src)
                self.check(src, flags=('--mem-strict-static',))

    def test_unproved_initialization(self):
        for src in (WRITE.replace('fill(p, true)', 'fill(p, false)'),
                    WRITE.replace('r.count = 7', 'r.code = 7'),
                    WRITE.replace('if ready { r.count = 7 }', 'if ready { return }; r.count = 7')):
            with self.subTest(src=src):
                self.check(src, 'mem_uninit', 12)


if __name__ == '__main__':
    unittest.main()
