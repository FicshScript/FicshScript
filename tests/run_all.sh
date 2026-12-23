#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Full compiler self-hosting, ISA purity, memory verification, stdlib,
# multithreading, fuzzing, and cross-target regression suite.

set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ "$(uname -s)" = "Darwin" ]; then
    echo "error: tests/run_all.sh is the Linux regression suite (relies on Linux @syscall, sha256sum, x86-64 objdump, and /proc/cpuinfo)." >&2
    echo "On macOS, build ficshc with './build.sh --fetch' and build the macOS verification bundle with './tests/build_macos_suite.sh'." >&2
    exit 1
fi

PREV_VER="$(tr -d ' \t\r\n' < PREV_RELEASE)"
EXPECT_VER="$(awk '/^const FICSHC_VER_/{v[$2]=$4} END{print v["FICSHC_VER_YEAR"]"."v["FICSHC_VER_MAJOR"]"."v["FICSHC_VER_MINOR"]"."v["FICSHC_VER_PATCH"]}' compiler/core/config.fsc)"

echo "FicshScript ${EXPECT_VER} regression suite"

echo ""
echo "[1/14] Building ficshc from previous release v${PREV_VER} (stage2 == stage3)..."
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
./build/ficshc -O2 -o build/test_core tests/test_core.fsc
./build/test_core
./build/ficshc -O2 -o build/test_full_lang tests/test_full_lang.fsc
./build/test_full_lang
./build/ficshc -O2 -I . -o build/test_std tests/test_std.fsc
./build/test_std
./build/ficshc -O2 -o build/test_dyn_elf tests/test_dyn_elf.fsc
./build/test_dyn_elf
rm -f build/test_core build/test_full_lang build/test_std build/test_dyn_elf
echo "  ok: ficshc ${EXPECT_VER} compiled from v${PREV_VER} and passed smoke tests"

echo ""
echo "[2/14] Checking SHA-256 self-hosting fixpoint (--memory=fast and --memory=off)..."
sha256sum build/ficshc_s2 build/ficshc_s3
cmp build/ficshc_s2 build/ficshc_s3
COMP_SRCS="compiler/ficshc.fsc"
./build/ficshc -O2 --memory=off $COMP_SRCS -o build/ficshc_off_s2
./build/ficshc_off_s2 -O2 --memory=off $COMP_SRCS -o build/ficshc_off_s3
sha256sum build/ficshc_off_s2 build/ficshc_off_s3
cmp build/ficshc_off_s2 build/ficshc_off_s3
echo "  ok: --memory=fast and --memory=off fixpoints match"

echo ""
echo "[3/14] Auditing baseline x86-64 ISA purity (SSE/SSE2/SSE3 only)..."
FORBIDDEN='pmulld|popcnt|lzcnt|tzcnt|vfmadd|vaddps|vpaddd|vmovups|vzeroupper|andn|bextr|blsi|blsr|shlx|shrx|sarx|mulx|rorx'
if objdump -d build/ficshc | grep -E "[[:space:]]($FORBIDDEN)[[:space:]]"; then
    echo "FAIL: non-baseline instruction detected in build/ficshc"
    exit 1
fi
./build/ficshc -O2 --cpu=baseline tests/test_full_lang.fsc -o build/test_full_lang_base
if objdump -d build/test_full_lang_base | grep -E "[[:space:]]($FORBIDDEN)[[:space:]]"; then
    echo "FAIL: non-baseline instruction detected in baseline test_full_lang"
    exit 1
fi
echo "  ok: no post-SSE3 instructions in baseline binaries"

echo ""
echo "[4/14] Running ABI, generics, CPU profile, IR optimizer, and auto-vectorization tests..."
./build/ficshc -O2 tests/test_abi_generics.fsc -o build/test_abi_generics
./build/test_abi_generics
rm -rf build/mod_iso_test && mkdir -p build/mod_iso_test/a build/mod_iso_test/b
printf 'const VAL = 10\nenum Tag { Kind = 100 }\nstruct Node { x: i64 }\nfn make() -> Node { return Node { x: VAL + Tag.Kind } }\n' > build/mod_iso_test/a/util.fsc
printf 'const VAL = 20\nenum Tag { Kind = 200 }\nstruct Node { x: i64, y: i64 }\nfn make() -> Node { return Node { x: VAL, y: Tag.Kind } }\n' > build/mod_iso_test/b/util.fsc
printf 'import a.util as au\nimport b.util as bu\nfn main() -> i64 {\n    let na: au.Node = au.make()\n    let nb: bu.Node = bu.make()\n    let la = au.Node { x: au.VAL + au.Tag.Kind }\n    let lb = bu.Node { x: bu.VAL, y: bu.Tag.Kind }\n    if sizeof(au.Node) != 8 || sizeof(bu.Node) != 16 { return 1 }\n    if na.x != 110 || la.x != 110 || nb.x != 20 || nb.y != 200 || lb.x != 20 || lb.y != 200 { return 2 }\n    return 0\n}\n' > build/mod_iso_test/main.fsc
./build/ficshc -O2 -I build/mod_iso_test build/mod_iso_test/main.fsc -o build/mod_iso_test/app
./build/mod_iso_test/app
rm -rf build/mod_iso_test
echo "  ok: same-basename multi-module isolation (a/util.fsc vs b/util.fsc)"
./build/ficshc -O2 --cpu=x86-64-v3 tests/test_avx2.fsc -o build/test_avx2_v3
if grep -q "avx2" /proc/cpuinfo 2>/dev/null && grep -q "fma" /proc/cpuinfo 2>/dev/null; then
    ./build/test_avx2_v3
    ./build/ficshc -O2 --cpu=native tests/test_avx2.fsc -o build/test_avx2_native
    ./build/test_avx2_native
else
    echo "  (host CPU lacks AVX2/FMA; compiled v3 binary and skipping runtime execution)"
fi
if ./build/ficshc -O2 --cpu=baseline tests/test_avx2.fsc -o build/tmp_reject >/dev/null 2>&1; then
    echo "FAIL: baseline accepted AVX2"
    exit 1
fi
if ./build/ficshc -O2 --cpu=x86-64-v2 tests/test_avx2.fsc -o build/tmp_reject >/dev/null 2>&1; then
    echo "FAIL: x86-64-v2 accepted AVX2"
    exit 1
fi
echo "  ok: baseline and v2 reject AVX2; v3 and native pass"
python3 tests/test_avx2_codecs.py ./build/ficshc
for ol in -O0 -O1 -O2 -O3 -Os -Oz; do
    ./build/ficshc $ol --memory=fast tests/test_ir_opts.fsc -o build/test_ir_opts_$ol
    ./build/test_ir_opts_$ol >/dev/null
done
echo "  ok: constant division, unrolling, and 0-trip tests passed across -O0..-Oz"
for mode in off fast strict full; do
    for ol in -O0 -O2 -O3 -Oz; do
        ./build/ficshc $ol --memory=$mode tests/test_struct_copy_layouts.fsc -o build/test_struct_copy_layouts
        ./build/test_struct_copy_layouts >/dev/null
    done
done
rm -f build/test_struct_copy_layouts
echo "  ok: struct copy and literal layouts (padding, packed, union, nested, by-value args/returns) passed across -O0..-Oz and 4 memory modes"
for mode in off fast strict full; do
    for ol in -O0 -O2 -O3 -Oz; do
        ./build/ficshc $ol --memory=$mode tests/test_internal_abi.fsc -o build/test_internal_abi
        ./build/test_internal_abi >/dev/null
    done
done
rm -f build/test_internal_abi
echo "  ok: aggregates passed between internal, address-taken and register-pressure call shapes (8..72 bytes) passed across -O0..-Oz and 4 memory modes"
for mode in fast strict; do
    for ol in -O0 -O1 -O2 -O3 -Os -Oz; do
        for tsrc in \
            tests/test_opt_switch_table_const.fsc \
            tests/test_opt_cfg_threading_const.fsc \
            tests/test_opt_const_skip_audit.fsc \
            tests/opt/opt_multidef.fsc \
            tests/test_mem_move_overlap.fsc
        do
            tbase=$(basename "$tsrc" .fsc)
            ./build/ficshc $ol --memory=$mode "$tsrc" -o "build/${tbase}_${mode}_${ol}"
            "./build/${tbase}_${mode}_${ol}"
        done
    done
done
rm -f build/test_opt_switch_table_const_* build/test_opt_cfg_threading_const_* build/test_opt_const_skip_audit_* build/opt_multidef_* build/test_mem_move_overlap_*
echo "  ok: ConstI-skip and multi-def optimizer & mem_move_bytes overlap regressions passed across -O0..-Oz (fast & strict)"
python3 tests/runner.py --tier pr --pillar opt --only-declarative --filter opt_range_value
for mode in off fast strict; do
    for ol in -O0 -O1 -O2 -O3 -Os -Oz; do
        for il in off 2 4; do
            ./build/ficshc $ol --memory=$mode --interleave=$il tests/opt/opt_interleave_levels.fsc -o build/opt_interleave_levels
            ./build/opt_interleave_levels
        done
    done
done
rm -f build/opt_interleave_levels
python3 tests/runner.py --tier pr --pillar opt --only-declarative --filter opt_interleave
python3 tests/diff/fuzz_interleave.py --ficshc ./build/ficshc --seeds 60 --jobs 4
echo "  ok: loop interleaving (forced x2 and x4 against the oracles, remainders, bail cases, first-fault trap order, interleave counts, 60 random nests against -O0) passed across -O0..-Oz and off/fast/strict"
python3 tests/runner.py --tier pr --pillar opt --only-declarative --filter opt_loop_carry
python3 tests/runner.py --tier pr --pillar opt --only-declarative --filter opt_loop_start
python3 tests/diff/fuzz_loop_carry.py --ficshc ./build/ficshc --seeds 60 --jobs 4
echo "  ok: values kept across loops (counters and parameters only an inner loop mentions, up/down/steps, 2 and 3 levels, break/continue, use after the loops) and loops whose start value is not the constant nearest above them (overlapping copies, unroll-and-jam, hoisted range checks and their traps) match -O0 across -O0..-Oz and all memory modes, 60 random programs included"
python3 tests/runner.py --tier pr --pillar opt --only-declarative --filter opt_dowhile_
python3 tests/runner.py --tier pr --pillar opt --only-declarative --filter redteam_m12_
echo "  ok: do-while loops (no 0-trip guard: exit at the bottom by !(i < n), i >= n, <=, while true, counting down, u64, steps 2 and 4, i +/- k reads, test before the update, vector and sum shapes, constant and foreign guards) match -O0 and keep their first and last traps across -O0..-Oz and off/fast/verified/strict"
python3 tests/runner.py --tier pr --pillar opt --only-declarative --filter opt_licm_post_update
echo "  ok: counted-loop checks that read the counter after its update (slice, heap i64, heap struct) still trap at the last write across -O0..-Oz and fast/verified/strict"
python3 tests/runner.py --tier pr --pillar opt --only-declarative --filter opt_stencil_
echo "  ok: stencil loops (loads at c - 6 .. c + 4 vectorized with their offsets in off/fast/verified, overlapping and in-place buffers, every remainder; hoisted checks on the counter plus a constant trap on their line at the last and first iteration and on wrap; 0 trips, negative ranges, mutated and post-update counters stay in range) passed across -O0..-Oz, off/fast/verified/strict and baseline/x86-64-v3"
for mode in strict provenance; do
    ./build/ficshc -O2 --memory=$mode --mem-warnings-as-errors tests/test_opt_range_version_pat_a_fail.fsc -o "build/test_opt_rv_pata_${mode}"
    "./build/test_opt_rv_pata_${mode}"
done
rm -f build/test_opt_rv_pata_*
echo "  ok: range_version Pattern A failure (-1 sentinel guard) passed in strict & provenance"
for cpu in baseline x86-64-v2 x86-64-v3 native; do
    ./build/ficshc -O2 --cpu=$cpu tests/test_autovec.fsc -o build/test_autovec_$cpu
    if [ "$cpu" = "baseline" ] || [ "$cpu" = "native" ] || \
       ([ "$cpu" = "x86-64-v2" ] && grep -q "sse4_2" /proc/cpuinfo 2>/dev/null) || \
       ([ "$cpu" = "x86-64-v3" ] && grep -q "avx2" /proc/cpuinfo 2>/dev/null); then
        ./build/test_autovec_$cpu >/dev/null
    fi
done
./build/ficshc -O3 --cpu=native --fast-math tests/test_autovec.fsc -o build/test_autovec_fm
./build/test_autovec_fm >/dev/null
if objdump -d build/test_autovec_baseline | grep -E "[[:space:]]($FORBIDDEN)[[:space:]]"; then
    echo "FAIL: non-baseline instruction leaked into baseline auto-vectorized binary"
    exit 1
fi
echo "  ok: auto-vectorization and runtime alias guard passed across all CPU profiles"
./tests/test_limits_and_fixes.sh
./tests/test_source_ext.sh
./tests/test_diagnostics.sh
python3 tests/test_source_tools.py ./build/ficshc
python3 tests/test_memory_diagnostics.py ./build/ficshc
python3 tests/test_guarded_return.py ./build/ficshc
python3 tests/test_size_ranges.py ./build/ficshc
python3 tests/test_size_loop.py ./build/ficshc
python3 tests/test_size_recurrence.py ./build/ficshc
python3 tests/test_memory_sites.py ./build/ficshc
python3 tests/test_allocator_size_hooks.py ./build/ficshc
python3 tests/test_non_null_params.py ./build/ficshc
python3 tests/test_size_fold.py ./build/ficshc
python3 tests/test_size_queries.py ./build/ficshc
python3 tests/test_bound_queries.py ./build/ficshc
python3 tests/test_slice_bounds.py ./build/ficshc
python3 tests/test_field_recurrence.py ./build/ficshc
python3 tests/test_consume_effect.py ./build/ficshc
python3 tests/test_aggregate_return.py ./build/ficshc
python3 tests/test_call_ownership.py ./build/ficshc
python3 tests/test_explain.py ./build/ficshc
python3 tests/test_porting_guide.py ./build/ficshc
python3 tests/test_extent_query.py ./build/ficshc
python3 tests/test_alias_release.py ./build/ficshc
python3 tests/test_slice_storage.py ./build/ficshc
python3 tests/test_init_query.py ./build/ficshc
python3 tests/test_path_facts.py ./build/ficshc
python3 tests/test_index_bits.py ./build/ficshc
python3 tests/test_operand_proofs.py ./build/ficshc
python3 tests/test_report_facts.py ./build/ficshc
python3 tests/test_size_growth.py ./build/ficshc
python3 tests/test_pointer_queries.py ./build/ficshc
python3 tests/test_non_null_fields.py ./build/ficshc
./tests/name_resolution/run_name_resolution.sh ./build/ficshc
python3 tests/test_embed_bytes.py ./build/ficshc
./tests/archetype/run_archetype.sh ./build/ficshc

echo ""
echo "[5/14] Checking ELF64 debug symbol table (objdump -t)..."
objdump -t build/test_abi_generics | grep -q " main$"
echo "  ok: ELF64 .symtab contains expected symbols"

echo ""
echo "[6/14] Running static CFG memory auditor tests..."
./tests/test_mem_audit.sh
./tests/test_audit_scaling.sh

echo ""
echo "[7/14] Running runtime memory verification tests (all 4 modes)..."
./tests/test_mem_rt.sh
# 7b. Strict stack-object registry: no stale entries after 1 MiB bucket straddles, >32 arrays per bucket, or
#     two threads sharing a bucket; a live array's overflow is still caught after another thread's pops.
for mode in strict provenance full; do
    for opt in -O0 -O2; do
        # One binary per configuration: right after a many-threaded run exits, the kernel can still hold its
        # executable write-locked for a moment, so recompiling to the same path can fail with ETXTBSY.
        SSR_BIN=build/test_strict_stack_registry_${mode}${opt}
        ./build/ficshc $opt --memory=$mode --mem-warnings-as-errors tests/test_strict_stack_registry.fsc -o $SSR_BIN
        ./$SSR_BIN
        set +e
        SSR_OUT=$(./$SSR_BIN cross-thread-overflow 2>&1)
        SSR_RC=$?
        set -e
        if [ "$SSR_RC" -ne 134 ] || ! echo "$SSR_OUT" | grep -q "stack buffer overflow"; then
            echo "FAIL: --memory=$mode $opt cross-thread stack overflow not trapped (rc=$SSR_RC): $SSR_OUT"
            exit 1
        fi
    done
done
rm -f build/test_strict_stack_registry_*
echo "  ok: strict stack-object registry (bucket straddles, capacity, shared buckets) in strict/provenance/full"

# 7c. Strict check cost: checks on untracked memory inside the heap span stay cheap, provable in-loop checks
#     are elided, and the off-by-one neighbours of every elided check still trap.
./tests/test_strict_check_cost.sh

# 7d. Destroyed arenas: an untracked mapping that reuses a destroyed arena's range (after it leaves the PROT_NONE
#     quarantine ring) is not reported as use-after-free, while an access during quarantine still traps.
for mode in strict provenance full; do
    for opt in -O0 -O2; do
        SAD_BIN=build/test_strict_arena_destroy_${mode}${opt}
        ./build/ficshc $opt --memory=$mode --mem-warnings-as-errors tests/test_strict_arena_destroy.fsc -o $SAD_BIN
        set +e
        SAD_OUT=$(./$SAD_BIN 2>&1)
        SAD_RC=$?
        if [ "$SAD_RC" -ne 0 ]; then
            echo "FAIL: --memory=$mode $opt destroyed-arena range reuse (rc=$SAD_RC): $SAD_OUT"
            exit 1
        fi
        if echo "$SAD_OUT" | grep -q "inconclusive"; then echo "  note: --memory=$mode $opt: $SAD_OUT"; fi
        SAD_OUT=$(./$SAD_BIN uaf-in-ring 2>&1)
        SAD_RC=$?
        set -e
        if [ "$SAD_RC" -ne 134 ] || ! echo "$SAD_OUT" | grep -q "use-after-free"; then
            echo "FAIL: --memory=$mode $opt access to a quarantined destroyed arena not trapped (rc=$SAD_RC): $SAD_OUT"
            exit 1
        fi
    done
done
rm -f build/test_strict_arena_destroy_*
echo "  ok: destroyed arena ranges reusable by untracked mappings, still trapped while quarantined"

# 7e. Strict record table: no wraparound aliasing past 262,144 records (2-level rec_dir, backward-shift ht_del,
#     free-list recycling, bounded st==3 ret_q, 1M at-scale, MT >262k, and leak/dfree/domain/UAF traps above limit).
./tests/test_strict_record_table.sh

echo ""
echo "[8/14] Running cross-platform stdlib suite (Linux all 4 modes + Win64 under Wine)..."
for mode in fast strict provenance off; do
    ./build/ficshc -O2 --memory=$mode tests/test_std_full.fsc -o build/test_std_full_$mode
    ./build/test_std_full_$mode
    ./build/ficshc -O2 --memory=$mode --mem-warnings-as-errors tests/test_std_f64_print.fsc -o build/test_std_f64_print_$mode
    ./build/test_std_f64_print_$mode | cmp - tests/test_std_f64_print.expected
done
echo "  ok: io_print_f64 golden output (nan/inf/>= 2^63) matches in all 4 memory modes"
if command -v wine >/dev/null 2>&1; then
    ./build/ficshc -O2 --target=x86_64-windows tests/test_std_f64_print.fsc -o build/test_std_f64_print.exe
    WINEDEBUG=-all wine build/test_std_f64_print.exe | cmp - tests/test_std_f64_print.expected
    ./build/ficshc -O2 --target=x86_64-windows tests/test_abi_win64.fsc -o build/test_abi_win64.exe
    WINEDEBUG=-all wine build/test_abi_win64.exe
    for mode in fast strict provenance off; do
        ./build/ficshc -O2 --target=x86_64-windows --memory=$mode tests/test_std_win64.fsc -o build/test_std_win64_$mode.exe
        WINEDEBUG=-all wine build/test_std_win64_$mode.exe
    done
    ./build/ficshc -O3 --target=x86_64-windows tests/test_std_win64.fsc -o build/test_std_win64_o3.exe
    WINEDEBUG=-all wine build/test_std_win64_o3.exe
    ./build/ficshc -Oz --target=x86_64-windows tests/test_std_win64.fsc -o build/test_std_win64_oz.exe
    WINEDEBUG=-all wine build/test_std_win64_oz.exe
    rm -f ficsh_win64_open_test.tmp
    echo "  ok: Win64 PE32+ executables verified under Wine (-O2/-O3/-Oz, all 4 memory modes)"
else
    echo "  (wine not installed; skipping Win64 runtime execution)"
fi
./tests/test_std_os_layers.sh ./build/ficshc

echo ""
echo "[9/14] Running multithreading tests (atomics, litmus, stress, hardening, TSan)..."
# 9a. Verify compile-time rejection of invalid atomic memory orderings
for bad_code in \
    'fn main() -> i64 { var x: i64 = 0; return @atomic_load(&x, release) }' \
    'fn main() -> i64 { var x: i64 = 0; @atomic_store(&x, 1, acquire); return 0 }' \
    'fn main() -> i64 { var x: i64 = 0; var e: i64 = 0; @atomic_cas(&x, &e, 1, release, acquire); return 0 }' \
    'fn main() -> i64 { @atomic_fence(relaxed); return 0 }'
do
    printf '%s\n' "$bad_code" > build/tmp_bad_ord.fsc
    if ./build/ficshc build/tmp_bad_ord.fsc -o build/tmp_bad_ord >/dev/null 2>&1; then
        echo "FAIL: invalid atomic ordering accepted: $bad_code"
        exit 1
    fi
done
rm -f build/tmp_bad_ord.fsc build/tmp_bad_ord
echo "  ok: invalid atomic memory orderings rejected at compile time"

# 9b. Verify --single-threaded compiles out locks in allocator and verifier
./build/ficshc -O2 --single-threaded --memory=fast tests/test_std_full.fsc -o build/test_st_audit
for fn_name in heap_alloc heap_free __ficsh_rt_on_alloc; do
    if objdump -d build/test_st_audit | awk "/<$fn_name>:/,/^$/" | grep -v "xchg   %ax,%ax" | grep -v "xchg %ax,%ax" | grep -qE "lock |xchg |pause"; then
        echo "FAIL: lock/atomic instruction leaked into --single-threaded $fn_name"
        exit 1
    fi
done
./build/ficshc -O2 --single-threaded --memory=strict tests/test_std_full.fsc -o build/test_st_audit_strict
for fn_name in __ficsh_rt_stack_push __ficsh_rt_stack_pop; do
    if objdump -d build/test_st_audit_strict | awk "/<$fn_name>:/,/^$/" | grep -v "xchg   %ax,%ax" | grep -v "xchg %ax,%ax" | grep -qE "lock |xchg |pause"; then
        echo "FAIL: lock/atomic instruction leaked into --single-threaded $fn_name"
        exit 1
    fi
done
echo "  ok: --single-threaded omits allocator and verifier locks"

# 9c. Atomic & memory-ordering litmus suite
./build/ficshc -O2 --cpu=baseline tests/test_mt_litmus.fsc -o build/test_mt_litmus
if objdump -d build/test_mt_litmus | grep -E "[[:space:]]($FORBIDDEN)[[:space:]]"; then
    echo "FAIL: non-baseline instruction leaked into test_mt_litmus"
    exit 1
fi
./build/test_mt_litmus

# 9d. High-contention multithreading and concurrent allocator stress suite (all 6 memory modes)
for mode in fast strict provenance tsan full off; do
    ./build/ficshc -O2 --cpu=baseline --memory=$mode tests/test_mt_stress.fsc -o build/test_mt_stress_$mode
    ./build/test_mt_stress_$mode
done
if objdump -d build/test_mt_stress_fast | grep -E "[[:space:]]($FORBIDDEN)[[:space:]]"; then
    echo "FAIL: non-baseline instruction leaked into test_mt_stress_fast"
    exit 1
fi

# 9e. Randomized allocator, cross-thread frees, and 1.5s soak across all 4 memory modes
for mode in fast strict provenance off; do
    ./build/ficshc -O2 --cpu=baseline --memory=$mode tests/test_mt_hardening.fsc -o build/test_mt_hardening_$mode
    ./build/test_mt_hardening_$mode
done

# 9f. Win64 multithreading verification under Wine
if command -v wine >/dev/null 2>&1; then
    ./build/ficshc -O2 --target=x86_64-windows tests/test_mt_litmus.fsc -o build/test_mt_litmus.exe
    WINEDEBUG=-all wine build/test_mt_litmus.exe
    ./build/ficshc -O2 --target=x86_64-windows --memory=fast tests/test_mt_stress.fsc -o build/test_mt_stress_fast.exe
    WINEDEBUG=-all wine build/test_mt_stress_fast.exe
    ./build/ficshc -O2 --target=x86_64-windows --memory=strict tests/test_mt_stress.fsc -o build/test_mt_stress_strict.exe
    WINEDEBUG=-all wine build/test_mt_stress_strict.exe
    ./build/ficshc -O2 --target=x86_64-windows --memory=fast tests/test_mt_hardening.fsc -o build/test_mt_hardening_fast.exe
    WINEDEBUG=-all wine build/test_mt_hardening_fast.exe
    ./build/ficshc -O2 --target=x86_64-windows --memory=strict tests/test_mt_hardening.fsc -o build/test_mt_hardening_strict.exe
    WINEDEBUG=-all wine build/test_mt_hardening_strict.exe
    echo "  ok: Win64 MT litmus, stress, and hardening suites passed under Wine"
fi

echo ""
echo "[10/14] Running malformed-input and CLI diagnostic fuzz suite..."
./tests/test_fuzz_errors.sh

echo ""
echo "[11/14] Running cross-target, .so dlopen/dlsym, and Mach-O/ARM64 audit..."
./tests/test_cross_targets.sh
python3 ./tests/abi_codegen/test_abi_c_interop.py --ficshc ./build/ficshc

echo ""
echo "[12/14] Running 14-blindspot adversarial memory-safety suite (384 cases, 5 oracles incl. audit-on), elision goldens, per-proof probes, tier-refinement oracle & wraparound-interval fuzzer..."
./tests/mem_adversary/run_adversary.sh
python3 ./tests/proof_soundness/check_elision_golden.py
python3 ./tests/proof_soundness/run_proof_probes.py
python3 ./tests/proof_soundness/tier_refinement.py --full --bench --opts=-O0,-O2,-O3
python3 ./tests/stale_views/gen_stale_views.py ./build/ficshc --count 300
python3 ./tests/proof_soundness/fuzz_audit_wrap.py --seeds 600 --seed-offset 1 --jobs 4 --check-o0

echo ""
echo "[13/14] Running S1-S6 compiler/runtime stress, differential fuzzer, and overhead gates..."
./tests/mem_stress/run_stress.sh

echo ""
echo "[14/14] Running GPU tests (offline: emit, spirv-val, code-object verifiers, ISA simulators; live: every GPU found)..."
# Steps whose tool or device is missing print "skip: <what> -- <why>"; FICSH_GPU_LIVE=0 never touches a device,
# FICSH_GPU_REQUIRE=tools,lavapipe,... turns a skip into a failure (see tests/gpu/gpu_env.sh).
./tests/run_gpu_tests.sh ./build/ficshc

echo ""
echo "All FicshScript ${EXPECT_VER} regression checks passed."
