#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Toolchain, CLI, JSON Diagnostics, Module Isolation, Bundled std/ & Reproducibility Suite (Pillar 9).

Tests:
  1. --diagnostics=json during full compilation (not only --check) & flag-order checks
  2. Bundled `std/` auto-resolution when invoked completely outside the repo root (/tmp)
  3. Double-compile bit-for-bit SHA-256 reproducibility across ALL 6 targets (exe + --shared)
  4. Full x86-64 baseline ISA purity across core binaries via audit_binaries.py
  5. Tracked live CLI/module XFAILs:
     - C-05: --target=x86_64-windows --shared should be rejected cleanly
     - C-06: directory passed as source file should be rejected (EISDIR)
  6. (--nightly) stage2 == stage3 SHA-256 fixpoint across -O0, -O1, -O3, -Os, -Oz and --single-threaded
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))
AUDITOR = os.path.join(ROOT, "tests", "tools", "audit_binaries.py")

COMPILER_SRCS = [
    os.path.join(ROOT, "compiler", f)
    for f in [
        "common.fsc", "host_linux.fsc", "host_cpu_x64.fsc", "types.fsc", "lexer.fsc",
        "ir.fsc", "frontend_decl.fsc", "frontend_expr.fsc", "mem_audit.fsc", "mem_rt.fsc",
        "ir_opt.fsc", "ra_core.fsc", "enc_x64.fsc", "backend_x64.fsc", "enc_arm64.fsc",
        "backend_arm64.fsc", "emit_elf64.fsc", "emit_pe64.fsc", "sha256.fsc",
        "emit_macho64.fsc", "main.fsc",
    ]
]


def run_cmd(cmd, cwd=None, timeout=60):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=cwd, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description="FicshScript Toolchain & Reproducibility Suite")
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    ap.add_argument("--nightly", action="store_true")
    args = ap.parse_args()

    work = tempfile.mkdtemp(prefix="ficsh_tc_")
    passes = 0
    fails = 0
    xfails = 0

    def check(ok: bool, label: str, detail: str = ""):
        nonlocal passes, fails
        if ok:
            passes += 1
        else:
            fails += 1
            print(f"FAIL [{label}]: {detail}")

    def check_xfail(ok: bool, bug_id: str, label: str):
        nonlocal xfails, fails
        if ok:
            fails += 1
            print(f"XPASS [{bug_id} {label}]: live bug is now fixed! Promote to PASS.")
        else:
            xfails += 1

    try:
        # 1. --diagnostics=json during full compilation (without --check)
        bad_src = os.path.join(work, "bad_full.fsc")
        open(bad_src, "w").write("fn main() -> i64 { return missing_ident_xyz }\n")
        rc, out, _ = run_cmd([args.ficshc, "-O2", "--diagnostics=json", bad_src, "-o", os.path.join(work, "b.out")])
        ok_j = rc == 1 and bool(out.strip())
        if ok_j:
            try:
                obj = json.loads(out.strip().splitlines()[0])
                ok_j = obj.get("severity") == "error" and obj.get("near") == "missing_ident_xyz"
            except Exception:
                ok_j = False
        check(ok_j, "json_full_compile", f"rc={rc} out={out[:180]}")

        # 2. Bundled std/ auto-resolution OUTSIDE the repository root (/tmp)
        ext_dir = os.path.join(work, "outside_repo")
        os.makedirs(ext_dir)
        ext_src = os.path.join(ext_dir, "hello.fsc")
        ext_bin = os.path.join(ext_dir, "hello")
        open(ext_src, "w").write('import std.io\nimport std.mem\nfn main() -> i64 { let p = heap_alloc_zeroed(16); if p == null { return 1 }; heap_free(p); io_println("ok"); return 0 }\n')
        rc, _, err = run_cmd([args.ficshc, "-O2", ext_src, "-o", ext_bin], cwd=ext_dir)
        ok_ext = rc == 0
        if ok_ext:
            rc2, out2, _ = run_cmd([ext_bin], cwd=ext_dir)
            ok_ext = rc2 == 0 and out2.strip() == "ok"
        check(ok_ext, "std_autoresolve_outside_repo", f"rc={rc} err={err[:200]}")

        # 3. Double-compile bit-for-bit SHA-256 reproducibility across ALL 6 targets!
        rep_src = os.path.join(work, "repro.fsc")
        open(rep_src, "w").write("import std.mem\n@export fn add2(a: i64, b: i64) -> i64 { return a + b }\nfn main() -> i64 { let p = heap_alloc_zeroed(32); if p == null { return 1 }; heap_free(p); return add2(1, -1) }\n")
        repro_targets = [
            ("x86_64-linux", []),
            ("x86_64-linux", ["--shared"]),
            ("aarch64-linux", []),
            ("aarch64-linux", ["--shared"]),
            ("aarch64-android", ["-Oz"]),
            ("aarch64-android", ["--shared", "-Oz"]),
            ("x86_64-windows", []),
            ("aarch64-macos", ["--cpu=apple-m1"]),
            ("aarch64-macos", ["--cpu=apple-m1", "--shared"]),
            ("x86_64-macos", []),
            ("x86_64-macos", ["--shared"]),
        ]
        dir_a = os.path.join(work, "repro_a")
        dir_b = os.path.join(work, "repro_b")
        os.makedirs(dir_a)
        os.makedirs(dir_b)
        for idx, (tgt, extra) in enumerate(repro_targets):
            # Use identical basename in distinct directories so DT_SONAME / LC_ID_DYLIB match
            # while still proving parent build directory paths do not leak into emitted binaries.
            o1 = os.path.join(dir_a, f"repro_{idx}")
            o2 = os.path.join(dir_b, f"repro_{idx}")
            r1, _, e1 = run_cmd([args.ficshc, "-I", ROOT, "-O2", f"--target={tgt}"] + extra + [rep_src, "-o", o1])
            r2, _, e2 = run_cmd([args.ficshc, "-I", ROOT, "-O2", f"--target={tgt}"] + extra + [rep_src, "-o", o2])
            if r1 != 0 or r2 != 0:
                check(False, f"repro_{tgt}_{'_'.join(extra)}", f"r1={r1} r2={r2} {e1[:160]}")
            else:
                check(sha256_file(o1) == sha256_file(o2), f"repro_{tgt}_{'_'.join(extra)}", "SHA-256 mismatch")

        # 4. Complete x86-64 baseline ISA audit on build/ficshc & compiled test_std_full
        std_b = os.path.join(work, "std_base")
        rc, _, err = run_cmd([args.ficshc, "-I", ROOT, "-O2", "--cpu=baseline", os.path.join(ROOT, "tests/test_std_full.fsc"), "-o", std_b])
        check(rc == 0, "compile_std_baseline", err[:200])
        if rc == 0:
            rc_a, _, err_a = run_cmd([sys.executable, AUDITOR, "--x64-baseline", args.ficshc, std_b])
            check(rc_a == 0, "x64_baseline_full_isa_audit", err_a[:240])

        # 5. Live CLI/module XFAIL probes (C-05 Win64 --shared rejection, C-06 dir-as-source rejection)
        rc_ws, _, _ = run_cmd([args.ficshc, "-O2", "--target=x86_64-windows", "--shared", rep_src, "-o", os.path.join(work, "bad_win_shared.dll")])
        check_xfail(rc_ws == 1, "C-05", "win64_shared_rejected")

        rc_dir, _, _ = run_cmd([args.ficshc, "--check", ext_dir])
        check_xfail(rc_dir == 1, "C-06", "directory_input_rejected")

        # 6. Nightly: extended self-host stage2 == stage3 fixpoints (-O1, -O3, -Os, -Oz, --single-threaded)
        if args.nightly:
            for tag, fl in [
                ("O1", ["-O1", "--memory=fast"]),
                ("O3", ["-O3", "--memory=fast"]),
                ("Os", ["-Os", "--memory=fast"]),
                ("Oz", ["-Oz", "--memory=fast"]),
                ("ST", ["-O2", "--memory=fast", "--single-threaded"]),
            ]:
                s2 = os.path.join(work, f"s2_{tag}")
                s3 = os.path.join(work, f"s3_{tag}")
                r1, _, e1 = run_cmd([args.ficshc] + fl + COMPILER_SRCS + ["-o", s2], timeout=120)
                if r1 != 0:
                    check(False, f"selfhost_{tag}_s2", e1[:200])
                    continue
                r2, _, e2 = run_cmd([s2] + fl + COMPILER_SRCS + ["-o", s3], timeout=120)
                if r2 != 0:
                    check(False, f"selfhost_{tag}_s3", e2[:200])
                    continue
                check(sha256_file(s2) == sha256_file(s3), f"selfhost_fixpoint_{tag}", "s2 != s3")

        print(f"=== Toolchain & Reproducibility Summary: {passes} PASS, {fails} FAIL, {xfails} XFAIL ===")
        return 1 if fails else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
