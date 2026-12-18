# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Demand-driven index certificates, plus independent bounds for opt-out tables."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CC = Path(sys.argv.pop(1)).resolve()
BASE = """const TABLE: [8]u8 = [0u8,1u8,2u8,3u8,4u8,5u8,6u8,7u8]
@inline(never)
fn pick(x:u8, y:u8) -> u8 {
    let a = x as u32
    let b = y as u32
    return TABLE[(((a & 3u32) << 1) | (b >> 7)) as i64]
}
fn main(argc:i64, argv:**u8) -> i64 { return pick(argc as u8, 128u8) as i64 }
"""


class IndexBits(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.wd = Path(temp.name)

    def compile(self, src, *flags, report=True):
        (self.wd/'test.fsc').write_text(src)
        cmd = [CC, '-O2', '--diagnostics=json', *flags]
        if report:
            cmd.append('--mem-report=sites')
        proc = subprocess.run([*cmd, 'test.fsc', '-o', 'app'], cwd=self.wd, text=True,
                              capture_output=True, timeout=20)
        self.assertEqual(proc.returncode, 0, (src, proc.stdout[:700], proc.stderr[:700]))
        return [r for r in map(json.loads, proc.stdout.splitlines()) if r.get('fn') == 'pick']

    def test_checked(self):
        for extra in ([], ['--no-proof-elision']):
            rows = self.compile(BASE, *extra)
            site, = [r for r in rows if r.get('property') == 'inbounds']
            self.assertTrue(site['certificate'])
            self.assertEqual(site['fact'], 'PRF_INBOUNDS')
            self.assertEqual(subprocess.run([self.wd/'app'], cwd=self.wd).returncode, 3)

    def test_opt_out(self):
        src = BASE.replace('@inline(never)', '@inline(never) @no_bounds_check')
        self.compile(src, report=False)
        plain = (self.wd/'app').read_bytes()
        rows = self.compile(src)
        self.assertEqual((self.wd/'app').read_bytes(), plain)
        self.assertTrue(any(r.get('boundary') == 'unchecked_declaration' for r in rows))
        self.assertFalse(any(r.get('operation') == 'BoundsTrap' for r in rows))
        proof, = [r for r in rows if r['kind'] == 'index_proof']
        self.assertEqual((proof['fact'], proof['limit'], proof['upper']), ('PRF_INBOUNDS', 8, 7))
        self.assertTrue(any(r.get('site') == proof['load'] and r.get('operation') == 'Load' for r in rows))
        self.assertFalse(any(r['kind'] == 'index_proof' for r in self.compile(src, '--no-mem-audit')))

    def test_veto(self):
        for src in [BASE.replace('3u32','7u32'), BASE.replace('>> 7','>> 4'),
                    BASE.replace('<< 1','<< 2'),
                    BASE.replace('let b = y as u32','var b = y as u32; if x != 0u8 { b = 4096u32 }'),
                    BASE.replace('let b = y as u32','var b = y as u32; let c = &b; *c = 2048u32'),
                    BASE.replace('b >> 7','b >> (a as i64)'),
                    BASE.replace('let b = y as u32','var b = y as u32; b = 16384u32'),
                    BASE.replace('b >> 7','(b | 8192u32) >> 7')]:
            with self.subTest(source=src):
                site, = [r for r in self.compile(src) if r.get('property') == 'inbounds']
                self.assertFalse(site['certificate'], src)
                opt = src.replace('@inline(never)', '@inline(never) @no_bounds_check')
                self.assertFalse(any(r['kind'] == 'index_proof' for r in self.compile(opt)), src)

    def test_size_and_identity(self):
        src = BASE.replace('@inline(never)', '@inline(never) @no_bounds_check')
        smaller = src.replace('[8]u8', '[7]u8').replace('6u8,7u8','6u8')
        self.assertFalse(any(r['kind'] == 'index_proof' for r in self.compile(smaller)))
        multi = src.replace('return TABLE', 'let unused = TABLE[(a & 15u32) as i64]; return TABLE')
        rows = self.compile(multi)
        loads = [r for r in rows if r.get('operation') == 'Load']
        proof, = [r for r in rows if r['kind'] == 'index_proof']
        self.assertEqual(len(loads), 2)
        self.assertEqual(proof['load'], loads[1]['site'])


if __name__ == '__main__':
    unittest.main()
