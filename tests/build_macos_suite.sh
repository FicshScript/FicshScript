#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Cross-compile the macOS ARM64 and x86-64 Mach-O CI bundle (Apple Silicon
# ficshc, runtime suites, and .dylib shared libraries) for macOS runners.

set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

OUT="${1:-build/macos_ci}"
if [ ! -x build/ficshc ]; then
    echo "error: build/ficshc not found; run ./build.sh --fetch first" >&2
    exit 1
fi

rm -rf "$OUT"
mkdir -p "$OUT/tmp_src"

echo "Cross-compiling macOS ARM64 + x86-64 Mach-O bundle into $OUT..."

MAC_ARM64_COMP_SRCS="compiler/common.fsc compiler/host_macos.fsc compiler/host_cpu_arm64.fsc compiler/types.fsc compiler/lexer.fsc compiler/ir.fsc compiler/frontend_decl.fsc compiler/frontend_expr.fsc compiler/mem_audit.fsc compiler/mem_rt.fsc compiler/ir_opt.fsc compiler/ra_core.fsc compiler/enc_x64.fsc compiler/backend_x64.fsc compiler/enc_arm64.fsc compiler/backend_arm64.fsc compiler/emit_elf64.fsc compiler/emit_pe64.fsc compiler/sha256.fsc compiler/emit_macho64.fsc compiler/main.fsc"

# 1. Native Apple Silicon compiler binary (ficshc_arm64)
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=fast $MAC_ARM64_COMP_SRCS -o "$OUT/ficshc_arm64"

# 2. Apple Silicon auto-vectorization, stdlib, and multithreading suites
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 tests/test_autovec.fsc -o "$OUT/test_autovec_arm64"
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 tests/test_std_full.fsc -o "$OUT/test_std_arm64"
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 tests/test_mt_litmus.fsc -o "$OUT/test_mt_litmus_arm64"
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 tests/test_mt_stress.fsc -o "$OUT/test_mt_stress_arm64"
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 tests/test_mt_hardening.fsc -o "$OUT/test_mt_hardening_arm64"

# 3. Apple Silicon shared library (.dylib)
cat > "$OUT/tmp_src/lib_mac.fsc" << 'EOF'
import std.mem

@export
fn fs_add(a: i64, b: i64) -> i64 { return a + b }

@export
fn fs_alloc_sum(n: i64) -> i64 {
    let p = heap_alloc(n * 8) as *i64
    var i: i64 = 0
    while i < n { p[i] = i + 1; i += 1 }
    var s: i64 = 0
    i = 0
    while i < n { s += p[i]; i += 1 }
    heap_free(p as *u8)
    if !mem_is_mt() { return -1 }
    return s
}
EOF
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --shared "$OUT/tmp_src/lib_mac.fsc" -o "$OUT/libficsh_arm64.dylib"

# 4. x86_64-macos binaries (codesign --verify and Rosetta 2)
./build/ficshc -O2 --target=x86_64-macos tests/test_std_full.fsc -o "$OUT/test_std_x64"
./build/ficshc -O2 --target=x86_64-macos --shared "$OUT/tmp_src/lib_mac.fsc" -o "$OUT/libficsh_x64.dylib"

rm -rf "$OUT/tmp_src"
chmod +x "$OUT/ficshc_arm64" "$OUT"/test_*
echo "ok: cross-compiled macOS Mach-O bundle in $OUT"
