#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Idiomatic Clean Corpus Runner (Suite 1)
# Verifies zero false static warnings/errors (--mem-warnings-as-errors) and zero
# false runtime traps across all 6 memory modes, opt levels, and --no-proof-elision.
# Continues on failure so every failing case is reported in full.

set -u

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DIR="$ROOT/tests/mem_clean_corpus"
FICSHC="${FICSHC:-$ROOT/build/ficshc}"
WORK="$(mktemp -d /tmp/ficsh_clean_corpus.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT

if [ ! -x "$FICSHC" ]; then
    echo "error: compiler not found at $FICSHC" >&2
    exit 1
fi

CASES=(
    "$DIR/01_staged_rollback_defer.fsc"
    "$DIR/02_cond_ownership_flags.fsc"
    "$DIR/mod_consume/main.fsc"
    "$DIR/04_containers_intrusive.fsc"
    "$DIR/05_init_padding_unions.fsc"
    "$DIR/06_ptr_arith_provenance.fsc"
    "$DIR/07_concurrency_clean.fsc"
    "$DIR/08_outparam_tpool_clean.fsc"
    "$DIR/10_realworld_ffi_and_arena_churn.fsc"
    "$DIR/11_slices_and_growth_clean.fsc"
)

WARN_OK_CASES=(
    "$DIR/09_static_fp_idioms.fsc"
)

PASS=0
FAIL=0
FAIL_LOG="$WORK/fails.log"
: > "$FAIL_LOG"

run_case() {
    local src="$1" opt="$2" mode="$3" extra="$4" label="$5" werr="${6---mem-warnings-as-errors}"
    local tag
    tag="$(echo "${src#$DIR/}_${opt}_${mode}_${label}" | tr '/. -' '____')"
    local bin="$WORK/bin_$tag"
    local out rc

    out=$("$FICSHC" -I "$ROOT" "$opt" "--memory=$mode" $werr $extra "$src" -o "$bin" 2>&1)
    rc=$?
    if [ "$rc" -ne 0 ]; then
        echo "FAIL [COMPILE] $label: rc=$rc | $(echo "$out" | head -n 4 | tr '\n' ' ')" | tee -a "$FAIL_LOG"
        FAIL=$((FAIL + 1))
        return
    fi

    out=$(timeout 15 "$bin" 2>&1)
    rc=$?
    rm -f "$bin"
    if [ "$rc" -ne 0 ]; then
        echo "FAIL [RUN] $label: rc=$rc | $(echo "$out" | head -n 4 | tr '\n' ' ')" | tee -a "$FAIL_LOG"
        FAIL=$((FAIL + 1))
        return
    fi

    PASS=$((PASS + 1))
}

for src in "${CASES[@]}"; do
    rel="${src#$DIR/}"
    # 1. All 6 memory modes at -O2
    for mode in off fast strict provenance tsan full; do
        run_case "$src" -O2 "$mode" "" "$rel -O2 --memory=$mode"
    done
    # 2. Opt levels -O0, -O3, -Oz in fast and strict
    for opt in -O0 -O3 -Oz; do
        for mode in fast strict; do
            run_case "$src" "$opt" "$mode" "" "$rel $opt --memory=$mode"
        done
    done
    # 3. Proof-elision equivalence (--no-proof-elision) in fast, strict, provenance at -O2
    for mode in fast strict provenance; do
        run_case "$src" -O2 "$mode" "--no-proof-elision" "$rel -O2 --memory=$mode --no-proof-elision"
    done
done

for src in "${WARN_OK_CASES[@]}"; do
    rel="${src#$DIR/}"
    for mode in off fast strict provenance tsan full; do
        run_case "$src" -O2 "$mode" "" "$rel -O2 --memory=$mode" ""
    done
    for opt in -O0 -O3 -Oz; do
        for mode in fast strict; do
            run_case "$src" "$opt" "$mode" "" "$rel $opt --memory=$mode" ""
        done
    done
    for mode in fast strict provenance; do
        run_case "$src" -O2 "$mode" "--no-proof-elision" "$rel -O2 --memory=$mode --no-proof-elision" ""
    done
done

echo "=== Clean Corpus Summary: $PASS passed, $FAIL failed ==="
if [ "$FAIL" -gt 0 ]; then
    exit 1
fi
