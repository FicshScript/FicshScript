#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Proof-soundness probes: one adversarial probe set per PRF_* proof kind.

Each file under tests/proof_soundness/probes/<KIND>/ is a small program with a deliberate memory bug that a
runtime check catches. <KIND> names the proof bit the probe tries to make wrong (see compiler/core/config.fsc:
NONNULL, LIVE, INBOUNDS, SAME_OBJ, INIT, THREAD_LOCAL, NO_OVERFLOW, EXACT_BASE, LOCAL_LIFECYCLE, RES_BALANCED,
CFI_KNOWN, ALLOC_FULL_INIT, UNALIASED_REALLOC, UNIQUE_FREE, REGION_LOCAL, OVF_FEED; PB_HINT and the check
combining/hoisting passes are in OPT). The oracle compares two builds of the same program in each tier:

  REF  the program built with --no-proof-elision (every runtime check stays);
  ON   the program built with the default flags (the auditor's proofs delete checks).

Each build ends as STATIC (the static auditor rejected the bug at compile time), TRAP (exit 134) or MISS (the
program ran to some other exit code). The probe passes in a tier when the REF build is STATIC or TRAP and the ON
build is STATIC or TRAP too. REF TRAP with ON MISS is an unsound proof: reported as PROOF-ESCAPE.
REF MISS means the probe does not exercise the check it was written for (PROBE-INVALID): fix or delete it.

Header directives, in the first 40 lines (`// PROBE: KEY=VALUE`):
  MODES   tiers to compare, comma-separated (default: strict). Every listed tier must give REF STATIC/TRAP.
  OPTS    -O levels to build at (default: -O2)
  FLAGS   extra compiler flags for both builds (for example --sanitize=cfi)
  RUNS    runs per build before it counts as MISS (default 1; the race probes use 4)
  XFAIL   a known hole that is not fixed on this branch, named by the fix that will fix it (S4 = return value
          read after defer; S5 = integer wrap in intervals / sweep cap), or FINDING-<id> for one found by these
          probes (listed in the report that came with the probes). The probe must still fail the oracle: PROOF-ESCAPE
          (a proof removes a check the reference build keeps) or, for a hole in the reference build itself,
          PROBE-INVALID (the reference build does not trap either). When it no longer fails, it reports XPASS and
          fails the run, so the marker gets removed.
  NOTE    one line saying what the probe attacks (printed with -v)

Usage:
  python3 tests/proof_soundness/run_proof_probes.py              # all probes (run_all.sh step 12)
  python3 tests/proof_soundness/run_proof_probes.py -v INBOUNDS  # only paths containing the string, verbose
"""

import argparse
import concurrent.futures
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Dict, List, Optional, Tuple

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))
PROBE_DIR = os.path.join(ROOT, "tests", "proof_soundness", "probes")
RUN_TIMEOUT = 20


def parse_header(path: str) -> Dict[str, str]:
    d: Dict[str, str] = {}
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for i, line in enumerate(f):
            if i > 40:
                break
            m = re.match(r"^\s*//\s*PROBE:\s*([A-Z_]+)\s*=\s*(.*?)\s*$", line)
            if m:
                d[m.group(1)] = m.group(2)
    return d


def classify(ficshc: str, src: str, work: str, tag: str, mode: str, opt: str, flags: List[str],
             extra: List[str], runs: int) -> Tuple[str, str]:
    """Build and run one configuration. Returns (STATIC|TRAP|MISS|BUILD-FAIL|TIMEOUT, detail)."""
    binp = os.path.join(work, tag)
    cmd = [ficshc, "-I", ROOT, opt, f"--memory={mode}"] + flags + extra + [src, "-o", binp]
    try:
        cp = subprocess.run(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    except subprocess.TimeoutExpired:
        return "BUILD-FAIL", "compile timeout"
    err = cp.stderr.decode("utf-8", "replace")
    if cp.returncode != 0:
        if "static memory audit failed" in err:
            return "STATIC", ""
        return "BUILD-FAIL", " ".join(err.strip().splitlines()[:2])
    last = ""
    for _ in range(max(1, runs)):
        try:
            p = subprocess.run([binp], cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=RUN_TIMEOUT)
        except subprocess.TimeoutExpired:
            last = "TIMEOUT"
            continue
        if p.returncode in (134, -6):
            return "TRAP", ""
        last = f"rc={p.returncode}"
    return ("TIMEOUT" if last == "TIMEOUT" else "MISS"), last


class Outcome:
    def __init__(self, rel: str):
        self.rel = rel
        self.escapes: List[str] = []     # PROOF-ESCAPE cells
        self.invalid: List[str] = []     # PROBE-INVALID cells
        self.errors: List[str] = []      # build failures
        self.xfail = ""
        self.note = ""
        self.static_cells = 0
        self.trap_cells = 0


def run_probe(ficshc: str, path: str, work_root: str) -> Outcome:
    rel = os.path.relpath(path, ROOT)
    h = parse_header(path)
    out = Outcome(rel)
    out.xfail = h.get("XFAIL", "")
    out.note = h.get("NOTE", "")
    modes = [m.strip() for m in h.get("MODES", "strict").split(",") if m.strip()]
    opts = [o.strip() for o in h.get("OPTS", "-O2").split(",") if o.strip()]
    flags = h.get("FLAGS", "").split()
    runs = int(h.get("RUNS", "1"))
    work = tempfile.mkdtemp(prefix="pp_", dir=work_root)
    try:
        for mode in modes:
            for opt in opts:
                cell = f"{mode} {opt}"
                ref, rd = classify(ficshc, path, work, "ref", mode, opt, flags, ["--no-proof-elision"], runs)
                on, od = classify(ficshc, path, work, "on", mode, opt, flags, [], runs)
                if "BUILD-FAIL" in (ref, on) or "TIMEOUT" in (ref, on):
                    out.errors.append(f"{cell}: REF {ref} {rd}; ON {on} {od}")
                elif ref == "MISS":
                    out.invalid.append(f"{cell}: REF {ref} ({rd}), ON {on}")
                elif on == "MISS":
                    out.escapes.append(f"{cell}: REF {ref}, ON exited {od}")
                elif on == "STATIC":
                    out.static_cells += 1
                else:
                    out.trap_cells += 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Proof-soundness probe runner")
    ap.add_argument("filter", nargs="*", help="only probes whose path contains one of these strings")
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    ap.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 4))
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    if not os.access(args.ficshc, os.X_OK):
        print(f"error: compiler not found at {args.ficshc} (run ./build.sh first)", file=sys.stderr)
        return 2
    paths = sorted(glob.glob(os.path.join(PROBE_DIR, "*", "*.fsc")))
    if args.filter:
        paths = [p for p in paths if any(f in p for f in args.filter)]
    if not paths:
        print("error: no probes matched", file=sys.stderr)
        return 2

    work_root = tempfile.mkdtemp(prefix="proof_probes.")
    outs: List[Outcome] = []
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as ex:
            futs = [ex.submit(run_probe, args.ficshc, p, work_root) for p in paths]
            outs = [f.result() for f in futs]
    finally:
        shutil.rmtree(work_root, ignore_errors=True)

    bad = 0
    n_ok = n_xfail = n_static = 0
    by_kind: Dict[str, int] = {}
    for o in outs:
        kind = os.path.basename(os.path.dirname(o.rel))
        by_kind[kind] = by_kind.get(kind, 0) + 1
        problems = bool(o.escapes or o.invalid or o.errors)
        if o.xfail:
            if (o.escapes or o.invalid) and not o.errors:
                n_xfail += 1
                if args.verbose:
                    print(f"XFAIL {o.rel} [{o.xfail}]: {'; '.join(o.escapes + o.invalid)}")
            elif not problems:
                print(f"XPASS {o.rel}: marked XFAIL={o.xfail} but the oracle passes now; remove the marker")
                bad += 1
            else:
                for line in o.errors:
                    print(f"PROBE-ERROR {o.rel}: {line}")
                bad += 1
            continue
        if problems:
            bad += 1
            for line in o.escapes:
                print(f"PROOF-ESCAPE {o.rel}: {line}")
            for line in o.invalid:
                print(f"PROBE-INVALID {o.rel}: {line}")
            for line in o.errors:
                print(f"PROBE-ERROR {o.rel}: {line}")
        else:
            n_ok += 1
            if o.static_cells and not o.trap_cells:
                n_static += 1
            if args.verbose:
                print(f"ok    {o.rel}: {o.trap_cells} trap / {o.static_cells} static cell(s)  {o.note}")
    kinds = ", ".join(f"{k} {n}" for k, n in sorted(by_kind.items()))
    summary = (f"Proof probes: {n_ok} of {len(outs)} pass ({n_static} caught only statically, {n_xfail} known "
               f"hole(s) marked XFAIL) [{kinds}]")
    if bad:
        print(summary + f"; {bad} FAILED")
        return 1
    print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
