#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
mkdir -p build/bench

FICSHC="$ROOT/build/ficshc"
"$FICSHC" -O2 --memory=off benchmarks/fsprof.fs -o build/bench/fsprof
FSPROF="$ROOT/build/bench/fsprof"

measure_cmd_ms() {
    t0=$(date +%s%N)
    "$@" >/dev/null 2>&1
    t1=$(date +%s%N)
    awk -v a="$t0" -v b="$t1" 'BEGIN { printf "%.2f", (b - a) / 1000000.0 }'
}

run_median() {
    bin="$1"
    vals=""
    last=""
    for k in 1 2 3 4 5; do
        out=$("$bin")
        last="$out"
        ms=$(echo "$out" | sed -n 's/.*time_ms=\([0-9.]*\).*/\1/p')
        if [ -z "$ms" ]; then
            ms=$(echo "$out" | sed -n 's/.*total_ms=\([0-9.]*\).*/\1/p')
        fi
        vals="${vals}${ms}\n"
    done
    med=$(printf "$vals" | sort -n | sed -n '3p')
    printf "%8s ms | %s\n" "$med" "$last"
}

echo "=============================================================================="
echo "  FicshScript 1.0.0 Head-to-Head Benchmark Suite (Post Phase A-E Optimizations)"
echo "=============================================================================="
echo "CPU: $(lscpu | grep 'Model name' | sed 's/.*: *//')"
echo "Compilers:"
echo "  ficshc: $($FICSHC --version 2>&1)"
echo "  gcc:    $(gcc --version | head -n 1)"
echo "  clang:  $(clang --version | head -n 1)"
echo "  v:      $(v --version)"
echo ""

echo "--- [1] Compile Speed & Binary Size (Baseline x86-64) ---"
for b in bench_simd bench_int bench_matmul bench_hash bench_mem_modes; do
    t_fs_fast=$(measure_cmd_ms "$FICSHC" -O2 --cpu=baseline --memory=fast "benchmarks/${b}.fs" -o "build/bench/${b}_fs_fast")
    t_fs_off=$(measure_cmd_ms "$FICSHC" -O2 --cpu=baseline --memory=off "benchmarks/${b}.fs" -o "build/bench/${b}_fs_off")
    "$FICSHC" -O3 --cpu=baseline --memory=fast "benchmarks/${b}.fs" -o "build/bench/${b}_fs_o3_fast"
    "$FICSHC" -O3 --cpu=baseline --memory=off  "benchmarks/${b}.fs" -o "build/bench/${b}_fs_o3_off"
    t_gcc=$(measure_cmd_ms gcc -O2 -march=x86-64 "benchmarks/${b}.c" -o "build/bench/${b}_gcc_o2")
    gcc -O3 -march=x86-64 "benchmarks/${b}.c" -o "build/bench/${b}_gcc_o3"
    t_cl2=$(measure_cmd_ms clang -O2 -march=x86-64 "benchmarks/${b}.c" -o "build/bench/${b}_clang_o2")
    clang -O3 -march=x86-64 "benchmarks/${b}.c" -o "build/bench/${b}_clang_o3"
    t_v=$(measure_cmd_ms v -prod "benchmarks/${b}.v" -o "build/bench/${b}_v")
    s_fs=$(stat -c%s "build/bench/${b}_fs_fast")
    s_fs0=$(stat -c%s "build/bench/${b}_fs_off")
    s_gcc=$(stat -c%s "build/bench/${b}_gcc_o2")
    s_v=$(stat -c%s "build/bench/${b}_v")
    printf "%-15s | compile(ms): ficshc=%6s  gcc-O2=%6s  clang-O2=%6s  v-prod=%7s | size(B): fs_fast=%6d fs_off=%6d gcc=%6d v=%7d\n" \
        "$b" "$t_fs_fast" "$t_gcc" "$t_cl2" "$t_v" "$s_fs" "$s_fs0" "$s_gcc" "$s_v"
done

# AVX2/FMA SIMD builds (--cpu=x86-64-v3 vs -march=x86-64-v3)
"$FICSHC" -O2 --cpu=x86-64-v3 --memory=fast benchmarks/bench_simd_avx2.fs -o build/bench/bench_simd_avx2_fs_fast
"$FICSHC" -O3 --cpu=x86-64-v3 --memory=fast benchmarks/bench_simd_avx2.fs -o build/bench/bench_simd_avx2_fs_o3_fast
"$FICSHC" -O3 --cpu=x86-64-v3 --memory=off  benchmarks/bench_simd_avx2.fs -o build/bench/bench_simd_avx2_fs_off
gcc   -O3 -march=x86-64-v3 benchmarks/bench_simd_avx2.c -o build/bench/bench_simd_avx2_gcc_v3
clang -O3 -march=x86-64-v3 benchmarks/bench_simd_avx2.c -o build/bench/bench_simd_avx2_clang_v3

# Auto-vectorized AVX2 matmul builds
"$FICSHC" -O2 --cpu=x86-64-v3 --memory=fast benchmarks/bench_matmul.fs -o build/bench/bench_matmul_fs_v3_fast
"$FICSHC" -O3 --cpu=x86-64-v3 --fast-math --memory=fast benchmarks/bench_matmul.fs -o build/bench/bench_matmul_fs_v3_fm
gcc   -O3 -march=x86-64-v3 benchmarks/bench_matmul.c -o build/bench/bench_matmul_gcc_v3
clang -O3 -march=x86-64-v3 benchmarks/bench_matmul.c -o build/bench/bench_matmul_clang_v3

# Strict & provenance memory modes
"$FICSHC" -O2 --cpu=baseline --memory=strict     benchmarks/bench_mem_modes.fs -o build/bench/bench_mem_modes_fs_strict
"$FICSHC" -O2 --cpu=baseline --memory=provenance benchmarks/bench_mem_modes.fs -o build/bench/bench_mem_modes_fs_prov

echo ""
echo "--- [2] Runtime Performance (Median of 5 runs, identical checksums) ---"

echo ""
echo ">> Benchmark A1: SIMD f32x4 Vector Transform (204.8M float ops, Baseline x86-64 SSE2)"
printf "  %-34s: " "ficshc -O2 --memory=fast (def)"; run_median build/bench/bench_simd_fs_fast
printf "  %-34s: " "ficshc -O2 --memory=off";       run_median build/bench/bench_simd_fs_off
printf "  %-34s: " "ficshc -O3 --memory=fast";      run_median build/bench/bench_simd_fs_o3_fast
printf "  %-34s: " "gcc    -O2 -march=x86-64";      run_median build/bench/bench_simd_gcc_o2
printf "  %-34s: " "gcc    -O3 -march=x86-64";      run_median build/bench/bench_simd_gcc_o3
printf "  %-34s: " "clang  -O2 -march=x86-64";      run_median build/bench/bench_simd_clang_o2
printf "  %-34s: " "clang  -O3 -march=x86-64";      run_median build/bench/bench_simd_clang_o3
printf "  %-34s: " "v      -prod";                  run_median build/bench/bench_simd_v

echo ""
echo ">> Benchmark A2: Opt-In AVX2+FMA f32x8 Vector Transform (204.8M float ops, x86-64-v3)"
printf "  %-34s: " "ficshc -O2 -cpu=v3 --mem=fast"; run_median build/bench/bench_simd_avx2_fs_fast
printf "  %-34s: " "ficshc -O3 -cpu=v3 --mem=fast"; run_median build/bench/bench_simd_avx2_fs_o3_fast
printf "  %-34s: " "ficshc -O3 -cpu=v3 --mem=off";  run_median build/bench/bench_simd_avx2_fs_off
printf "  %-34s: " "gcc    -O3 -march=x86-64-v3";   run_median build/bench/bench_simd_avx2_gcc_v3
printf "  %-34s: " "clang  -O3 -march=x86-64-v3";   run_median build/bench/bench_simd_avx2_clang_v3

echo ""
echo ">> Benchmark B: Sieve of Eratosthenes (2M) + Quicksort (200K i64)"
printf "  %-34s: " "ficshc -O2 --memory=fast (def)"; run_median build/bench/bench_int_fs_fast
printf "  %-34s: " "ficshc -O2 --memory=off";       run_median build/bench/bench_int_fs_off
printf "  %-34s: " "ficshc -O3 --memory=fast";      run_median build/bench/bench_int_fs_o3_fast
printf "  %-34s: " "gcc    -O2 -march=x86-64";      run_median build/bench/bench_int_gcc_o2
printf "  %-34s: " "gcc    -O3 -march=x86-64";      run_median build/bench/bench_int_gcc_o3
printf "  %-34s: " "clang  -O2 -march=x86-64";      run_median build/bench/bench_int_clang_o2
printf "  %-34s: " "clang  -O3 -march=x86-64";      run_median build/bench/bench_int_clang_o3
printf "  %-34s: " "v      -prod";                  run_median build/bench/bench_int_v

echo ""
echo ">> Benchmark C: 512x512 f32 Matrix Multiply (ikj order, 268.4M FLOPs — Auto-Vectorized!)"
printf "  %-34s: " "ficshc -O2 base --mem=fast (def)"; run_median build/bench/bench_matmul_fs_fast
printf "  %-34s: " "ficshc -O2 base --mem=off";        run_median build/bench/bench_matmul_fs_off
printf "  %-34s: " "ficshc -O3 base --mem=fast";       run_median build/bench/bench_matmul_fs_o3_fast
printf "  %-34s: " "ficshc -O2 v3 --mem=fast";         run_median build/bench/bench_matmul_fs_v3_fast
printf "  %-34s: " "ficshc -O3 v3 --fast-math";        run_median build/bench/bench_matmul_fs_v3_fm
printf "  %-34s: " "gcc    -O2 -march=x86-64";         run_median build/bench/bench_matmul_gcc_o2
printf "  %-34s: " "gcc    -O3 -march=x86-64";         run_median build/bench/bench_matmul_gcc_o3
printf "  %-34s: " "gcc    -O3 -march=x86-64-v3";      run_median build/bench/bench_matmul_gcc_v3
printf "  %-34s: " "clang  -O2 -march=x86-64";         run_median build/bench/bench_matmul_clang_o2
printf "  %-34s: " "clang  -O3 -march=x86-64";         run_median build/bench/bench_matmul_clang_o3
printf "  %-34s: " "clang  -O3 -march=x86-64-v3";      run_median build/bench/bench_matmul_clang_v3
printf "  %-34s: " "v      -prod";                     run_median build/bench/bench_matmul_v

echo ""
echo ">> Benchmark D: FNV-1a + Table-Driven IEEE CRC32 (128 MB hashed)"
printf "  %-34s: " "ficshc -O2 --memory=fast (def)"; run_median build/bench/bench_hash_fs_fast
printf "  %-34s: " "ficshc -O2 --memory=off";       run_median build/bench/bench_hash_fs_off
printf "  %-34s: " "ficshc -O3 --memory=fast";      run_median build/bench/bench_hash_fs_o3_fast
printf "  %-34s: " "gcc    -O2 -march=x86-64";      run_median build/bench/bench_hash_gcc_o2
printf "  %-34s: " "gcc    -O3 -march=x86-64";      run_median build/bench/bench_hash_gcc_o3
printf "  %-34s: " "clang  -O2 -march=x86-64";      run_median build/bench/bench_hash_clang_o2
printf "  %-34s: " "clang  -O3 -march=x86-64";      run_median build/bench/bench_hash_clang_o3
printf "  %-34s: " "v      -prod";                  run_median build/bench/bench_hash_v

echo ""
echo ">> Benchmark E: Memory Verification Tier Overhead (20K alloc/free + 4M Vec scan)"
printf "  %-34s: " "ficshc -O2 --memory=off";        run_median build/bench/bench_mem_modes_fs_off
printf "  %-34s: " "ficshc -O2 --memory=fast (def)"; run_median build/bench/bench_mem_modes_fs_fast
printf "  %-34s: " "ficshc -O2 --memory=strict";     run_median build/bench/bench_mem_modes_fs_strict
printf "  %-34s: " "ficshc -O2 --memory=provenance"; run_median build/bench/bench_mem_modes_fs_prov
printf "  %-34s: " "gcc    -O2 (glibc malloc/free)"; run_median build/bench/bench_mem_modes_gcc_o2
printf "  %-34s: " "clang  -O2 (glibc malloc/free)"; run_median build/bench/bench_mem_modes_clang_o2
printf "  %-34s: " "v      -prod (Boehm GC)";        run_median build/bench/bench_mem_modes_v

echo ""
echo "--- [3] Optimization Level Matrix (-O0 / -O1 / -O2 / -O3 / -Os / -Oz) ---"
echo "  [A] bench_matmul.fs (--cpu=baseline --memory=fast):"
for ol in -O0 -O1 -O2 -O3 -Os -Oz; do
    cms=$(measure_cmd_ms "$FICSHC" $ol --cpu=baseline --memory=fast benchmarks/bench_matmul.fs -o "build/bench/mm_${ol}")
    sz=$(stat -c%s "build/bench/mm_${ol}")
    prof=$("$FSPROF" "build/bench/mm_${ol}" | tr '\n' ' ')
    printf "    %-4s | compile=%6s ms | size=%6d B | %s\n" "$ol" "$cms" "$sz" "$prof"
done

echo ""
echo "  [B] Self-Hosting Compiler (14 files, compile speed, Peak RSS & binary size):"
COMP_SRCS="compiler/common.fs compiler/host_linux.fs compiler/types.fs compiler/lexer.fs compiler/ir.fs compiler/ir_opt.fs compiler/mem_audit.fs compiler/mem_rt.fs compiler/frontend_decl.fs compiler/frontend_expr.fs compiler/enc_x64.fs compiler/backend_x64.fs compiler/emit_elf64.fs compiler/emit_pe64.fs compiler/main.fs"
LOC=$(cat $COMP_SRCS | wc -l)
echo "  Codebase: $LOC lines across 14 files"
for cfg in "-O0 --memory=fast" "-O1 --memory=fast" "-O2 --memory=fast --no-mem-audit" "-O2 --memory=fast" "-O2 --memory=off" "-O3 --memory=fast" "-Os --memory=fast" "-Oz --memory=fast" "-Oz --memory=off"; do
    prof=$("$FSPROF" "$FICSHC" $cfg $COMP_SRCS -o build/bench/self_tmp 2>/dev/null | tr '\n' ' ')
    ms=$(echo "$prof" | sed -n 's/.*wall_ms=\([0-9.]*\).*/\1/p')
    rss=$(echo "$prof" | sed -n 's/.*rss_kb=\([0-9]*\).*/\1/p')
    lps=$(awk -v loc="$LOC" -v ms="$ms" 'BEGIN { if (ms > 0) printf "%.0f", loc / (ms / 1000.0); else print 0 }')
    sz=$(stat -c%s build/bench/self_tmp)
    printf "    ficshc %-32s: %7s ms (%8s LOC/s)  rss=%6s KB  bin=%6d B\n" "$cfg" "$ms" "$lps" "$rss" "$sz"
done
