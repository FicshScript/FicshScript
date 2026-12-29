#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
#
# tests/mem_adversary/run_adversary.sh - Five-Dimensional Adversarial Suite
# Runs all 14 blind-spot categories (279 purposeful bugs + 105 tricky clean controls = 384 cases):
#   1. Static Oracle: default / --mem-warnings-as-errors / --mem-strict-static category match
#   2. Proof-Elided Runtime Oracle: --no-mem-audit across specified --memory=* modes (must exit 134)
#   3. Defense-in-Depth Oracle: --no-mem-audit --no-proof-elision (must exit 134)
#   4. Clean-Control Oracle: --mem-warnings-as-errors + exit 0 across all 6 memory modes & opt levels
#   5. Audit-ON Proof-Soundness Oracle: every bug case with RT_MODES is compiled again with the static
#      auditor ON (default flags + EXTRA_OPTS + --memory=<m> + the same opt levels as Dimension 2, and
#      no --no-mem-audit), so the auditor's PRF_* proofs really delete runtime checks. Each run must
#      EITHER fail to compile with a static memory-audit error ("static memory audit failed"; any other
#      compile error is a FAIL) OR exit with the runtime trap code 134. Anything else is reported as
#      "AUDIT-ON-ESCAPE <mode> <case>": a proof elided the check that should have caught the bug, i.e. a
#      soundness bug in compiler/audit/. Dimensions 2 and 3 cannot see such bugs because --no-mem-audit
#      turns proof elision off. All escapes of a case are reported (not just the first).
#      tests/proof_soundness/run_mutation_smoke.sh checks that this oracle kills deliberately unsound
#      auditor mutants.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
ADV_DIR="$ROOT/tests/mem_adversary"
FICSHC="${FICSHC:-$ROOT/build/ficshc}"
FULL_MATRIX=0
FILTER=""
JOBS="${JOBS:-$(nproc 2>/dev/null || echo 4)}"

for arg in "$@"; do
    case "$arg" in
        --full-matrix) FULL_MATRIX=1 ;;
        --filter=*) FILTER="${arg#--filter=}" ;;
        --jobs=*) JOBS="${arg#--jobs=}" ;;
        *) FILTER="$arg" ;;
    esac
done

if [ ! -x "$FICSHC" ]; then
    echo "error: compiler not found at $FICSHC (run ./build.sh first)" >&2
    exit 1
fi

WORK="$(mktemp -d /tmp/ficsh_adv.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT

# Build the FicshScript --shared FFI overflow helper library (zero external C compiler!)
SO_SRC="$ADV_DIR/12_external_ffi/liboverflow.fsc"
SO_BIN="$WORK/libficsh_adv_ovf.so"
if [ -f "$SO_SRC" ]; then
    "$FICSHC" --shared --memory=off -I "$ROOT" -o "$SO_BIN" "$SO_SRC"
fi

# Dimension 5 bookkeeping: one line per audit-on run caught statically / trapped at run time
AO_STATIC_FILE="$WORK/ao_static_cnt"
AO_TRAP_FILE="$WORK/ao_trap_cnt"
: > "$AO_STATIC_FILE"
: > "$AO_TRAP_FILE"

export ROOT ADV_DIR FICSHC FULL_MATRIX WORK SO_BIN AO_STATIC_FILE AO_TRAP_FILE

run_one_case() {
    local f="$1"
    local rel="${f#$ADV_DIR/}"
    local tag
    tag="$(echo "$rel" | tr '/.' '__')"
    local bin="$WORK/bin_$tag"

    local kind static_spec rt_modes rt_trap rt_no_elide needs_so extra_opts
    kind="$(sed -n 's|^// ADV: KIND=||p' "$f" | head -n1)"
    static_spec="$(sed -n 's|^// ADV: STATIC=||p' "$f" | head -n1)"
    rt_modes="$(sed -n 's|^// ADV: RT_MODES=||p' "$f" | head -n1)"
    rt_trap="$(sed -n 's|^// ADV: RT_TRAP=||p' "$f" | head -n1)"
    rt_no_elide="$(sed -n 's|^// ADV: RT_NO_ELIDE=||p' "$f" | head -n1)"
    needs_so="$(sed -n 's|^// ADV: NEEDS_SO=||p' "$f" | head -n1)"
    extra_opts="$(sed -n 's|^// ADV: EXTRA_OPTS=||p' "$f" | head -n1)"

    local out="" rc=0
    local env_ld=""
    if [ "$needs_so" = "1" ]; then
        env_ld="$WORK"
    fi

    # --- Dimension 1: Static Oracle ---
    if [ -n "$static_spec" ] && [ "$static_spec" != "skip" ]; then
        local smode="${static_spec%%:*}"
        local scat="${static_spec#*:}"
        local sflags="-I $ROOT $extra_opts"
        case "$smode" in
            error)
                set +e
                out=$("$FICSHC" $sflags -o "$bin" "$f" 2>&1)
                rc=$?
                set -e
                if [ "$rc" -eq 0 ] || ! echo "$out" | grep -q "\[$scat\]"; then
                    echo "FAIL [STATIC-ERROR] $rel: expected exit!=0 & [$scat], got rc=$rc | $(echo "$out" | head -n 3 | tr '\n' ' ')"
                    return 1
                fi
                ;;
            warn)
                set +e
                out=$("$FICSHC" $sflags --mem-warnings-as-errors -o "$bin" "$f" 2>&1)
                rc=$?
                set -e
                if [ "$rc" -eq 0 ] || ! echo "$out" | grep -q "\[$scat\]"; then
                    echo "FAIL [STATIC-WARN] $rel: expected --mem-warnings-as-errors exit!=0 & [$scat], got rc=$rc | $(echo "$out" | head -n 3 | tr '\n' ' ')"
                    return 1
                fi
                ;;
            strict_static)
                set +e
                out=$("$FICSHC" $sflags --mem-strict-static -o "$bin" "$f" 2>&1)
                rc=$?
                set -e
                if [ "$rc" -eq 0 ] || ! echo "$out" | grep -q "\[$scat\]"; then
                    echo "FAIL [STATIC-STRICT] $rel: expected --mem-strict-static exit!=0 & [$scat], got rc=$rc | $(echo "$out" | head -n 3 | tr '\n' ' ')"
                    return 1
                fi
                ;;
            clean)
                set +e
                out=$("$FICSHC" $sflags --mem-warnings-as-errors -o "$bin" "$f" 2>&1)
                rc=$?
                set -e
                if [ "$rc" -ne 0 ]; then
                    echo "FAIL [STATIC-CLEAN] $rel: unexpected static warning/error rc=$rc | $(echo "$out" | head -n 3 | tr '\n' ' ')"
                    return 1
                fi
                ;;
        esac
    fi

    # --- Dimension 4: Clean-Control Oracle across all 6 memory modes & opt levels ---
    if [ "$kind" = "clean" ]; then
        local modes="off fast verified strict provenance tsan full"
        local opts="-O2"
        if [ "$FULL_MATRIX" -eq 1 ]; then
            opts="-O0 -O1 -O2 -O3 -Os -Oz"
        fi
        for m in $modes; do
            for opt in $opts; do
                set +e
                out=$("$FICSHC" -I "$ROOT" $extra_opts "$opt" "--memory=$m" --mem-warnings-as-errors -o "$bin" "$f" 2>&1)
                rc=$?
                set -e
                if [ "$rc" -ne 0 ]; then
                    echo "FAIL [CLEAN-COMPILE $m $opt] $rel: rc=$rc | $(echo "$out" | head -n 3 | tr '\n' ' ')"
                    return 1
                fi
                set +e
                if [ -n "$env_ld" ]; then
                    out=$(LD_LIBRARY_PATH="$env_ld" timeout 10 "$bin" 2>&1)
                else
                    out=$(timeout 10 "$bin" 2>&1)
                fi
                rc=$?
                set -e
                if [ "$rc" -ne 0 ]; then
                    echo "FAIL [CLEAN-RUN $m $opt] $rel: expected exit 0, got rc=$rc | $(echo "$out" | head -n 3 | tr '\n' ' ')"
                    return 1
                fi
            done
        done
        # Also verify clean control compiles & passes at -O0 and -O3 in fast/strict even in default CI mode
        if [ "$FULL_MATRIX" -eq 0 ]; then
            for opt in -O0 -O3 -Oz; do
                set +e
                out=$("$FICSHC" -I "$ROOT" $extra_opts "$opt" --memory=strict --mem-warnings-as-errors -o "$bin" "$f" 2>&1)
                rc=$?
                set -e
                if [ "$rc" -ne 0 ]; then
                    echo "FAIL [CLEAN-COMPILE strict $opt] $rel: rc=$rc | $(echo "$out" | head -n 2 | tr '\n' ' ')"
                    return 1
                fi
                set +e
                if [ -n "$env_ld" ]; then
                    out=$(LD_LIBRARY_PATH="$env_ld" timeout 10 "$bin" 2>&1)
                else
                    out=$(timeout 10 "$bin" 2>&1)
                fi
                rc=$?
                set -e
                if [ "$rc" -ne 0 ]; then
                    echo "FAIL [CLEAN-RUN strict $opt] $rel: rc=$rc | $(echo "$out" | head -n 2 | tr '\n' ' ')"
                    return 1
                fi
            done
        fi
        rm -f "$bin"
        return 0
    fi

    # --- Dimension 2 & 3: Runtime Oracle (--no-mem-audit) & Defense-in-Depth (--no-proof-elision) ---
    if [ -n "$rt_modes" ] && [ "$rt_modes" != "none" ]; then
        local first_m=""
        local IFS_SAVE="$IFS"
        IFS=','
        for m in $rt_modes; do
            IFS="$IFS_SAVE"
            if [ -z "$first_m" ]; then first_m="$m"; fi
            local opt_list="-O2"
            if [ "$FULL_MATRIX" -eq 1 ]; then opt_list="-O0 -O2 -O3 -Oz"; fi
            for opt in $opt_list; do
                set +e
                out=$("$FICSHC" -I "$ROOT" $extra_opts "$opt" "--memory=$m" --no-mem-audit -o "$bin" "$f" 2>&1)
                rc=$?
                set -e
                if [ "$rc" -ne 0 ]; then
                    echo "FAIL [RT-COMPILE $m $opt] $rel: rc=$rc | $(echo "$out" | head -n 3 | tr '\n' ' ')"
                    return 1
                fi
                set +e
                if [ -n "$env_ld" ]; then
                    out=$(LD_LIBRARY_PATH="$env_ld" timeout 10 "$bin" 2>&1)
                else
                    out=$(timeout 10 "$bin" 2>&1)
                fi
                rc=$?
                set -e
                if [ "$rc" -ne 134 ]; then
                    echo "FAIL [RT-TRAP $m $opt] $rel: expected exit 134, got rc=$rc | $(echo "$out" | head -n 3 | tr '\n' ' ')"
                    return 1
                fi
                if [ -n "$rt_trap" ] && ! echo "$out" | grep -qE "$rt_trap"; then
                    echo "FAIL [RT-MSG $m $opt] $rel: rc=134 but msg mismatch (want /$rt_trap/), got: $(echo "$out" | head -n 3 | tr '\n' ' ')"
                    return 1
                fi
            done
            IFS=','
        done
        IFS="$IFS_SAVE"

        # Dimension 3: Defense-in-Depth with --no-mem-audit --no-proof-elision on first_m
        if [ -n "$first_m" ] && [ "$rt_no_elide" != "0" ]; then
            set +e
            out=$("$FICSHC" -I "$ROOT" $extra_opts -O2 "--memory=$first_m" --no-mem-audit --no-proof-elision -o "$bin" "$f" 2>&1)
            rc=$?
            set -e
            if [ "$rc" -ne 0 ]; then
                echo "FAIL [DID-COMPILE $first_m] $rel: rc=$rc | $(echo "$out" | head -n 2 | tr '\n' ' ')"
                return 1
            fi
            set +e
            if [ -n "$env_ld" ]; then
                out=$(LD_LIBRARY_PATH="$env_ld" timeout 10 "$bin" 2>&1)
            else
                out=$(timeout 10 "$bin" 2>&1)
            fi
            rc=$?
            set -e
            if [ "$rc" -ne 134 ]; then
                echo "FAIL [DID-TRAP $first_m] $rel: expected exit 134, got rc=$rc | $(echo "$out" | head -n 2 | tr '\n' ' ')"
                return 1
            fi
            if [ -n "$rt_trap" ] && ! echo "$out" | grep -qE "$rt_trap"; then
                echo "FAIL [DID-MSG $first_m] $rel: rc=134 but msg mismatch (want /$rt_trap/), got: $(echo "$out" | head -n 2 | tr '\n' ' ')"
                return 1
            fi
        fi
    fi

    # --- Dimension 5: Audit-ON Proof-Soundness Oracle (auditor ON, proof elision active) ---
    if [ "$kind" = "bug" ] && [ -n "$rt_modes" ] && [ "$rt_modes" != "none" ]; then
        local ao_fail=0 ao_m ao_opt ao_list="-O2"
        if [ "$FULL_MATRIX" -eq 1 ]; then ao_list="-O0 -O2 -O3 -Oz"; fi
        for ao_m in ${rt_modes//,/ }; do
            for ao_opt in $ao_list; do
                set +e
                out=$("$FICSHC" -I "$ROOT" $extra_opts "$ao_opt" "--memory=$ao_m" -o "$bin" "$f" 2>&1)
                rc=$?
                set -e
                if [ "$rc" -ne 0 ]; then
                    if echo "$out" | grep -q "static memory audit failed"; then
                        echo 1 >> "$AO_STATIC_FILE"
                        continue
                    fi
                    echo "FAIL [AUDIT-ON-COMPILE $ao_m $ao_opt] $rel: rc=$rc without a static memory-audit error | $(echo "$out" | head -n 3 | tr '\n' ' ')"
                    ao_fail=1
                    continue
                fi
                set +e
                if [ -n "$env_ld" ]; then
                    out=$(LD_LIBRARY_PATH="$env_ld" timeout 10 "$bin" 2>&1)
                else
                    out=$(timeout 10 "$bin" 2>&1)
                fi
                rc=$?
                set -e
                if [ "$rc" -ne 134 ]; then
                    echo "AUDIT-ON-ESCAPE $ao_m $rel [$ao_opt]: compiled with the audit on and exited rc=$rc instead of trapping (134) | $(echo "$out" | head -n 2 | tr '\n' ' ')"
                    ao_fail=1
                    continue
                fi
                echo 1 >> "$AO_TRAP_FILE"
            done
        done
        if [ "$ao_fail" -ne 0 ]; then
            return 1
        fi
    fi

    rm -f "$bin"
    return 0
}
export -f run_one_case

mapfile -t FILES < <(find "$ADV_DIR" -mindepth 2 -maxdepth 2 -name '*.fsc' ! -name 'liboverflow.fsc' | sort)
if [ -n "$FILTER" ]; then
    FILTERED=()
    for f in "${FILES[@]}"; do
        if [[ "$f" == *"$FILTER"* ]]; then
            FILTERED+=("$f")
        fi
    done
    FILES=("${FILTERED[@]}")
fi

TOTAL="${#FILES[@]}"
if [ "$TOTAL" -eq 0 ]; then
    echo "error: no adversarial test files matched (filter='$FILTER')" >&2
    exit 1
fi

FAIL_LOG="$WORK/failures.log"
PASS_CNT_FILE="$WORK/pass_cnt"
FAIL_CNT_FILE="$WORK/fail_cnt"
touch "$FAIL_LOG" "$FAIL_CNT_FILE"

printf '%s\n' "${FILES[@]}" | xargs -P "$JOBS" -I {} bash -c '
    if out=$(run_one_case "$1" 2>&1); then
        echo 1 >> "'"$PASS_CNT_FILE"'"
    else
        echo "$out" >> "'"$FAIL_LOG"'"
        echo 1 >> "'"$FAIL_CNT_FILE"'"
    fi
' _ {}

PASS_CNT=0
if [ -f "$PASS_CNT_FILE" ]; then
    PASS_CNT=$(wc -l < "$PASS_CNT_FILE")
fi
# Count failing cases, not log lines: Dimension 5 reports every escaping (mode, opt) of a case.
FAIL_CNT=$(wc -l < "$FAIL_CNT_FILE")
AO_STATIC=$(wc -l < "$AO_STATIC_FILE")
AO_TRAP=$(wc -l < "$AO_TRAP_FILE")
AO_ESCAPES=$(grep -c '^AUDIT-ON-ESCAPE ' "$FAIL_LOG" || true)

if [ "$FAIL_CNT" -gt 0 ]; then
    cat "$FAIL_LOG"
    echo "Audit-ON oracle: $AO_ESCAPES escape(s), $AO_TRAP trapped, $AO_STATIC caught statically"
    echo "Adversarial 14-Blindspot Suite: $PASS_CNT passed, $FAIL_CNT failed (out of $TOTAL cases)"
    exit 1
fi

echo "Audit-ON oracle: 0 escapes ($AO_TRAP runs trapped with proofs active, $AO_STATIC caught statically)"
echo "Adversarial 14-Blindspot Suite: $PASS_CNT passed, 0 failed (all $TOTAL cases verified across static + runtime + defense-in-depth + audit-on + clean-control oracles)"
