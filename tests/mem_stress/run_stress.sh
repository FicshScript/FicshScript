#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
#
# tests/mem_stress/run_stress.sh - Master S1-S6 Compiler, Runtime, Fuzzer & Overhead Gate Orchestrator
# S3 also runs an audit-ON proof-soundness oracle: each 14-mutator bug mutant is rebuilt with the static
# auditor ON (no --no-mem-audit), so PRF_* proofs delete runtime checks, and must either be rejected by a
# static memory-audit error or trap with 134. Otherwise it reports "AUDIT-ON-ESCAPE <mode> <case>".
# Usage:
#   ./tests/mem_stress/run_stress.sh          # fast CI profile (~30-45s)
#   ./tests/mem_stress/run_stress.sh --deep   # extended soak/fuzz/opt-matrix profile

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SDIR="$ROOT/tests/mem_stress"
FICSHC="${FICSHC:-$ROOT/build/ficshc}"
DEEP=0

for arg in "$@"; do
    case "$arg" in
        --deep) DEEP=1 ;;
    esac
done

if [ ! -x "$FICSHC" ]; then
    echo "error: compiler not found at $FICSHC" >&2
    exit 1
fi

WORK="$(mktemp -d /tmp/ficsh_stress.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT

echo "================================================================"
echo " FicshScript Extreme Stress & Performance-Gate Suite (S1 - S6)"
echo "================================================================"

# ------------------------------------------------------------------
# S1: Synthetic Compiler Complexity Monsters (< 2.5s compile, < 512MB RSS)
# ------------------------------------------------------------------
echo "[S1] Building & running gen_compiler_torture.fsc..."
"$FICSHC" -I "$ROOT" -O2 --mem-warnings-as-errors "$SDIR/gen_compiler_torture.fsc" -o "$WORK/gen_s1"
mkdir -p "$WORK/s1"
"$WORK/gen_s1" "$WORK/s1"

run_s1_check() {
    local src="$1" expect="$2" cat="$3"
    local base="$(basename "$src" .fsc)"
    local t0 t1 dt_ms rss_kb=0 out rc=0
    local rss_file="$WORK/s1/${base}.rss"
    t0=$(date +%s%3N)
    set +e
    if [ "$expect" = "clean" ]; then
        out=$(python3 -c '
import os, subprocess, sys
rss_f, cmd = sys.argv[1], sys.argv[2:]
p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
out_b, _ = p.communicate()
import resource
ru = resource.getrusage(resource.RUSAGE_CHILDREN)
open(rss_f, "w").write(str(int(ru.ru_maxrss)))
sys.stdout.buffer.write(out_b)
sys.exit(p.returncode)
' "$rss_file" "$FICSHC" -I "$ROOT" -O2 --mem-warnings-as-errors "$src" -o "$WORK/s1/$base")
        rc=$?
    else
        out=$(python3 -c '
import os, subprocess, sys
rss_f, cmd = sys.argv[1], sys.argv[2:]
p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
out_b, _ = p.communicate()
import resource
ru = resource.getrusage(resource.RUSAGE_CHILDREN)
open(rss_f, "w").write(str(int(ru.ru_maxrss)))
sys.stdout.buffer.write(out_b)
sys.exit(p.returncode)
' "$rss_file" "$FICSHC" -I "$ROOT" -O2 "$src" -o "$WORK/s1/$base")
        rc=$?
    fi
    set -e
    t1=$(date +%s%3N)
    dt_ms=$((t1 - t0))
    if [ -f "$rss_file" ]; then rss_kb=$(cat "$rss_file"); fi
    S1_GATE_MS=2500
    S1_RSS_GATE_KB=524288
    if [ "${CI:-}" = "true" ] || [ "${CI:-}" = "1" ]; then S1_GATE_MS=6000; fi
    if [ "$dt_ms" -gt "$S1_GATE_MS" ]; then
        echo "FAIL [S1] $base compile took ${dt_ms}ms (> ${S1_GATE_MS}ms gate)" >&2
        exit 1
    fi
    if [ "$rss_kb" -gt "$S1_RSS_GATE_KB" ]; then
        echo "FAIL [S1] $base peak RSS ${rss_kb}KB (> ${S1_RSS_GATE_KB}KB = 512MB gate)" >&2
        exit 1
    fi
    if [ "$expect" = "clean" ]; then
        if [ "$rc" -ne 0 ]; then
            echo "FAIL [S1] $base expected clean compile, got rc=$rc: $out" >&2
            exit 1
        fi
        "$WORK/s1/$base"
    else
        if [ "$rc" -eq 0 ] || ! echo "$out" | grep -q "\[$cat\]"; then
            echo "FAIL [S1] $base expected static error [$cat], got rc=$rc: $(echo "$out" | head -n 3)" >&2
            exit 1
        fi
    fi
    printf "  [S1] %-28s %4dms  %4dMB  OK (%s)\n" "$base" "$dt_ms" "$((rss_kb / 1024))" "$expect"
}

run_s1_check "$WORK/s1/t1_clean.fsc"               clean ""
run_s1_check "$WORK/s1/t1_bug_leak147.fsc"         bug   mem_leak
run_s1_check "$WORK/s1/t2_clean.fsc"               clean ""
run_s1_check "$WORK/s1/t2_bug_uaf.fsc"             bug   mem_uaf
run_s1_check "$WORK/s1/t3_clean.fsc"               clean ""
run_s1_check "$WORK/s1/t3_bug_leak999.fsc"         bug   mem_leak
run_s1_check "$WORK/s1/t3_bug_scc_dfree.fsc"       bug   mem_double_free
run_s1_check "$WORK/s1/t4_clean.fsc"               clean ""
run_s1_check "$WORK/s1/t4_bug_arm437_leak.fsc"     bug   mem_leak
run_s1_check "$WORK/s1/t4_bug_arm499_interior.fsc" bug   mem_interior_free
run_s1_check "$WORK/s1/t5_clean.fsc"               clean ""
run_s1_check "$WORK/s1/t5_bug_f31_uaf.fsc"         bug   mem_uaf

# ------------------------------------------------------------------
# S2: 16-Thread Concurrent Soak + Needle-in-a-Haystack Fault Injection (0..14)
# ------------------------------------------------------------------
S2_ITERS=2000
if [ "$DEEP" -eq 1 ]; then S2_ITERS=50000; fi
echo "[S2] 16-thread soak & fault injection (iters/thread=$S2_ITERS, inject=0..14)..."
for m in fast verified strict provenance tsan full; do
    "$FICSHC" -I "$ROOT" -O2 "--memory=$m" --no-mem-audit "$SDIR/stress_mt_fault_inject.fsc" -o "$WORK/s2_$m"
done

# Clean soak (--inject=0) across all 6 checking modes
for m in fast verified strict provenance tsan full; do
    it="$S2_ITERS"
    if [ "$m" = "full" ] && [ "$DEEP" -eq 0 ]; then it=500; fi
    "$WORK/s2_$m" 0 "$it"
    echo "  [S2] clean soak ($m, 16 threads x $it iters): OK"
done

# Needle-in-a-haystack injection (--inject=1..14)
for inj in 1 2 3 4 5 6 7 8 9 10 11 12 13 14; do
    bin="$WORK/s2_full"
    case "$inj" in
        1|2) bin="$WORK/s2_tsan" ;;
        7)   bin="$WORK/s2_provenance" ;;
        5|10|14) bin="$WORK/s2_fast" ;;
        *)   bin="$WORK/s2_strict" ;;
    esac
    set +e
    out=$(timeout 20 "$bin" "$inj" 400 2>&1)
    rc=$?
    set -e
    if [ "$rc" -ne 134 ]; then
        echo "FAIL [S2] inject=$inj expected trap 134, got rc=$rc | $(echo "$out" | head -n 3)" >&2
        exit 1
    fi
done
echo "  [S2] PASS: all 14/14 needle-in-a-haystack concurrent fault injections trapped (rc=134)!"

# ------------------------------------------------------------------
# S3: Self-Hosted Deterministic Differential & 14-Mutator Bug Fuzzer
# ------------------------------------------------------------------
S3_SEEDS=6
if [ "$DEEP" -eq 1 ]; then S3_SEEDS=25; fi
echo "[S3] Building & running self-hosted differential + 14-mutator fuzzer (seeds=1..$S3_SEEDS)..."
"$FICSHC" -I "$ROOT" -O2 --mem-warnings-as-errors "$SDIR/fuzz_mem_differential.fsc" -o "$WORK/fuzz_s3"
mkdir -p "$WORK/s3"

# Differential oracle: clean seeds must compile with --mem-warnings-as-errors & match stdout across all 6 modes
for seed in $(seq 1 "$S3_SEEDS"); do
    src="$WORK/s3/clean_${seed}.fsc"
    "$WORK/fuzz_s3" "$seed" 0 "$src"
    ref_out=""
    for m in off fast verified strict provenance tsan full; do
        "$FICSHC" -I "$ROOT" -O2 "--memory=$m" --mem-warnings-as-errors "$src" -o "$WORK/s3/bin_${seed}_${m}"
        cur_out=$("$WORK/s3/bin_${seed}_${m}")
        if [ -z "$ref_out" ]; then
            ref_out="$cur_out"
        elif [ "$cur_out" != "$ref_out" ]; then
            echo "FAIL [S3-DIFF] seed=$seed mode=$m stdout '$cur_out' != '$ref_out'" >&2
            exit 1
        fi
    done
done
echo "  [S3] Differential clean oracle: $S3_SEEDS seeds x 6 modes = $((S3_SEEDS * 6)) runs identical!"

# Mutation oracle: 100% of mutations 1..14 must be caught statically OR trap 134 at runtime (0 escapes!)
MUT_SEEDS=2
if [ "$DEEP" -eq 1 ]; then MUT_SEEDS=8; fi
MUT_TOTAL=0
for seed in $(seq 1 "$MUT_SEEDS"); do
    for mut in $(seq 1 14); do
        src="$WORK/s3/mut_${seed}_${mut}.fsc"
        "$WORK/fuzz_s3" "$seed" "$mut" "$src"
        MUT_TOTAL=$((MUT_TOTAL + 1))
        # Check static oracle first; also verify runtime oracle under --no-mem-audit
        rt_m="strict"
        case "$mut" in
            1|2) rt_m="tsan" ;;
            7)   rt_m="provenance" ;;
            5|10|14) rt_m="fast" ;;
        esac
        set +e
        "$FICSHC" -I "$ROOT" -O2 --mem-warnings-as-errors "$src" -o "$WORK/s3/mbin_st" >/dev/null 2>&1
        st_rc=$?
        "$FICSHC" -I "$ROOT" -O2 "--memory=$rt_m" --no-mem-audit "$src" -o "$WORK/s3/mbin_rt" >/dev/null 2>&1
        rt_crc=$?
        rt_rc=0
        if [ "$rt_crc" -eq 0 ]; then
            timeout 15 "$WORK/s3/mbin_rt" >/dev/null 2>&1
            rt_rc=$?
        fi
        set -e
        if [ "$st_rc" -eq 0 ] && [ "$rt_rc" -ne 134 ]; then
            echo "FAIL [S3-MUT] ESCAPED MUTATION! seed=$seed mut=$mut (static_rc=$st_rc, rt_mode=$rt_m rt_rc=$rt_rc)" >&2
            exit 1
        fi
        if [ "$rt_rc" -ne 134 ]; then
            echo "FAIL [S3-MUT-RT] seed=$seed mut=$mut did not trap 134 at runtime under $rt_m (rc=$rt_rc)" >&2
            exit 1
        fi
    done
done
echo "  [S3] Mutation oracle: $MUT_TOTAL/$MUT_TOTAL active bug mutations caught (0 escapes)!"

# Audit-ON proof-soundness oracle: the runtime oracle above uses --no-mem-audit, which also disables the
# auditor's PRF_* proof elision, so an unsound proof can never show up there. Rebuild every mutant with the
# auditor ON (default flags, same -O2 and --memory mode) so proofs really delete checks. Each build must
# EITHER fail with a static memory-audit error OR trap with 134; anything else is "AUDIT-ON-ESCAPE <mode>
# <case>" (a proof elided the check that catches the bug). All escapes are listed before failing.
AO_ESC=0
AO_STATIC=0
AO_TRAP=0
for seed in $(seq 1 "$MUT_SEEDS"); do
    for mut in $(seq 1 14); do
        src="$WORK/s3/mut_${seed}_${mut}.fsc"
        rt_m="strict"
        case "$mut" in
            1|2) rt_m="tsan" ;;
            7)   rt_m="provenance" ;;
            5|10|14) rt_m="fast" ;;
        esac
        set +e
        ao_out=$("$FICSHC" -I "$ROOT" -O2 "--memory=$rt_m" "$src" -o "$WORK/s3/mbin_ao" 2>&1)
        ao_crc=$?
        ao_rc=0
        if [ "$ao_crc" -eq 0 ]; then
            timeout 15 "$WORK/s3/mbin_ao" >/dev/null 2>&1
            ao_rc=$?
        fi
        set -e
        if [ "$ao_crc" -ne 0 ]; then
            if echo "$ao_out" | grep -q "static memory audit failed"; then
                AO_STATIC=$((AO_STATIC + 1))
                continue
            fi
            echo "FAIL [S3-AUDIT-ON-COMPILE] seed=$seed mut=$mut mode=$rt_m: rc=$ao_crc without a static memory-audit error | $(echo "$ao_out" | head -n 3 | tr '\n' ' ')" >&2
            exit 1
        fi
        if [ "$ao_rc" -ne 134 ]; then
            echo "AUDIT-ON-ESCAPE $rt_m s3/mut_${seed}_${mut} (seed=$seed mut=$mut): compiled with the audit on and exited rc=$ao_rc instead of trapping (134)" >&2
            AO_ESC=$((AO_ESC + 1))
            continue
        fi
        AO_TRAP=$((AO_TRAP + 1))
    done
done
if [ "$AO_ESC" -ne 0 ]; then
    echo "FAIL [S3-AUDIT-ON] $AO_ESC of $MUT_TOTAL mutants escaped with the audit on (reproduce: build tests/mem_stress/fuzz_mem_differential.fsc, run it as '<bin> <seed> <mut> m.fsc', then 'ficshc -I . -O2 --memory=<mode> m.fsc -o m && ./m')" >&2
    exit 1
fi
echo "  [S3] Audit-ON oracle: $MUT_TOTAL/$MUT_TOTAL mutants caught with proofs active ($AO_TRAP trapped, $AO_STATIC static, 0 escapes)!"

# ------------------------------------------------------------------
# S4: Optimizer-Adversary Suite (-O0..-O3/-Os/-Oz, baseline & native)
# ------------------------------------------------------------------
echo "[S4] Optimizer-adversary trap preservation across -O0 -O1 -O2 -O3 -Os -Oz..."
OPT_LEVELS="-O0 -O1 -O2 -O3 -Os -Oz"
for opt in $OPT_LEVELS; do
    "$FICSHC" -I "$ROOT" "$opt" --memory=strict --no-mem-audit "$SDIR/stress_opt_adversary.fsc" -o "$WORK/s4_${opt}"
    # Clean control must print 14304 and exit 0
    c_out=$("$WORK/s4_${opt}" 0)
    if [ "$c_out" != "14304" ]; then
        echo "FAIL [S4] clean control mismatch at $opt: got '$c_out'" >&2
        exit 1
    fi
    # All 9 optimizer-adversary traps MUST exit 134!
    for cid in 1 2 3 4 5 6 7 8 9; do
        set +e
        timeout 10 "$WORK/s4_${opt}" "$cid" >/dev/null 2>&1
        rc=$?
        set -e
        if [ "$rc" -ne 134 ]; then
            echo "FAIL [S4] optimizer $opt hid trap on case=$cid (got rc=$rc, expected 134)!" >&2
            exit 1
        fi
    done
done
# Also test --cpu=native -O3 (AVX2 autovec / BMI path if host supports it)
"$FICSHC" -I "$ROOT" -O3 --cpu=native --memory=strict --no-mem-audit "$SDIR/stress_opt_adversary.fsc" -o "$WORK/s4_native"
for cid in 1 2 3 4 5 6 7 8 9; do
    set +e
    timeout 10 "$WORK/s4_native" "$cid" >/dev/null 2>&1
    rc=$?
    set -e
    if [ "$rc" -ne 134 ]; then
        echo "FAIL [S4] --cpu=native -O3 hid trap on case=$cid (got rc=$rc)!" >&2
        exit 1
    fi
done
echo "  [S4] PASS: 9/9 traps preserved across all 6 opt levels (-O0..-Oz) + --cpu=native -O3!"

# ------------------------------------------------------------------
# S5: Self-Hosting Strict Dogfood
# ------------------------------------------------------------------
bash "$SDIR/dogfood_selfhost_strict.sh"

# ------------------------------------------------------------------
# S6: Hard Execution-Speed & Compile-Speed Regression Gates
# ------------------------------------------------------------------
bash "$SDIR/check_overhead_gates.sh"

echo "================================================================"
echo " ALL S1 - S6 STRESS, FUZZER & OVERHEAD GATES PASSED!"
echo "================================================================"
