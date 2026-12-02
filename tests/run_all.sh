#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# =============================================================================
# tests/run_all.sh — FicshScript Master Clean-Room Regression Suite
# =============================================================================
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PREV_VER="$(tr -d ' \t\r\n' < PREV_RELEASE)"
EXPECT_VER="$(awk '/^const FICSHC_VER_/{v[$2]=$4} END{print v["FICSHC_VER_YEAR"]"."v["FICSHC_VER_MAJOR"]"."v["FICSHC_VER_MINOR"]"."v["FICSHC_VER_PATCH"]}' compiler/common.fs)"

echo "=============================================================================="
echo "  FicshScript ${EXPECT_VER} Clean-Room Verification & Regression Suite"
echo "=============================================================================="

echo ""
echo "[Step 1/11] Self-hosting compiler from previous release v${PREV_VER} (stage2 == stage3)..."
if [ -n "${PREV_FICSHC:-}" ]; then
    rm -rf build
    ./build.sh "$PREV_FICSHC"
else
    # Preserve cached build/prev across clean runs if present, otherwise fetch verified release
    if [ -d build/prev ]; then
        mv build/prev /tmp/ficsh_prev_cache_$$
        rm -rf build
        mkdir -p build
        mv /tmp/ficsh_prev_cache_$$ build/prev
    else
        rm -rf build
    fi
    ./build.sh --fetch
fi
./build/ficshc --version 2>&1 | grep -q "ficshc ${EXPECT_VER} "
./build/ficshc -O2 -o build/test_fs1 tests/test_fs1.fs
./build/test_fs1
./build/ficshc -O2 -o build/test_full_lang tests/test_full_lang.fs
./build/test_full_lang
./build/ficshc -O2 -I . -o build/test_std tests/test_std.fs
./build/test_std
./build/ficshc -O2 -o build/test_dyn_elf tests/test_dyn_elf.fs
./build/test_dyn_elf
rm -f build/test_fs1 build/test_full_lang build/test_std build/test_dyn_elf
echo "  OK: ficshc ${EXPECT_VER} compiled from v${PREV_VER} and passed core smoke suite!"

echo ""
echo "[Step 2/11] Verifying SHA-256 self-hosting fixpoint (--memory=fast & --memory=off)..."
sha256sum build/ficshc_s2 build/ficshc_s3
cmp build/ficshc_s2 build/ficshc_s3
COMP_SRCS="compiler/common.fs compiler/host_linux.fs compiler/host_cpu_x64.fs compiler/types.fs compiler/lexer.fs compiler/ir.fs compiler/frontend_decl.fs compiler/frontend_expr.fs compiler/mem_audit.fs compiler/mem_rt.fs compiler/ir_opt.fs compiler/ra_core.fs compiler/enc_x64.fs compiler/backend_x64.fs compiler/enc_arm64.fs compiler/backend_arm64.fs compiler/emit_elf64.fs compiler/emit_pe64.fs compiler/sha256.fs compiler/emit_macho64.fs compiler/main.fs"
./build/ficshc -O2 --memory=off $COMP_SRCS -o build/ficshc_off_s2
./build/ficshc_off_s2 -O2 --memory=off $COMP_SRCS -o build/ficshc_off_s3
sha256sum build/ficshc_off_s2 build/ficshc_off_s3
cmp build/ficshc_off_s2 build/ficshc_off_s3
echo "  OK: Both --memory=fast and --memory=off fixpoints are bit-for-bit identical!"

echo ""
echo "[Step 3/11] Auditing baseline x86-64 (2008+) ISA purity (ZERO post-SSE3 insns)..."
FORBIDDEN='pmulld|popcnt|lzcnt|tzcnt|vfmadd|vaddps|vpaddd|vmovups|vzeroupper|andn|bextr|blsi|blsr|shlx|shrx|sarx|mulx|rorx'
if objdump -d build/ficshc | grep -E "[[:space:]]($FORBIDDEN)[[:space:]]"; then
    echo "FAIL: Non-baseline instruction detected in build/ficshc!"
    exit 1
fi
./build/ficshc -O2 --cpu=baseline tests/test_full_lang.fs -o build/test_full_lang_base
if objdump -d build/test_full_lang_base | grep -E "[[:space:]]($FORBIDDEN)[[:space:]]"; then
    echo "FAIL: Non-baseline instruction detected in baseline test_full_lang!"
    exit 1
fi
echo "  OK: ZERO SSE4.1/4.2/POPCNT/BMI/AVX/FMA instructions in baseline binaries!"

echo ""
echo "[Step 4/11] Phase 1 language, Dual-ABI, generics, CPU profiles & Phase B-E opt suites..."
./build/ficshc -O2 tests/test_phase1.fs -o build/test_phase1
./build/test_phase1
rm -rf build/mod_iso_test && mkdir -p build/mod_iso_test/a build/mod_iso_test/b
printf 'const VAL = 10\nenum Tag { Kind = 100 }\nstruct Node { x: i64 }\nfn make() -> Node { return Node { x: VAL + Tag.Kind } }\n' > build/mod_iso_test/a/util.fs
printf 'const VAL = 20\nenum Tag { Kind = 200 }\nstruct Node { x: i64, y: i64 }\nfn make() -> Node { return Node { x: VAL, y: Tag.Kind } }\n' > build/mod_iso_test/b/util.fs
printf 'import a.util as au\nimport b.util as bu\nfn main() -> i64 {\n    let na: au.Node = au.make()\n    let nb: bu.Node = bu.make()\n    let la = au.Node { x: au.VAL + au.Tag.Kind }\n    let lb = bu.Node { x: bu.VAL, y: bu.Tag.Kind }\n    if sizeof(au.Node) != 8 || sizeof(bu.Node) != 16 { return 1 }\n    if na.x != 110 || la.x != 110 || nb.x != 20 || nb.y != 200 || lb.x != 20 || lb.y != 200 { return 2 }\n    return 0\n}\n' > build/mod_iso_test/main.fs
./build/ficshc -O2 -I build/mod_iso_test build/mod_iso_test/main.fs -o build/mod_iso_test/app
./build/mod_iso_test/app
rm -rf build/mod_iso_test
echo "  OK: Same-basename multi-module isolation (a/util.fs vs b/util.fs) passed!"
./build/ficshc -O2 --cpu=x86-64-v3 tests/test_phase2_avx2.fs -o build/test_phase2_avx2_v3
if grep -q "avx2" /proc/cpuinfo 2>/dev/null && grep -q "fma" /proc/cpuinfo 2>/dev/null; then
    ./build/test_phase2_avx2_v3
    ./build/ficshc -O2 --cpu=native tests/test_phase2_avx2.fs -o build/test_phase2_avx2_native
    ./build/test_phase2_avx2_native
else
    echo "  (host CPU lacks AVX2/FMA; compiled v3 binary and skipping runtime execution)"
fi
if ./build/ficshc -O2 --cpu=baseline tests/test_phase2_avx2.fs -o build/tmp_reject >/dev/null 2>&1; then
    echo "FAIL: baseline accepted AVX2!"
    exit 1
fi
if ./build/ficshc -O2 --cpu=x86-64-v2 tests/test_phase2_avx2.fs -o build/tmp_reject >/dev/null 2>&1; then
    echo "FAIL: x86-64-v2 accepted AVX2!"
    exit 1
fi
echo "  OK: Baseline & v2 cleanly reject AVX2; v3 & native pass!"
for ol in -O0 -O1 -O2 -O3 -Os -Oz; do
    ./build/ficshc $ol --memory=fast tests/test_phase_bc_opts.fs -o build/test_bc_$ol
    ./build/test_bc_$ol >/dev/null
done
echo "  OK: Phase B/C magic-div, unroll & 0-trip suite passed across -O0/-O1/-O2/-O3/-Os/-Oz!"
for cpu in baseline x86-64-v2 x86-64-v3 native; do
    ./build/ficshc -O2 --cpu=$cpu tests/test_phase_d_autovec.fs -o build/test_d_$cpu
    if [ "$cpu" = "baseline" ] || [ "$cpu" = "native" ] || \
       ([ "$cpu" = "x86-64-v2" ] && grep -q "sse4_2" /proc/cpuinfo 2>/dev/null) || \
       ([ "$cpu" = "x86-64-v3" ] && grep -q "avx2" /proc/cpuinfo 2>/dev/null); then
        ./build/test_d_$cpu >/dev/null
    fi
done
./build/ficshc -O3 --cpu=native --fast-math tests/test_phase_d_autovec.fs -o build/test_d_fm
./build/test_d_fm >/dev/null
if objdump -d build/test_d_baseline | grep -E "[[:space:]]($FORBIDDEN)[[:space:]]"; then
    echo "FAIL: Non-baseline instruction leaked into baseline auto-vectorized binary!"
    exit 1
fi
echo "  OK: Phase D auto-vectorization + runtime alias guard passed across all CPU profiles!"

echo ""
echo "[Step 5/11] Verifying native ELF64 debug symbol table (objdump -t)..."
objdump -t build/test_phase1 | grep -q " main$"
echo "  OK: Native ELF64 .symtab resolves FicshScript symbols!"

echo ""
echo "[Step 6/11] Static CFG Memory Auditor regression suite..."
./tests/test_mem_audit.sh

echo ""
echo "[Step 7/11] Tiered Runtime Memory Verification regression suite (all 4 modes)..."
./tests/test_mem_rt.sh

echo ""
echo "[Step 8/11] Full Cross-Platform Stdlib suite (Linux all 4 modes + Win64 PE32+ under Wine)..."
for mode in fast strict provenance off; do
    ./build/ficshc -O2 --memory=$mode tests/test_std_full.fs -o build/test_std_full_$mode
    ./build/test_std_full_$mode
done
if command -v wine >/dev/null 2>&1; then
    ./build/ficshc -O2 --target=x86_64-windows tests/test_phase1_win64.fs -o build/test_phase1_win64.exe
    WINEDEBUG=-all wine build/test_phase1_win64.exe
    for mode in fast strict provenance off; do
        ./build/ficshc -O2 --target=x86_64-windows --memory=$mode tests/test_std_win64.fs -o build/test_std_win64_$mode.exe
        WINEDEBUG=-all wine build/test_std_win64_$mode.exe
    done
    ./build/ficshc -O3 --target=x86_64-windows tests/test_std_win64.fs -o build/test_std_win64_o3.exe
    WINEDEBUG=-all wine build/test_std_win64_o3.exe
    ./build/ficshc -Oz --target=x86_64-windows tests/test_std_win64.fs -o build/test_std_win64_oz.exe
    WINEDEBUG=-all wine build/test_std_win64_oz.exe
    rm -f ficsh_win64_open_test.tmp
    echo "  OK: Win64 PE32+ cross-compiled executables verified under Wine (-O2/-O3/-Oz, all 4 memory modes)!"
else
    echo "  (wine not installed; skipping Win64 runtime execution)"
fi

echo ""
echo "[Step 9/11] First-Class Multithreading: atomics, litmus, stress (all 4 memory modes + Wine)..."
# 9a. Verify compile-time rejection of invalid atomic memory orderings
for bad_code in \
    'fn main() -> i64 { var x: i64 = 0; return atomic_load_ord(&x, 2) }' \
    'fn main() -> i64 { var x: i64 = 0; atomic_store_ord(&x, 1, 1); return 0 }' \
    'fn main() -> i64 { var x: i64 = 0; var e: i64 = 0; atomic_cas_ord(&x, &e, 1, 2, 1); return 0 }' \
    'fn main() -> i64 { atomic_fence_ord(0); return 0 }'
do
    printf '%s\n' "$bad_code" > build/tmp_bad_ord.fs
    if ./build/ficshc build/tmp_bad_ord.fs -o build/tmp_bad_ord >/dev/null 2>&1; then
        echo "FAIL: invalid atomic ordering accepted: $bad_code"
        exit 1
    fi
done
rm -f build/tmp_bad_ord.fs build/tmp_bad_ord
echo "  OK: Invalid atomic memory orderings cleanly rejected at compile time!"

# 9b. Verify --single-threaded compiles out locks in allocator & verifier
./build/ficshc -O2 --single-threaded --memory=fast tests/test_std_full.fs -o build/test_st_audit
for fn_name in heap_alloc heap_free __ficsh_rt_on_alloc; do
    if objdump -d build/test_st_audit | awk "/<$fn_name>:/,/^$/" | grep -qE "lock |xchg |pause"; then
        echo "FAIL: Lock/atomic instruction leaked into --single-threaded $fn_name!"
        exit 1
    fi
done
echo "  OK: --single-threaded compiles out all allocator & verifier locking instructions!"

# 9c. Atomic & Memory-Ordering Litmus Suite (Linux + baseline ISA audit + Wine)
./build/ficshc -O2 --cpu=baseline tests/test_mt_litmus.fs -o build/test_mt_litmus
if objdump -d build/test_mt_litmus | grep -E "[[:space:]]($FORBIDDEN)[[:space:]]"; then
    echo "FAIL: Non-baseline instruction leaked into test_mt_litmus!"
    exit 1
fi
./build/test_mt_litmus

# 9d. High-Contention Multithreading & Concurrent Allocator Stress Suite (Linux all 4 memory modes)
for mode in fast strict provenance off; do
    ./build/ficshc -O2 --cpu=baseline --memory=$mode tests/test_mt_stress.fs -o build/test_mt_stress_$mode
    ./build/test_mt_stress_$mode
done
if objdump -d build/test_mt_stress_fast | grep -E "[[:space:]]($FORBIDDEN)[[:space:]]"; then
    echo "FAIL: Non-baseline instruction leaked into test_mt_stress_fast!"
    exit 1
fi

# 9e. Pre-Release Hardening: Randomized Allocator (0B..98KB), 3-Stage Cross-Thread Frees & 1.5s Soak (all 4 memory modes)
for mode in fast strict provenance off; do
    ./build/ficshc -O2 --cpu=baseline --memory=$mode tests/test_mt_hardening.fs -o build/test_mt_hardening_$mode
    ./build/test_mt_hardening_$mode
done

# 9f. Win64 PE32+ Multithreading & Hardening Verification under Wine (not bare-metal Windows)
if command -v wine >/dev/null 2>&1; then
    ./build/ficshc -O2 --target=x86_64-windows tests/test_mt_litmus.fs -o build/test_mt_litmus.exe
    WINEDEBUG=-all wine build/test_mt_litmus.exe
    ./build/ficshc -O2 --target=x86_64-windows --memory=fast tests/test_mt_stress.fs -o build/test_mt_stress_fast.exe
    WINEDEBUG=-all wine build/test_mt_stress_fast.exe
    ./build/ficshc -O2 --target=x86_64-windows --memory=strict tests/test_mt_stress.fs -o build/test_mt_stress_strict.exe
    WINEDEBUG=-all wine build/test_mt_stress_strict.exe
    ./build/ficshc -O2 --target=x86_64-windows --memory=fast tests/test_mt_hardening.fs -o build/test_mt_hardening_fast.exe
    WINEDEBUG=-all wine build/test_mt_hardening_fast.exe
    ./build/ficshc -O2 --target=x86_64-windows --memory=strict tests/test_mt_hardening.fs -o build/test_mt_hardening_strict.exe
    WINEDEBUG=-all wine build/test_mt_hardening_strict.exe
    echo "  OK: Win64 PE32+ MT litmus, stress & hardening suites verified under Wine!"
fi

echo ""
echo "[Step 10/11] Malformed-input & CLI fuzz diagnostic suite (zero crashes)..."
./tests/test_fuzz_errors.sh

echo ""
echo "[Step 11/11] Multi-platform cross-target, .so dlopen/dlsym & Mach-O/ARM64 audit..."
./tests/test_cross_targets.sh

echo ""
echo "=============================================================================="
echo "  ALL FICSHSCRIPT ${EXPECT_VER} VERIFICATION & REGRESSION SUITES PASSED!"
echo "=============================================================================="
