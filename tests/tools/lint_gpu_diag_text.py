#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Lint: GPU diagnostics must not carry internal phase/milestone/IR names (F6).

Scans string literals handed to diagnostic functions in the GPU compiler files and std/gpu.fsc.
`gpu_ice(...)` literals are exempt from the IR-vocabulary check (compiler developers read them)
but never from phase/milestone/internal-symbol names.
"""

import argparse
import os
import re
import sys

DIRS = [
    "compiler/amdgpu",
    "compiler/spirv",
    "compiler/nv_sass",
    "compiler/gpu_ir",
    "compiler/gpu_opt",
    "compiler/gpu_pkg",
    "compiler/gpu_ra",
    "compiler/emit/elf64_amdhsa.fsc",
    "compiler/audit/gpu_audit.fsc",
    "compiler/driver/main.fsc",
    "compiler/frontend",
    "std/gpu.fsc",
]

CALL_RE = re.compile(
    r"\b(die_msg|die_msg_quoted|die_at|die_span|tok_die\w*|tok_expect|gv_fail\w*|gpu_verify_fail|"
    r"gpu_die_at|gpu_die_sym|gpu_ice|audit_diag|eprint_cstr|gpu_eprint)\("
)
LIT_RE = re.compile(r'"((?:[^"\\]|\\.)*)"')
PHASE_RE = re.compile(r"Phase\s*\d|Strategy\s*[AB]\b|\bG0\b|\bmilestone\b|\bM-?\d+\b|nv_verify_|GOP_|\bSOPP\b|\bGPU-POD\b")
IRVOCAB_RE = re.compile(
    r"\b(GpuPhi|CfgSelMerge|CfgLoopMerge|GpuBrUniform|SlotLoad|SlotStore|GpuWorkitemId|IROp|SSBO|structurized|vreg)\b"
)


def scan_file(path: str, root: str) -> list[tuple[str, int, str]]:
    rel = os.path.relpath(path, root).replace(os.sep, "/")
    out = []
    with open(path, encoding="utf-8", errors="ignore") as f:
        for i, line in enumerate(f, 1):
            m = CALL_RE.search(line)
            if not m:
                continue
            fn = m.group(1)
            for s in LIT_RE.findall(line[m.end() - 1 :]):
                if PHASE_RE.search(s) or (
                    fn != "gpu_ice"
                    and not fn.startswith("gv_fail")
                    and fn != "gpu_verify_fail"
                    and IRVOCAB_RE.search(s)
                ):
                    out.append((rel, i, s))
    return out


def collect_findings(root: str) -> list[tuple[str, int, str]]:
    findings = []
    for d in DIRS:
        p = os.path.join(root, d)
        if os.path.isdir(p):
            for fname in sorted(os.listdir(p)):
                if fname.endswith(".fsc") and fname != "arch_registry.fsc":
                    findings.extend(scan_file(os.path.join(p, fname), root))
        elif os.path.isfile(p):
            findings.extend(scan_file(p, root))
    return findings


def load_allowlist(path: str) -> set[tuple[str, str]]:
    allowed = set()
    if not os.path.isfile(path):
        return allowed
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.rstrip("\n")
            if not line or line.startswith("#"):
                continue
            rel, _, lit = line.partition("\t")
            allowed.add((rel, lit))
    return allowed


def main() -> int:
    default_allow = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lint_gpu_diag_allowlist.txt")
    ap = argparse.ArgumentParser()
    ap.add_argument("root", nargs="?", default=".")
    ap.add_argument("--allowlist", default=default_allow)
    ap.add_argument("--no-allowlist", action="store_true")
    args = ap.parse_args()

    findings = collect_findings(args.root)
    allowed = set() if args.no_allowlist else load_allowlist(args.allowlist)
    active = [(rel, line, s) for (rel, line, s) in findings if (rel, s) not in allowed]
    for rel, line, s in active:
        print(f"{rel}:{line}: {s[:110]}")
    print(f"lint_gpu_diag_text: {len(active)} disallowed finding(s) ({len(findings)} total, {len(findings) - len(active)} allowlisted)")
    return 1 if active else 0


if __name__ == "__main__":
    sys.exit(main())
