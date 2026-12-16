#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Compare two compilers on identical sources with caches and debug info off.

Run on an otherwise idle Linux x86-64 machine. stdout is a JSON report.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def measure(compiler, jobs, output):
    elapsed = 0
    peak_kib = 0
    for flags in jobs:
        start = time.perf_counter_ns()
        with subprocess.Popen([compiler, *flags, "-o", output], cwd=ROOT, stdout=subprocess.DEVNULL) as proc:
            # wait4 measures this invocation. RUSAGE_CHILDREN would retain
            # the largest compiler RSS seen in all earlier runs.
            _, status, usage = os.wait4(proc.pid, 0)
            proc.returncode = os.waitstatus_to_exitcode(status)
        elapsed += time.perf_counter_ns() - start
        if proc.returncode:
            raise subprocess.CalledProcessError(proc.returncode, proc.args)
        peak_kib = max(peak_kib, usage.ru_maxrss)
    return dict(wall_ms=elapsed / 1e6, peak_mib=peak_kib / 1024)


def compare(compilers, jobs, rounds, output):
    samples = {label: [] for label in compilers}
    for i in range(rounds + 2):
        labels = list(compilers)
        if i % 2:
            labels.reverse()
        for label in labels:
            result = measure(compilers[label], jobs, output)
            if i >= 2:
                samples[label].append(result)
    medians = {label: {k: statistics.median(s[k] for s in rows) for k in rows[0]}
               for label, rows in samples.items()}
    return dict(jobs=len(jobs), medians=medians, samples=samples)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--rounds", type=int, default=10)
    parser.add_argument("--cpu", type=int, help="pin both compilers to this logical CPU")
    args = parser.parse_args()
    if not sys.platform.startswith("linux") or platform.machine() != "x86_64":
        parser.error("the benchmark suite requires Linux x86-64")
    if args.rounds < 2 or args.rounds % 2:
        parser.error("choose an even number of rounds >= 2 to balance run order")
    if args.cpu is not None:
        os.sched_setaffinity(0, {args.cpu})
    binaries = {"baseline": args.baseline.resolve(), "candidate": args.candidate.resolve()}
    manifest = json.loads((ROOT / "benchmarks/suite/manifest.json").read_text())
    suite = []
    for workload in manifest["workloads"]:
        flags = ["-I", ".", "-O2", f"benchmarks/suite/{workload['id']}/bench.fsc"]
        if workload.get("arch") == "v3":
            flags.append("--cpu=x86-64-v3")
        suite.append(flags)
    report = dict(compiler_sha256={k: sha256(v) for k, v in binaries.items()}, cpu=args.cpu,
                  rounds=args.rounds, warmups=2, measurements={}, differing_binaries=[])
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "out"
        for label, jobs in [("build", [["-O2", "compiler/ficshc.fsc"]]),
                            ("check", [["--check", "compiler/ficshc.fsc"]]),
                            ("suite", suite)]:
            report["measurements"][label] = compare(binaries, jobs, args.rounds, out)
        for flags in suite:
            for mode in ("fast", "verified", "off"):
                hashes = []
                for cc in binaries.values():
                    subprocess.run([cc, *flags, "--memory=" + mode, "-o", out], cwd=ROOT, check=True,
                                   stdout=subprocess.DEVNULL)
                    hashes.append(sha256(out))
                if hashes[0] != hashes[1]:
                    report["differing_binaries"].append(dict(source=flags[3], mode=mode))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
