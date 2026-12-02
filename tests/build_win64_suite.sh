#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# =============================================================================
# tests/build_win64_suite.sh — Cross-Compile Full Native Win64 PE32+ Test Bundle
# Builds positive suites (core, Phase 1 ABI, stdlib, MT litmus, MT stress,
# MT hardening across all 4 --memory=* tiers + -O3/-Oz), negative runtime trap
# verification binaries, and the MT benchmark for native Windows x86-64 execution.
# =============================================================================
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

echo "Cross-compiling full Win64 PE32+ verification bundle into $OUT ..."

# 0. Native Windows x86-64 Compiler Binary (ficshc.exe, default --memory=fast -O2)
WIN_COMP_SRCS="compiler/common.fs compiler/host_win64.fs compiler/host_cpu_x64.fs compiler/types.fs compiler/lexer.fs compiler/ir.fs compiler/frontend_decl.fs compiler/frontend_expr.fs compiler/mem_audit.fs compiler/mem_rt.fs compiler/ir_opt.fs compiler/ra_core.fs compiler/enc_x64.fs compiler/backend_x64.fs compiler/enc_arm64.fs compiler/backend_arm64.fs compiler/emit_elf64.fs compiler/emit_pe64.fs compiler/sha256.fs compiler/emit_macho64.fs compiler/main.fs"
./build/ficshc -O2 --target=x86_64-windows --memory=fast $WIN_COMP_SRCS -o "$OUT/ficshc.exe"
if command -v objdump >/dev/null 2>&1; then
    FORBIDDEN='pmulld|popcnt|lzcnt|tzcnt|vfmadd|vaddps|vpaddd|vmovups|vzeroupper|andn|bextr|blsi|blsr|shlx|shrx|sarx|mulx|rorx'
    if objdump -d "$OUT/ficshc.exe" | grep -E "[[:space:]]($FORBIDDEN)[[:space:]]"; then
        echo "FAIL: Non-baseline instruction detected in $OUT/ficshc.exe!" >&2
        exit 1
    fi
fi

# 1. Core & Phase 1 Win64 ABI / Generics / Struct Return / __chkstk
./build/ficshc -O2 --target=x86_64-windows tests/test_win64.fs -o "$OUT/test_win64.exe"
./build/ficshc -O2 --target=x86_64-windows --memory=fast tests/test_phase1_win64.fs -o "$OUT/test_phase1_win64_fast.exe"
./build/ficshc -O2 --target=x86_64-windows --memory=off  tests/test_phase1_win64.fs -o "$OUT/test_phase1_win64_off.exe"

# 2. Cross-Platform Stdlib across all 4 memory modes + -O3 and -Oz
for mode in fast strict provenance off; do
    ./build/ficshc -O2 --target=x86_64-windows --memory=$mode tests/test_std_win64.fs -o "$OUT/test_std_win64_${mode}.exe"
done
./build/ficshc -O3 --target=x86_64-windows --memory=fast tests/test_std_win64.fs -o "$OUT/test_std_win64_o3.exe"
./build/ficshc -Oz --target=x86_64-windows --memory=fast tests/test_std_win64.fs -o "$OUT/test_std_win64_oz.exe"

# 3. Multithreading Litmus Suite (fast & off)
./build/ficshc -O2 --target=x86_64-windows --memory=fast tests/test_mt_litmus.fs -o "$OUT/test_mt_litmus_fast.exe"
./build/ficshc -O2 --target=x86_64-windows --memory=off  tests/test_mt_litmus.fs -o "$OUT/test_mt_litmus_off.exe"

# 4. Multithreading 8-Thread Stress Suite across all 4 memory modes
for mode in fast strict provenance off; do
    ./build/ficshc -O2 --target=x86_64-windows --memory=$mode tests/test_mt_stress.fs -o "$OUT/test_mt_stress_${mode}.exe"
done

# 5. Pre-Release Hardening (randomized allocator, 3-stage cross-thread frees, 1.5s soak) across all 4 modes
for mode in fast strict provenance off; do
    ./build/ficshc -O2 --target=x86_64-windows --memory=$mode tests/test_mt_hardening.fs -o "$OUT/test_mt_hardening_${mode}.exe"
done

# 6. Native Windows Runtime Memory Verification Trap Binaries (must exit 134 with diagnostic!)
cat << 'EOF' > "$OUT/tmp_src/trap_oob.fs"
fn read_oob(s: []i64, i: i64) -> i64 { return s[i] }
fn main() -> i64 {
    var a: [4]i64
    a[0] = 1; a[1] = 2; a[2] = 3; a[3] = 4
    let s = a[0..4]
    return read_oob(s, 4)
}
EOF
./build/ficshc -O2 --target=x86_64-windows --memory=fast "$OUT/tmp_src/trap_oob.fs" -o "$OUT/trap_oob.exe"

cat << 'EOF' > "$OUT/tmp_src/trap_dfree.fs"
import std.mem
fn main() -> i64 {
    let p = heap_alloc(64)
    heap_free(p)
    heap_free(p)
    return 0
}
EOF
./build/ficshc -O2 --target=x86_64-windows --memory=fast --no-mem-audit "$OUT/tmp_src/trap_dfree.fs" -o "$OUT/trap_dfree.exe"

cat << 'EOF' > "$OUT/tmp_src/trap_uaf.fs"
import std.mem
fn main() -> i64 {
    let p = heap_alloc(64)
    p[0] = 42 as u8
    heap_free(p)
    return p[0] as i64
}
EOF
./build/ficshc -O2 --target=x86_64-windows --memory=strict --no-mem-audit "$OUT/tmp_src/trap_uaf.fs" -o "$OUT/trap_uaf.exe"

cat << 'EOF' > "$OUT/tmp_src/trap_prov.fs"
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
./build/ficshc -O2 --target=x86_64-windows --memory=provenance "$OUT/tmp_src/trap_prov.fs" -o "$OUT/trap_prov.exe"

# 7. Native Windows Multithreading Benchmark
./build/ficshc -O2 --target=x86_64-windows --memory=fast benchmarks/bench_mt.fs -o "$OUT/bench_mt_fast.exe"

rm -rf "$OUT/tmp_src"
ls -lh "$OUT"/*.exe
echo "OK: Built $(ls "$OUT"/*.exe | wc -l) Win64 PE32+ verification executables in $OUT!"
