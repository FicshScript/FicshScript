#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
#
# S6 — Hard Execution-Speed, Proof-Elision & Compile-Speed Regression Gates
# Enforces (local defaults; relaxed noisy-VM ceilings under CI=true):
#   - --memory=fast and --memory=strict vs --memory=off compute overhead <= 8.0% (matmul, hash, simd)
#   - --memory=fast vs --memory=off churn+scan overhead <= 5.0% (bench_mem_modes.fsc)
#   - --memory=strict vs --memory=off churn+scan overhead <= 15.0% (bench_mem_modes.fsc, ~35us cold-start)
#   - Self-host compile time (--time-passes) <= 1300 ms (best of 3; includes GPU middle-end & SPIR-V/AMDGPU/NV-SASS backends)

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${FICSHC:-$ROOT/build/ficshc}"
WORK="$(mktemp -d /tmp/ficsh_s6.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT

COMPILER_SRCS=("$ROOT/compiler/ficshc.fsc")

# Default strict local gates (Ryzen 7700X reference); relax noisy-VM ceilings under CI=true
if [ "${CI:-}" = "true" ] || [ "${CI:-}" = "1" ]; then
    S6_COMPILE_GATE_MS="${S6_COMPILE_GATE_MS:-3500.0}"
    S6_COMPUTE_GATE_PCT="${S6_COMPUTE_GATE_PCT:-35.0}"
    S6_FAST_MEM_GATE_PCT="${S6_FAST_MEM_GATE_PCT:-35.0}"
    S6_STRICT_MEM_GATE_PCT="${S6_STRICT_MEM_GATE_PCT:-55.0}"
    S6_PROV_MEM_GATE_PCT="${S6_PROV_MEM_GATE_PCT:-65.0}"
else
    S6_COMPILE_GATE_MS="${S6_COMPILE_GATE_MS:-1300.0}"
    S6_COMPUTE_GATE_PCT="${S6_COMPUTE_GATE_PCT:-8.0}"
    S6_FAST_MEM_GATE_PCT="${S6_FAST_MEM_GATE_PCT:-5.0}"
    S6_STRICT_MEM_GATE_PCT="${S6_STRICT_MEM_GATE_PCT:-15.0}"
    S6_PROV_MEM_GATE_PCT="${S6_PROV_MEM_GATE_PCT:-25.0}"
fi

echo "[S6] 1/3 Measuring self-host compile time (gate <= ${S6_COMPILE_GATE_MS} ms, best of 3)..."
BEST_COMPILE_MS=999999
for run in 1 2 3; do
    t_out=$("$FICSHC" --time-passes -O2 "${COMPILER_SRCS[@]}" -o "$WORK/ficshc_timed" 2>&1)
    ms=$(echo "$t_out" | awk '/TOTAL/ { print $3 }' | tail -n1)
    if [ -n "$ms" ]; then
        BEST_COMPILE_MS=$(awk -v a="$BEST_COMPILE_MS" -v b="$ms" 'BEGIN { print (b < a) ? b : a }')
    fi
done
echo "  self-host compile best: ${BEST_COMPILE_MS} ms (gate: <= ${S6_COMPILE_GATE_MS} ms)"
awk -v v="$BEST_COMPILE_MS" -v g="$S6_COMPILE_GATE_MS" 'BEGIN { if (v > g) { print "FAIL [S6]: self-host compile time " v " ms > " g " ms" > "/dev/stderr"; exit 1 } }'

echo "[S6] 2/3 Measuring compute benchmarks (bench_matmul + bench_hash + bench_simd: fast & strict vs off <= ${S6_COMPUTE_GATE_PCT}%) & --opt-report..."
OPT_RPT=$("$FICSHC" -I "$ROOT" -O2 --memory=fast --opt-report "$ROOT/benchmarks/bench_matmul.fsc" -o "$WORK/matmul_fast" 2>&1)
"$FICSHC" -I "$ROOT" -O2 --memory=off "$ROOT/benchmarks/bench_matmul.fsc" -o "$WORK/matmul_off"
"$FICSHC" -I "$ROOT" -O2 --memory=strict "$ROOT/benchmarks/bench_matmul.fsc" -o "$WORK/matmul_strict"
"$FICSHC" -I "$ROOT" -O2 --memory=fast "$ROOT/benchmarks/bench_hash.fsc" -o "$WORK/hash_fast"
"$FICSHC" -I "$ROOT" -O2 --memory=off "$ROOT/benchmarks/bench_hash.fsc" -o "$WORK/hash_off"
"$FICSHC" -I "$ROOT" -O2 --memory=strict "$ROOT/benchmarks/bench_hash.fsc" -o "$WORK/hash_strict"
"$FICSHC" -I "$ROOT" -O2 --memory=fast "$ROOT/benchmarks/bench_simd.fsc" -o "$WORK/simd_fast"
"$FICSHC" -I "$ROOT" -O2 --memory=off "$ROOT/benchmarks/bench_simd.fsc" -o "$WORK/simd_off"
"$FICSHC" -I "$ROOT" -O2 --memory=strict "$ROOT/benchmarks/bench_simd.fsc" -o "$WORK/simd_strict"

# Warm up CPU P-state before timing so short sub-millisecond runs share identical clock frequency
"$WORK/matmul_off" >/dev/null

median_interleaved_triple() {
    local b1="$1" b2="$2" b3="$3" key="$4" reps="$5"
    local v1s="" v2s="" v3s=""
    "$b1" >/dev/null
    for r in $(seq 1 "$reps"); do
        local o1 o2 o3
        if [ $((r % 2)) -eq 1 ]; then
            o1=$("$b1" | sed -n "s/.*${key}=\([0-9.]*\).*/\1/p")
            o2=$("$b2" | sed -n "s/.*${key}=\([0-9.]*\).*/\1/p")
            o3=$("$b3" | sed -n "s/.*${key}=\([0-9.]*\).*/\1/p")
        else
            o3=$("$b3" | sed -n "s/.*${key}=\([0-9.]*\).*/\1/p")
            o2=$("$b2" | sed -n "s/.*${key}=\([0-9.]*\).*/\1/p")
            o1=$("$b1" | sed -n "s/.*${key}=\([0-9.]*\).*/\1/p")
        fi
        v1s="$v1s $o1"
        v2s="$v2s $o2"
        v3s="$v3s $o3"
    done
    local m1 m2 m3
    m1=$(echo "$v1s" | tr ' ' '\n' | grep -v '^$' | sort -n | awk '{a[NR]=$1} END{print a[int((NR+1)/2)]}')
    m2=$(echo "$v2s" | tr ' ' '\n' | grep -v '^$' | sort -n | awk '{a[NR]=$1} END{print a[int((NR+1)/2)]}')
    m3=$(echo "$v3s" | tr ' ' '\n' | grep -v '^$' | sort -n | awk '{a[NR]=$1} END{print a[int((NR+1)/2)]}')
    echo "$m1 $m2 $m3"
}

read -r MM_OFF MM_FAST MM_STRICT <<< "$(median_interleaved_triple "$WORK/matmul_off" "$WORK/matmul_fast" "$WORK/matmul_strict" "time_ms" 7)"
MM_FPCT=$(awk -v o="$MM_OFF" -v f="$MM_FAST" 'BEGIN { printf "%.2f", ((f - o) / o) * 100.0 }')
MM_SPCT=$(awk -v o="$MM_OFF" -v s="$MM_STRICT" 'BEGIN { printf "%.2f", ((s - o) / o) * 100.0 }')

read -r HS_OFF HS_FAST HS_STRICT <<< "$(median_interleaved_triple "$WORK/hash_off" "$WORK/hash_fast" "$WORK/hash_strict" "time_ms" 5)"
HS_FPCT=$(awk -v o="$HS_OFF" -v f="$HS_FAST" 'BEGIN { printf "%.2f", ((f - o) / o) * 100.0 }')
HS_SPCT=$(awk -v o="$HS_OFF" -v s="$HS_STRICT" 'BEGIN { printf "%.2f", ((s - o) / o) * 100.0 }')

read -r SD_OFF SD_FAST SD_STRICT <<< "$(median_interleaved_triple "$WORK/simd_off" "$WORK/simd_fast" "$WORK/simd_strict" "time_ms" 7)"
SD_FPCT=$(awk -v o="$SD_OFF" -v f="$SD_FAST" 'BEGIN { printf "%.2f", ((f - o) / o) * 100.0 }')
SD_SPCT=$(awk -v o="$SD_OFF" -v s="$SD_STRICT" 'BEGIN { printf "%.2f", ((s - o) / o) * 100.0 }')

echo "  bench_matmul: off=${MM_OFF}ms | fast=${MM_FAST}ms (${MM_FPCT}%) | strict=${MM_STRICT}ms (${MM_SPCT}%)"
echo "  bench_hash:   off=${HS_OFF}ms | fast=${HS_FAST}ms (${HS_FPCT}%) | strict=${HS_STRICT}ms (${HS_SPCT}%)"
echo "  bench_simd:   off=${SD_OFF}ms | fast=${SD_FAST}ms (${SD_FPCT}%) | strict=${SD_STRICT}ms (${SD_SPCT}%)"
echo "$OPT_RPT" | grep -i "proof" | head -n 3 || true

awk -v p="$MM_FPCT" -v g="$S6_COMPUTE_GATE_PCT" 'BEGIN { if (p > g) { print "FAIL [S6]: bench_matmul fast overhead " p "% > " g "%" > "/dev/stderr"; exit 1 } }'
awk -v p="$MM_SPCT" -v g="$S6_COMPUTE_GATE_PCT" 'BEGIN { if (p > g) { print "FAIL [S6]: bench_matmul strict overhead " p "% > " g "%" > "/dev/stderr"; exit 1 } }'
awk -v p="$HS_FPCT" -v g="$S6_COMPUTE_GATE_PCT" 'BEGIN { if (p > g) { print "FAIL [S6]: bench_hash fast overhead " p "% > " g "%" > "/dev/stderr"; exit 1 } }'
awk -v p="$HS_SPCT" -v g="$S6_COMPUTE_GATE_PCT" 'BEGIN { if (p > g) { print "FAIL [S6]: bench_hash strict overhead " p "% > " g "%" > "/dev/stderr"; exit 1 } }'
awk -v p="$SD_FPCT" -v g="$S6_COMPUTE_GATE_PCT" 'BEGIN { if (p > g) { print "FAIL [S6]: bench_simd fast overhead " p "% > " g "%" > "/dev/stderr"; exit 1 } }'
awk -v p="$SD_SPCT" -v g="$S6_COMPUTE_GATE_PCT" 'BEGIN { if (p > g) { print "FAIL [S6]: bench_simd strict overhead " p "% > " g "%" > "/dev/stderr"; exit 1 } }'

echo "[S6] 3/3 Measuring bench_mem_modes.fsc across off / fast / strict / provenance (interleaved median of 15)..."
for m in off fast strict provenance; do
    "$FICSHC" -I "$ROOT" -O2 "--memory=$m" "$ROOT/benchmarks/bench_mem_modes.fsc" -o "$WORK/bm_$m"
done

PIN_CMD=()
if command -v taskset >/dev/null 2>&1; then
    PIN_CMD=(taskset -c 0)
fi

OFF_LIST=""; FAST_LIST=""; STRICT_LIST=""; PROV_LIST=""
for m in off fast strict provenance; do
    "${PIN_CMD[@]}" "$WORK/bm_$m" >/dev/null
done
for r in $(seq 1 15); do
    if [ $((r % 2)) -eq 1 ]; then
        OFF_LIST="$OFF_LIST $("${PIN_CMD[@]}" "$WORK/bm_off" | sed -n 's/.*total_ms=\([0-9.]*\).*/\1/p')"
        FAST_LIST="$FAST_LIST $("${PIN_CMD[@]}" "$WORK/bm_fast" | sed -n 's/.*total_ms=\([0-9.]*\).*/\1/p')"
        STRICT_LIST="$STRICT_LIST $("${PIN_CMD[@]}" "$WORK/bm_strict" | sed -n 's/.*total_ms=\([0-9.]*\).*/\1/p')"
        PROV_LIST="$PROV_LIST $("${PIN_CMD[@]}" "$WORK/bm_provenance" | sed -n 's/.*total_ms=\([0-9.]*\).*/\1/p')"
    else
        PROV_LIST="$PROV_LIST $("${PIN_CMD[@]}" "$WORK/bm_provenance" | sed -n 's/.*total_ms=\([0-9.]*\).*/\1/p')"
        STRICT_LIST="$STRICT_LIST $("${PIN_CMD[@]}" "$WORK/bm_strict" | sed -n 's/.*total_ms=\([0-9.]*\).*/\1/p')"
        FAST_LIST="$FAST_LIST $("${PIN_CMD[@]}" "$WORK/bm_fast" | sed -n 's/.*total_ms=\([0-9.]*\).*/\1/p')"
        OFF_LIST="$OFF_LIST $("${PIN_CMD[@]}" "$WORK/bm_off" | sed -n 's/.*total_ms=\([0-9.]*\).*/\1/p')"
    fi
done
med_of() { echo "$1" | tr ' ' '\n' | grep -v '^$' | sort -n | awk '{a[NR]=$1} END{print a[int((NR+1)/2)]}'; }

OFF_TOT=$(med_of "$OFF_LIST")
FAST_TOT=$(med_of "$FAST_LIST")
STRICT_TOT=$(med_of "$STRICT_LIST")
PROV_TOT=$(med_of "$PROV_LIST")

FAST_PCT=$(awk -v o="$OFF_TOT" -v f="$FAST_TOT" 'BEGIN { printf "%.2f", ((f - o) / o) * 100.0 }')
STRICT_PCT=$(awk -v o="$OFF_TOT" -v s="$STRICT_TOT" 'BEGIN { printf "%.2f", ((s - o) / o) * 100.0 }')
PROV_PCT=$(awk -v o="$OFF_TOT" -v p="$PROV_TOT" 'BEGIN { printf "%.2f", ((p - o) / o) * 100.0 }')

echo "  bench_mem_modes: off=${OFF_TOT}ms | fast=${FAST_TOT}ms (${FAST_PCT}%) | strict=${STRICT_TOT}ms (${STRICT_PCT}%) | provenance=${PROV_TOT}ms (${PROV_PCT}%)"

awk -v p="$FAST_PCT" -v g="$S6_FAST_MEM_GATE_PCT" 'BEGIN { if (p > g) { print "FAIL [S6]: --memory=fast churn+scan overhead " p "% > " g "%" > "/dev/stderr"; exit 1 } }'
awk -v p="$STRICT_PCT" -v g="$S6_STRICT_MEM_GATE_PCT" 'BEGIN { if (p > g) { print "FAIL [S6]: --memory=strict overhead " p "% > " g "%" > "/dev/stderr"; exit 1 } }'
awk -v p="$PROV_PCT" -v g="$S6_PROV_MEM_GATE_PCT" 'BEGIN { if (p > g) { print "FAIL [S6]: --memory=provenance overhead " p "% > " g "%" > "/dev/stderr"; exit 1 } }'

echo "[S6] PASS: all runtime & compile-time overhead gates met!"
