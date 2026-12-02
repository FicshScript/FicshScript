#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# =============================================================================
# benchmarks/run_mt_benchmarks.sh — Reproducible Multithreading Benchmark Runner
# Records host environment, single-threaded MT-check overhead, physical-core
# 1:1 scaling (pinned to physical cores 0..N-1), and unpinned SMT scaling.
# =============================================================================
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ ! -x build/ficshc ]; then
    echo "error: build/ficshc not found; run ./build.sh --fetch first" >&2
    exit 1
fi

mkdir -p build/bench

echo "=============================================================================="
echo "  FicshScript Reproducible Multithreading Benchmark Report"
echo "=============================================================================="
echo "Date (UTC) : $(date -u '+%Y-%m-%d %H:%M:%S UTC')"
echo "Git Commit : $(git rev-parse --short HEAD 2>/dev/null || echo 'unknown')"
echo "Compiler   : $(./build/ficshc --version 2>&1 | head -n 1)"
echo "OS / Kernel: $(uname -srm)"
CPU_MODEL="$(grep -m1 'model name' /proc/cpuinfo 2>/dev/null | cut -d: -f2- | sed 's/^ *//' || echo 'unknown')"
PHYS_CORES="$(lscpu -p=CORE 2>/dev/null | grep -v '^#' | sort -u | wc -l || nproc)"
LOG_CPUS="$(nproc 2>/dev/null || echo 1)"
GOV="$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || echo 'unknown')"
echo "CPU        : $CPU_MODEL ($PHYS_CORES physical cores / $LOG_CPUS logical CPUs)"
echo "Governor   : $GOV"
echo "Flags      : -O2 --cpu=baseline (median of 5 trials after warmup)"

# Detect physical CPU list (one logical CPU per unique physical core)
PIN_LIST="$(lscpu -p=CPU,CORE 2>/dev/null | grep -v '^#' | awk -F, '!seen[$2]++ { if (out != "") out = out ","; out = out $1 } END { print out }')"
FIRST_CPU="$(echo "$PIN_LIST" | cut -d, -f1)"
echo "Core Pin   : physical cores=[$PIN_LIST], single-core=[$FIRST_CPU]"
echo ""

echo "--- [A] Single-Threaded Pre-MT Allocator Overhead (pinned CPU $FIRST_CPU, 2M ops, median of 5) ---"
for mode_flags in \
    "--single-threaded --memory=off" \
    "--memory=off" \
    "--single-threaded --memory=fast" \
    "--memory=fast"
do
    ./build/ficshc -O2 --cpu=baseline $mode_flags benchmarks/bench_mt.fs -o build/bench/bench_st 2>/dev/null
    printf "  %-34s : " "$mode_flags"
    if command -v taskset >/dev/null 2>&1 && [ -n "$FIRST_CPU" ]; then
        taskset -c "$FIRST_CPU" ./build/bench/bench_st | grep "Single-thread pre-MT" | sed 's/.*alloc+free: //'
    else
        ./build/bench/bench_st | grep "Single-thread pre-MT" | sed 's/.*alloc+free: //'
    fi
done

echo ""
echo "--- [B] Physical-Core Pinned Scaling (taskset -c $PIN_LIST, --memory=off) ---"
./build/ficshc -O2 --cpu=baseline --memory=off benchmarks/bench_mt.fs -o build/bench/bench_mt_off 2>/dev/null
if command -v taskset >/dev/null 2>&1 && [ -n "$PIN_LIST" ]; then
    taskset -c "$PIN_LIST" ./build/bench/bench_mt_off
else
    ./build/bench/bench_mt_off
fi

echo ""
echo "--- [C] Physical-Core Pinned Scaling (taskset -c $PIN_LIST, --memory=fast DEFAULT) ---"
./build/ficshc -O2 --cpu=baseline --memory=fast benchmarks/bench_mt.fs -o build/bench/bench_mt_fast 2>/dev/null
if command -v taskset >/dev/null 2>&1 && [ -n "$PIN_LIST" ]; then
    taskset -c "$PIN_LIST" ./build/bench/bench_mt_fast
else
    ./build/bench/bench_mt_fast
fi

echo ""
echo "--- [D] Unpinned All-Logical-CPU Scaling (incl. SMT, --memory=fast DEFAULT) ---"
./build/bench/bench_mt_fast | grep -E "detected CPUs|parallel_for|threads=1 |threads=2 |threads=4 |threads=8 |threads=16 " | head -n 7
