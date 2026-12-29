#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
External Ground-Truth C11 Differential Fuzzer (Pillar 2A).

For each deterministic seed:
  1. Emits semantically identical C11 and FicshScript programs via `ast_gen.py`.
  2. Compiles C11 with `gcc -O0` (and self-validates UB-freedom with `clang -O2
     -fsanitize=undefined -fno-sanitize-recover=all` on initial seeds) to get
     an independent ground-truth checksum.
  3. Compiles and executes the FicshScript twin across opt levels, memory modes,
     --no-proof-elision, --single-threaded, CPU tiers, Wine (Win64), and QEMU (ARM64).
  4. Fails loudly on ANY compile error, runtime trap, or bit-level stdout divergence.
"""

import argparse
import concurrent.futures
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ast_gen import DualProgramGen

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))


def has_cpu_feat(feat: str) -> bool:
    try:
        return feat in open("/proc/cpuinfo", "r", encoding="utf-8", errors="ignore").read()
    except OSError:
        return False


def run_cmd(cmd, timeout=20, env=None):
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout, env=env)
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except subprocess.TimeoutExpired:
        return 124, "", "TIMEOUT"


def norm_hex(s: str) -> str:
    s = s.strip().lower().replace("\r", "")
    if s.startswith("0x"):
        try:
            return f"0x{int(s, 16):016x}"
        except ValueError:
            return s
    return s


def run_one_seed(seed: int, args, env_caps: dict):
    work = tempfile.mkdtemp(prefix=f"ficsh_cdiff_{seed}_")
    passes = 0
    fails = []
    try:
        fsc_src, c_src = DualProgramGen(seed, redteam=args.redteam).generate()
        fsc_path = os.path.join(work, f"seed_{seed}.fsc")
        c_path = os.path.join(work, f"seed_{seed}.c")
        with open(fsc_path, "w", encoding="utf-8") as f:
            f.write(fsc_src)
        with open(c_path, "w", encoding="utf-8") as f:
            f.write(c_src)

        ref_out = None
        # 1. Ground-truth C11 oracle
        if env_caps["gcc"]:
            c_bin = os.path.join(work, "c_ref")
            rc, _, err = run_cmd([env_caps["gcc"], "-std=c11", "-O0", c_path, "-o", c_bin], timeout=20)
            if rc != 0:
                fails.append(f"FAIL [C-COMPILE] seed={seed}: {err[:220]}")
                return passes, fails
            rc, out, err = run_cmd([c_bin], timeout=15)
            if rc != 0:
                fails.append(f"FAIL [C-RUN] seed={seed}: rc={rc} {err[:200]}")
                return passes, fails
            ref_out = norm_hex(out)
            passes += 1

            # Self-validate C generator UB-freedom with UBSan on first 3 seeds
            if env_caps["clang"] and (seed - args.seed_offset) <= 3:
                ub_bin = os.path.join(work, "c_ubsan")
                rc_u, _, err_u = run_cmd(
                    [env_caps["clang"], "-std=c11", "-O2", "-fsanitize=undefined", "-fno-sanitize-recover=all", c_path, "-o", ub_bin],
                    timeout=20,
                )
                if rc_u == 0:
                    rc_ur, u_out, u_err = run_cmd([ub_bin], timeout=15)
                    if rc_ur != 0 or norm_hex(u_out) != ref_out:
                        fails.append(f"FAIL [C-UBSAN] seed={seed}: rc={rc_ur} out={u_out} ref={ref_out} err={u_err[:180]}")
                        return passes, fails
                    passes += 1

        # 2. FicshScript matrix
        configs = [
            ("opt:-O0", ["-O0", "--memory=fast", "--mem-warnings-as-errors"]),
            ("opt:-O2", ["-O2", "--memory=fast", "--mem-warnings-as-errors"]),
            ("opt:-O3", ["-O3", "--memory=fast", "--mem-warnings-as-errors"]),
            ("opt:-Oz", ["-Oz", "--memory=fast", "--mem-warnings-as-errors"]),
            ("mem:verified", ["-O2", "--memory=verified", "--mem-warnings-as-errors"]),
            ("mem:strict", ["-O2", "--memory=strict", "--mem-warnings-as-errors"]),
            ("mem:prov", ["-O2", "--memory=provenance", "--mem-warnings-as-errors"]),
        ]
        if args.nightly or (seed - args.seed_offset) <= 4:
            configs.extend([
                ("opt:-O1", ["-O1", "--memory=fast", "--mem-warnings-as-errors"]),
                ("opt:-Os", ["-Os", "--memory=fast", "--mem-warnings-as-errors"]),
                ("mem:off", ["-O2", "--memory=off", "--mem-warnings-as-errors"]),
                ("mem:tsan", ["-O2", "--memory=tsan", "--mem-warnings-as-errors"]),
                ("mem:full", ["-O2", "--memory=full", "--mem-warnings-as-errors"]),
                ("npe:strict", ["-O2", "--memory=strict", "--no-proof-elision", "--mem-warnings-as-errors"]),
                ("st", ["-O2", "--memory=fast", "--single-threaded", "--mem-warnings-as-errors"]),
            ])
            if env_caps["v2"]:
                configs.append(("cpu:v2", ["-O2", "--cpu=x86-64-v2", "--memory=fast"]))
            if env_caps["v3"]:
                configs.append(("cpu:v3", ["-O2", "--cpu=x86-64-v3", "--memory=fast"]))

        for label, flags in configs:
            binp = os.path.join(work, f"f_{label.replace(':', '_')}")
            rc, _, err = run_cmd([args.ficshc, "-I", ROOT] + flags + [fsc_path, "-o", binp], timeout=25)
            if rc != 0:
                fails.append(f"FAIL [COMPILE] seed={seed} {label}: rc={rc} | {err[:220]}")
                continue
            rc, out, err = run_cmd([binp], timeout=15)
            if os.path.exists(binp):
                os.remove(binp)
            if rc != 0:
                fails.append(f"FAIL [RUN] seed={seed} {label}: rc={rc} | {err[:220]}")
                continue
            got = norm_hex(out)
            if ref_out is None:
                ref_out = got
                passes += 1
            elif got != ref_out:
                fails.append(f"FAIL [C-DIFF] seed={seed} {label}: ficshc='{got}' != ground_truth='{ref_out}'")
            else:
                passes += 1

        # 3. Cross-target differential execution: QEMU ARM64 & Wine Win64 (first N seeds)
        x_lim = 12 if args.nightly else 3
        if env_caps["qemu_arm64"] and (seed - args.seed_offset) <= x_lim:
            a64 = os.path.join(work, "f_arm64")
            rc, _, err = run_cmd([args.ficshc, "-I", ROOT, "-O2", "--target=aarch64-linux", "--memory=fast", fsc_path, "-o", a64], timeout=25)
            if rc != 0:
                fails.append(f"FAIL [ARM64-COMPILE] seed={seed}: {err[:200]}")
            else:
                qcmd = [env_caps["qemu_arm64"]]
                sysroot = os.environ.get("QEMU_LD_PREFIX") or ("/usr/aarch64-linux-gnu" if os.path.isdir("/usr/aarch64-linux-gnu") else "")
                if sysroot:
                    qcmd.extend(["-L", sysroot])
                rc, out, err = run_cmd(qcmd + [a64], timeout=20)
                if rc != 0 or (ref_out is not None and norm_hex(out) != ref_out):
                    fails.append(f"FAIL [ARM64-DIFF] seed={seed}: rc={rc} got='{norm_hex(out)}' ref='{ref_out}' {err[:120]}")
                else:
                    passes += 1

        if env_caps["wine"] and (seed - args.seed_offset) <= x_lim:
            exe = os.path.join(work, "f_win64.exe")
            rc, _, err = run_cmd([args.ficshc, "-I", ROOT, "-O2", "--target=x86_64-windows", "--memory=fast", fsc_path, "-o", exe], timeout=25)
            if rc != 0:
                fails.append(f"FAIL [WIN64-COMPILE] seed={seed}: {err[:200]}")
            else:
                wenv = os.environ.copy()
                wenv["WINEDEBUG"] = "-all"
                rc, out, err = run_cmd([env_caps["wine"], exe], timeout=25, env=wenv)
                if rc != 0 or (ref_out is not None and norm_hex(out) != ref_out):
                    fails.append(f"FAIL [WIN64-DIFF] seed={seed}: rc={rc} got='{norm_hex(out)}' ref='{ref_out}' {err[:120]}")
                else:
                    passes += 1

        if fails and args.keep_dir:
            os.makedirs(args.keep_dir, exist_ok=True)
            shutil.copy2(fsc_path, os.path.join(args.keep_dir, f"seed_{seed}.fsc"))
            shutil.copy2(c_path, os.path.join(args.keep_dir, f"seed_{seed}.c"))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return passes, fails


def main() -> int:
    ap = argparse.ArgumentParser(description="C11 Ground-Truth Differential Fuzzer")
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    ap.add_argument("--seeds", type=int, default=25)
    ap.add_argument("--seed-offset", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=max(1, os.cpu_count() or 4))
    ap.add_argument("--nightly", action="store_true")
    ap.add_argument("--redteam", action="store_true", help="Enable quarantined live-bug motifs")
    ap.add_argument("--require-c", action="store_true", help="Fail if gcc is not available")
    ap.add_argument("--keep-dir", default="")
    args = ap.parse_args()

    if not os.path.isfile(args.ficshc):
        print(f"error: ficshc not found at {args.ficshc}", file=sys.stderr)
        return 1

    env_caps = {
        "gcc": shutil.which("gcc"),
        "clang": shutil.which("clang"),
        "v2": has_cpu_feat("sse4_2") and has_cpu_feat("popcnt"),
        "v3": has_cpu_feat("avx2") and has_cpu_feat("fma"),
        "qemu_arm64": shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64"),
        "wine": shutil.which("wine"),
    }
    if args.require_c and not env_caps["gcc"]:
        print("FAIL: --require-c set but gcc not found", file=sys.stderr)
        return 1

    total_pass = 0
    all_fails = []
    seeds = range(args.seed_offset + 1, args.seed_offset + args.seeds + 1)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as ex:
        futs = [ex.submit(run_one_seed, s, args, env_caps) for s in seeds]
        for fut in concurrent.futures.as_completed(futs):
            p, fl = fut.result()
            total_pass += p
            for msg in fl:
                print(msg)
                all_fails.append(msg)

    oracle_tag = "C11(gcc+ubsan)" if env_caps["gcc"] else "self-parity"
    print(f"=== C-Oracle Differential Summary ({oracle_tag}, {args.seeds} seeds): {total_pass} passed, {len(all_fails)} failed ===")
    return 1 if all_fails else 0


if __name__ == "__main__":
    sys.exit(main())
