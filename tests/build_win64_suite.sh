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

# 0. Native Windows x86-64 compiler binary (ficshc.exe)
WIN_COMP_SRCS="compiler/common.fsc compiler/host_win64.fsc compiler/host_cpu_x64.fsc compiler/types.fsc compiler/lexer.fsc compiler/ir.fsc compiler/frontend_decl.fsc compiler/frontend_expr.fsc compiler/mem_audit.fsc compiler/mem_rt.fsc compiler/ir_opt.fsc compiler/ra_core.fsc compiler/enc_x64.fsc compiler/backend_x64.fsc compiler/enc_arm64.fsc compiler/backend_arm64.fsc compiler/emit_elf64.fsc compiler/emit_pe64.fsc compiler/sha256.fsc compiler/emit_macho64.fsc compiler/main.fsc"
./build/ficshc -O2 --target=x86_64-windows --memory=fast $WIN_COMP_SRCS -o "$OUT/ficshc.exe"
if command -v objdump >/dev/null 2>&1; then
    FORBIDDEN='pmulld|popcnt|lzcnt|tzcnt|vfmadd|vaddps|vpaddd|vmovups|vzeroupper|andn|bextr|blsi|blsr|shlx|shrx|sarx|mulx|rorx'
    if objdump -d "$OUT/ficshc.exe" | grep -E "[[:space:]]($FORBIDDEN)[[:space:]]"; then
        echo "FAIL: non-baseline instruction detected in $OUT/ficshc.exe" >&2
        exit 1
    fi
fi

# 1. Core & Win64 ABI / generics / struct return / __chkstk
./build/ficshc -O2 --target=x86_64-windows tests/test_win64.fsc -o "$OUT/test_win64.exe"
./build/ficshc -O2 --target=x86_64-windows --memory=fast tests/test_abi_win64.fsc -o "$OUT/test_abi_win64_fast.exe"
./build/ficshc -O2 --target=x86_64-windows --memory=off  tests/test_abi_win64.fsc -o "$OUT/test_abi_win64_off.exe"

# 2. Stdlib across all 4 memory modes + -O3 and -Oz
for mode in fast strict provenance off; do
    ./build/ficshc -O2 --target=x86_64-windows --memory=$mode tests/test_std_win64.fsc -o "$OUT/test_std_win64_${mode}.exe"
done
./build/ficshc -O3 --target=x86_64-windows --memory=fast tests/test_std_win64.fsc -o "$OUT/test_std_win64_o3.exe"
./build/ficshc -Oz --target=x86_64-windows --memory=fast tests/test_std_win64.fsc -o "$OUT/test_std_win64_oz.exe"

# 3. Multithreading litmus suite (fast & off)
./build/ficshc -O2 --target=x86_64-windows --memory=fast tests/test_mt_litmus.fsc -o "$OUT/test_mt_litmus_fast.exe"
./build/ficshc -O2 --target=x86_64-windows --memory=off  tests/test_mt_litmus.fsc -o "$OUT/test_mt_litmus_off.exe"

# 4. Multithreading 8-thread stress suite across all 4 memory modes
for mode in fast strict provenance off; do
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

# 7. Multithreading benchmark
./build/ficshc -O2 --target=x86_64-windows --memory=fast benchmarks/bench_mt.fsc -o "$OUT/bench_mt_fast.exe"

rm -rf "$OUT/tmp_src"
ls -lh "$OUT"/*.exe
echo "ok: built $(ls "$OUT"/*.exe | wc -l) Win64 PE32+ executables in $OUT"
