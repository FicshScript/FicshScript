# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Independent length and backing-address facts across row slices."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

CC = Path(sys.argv.pop(1)).resolve()
ROOT = Path(__file__).resolve().parents[1]
SOURCE = """import std.mem
@inline(never) fn scan(input: []i64, w:i64) -> i64 {
    var total:i64 = 0
    for r in 0..3 {
        let row = input[r*w..(r+1)*w]
        for i in 0..w {
            total += row[i]
        }
    }
    return total
}
fn main() -> i64 {
    let p = heap_alloc_zeroed(96) as *i64
    if p == null { return 1 }
    var s = p[0..12]
    let result = scan(s, 4)
    heap_free(p as *u8)
    return result
}
"""
STACK = SOURCE[:SOURCE.index('fn main')] + """fn main() -> i64 {
    var data: [12]i64
    var s = data[0..12]
    return scan(s, 4)
}
"""


class SliceStorage(unittest.TestCase):
    def probe(self, source, proof, run=False):
        for extra in ([], ['--no-proof-elision']):
            with tempfile.TemporaryDirectory() as tmp:
                Path(tmp, 'case.fsc').write_text(source)
                p = subprocess.run([CC, '-O2', '-I', ROOT, '--memory=fast', '--mem-report=sites',
                                    '--diagnostics=json', '--dump-ir=pre', *extra, 'case.fsc', '-o', 'app'],
                                   cwd=tmp, capture_output=True, text=True, timeout=20)
                self.assertEqual(p.returncode, 0, (p.stdout[:300], p.stderr[:300]))
                rows = [r for r in map(json.loads, p.stdout.splitlines()) if r.get('kind') == 'proof_site'
                        and r['fn'] == 'scan' and r['line'] == 7 and r['property'] == 'nonnull']
                self.assertEqual(len(rows), 3)
                self.assertEqual(rows[-1]['certificate'], proof, rows[-1])
                body = p.stderr.split('fn scan [', 1)[1].split('\nfn ', 1)[0]
                if not extra:
                    self.assertEqual(body.count('null_trap'), 0 if proof else 1)
                if run:
                    proc = subprocess.run([Path(tmp, 'app')], cwd=tmp, timeout=10, capture_output=True)
                    self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_known_storage(self):
        for src in (SOURCE, STACK):
            with self.subTest(src=src):
                self.probe(src, True, True)

    def test_insufficient_storage_or_missing_guard(self):
        for src in [SOURCE.replace('(96)', '(95)'), SOURCE.replace('    if p == null { return 1 }\n',''),
                    SOURCE.replace('p[0..12]', 'p[1..13]'),
                    STACK.replace('0..3', '0..4'),
                    STACK.replace('row[i]', 'row[i + 1]')]:
            with self.subTest(src=src):
                self.probe(src, False)

    def test_one_uncertain_caller_vetoes(self):
        other = """fn other(p:*i64) -> i64 {
    var s = p[0..12]
    return scan(s, 4)
}
"""
        self.probe(STACK + other, False, True)

    def test_construction_and_every_call_must_agree(self):
        later = SOURCE.replace('    if p == null { return 1 }\n', '')
        for src in [
            later.replace('    let result', '    if p == null { return 1 }\n    let result'),
            SOURCE.replace('    let result', '    s = p[1..13]\n    let result'),
            SOURCE.replace('    let result', '    var s2 = p[1..13]\n    let prior = scan(s2, 4)\n    let result'),
            STACK + """fn smaller() -> i64 {
    var data: [10]i64
    var q = data[0..10]
    return scan(q, 4)
}
""",
        ]:
            with self.subTest(src=src):
                self.probe(src, False)


if __name__ == '__main__':
    unittest.main()
