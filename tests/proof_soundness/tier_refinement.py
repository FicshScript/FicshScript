#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Tier-refinement oracle.

The memory tiers (--memory=off|fast|verified|strict|provenance|tsan|full) differ only in which runtime checks
run. So for a program that has no bug, every tier must behave the same: a checked tier may TRAP where `off`
silently misbehaves, but any two runs that do not trap must print the same output and exit with the same code.
A divergence means a tier-specific code path (an allocator, a std fallback, a hook that changes what a program
sees) or a wrong proof elision changed observable behaviour.

For each corpus program this builds -O2 in every tier, runs each binary (stdin closed, 30 s timeout,
300 s for race-instrumented benchmarks) and checks:

  * every run that does not trap has the same exit code and the same stdout as the others;
  * a run that traps (exit 134, or SIGABRT) on a program in the clean corpus is reported too: the corpus only
    holds programs without a memory-safety bug, so a trap there is a false positive;
  * the reference tier is run twice first, and a program whose output differs between the two runs
    (addresses, timings, thread interleaving) is skipped with a note instead of reported.

Corpus (the default, fast subset takes about a minute):
  tests/mem_adversary/*/clean_*.fsc   the clean controls of the adversarial suite
  tests/mem_clean_corpus/*            idiomatic clean programs
  the programs listed in SUBSET below (tests/ programs that need no input and finish in about a second)
`--full` adds every other tests/**/*.fsc that is not an error fixture or a deliberate-trap program, and
`--bench` adds the benchmarks/suite programs. Timing and throughput measurements are normalized before comparing.
`--files A B ...` runs exactly those files.

Known divergences are listed in tests/proof_soundness/tier_refinement_xfail.txt (one `path  # reason` per line).
A listed program that no longer diverges is reported as XPASS and fails the run, so the entry gets removed.

Usage:
  python3 tests/proof_soundness/tier_refinement.py              # check (run_all.sh step 12)
  python3 tests/proof_soundness/tier_refinement.py --full       # the whole corpus (several minutes)
  python3 tests/proof_soundness/tier_refinement.py --jobs 4 --files tests/test_core.fsc
"""

import argparse
import concurrent.futures
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Dict, List, Optional, Tuple

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))
XFAIL_FILE = os.path.join(ROOT, "tests", "proof_soundness", "tier_refinement_xfail.txt")

TIERS = ["off", "fast", "verified", "strict", "provenance", "tsan", "full"]
REF_TIER = "fast"
OPT = "-O2"
RUN_TIMEOUT = 30
# The eight-thread radix sort alone instruments hundreds of millions of memory
# accesses. On small runners the workers also contend for CPU time.
RACE_BENCH_TIMEOUT = 300
TRAP_RCS = (134, -6)

# Representative tests/ programs that run without input and finish quickly (relative to ROOT).
SUBSET = [
    "tests/test_core.fsc",
    "tests/test_full_lang.fsc",
    "tests/test_abi_generics.fsc",
    "tests/test_ir_opts.fsc",
    "tests/test_opt_switch_table_const.fsc",
    "tests/test_opt_cfg_threading_const.fsc",
    "tests/test_opt_const_skip_audit.fsc",
    "tests/test_mem_move_overlap.fsc",
    "tests/test_std_full.fsc",
    "tests/test_std_extended.fsc",
    "tests/test_std_f64_print.fsc",
    "tests/test_std_sync_try_edges.fsc",
    "tests/test_lang_codegen_edges.fsc",
    "tests/test_ra_pressure.fsc",
    "tests/lang/test_26_2_uncovered_features.fsc",
    "tests/lang/test_ergonomics_upgrades.fsc",
    "tests/lang/test_local_shadowing.fsc",
    "tests/opt/opt_aliasing_barriers.fsc",
    "tests/opt/opt_firing_gates.fsc",
    "tests/opt/opt_spec_range_invalidation.fsc",
    "tests/stdlib/test_collections_fmt_os_net.fsc",
    "tests/concurrency/test_atomics_and_iriw_litmus.fsc",
]

# Extra directories searched by --full (every .fsc whose fast build exits 0).
FULL_DIRS = ["tests", "tests/lang", "tests/opt", "tests/stdlib", "tests/concurrency", "tests/abi_codegen"]


def load_xfail() -> Dict[str, str]:
    out: Dict[str, str] = {}
    try:
        with open(XFAIL_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                path, _, why = line.partition("#")
                out[path.strip()] = why.strip()
    except OSError:
        pass
    return out


def adversary_clean() -> List[str]:
    files = []
    for p in sorted(glob.glob(os.path.join(ROOT, "tests", "mem_adversary", "*", "clean_*.fsc"))):
        files.append(os.path.relpath(p, ROOT))
    return files


def clean_corpus() -> List[str]:
    files = []
    for pat in ("tests/mem_clean_corpus/*.fsc", "tests/mem_clean_corpus/*/main.fsc"):
        for p in sorted(glob.glob(os.path.join(ROOT, pat))):
            files.append(os.path.relpath(p, ROOT))
    return files


def full_extra() -> List[str]:
    seen = set()
    files = []
    for d in FULL_DIRS:
        for p in sorted(glob.glob(os.path.join(ROOT, d, "*.fsc"))):
            rel = os.path.relpath(p, ROOT)
            base = os.path.basename(rel)
            # error-expectation fixtures and deliberate-trap programs are not clean programs
            if base.endswith("_err.fsc") or "trap" in base or "redteam" in base or "boundaries" in base:
                continue
            if rel not in seen:
                seen.add(rel)
                files.append(rel)
    return files


# Two reference timings can round to the same value by chance. Normalize only
# measured values, retaining the labels, checksums and test results in the digest.
METRIC_RE = re.compile(
    rb"(\b(?:time_ms|p50_us|p99_us|p999_us)=|SIMD ops \(4M floats\) completed in |"
    rb"Soak iterations completed in 1\.5s: )\d+(?:\.\d+)?(?=\s|$)"
)


def bench_entries() -> List[Tuple[str, List[str]]]:
    """benchmarks/suite programs with their per-benchmark --cpu flag (as check_elision_golden.py does)."""
    flags: Dict[str, List[str]] = {}
    try:
        with open(os.path.join(ROOT, "benchmarks", "suite", "manifest.json"), "r", encoding="utf-8") as f:
            for w in json.load(f).get("workloads", []):
                if w.get("arch") == "v3" and w.get("id"):
                    flags[f"benchmarks/suite/{w['id']}/bench.fsc"] = ["--cpu=x86-64-v3"]
    except (OSError, ValueError):
        pass
    out = []
    for p in sorted(glob.glob(os.path.join(ROOT, "benchmarks", "suite", "*", "bench.fsc"))):
        rel = os.path.relpath(p, ROOT)
        out.append((rel, flags.get(rel, [])))
    return out


def run_bin(binp: str, workdir: str, timeout: int) -> Tuple[str, str]:
    """Run a built binary. Returns (kind, digest): kind is 'ok:<rc>', 'trap' or 'sig:<n>'."""
    p = subprocess.run([binp], cwd=workdir, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=timeout)
    rc = p.returncode
    if rc in TRAP_RCS:
        return "trap", hashlib.sha256(p.stderr[-400:]).hexdigest()[:8] + ":" + p.stderr[-160:].decode("utf-8", "replace").replace("\n", " | ")
    if rc < 0:
        return f"sig:{-rc}", ""
    return f"ok:{rc}", hashlib.sha256(METRIC_RE.sub(rb"\1_", p.stdout)).hexdigest()[:12]


class Result:
    def __init__(self, rel: str):
        self.rel = rel
        self.status = "PASS"       # PASS, FAIL, SKIP, COMPILE-SKIP
        self.detail: List[str] = []
        self.tiers: Dict[str, Tuple[str, str]] = {}


def check_program(ficshc: str, rel: str, work_root: str, clean: bool, extra: Optional[List[str]] = None,
                  opts: Optional[List[str]] = None) -> Result:
    res = Result(rel)
    src = os.path.join(ROOT, rel)
    d = tempfile.mkdtemp(prefix="tr_", dir=work_root)
    combos = [(o, t) for o in (opts or [OPT]) for t in [REF_TIER] + [x for x in TIERS if x != REF_TIER]]
    try:
        for opt, tier in combos:
            key = f"{opt} {tier}" if opts and len(opts) > 1 else tier
            binp = os.path.join(d, "bin_" + opt.lstrip("-") + "_" + tier)
            cmd = [ficshc, "-I", ROOT, opt, f"--memory={tier}"] + (extra or []) + [src, "-o", binp]
            try:
                cp = subprocess.run(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
            except subprocess.TimeoutExpired:
                res.status = "FAIL"; res.detail.append(f"{key}: compile timeout"); return res
            if cp.returncode != 0:
                tail = cp.stderr.decode("utf-8", "replace").strip().splitlines()[-1:]
                if not res.tiers:
                    res.status = "COMPILE-SKIP"
                    res.detail.append(f"{key}: does not compile ({tail})")
                    return res
                # compiles in the reference build but not here: a static rejection that differs by tier
                res.status = "FAIL"
                res.detail.append(f"{key}: compile failed but the reference build compiled: {tail}")
                continue
            race_bench = rel.startswith("benchmarks/suite/") and tier in ("tsan", "full")
            timeout = RACE_BENCH_TIMEOUT if race_bench else RUN_TIMEOUT
            try:
                result = run_bin(binp, d, timeout)
                if not res.tiers:
                    repeat = run_bin(binp, d, timeout)
                    if result != repeat:
                        res.status = "SKIP"
                        res.detail.append(f"nondeterministic in the reference build: {result[0]}/{repeat[0]}")
                        return res
                res.tiers[key] = result
            except subprocess.TimeoutExpired:
                res.status = "FAIL"
                res.detail.append(f"{key}: run timed out after {timeout}s")
                return res
        # judge
        live = {t: v for t, v in res.tiers.items() if v[0] != "trap"}
        if clean:
            for t, v in res.tiers.items():
                if v[0] == "trap":
                    res.status = "FAIL"
                    res.detail.append(f"{t}: trapped on a clean program ({v[1].split(':', 1)[1][:120]})")
        kinds = {v for v in live.values()}
        if len(kinds) > 1:
            res.status = "FAIL"
            groups: Dict[Tuple[str, str], List[str]] = {}
            for t, v in live.items():
                groups.setdefault(v, []).append(t)
            msg = "; ".join(f"{','.join(ts)} -> {k[0]} out={k[1]}" for k, ts in groups.items())
            res.detail.append("non-trapping runs disagree: " + (msg if len(msg) < 400 else msg[:400] + " ..."))
        return res
    finally:
        shutil.rmtree(d, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="Tier-refinement oracle")
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    ap.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 4))
    ap.add_argument("--full", action="store_true", help="whole corpus (every tests/**/*.fsc that builds and exits 0)")
    ap.add_argument("--opts", default=OPT, help="comma-separated -O levels, all compared with each other (default -O2)")
    ap.add_argument("--bench", action="store_true", help="also run the benchmarks/suite programs")
    ap.add_argument("--files", nargs="*", help="run exactly these files (repo-relative)")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    if not os.access(args.ficshc, os.X_OK):
        print(f"error: compiler not found at {args.ficshc} (run ./build.sh first)", file=sys.stderr)
        return 2

    entries: List[Tuple[str, bool, List[str]]] = []   # (rel, clean?, extra flags); a clean program must not trap
    if args.files:
        entries = [(f, False, []) for f in args.files]
    else:
        adv = adversary_clean()
        cc = clean_corpus()
        entries += [(f, True, []) for f in adv + cc]
        entries += [(f, False, []) for f in SUBSET]
        if args.full:
            have = {e[0] for e in entries}
            entries += [(f, False, []) for f in full_extra() if f not in have]
        if args.bench:
            entries += [(f, False, fl) for f, fl in bench_entries()]
    # the clean corpus has deliberate warnings in 09; tier behaviour is what matters here
    xfail = load_xfail()

    work_root = tempfile.mkdtemp(prefix="tier_refinement.")
    results: List[Result] = []
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as ex:
            opts = [o.strip() for o in args.opts.split(",") if o.strip()]
            futs = [ex.submit(check_program, args.ficshc, rel, work_root, clean, extra, opts) for rel, clean, extra in entries]
            for f in futs:
                results.append(f.result())
    finally:
        shutil.rmtree(work_root, ignore_errors=True)

    opts = [o.strip() for o in args.opts.split(",") if o.strip()]
    bad = 0
    n_pass = n_skip = n_cskip = n_xfail = 0
    for r in results:
        known = xfail.get(r.rel)
        if r.status == "PASS":
            if known is not None:
                print(f"XPASS {r.rel}: no longer diverges; remove it from {os.path.relpath(XFAIL_FILE, ROOT)}")
                bad += 1
            else:
                n_pass += 1
        elif r.status == "FAIL":
            if known is not None:
                n_xfail += 1
                if args.verbose:
                    print(f"XFAIL {r.rel} ({known}): {'; '.join(r.detail)}")
            else:
                print(f"TIER-DIVERGENCE {r.rel}: {'; '.join(r.detail)}")
                bad += 1
        elif r.status == "SKIP":
            n_skip += 1
            if args.verbose:
                print(f"skip  {r.rel}: {'; '.join(r.detail)}")
        else:
            n_cskip += 1
            if args.verbose:
                print(f"skip  {r.rel}: {'; '.join(r.detail)}")
    total = len(results)
    summary = (f"Tier refinement: {n_pass} of {total} programs agree across {len(TIERS)} tiers x {len(opts)} opt level(s) "
               f"({n_xfail} known divergence(s), {n_skip} nondeterministic, {n_cskip} not buildable)")
    if bad:
        print(summary + f"; {bad} FAILED")
        return 1
    print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
