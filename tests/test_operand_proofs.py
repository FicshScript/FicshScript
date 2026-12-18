# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Distinguish the stored data pointer and each operand of a byte copy."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CC = Path(sys.argv.pop(1)).resolve()
ROOT = Path(__file__).resolve().parents[1]
SRC = """import std.mem
fn main() -> i64 {
    let a = heap_alloc_zeroed(32)
    let b = heap_alloc(32)
    if a == null || b == null {
        if a != null { heap_free(a) }
        if b != null { heap_free(b) }
        return 1
    }
    defer heap_free(a)
    defer heap_free(b)
    let sa = a[0..32]
    let sb = b[0..32]
    mem_copy_bytes(b, a as *const u8, 32)
    return sb.len - sa.len
}
"""


class Operands(unittest.TestCase):
    def compile(self, src, *flags, function='main'):
        with tempfile.TemporaryDirectory() as wd:
            app = Path(wd, 'app')
            Path(wd, 'app.fsc').write_text(src)
            bins = []
            for extra in ([], ['--mem-report=sites']):
                cmd = [CC, '-O2', '--memory=fast', '--diagnostics=json', '-I', ROOT,
                       *flags, *extra, 'app.fsc', '-o', app]
                r = subprocess.run(cmd, cwd=wd, capture_output=True, text=True, timeout=20)
                self.assertEqual(r.returncode, 0, (r.stdout[:500],r.stderr))
                bins.append(app.read_bytes())
            self.assertEqual(*bins)
            return [row for row in map(json.loads,r.stdout.splitlines())
                    if row.get('fn') == function and row.get('kind') == 'operand_proof']

    def test_guarded(self):
        rows = self.compile(SRC)
        self.assertEqual([(r['line'],r['role']) for r in rows],
                         [(12,'raw_slice'),(13,'raw_slice'),(14,'destination'),(14,'source')])
        self.assertTrue(all(r['fact'] == 'PRF_NONNULL' for r in rows))
        self.assertEqual(len(set(r['site'] for r in rows)),4)
        self.assertFalse(self.compile(SRC, '--no-mem-audit'))

    def test_each_operand(self):
        for args, expected in [('b + 1, a as *const u8, 31', ['source']),
                               ('b, (a + 1) as *const u8, 31', ['destination'])]:
            rows = self.compile(SRC.replace('b, a as *const u8, 32',args))
            self.assertEqual([r['role'] for r in rows if r['line']==14],expected)

    def test_no_credit_for_descriptor_address(self):
        rows = self.compile(SRC.replace('b[0..32]', 'b[1..32]').replace('sb.len - sa.len','sa.len - sb.len'))
        self.assertFalse(any(r['line']==13 for r in rows))

    def test_unconfirmed_inputs(self):
        src = '''import std.mem
fn work(a:*u8,b:*u8) {
    let view = a[0..32]
    mem_copy_bytes(b, a as *const u8, 32)
}
fn main() -> i64 { return 0 }
'''
        self.assertFalse(self.compile(src, function='work'))


if __name__ == '__main__':
    unittest.main()
