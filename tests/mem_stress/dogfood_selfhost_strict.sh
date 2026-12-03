#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
#
# S5 — Self-Hosting Strict Dogfood Verification
#   1. Compiles the full 21-file ficshc compiler with --mem-warnings-as-errors (0 warnings!)
#   2. Builds ficshc_strict with --memory=strict -O2
#   3. Runs ficshc_strict to compile & execute tests/test_std_full.fs and tests/test_mt_stress.fs
#      (proves the strict-instrumented compiler itself has zero leaks/OOB/UAF/uninit reads)

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${FICSHC:-$ROOT/build/ficshc}"
WORK="$(mktemp -d /tmp/ficsh_s5.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT

COMPILER_SRCS=(
    "$ROOT/compiler/common.fs"
    "$ROOT/compiler/host_linux.fs"
    "$ROOT/compiler/host_cpu_x64.fs"
    "$ROOT/compiler/types.fs"
    "$ROOT/compiler/lexer.fs"
    "$ROOT/compiler/ir.fs"
    "$ROOT/compiler/frontend_decl.fs"
    "$ROOT/compiler/frontend_expr.fs"
    "$ROOT/compiler/mem_audit.fs"
    "$ROOT/compiler/mem_rt.fs"
    "$ROOT/compiler/ir_opt.fs"
    "$ROOT/compiler/ra_core.fs"
    "$ROOT/compiler/enc_x64.fs"
    "$ROOT/compiler/backend_x64.fs"
    "$ROOT/compiler/enc_arm64.fs"
    "$ROOT/compiler/backend_arm64.fs"
    "$ROOT/compiler/emit_elf64.fs"
    "$ROOT/compiler/emit_pe64.fs"
    "$ROOT/compiler/sha256.fs"
    "$ROOT/compiler/emit_macho64.fs"
    "$ROOT/compiler/main.fs"
)

echo "[S5] 1/3 Compiling 21-file ficshc with --mem-warnings-as-errors (0 warnings gate)..."
"$FICSHC" --mem-warnings-as-errors -O2 "${COMPILER_SRCS[@]}" -o "$WORK/ficshc_werror"

echo "[S5] 2/3 Building ficshc_strict (--memory=strict -O2)..."
"$FICSHC" --memory=strict --mem-warnings-as-errors -O2 "${COMPILER_SRCS[@]}" -o "$WORK/ficshc_strict"

echo "[S5] 3/3 Running ficshc_strict to compile & execute test_std_full.fs and test_mt_stress.fs..."
"$WORK/ficshc_strict" -I "$ROOT" -O2 "$ROOT/tests/test_std_full.fs" -o "$WORK/test_std_full"
"$WORK/test_std_full" >/dev/null

"$WORK/ficshc_strict" -I "$ROOT" -O2 "$ROOT/tests/test_mt_stress.fs" -o "$WORK/test_mt_stress"
"$WORK/test_mt_stress" >/dev/null

echo "[S5] PASS: self-host 0 warnings + strict-mode compiler cleanly compiled & ran std_full & mt_stress"
