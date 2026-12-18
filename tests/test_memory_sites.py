# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Pre-instrumentation memory proof-site inventory (--mem-report=sites)."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(sys.argv.pop(1)).resolve()

MIXED = """import std.mem
extern "libc.so.6" fn puts(s: *const u8) -> i32
fn unknown(p: *i64) -> i64 {
    return p[0]
}
fn guarded(s: []i64, i: i64) -> i64 {
    if i >= 0 && i < s.len {
        return s[i]
    }
    return 0
}
fn bounded_alloc(n: i64) -> i64 {
    if n < 0 || n > 1000 { return 0 }
    let p = heap_alloc(n * 8)
    if p != null { heap_free(p) }
    return 0
}
fn unknown_alloc(n: i64) -> i64 {
    let p = heap_alloc(n * 8)
    if p != null { heap_free(p) }
    return 0
}
fn same_line(p: *i64) -> i64 {
    return p[0] + p[1]
}
fn check_null() -> i64 {
    let p = heap_alloc(64)
    if p != null {
        p[0] = 7
        let v = p[0] as i64
        heap_free(p)
        return v
    }
    return 0
}
@no_bounds_check
fn unchecked(sl: []i64, i: i64) -> i64 {
    return sl[i]
}
@allow(mem_null)
fn suppressed(p: *i64) -> i64 {
    return p[0]
}
fn boundaries() -> i32 {
    asm { db 0x90 }
    @syscall(1, 1, 0, 0)
    return puts("boundary")
}
fn main(argc: i64, argv: **u8) -> i64 {
    let p = heap_alloc(32)
    if p != null { heap_free(p) }
    return bounded_alloc(argc) + check_null()
}
"""

EQUIV = """import std.mem
fn main(argc: i64, argv: **u8) -> i64 {
    let p = heap_alloc(16)
    if p != null {
        p[0] = argc as u8
        heap_free(p)
    }
    return 0
}
"""


class MemorySites(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)

    def write(self, source):
        path = self.cwd / "app.fsc"
        path.write_text(source)
        return path

    def compile(self, *flags, source=MIXED, check=True, bin_name="app"):
        self.write(source)
        args = [str(COMPILER), *flags, "-I", str(ROOT)]
        out = self.cwd / bin_name
        if check:
            args.append("--check")
        args += ["app.fsc", "-o", str(out)]
        p = subprocess.run(args, cwd=self.cwd, text=True, capture_output=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        recs = [json.loads(line) for line in p.stdout.splitlines() if line.startswith("{")]
        return recs, p, out

    def sites(self, recs):
        return [r for r in recs if r.get("kind") == "proof_site"]

    def test_stable_repeated_runs_and_schema(self):
        recs1, _, _ = self.compile("--mem-report=sites", "--diagnostics=json")
        recs2, _, _ = self.compile("--mem-report=sites", "--diagnostics=json")
        self.assertEqual(recs1, recs2)
        sites = self.sites(recs1)
        self.assertTrue(sites)
        ids = [r["site"] for r in sites]
        self.assertEqual(len(ids), len(set(ids)))
        props = {r["property"] for r in sites}
        self.assertTrue({"nonnull", "inbounds", "no_overflow"} <= props)
        for r in sites:
            for key in ("kind", "site", "fn", "file", "line", "operation",
                        "tier", "property", "classification", "precision", "ordinal"):
                self.assertIn(key, r, r)
            self.assertIn(r["classification"],
                          ("certificate_present", "unknown", "suppressed", "trusted"))
            self.assertEqual(r["precision"], "line-only")
            self.assertEqual(r["tier"], "fast")
            self.assertIsInstance(r["ordinal"], int)
            self.assertGreaterEqual(r["ordinal"], 1)
            self.assertNotIn("vreg", r)
            self.assertNotIn("ir_index", r)
            self.assertIn(str(r["line"]), r["site"])
            self.assertIn(r["fn"], r["site"])
            self.assertIn(r["property"], r["site"])
        totals = [r for r in recs1 if r.get("kind") == "proof_site_totals"]
        self.assertEqual(len(totals), 1)
        self.assertEqual(totals[0]["sites"], len(sites))
        self.assertEqual(totals[0]["precision"], "line-only")

    def test_same_line_operations_are_separate(self):
        recs, _, _ = self.compile("--mem-report=sites", "--diagnostics=json")
        same = [r for r in self.sites(recs)
                if r["fn"] == "same_line" and r["property"] == "nonnull"]
        self.assertGreaterEqual(len(same), 2, same)
        self.assertEqual(len({r["line"] for r in same}), 1)
        self.assertEqual(len({r["site"] for r in same}), len(same))
        self.assertEqual(sorted(r["ordinal"] for r in same),
                         list(range(min(r["ordinal"] for r in same),
                                    min(r["ordinal"] for r in same) + len(same))))

    def test_guard_proof_versus_unknown(self):
        recs, _, _ = self.compile("--mem-report=sites", "--diagnostics=json")
        sites = self.sites(recs)

        def matching(fn, prop):
            return [r for r in sites if r["fn"] == fn and r["property"] == prop]

        unknown = matching("unknown", "nonnull")
        self.assertTrue(unknown)
        self.assertTrue(all(r["classification"] == "unknown" for r in unknown), unknown)
        self.assertTrue(all(r["fact"] is None and r["missing"] for r in unknown), unknown)

        guarded_ib = matching("guarded", "inbounds")
        self.assertTrue(guarded_ib)
        self.assertTrue(any(r["classification"] == "certificate_present" and
                            r["fact"] == "PRF_INBOUNDS" for r in guarded_ib), guarded_ib)

        checked = matching("check_null", "nonnull")
        self.assertTrue(checked)
        self.assertTrue(any(r["classification"] == "certificate_present" and
                            r["fact"] == "PRF_NONNULL" for r in checked), checked)

        bounded = matching("bounded_alloc", "no_overflow")
        self.assertTrue(bounded)
        self.assertTrue(any(r["classification"] == "certificate_present" and
                            r["fact"] == "PRF_NO_OVERFLOW" for r in bounded), bounded)
        unknown_alloc = matching("unknown_alloc", "no_overflow")
        self.assertTrue(unknown_alloc)
        self.assertTrue(all(r["classification"] == "unknown" for r in unknown_alloc),
                        unknown_alloc)

        suppressed = matching("suppressed", "nonnull")
        self.assertTrue(suppressed)
        self.assertTrue(all(r["classification"] == "suppressed" for r in suppressed),
                        suppressed)
        self.assertTrue(any("mem_null" in (r.get("reason") or "") for r in suppressed),
                        suppressed)

        unchecked = matching("unchecked", "inbounds")
        self.assertEqual(unchecked, [])

    def test_boundaries_and_no_audit(self):
        recs, _, _ = self.compile("--mem-report=sites", "--diagnostics=json")
        bounds = [r for r in recs if r.get("kind") == "proof_boundary"]
        kinds = {r["boundary"] for r in bounds}
        self.assertTrue({"ffi", "assembly", "syscall", "unchecked_declaration"} <= kinds,
                        kinds)
        ops = {r["boundary"]: r["operation"] for r in bounds}
        self.assertEqual(ops["ffi"], "CallExtern")
        self.assertEqual(ops["assembly"], "Asm")
        self.assertEqual(ops["syscall"], "Syscall")
        totals = [r for r in recs if r.get("kind") == "proof_site_totals"][0]
        self.assertEqual(totals["boundaries"], len(bounds))
        self.assertIn("line-only", totals["limits"])
        self.assertIn("specializations", totals["limits"])
        self.assertIn("copies", totals["limits"])

        recs, _, _ = self.compile("--no-mem-audit", "--mem-report=sites",
                              "--diagnostics=json")
        sites = self.sites(recs)
        self.assertTrue(sites)
        self.assertTrue(all(r["classification"] == "trusted" for r in sites), sites[:3])
        self.assertTrue(all(r["fact"] is None for r in sites))

    def test_check_and_binary_equivalence(self):
        recs, _, out = self.compile("--mem-report=sites", "--diagnostics=json",
                                source=EQUIV, check=True)
        self.assertTrue(self.sites(recs))
        self.assertFalse(out.exists())

        _, p_plain, _ = self.compile("--memory=fast", source=EQUIV, check=False,
                                 bin_name="plain")
        _, p_report, _ = self.compile("--memory=fast", "--mem-report=sites",
                                  "--diagnostics=json", source=EQUIV, check=False,
                                  bin_name="reported")
        jsons = [json.loads(line) for line in p_report.stdout.splitlines()
                 if line.startswith("{")]
        self.assertTrue(self.sites(jsons))
        self.assertEqual((self.cwd / "plain").read_bytes(),
                         (self.cwd / "reported").read_bytes())

        recs_check, _, _ = self.compile("--mem-report=sites", "--diagnostics=json",
                                    source=EQUIV, check=True)
        recs_build, _, _ = self.compile("--mem-report=sites", "--diagnostics=json",
                                    source=EQUIV, check=False)
        self.assertEqual(self.sites(recs_check), self.sites(recs_build))


if __name__ == "__main__":
    unittest.main()
