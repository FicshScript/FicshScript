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
# A function with more than 255 allocation ids (the AidSet capacity) is skipped the same way, whatever its size
# (section 6); the budget sections therefore keep their allocation ids under 255 (the groups past ALLOCS reuse
# one shared allocation) so they still reach the state budget.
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

# gen <N> <file> [<ALLOCS>]: same shape as the research repro (audit_scaling_gen.py <N> one). With ALLOCS < N only
# the first ALLOCS groups allocate (and free) their own block; the rest use one shared block `pb`, so the function
# keeps growing in blocks and pointer slots while needing only ALLOCS + 1 allocation ids.
gen() {
    awk -v n="$1" -v allocs="${3:-$1}" 'BEGIN {
        print "import std.io"; print "import std.mem"; print ""
        print "fn big(x: i64) -> i64 {"; print "    var acc: i64 = 0"
        if (allocs < n) print "    let pb = heap_alloc(16) as *i64"
        for (i = 0; i < n; i++) {
            printf "    var v%d: i64 = x + %d\n", i, i
            if (i < allocs) {
                printf "    let p%d = heap_alloc(16) as *i64\n", i
                printf "    if p%d != null { p%d[0] = v%d; acc += p%d[0]; heap_free(p%d as *u8) }\n", i, i, i, i, i
            } else {
                printf "    let p%d = pb\n", i
                printf "    if p%d != null { p%d[0] = v%d; acc += p%d[0] }\n", i, i, i, i
            }
            printf "    if acc > %d { v%d += 1 }\n", i * 7, i
            printf "    acc += v%d\n", i
        }
        if (allocs < n) print "    heap_free(pb as *u8)"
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
gen "$N" "$TMP/n1.fsc" 200
gen "$N4" "$TMP/n4.fsc" 200

# 1. Below the budget: the function is audited normally (no note, fixed-point work grows with its size)
"$FICSHC" --check --audit-stats "$TMP/small.fsc" > "$TMP/small.out" 2>&1 || bad "small case failed: $(cat "$TMP/small.out")"
if grep -q "mem_audit_budget" "$TMP/small.out"; then bad "budget note on a small function"; else ok; fi
SW=$(stat_of "$TMP/small.out" "max fn state cells")
if [ -n "$SW" ] && [ "$SW" -gt 10000 ]; then ok; else bad "small function was not flow-audited (max fn state cells='$SW')"; fi

# 2. N and 4N: deterministic total audit work must grow ~linearly (<= 6x for 4x input; dense state was ~16x)
for t in n1 n4; do
    "$FICSHC" --check --audit-stats "$TMP/$t.fsc" > "$TMP/$t.out" 2>&1 || bad "$t --check failed: $(cat "$TMP/$t.out")"
    if [ "$(stat_of "$TMP/$t.out" "over-budget functions")" = "1" ]; then ok; else bad "$t: expected exactly 1 over-budget function"; fi
    if grep -q "note \[fn big:.*\[mem_audit_budget\]: function too large" "$TMP/$t.out"; then ok; else bad "$t: missing state-budget note"; fi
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

# 6. More than 255 allocation ids (the AidSet capacity): the function is skipped however small it is. Without this
# the set silently forgot every allocation past the 255th, so a use-after-free could be proven live and its check
# deleted (tests/mem_adversary/06_heap_aliases/bug_13_aidset_overflow_uaf_300_ids.fsc covers that bug end to end).
gen 255 "$TMP/cap255.fsc"
gen 256 "$TMP/cap256.fsc"
"$FICSHC" --check --audit-stats "$TMP/cap255.fsc" > "$TMP/cap255.out" 2>&1 || bad "255 allocation ids failed: $(cat "$TMP/cap255.out")"
if [ "$(stat_of "$TMP/cap255.out" "flow-audited functions")" -ge 1 ] && [ "$(stat_of "$TMP/cap255.out" "allocation-id-cap fns")" = "0" ] &&
   ! grep -q "mem_audit_budget" "$TMP/cap255.out"; then ok; else bad "255 allocation ids must still be flow-audited: $(head -n 5 "$TMP/cap255.out")"; fi
"$FICSHC" --check --audit-stats "$TMP/cap256.fsc" > "$TMP/cap256.out" 2>&1 || bad "256 allocation ids failed: $(cat "$TMP/cap256.out")"
if [ "$(stat_of "$TMP/cap256.out" "allocation-id-cap fns")" = "1" ] && [ "$(stat_of "$TMP/cap256.out" "over-budget functions")" = "1" ]; then ok; else bad "256 allocation ids must be skipped: $(cat "$TMP/cap256.out")"; fi
if grep -q "note \[fn big:.*\[mem_audit_budget\]: function has too many allocation sites.*256 allocation ids, at most 255" "$TMP/cap256.out"; then ok; else bad "missing allocation-id-cap note"; fi
if "$FICSHC" -O2 --mem-warnings-as-errors --mem-report "$TMP/cap256.fsc" -o "$TMP/cap256.bin" > "$TMP/cap256_full.out" 2>&1; then ok; else bad "--mem-warnings-as-errors failed on an allocation-id-cap function: $(cat "$TMP/cap256_full.out")"; fi
if grep -q "fn big : static audit skipped (256 allocation ids > 255" "$TMP/cap256_full.out"; then ok; else bad "--mem-report does not list the allocation-id-cap function"; fi
"$FICSHC" -O2 --no-mem-audit "$TMP/cap256.fsc" -o "$TMP/cap256_ref.bin" > /dev/null 2>&1
if [ -x "$TMP/cap256.bin" ] && [ -x "$TMP/cap256_ref.bin" ] && [ "$("$TMP/cap256.bin")" = "$("$TMP/cap256_ref.bin")" ]; then ok; else bad "allocation-id-cap program produced wrong output"; fi
if "$FICSHC" --check --mem-strict-static "$TMP/cap256.fsc" > "$TMP/cap256_ss.out" 2>&1; then
    bad "--mem-strict-static accepted a function the audit could not check"
elif grep -q "error \[fn big:.*\[mem_audit_budget\]: function has too many allocation sites" "$TMP/cap256_ss.out"; then
    ok
else
    bad "--mem-strict-static failed without the allocation-id-cap error: $(cat "$TMP/cap256_ss.out")"
fi
if "$FICSHC" --check --diagnostics=json "$TMP/cap256.fsc" 2>/dev/null | grep -q '"severity":"note","code":"mem_audit_budget"'; then ok; else bad "missing JSON allocation-id-cap note"; fi

# 7. Non-convergence at the sweep cap (min(4 * blocks + 32, 256) phase-0 sweeps). A fact that travels around a loop
# nest needs about one sweep per nesting level, so a 300-deep nest stops before its fixed point. Reading proofs from
# that partial state deleted a bounds check that should trap (tests/mem_adversary/04_dynamic_oob/
# bug_40_sweep_cap_nonconverged_nest_300.fsc covers that end to end): the function must instead get no proofs, keep
# its runtime checks, and be counted. gen_nest <depth> <file>: `s` is incremented 3 times per outer iteration in the
# innermost loop and indexes a 2-element array at the top of the outermost loop body, so the second outer iteration
# indexes arr[3].
gen_nest() {
    awk -v d="$1" 'BEGIN {
        print "import std.io"; print ""
        print "fn big() -> i64 {"; print "    var s: i64 = 0"; print "    var arr: [2]i64"
        print "    arr[0] = 0"; print "    arr[1] = 0"
        for (i = 0; i < d; i++) {
            lim = 1; if (i == 0) lim = 2; else if (i == d - 1) lim = 3
            printf "    var i%d: i64 = 0; while i%d < %d {\n", i, i, lim
            if (i == 0) print "        arr[s] = 1"
        }
        print "    s += 1"
        for (i = d - 1; i >= 0; i--) printf "    i%d += 1 }\n", i
        print "    return s + arr[1]"; print "}"
        print "fn main() -> i64 { io_print_i64(big()); return 0 }"
    }' > "$2"
}
gen_nest 100 "$TMP/nest100.fsc"
gen_nest 300 "$TMP/nest300.fsc"
"$FICSHC" --check --audit-stats "$TMP/nest100.fsc" > "$TMP/nest100.out" 2>&1 || bad "nest 100 --check failed: $(cat "$TMP/nest100.out")"
if [ "$(stat_of "$TMP/nest100.out" "non-converged fns")" = "0" ] && [ "$(stat_of "$TMP/nest100.out" "over-budget functions")" = "0" ] &&
   ! grep -q "mem_audit_budget" "$TMP/nest100.out"; then ok; else bad "a 100-deep nest converges and must stay flow-audited: $(head -n 8 "$TMP/nest100.out")"; fi
"$FICSHC" --check --audit-stats "$TMP/nest300.fsc" > "$TMP/nest300.out" 2>&1 || bad "nest 300 --check failed: $(cat "$TMP/nest300.out")"
if [ "$(stat_of "$TMP/nest300.out" "non-converged fns")" = "1" ] && [ "$(stat_of "$TMP/nest300.out" "over-budget functions")" = "1" ]; then ok; else bad "a 300-deep nest must be counted as non-converged: $(cat "$TMP/nest300.out")"; fi
if grep -q "note \[fn big:.*\[mem_audit_budget\]: function too deeply nested.*did not reach a fixed point within 256 sweeps" "$TMP/nest300.out"; then ok; else bad "missing non-convergence note"; fi
for t in nest100 nest300; do
    "$FICSHC" -O2 --mem-warnings-as-errors --mem-report=all "$TMP/$t.fsc" -o "$TMP/$t.bin" > "$TMP/${t}_full.out" 2>&1 || bad "$t: --mem-warnings-as-errors failed: $(cat "$TMP/${t}_full.out")"
    "$TMP/$t.bin" > "$TMP/$t.run" 2>&1; rc=$?
    if [ "$rc" -eq 134 ] && grep -q "slice index out of bounds" "$TMP/$t.run"; then ok; else bad "$t: arr[3] must trap with the default audit (rc=$rc): $(cat "$TMP/$t.run")"; fi
    "$FICSHC" -O2 --no-proof-elision "$TMP/$t.fsc" -o "$TMP/${t}_ref.bin" > /dev/null 2>&1
    "$TMP/${t}_ref.bin" > /dev/null 2>&1; rc_ref=$?
    if [ "$rc_ref" -eq 134 ]; then ok; else bad "$t: --no-proof-elision reference must trap (rc=$rc_ref)"; fi
done
if grep -q "fn big : static audit skipped (no fixed point within 256 sweeps)" "$TMP/nest300_full.out"; then ok; else bad "--mem-report does not list the non-converged function"; fi
if grep -q "fn big : 1 residual (bounds=1)" "$TMP/nest300_full.out"; then ok; else bad "non-converged function lost its bounds check: $(grep 'fn big' "$TMP/nest300_full.out")"; fi
if "$FICSHC" --check --mem-strict-static "$TMP/nest300.fsc" > "$TMP/nest300_ss.out" 2>&1; then
    bad "--mem-strict-static accepted a function whose audit did not converge"
elif grep -q "error \[fn big:.*\[mem_audit_budget\]: function too deeply nested" "$TMP/nest300_ss.out"; then
    ok
else
    bad "--mem-strict-static failed without the non-convergence error: $(cat "$TMP/nest300_ss.out")"
fi
if "$FICSHC" --check --diagnostics=json "$TMP/nest300.fsc" 2>/dev/null | grep -q '"severity":"note","code":"mem_audit_budget"'; then ok; else bad "missing JSON non-convergence note"; fi

rm -rf "$TMP"
echo "Static Auditor Scaling Suite: $PASS passed, $FAIL failed (N=$N: $W1 units, 4N=$N4: $W4 units)"
[ "$FAIL" -eq 0 ]
