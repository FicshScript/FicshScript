#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
#
# tests/proof_soundness/run_mutation_smoke.sh - Auditor mutation smoke test for the proof-soundness oracles
#
# Measures whether the proof-soundness oracles can see an unsound auditor. Each
# tests/proof_soundness/mutants/*.patch weakens one PRF_* proof-stamp site (m1-m9) or one integer-interval
# wraparound rule (m10-m16) in compiler/audit/. For every
# patch this script:
#   1. copies compiler/ to a temporary directory and applies the patch there (the tree is never touched),
#   2. builds the mutant ficshc with $FICSHC (about 1 s),
#   3. runs the oracles that see proofs with the mutant:
#        adv    tests/mem_adversary/run_adversary.sh, Dimension 5 (audit-on bug runs): AUDIT-ON-ESCAPE lines
#        decl   tests/runner.py --only-declarative, KIND=trap audit-on runs: AUDIT-ON-ESCAPE cases
#        golden tests/proof_soundness/check_elision_golden.py: more elided / fewer emitted checks = FAIL
#   4. calls the mutant KILLED if any of them fires.
# The header line "# expect: killed" or "# expect: survives" in each patch states the expected verdict.
# A "killed" mutant that survives fails the script (an oracle lost strength). A "survives" mutant (a known
# corpus gap) that gets killed is reported as NEWLY-KILLED and also fails, so the header gets updated, like
# XFAIL -> XPASS in tests/runner.py. A patch that no longer applies is STALE and fails: refresh it against
# the current compiler/audit/ source.
# The real compiler is run first and must report 0 audit-on escapes and a clean golden check.
#
# Takes about 2-3 minutes (16 mutants), so it is not part of tests/run_all.sh. Run it after auditor changes:
#   ./tests/proof_soundness/run_mutation_smoke.sh                     # all mutants
#   ./tests/proof_soundness/run_mutation_smoke.sh m1_heap_inbounds    # mutants whose name contains a string

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PS_DIR="$ROOT/tests/proof_soundness"
FICSHC="${FICSHC:-$ROOT/build/ficshc}"
JOBS="${JOBS:-4}"
FILTER="${1:-}"

if [ ! -x "$FICSHC" ]; then
    echo "error: compiler not found at $FICSHC (run ./build.sh first)" >&2
    exit 1
fi

WORK="$(mktemp -d /tmp/ficsh_mutsmoke.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT

apply_patch() {
    local dir="$1" patch_file="$2"
    if command -v patch >/dev/null 2>&1; then
        (cd "$dir" && patch -p1 -s --no-backup-if-mismatch < "$patch_file") >/dev/null 2>&1
    else
        (cd "$dir" && git apply "$patch_file") >/dev/null 2>&1
    fi
}

# Prints "<adv escapes> <decl escapes> <golden FAIL lines> <probe escapes>" for compiler $1
run_oracles() {
    local comp="$1" tag="$2" adv decl gold probes
    set +e
    FICSHC="$comp" "$ROOT/tests/mem_adversary/run_adversary.sh" --jobs="$JOBS" > "$WORK/$tag.adv.log" 2>&1
    python3 "$ROOT/tests/runner.py" --only-declarative --kind=trap --jobs "$JOBS" --ficshc "$comp" > "$WORK/$tag.decl.log" 2>&1
    python3 "$PS_DIR/check_elision_golden.py" --ficshc "$comp" --quiet-warn > "$WORK/$tag.gold.log" 2>&1
    python3 "$PS_DIR/run_proof_probes.py" --ficshc "$comp" --jobs "$JOBS" > "$WORK/$tag.probes.log" 2>&1
    set -e
    adv=$(grep -c '^AUDIT-ON-ESCAPE ' "$WORK/$tag.adv.log" || true)
    # runner.py prints each failing case twice (live line + final summary); count the live lines
    decl=$(grep -E '^  FAIL  \[' "$WORK/$tag.decl.log" | grep -c 'AUDIT-ON-ESCAPE' || true)
    gold=$(grep -cE '^(FAIL|ERROR) ' "$WORK/$tag.gold.log" || true)
    probes=$(grep -c '^PROOF-ESCAPE ' "$WORK/$tag.probes.log" || true)
    echo "$adv $decl $gold $probes"
}

echo "[mutation smoke] baseline: real compiler $FICSHC (jobs=$JOBS)"
read -r b_adv b_decl b_gold b_probes < <(run_oracles "$FICSHC" real)
if [ "$b_adv" -ne 0 ] || [ "$b_decl" -ne 0 ] || [ "$b_gold" -ne 0 ] || [ "$b_probes" -ne 0 ]; then
    echo "FAIL: the real compiler is not clean (adv escapes=$b_adv, decl escapes=$b_decl, golden fails=$b_gold, probe escapes=$b_probes);"
    echo "      fix that first (logs: run the four oracles directly)."
    cat "$WORK/real.gold.log" | tail -5
    exit 1
fi
echo "  ok: 0 audit-on escapes, golden & proof probes clean"

printf '%-24s %-9s %5s %5s %7s %6s  %s\n' "mutant" "expect" "adv" "decl" "golden" "probes" "verdict"
BAD=0
N=0
for p in "$PS_DIR"/mutants/*.patch; do
    name="$(basename "$p" .patch)"
    if [ -n "$FILTER" ] && [[ "$name" != *"$FILTER"* ]]; then continue; fi
    N=$((N + 1))
    expect="$(sed -n 's|^# expect: *||p' "$p" | head -n1)"
    mdir="$WORK/$name"
    mkdir -p "$mdir"
    cp -r "$ROOT/compiler" "$mdir/"
    if ! apply_patch "$mdir" "$p"; then
        printf '%-24s %-9s %5s %5s %7s %6s  %s\n' "$name" "$expect" "-" "-" "-" "-" "STALE (patch does not apply)"
        BAD=$((BAD + 1))
        continue
    fi
    if ! (cd "$mdir" && "$FICSHC" -O2 compiler/ficshc.fsc -o "$mdir/ficshc") > "$WORK/$name.build.log" 2>&1; then
        printf '%-24s %-9s %5s %5s %7s %6s  %s\n' "$name" "$expect" "-" "-" "-" "-" "BUILD-FAILED ($(head -n1 "$WORK/$name.build.log"))"
        BAD=$((BAD + 1))
        continue
    fi
    read -r m_adv m_decl m_gold m_probes < <(run_oracles "$mdir/ficshc" "$name")
    gold_s="ok"
    if [ "$m_gold" -ne 0 ]; then gold_s="FAIL"; fi
    killed=0
    if [ "$m_adv" -gt 0 ] || [ "$m_decl" -gt 0 ] || [ "$m_gold" -gt 0 ] || [ "$m_probes" -gt 0 ]; then killed=1; fi
    verdict=""
    if [ "$killed" -eq 1 ] && [ "$expect" = "killed" ]; then
        verdict="KILLED"
    elif [ "$killed" -eq 0 ] && [ "$expect" = "survives" ]; then
        verdict="survived (known gap)"
    elif [ "$killed" -eq 1 ]; then
        verdict="NEWLY-KILLED: change the patch header to '# expect: killed'"
        BAD=$((BAD + 1))
    else
        verdict="SURVIVED: an oracle lost strength (expected killed)"
        BAD=$((BAD + 1))
    fi
    printf '%-24s %-9s %5s %5s %7s %6s  %s\n' "$name" "$expect" "$m_adv" "$m_decl" "$gold_s" "$m_probes" "$verdict"
    rm -rf "$mdir"
done

if [ "$N" -eq 0 ]; then
    echo "error: no mutant matched '$FILTER'" >&2
    exit 1
fi
if [ "$BAD" -ne 0 ]; then
    echo "Mutation smoke: $BAD of $N mutant(s) did not match their expected verdict"
    exit 1
fi
echo "Mutation smoke: all $N mutant(s) matched their expected verdict"
