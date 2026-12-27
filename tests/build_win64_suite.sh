#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Cross-compile the Win64 PE32+ verification bundle (compiler, positive suites,
# runtime memory trap binaries, and multithreading benchmark) for Windows CI.

set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

OUT="${1:-build/win64_ci}"
if [ ! -x build/ficshc ]; then
    echo "error: build/ficshc not found; run ./build.sh --fetch first" >&2
    exit 1
fi

rm -rf "$OUT"
mkdir -p "$OUT/tmp_src"

echo "Cross-compiling Win64 PE32+ verification bundle into $OUT..."

# Optional native presentation test for hosts with a Vulkan driver.
./build/ficshc -O2 --target=x86_64-windows --gpu=vulkan:1.0,vulkan:1.1,vulkan:1.2,vulkan:1.3,vulkan:1.4 \
    tests/gpu/graphics/native_live.fsc -o "$OUT/test_vulkan_window.exe"

# 0. Native Windows x86-64 compiler binary (ficshc.exe)
WIN_COMP_SRCS="compiler/ficshc.fsc"
./build/ficshc -O2 --target=x86_64-windows --memory=fast $WIN_COMP_SRCS -o "$OUT/ficshc.exe"
if command -v python3 >/dev/null 2>&1 && [ -f tests/tools/audit_binaries.py ]; then
    python3 tests/tools/audit_binaries.py --pe "$OUT/ficshc.exe" --x64-baseline "$OUT/ficshc.exe"
elif command -v objdump >/dev/null 2>&1; then
    FORBIDDEN='pmulld|popcnt|lzcnt|tzcnt|vfmadd|vaddps|vpaddd|vmovups|vzeroupper|andn|bextr|blsi|blsr|shlx|shrx|sarx|mulx|rorx'
    if objdump -d "$OUT/ficshc.exe" | grep -E "[[:space:]]($FORBIDDEN)[[:space:]]"; then
        echo "FAIL: non-baseline instruction detected in $OUT/ficshc.exe" >&2
        exit 1
    fi
fi

# 1. Core & Win64 ABI / generics / struct return / __chkstk / language / RA / optimizer
./build/ficshc -O2 --target=x86_64-windows tests/test_win64.fsc -o "$OUT/test_win64.exe"
./build/ficshc -O2 --target=x86_64-windows --memory=fast tests/test_abi_win64.fsc -o "$OUT/test_abi_win64_fast.exe"
./build/ficshc -O2 --target=x86_64-windows --memory=off  tests/test_abi_win64.fsc -o "$OUT/test_abi_win64_off.exe"
./build/ficshc -O2 --target=x86_64-windows tests/test_ir_opts.fsc -o "$OUT/test_ir_opts.exe"
./build/ficshc -O2 --target=x86_64-windows tests/test_ra_pressure.fsc -o "$OUT/test_ra_pressure.exe"
./build/ficshc -O2 --target=x86_64-windows tests/test_lang_codegen_edges.fsc -o "$OUT/test_lang_codegen_edges.exe"
./build/ficshc -O2 --target=x86_64-windows tests/test_struct_copy_layouts.fsc -o "$OUT/test_struct_copy_layouts.exe"
./build/ficshc -O2 --target=x86_64-windows tests/test_internal_abi.fsc -o "$OUT/test_internal_abi.exe"
./build/ficshc -O2 --target=x86_64-windows tests/lang/test_26_2_uncovered_features.fsc -o "$OUT/test_26_2_uncovered.exe"
./build/ficshc -O2 --target=x86_64-windows tests/abi_codegen/test_ra_torture.fsc -o "$OUT/test_ra_torture.exe"

# Cross-language probe is test-only. A local toolchain build needs no LLVM.
./build/ficshc -O2 --target=x86_64-windows --cpu=x86-64-v3 tests/test_avx2_codecs.fsc -o "$OUT/test_avx2_codecs.exe"
if command -v clang >/dev/null && command -v lld-link >/dev/null && command -v llvm-dlltool >/dev/null; then
    python3 tests/test_avx2_codecs.py ./build/ficshc --win-bundle "$OUT/test_avx2_calls.exe"
else
    echo "SKIP: Win64 C ABI probe requires clang, lld-link and llvm-dlltool"
fi

# Multi-page (>128 KiB) Win64 __chkstk stack probe test
cat << 'EOF' > "$OUT/tmp_src/test_win64_chkstk.fsc"
@inline(never)
fn probe_big_frame(seed: u8) -> i64 {
    var big: [147456]u8
    var sum: i64 = 0
    var i: i64 = 0
    while i < 147456 {
        big[i] = ((i & 63) as u8) + seed
        i += 4096
    }
    big[147455] = seed
    i = 0
    while i < 147456 {
        sum += big[i] as i64
        i += 4096
    }
    return sum + (big[147455] as i64)
}
fn main() -> i64 {
    let r = probe_big_frame(3u8)
    // 36 page touches (all i%64==0 -> value 3) + 1 final byte (3) = 37 * 3 = 111
    if r != 111 { return 1 }
    return 0
}
EOF
./build/ficshc -O2 --target=x86_64-windows --memory=fast "$OUT/tmp_src/test_win64_chkstk.fsc" -o "$OUT/test_win64_chkstk.exe"

# 2. Stdlib, networking (WinSock2), golden f64 formatting, and extended stdlib
for mode in fast strict provenance off; do
    ./build/ficshc -O2 --target=x86_64-windows --memory=$mode tests/test_std_win64.fsc -o "$OUT/test_std_win64_${mode}.exe"
done
./build/ficshc -O3 --target=x86_64-windows --memory=fast tests/test_std_win64.fsc -o "$OUT/test_std_win64_o3.exe"
./build/ficshc -Oz --target=x86_64-windows --memory=fast tests/test_std_win64.fsc -o "$OUT/test_std_win64_oz.exe"
./build/ficshc -O2 --target=x86_64-windows --memory=fast tests/test_net_win64.fsc -o "$OUT/test_net_win64.exe"
./build/ficshc -O2 --target=x86_64-windows --memory=fast tests/test_std_f64_print.fsc -o "$OUT/test_std_f64_print.exe"
./build/ficshc -O2 --target=x86_64-windows --memory=fast tests/test_std_extended.fsc -o "$OUT/test_std_extended.exe"
for t in test_std_fs test_std_dynlib test_std_env test_std_process; do
    for mode in fast strict; do
        ./build/ficshc -O2 --target=x86_64-windows --memory=$mode --mem-warnings-as-errors tests/${t}.fsc -o "$OUT/${t}_${mode}.exe"
    done
done

# 3. Multithreading litmus & atomics/IRIW suite
./build/ficshc -O2 --target=x86_64-windows --memory=fast tests/test_mt_litmus.fsc -o "$OUT/test_mt_litmus_fast.exe"
./build/ficshc -O2 --target=x86_64-windows --memory=off  tests/test_mt_litmus.fsc -o "$OUT/test_mt_litmus_off.exe"
./build/ficshc -O2 --target=x86_64-windows --memory=fast tests/concurrency/test_atomics_and_iriw_litmus.fsc -o "$OUT/test_atomics_litmus.exe"

# 4. Multithreading 8-thread stress suite across ALL 6 memory modes
for mode in fast strict provenance tsan full off; do
    ./build/ficshc -O2 --target=x86_64-windows --memory=$mode tests/test_mt_stress.fsc -o "$OUT/test_mt_stress_${mode}.exe"
done

# 5. Randomized allocator, cross-thread frees, and 1.5s soak across all 4 modes
for mode in fast strict provenance off; do
    ./build/ficshc -O2 --target=x86_64-windows --memory=$mode tests/test_mt_hardening.fsc -o "$OUT/test_mt_hardening_${mode}.exe"
done

# 6. Runtime memory verification trap binaries (must exit 134 with diagnostic)
cat << 'EOF' > "$OUT/tmp_src/trap_oob.fsc"
fn read_oob(s: []i64, i: i64) -> i64 { return s[i] }
fn main() -> i64 {
    var a: [4]i64
    a[0] = 1; a[1] = 2; a[2] = 3; a[3] = 4
    let s = a[0..4]
    return read_oob(s, 4)
}
EOF
./build/ficshc -O2 --target=x86_64-windows --memory=fast "$OUT/tmp_src/trap_oob.fsc" -o "$OUT/trap_oob.exe"

cat << 'EOF' > "$OUT/tmp_src/trap_dfree.fsc"
import std.mem
fn main() -> i64 {
    let p = heap_alloc(64)
    heap_free(p)
    heap_free(p)
    return 0
}
EOF
./build/ficshc -O2 --target=x86_64-windows --memory=fast --no-mem-audit "$OUT/tmp_src/trap_dfree.fsc" -o "$OUT/trap_dfree.exe"

cat << 'EOF' > "$OUT/tmp_src/trap_uaf.fsc"
import std.mem
fn main() -> i64 {
    let p = heap_alloc(64)
    p[0] = 42 as u8
    heap_free(p)
    return p[0] as i64
}
EOF
./build/ficshc -O2 --target=x86_64-windows --memory=strict --no-mem-audit "$OUT/tmp_src/trap_uaf.fsc" -o "$OUT/trap_uaf.exe"

cat << 'EOF' > "$OUT/tmp_src/trap_prov.fsc"
import std.mem
fn main() -> i64 {
    let a = heap_alloc(32)
    let b = heap_alloc(32)
    b[0] = 99 as u8
    let diff = (b as i64) - (a as i64)
    let forged = a + diff
    let v = forged[0] as i64
    heap_free(a)
    heap_free(b)
    return v
}
EOF
./build/ficshc -O2 --target=x86_64-windows --memory=provenance --no-mem-audit "$OUT/tmp_src/trap_prov.fsc" -o "$OUT/trap_prov.exe"

cat << 'EOF' > "$OUT/tmp_src/trap_uninit.fsc"
import std.mem
@inline(never)
fn read_byte(p: *u8) -> i64 { return p[0] as i64 }
fn main() -> i64 {
    let p = heap_alloc(64)
    let v = read_byte(p)
    heap_free(p)
    return v
}
EOF
./build/ficshc -O2 --target=x86_64-windows --memory=strict --no-mem-audit "$OUT/tmp_src/trap_uninit.fsc" -o "$OUT/trap_uninit.exe"

cat << 'EOF' > "$OUT/tmp_src/trap_stack_oob.fsc"
import std.mem
@inline(never)
fn smash(p: *u8, n: i64) { mem_set_bytes(p, 0x5Au8, n) }
fn main() -> i64 {
    var a: [32]u8
    smash(&a[0], 48)
    return a[0] as i64
}
EOF
./build/ficshc -O2 --target=x86_64-windows --memory=strict --no-mem-audit "$OUT/tmp_src/trap_stack_oob.fsc" -o "$OUT/trap_stack_oob.exe"

cat << 'EOF' > "$OUT/tmp_src/trap_cfi.fsc"
fn callee1(a: i64) -> i64 { return a + 1 }
@inline(never)
fn call2(f: fn(i64, i64) -> i64) -> i64 { return f(10, 20) }
fn main() -> i64 {
    let f1: fn(i64) -> i64 = callee1
    let f2: fn(i64, i64) -> i64 = f1 as fn(i64, i64) -> i64
    return call2(f2)
}
EOF
./build/ficshc -O2 --target=x86_64-windows --memory=strict --no-mem-audit "$OUT/tmp_src/trap_cfi.fsc" -o "$OUT/trap_cfi.exe"

# 7. Multithreading benchmark
./build/ficshc -O2 --target=x86_64-windows --memory=fast benchmarks/bench_mt.fsc -o "$OUT/bench_mt_fast.exe"

rm -rf "$OUT/tmp_src"
ls -lh "$OUT"/*.exe
echo "ok: built $(ls "$OUT"/*.exe | wc -l) Win64 PE32+ executables in $OUT"
