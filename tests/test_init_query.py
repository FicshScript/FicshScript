#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Conservative uninitialized heap read diagnostics from bounded reasoning."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CC = Path(sys.argv.pop(1)).resolve()
ROOT = Path(__file__).resolve().parents[1]

LOOP_BAD = """import std.mem
fn main() -> i64 {
    let p = heap_alloc(24)
    if p == null { return 2 }
    defer heap_free(p)
    for i in 0..24 by 2 { p[i] = 0u8 }
    return p[17] as i64
}
"""
LOOP_GOOD = """import std.mem
fn main() -> i64 {
    let p = heap_alloc(24)
    if p == null { return 2 }
    defer heap_free(p)
    for i in 0..24 by 1 { p[i] = 0u8 }
    return p[17] as i64
}
"""
REALLOC_BAD = """import std.mem
fn main() -> i64 {
    let p = heap_alloc_zeroed(16)
    if p == null { return 2 }
    let q = heap_realloc(p, 128)
    if q == null { heap_free(p); return 2 }
    defer heap_free(q)
    return q[127] as i64
}
"""
REALLOC_GOOD = """import std.mem
fn main() -> i64 {
    let p = heap_alloc_zeroed(16)
    if p == null { return 2 }
    let q = heap_realloc(p, 128)
    if q == null { heap_free(p); return 2 }
    defer heap_free(q)
    q[127] = 0u8; return q[127] as i64
}
"""
FILL_HELPER = """
fn fill_all(p: *u8, n: i64) {
    for i in 0..n { p[i] = 0u8 }
}
"""


class InitQuery(unittest.TestCase):
    def run_check(self, source, *flags):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, 'case.fsc')
            path.write_text(source)
            res = subprocess.run([CC, '-I', ROOT, '--check', '--max-errors=0',
                                  '--diagnostics=json', *flags, str(path)],
                                 text=True, capture_output=True, timeout=12)
        rows = [json.loads(s) for s in res.stdout.splitlines() if s.startswith('{')]
        return res.returncode, rows

    def expect_uninit(self, source, line, *flags):
        rc, rows = self.run_check(source, *flags)
        hits = [d for d in rows if d.get('code') == 'mem_uninit'
                and line in (d.get('line'), d.get('relatedLine'))]
        self.assertEqual(rc, 1, (source, rows))
        self.assertTrue(hits, rows)

    def expect_clean(self, source, *flags):
        rc, rows = self.run_check(source, *flags)
        claims = [d for d in rows if d.get('severity') in ('warning', 'error')
                  and 'unbounded arithmetic' not in d.get('message', '')
                  and d.get('code') != 'mem_audit_budget']
        self.assertEqual(rc, 0, (source, claims))
        self.assertFalse(claims, claims)

    def expect_no_definite(self, source, *flags):
        _, rows = self.run_check(source, *flags)
        definite = [d for d in rows if d.get('code') == 'mem_uninit'
                    and d.get('severity') == 'error']
        self.assertFalse(definite, definite)

    def test_strided_stores_and_realloc_tail(self):
        for flags in (('-O3', '--cpu=x86-64-v3'), ('--mem-strict-static',)):
            with self.subTest(flags=flags):
                self.expect_uninit(LOOP_BAD, 7, *flags)
                self.expect_clean(LOOP_GOOD, *flags)
                self.expect_uninit(REALLOC_BAD, 8, *flags)
                self.expect_clean(REALLOC_GOOD, *flags)

    def test_bad_variants(self):
        self.expect_uninit(LOOP_BAD.replace('for i in 0..24 by 2 { p[i] = 0u8 }',
                                            'for i in 1..24 by 2 { p[i] = 0u8 }')
                           .replace('p[17]', 'p[16]'), 7)
        self.expect_uninit(LOOP_BAD.replace('for i in 0..24 by 2 { p[i] = 0u8 }',
                                            'for i in 0..16 by 1 { p[i] = 0u8 }'), 7)
        self.expect_uninit(REALLOC_BAD.replace('heap_alloc_zeroed(16)', 'heap_alloc(16)'), 8)
        self.expect_uninit(REALLOC_BAD.replace('q[127]', 'q[64]'), 8)
        self.expect_uninit(REALLOC_BAD.replace('heap_realloc(p, 128)', 'heap_realloc(p, 512)'), 8)

    def test_initialized_and_overlap_controls(self):
        for source in [
            LOOP_GOOD,
            LOOP_BAD.replace('heap_alloc(24)', 'heap_alloc_zeroed(24)'),
            LOOP_BAD.replace('    for i in 0..24 by 2 { p[i] = 0u8 }',
                             '    for i in 0..24 by 2 { p[i] = 0u8 }\n    p[17] = 0u8'),
            REALLOC_GOOD,
            REALLOC_BAD.replace('    return q[127]', '    q[127] = 0u8\n    return q[127]'),
            REALLOC_BAD.replace('q[127]', 'q[0]'),
            REALLOC_BAD.replace('q[127]', 'q[15]'),
            REALLOC_BAD.replace('heap_realloc(p, 128)', 'heap_realloc(p, 8)').replace('q[127]', 'q[7]'),
        ]:
            with self.subTest(source=source):
                self.expect_clean(source)

    def test_unknown_call_and_escape_controls(self):
        self.expect_no_definite(LOOP_BAD.replace('    for i in 0..24 by 2 { p[i] = 0u8 }',
                                                 '    fill_all(p, 24)')
                                 .replace('fn main()', FILL_HELPER + '\nfn main()'))
        self.expect_no_definite(LOOP_BAD.replace('    for i in 0..24 by 2 { p[i] = 0u8 }',
                                                 '    fill_all(p, 24)\n    for i in 0..24 by 2 { p[i] = 0u8 }')
                                 .replace('fn main()', FILL_HELPER + '\nfn main()'))
        self.expect_no_definite(REALLOC_BAD.replace('    return q[127]',
                                                    '    fill_all(q, 128)\n    return q[127]')
                                .replace('fn main()', FILL_HELPER + '\nfn main()'))

    def test_allocation_failure_paths(self):
        for source in [
            LOOP_BAD.replace('return p[17] as i64', 'return (p != null) as i64'),
            REALLOC_BAD.replace('return q[127] as i64', 'return (q != null) as i64'),
        ]:
            with self.subTest(source=source):
                self.expect_clean(source)

    def test_reallocated_prefix_and_nonlocal_stores(self):
        # A loop skipping some bytes cannot invalidate an already initialized prefix.
        prefix = REALLOC_BAD.replace('    return q[127]', '    for i in 1..128 by 2 { q[i] = 1u8 }\n    return q[0]')
        self.expect_clean(prefix)
        prior = LOOP_BAD.replace('    for i', '    p[17] = 3u8\n    for i')
        self.expect_clean(prior)
        # A write through another binding is a possible initialization.
        other = LOOP_BAD.replace('    for i', '    let other = p\n    other[17] = 8u8\n    for i')
        self.expect_no_definite(other)

    def test_mixed_targets(self):
        for target in ('x86_64-linux', 'aarch64-linux', 'aarch64-android',
                       'x86_64-windows', 'aarch64-macos', 'x86_64-macos'):
            with self.subTest(target=target):
                self.expect_uninit(LOOP_BAD, 7, '--target=' + target)
                self.expect_clean(LOOP_GOOD, '--target=' + target)
                self.expect_uninit(REALLOC_BAD, 8, '--target=' + target)
                self.expect_clean(REALLOC_GOOD, '--target=' + target)


if __name__ == '__main__':
    unittest.main()
