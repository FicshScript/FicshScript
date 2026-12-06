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
#   3. Runs ficshc_strict to compile & execute tests/test_std_full.fsc and tests/test_mt_stress.fsc
#      (proves the strict-instrumented compiler itself has zero leaks/OOB/UAF/uninit reads)

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${FICSHC:-$ROOT/build/ficshc}"
WORK="$(mktemp -d /tmp/ficsh_s5.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT

COMPILER_SRCS=("$ROOT/compiler/ficshc.fsc")

echo "[S5] 1/3 Compiling ficshc with --mem-warnings-as-errors (0 warnings gate)..."
"$FICSHC" --mem-warnings-as-errors -O2 "${COMPILER_SRCS[@]}" -o "$WORK/ficshc_werror"

echo "[S5] 2/3 Building ficshc_strict (--memory=strict -O2)..."
"$FICSHC" --memory=strict --mem-warnings-as-errors -O2 "${COMPILER_SRCS[@]}" -o "$WORK/ficshc_strict"

echo "[S5] 3/3 Running ficshc_strict to compile & execute test_std_full.fsc and test_mt_stress.fsc..."
"$WORK/ficshc_strict" -I "$ROOT" -O2 "$ROOT/tests/test_std_full.fsc" -o "$WORK/test_std_full"
"$WORK/test_std_full" >/dev/null

"$WORK/ficshc_strict" -I "$ROOT" -O2 "$ROOT/tests/test_mt_stress.fsc" -o "$WORK/test_mt_stress"
"$WORK/test_mt_stress" >/dev/null

echo "[S5] PASS: self-host 0 warnings + strict-mode compiler cleanly compiled & ran std_full & mt_stress"
