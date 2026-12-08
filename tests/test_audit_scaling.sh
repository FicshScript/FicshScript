#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Static auditor scaling regression: one huge function made of N alloc / null-check / free / if groups.
# The per-block dataflow state of such a function grows as blocks x tracked values (N^2); past the
# per-function budget the flow audit must be skipped soundly (informational note, no proofs, no errors,
# runtime checks kept) so audit work and memory stay linear. Gates on the deterministic --audit-stats work
# counters, not on wall time; peak RSS is checked when python3 is available.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FICSHC="${FICSHC:-$ROOT/build/ficshc}"
TMP="$ROOT/build/audit_scaling_tmp"
rm -rf "$TMP"
mkdir -p "$TMP"
PASS=0
FAIL=0

ok() { PASS=$((PASS + 1)); }
bad() { echo "FAIL [audit-scaling]: $1"; FAIL=$((FAIL + 1)); }

# gen <N> <file>: same shape as the research repro (audit_scaling_gen.py <N> one)
gen() {
    awk -v n="$1" 'BEGIN {
        print "import std.io"; print "import std.mem"; print ""
        print "fn big(x: i64) -> i64 {"; print "    var acc: i64 = 0"
        for (i = 0; i < n; i++) {
            printf "    var v%d: i64 = x + %d\n", i, i
            printf "    let p%d = heap_alloc(16) as *i64\n", i
            printf "    if p%d != null { p%d[0] = v%d; acc += p%d[0]; heap_free(p%d as *u8) }\n", i, i, i, i, i
            printf "    if acc > %d { v%d += 1 }\n", i * 7, i
            printf "    acc += v%d\n", i
        }
        print "    return acc"; print "}"
        print "fn main() -> i32 { io_print_i64(big(3)); return 0 }"
    }' > "$2"
}

stat_of() { # stat_of <stats file> <label>
    sed -n "s/^  $2 *: \([0-9][0-9]*\).*/\1/p" "$1" | head -n 1
}

N=800
N4=3200
gen 60 "$TMP/small.fsc"
gen "$N" "$TMP/n1.fsc"
gen "$N4" "$TMP/n4.fsc"

# 1. Below the budget: the function is audited normally (no note, fixed-point work grows with its size)
"$FICSHC" --check --audit-stats "$TMP/small.fsc" > "$TMP/small.out" 2>&1 || bad "small case failed: $(cat "$TMP/small.out")"
if grep -q "mem_audit_budget" "$TMP/small.out"; then bad "budget note on a small function"; else ok; fi
SW=$(stat_of "$TMP/small.out" "max fn state cells")
if [ -n "$SW" ] && [ "$SW" -gt 10000 ]; then ok; else bad "small function was not flow-audited (max fn state cells='$SW')"; fi

# 2. N and 4N: deterministic total audit work must grow ~linearly (<= 6x for 4x input; dense state was ~16x)
for t in n1 n4; do
    "$FICSHC" --check --audit-stats "$TMP/$t.fsc" > "$TMP/$t.out" 2>&1 || bad "$t --check failed: $(cat "$TMP/$t.out")"
    if [ "$(stat_of "$TMP/$t.out" "over-budget functions")" = "1" ]; then ok; else bad "$t: expected exactly 1 over-budget function"; fi
    if grep -q "note \[fn big:.*\[mem_audit_budget\]" "$TMP/$t.out"; then ok; else bad "$t: missing budget note"; fi
done
W1=$(stat_of "$TMP/n1.out" "total audit work units")
W4=$(stat_of "$TMP/n4.out" "total audit work units")
if [ -n "$W1" ] && [ -n "$W4" ] && [ "$W1" -gt 0 ] && [ $((W4 * 10)) -le $((W1 * 60)) ]; then
    ok
else
    bad "audit work grew superlinearly: N=$N -> $W1, 4N=$N4 -> $W4 units"
fi

# 3. Determinism: the budget decision and every counter depend only on program structure
"$FICSHC" --check --audit-stats "$TMP/n4.fsc" > "$TMP/n4b.out" 2>&1
if cmp -s "$TMP/n4.out" "$TMP/n4b.out"; then ok; else bad "--audit-stats output differs between identical runs"; fi

# 4. Sound degradation: a note, never an error (even with --mem-warnings-as-errors); runtime checks kept
if "$FICSHC" -O2 --mem-warnings-as-errors --mem-report "$TMP/n1.fsc" -o "$TMP/n1.bin" > "$TMP/n1_full.out" 2>&1; then
    ok
else
    bad "--mem-warnings-as-errors failed on an over-budget function: $(cat "$TMP/n1_full.out")"
fi
if grep -q "static audit skipped" "$TMP/n1_full.out" && grep -q "fn big : static audit skipped" "$TMP/n1_full.out"; then ok; else bad "--mem-report does not list the skipped function"; fi
if [ -x "$TMP/n1.bin" ] && [ "$("$TMP/n1.bin")" = "644800" ]; then ok; else bad "over-budget program produced wrong output"; fi
if "$FICSHC" --check --mem-strict-static "$TMP/n1.fsc" > "$TMP/n1_ss.out" 2>&1; then
    bad "--mem-strict-static accepted a function the audit could not check"
elif grep -q "error \[fn big:.*\[mem_audit_budget\]" "$TMP/n1_ss.out"; then
    ok
else
    bad "--mem-strict-static failed without the budget error: $(cat "$TMP/n1_ss.out")"
fi
if "$FICSHC" --check --diagnostics=json "$TMP/n1.fsc" 2>/dev/null | grep -q '"severity":"note","code":"mem_audit_budget"'; then ok; else bad "missing JSON budget note"; fi

# 5. Bounded peak memory at 4N (the dense tables needed ~5 GiB here)
if command -v python3 >/dev/null 2>&1; then
    RSS=$(python3 -c '
import os, sys
pid = os.fork()
if pid == 0:
    fd = os.open(os.devnull, os.O_WRONLY); os.dup2(fd, 1); os.dup2(fd, 2)
    os.execv(sys.argv[1], [sys.argv[1], "--check", sys.argv[2]])
_, st, ru = os.wait4(pid, 0)
print(ru.ru_maxrss // 1024 if os.WIFEXITED(st) and os.WEXITSTATUS(st) == 0 else -1)
' "$FICSHC" "$TMP/n4.fsc")
    if [ "$RSS" -gt 0 ] && [ "$RSS" -lt 500 ]; then ok; else bad "peak RSS at 4N = ${RSS} MiB (limit 500)"; fi
fi

rm -rf "$TMP"
echo "Static Auditor Scaling Suite: $PASS passed, $FAIL failed (N=$N: $W1 units, 4N=$N4: $W4 units)"
[ "$FAIL" -eq 0 ]
