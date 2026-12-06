#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Strict record-table growth, recycling, address-reuse, 1M-scale, and >262,144 trap regression suite.
# Exercises tests/test_strict_record_table.fsc across -O0 / -O2 and fast / strict / provenance (+ single-threaded).
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FICSHC="${FICSHC:-$ROOT/build/ficshc}"
SRC="$ROOT/tests/test_strict_record_table.fsc"
TMP="$ROOT/build/srt_tmp"
mkdir -p "$TMP"
PASS=0
FAIL=0

fail() {
    echo "FAIL [$1]: $2"
    FAIL=$((FAIL + 1))
}

check_clean() {
    tag="$1"; bin="$2"; cmd="$3"
    out=$(timeout 60 "$bin" "$cmd" 2>&1)
    rc=$?
    if [ "$rc" -eq 0 ]; then
        PASS=$((PASS + 1))
        if echo "$out" | grep -q "note:"; then echo "  $tag $cmd: $out"; fi
    else
        fail "$tag $cmd" "expected rc=0, got rc=$rc: $out"
    fi
}

check_trap() {
    tag="$1"; bin="$2"; cmd="$3"; pat="$4"
    out=$(timeout 60 "$bin" "$cmd" 2>&1)
    rc=$?
    if [ "$rc" -eq 134 ] && echo "$out" | grep -qi "$pat"; then
        PASS=$((PASS + 1))
    else
        fail "$tag $cmd" "expected rc=134 matching '$pat', got rc=$rc: $out"
    fi
}

for mode in fast strict provenance; do
    for opt in -O0 -O2; do
        cfg="$mode $opt"
        BIN="$TMP/srt_${mode}${opt}"
        if ! "$FICSHC" "$opt" "--memory=$mode" --mem-warnings-as-errors "$SRC" -o "$BIN" >/dev/null 2>&1; then
            fail "$cfg compile" "failed to compile $SRC"
            continue
        fi
        # Clean variants (exact repro, live records, address reuse, 1M at-scale, MT >262k)
        for c in repro live reuse scale mt; do
            check_clean "$cfg" "$BIN" "$c"
        done

        # Real leak / double-free / domain-mismatch traps below & above 262,144 records
        check_trap "$cfg" "$BIN" "trap-leak-below"   "leaked 65536 bytes"
        check_trap "$cfg" "$BIN" "trap-leak-above"   "leaked 65536 bytes"
        check_trap "$cfg" "$BIN" "trap-leak-before"  "leaked 65536 bytes"
        check_trap "$cfg" "$BIN" "trap-dfree-below"  "double-free detected (previously freed at line"
        check_trap "$cfg" "$BIN" "trap-dfree-above"  "double-free detected (previously freed at line"
        check_trap "$cfg" "$BIN" "trap-domain-below" "allocator domain mismatch"
        check_trap "$cfg" "$BIN" "trap-domain-above" "allocator domain mismatch"

        if [ "$mode" = "strict" ] || [ "$mode" = "provenance" ]; then
            check_trap "$cfg" "$BIN" "trap-dfree-unmap-above"   "double-free detected (previously freed at line"
            check_trap "$cfg" "$BIN" "trap-domain-region-above" "allocator domain mismatch"
            check_trap "$cfg" "$BIN" "trap-uaf-below"           "use-after-free"
            check_trap "$cfg" "$BIN" "trap-uaf-above"           "use-after-free"
            check_trap "$cfg" "$BIN" "trap-uaf-before"          "use-after-free"
        fi
    done
done

# Single-threaded strict build (--single-threaded compiles out locks/atomics)
BIN_ST="$TMP/srt_strict_st_O2"
if "$FICSHC" -O2 --single-threaded --memory=strict --mem-warnings-as-errors "$SRC" -o "$BIN_ST" >/dev/null 2>&1; then
    for c in repro live reuse scale; do
        check_clean "strict-st -O2" "$BIN_ST" "$c"
    done
    check_trap "strict-st -O2" "$BIN_ST" "trap-uaf-above" "use-after-free"
else
    fail "strict-st -O2 compile" "failed to compile with --single-threaded"
fi

rm -rf "$TMP"
echo "Strict Record Table Suite: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
