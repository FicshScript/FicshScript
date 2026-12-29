#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# --memory=strict runtime check cost and check-elision regression suite (see tests/test_strict_check_cost.fsc).
#   1. strict / provenance / full at -O0 and -O2: the exact-fit workload must not trap, and each of the
#      off-by-one, use-after-free and allocation-churn cases must still trap.
#   2. Timing guard: the full workload in strict -O2 must finish inside a generous timeout. It takes well
#      under a second; with a registry scan per check on thread-stack memory it took minutes.
#   3. IR shape: at -O2 --memory=strict the loops whose checks are provable keep no runtime check inside a
#      loop, and their off-by-one twins keep at least one.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FICSHC="$ROOT/build/ficshc"
SRC="$ROOT/tests/test_strict_check_cost.fsc"
TMP="$ROOT/build/cc_tmp"
mkdir -p "$TMP"
PASS=0
FAIL=0

fail() {
    echo "FAIL [$1]: $2"
    FAIL=$((FAIL + 1))
}

OOB_CASES="affine-overflow affine-underflow guard-plus2 guard-else guard-minus2 sym-plus1 short-object churn-overflow realloc-overflow thread-overflow"
UAF_CASES="freed-object churn-uaf"

for mode in verified strict provenance full; do
    for opt in -O0 -O2; do
        cfg="$mode $opt"
        # One binary per configuration: right after a threaded run exits, the kernel can still hold its
        # executable write-locked for a moment, so recompiling to the same path can fail with ETXTBSY.
        BIN="$TMP/cc_${mode}${opt}"
        if ! "$FICSHC" $opt --memory=$mode --no-mem-audit "$SRC" -o "$BIN" >/dev/null 2>&1; then
            fail "$cfg" "failed to compile"
            continue
        fi
        out=$("$BIN" quick 2>&1)
        rc=$?
        if [ "$rc" -eq 0 ]; then PASS=$((PASS + 1)); else fail "$cfg quick" "expected rc=0, got rc=$rc: $out"; fi
        for c in $OOB_CASES; do
            out=$("$BIN" "$c" 2>&1)
            rc=$?
            if [ "$rc" -eq 134 ] && echo "$out" | grep -q "overflow\|out-of-bounds"; then
                PASS=$((PASS + 1))
            else
                fail "$cfg $c" "expected an out-of-bounds trap (rc=134), got rc=$rc: $out"
            fi
        done
        for c in $UAF_CASES; do
            out=$("$BIN" "$c" 2>&1)
            rc=$?
            if [ "$rc" -eq 134 ] && echo "$out" | grep -q "use-after-free"; then
                PASS=$((PASS + 1))
            else
                fail "$cfg $c" "expected a use-after-free trap (rc=134), got rc=$rc: $out"
            fi
        done
    done
done

# Timing guard
if [ -x "$TMP/cc_strict-O2" ]; then
    out=$(timeout 30 "$TMP/cc_strict-O2" 2>&1)
    rc=$?
    if [ "$rc" -eq 0 ]; then
        PASS=$((PASS + 1))
    elif [ "$rc" -eq 124 ]; then
        fail "strict -O2 timing" "field arithmetic on thread stacks did not finish in 30 s (expected well under 1 s)"
    else
        fail "strict -O2 timing" "expected rc=0, got rc=$rc: $out"
    fi
fi

# IR shape: number of runtime checks (mem_check, mem_check_range, prov_check, spatial_check) inside a loop, per function.
# A loop is the span between a label and a later branch back to it.
if "$FICSHC" -O2 --memory=strict --no-mem-audit --dump-ir "$SRC" -o "$TMP/cc_ir.bin" >/dev/null 2>"$TMP/cc_ir.txt"; then
    awk '
        function flush(   i, j, k, lbl, cnt, lcnt, min_lcnt, nloops, seen) {
            if (fn == "") return
            cnt = 0; min_lcnt = -1; nloops = 0
            for (j = 1; j <= n; j++) {
                if (line[j] ~ /(brnz|brz|jmp) .*imm=[0-9]+/) {
                    lbl = line[j]; sub(/.*imm=/, "", lbl); sub(/[^0-9].*/, "", lbl)
                    for (i = 1; i < j; i++) {
                        if (line[i] ~ ("^ *L" lbl ":")) {
                            nloops++; lcnt = 0
                            for (k = i + 1; k < j; k++) {
                                if (line[k] ~ /(mem_check|mem_check_range|prov_check|spatial_check) /) {
                                    lcnt++
                                    if (!(k in seen)) { seen[k] = 1; cnt++ }
                                }
                            }
                            if (min_lcnt < 0 || lcnt < min_lcnt) min_lcnt = lcnt
                        }
                    }
                }
            }
            print fn, cnt, min_lcnt, nloops
        }
        /^fn / { flush(); fn = $2; n = 0; delete line; next }
        { line[++n] = $0 }
        END { flush() }
    ' "$TMP/cc_ir.txt" > "$TMP/cc_loops.txt"
    # cc_sym_plus1: the checks of p[i] and p[i + 1] combine into one 16-byte check per iteration, which LICM
    # hoists as a check of [p, p + 8n + 8): it covers p[n], so the sym-plus1 run above must still trap.
    for f in cc_gf_car cc_gf_mul cc_lag_sum cc_chain_ok cc_sym_ok cc_sym_plus1; do
        cnt=$(awk -v f="$f" '$1 == f { print $2 }' "$TMP/cc_loops.txt")
        if [ "$cnt" = "0" ]; then PASS=$((PASS + 1)); else fail "ir $f" "expected no runtime check inside a loop, found '$cnt'"; fi
    done
    # cc_xor_off writes dst[off+i] while reading src[off+i]: under SAN_UNINIT it must version into a
    # 0-check fast loop guarded by non-trapping try_range + checked slow fallback for overlapping uninit alias.
    xor_min=$(awk '$1 == "cc_xor_off" { print $3 }' "$TMP/cc_loops.txt")
    xor_nl=$(awk '$1 == "cc_xor_off" { print $4 }' "$TMP/cc_loops.txt")
    if [ "$xor_min" = "0" ] && [ -n "$xor_nl" ] && [ "$xor_nl" -ge 1 ]; then
        PASS=$((PASS + 1))
    else
        fail "ir cc_xor_off" "expected a 0-check fast loop, found min=$xor_min loops=$xor_nl"
    fi
    for f in cc_chain_plus2 cc_chain_else cc_chain_minus2; do
        cnt=$(awk -v f="$f" '$1 == f { print $2 }' "$TMP/cc_loops.txt")
        if [ -n "$cnt" ] && [ "$cnt" -ge 1 ]; then PASS=$((PASS + 1)); else fail "ir $f" "expected the out-of-range access to stay checked inside the loop, found '$cnt'"; fi
    done
else
    fail "ir" "failed to compile with --dump-ir"
fi

rm -rf "$TMP"
echo "Strict Check Cost Suite: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
