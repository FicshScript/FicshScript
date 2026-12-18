# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Static evidence must be specific to the access and invisible to code generation."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CC = Path(sys.argv.pop(1)).resolve()


def ring(count, mode="seed"):
    text = ["struct Item { tag:i64, next:*Item }"]
    for i in range(count):
        arg = "p"
        extra = ""
        if i == count - 1:
            arg = {"null_edge": "null as *Item", "reload": "p.next"}.get(mode, arg)
            if mode == "slot":
                extra = "let slot = &p"
        export = "@export " if mode == "export" and i == 1 else ""
        text.append(f"""{export}@inline(never)
fn step{i}(p:*Item, n:i64) -> i64 {{
    {extra}
    if n == 0 {{ return p.tag }}
    return step{(i+1)%count}({arg}, n-1)
}}""")
    ingress = {
        "mixed": "if argc > 4 { return step1(null as *Item, 2) }",
        "two": "var y:Item; if argc > 4 { return step1(&y, 2) }",
        "indirect": "let f = step1; if argc > 4 { return f(&x, 2) }",
    }.get(mode, "")
    if mode == "orphan":
        text.append("fn other(p:*Item) -> i64 { return step0(p, 1) }")
    call = "0" if mode == "unseeded" else "step0(&x, 3)"
    text.append(f"""fn main(argc:i64, argv:**u8) -> i64 {{
    var x:Item
    x.tag = 0
    x.next = null as *Item
    {ingress}
    return {call}
}}""")
    return "\n".join(text) + "\n"


BASE = """struct V { x:i64 }
struct Pair { pad:i64, a:*V, b:*V }
var backing:V
var pair:Pair
var second:Pair
fn clear(p:*Pair) { p.a = null }
fn sibling(p:*Pair) { p.b = null }
fn put(out:**V, src:*V) { out[0] = src }
fn reset() { pair.a = &backing }
fn boot() { reset() }
"""


def use(action="", read="pair.a"):
    return BASE + f"""fn main(argc:i64, argv:**u8) -> i64 {{
    pair.a = &backing
    {action}
    let q = {read}
    return q.x
}}
"""


class ReportFacts(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name)

    def sites(self, src, *args, native=False):
        (self.path / "probe.fsc").write_text(src)
        cmd = [CC, "-O2", *args, "probe.fsc", "-o", "app"]
        if not native:
            cmd.append("--check")
        run = subprocess.run([*cmd, "--mem-report=sites", "--diagnostics=json"],
                             cwd=self.path, text=True, capture_output=True, timeout=30)
        self.assertEqual(run.returncode, 0, (run.stdout[:500], run.stderr[:500]))
        if native:
            binary = (self.path / "app").read_bytes()
            subprocess.run(cmd, cwd=self.path, check=True, timeout=30)
            self.assertTrue(binary == (self.path / "app").read_bytes(), args)
            subprocess.run([self.path / "app"], cwd=self.path, check=True, timeout=10)
        return [s for s in map(json.loads, run.stdout.splitlines())
                if s.get("kind") == "proof_site" and s["property"] == "nonnull"]

    def test_forwarding(self):
        for size in (2, 3, 7):
            for mode in ("seed", "two", "mixed", "null_edge", "reload", "slot", "orphan",
                         "export", "unseeded", "indirect"):
                with self.subTest(size=size, mode=mode):
                    rows = [s for s in self.sites(ring(size, mode)) if s["fn"].startswith("step")]
                    self.assertGreaterEqual(len(rows), size)
                    if mode in ("seed", "two"):
                        self.assertEqual([s.get("report_only") for s in rows], ["forwarding"] * size)
                    else:
                        self.assertFalse(any(s["certificate"] for s in rows))

    def test_exact_cells(self):
        for action, read in [("", "pair.a"), ("sibling(&pair)", "pair.a"),
                             ("clear(&second)", "pair.a"),
                             ("let old = pair.a; clear(&pair)", "old"),
                             ("clear(&pair); put(&pair.a, &backing)", "pair.a"),
                             ("var local:Pair; local.a = &backing; sibling(&local)", "local.a")]:
            with self.subTest(action=action):
                last = self.sites(use(action, read))[-1]
                self.assertEqual(last.get("report_only"), "pointer_cell", last)

    def test_invalidations(self):
        for action in ("clear(&pair)", "let p = &pair; clear(p)", "pair.a = null",
                       "if argc > 1 { pair.a = null }", "put(&pair.a, null as *V)",
                       "@atomic_store(&pair.a, null as *V, release)",
                       "let byte = (&pair.a) as *u8; byte[0] = 0u8",
                       "let f = clear; f(&pair)"):
            with self.subTest(action=action):
                last = self.sites(use(action))[-1]
                self.assertFalse(last["certificate"], last)

    def test_initialization_order(self):
        source = BASE + """fn get() -> i64 { return pair.a.x }
fn main() -> i64 { boot(); return get() }
"""
        for body, ok in [("boot(); return get()", True), ("return get()", False),
                         ("boot(); clear(&pair); return get()", False),
                         ("let v = get(); boot(); return get()", False)]:
            with self.subTest(body=body):
                rows = self.sites(source.replace("boot(); return get()", body))
                last = [s for s in rows if s["fn"] == "get"][-1]
                self.assertEqual(last.get("report_only") == "pointer_cell", ok, last)

    def test_direct_address(self):
        src = """var total:i64
fn assign() { total = 42 }
fn main() -> i64 { assign(); return 0 }
"""
        self.assertEqual(self.sites(src)[0].get("report_only"), "direct_address")
        for flag in ("--no-mem-audit", "-Wno-mem-null", "--memory=off"):
            self.assertFalse(any(s.get("report_only") for s in self.sites(src, flag)))
            self.assertFalse(any(s.get("report_only") for s in self.sites(ring(2), flag)))

    def test_reporting_preserves_native_output(self):
        for tier in ("fast", "verified", "strict", "provenance", "tsan", "full", "off"):
            with self.subTest(tier=tier):
                rows = self.sites(ring(3), "--memory=" + tier, native=True)
                self.assertEqual(sum(s.get("report_only") == "forwarding" for s in rows),
                                 0 if tier == "off" else 3)
        self.sites(use("sibling(&pair)"), "--no-proof-elision", native=True)


if __name__ == "__main__":
    unittest.main()
