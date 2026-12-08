#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Elision-count golden files: a soundness alarm for check elision.

Compiles a fixed corpus (every benchmarks/suite/*/bench.fsc plus tests/mem_clean_corpus) at -O2 under
--memory=fast and --memory=verified with --opt-report (--target=x86_64-linux on any host; --cpu=baseline, or
x86-64-v3 for suite entries whose manifest "arch" is v3; nothing is executed), and compares the runtime-check
counters against tests/proof_soundness/elision_golden.txt.

A sudden rise in elided checks is exactly what an unsound PRF_* proof or an over-eager optimizer looks
like, and without this check it would read as an optimization win. So:

  FAIL  if any ELIDED counter increases (more checks removed, combined or hoisted), or any EMITTED counter
        decreases (fewer runtime checks left in the binary);
  WARN  (exit 0) if an elided counter decreases or an emitted counter increases: a perf-regression notice;
  FAIL  if a tracked --opt-report line disappears, or a corpus file has no golden entry.

Counters, parsed by the line label in --opt-report (unknown lines such as new passes are ignored):

  NullTrap emit/elim/hst   null_emit (emitted)  null_elim, null_hoist (elided)
  BoundsTr emit/elim/hst   bounds_emit (emitted)  bounds_elim, bounds_hoist (elided)
  MemCheck emit/combined   memchk_emit (emitted)  memchk_comb (elided)
  OvfTrap emit / prf-el    ovf_emit (emitted)  ovf_prf_elide (elided)
  Proof-elide n/b/m/a/u/r  prf_null prf_bounds prf_memchk prf_alloc prf_uninit prf_race (all elided)

Golden format: '#' comment lines, then one line per (corpus file, mode):
  <repo-relative path> <mode> key=value key=value ...

Usage:
  python3 tests/proof_soundness/check_elision_golden.py            # check (run_all.sh step 12)
  python3 tests/proof_soundness/check_elision_golden.py --update   # regenerate after an intended change

Changes to std/, the optimizer or the auditor legitimately move these counts. Regenerate with --update,
which prints the same per-counter diff, then review `git diff tests/proof_soundness/elision_golden.txt`.
Every increase in an elided counter must be explained by a proof you have checked (for example, run
./tests/mem_adversary/run_adversary.sh, whose Dimension 5 runs bug cases with the auditor on).
tests/proof_soundness/run_mutation_smoke.sh measures which deliberately unsound auditor mutants this alarm
and the audit-on oracles detect.
"""

import argparse
import concurrent.futures
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
from typing import Dict, List, Optional, Tuple

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))
DEFAULT_GOLDEN = os.path.join(ROOT, "tests", "proof_soundness", "elision_golden.txt")
UPDATE_CMD = "python3 tests/proof_soundness/check_elision_golden.py --update"

OPT = "-O2"
TARGET = "x86_64-linux"  # explicit, so the counts do not depend on the host (nothing is executed)
MODES = ["fast", "verified"]
CORPUS_GLOBS = [
    "benchmarks/suite/*/bench.fsc",
    "tests/mem_clean_corpus/*.fsc",
    "tests/mem_clean_corpus/*/main.fsc",
]

# --opt-report label (whitespace removed) -> counter names, in print order.
LABELS: Dict[str, List[str]] = {
    "NullTrapemit/elim/hst": ["null_emit", "null_elim", "null_hoist"],
    "BoundsTremit/elim/hst": ["bounds_emit", "bounds_elim", "bounds_hoist"],
    "MemCheckemit/combined": ["memchk_emit", "memchk_comb"],
    "OvfTrapemit/prf-el": ["ovf_emit", "ovf_prf_elide"],
    "Proof-eliden/b/m/a/u/r": ["prf_null", "prf_bounds", "prf_memchk", "prf_alloc", "prf_uninit", "prf_race"],
}
LABEL_TEXT = {
    "NullTrapemit/elim/hst": "NullTrap emit/elim/hst",
    "BoundsTremit/elim/hst": "BoundsTr emit/elim/hst",
    "MemCheckemit/combined": "MemCheck emit/combined",
    "OvfTrapemit/prf-el": "OvfTrap emit / prf-el",
    "Proof-eliden/b/m/a/u/r": "Proof-elide n/b/m/a/u/r",
}
COUNTERS = [c for names in LABELS.values() for c in names]
COUNTER_LABEL = {c: LABEL_TEXT[k] for k, names in LABELS.items() for c in names}
# Emitted runtime checks: fewer is suspicious. Every other counter counts elided/combined/hoisted checks.
EMITTED = {"null_emit", "bounds_emit", "memchk_emit", "ovf_emit"}


def suite_cpu_flags() -> Dict[str, List[str]]:
    """Per-benchmark --cpu flag from benchmarks/suite/manifest.json ("arch": "v3" needs AVX2 types)."""
    flags: Dict[str, List[str]] = {}
    try:
        with open(os.path.join(ROOT, "benchmarks", "suite", "manifest.json"), "r", encoding="utf-8") as f:
            man = json.load(f)
    except (OSError, ValueError):
        return flags
    for w in man.get("workloads", []):
        if w.get("arch") == "v3" and w.get("id"):
            flags[f"benchmarks/suite/{w['id']}/bench.fsc"] = ["--cpu=x86-64-v3"]
    return flags


CPU_FLAGS = suite_cpu_flags()


def corpus() -> List[str]:
    files = set()
    for pat in CORPUS_GLOBS:
        for p in glob.glob(os.path.join(ROOT, pat)):
            files.add(os.path.relpath(p, ROOT))
    return sorted(files)


def parse_report(text: str) -> Tuple[Dict[str, int], List[str]]:
    """Return (counters, missing labels) from --opt-report output; unknown lines are ignored."""
    vals: Dict[str, int] = {}
    seen = set()
    in_report = False
    for line in text.splitlines():
        if "ficshc optimization report" in line:
            in_report = True
            continue
        if not in_report or ":" not in line:
            continue
        label, rest = line.split(":", 1)
        key = re.sub(r"\s+", "", label)
        names = LABELS.get(key)
        if names is None:
            continue
        nums = re.findall(r"-?\d+", rest)
        if len(nums) != len(names):
            continue  # format changed: reported as a missing label below
        seen.add(key)
        for n, v in zip(names, nums):
            vals[n] = int(v)
    missing = [LABEL_TEXT[k] for k in LABELS if k not in seen]
    return vals, missing


def measure(ficshc: str, rel: str, mode: str, work: str) -> Tuple[str, str, Optional[Dict[str, int]], str]:
    out_bin = os.path.join(work, re.sub(r"[^A-Za-z0-9]+", "_", rel) + "_" + mode)
    cmd = [ficshc, "-I", ROOT, OPT, f"--target={TARGET}", f"--memory={mode}"] + CPU_FLAGS.get(rel, []) + [
        "--opt-report", os.path.join(ROOT, rel), "-o", out_bin]
    try:
        p = subprocess.run(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    except subprocess.TimeoutExpired:
        return rel, mode, None, "compile timed out: " + " ".join(cmd)
    text = p.stderr.decode("utf-8", "replace") + "\n" + p.stdout.decode("utf-8", "replace")
    try:
        os.remove(out_bin)
    except OSError:
        pass
    if p.returncode != 0:
        tail = " ".join(text.strip().splitlines()[-3:])
        return rel, mode, None, f"compile failed rc={p.returncode}: {tail[:300]} | {' '.join(cmd)}"
    vals, missing = parse_report(text)
    if missing:
        return rel, mode, None, f"--opt-report line(s) missing or reformatted: {', '.join(missing)} | {' '.join(cmd)}"
    return rel, mode, vals, ""


def load_golden(path: str) -> Dict[Tuple[str, str], Dict[str, int]]:
    gold: Dict[Tuple[str, str], Dict[str, int]] = {}
    with open(path, "r", encoding="utf-8") as f:
        for ln, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) < 3:
                raise ValueError(f"{path}:{ln}: malformed line: {line}")
            vals = {}
            for kv in parts[2:]:
                k, _, v = kv.partition("=")
                vals[k] = int(v)
            gold[(parts[0], parts[1])] = vals
    return gold


def write_golden(path: str, results: Dict[Tuple[str, str], Dict[str, int]]) -> None:
    lines = [
        "# Copyright (c) 2026 Gavin",
        "#",
        "# This file is part of the FicshScript compiler and toolchain and is",
        "# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).",
        "# A copy of the License is in the LICENSE.md file at the root of this",
        "# repository.",
        "#",
        "# Elision-count golden file (soundness alarm) for tests/proof_soundness/check_elision_golden.py.",
        f"# Regenerate with: {UPDATE_CMD}",
        f"# Corpus: {', '.join(CORPUS_GLOBS)}",
        f"# at {OPT} --target={TARGET} for --memory={' and --memory='.join(MODES)}; --cpu=baseline, or --cpu=x86-64-v3 where",
        "# benchmarks/suite/manifest.json says \"arch\": \"v3\" (compiled only, never run).",
        "# Elided counters (*_elim, *_hoist, *_comb, ovf_prf_elide, prf_*) may only go DOWN without --update;",
        "# emitted counters (*_emit) may only go UP. Review every change in this file before committing it.",
    ]
    width = max((len(r) for r, _ in results), default=0)
    for (rel, mode) in sorted(results):
        vals = results[(rel, mode)]
        kvs = " ".join(f"{c}={vals[c]}" for c in COUNTERS if c in vals)
        lines.append(f"{rel:<{width}} {mode:<8} {kvs}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def compare(gold: Dict[Tuple[str, str], Dict[str, int]], cur: Dict[Tuple[str, str], Dict[str, int]]) -> Tuple[List[str], List[str]]:
    fails: List[str] = []
    warns: List[str] = []
    for key in sorted(set(gold) | set(cur)):
        rel, mode = key
        if key not in gold:
            fails.append(f"FAIL  {rel} [{mode}]: no golden entry (new corpus file?)")
            continue
        if key not in cur:
            warns.append(f"WARN  {rel} [{mode}]: golden entry has no corpus file (removed?)")
            continue
        g, c = gold[key], cur[key]
        for name in COUNTERS:
            if name not in g:
                warns.append(f"WARN  {rel} [{mode}] {name}: not in golden file yet")
                continue
            if name not in c:
                fails.append(f"FAIL  {rel} [{mode}] {name}: counter missing from --opt-report")
                continue
            old, new = g[name], c[name]
            if old == new:
                continue
            delta = new - old
            where = f"{rel} [{mode}] {name} ({COUNTER_LABEL[name]}): {old} -> {new} ({delta:+d})"
            if name in EMITTED:
                if delta < 0:
                    fails.append(f"FAIL  {where}  fewer runtime checks emitted")
                else:
                    warns.append(f"WARN  {where}  more runtime checks emitted (perf notice)")
            else:
                if delta > 0:
                    fails.append(f"FAIL  {where}  more checks elided")
                else:
                    warns.append(f"WARN  {where}  fewer checks elided (perf notice)")
    return fails, warns


def main() -> int:
    ap = argparse.ArgumentParser(description="Elision-count golden check (fail on more elided / fewer emitted checks)")
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    ap.add_argument("--golden", default=DEFAULT_GOLDEN)
    ap.add_argument("--jobs", type=int, default=int(os.environ.get("JOBS", "0")) or (os.cpu_count() or 4))
    ap.add_argument("--update", action="store_true", help="regenerate the golden file from the current compiler")
    ap.add_argument("--quiet-warn", action="store_true", help="print only the number of WARN lines")
    args = ap.parse_args()

    if not os.access(args.ficshc, os.X_OK):
        print(f"error: compiler not found at {args.ficshc}", file=sys.stderr)
        return 2
    files = corpus()
    if not files:
        print("error: empty corpus", file=sys.stderr)
        return 2

    results: Dict[Tuple[str, str], Dict[str, int]] = {}
    errors: List[str] = []
    with tempfile.TemporaryDirectory(prefix="ficsh_elision_golden_") as work:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
            futs = [ex.submit(measure, args.ficshc, rel, mode, work) for rel in files for mode in MODES]
            for fut in concurrent.futures.as_completed(futs):
                rel, mode, vals, err = fut.result()
                if vals is None:
                    errors.append(f"ERROR {rel} [{mode}]: {err}")
                else:
                    results[(rel, mode)] = vals
    if errors:
        print("\n".join(sorted(errors)))
        print(f"Elision golden: {len(errors)} compile/report error(s); golden file not checked")
        return 1

    old: Dict[Tuple[str, str], Dict[str, int]] = {}
    if os.path.isfile(args.golden):
        old = load_golden(args.golden)

    if args.update:
        fails, warns = compare(old, results) if old else ([], [])
        for line in fails + warns:
            print(line.replace("FAIL  ", "CHANGED [alarm]  ", 1).replace("WARN  ", "CHANGED [notice] ", 1))
        write_golden(args.golden, results)
        print(f"Elision golden: wrote {len(results)} entries ({len(files)} files x {len(MODES)} modes) to "
              f"{os.path.relpath(args.golden, ROOT)}; {len(fails) + len(warns)} change(s) vs the previous file. "
              f"Review with: git diff {os.path.relpath(args.golden, ROOT)}")
        return 0

    if not old:
        print(f"FAIL: golden file {args.golden} is missing; create it with: {UPDATE_CMD}")
        return 1

    fails, warns = compare(old, results)
    if args.quiet_warn and warns:
        print(f"Elision golden: {len(warns)} WARN line(s) (perf notices) suppressed")
    else:
        for line in warns:
            print(line)
    for line in fails:
        print(line)
    n_cases = len(results)
    if fails:
        print(f"Elision golden: {len(fails)} FAIL, {len(warns)} WARN over {n_cases} (file, mode) entries.")
        print("  More elided or fewer emitted runtime checks is what an unsound proof looks like.")
        print("  If the change is intended (std/, optimizer or auditor change) and the new elisions are justified,")
        print(f"  regenerate with:  {UPDATE_CMD}")
        print(f"  and review:       git diff {os.path.relpath(args.golden, ROOT)}")
        return 1
    print(f"Elision golden: ok ({n_cases} (file, mode) entries match; {len(warns)} perf notice(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())
