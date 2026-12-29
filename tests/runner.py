#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Unified parallel tiered test harness for the FicshScript red-team test suite.

Features:
  - 4 execution tiers: smoke (<25s), pr (2-4m), nightly (15-30m), soak (continuous)
  - Declarative `// TEST:` directive tests across all pillars
  - Integrated orchestration of all standalone & legacy suites (zero orphaned suites)
  - XFAIL -> XPASS red-team scorecard tracking (auto-fails when a known bug is fixed)
  - Audit-ON proof-soundness oracle for every `KIND=trap` case: the primary trap run is compiled with
    `--no-mem-audit` (the auditor would reject many definite bugs), which also disables proof elision.
    So each (target, cpu, opt, mode) is compiled once more with the auditor ON (same flags, minus
    `--no-mem-audit`), letting PRF_* proofs delete runtime checks. That run must either fail to compile
    with a static memory-audit error ("static memory audit failed"; any other compile error FAILs) or
    exit with the expected trap code (134) for every ARGS set; otherwise the case FAILs with
    `AUDIT-ON-ESCAPE <mode> <case>` (an auditor proof elided the check that catches the bug).
    A known, tracked escape can be marked with `// TEST: AUDIT_ON_XFAIL=<id>` (XFAIL/XPASS as usual).
  - Strict tool verification (`--require-tools=...`, zero silent skips)
  - Per-process wall-time & exact peak RSS measurement via os.wait4
  - JUnit XML & JSON report emission
"""

import argparse
import concurrent.futures
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import datetime
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DEFAULT_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))

COMPILER_SRCS = ["compiler/ficshc.fsc"]

# Every NVIDIA compile in the GPU tests runs the backend's MIR verifier: a declarative case whose FLAGS name an NVIDIA
# target is compiled through this wrapper, which adds --debug-gpu=verify and drops the "[gpu-verify] ... ok" lines it
# caused (tests/gpu/gpu_env.sh installs the same wrapper for the scripts; FICSH_GPU_NV_VERIFY=0 turns both off).
NV_VERIFY_WRAPPER = os.path.join(ROOT, "tests", "gpu", "ficshc_nv_verify.sh")


def names_nvidia_target(flags: List[str]) -> bool:
    for i, f in enumerate(flags):
        if f.startswith("--gpu=") and "nvidia" in f:
            return True
        if f == "--gpu" and i + 1 < len(flags) and "nvidia" in flags[i + 1]:
            return True
    return False

DISCOVERY_PILLARS = [
    "lang",
    "opt",
    "mem_redteam",
    "abi_codegen",
    "concurrency",
    "stdlib",
    "toolchain",
    "regressions",
    "gpu",
]

ALL_OPTS = ["-O0", "-O1", "-O2", "-O3", "-Os", "-Oz"]
ALL_MODES = ["off", "fast", "verified", "strict", "provenance", "tsan", "full"]
CHECKED_MODES = ["fast", "verified", "strict", "provenance", "tsan", "full"]


@dataclass
class RunResult:
    rc: int
    stdout: str
    stderr: str
    elapsed_ms: float
    max_rss_kb: int


@dataclass
class CaseOutcome:
    name: str
    pillar: str
    status: str  # PASS, FAIL, XFAIL, XPASS, SKIP
    elapsed_ms: float
    max_rss_kb: int = 0
    xfail_id: str = ""
    detail: str = ""
    repro: str = ""


def has_cpu_feat(feat: str) -> bool:
    try:
        with open("/proc/cpuinfo", "r", encoding="utf-8", errors="ignore") as f:
            txt = f.read()
        return feat in txt
    except OSError:
        return False


HOST_HAS_V2 = has_cpu_feat("sse4_2") and has_cpu_feat("popcnt")
HOST_HAS_V3 = has_cpu_feat("avx2") and has_cpu_feat("fma")
HOST_QEMU_ARM64 = shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")
HOST_WINE = shutil.which("wine")


def run_proc(cmd: List[str], timeout: float = 30.0, env: Optional[Dict[str, str]] = None, cwd: Optional[str] = None) -> RunResult:
    """Execute subprocess and capture exact per-child peak RSS using os.wait4 on POSIX."""
    t0 = time.monotonic()
    p = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=cwd,
        env=env,
    )
    deadline = t0 + timeout
    max_rss_kb = 0
    timed_out = False
    out_b = b""
    err_b = b""

    # Read pipes while monitoring timeout via a helper thread/communicate fallback
    # Using os.wait4 directly after draining pipes safely avoids pipe deadlocks.
    def _drain(stream, bucket):
        try:
            bucket.append(stream.read())
        except Exception:
            pass

    import threading
    out_box: List[bytes] = []
    err_box: List[bytes] = []
    th_o = threading.Thread(target=_drain, args=(p.stdout, out_box), daemon=True)
    th_e = threading.Thread(target=_drain, args=(p.stderr, err_box), daemon=True)
    th_o.start()
    th_e.start()

    rc = 0
    while True:
        try:
            pid, status, rusage = os.wait4(p.pid, os.WNOHANG)
        except ChildProcessError:
            pid, status, rusage = p.pid, 0, None
        if pid != 0:
            if rusage is not None:
                max_rss_kb = int(rusage.ru_maxrss)
            if os.WIFEXITED(status):
                rc = os.WEXITSTATUS(status)
            elif os.WIFSIGNALED(status):
                rc = 128 + os.WTERMSIG(status)
            else:
                rc = 1
            break
        if time.monotonic() >= deadline:
            timed_out = True
            try:
                p.kill()
            except OSError:
                pass
            try:
                _, _, rusage = os.wait4(p.pid, 0)
                if rusage is not None:
                    max_rss_kb = int(rusage.ru_maxrss)
            except ChildProcessError:
                pass
            rc = 124
            break
        time.sleep(0.005)

    th_o.join(timeout=1.0)
    th_e.join(timeout=1.0)
    if p.stdout:
        p.stdout.close()
    if p.stderr:
        p.stderr.close()

    out_b = out_box[0] if out_box else b""
    err_b = err_box[0] if err_box else b""
    elapsed_ms = (time.monotonic() - t0) * 1000.0
    out_s = out_b.decode("utf-8", errors="replace")
    err_s = err_b.decode("utf-8", errors="replace")
    if timed_out:
        err_s = (err_s + "\nTIMEOUT").strip()
    return RunResult(rc=rc, stdout=out_s, stderr=err_s, elapsed_ms=elapsed_ms, max_rss_kb=max_rss_kb)


def parse_directives(path: str) -> Optional[Dict[str, str]]:
    """Extract `// TEST: KEY=VALUE` header directives from a .fsc file."""
    dirs: Dict[str, str] = {}
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for idx, line in enumerate(f):
            if idx > 80:
                break
            m = re.match(r"^\s*//\s*TEST:\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$", line)
            if m:
                dirs[m.group(1)] = m.group(2)
    return dirs if dirs else None


def match_spec(text: str, spec: str) -> bool:
    if not spec:
        return True
    if len(spec) >= 2 and spec.startswith("/") and spec.endswith("/"):
        return re.search(spec[1:-1], text, re.MULTILINE | re.DOTALL) is not None
    return spec in text


def expand_opts(spec: str, tier: str, exact: bool) -> List[str]:
    if not spec:
        return ["-O2"]
    if spec == "all":
        if exact or tier == "nightly":
            return list(ALL_OPTS)
        if tier == "smoke":
            return ["-O2"]
        return ["-O0", "-O2", "-O3", "-Oz"]
    opts = [x.strip() for x in spec.split(",") if x.strip()]
    if not exact and tier == "smoke" and len(opts) > 1:
        return ["-O2"] if "-O2" in opts else [opts[0]]
    return opts


def expand_modes(spec: str, tier: str, exact: bool) -> List[str]:
    if not spec:
        return ["fast"]
    if spec == "all":
        if exact or tier == "nightly":
            return list(ALL_MODES)
        if tier == "smoke":
            return ["fast", "strict"]
        return ["off", "fast", "verified", "strict", "provenance"]
    if spec == "checked":
        if exact or tier == "nightly":
            return list(CHECKED_MODES)
        if tier == "smoke":
            return ["fast", "strict"]
        return ["fast", "verified", "strict", "provenance", "tsan", "full"]
    modes = [x.strip() for x in spec.split(",") if x.strip()]
    if not exact and tier == "smoke" and len(modes) > 2:
        return [m for m in ("fast", "strict") if m in modes] or [modes[0]]
    return modes


def cpu_can_execute(cpu: str) -> bool:
    if cpu in ("baseline", "native"):
        return True
    if cpu == "x86-64-v2":
        return HOST_HAS_V2
    if cpu == "x86-64-v3":
        return HOST_HAS_V3
    return False


def run_declarative_test(
    src_path: str,
    rel_path: str,
    pillar: str,
    dirs: Dict[str, str],
    ficshc: str,
    strict_ficshc: Optional[str],
    tier: str,
    work_root: str,
    require_tools: bool,
) -> CaseOutcome:
    t0 = time.monotonic()
    xfail_id = dirs.get("XFAIL", "").strip()
    xfail_key = "XFAIL"
    kind = dirs.get("KIND", "run").strip()
    timeout = float(dirs.get("TIMEOUT", "25"))
    exact_opts = dirs.get("OPTS_EXACT", "0") == "1"
    exact_modes = dirs.get("MODES_EXACT", "0") == "1"
    opts = expand_opts(dirs.get("OPTS", ""), tier, exact_opts)
    modes = expand_modes(dirs.get("MODES", ""), tier, exact_modes)
    cpus = [c.strip() for c in dirs.get("CPUS", "baseline").split(",") if c.strip()]
    targets = [t.strip() for t in dirs.get("TARGETS", "x86_64-linux").split(",") if t.strip()]
    extra_flags = shlex.split(dirs.get("FLAGS", ""))
    arg_sets_raw = dirs.get("ARGS", "")
    arg_sets = [shlex.split(s) for s in arg_sets_raw.split(";")] if arg_sets_raw else [[]]
    no_elide = dirs.get("NO_ELIDE", "0") == "1"
    diff_stdout = dirs.get("DIFF_STDOUT", "0") == "1"
    audit_isa = dirs.get("AUDIT_ISA", "").strip()
    expect_stdout = dirs.get("EXPECT_STDOUT", "")
    expect_stderr = dirs.get("EXPECT_STDERR", "")
    expect_ir = dirs.get("EXPECT_IR", "")
    forbid_ir = dirs.get("FORBID_IR", "")
    expect_opt_rpt = dirs.get("EXPECT_OPT_REPORT", "")
    # EXPECT_OPT_REPORT_<MODE> (e.g. EXPECT_OPT_REPORT_STRICT) replaces EXPECT_OPT_REPORT for that memory mode only
    expect_opt_rpt_mode = {k[len("EXPECT_OPT_REPORT_"):].lower(): v for k, v in dirs.items() if k.startswith("EXPECT_OPT_REPORT_")}
    use_strict_comp = dirs.get("USE_STRICT_COMPILER", "0") == "1"
    max_rss = 0

    compiler = strict_ficshc if (use_strict_comp and strict_ficshc) else ficshc
    if (compiler == ficshc and os.environ.get("FICSH_GPU_NV_VERIFY", "1") != "0" and os.environ.get("FICSHC_REAL")
            and names_nvidia_target(extra_flags)):
        compiler = NV_VERIFY_WRAPPER
    case_dir = tempfile.mkdtemp(prefix="case_", dir=work_root)

    def finish(ok: bool, detail: str = "", repro: str = "", skipped: bool = False) -> CaseOutcome:
        dt = (time.monotonic() - t0) * 1000.0
        shutil.rmtree(case_dir, ignore_errors=True)
        if skipped:
            return CaseOutcome(rel_path, pillar, "SKIP", dt, max_rss, xfail_id, detail, repro)
        if xfail_id:
            if ok:
                return CaseOutcome(
                    rel_path, pillar, "XPASS", dt, max_rss, xfail_id,
                    f"Bug {xfail_id} now PASSES! Remove {xfail_key}={xfail_id} to lock regression.",
                    repro,
                )
            return CaseOutcome(rel_path, pillar, "XFAIL", dt, max_rss, xfail_id, detail, repro)
        return CaseOutcome(rel_path, pillar, "PASS" if ok else "FAIL", dt, max_rss, "", detail, repro)

    def exec_cmd_for(tgt: str, cpu: str, binp: str) -> Optional[Tuple[List[str], Dict[str, str]]]:
        """Execution prefix and env for a built binary, or None when this host cannot run it."""
        exec_env = os.environ.copy()
        if tgt == "x86_64-linux":
            if not cpu_can_execute(cpu):
                return None
            return [binp], exec_env
        if tgt == "aarch64-linux":
            if not HOST_QEMU_ARM64:
                return None
            sysroot = os.environ.get("QEMU_LD_PREFIX") or ("/usr/aarch64-linux-gnu" if os.path.isdir("/usr/aarch64-linux-gnu") else "")
            return ([HOST_QEMU_ARM64, "-L", sysroot, binp] if sysroot else [HOST_QEMU_ARM64, binp]), exec_env
        if tgt == "x86_64-windows":
            if not HOST_WINE:
                return None
            exec_env["WINEDEBUG"] = "-all"
            return [HOST_WINE, binp], exec_env
        return None

    try:
        # Handle check_json
        if kind == "check_json":
            want_rc = int(dirs.get("EXPECT_EXIT", "1"))
            cmd = [compiler, "-I", ROOT, "--check", "--diagnostics=json"] + extra_flags + [src_path]
            r = run_proc(cmd, timeout=timeout)
            max_rss = max(max_rss, r.max_rss_kb)
            if r.rc != want_rc:
                return finish(False, f"expected rc={want_rc}, got rc={r.rc}: {(r.stdout + r.stderr)[:240]}", " ".join(cmd))
            lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
            for i, ln in enumerate(lines, 1):
                try:
                    obj = json.loads(ln)
                except Exception as e:
                    return finish(False, f"invalid JSON on line {i}: {e}: {ln[:160]}", " ".join(cmd))
                for req in ("severity", "code", "file", "line", "col", "endLine", "endCol", "message"):
                    if req not in obj:
                        return finish(False, f"missing JSON field '{req}' in {obj}", " ".join(cmd))
            if expect_stdout and not match_spec(r.stdout, expect_stdout):
                return finish(False, f"JSON stdout did not match {expect_stdout}: {r.stdout[:240]}", " ".join(cmd))
            return finish(True)

        # Handle compile_err / audit_err / audit_warn
        if kind in ("compile_err", "audit_err", "audit_warn"):
            outb = os.path.join(case_dir, "out.bin")
            if kind == "audit_warn":
                # Default compile must succeed with warning; --mem-warnings-as-errors must fail with rc=1
                c1 = [compiler, "-I", ROOT, "-O2"] + extra_flags + [src_path, "-o", outb]
                r1 = run_proc(c1, timeout=timeout)
                max_rss = max(max_rss, r1.max_rss_kb)
                if r1.rc != 0:
                    return finish(False, f"audit_warn default compile failed rc={r1.rc}: {r1.stderr[:240]}", " ".join(c1))
                c2 = [compiler, "-I", ROOT, "-O2", "--mem-warnings-as-errors"] + extra_flags + [src_path, "-o", outb]
                r2 = run_proc(c2, timeout=timeout)
                max_rss = max(max_rss, r2.max_rss_kb)
                if r2.rc != 1:
                    return finish(False, f"audit_warn --mem-warnings-as-errors expected rc=1, got {r2.rc}: {r2.stderr[:240]}", " ".join(c2))
                if expect_stderr and not match_spec(r2.stderr + r2.stdout, expect_stderr):
                    return finish(False, f"stderr did not match {expect_stderr}: {r2.stderr[:240]}", " ".join(c2))
                return finish(True)

            want_rc = int(dirs.get("EXPECT_EXIT", "1"))
            for opt in opts:
                for tgt in targets:
                    c = [compiler, "-I", ROOT, opt]
                    if tgt != "x86_64-linux":
                        c.append(f"--target={tgt}")
                    c.extend(extra_flags)
                    c.extend([src_path, "-o", outb])
                    r = run_proc(c, timeout=timeout)
                    max_rss = max(max_rss, r.max_rss_kb)
                    if r.rc != want_rc:
                        return finish(False, f"[{opt} {tgt}] expected rc={want_rc}, got rc={r.rc}: {(r.stderr + r.stdout)[:240]}", " ".join(c))
                    if expect_stderr and not match_spec(r.stderr + r.stdout, expect_stderr):
                        return finish(False, f"[{opt} {tgt}] stderr mismatch (want {expect_stderr}): {r.stderr[:240]}", " ".join(c))
            return finish(True)

        # Handle run / trap / compile_only / ir_check
        default_exit = 134 if kind == "trap" else 0
        want_exit = int(dirs.get("EXPECT_EXIT", str(default_exit)))
        ref_stdout: Optional[str] = None
        run_idx = 0
        executed_any = False
        skipped_targets: set = set()

        for tgt in targets:
            for cpu in cpus:
                for opt in opts:
                    for mode in modes:
                        npe_variants = [False, True] if (no_elide and mode in ("strict", "provenance", "full")) else [False]
                        for npe in npe_variants:
                            run_idx += 1
                            binp = os.path.join(case_dir, f"b_{run_idx}")
                            c = [compiler, "-I", ROOT, opt, f"--memory={mode}"]
                            if tgt != "x86_64-linux":
                                c.append(f"--target={tgt}")
                            if cpu != "baseline":
                                c.append(f"--cpu={cpu}")
                            if kind == "trap" and "--no-mem-audit" not in extra_flags:
                                c.append("--no-mem-audit")
                            if npe:
                                c.append("--no-proof-elision")
                            if kind == "ir_check":
                                if expect_ir or forbid_ir:
                                    c.append("--dump-ir=post")
                                if expect_opt_rpt or mode in expect_opt_rpt_mode:
                                    c.append("--opt-report")
                            c.extend(extra_flags)
                            c.extend([src_path, "-o", binp])

                            rc_c = run_proc(c, timeout=timeout)
                            max_rss = max(max_rss, rc_c.max_rss_kb)
                            if rc_c.rc != 0:
                                return finish(False, f"COMPILE [{tgt} {cpu} {opt} {mode}] rc={rc_c.rc}: {(rc_c.stderr + rc_c.stdout)[:260]}", " ".join(c))

                            comp_out = rc_c.stdout + "\n" + rc_c.stderr
                            if expect_ir and not match_spec(comp_out, expect_ir):
                                return finish(False, f"IR_CHECK [{opt} {mode}] missing {expect_ir}", " ".join(c))
                            if forbid_ir and match_spec(comp_out, forbid_ir):
                                return finish(False, f"IR_CHECK [{opt} {mode}] forbidden pattern matched: {forbid_ir}", " ".join(c))
                            opt_rpt_spec = expect_opt_rpt_mode.get(mode, expect_opt_rpt)
                            if opt_rpt_spec and not match_spec(comp_out, opt_rpt_spec):
                                return finish(False, f"OPT_REPORT [{opt} {mode}] missing {opt_rpt_spec}", " ".join(c))

                            if audit_isa:
                                audit_cmd = [sys.executable, os.path.join(ROOT, "tests", "tools", "audit_binaries.py")]
                                if require_tools:
                                    audit_cmd.append("--require-tools")
                                audit_cmd.extend([f"--{audit_isa}", binp])
                                ra = run_proc(audit_cmd, timeout=30)
                                if ra.rc != 0:
                                    return finish(False, f"ISA_AUDIT [{audit_isa}]: {ra.stderr[:240]}", " ".join(audit_cmd))

                            if kind == "compile_only":
                                continue

                            # Determine execution command for target
                            exec_cmd = exec_cmd_for(tgt, cpu, binp)
                            if exec_cmd is None:
                                skipped_targets.add(f"{tgt}/{cpu}")
                                if os.path.exists(binp):
                                    os.remove(binp)
                                continue
                            executed_any = True
                            exec_prefix, exec_env = exec_cmd

                            for argv in arg_sets:
                                rr = run_proc(exec_prefix + argv, timeout=timeout, env=exec_env)
                                max_rss = max(max_rss, rr.max_rss_kb)
                                if rr.rc != want_exit:
                                    return finish(
                                        False,
                                        f"RUN [{tgt} {cpu} {opt} {mode}{' npe' if npe else ''} args={argv}] expected exit {want_exit}, got {rr.rc}: {(rr.stderr + rr.stdout)[:240]}",
                                        " ".join(c),
                                    )
                                norm_out = rr.stdout.replace("\r\n", "\n")
                                if expect_stdout and not match_spec(norm_out, expect_stdout):
                                    return finish(
                                        False,
                                        f"STDOUT [{tgt} {cpu} {opt} {mode}] mismatch: got '{norm_out[:120]}', want {expect_stdout}",
                                        " ".join(c),
                                    )
                                if expect_stderr and not match_spec(rr.stderr + "\n" + norm_out, expect_stderr):
                                    return finish(
                                        False,
                                        f"STDERR [{tgt} {cpu} {opt} {mode}] mismatch: got '{(rr.stderr + norm_out)[:180]}', want {expect_stderr}",
                                        " ".join(c),
                                    )
                                if diff_stdout and len(arg_sets) == 1:
                                    if ref_stdout is None:
                                        ref_stdout = norm_out
                                    elif norm_out != ref_stdout:
                                        return finish(
                                            False,
                                            f"DIFF_STDOUT [{tgt} {cpu} {opt} {mode}]: '{norm_out[:100]}' != ref '{ref_stdout[:100]}'",
                                            " ".join(c),
                                        )
                            if os.path.exists(binp):
                                os.remove(binp)

        # Audit-ON proof-soundness oracle (see module docstring): the runs above used --no-mem-audit, which
        # also turns proof elision off. Rebuild with the auditor ON so its PRF_* proofs delete checks; the
        # result must be a static memory-audit rejection or the same trap. Every escape is collected.
        if kind == "trap":
            ao_xfail_id = dirs.get("AUDIT_ON_XFAIL", "").strip()
            ao_flags = [fl for fl in extra_flags if fl != "--no-mem-audit"]
            ao_escapes: List[str] = []
            ao_repro = ""
            for tgt in targets:
                for cpu in cpus:
                    for opt in opts:
                        for mode in modes:
                            run_idx += 1
                            binp = os.path.join(case_dir, f"b_{run_idx}")
                            c = [compiler, "-I", ROOT, opt, f"--memory={mode}"]
                            if tgt != "x86_64-linux":
                                c.append(f"--target={tgt}")
                            if cpu != "baseline":
                                c.append(f"--cpu={cpu}")
                            c.extend(ao_flags)
                            c.extend([src_path, "-o", binp])
                            rc_c = run_proc(c, timeout=timeout)
                            max_rss = max(max_rss, rc_c.max_rss_kb)
                            comp_out = rc_c.stderr + rc_c.stdout
                            if rc_c.rc != 0:
                                if "static memory audit failed" in comp_out:
                                    continue  # bug caught statically by the auditor
                                return finish(False, f"AUDIT-ON-COMPILE [{tgt} {cpu} {opt} {mode}] rc={rc_c.rc} without a static memory-audit error: {comp_out[:260]}", " ".join(c))
                            exec_cmd = exec_cmd_for(tgt, cpu, binp)
                            if exec_cmd is None:
                                skipped_targets.add(f"{tgt}/{cpu}")
                                if os.path.exists(binp):
                                    os.remove(binp)
                                continue
                            executed_any = True
                            exec_prefix, exec_env = exec_cmd
                            for argv in arg_sets:
                                rr = run_proc(exec_prefix + argv, timeout=timeout, env=exec_env)
                                max_rss = max(max_rss, rr.max_rss_kb)
                                if rr.rc != want_exit:
                                    ao_escapes.append(
                                        f"AUDIT-ON-ESCAPE {mode} {rel_path} [{tgt} {cpu} {opt} args={argv}] expected exit {want_exit}, got {rr.rc}: {(rr.stderr + rr.stdout)[:160]}"
                                    )
                                    ao_repro = ao_repro or " ".join(c)
                            if os.path.exists(binp):
                                os.remove(binp)
            if ao_xfail_id:
                xfail_id, xfail_key = ao_xfail_id, "AUDIT_ON_XFAIL"
            if ao_escapes:
                return finish(False, " | ".join(ao_escapes), ao_repro)
        if kind in ("run", "trap") and not executed_any and skipped_targets:
            return finish(True, detail=f"execution unavailable for {', '.join(sorted(skipped_targets))}", skipped=True)
        return finish(True)
    except Exception as e:
        return finish(False, f"runner exception: {e}")


def discover_declarative_tests(pillars_filter: Optional[set], tier: str, name_filter: str, kind_filter: Optional[set] = None) -> List[Tuple[str, str, str, Dict[str, str]]]:
    found = []
    for pillar in DISCOVERY_PILLARS:
        if pillars_filter and pillar not in pillars_filter:
            continue
        pdir = os.path.join(ROOT, "tests", pillar)
        if not os.path.isdir(pdir):
            continue
        for dp, _, fns in os.walk(pdir):
            for fn in sorted(fns):
                if not fn.endswith(".fsc"):
                    continue
                full = os.path.join(dp, fn)
                rel = os.path.relpath(full, ROOT)
                if name_filter and name_filter not in rel:
                    continue
                dirs = parse_directives(full)
                if not dirs:
                    continue
                tiers = {t.strip() for t in dirs.get("TIERS", "pr,nightly").split(",") if t.strip()}
                if tier != "soak" and tier not in tiers:
                    continue
                if kind_filter and dirs.get("KIND", "run").strip() not in kind_filter:
                    continue
                found.append((full, rel, pillar, dirs))
    return found


def build_strict_compiler(ficshc: str, out_path: str) -> Tuple[bool, str]:
    cmd = [ficshc, "-O2", "--memory=strict", "--mem-warnings-as-errors"] + [os.path.join(ROOT, s) for s in COMPILER_SRCS] + ["-o", out_path]
    r = run_proc(cmd, timeout=90)
    return r.rc == 0, (r.stderr + r.stdout)[:400]


def registered_suites(tier: str, ficshc: str, strict_ficshc: Optional[str], jobs: int, require_tools: bool, req_tools_csv: str = "", seed_offset: int = 0) -> List[Tuple[str, str, List[str], float]]:
    """Return list of (name, pillar, cmd, timeout_sec) for integrated scripts & Python fuzzers."""
    suites: List[Tuple[str, str, List[str], float]] = []
    py = sys.executable

    def add_if_exists(name: str, pillar: str, script_rel: str, extra: List[str], timeout: float):
        full = os.path.join(ROOT, script_rel)
        if not os.path.isfile(full):
            return
        cmd = [py, full] + extra if script_rel.endswith(".py") else [full] + extra
        suites.append((name, pillar, cmd, timeout))

    if tier == "smoke":
        add_if_exists("diagnostics_json", "toolchain", "tests/test_diagnostics.sh", [], 60)
        add_if_exists("pass_coverage", "opt", "tests/tools/pass_coverage.py", ["--ficshc", ficshc], 60)
        add_if_exists("fuzz_c_diff_smoke", "diff", "tests/diff/fuzz_c_diff.py", ["--ficshc", ficshc, "--seeds", "6", "--jobs", str(min(jobs, 4))], 120)
        add_if_exists("fuzz_compiler_chaos_smoke", "fuzz", "tests/fuzz/fuzz_compiler_chaos.py", ["--ficshc", ficshc, "--mutations", "60"] + (["--strict-ficshc", strict_ficshc] if strict_ficshc else []), 120)
        return suites

    # PR & Nightly integrated suites (zero orphaned suites!)
    is_nightly = tier == "nightly"
    diff_seeds = "150" if is_nightly else "25"
    emi_seeds = "60" if is_nightly else "12"
    crash_muts = "2000" if is_nightly else "300"

    # Pillar: toolchain
    add_if_exists("limits_and_fixes", "toolchain", "tests/test_limits_and_fixes.sh", [], 180)
    add_if_exists("source_ext", "toolchain", "tests/test_source_ext.sh", [], 60)
    add_if_exists("diagnostics_json", "toolchain", "tests/test_diagnostics.sh", [], 90)
    add_if_exists("name_resolution", "toolchain", "tests/name_resolution/run_name_resolution.sh", [ficshc], 300)
    add_if_exists("fuzz_errors_legacy", "toolchain", "tests/test_fuzz_errors.sh", [], 90)
    add_if_exists("cli_and_matrix", "toolchain", "tests/test_cli_and_matrix.sh", [], 600)
    add_if_exists("toolchain_matrix", "toolchain", "tests/toolchain/test_toolchain_matrix.py", ["--ficshc", ficshc] + (["--nightly"] if is_nightly else []), 300)
    add_if_exists("pass_coverage", "opt", "tests/tools/pass_coverage.py", ["--ficshc", ficshc], 90)

    # Pillar: mem_adversary + clean corpus + boundaries
    add_if_exists("mem_audit", "mem_adversary", "tests/test_mem_audit.sh", [], 90)
    add_if_exists("mem_rt", "mem_adversary", "tests/test_mem_rt.sh", [], 120)
    add_if_exists("strict_check_cost", "mem_adversary", "tests/test_strict_check_cost.sh", [], 180)
    add_if_exists("strict_record_table", "mem_adversary", "tests/test_strict_record_table.sh", [], 240)
    add_if_exists("mem_boundaries", "mem_adversary", "tests/test_mem_boundaries.sh", [], 240)
    add_if_exists("mem_clean_corpus", "mem_clean_corpus", "tests/mem_clean_corpus/run_clean_corpus.sh", [], 240)
    adv_args = ["--jobs=" + str(jobs)] + (["--full-matrix"] if is_nightly else [])
    add_if_exists("mem_adversary_235", "mem_adversary", "tests/mem_adversary/run_adversary.sh", adv_args, 600)
    add_if_exists("fuzz_audit_wrap", "mem_adversary", "tests/proof_soundness/fuzz_audit_wrap.py",
                  ["--ficshc", ficshc, "--seeds", "3000" if is_nightly else "300", "--seed-offset", str(1 + seed_offset), "--jobs", str(min(jobs, 4))], 600)

    add_if_exists("fuzz_stale_views", "mem_adversary", "tests/stale_views/gen_stale_views.py",
                  [ficshc, "--count", "2000" if is_nightly else "200", "--seed", str(1 + seed_offset)], 600)
    add_if_exists("fuzz_proof_oracle", "mem_adversary", "tests/proof_soundness/fuzz_proof_oracle.py",
                  ["--ficshc", ficshc, "--seeds", "3000" if is_nightly else "300",
                   "--seed-offset", str(seed_offset),
                   "--tiers", "fast,verified" if is_nightly else "fast",
                   "--opts", "0,2" if is_nightly else "2",
                   "--jobs", str(min(jobs, 4))], 900 if is_nightly else 300)
    add_if_exists("fuzz_vm_checks", "mem_adversary", "tests/proof_soundness/fuzz_vm_checks.py",
                  ["--ficshc", ficshc,
                   "--clean-scripts", "600" if is_nightly else "100",
                   "--scripts", "1200" if is_nightly else "200",
                   "--seed-offset", str(seed_offset),
                   "--tiers", "verified,strict", "--opts", "2,3",
                   "--jobs", str(min(jobs, 4))], 300)
    if is_nightly:
        add_if_exists("fuzz_vm_checks_mt", "concurrency", "tests/proof_soundness/fuzz_vm_checks.py",
                      ["--ficshc", ficshc, "--mt", "--clean-scripts", "150", "--scripts", "300",
                       "--seed-offset", str(seed_offset),
                       "--tiers", "verified,strict", "--opts", "2,3",
                       "--jobs", str(min(jobs, 4))], 300)

    # Pillar: mem_stress (S1-S6)
    stress_args = ["--deep"] if is_nightly else []
    add_if_exists("mem_stress_s1_s6", "mem_stress", "tests/mem_stress/run_stress.sh", stress_args, 600)

    # Pillar: diff (C-oracle differential + EMI metamorphic)
    add_if_exists(
        "fuzz_c_diff",
        "diff",
        "tests/diff/fuzz_c_diff.py",
        ["--ficshc", ficshc, "--seeds", diff_seeds, "--seed-offset", str(seed_offset), "--jobs", str(jobs)] + (["--nightly"] if is_nightly else []) + (["--require-c"] if require_tools else []),
        600,
    )
    add_if_exists(
        "fuzz_emi",
        "diff",
        "tests/diff/fuzz_emi.py",
        ["--ficshc", ficshc, "--seeds", emi_seeds, "--seed-offset", str(seed_offset), "--jobs", str(jobs)] + (["--nightly"] if is_nightly else []),
        400,
    )
    add_if_exists(
        "fuzz_interleave",
        "diff",
        "tests/diff/fuzz_interleave.py",
        ["--ficshc", ficshc, "--seeds", "300" if is_nightly else "60", "--seed-offset", str(seed_offset), "--jobs", str(min(jobs, 8))],
        400,
    )

    add_if_exists(
        "fuzz_loop_carry",
        "diff",
        "tests/diff/fuzz_loop_carry.py",
        ["--ficshc", ficshc, "--seeds", "400" if is_nightly else "60", "--seed-offset", str(seed_offset), "--jobs", str(min(jobs, 8))] + (["--all"] if is_nightly else []),
        900 if is_nightly else 400,
    )
    add_if_exists(
        "const_f64_oracle",
        "diff",
        "tests/diff/const_f64_oracle.py",
        ["--ficshc", ficshc, "--count", "500" if is_nightly else "200", "--seed-offset", str(seed_offset)],
        60,
    )
    add_if_exists(
        "fuzz_fpedge",
        "diff",
        "tests/diff/fuzz_fpedge.py",
        ["--ficshc", ficshc, "--seeds", "160" if is_nightly else "20", "--funcs", "30" if is_nightly else "25",
         "--seed-offset", str(seed_offset), "--jobs", str(min(jobs, 4))],
        300,
    )
    add_if_exists(
        "fuzz_loops_model",
        "diff",
        "tests/diff/fuzz_loops_model.py",
        ["--ficshc", ficshc, "--seeds", "300" if is_nightly else "24", "--funcs", "30" if is_nightly else "24",
         "--seed-offset", str(seed_offset), "--jobs", str(min(jobs, 4))],
        600 if is_nightly else 240,
    )
    add_if_exists(
        "fuzz_ptrs_model",
        "diff",
        "tests/diff/fuzz_ptrs_model.py",
        ["--ficshc", ficshc, "--seeds", "320" if is_nightly else "32", "--funcs", "25",
         "--seed-offset", str(seed_offset), "--jobs", str(min(jobs, 4))],
        600 if is_nightly else 240,
    )

    # Pillar: fuzz (ficshc_strict crash & JSON chaos)
    chaos_args = ["--ficshc", ficshc, "--mutations", crash_muts, "--seed", str(20261205 + seed_offset), "--jobs", str(jobs)]
    if strict_ficshc:
        chaos_args.extend(["--strict-ficshc", strict_ficshc])
    if is_nightly:
        chaos_args.append("--nightly")
    add_if_exists("fuzz_compiler_chaos", "fuzz", "tests/fuzz/fuzz_compiler_chaos.py", chaos_args, 600)

    # Pillar: abi_codegen + cross_targets
    add_if_exists("cross_targets", "abi_codegen", "tests/test_cross_targets.sh", [], 180)
    add_if_exists("abi_c_interop", "abi_codegen", "tests/abi_codegen/test_abi_c_interop.py", ["--ficshc", ficshc] + (["--require-tools"] if require_tools else []), 180)
    a64_flags = ["--ficshc", ficshc]
    if require_tools:
        req_lower = req_tools_csv.lower()
        if "qemu" in req_lower:
            a64_flags.append("--require-qemu")
        if "objdump" in req_lower:
            a64_flags.append("--require-tools")
    add_if_exists("qemu_arm64_exec", "abi_codegen", "tests/abi_codegen/test_arm64_qemu.py", a64_flags, 240)
    add_if_exists("fuzz_loops_model_arm64", "abi_codegen", "tests/diff/fuzz_loops_model.py",
                  ["--ficshc", ficshc, "--target", "aarch64-linux",
                   "--configs=-O0;-O2;-O3" if is_nightly else "--configs=-O0;-O2",
                   "--seeds", "200" if is_nightly else "16", "--funcs", "24" if is_nightly else "20",
                   "--seed-offset", str(seed_offset), "--jobs", str(min(jobs, 4))] + (["--require-emu"] if (require_tools and "qemu" in req_tools_csv.lower()) else []), 600 if is_nightly else 240)

    # Pillar: stdlib differential math ULP oracle
    add_if_exists("stdlib_math_ulp", "stdlib", "tests/stdlib/test_math_ulp.py", ["--ficshc", ficshc], 120)

    return suites


def check_required_tools(req_csv: str) -> List[str]:
    missing = []
    for tok in [t.strip() for t in req_csv.split(",") if t.strip()]:
        alts = [a.strip() for a in tok.split("|") if a.strip()]
        if not any(shutil.which(a) for a in alts):
            missing.append(tok)
    return missing


def write_junit(path: str, outcomes: List[CaseOutcome]) -> None:
    ts = ET.Element("testsuite", name="ficshscript-redteam", tests=str(len(outcomes)))
    ts.set("failures", str(sum(1 for o in outcomes if o.status in ("FAIL", "XPASS"))))
    ts.set("skipped", str(sum(1 for o in outcomes if o.status in ("SKIP", "XFAIL"))))
    for o in outcomes:
        tc = ET.SubElement(ts, "testcase", classname=o.pillar, name=o.name, time=f"{o.elapsed_ms/1000.0:.3f}")
        if o.status in ("FAIL", "XPASS"):
            f = ET.SubElement(tc, "failure", message=o.status)
            f.text = f"{o.detail}\nRepro: {o.repro}"
        elif o.status == "XFAIL":
            ET.SubElement(tc, "skipped", message=f"XFAIL:{o.xfail_id} {o.detail[:120]}")
        elif o.status == "SKIP":
            ET.SubElement(tc, "skipped", message=o.detail[:120])
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    ET.ElementTree(ts).write(path, encoding="utf-8", xml_declaration=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="FicshScript Unified Adversarial Test Runner")
    ap.add_argument("--tier", choices=("smoke", "pr", "nightly", "soak"), default="pr")
    ap.add_argument("--pillar", default="", help="Comma-separated pillar filter")
    ap.add_argument("--filter", default="", help="Substring filter on test/suite name")
    ap.add_argument("--jobs", type=int, default=max(1, os.cpu_count() or 4))
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    ap.add_argument("--require-tools", default="", help="Comma-separated required host binaries")
    ap.add_argument("--junit", default="", help="Write JUnit XML report to path")
    ap.add_argument("--json", dest="json_out", default="", help="Write JSON summary report to path")
    ap.add_argument("--fail-fast", action="store_true")
    ap.add_argument("--only-declarative", action="store_true", help="Run only // TEST: declarative cases")
    ap.add_argument("--only-suites", action="store_true", help="Run only registered suite scripts")
    ap.add_argument("--kind", default="", help="Comma-separated declarative KIND filter (e.g. trap)")
    ap.add_argument("--seed-offset", default=os.environ.get("FICSH_SEED_OFFSET", "0"),
                    help="Integer fuzzer seed offset, or 'daily' for a UTC-date rotating offset (reproducible)")
    ap.add_argument("--skip-run-all-dups", action="store_true",
                    help="Skip integrated suites already executed by tests/run_all.sh")
    ap.add_argument("--hours", type=float, default=1.0, help="Duration for --tier=soak")
    args = ap.parse_args()

    if not os.path.isfile(args.ficshc):
        print(f"error: ficshc not found at {args.ficshc}", file=sys.stderr)
        return 1
    if os.environ.get("FICSH_GPU_NV_VERIFY", "1") != "0" and not os.path.samefile(args.ficshc, NV_VERIFY_WRAPPER):
        os.environ["FICSHC_REAL"] = os.path.abspath(args.ficshc)

    if args.require_tools:
        missing = check_required_tools(args.require_tools)
        if missing:
            print(f"FAIL: required tool(s) missing: {', '.join(missing)}", file=sys.stderr)
            return 1

    pillars_filter = {p.strip() for p in args.pillar.split(",") if p.strip()} or None
    kind_filter = {k.strip() for k in args.kind.split(",") if k.strip()} or None
    require_tools = bool(args.require_tools)
    if str(args.seed_offset).strip().lower() == "daily":
        seed_offset = datetime.datetime.now(datetime.timezone.utc).date().toordinal() * 1000
    else:
        seed_offset = int(args.seed_offset)
    if seed_offset != 0:
        print(f"[runner] SEED_OFFSET={seed_offset} (reproduce with --seed-offset={seed_offset})")

    # Continuous soak mode loops diff/emi/crash fuzzers until --hours expires
    if args.tier == "soak":
        end_t = time.monotonic() + args.hours * 3600.0
        round_n = 0
        while time.monotonic() < end_t:
            round_n += 1
            print(f"=== [SOAK] Round {round_n} ===")
            for cmd in (
                [sys.executable, os.path.join(ROOT, "tests/diff/fuzz_c_diff.py"), "--ficshc", args.ficshc, "--seeds", "50", "--seed-offset", str(round_n * 1000), "--jobs", str(args.jobs)],
                [sys.executable, os.path.join(ROOT, "tests/diff/fuzz_emi.py"), "--ficshc", args.ficshc, "--seeds", "25", "--seed-offset", str(round_n * 1000), "--jobs", str(args.jobs)],
                [sys.executable, os.path.join(ROOT, "tests/fuzz/fuzz_compiler_chaos.py"), "--ficshc", args.ficshc, "--mutations", "1000", "--seed", str(20260000 + round_n), "--jobs", str(args.jobs)],
                [sys.executable, os.path.join(ROOT, "tests/diff/fuzz_fpedge.py"), "--ficshc", args.ficshc, "--seeds", "80", "--seed-offset", str(round_n * 1000), "--jobs", str(min(args.jobs, 4))],
                [sys.executable, os.path.join(ROOT, "tests/diff/fuzz_loops_model.py"), "--ficshc", args.ficshc, "--seeds", "120", "--seed-offset", str(round_n * 1000), "--jobs", str(min(args.jobs, 4))],
                [sys.executable, os.path.join(ROOT, "tests/diff/fuzz_ptrs_model.py"), "--ficshc", args.ficshc, "--seeds", "120", "--seed-offset", str(round_n * 1000), "--jobs", str(min(args.jobs, 4))],
                [sys.executable, os.path.join(ROOT, "tests/proof_soundness/fuzz_proof_oracle.py"), "--ficshc", args.ficshc, "--seeds", "800", "--seed-offset", str(round_n * 1000), "--jobs", str(min(args.jobs, 4))],
                [sys.executable, os.path.join(ROOT, "tests/proof_soundness/fuzz_vm_checks.py"), "--ficshc", args.ficshc, "--clean-scripts", "200", "--scripts", "400", "--seed-offset", str(round_n * 1000), "--jobs", str(min(args.jobs, 4))],
            ):
                if os.path.isfile(cmd[1]):
                    r = run_proc(cmd, timeout=1800)
                    if r.rc != 0:
                        print(f"FAIL [SOAK round={round_n}] {' '.join(cmd)}:\n{r.stdout[-800:]}\n{r.stderr[-800:]}")
                        return 1
        print(f"ok: soak completed {round_n} clean rounds")
        return 0

    work_root = tempfile.mkdtemp(prefix="ficsh_runner_")
    outcomes: List[CaseOutcome] = []
    t_all = time.monotonic()

    try:
        decl_cases = [] if args.only_suites else discover_declarative_tests(pillars_filter, args.tier, args.filter, kind_filter)
        run_all_dups = {
            "limits_and_fixes", "source_ext", "diagnostics_json", "name_resolution",
            "fuzz_errors_legacy", "cross_targets", "abi_c_interop",
            "fuzz_interleave", "fuzz_loop_carry",
        } if args.skip_run_all_dups else set()
        suites = [] if args.only_declarative else [
            s for s in registered_suites(args.tier, args.ficshc, None, args.jobs, require_tools, args.require_tools, seed_offset)
            if (not pillars_filter or s[1] in pillars_filter) and (not args.filter or args.filter in s[0]) and s[0] not in run_all_dups
        ]

        # Build shared ficshc_strict once if needed by any declarative test or crash fuzzer
        need_strict = any(d.get("USE_STRICT_COMPILER") == "1" for _, _, _, d in decl_cases) or any(
            s[0].startswith("fuzz_compiler_chaos") for s in suites
        )
        strict_ficshc: Optional[str] = None
        if need_strict:
            strict_bin = os.path.join(work_root, "ficshc_strict")
            ok_s, err_s = build_strict_compiler(args.ficshc, strict_bin)
            if ok_s:
                strict_ficshc = strict_bin
                # Re-generate suite list with strict_ficshc attached
                if not args.only_declarative:
                    suites = [
                        s for s in registered_suites(args.tier, args.ficshc, strict_ficshc, args.jobs, require_tools, args.require_tools, seed_offset)
                        if (not pillars_filter or s[1] in pillars_filter) and (not args.filter or args.filter in s[0]) and s[0] not in run_all_dups
                    ]
            else:
                outcomes.append(CaseOutcome("build_ficshc_strict", "fuzz", "FAIL", 0.0, 0, "", f"failed to build ficshc_strict: {err_s}"))

        print(f"=== FicshScript Red-Team Runner (tier={args.tier}, jobs={args.jobs}, declarative={len(decl_cases)}, suites={len(suites)}) ===")

        # 1. Run all declarative tests in parallel worker pool
        if decl_cases:
            with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as ex:
                futs = [
                    ex.submit(
                        run_declarative_test,
                        full, rel, pillar, dirs, args.ficshc, strict_ficshc, args.tier, work_root, require_tools
                    )
                    for full, rel, pillar, dirs in decl_cases
                ]
                for fut in concurrent.futures.as_completed(futs):
                    o = fut.result()
                    outcomes.append(o)
                    if o.status in ("FAIL", "XPASS"):
                        print(f"  {o.status:<5} [{o.pillar}] {o.name} ({o.elapsed_ms:.0f}ms) :: {o.detail}")
                        if args.fail_fast:
                            break
                    elif o.status == "XFAIL":
                        print(f"  XFAIL [{o.xfail_id}] {o.name} ({o.elapsed_ms:.0f}ms)")

        # 2. Run integrated suite scripts (sequentially since many spawn their own parallel workers)
        if not (args.fail_fast and any(o.status in ("FAIL", "XPASS") for o in outcomes)):
            env = os.environ.copy()
            env["FICSHC"] = args.ficshc
            env["JOBS"] = str(args.jobs)
            for name, pillar, cmd, tout in suites:
                print(f"\n--- [Suite:{pillar}] {name} ---")
                sys.stdout.flush()
                r = run_proc(cmd, timeout=tout, env=env, cwd=ROOT)
                if r.rc == 0:
                    tail = (r.stdout.strip().splitlines() or ["ok"])[-1]
                    print(f"  PASS  [{pillar}] {name} ({r.elapsed_ms/1000.0:.1f}s, peak_rss={r.max_rss_kb/1024.0:.1f}MB): {tail}")
                    outcomes.append(CaseOutcome(name, pillar, "PASS", r.elapsed_ms, r.max_rss_kb))
                else:
                    snippet = "\n".join((r.stdout + "\n" + r.stderr).strip().splitlines()[-12:])
                    print(f"  FAIL  [{pillar}] {name} (rc={r.rc}, {r.elapsed_ms/1000.0:.1f}s):\n{snippet}")
                    outcomes.append(CaseOutcome(name, pillar, "FAIL", r.elapsed_ms, r.max_rss_kb, "", snippet[-400:], " ".join(cmd)))
                    if args.fail_fast:
                        break
    finally:
        shutil.rmtree(work_root, ignore_errors=True)

    # Summary & Red-Team XFAIL Scorecard
    total_s = time.monotonic() - t_all
    counts = {k: sum(1 for o in outcomes if o.status == k) for k in ("PASS", "FAIL", "XFAIL", "XPASS", "SKIP")}
    print("\n================================================================")
    print(
        f" Summary ({total_s:.1f}s): "
        f"{counts['PASS']} PASS, {counts['FAIL']} FAIL, {counts['XPASS']} XPASS, "
        f"{counts['XFAIL']} XFAIL, {counts['SKIP']} SKIP"
    )
    print("================================================================")

    xfails = sorted([o for o in outcomes if o.status == "XFAIL"], key=lambda x: (x.xfail_id, x.name))
    if xfails:
        print(f" Open Red-Team XFAIL Scorecard ({len(xfails)} tracked live bugs):")
        by_id: Dict[str, List[str]] = {}
        for o in xfails:
            by_id.setdefault(o.xfail_id, []).append(o.name)
        for bid in sorted(by_id):
            print(f"   [{bid:<4}] {', '.join(by_id[bid])}")

    bad = [o for o in outcomes if o.status in ("FAIL", "XPASS")]
    if bad:
        print("\n Failures / Unexpected Passes:")
        for o in bad:
            print(f"   {o.status:<5} {o.name}: {o.detail}")
            if o.repro:
                print(f"         repro: {o.repro}")

    if args.junit:
        write_junit(args.junit, outcomes)
    if args.json_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "tier": args.tier,
                    "elapsed_sec": round(total_s, 3),
                    "counts": counts,
                    "cases": [o.__dict__ for o in outcomes],
                },
                f,
                indent=2,
            )

    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
