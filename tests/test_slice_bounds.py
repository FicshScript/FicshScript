# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Affine bounds may remove a check only when all incoming dimensions agree."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CC = Path(sys.argv.pop(1)).resolve()
GRID = """@inline(never)
fn grid(s:[]i64, w:i64, h:i64) -> i64 {
    var total:i64 = 0
    for r in 0..h {
        let row = s[r * w .. (r + 1) * w]
        for c in 1..w - 1 {
            total += row[c - 1] + row[c] + row[c + 1]
        }
    }
    return total
}
fn main() -> i64 {
    var data:[12]i64
    var s = data[0..12]
    return grid(s, 4, 3)
}
"""

REVERSE = """@inline(never)
fn grid(s:[]i64, w:i64) -> i64 {
    var total:i64 = 0
    for c in 0..w {
        total += s[c] + s[w - 1 - c]
    }
    return total
}
fn main() -> i64 {
    var data:[12]i64
    var s = data[1..12]
    return grid(s, 11)
}
"""


class SliceBounds(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.cwd = Path(work.name)

    def build(self, program, *flags, oob_line=None):
        (self.cwd / 'test.fsc').write_text(program)
        res = subprocess.run([CC, '--mem-report=sites', '--diagnostics=json',
                              '--dump-ir=pre', *flags, 'test.fsc', '-o', 'app'],
                             cwd=self.cwd, capture_output=True, text=True, timeout=15)
        if oob_line is not None:
            self.assertEqual(res.returncode, 1)
            self.assertIn(('mem_oob', oob_line), [(d.get('code'), d.get('line'))
                          for d in map(json.loads, res.stdout.splitlines())])
            return
        self.assertEqual(res.returncode, 0, (program, res.stdout[:400], res.stderr[:200]))
        sites = [r for r in map(json.loads, res.stdout.splitlines())
                 if r.get('kind') == 'proof_site' and r['fn'] == 'grid'
                 and r['property'] == 'inbounds']
        ir = res.stderr.split('fn grid [',1)[1].split('\nfn ',1)[0]
        return [s['certificate'] for s in sites], ir.count('bounds_trap')

    def execute(self, ok):
        p = subprocess.run([self.cwd / 'app'], capture_output=True, text=True, timeout=5)
        self.assertEqual(p.returncode, 0 if ok else 134, p.stderr)
        if not ok:
            self.assertIn('bound',p.stderr.lower())

    def test_paired_certificates(self):
        for opt in ('-O0', '-O2', '-O3'):
            for extra in ([], ['--no-proof-elision']):
                with self.subTest(opt=opt, extra=extra):
                    cert, guards = self.build(GRID, opt, *extra)
                    self.assertEqual(cert,[True]*5)
                    self.assertEqual(guards,5 if extra else 0)
                    self.execute(True)

    def test_independent_lengths(self):
        # The slice width depends on both endpoints, not on the loop limit alone.
        for source,failed in [
            (GRID.replace('0..12','0..11'),0),
            (GRID.replace('(r + 1) * w','(r + 1) * w - 1'),4),
            (GRID.replace('c + 1','c + 2'),4),
            (GRID.replace('c - 1','c - 2'),2),
            (GRID.replace('0..h','0..h + 1'),0),
        ]:
            for extra in ([], ['--no-proof-elision']):
                with self.subTest(case=source,extra=extra):
                    cert, _ = self.build(source,'-O0',*extra)
                    self.assertFalse(cert[failed])
                    self.execute(False)

    def test_joins_and_escapes(self):
        for source in [
            GRID.replace('    return grid', '    s = data[0..9]\n    return grid'),
            GRID.replace('    return grid','    change(&s)\n    return grid') +
                'fn change(x:*[]i64) { *x = (*x)[0..9] }\n',
            GRID + 'fn unused() -> i64 { var a:[7]i64; var t = a[0..7]; return grid(t,4,3) }\n',
            GRID.replace('fn grid','@export fn grid'),
        ]:
            with self.subTest(case=source):
                cert, guards = self.build(source,'-O0')
                self.assertFalse(cert[0])
                self.assertGreater(guards,0)

    def test_decreasing_index(self):
        for actual in (10, 11, 12):
            source = REVERSE.replace('grid(s, 11)', f'grid(s, {actual})')
            cert, guards = self.build(source, '-O2')
            self.assertEqual(cert, [actual <= 11] * 2)
            self.assertEqual(guards, cert.count(False))
            self.execute(actual <= 11)

    def test_unsupported_forms(self):
        for source in [
            GRID.replace('0..h', '0..h by 2'),
            GRID.replace('let row', 'if r == 1 { continue }\n        let row'),
            GRID.replace('r * w ..', 'r * r ..'),
            GRID.replace('r * w ..', '(r + 9223372036854775807) * w ..'),
            GRID.replace('1..w - 1', '1..w - r'),
            GRID.replace('let row', 'var row').replace(
                'for c in', 'row = row[0..2]\n        for c in'),
        ]:
            with self.subTest(case=source):
                if 'row = row' in source:
                    self.build(source, '-O0', oob_line=8)
                    continue
                cert, guards = self.build(source, '-O0')
                self.assertFalse(all(cert))
                self.assertGreater(guards, 0)

    def test_caller_agreement(self):
        for args, valid in [('4, 3', True), ('5, 3', False), ('4, 4', False)]:
            other = ('fn other() -> i64 { var data:[12]i64; var s = data[0..12]; '
                     'return grid(s, ' + args + ') }\n')
            with self.subTest(args=args):
                cert, _ = self.build(GRID + other, '-O2')
                self.assertEqual(cert[0], valid)

    def test_generated_rectangles(self):
        # Independently enumerate the visited points, including decreasing
        # row coordinates, non-zero slice origins and one-past witnesses.
        for w, h in [(3, 1), (4, 2), (7, 3)]:
            n = w*h
            for descending in (False, True):
                for missing, shift in [(0, -2), (0, -1), (0, 0), (0, 1), (0, 2), (1, 0)]:
                    top = n - missing
                    row = '(h - 1 - r)' if descending else 'r'
                    expr = 'c ' + ('-' if shift < 0 else '+') + ' ' + str(abs(shift))
                    source = (GRID.replace('[12]', f'[{n+2}]').replace('0..12', f'2..{top+2}')
                              .replace('4, 3', f'{w}, {h}').replace('r * w .. (r + 1)', f'{row} * w .. ({row} + 1)')
                              .replace('row[c - 1] + row[c] + row[c + 1]', 'row[' + expr + ']'))
                    end_ok = all((r+1)*w <= top for r in range(h))
                    idx_ok = all(0 <= c+shift < w for c in range(1, w-1))
                    with self.subTest(w=w, h=h, descending=descending, missing=missing, shift=shift):
                        for flags in ([], ['--no-proof-elision']):
                            if w == 3 and not idx_ok:
                                # One column, every iteration is invalid.
                                self.build(source, '-O2', *flags, oob_line=7)
                                continue
                            cert, guards = self.build(source, '-O2', *flags)
                            self.assertEqual(cert, [end_ok, True, idx_ok])
                            self.assertEqual(guards, 3 if flags else cert.count(False))
                            self.execute(end_ok and idx_ok)


if __name__ == '__main__':
    unittest.main()
