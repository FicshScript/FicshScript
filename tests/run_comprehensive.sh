#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Master Comprehensive Compiler & Stdlib Torture Orchestrator
# Runs all 5 expanded verification suites without early abort:
#   1. Idiomatic Clean Corpus (false-positive prevention + --no-proof-elision)
#   2. Runtime Metadata & Static Auditor Cap Boundaries
#   3. Grammar-Based Differential & EMI Metamorphic Fuzzer
#   4. Self-Instrumented ficshc_strict Crash & Trap Fuzzer
#   5. Language/Codegen Edges, RA Pressure, Extended Stdlib, CLI, Matrix & Cross-Target

set -u

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

SUITE_PASS=0
SUITE_FAIL=0
RESULTS=""

run_suite() {
    local label="$1"
    shift
    echo ""
    echo "================================================================"
    echo " [Suite] $label"
    echo "================================================================"
    "$@"
    local rc=$?
    if [ "$rc" -eq 0 ]; then
        SUITE_PASS=$((SUITE_PASS + 1))
        RESULTS="${RESULTS}  PASS : ${label}\n"
    else
        SUITE_FAIL=$((SUITE_FAIL + 1))
        RESULTS="${RESULTS}  FAIL : ${label} (exit ${rc})\n"
    fi
}

run_suite "1. Idiomatic Clean Corpus"               "$ROOT/tests/mem_clean_corpus/run_clean_corpus.sh"
run_suite "2. Runtime & Auditor Cap Boundaries"     "$ROOT/tests/test_mem_boundaries.sh"
run_suite "3. Grammar Differential & EMI Fuzzer"    python3 "$ROOT/tests/fuzz_grammar_diff.py" --seeds 12 --emi
run_suite "4. ficshc_strict Crash & Trap Fuzzer"    python3 "$ROOT/tests/fuzz_compiler_crash.py" --mutations 200
run_suite "5. CLI, Lang, Stdlib, Matrix & Cross"    "$ROOT/tests/test_cli_and_matrix.sh"

echo ""
echo "================================================================"
echo " Comprehensive Test Suite Summary: $SUITE_PASS passed, $SUITE_FAIL failed"
echo "================================================================"
printf "%b" "$RESULTS"

if [ "$SUITE_FAIL" -ne 0 ]; then
    exit 1
fi
