#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Pass-firing coverage telemetry verifier.

Compiles a curated corpus across -O2/-O3 and fast/strict with `--opt-report`,
aggregates every reported optimizer/RA/check-elision counter, and asserts that
every expected pass counter fires (> 0) so silent pass deactivation cannot hide.
"""

import argparse
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))

PATTERNS = {
    "mem2reg": (r"mem2reg promoted slots\s*:\s*(\d+)", 1),
    "const_fold": (r"const fold / CSE\s*:\s*(\d+)\s*/\s*(\d+)", 1),
    "cse": (r"const fold / CSE\s*:\s*(\d+)\s*/\s*(\d+)", 2),
    "copy_prop": (r"copy-prop / DCE kills\s*:\s*(\d+)\s*/\s*(\d+)", 1),
    "dce": (r"copy-prop / DCE kills\s*:\s*(\d+)\s*/\s*(\d+)", 2),
    "inlined": (r"inlined calls / SIB\s*:\s*(\d+)\s*/\s*(\d+)", 1),
    "sib": (r"inlined calls / SIB\s*:\s*(\d+)\s*/\s*(\d+)", 2),
    "licm": (r"LICM / div-lower\s*:\s*(\d+)\s*/\s*(\d+)", 1),
    "div_lower": (r"LICM / div-lower\s*:\s*(\d+)\s*/\s*(\d+)", 2),
    "unrolled": (r"unrolled / autovec\s*:\s*(\d+)\s*/\s*(\d+)", 1),
    "autovec": (r"unrolled / autovec\s*:\s*(\d+)\s*/\s*(\d+)", 2),
    "slp_f64x2": (r"SLP packs f64x2/v4\s*:\s*(\d+)\s*/\s*(\d+)", 1),
    "slp_v4": (r"SLP packs f64x2/v4\s*:\s*(\d+)\s*/\s*(\d+)", 2),
    "switch_tbl": (r"switch-tbl / cfg-thr\s*:\s*(\d+)\s*/\s*(\d+)", 1),
    "cfg_thr": (r"switch-tbl / cfg-thr\s*:\s*(\d+)\s*/\s*(\d+)", 2),
    "null_elim": (r"NullTrap emit/elim/hst\s*:\s*(\d+)\s*/\s*(\d+)\s*/\s*(\d+)", 2),
    "null_hst": (r"NullTrap emit/elim/hst\s*:\s*(\d+)\s*/\s*(\d+)\s*/\s*(\d+)", 3),
    "bounds_elim": (r"BoundsTr emit/elim/hst\s*:\s*(\d+)\s*/\s*(\d+)\s*/\s*(\d+)", 2),
    "memchk_combined": (r"MemCheck emit/combined\s*:\s*(\d+)\s*/\s*(\d+)", 2),
    "proof_elide_n": (r"Proof-elide n/b/m/a/u/r:\s*(\d+)/(\d+)/(\d+)/(\d+)/(\d+)/(\d+)", 1),
    "proof_elide_b": (r"Proof-elide n/b/m/a/u/r:\s*(\d+)/(\d+)/(\d+)/(\d+)/(\d+)/(\d+)", 2),
    "proof_elide_m": (r"Proof-elide n/b/m/a/u/r:\s*(\d+)/(\d+)/(\d+)/(\d+)/(\d+)/(\d+)", 3),
    "ra_gpr_spills": (r"RA GPR reg / spills\s*:\s*(\d+)\s*/\s*(\d+)", 2),
    "ra_xmm_spills": (r"RA XMM reg / spills\s*:\s*(\d+)\s*/\s*(\d+)", 2),
    "ra_coalesced": (r"RA coalesced moves\s*:\s*(\d+)", 1),
}

DEFAULT_RUNS = [
    ("tests/test_autovec.fsc", ["-O2", "--memory=strict"]),
    ("tests/test_ir_opts.fsc", ["-O3", "--memory=fast"]),
    ("tests/test_ra_pressure.fsc", ["-O2", "--memory=fast"]),
    ("tests/test_opt_switch_table_const.fsc", ["-O2", "--memory=fast"]),
    ("tests/test_strict_check_cost.fsc", ["-O2", "--memory=strict", "--no-mem-audit"]),
    ("benchmarks/bench_matmul.fsc", ["-O2", "--memory=fast"]),
    ("benchmarks/suite/04_nbody_f64/bench.fsc", ["-O2", "--memory=fast"]),
    ("benchmarks/suite/19_chacha20_stream/bench.fsc", ["-O2", "--memory=fast"]),
]


def parse_report(text: str) -> dict:
    out = {}
    for k, (pat, grp) in PATTERNS.items():
        m = re.search(pat, text)
        out[k] = int(m.group(grp)) if m else 0
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify all optimizer & RA pass counters fire non-zero")
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    ap.add_argument("files", nargs="*", help="Optional extra .fsc files to include")
    args = ap.parse_args()

    if not os.path.isfile(args.ficshc):
        print(f"error: ficshc not found at {args.ficshc}", file=sys.stderr)
        return 1

    runs = list(DEFAULT_RUNS)
    for f in args.files:
        runs.append((f, ["-O2", "--memory=strict"]))

    totals = {k: 0 for k in PATTERNS}
    work = tempfile.mkdtemp(prefix="ficsh_passcov_")
    try:
        for idx, (rel, flags) in enumerate(runs):
            src = rel if os.path.isabs(rel) else os.path.join(ROOT, rel)
            if not os.path.isfile(src):
                continue
            outb = os.path.join(work, f"p_{idx}")
            p = subprocess.run(
                [args.ficshc, "-I", ROOT, "--opt-report"] + flags + [src, "-o", outb],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=30,
            )
            if p.returncode != 0:
                print(f"FAIL [pass_coverage] compile {rel}: {p.stderr[:240]}", file=sys.stderr)
                return 1
            counts = parse_report(p.stdout + "\n" + p.stderr)
            for k, v in counts.items():
                totals[k] += v
    finally:
        for fn in os.listdir(work):
            os.remove(os.path.join(work, fn))
        os.rmdir(work)

    zeros = [k for k, v in totals.items() if v == 0]
    print("=== Optimizer & RA Pass-Firing Coverage ===")
    for k, v in totals.items():
        mark = "OK  " if v > 0 else "ZERO"
        print(f"  [{mark}] {k:<18} : {v}")
    if zeros:
        print(f"FAIL [pass_coverage]: zero-firing counters: {', '.join(zeros)}", file=sys.stderr)
        return 1
    print(f"ok: all {len(totals)}/{len(totals)} optimizer/RA/elision counters fired")
    return 0


if __name__ == "__main__":
    sys.exit(main())
