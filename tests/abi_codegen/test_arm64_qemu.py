#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
AArch64 Cross-Compile, ISA/Errata Audit, and Live QEMU User-Mode Execution Suite.

Cross-compiles core, optimizer, RA, stdlib, autovec, and MT litmus tests to
`aarch64-linux` under BOTH `--cpu=baseline` (strict ARMv8.0-A + Cortex-A53
errata 843419 & 835769) AND `--cpu=lse` (ARMv8.1-A LSE atomics), validates
every binary with `audit_binaries.py`, and executes them live under
`qemu-aarch64-static` (or `qemu-aarch64`) when installed (required in Linux CI).
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))
AUDITOR = os.path.join(ROOT, "tests", "tools", "audit_binaries.py")

ARM64_CASES = [
    ("tests/test_core.fsc", ["-O2", "--memory=fast"], 0, False, True),
    ("tests/lang/test_26_2_uncovered_features.fsc", ["-O2", "--memory=fast"], 0, False, True),
    ("tests/test_ir_opts.fsc", ["-O2", "--memory=fast"], 0, False, True),
    ("tests/test_autovec.fsc", ["-O2", "--memory=fast"], 0, False, True),
    ("tests/test_ra_pressure.fsc", ["-O2", "--memory=fast"], 0, False, True),
    ("tests/test_lang_codegen_edges.fsc", ["-O2", "--memory=fast"], 0, False, True),
    ("tests/test_mem_move_overlap.fsc", ["-O2", "--memory=strict"], 0, False, True),
    ("tests/test_std_full.fsc", ["-O2", "--memory=fast"], 0, False, True),
    ("tests/test_std_full.fsc", ["-O2", "--memory=strict"], 0, False, True),
    # QEMU TCG on x86-64 translates ARM64 STLR without mfence (known MTTCG store-buffering gap);
    # still compile + ISA/LSE-audit test_mt_litmus here, and execute it natively on Apple Silicon.
    ("tests/test_mt_litmus.fsc", ["-O2", "--memory=fast"], 0, True, False),
    ("tests/concurrency/test_atomics_and_iriw_litmus.fsc", ["-O2", "--memory=fast"], 0, True, True),
    ("tests/opt/opt_aliasing_barriers.fsc", ["-O2", "--memory=strict"], 0, False, True),
    ("tests/abi_codegen/test_ra_torture.fsc", ["-O2", "--memory=fast"], 0, False, True),
]

ARM64_TRAPS = [
    ("oob", "--memory=fast", "fn r(s: []i64, i: i64) -> i64 { return s[i] }\nfn main() -> i64 { var a: [4]i64; return r(a[0..4], 4) }\n"),
    ("uaf", "--memory=strict", "import std.mem\nfn main() -> i64 { let p = heap_alloc_zeroed(32); heap_free(p); return p[0] as i64 }\n"),
    ("prov", "--memory=provenance", "import std.mem\nfn main() -> i64 { let a = heap_alloc_zeroed(32); let b = heap_alloc_zeroed(32); let q = a + ((b as i64) - (a as i64)); let v = q[0] as i64; heap_free(a); heap_free(b); return v }\n"),
]


def run_cmd(cmd, timeout=45):
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "TIMEOUT"


def main() -> int:
    ap = argparse.ArgumentParser(description="AArch64 ISA Audit & QEMU Execution Suite")
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    ap.add_argument("--require-qemu", action="store_true")
    ap.add_argument("--require-tools", action="store_true")
    args = ap.parse_args()

    qemu = shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")
    if args.require_qemu and not qemu:
        print("FAIL: --require-qemu set but qemu-aarch64-static/qemu-aarch64 not found", file=sys.stderr)
        return 1
    qemu_cmd = [qemu] if qemu else []
    if qemu:
        sysroot = os.environ.get("QEMU_LD_PREFIX") or ("/usr/aarch64-linux-gnu" if os.path.isdir("/usr/aarch64-linux-gnu") else "")
        if sysroot:
            qemu_cmd.extend(["-L", sysroot])

    work = tempfile.mkdtemp(prefix="ficsh_arm64_")
    passes = 0
    fails = 0
    try:
        for rel, flags, want_rc, is_atomic, run_qemu in ARM64_CASES:
            src = os.path.join(ROOT, rel)
            if not os.path.isfile(src):
                continue
            for cpu in ("baseline", "lse"):
                outb = os.path.join(work, f"a64_{os.path.basename(rel)}_{cpu}")
                rc, _, err = run_cmd([args.ficshc, "-I", ROOT, "--target=aarch64-linux", f"--cpu={cpu}"] + flags + [src, "-o", outb])
                if rc != 0:
                    print(f"FAIL [ARM64-COMPILE {rel} {cpu}]: {err[:220]}")
                    fails += 1
                    continue
                # Structural ELF64 + ISA/errata audit
                acmd = [sys.executable, AUDITOR, "--elf", outb, "--expect-arch", "arm64", "--expect-pie", "--expect-align", "0x10000"]
                if args.require_tools:
                    acmd.append("--require-tools")
                if any(f in ("--memory=strict", "--memory=provenance", "--memory=full") for f in flags):
                    acmd.append("--allow-cfi-prefix")
                if cpu == "baseline":
                    acmd.extend(["--arm64-baseline", outb])
                else:
                    acmd.extend(["--arm64-lse", outb])
                    if is_atomic:
                        acmd.append("--expect-lse")
                rc, _, err = run_cmd(acmd)
                if rc != 0:
                    print(f"FAIL [ARM64-AUDIT {rel} {cpu}]: {err[:240]}")
                    fails += 1
                    continue
                passes += 1

                if qemu and run_qemu:
                    # Only run LSE binaries if QEMU supports ARMv8.1 LSE (QEMU default max CPU does)
                    rc, _, err = run_cmd(qemu_cmd + [outb], timeout=60)
                    if rc != want_rc:
                        print(f"FAIL [ARM64-QEMU {rel} {cpu}]: expected rc={want_rc}, got rc={rc} | {err[:200]}")
                        fails += 1
                    else:
                        passes += 1
                if os.path.exists(outb):
                    os.remove(outb)

        # Runtime trap verification under QEMU ARM64
        if qemu:
            for name, mflag, code in ARM64_TRAPS:
                tsrc = os.path.join(work, f"trap_{name}.fsc")
                tbin = os.path.join(work, f"trap_{name}")
                open(tsrc, "w").write(code)
                rc, _, err = run_cmd([args.ficshc, "-I", ROOT, "-O2", "--target=aarch64-linux", mflag, "--no-mem-audit", tsrc, "-o", tbin])
                if rc != 0:
                    print(f"FAIL [ARM64-TRAP-COMPILE {name}]: {err[:200]}")
                    fails += 1
                    continue
                rc, _, err = run_cmd(qemu_cmd + [tbin], timeout=20)
                if rc != 134:
                    print(f"FAIL [ARM64-TRAP-QEMU {name}]: expected rc=134, got rc={rc} | {err[:160]}")
                    fails += 1
                else:
                    passes += 1

        mode_tag = f"QEMU={os.path.basename(qemu)}" if qemu else "compile+audit-only (no qemu-aarch64)"
        print(f"=== AArch64 Audit & Execution Summary ({mode_tag}): {passes} passed, {fails} failed ===")
        return 1 if fails else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
