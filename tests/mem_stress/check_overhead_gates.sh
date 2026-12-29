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
#   - Self-host compile cost: <= 17.0B retired user instructions (hardware PMU via tests/tools/count_insts.py), falling back to --time-passes <= 1600 ms (best of 3) when PMU is unavailable

set -euo pipefail
export LC_ALL=C

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${FICSHC:-$ROOT/build/ficshc}"
WORK="$(mktemp -d /tmp/ficsh_s6.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT

COMPILER_SRCS=("$ROOT/compiler/ficshc.fsc")

# Default strict local gates (Ryzen 7700X reference); relax noisy-VM ceilings under CI=true
# Instruction-count gate is load-independent (spread <1e-7 on hardware PMU); same ceiling locally and in CI.
# Measured when the gate was set: 15.99B instructions.
S6_COMPILE_GATE_INSTS="${S6_COMPILE_GATE_INSTS:-17000000000}"
if [ "${CI:-}" = "true" ] || [ "${CI:-}" = "1" ]; then
    S6_COMPILE_GATE_MS="${S6_COMPILE_GATE_MS:-3500.0}"
    S6_COMPUTE_GATE_PCT="${S6_COMPUTE_GATE_PCT:-35.0}"
    S6_FAST_MEM_GATE_PCT="${S6_FAST_MEM_GATE_PCT:-35.0}"
    S6_STRICT_MEM_GATE_PCT="${S6_STRICT_MEM_GATE_PCT:-55.0}"
    S6_PROV_MEM_GATE_PCT="${S6_PROV_MEM_GATE_PCT:-65.0}"
else
    S6_COMPILE_GATE_MS="${S6_COMPILE_GATE_MS:-1600.0}"
    S6_COMPUTE_GATE_PCT="${S6_COMPUTE_GATE_PCT:-8.0}"
    S6_FAST_MEM_GATE_PCT="${S6_FAST_MEM_GATE_PCT:-5.0}"
    S6_STRICT_MEM_GATE_PCT="${S6_STRICT_MEM_GATE_PCT:-15.0}"
    S6_PROV_MEM_GATE_PCT="${S6_PROV_MEM_GATE_PCT:-25.0}"
fi

COUNT_INSTS="$ROOT/tests/tools/count_insts.py"
USED_INST_GATE=0
if [ "${S6_FORCE_WALL_GATE:-0}" != "1" ] && [ -f "$COUNT_INSTS" ] && command -v python3 >/dev/null 2>&1; then
    echo "[S6] 1/3 Measuring self-host compile instructions (gate <= ${S6_COMPILE_GATE_INSTS} insts)..."
    ci_out=$(python3 "$COUNT_INSTS" --runs 1 --quiet -- "$FICSHC" -O2 "${COMPILER_SRCS[@]}" -o "$WORK/ficshc_timed")
    ci_insts=$(echo "$ci_out" | awk '{for(i=1;i<=NF;i++) if($i~/^INSTS=/) {sub(/^INSTS=/,"",$i); print $i}}')
    ci_wall=$(echo "$ci_out" | awk '{for(i=1;i<=NF;i++) if($i~/^WALL_MS=/) {sub(/^WALL_MS=/,"",$i); print $i}}')
    if [ -n "$ci_insts" ] && [ "$ci_insts" -gt 0 ] 2>/dev/null; then
        USED_INST_GATE=1
        echo "  self-host compile: ${ci_insts} insts (${ci_wall} ms wall; gate: <= ${S6_COMPILE_GATE_INSTS} insts)"
        awk -v v="$ci_insts" -v g="$S6_COMPILE_GATE_INSTS" 'BEGIN { if (v > g) { print "FAIL [S6]: self-host compile instructions " v " > " g > "/dev/stderr"; exit 1 } }'
    else
        echo "  note: hardware PMU unavailable (INSTS=${ci_insts:-none}); falling back to wall-time gate"
    fi
fi
if [ "$USED_INST_GATE" -eq 0 ]; then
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
fi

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

# Keep benchmarks on one allowed CPU, respecting an outer taskset or cpuset.
# Leave compiler invocations and hosts without taskset on inherited affinity.
PIN_CMD=()
if command -v taskset >/dev/null 2>&1 && [[ -r /proc/self/status ]]; then
    first_cpu=$(awk '/^Cpus_allowed_list:/ {split($2, cpu, /[-,]/); print cpu[1]}' /proc/self/status)
    if [[ $first_cpu =~ ^[0-9]+$ ]] && taskset -c "$first_cpu" true 2>/dev/null; then
        PIN_CMD=(taskset -c "$first_cpu")
    fi
fi

# Validate warmups too. Print a single positive timing and its result token.
run_sample() {
    local field=$1 bin=$2 out token key val value kind check_value field_count check_count
    local -a tokens
    out=$("${PIN_CMD[@]}" "$bin") || { echo "FAIL [S6]: benchmark failed: $bin" >&2; return 1; }
    field_count=0; check_count=0; value=""; kind=""; check_value=""
    if [[ $out == *$'\n'* ]]; then
        echo "FAIL [S6]: multiple output lines from $bin" >&2
        return 1
    fi
    read -r -a tokens <<< "$out"
    for token in "${tokens[@]}"; do
        case "$token" in
            *"="*) ;;
            *) echo "FAIL [S6]: malformed output from $bin: '$out'" >&2; return 1 ;;
        esac
        key=${token%%=*}; val=${token#*=}
        if [ "$key" = "$field" ]; then
            field_count=$((field_count+1))
            if ! [[ $val =~ ^[0-9]+(\.[0-9]+)?$ ]] || [[ $val =~ ^0+(\.0*)?$ ]]; then
                echo "FAIL [S6]: malformed or nonpositive ${field} sample from $bin: '$val'" >&2; return 1
            fi
            value=$val
        elif [ "$key" = "checksum" ]; then
            check_count=$((check_count+1))
            if ! [[ $val =~ ^-?[0-9]+(\.[0-9]+)?$ ]]; then
                echo "FAIL [S6]: malformed checksum from $bin: '$val'" >&2; return 1
            fi
            kind="checksum"; check_value=$val
        elif [ "$key" = "digest" ]; then
            check_count=$((check_count+1))
            if ! [[ $val =~ ^0x[0-9a-fA-F]+$ ]]; then
                echo "FAIL [S6]: malformed digest from $bin: '$val'" >&2; return 1
            fi
            kind="digest"; check_value=$val
        fi
    done
    if [ "$field_count" -ne 1 ] || [ "$check_count" -ne 1 ]; then
        echo "FAIL [S6]: missing or duplicate ${field}/checksum or digest from $bin: '$out'" >&2; return 1
    fi
    printf '%s %s=%s\n' "$value" "$kind" "$check_value"
}

# Warm up every binary once, then rotate the starting binary each round.
# Reverse direction after a full cycle so every binary leads in both directions.
# Report one median per binary in argument order, using every timed sample.
timed_median() {
    local field=$1 rounds=$2
    shift 2
    local -a bins=("$@") samples=() medians=()
    local count=$# r step idx direction sample value result expected="" median
    for ((r=-1; r<rounds; r++)); do
        direction=1
        if (( r / count % 2 == 1 )); then direction=-1; fi
        for ((step=0; step<count; step++)); do
            if (( r < 0 )); then
                idx=$step
            else
                idx=$(( (r + direction * step + count) % count ))
            fi
            sample=$(run_sample "$field" "${bins[idx]}") || return 1
            read -r value result <<< "$sample"
            if [[ -z $expected ]]; then expected=$result; fi
            if [[ $result != "$expected" ]]; then
                echo "FAIL [S6]: ${bins[idx]} returned $result, expected $expected" >&2
                return 1
            fi
            if (( r < 0 )); then
                samples[idx]=""
            else
                samples[idx]+="$value"$'\n'
            fi
        done
    done
    for ((idx=0; idx<count; idx++)); do
        median=$(printf '%s' "${samples[idx]}" | sort -n |
            awk -v n="$rounds" '{a[NR]=$1} END {if (NR != n) exit 1; print a[int((n+1)/2)]}') || return 1
        medians+=("$median")
    done
    echo "${medians[*]}"
}

# The short matrix and memory benchmarks vary between processes. Give them
# longer fixed runs without changing the work or excluding slow samples.
MM_MED=$(timed_median "time_ms" 105 "$WORK/matmul_off" "$WORK/matmul_fast" "$WORK/matmul_strict")
read -r MM_OFF MM_FAST MM_STRICT <<< "$MM_MED"
MM_FPCT=$(awk -v o="$MM_OFF" -v f="$MM_FAST" 'BEGIN { printf "%.2f", ((f - o) / o) * 100.0 }')
MM_SPCT=$(awk -v o="$MM_OFF" -v s="$MM_STRICT" 'BEGIN { printf "%.2f", ((s - o) / o) * 100.0 }')

HS_MED=$(timed_median "time_ms" 5 "$WORK/hash_off" "$WORK/hash_fast" "$WORK/hash_strict")
read -r HS_OFF HS_FAST HS_STRICT <<< "$HS_MED"
HS_FPCT=$(awk -v o="$HS_OFF" -v f="$HS_FAST" 'BEGIN { printf "%.2f", ((f - o) / o) * 100.0 }')
HS_SPCT=$(awk -v o="$HS_OFF" -v s="$HS_STRICT" 'BEGIN { printf "%.2f", ((s - o) / o) * 100.0 }')

SD_MED=$(timed_median "time_ms" 7 "$WORK/simd_off" "$WORK/simd_fast" "$WORK/simd_strict")
read -r SD_OFF SD_FAST SD_STRICT <<< "$SD_MED"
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

echo "[S6] 3/3 Measuring bench_mem_modes.fsc across off / fast / strict / provenance (interleaved median of 61)..."
for m in off fast strict provenance; do
    "$FICSHC" -I "$ROOT" -O2 "--memory=$m" "$ROOT/benchmarks/bench_mem_modes.fsc" -o "$WORK/bm_$m"
done

BM_MED=$(timed_median "total_ms" 61 "$WORK/bm_off" "$WORK/bm_fast" "$WORK/bm_strict" "$WORK/bm_provenance")
read -r OFF_TOT FAST_TOT STRICT_TOT PROV_TOT <<< "$BM_MED"

FAST_PCT=$(awk -v o="$OFF_TOT" -v f="$FAST_TOT" 'BEGIN { printf "%.2f", ((f - o) / o) * 100.0 }')
STRICT_PCT=$(awk -v o="$OFF_TOT" -v s="$STRICT_TOT" 'BEGIN { printf "%.2f", ((s - o) / o) * 100.0 }')
PROV_PCT=$(awk -v o="$OFF_TOT" -v p="$PROV_TOT" 'BEGIN { printf "%.2f", ((p - o) / o) * 100.0 }')

echo "  bench_mem_modes: off=${OFF_TOT}ms | fast=${FAST_TOT}ms (${FAST_PCT}%) | strict=${STRICT_TOT}ms (${STRICT_PCT}%) | provenance=${PROV_TOT}ms (${PROV_PCT}%)"

awk -v p="$FAST_PCT" -v g="$S6_FAST_MEM_GATE_PCT" 'BEGIN { if (p > g) { print "FAIL [S6]: --memory=fast churn+scan overhead " p "% > " g "%" > "/dev/stderr"; exit 1 } }'
awk -v p="$STRICT_PCT" -v g="$S6_STRICT_MEM_GATE_PCT" 'BEGIN { if (p > g) { print "FAIL [S6]: --memory=strict overhead " p "% > " g "%" > "/dev/stderr"; exit 1 } }'
awk -v p="$PROV_PCT" -v g="$S6_PROV_MEM_GATE_PCT" 'BEGIN { if (p > g) { print "FAIL [S6]: --memory=provenance overhead " p "% > " g "%" > "/dev/stderr"; exit 1 } }'

echo "[S6] PASS: all runtime & compile-time overhead gates met!"
