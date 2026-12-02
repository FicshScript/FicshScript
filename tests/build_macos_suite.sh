#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# =============================================================================
# tests/build_macos_suite.sh — Cross-Compile macOS ARM64 & x86-64 CI Bundle
# Builds native Apple Silicon (aarch64-macos) ficshc + full positive/MT/trap/
# .dylib tests AND x86_64-macos Mach-O verification binaries for macos-latest.
# =============================================================================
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

echo "Cross-compiling macOS ARM64 + x86-64 Mach-O bundle into $OUT ..."

MAC_ARM64_COMP_SRCS="compiler/common.fs compiler/host_macos.fs compiler/host_cpu_arm64.fs compiler/types.fs compiler/lexer.fs compiler/ir.fs compiler/frontend_decl.fs compiler/frontend_expr.fs compiler/mem_audit.fs compiler/mem_rt.fs compiler/ir_opt.fs compiler/ra_core.fs compiler/enc_x64.fs compiler/backend_x64.fs compiler/enc_arm64.fs compiler/backend_arm64.fs compiler/emit_elf64.fs compiler/emit_pe64.fs compiler/sha256.fs compiler/emit_macho64.fs compiler/main.fs"

# 1. Native Apple Silicon Compiler Binary (ficshc_arm64)
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=fast $MAC_ARM64_COMP_SRCS -o "$OUT/ficshc_arm64"

# 2. Apple Silicon Positive, Stdlib, AutoVec, MT Litmus, Stress & Hardening Suites
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 tests/test_phase_d_autovec.fs -o "$OUT/test_autovec_arm64"
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 tests/test_std_full.fs -o "$OUT/test_std_arm64"
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 tests/test_mt_litmus.fs -o "$OUT/test_mt_litmus_arm64"
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 tests/test_mt_stress.fs -o "$OUT/test_mt_stress_arm64"
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 tests/test_mt_hardening.fs -o "$OUT/test_mt_hardening_arm64"

# 3. Apple Silicon Shared Library (.dylib)
cat > "$OUT/tmp_src/lib_mac.fs" << 'EOF'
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
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --shared "$OUT/tmp_src/lib_mac.fs" -o "$OUT/libficsh_arm64.dylib"

# 4. x86_64-macos Verification Binaries (codesign --verify & Rosetta 2)
./build/ficshc -O2 --target=x86_64-macos tests/test_std_full.fs -o "$OUT/test_std_x64"
./build/ficshc -O2 --target=x86_64-macos --shared "$OUT/tmp_src/lib_mac.fs" -o "$OUT/libficsh_x64.dylib"

rm -rf "$OUT/tmp_src"
chmod +x "$OUT/ficshc_arm64" "$OUT"/test_*
echo "OK: Cross-compiled macOS Mach-O bundle in $OUT!"
