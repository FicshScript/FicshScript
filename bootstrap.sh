#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# ==============================================================================
# FicshScript 26.1.0.0 — Final From-Scratch Hex-Zero Bootstrap Script
# ==============================================================================
# Builds FicshScript 26.1.0.0 from raw x86-64 machine-code hex bytes with ZERO
# external compilers, ZERO assemblers, ZERO linkers, ZERO Python/LLVM!
#
# NOTE: Release 26.1.0.0 is the FINAL release built via this from-scratch
# hex-zero bootstrap chain. All future versions (> 26.1.0.0) are compiled from
# the previous versioned ficshc release using ./build.sh!
#
# Chain:
#   stage0/hex0.hex0  -> build/hex0      (252 B, bit-for-bit self-reproducing)
#   stage0/hex1.hex0  -> build/hex1      (776 B, symbolic hex linker)
#   stage0/m0.hex1    -> build/m0        (2.8 KB, macro assembler)
#   stage1/fs1_*.m0   -> build/fs1       (19 KB, seed FicshScript Core compiler)
#   compiler/*.fs     -> build/ficshc_s1 (stage 1, compiled by fs1)
#   compiler/*.fs     -> build/ficshc_s2 (stage 2, self-hosted at -O2)
#   compiler/*.fs     -> build/ficshc_s3 (stage 3, fixpoint proof: s2 == s3!)
# ==============================================================================
set -eu

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
mkdir -p build

echo "[1/7] Forging Rung 0 (hex0) from raw x86-64 hex bytes via POSIX sh..."
sh -c '
hex=$(sed "s/[#;].*//" stage0/hex0.hex0 | tr -cd "0-9A-Fa-f")
while [ -n "$hex" ]; do
    b="${hex%${hex#??}}"
    hex="${hex#??}"
    printf "\\$(printf "%03o" "0x$b")"
done
' > build/hex0
chmod +x build/hex0
./build/hex0 < stage0/hex0.hex0 > build/hex0.check
cmp build/hex0 build/hex0.check
rm -f build/hex0.check
echo "      OK: build/hex0 ($(wc -c < build/hex0) bytes, self-reproduced bit-for-bit)"

echo "[2/7] Forging Rung 1 (hex1) with hex0..."
./build/hex0 < stage0/hex1.hex0 > build/hex1
chmod +x build/hex1
echo "      OK: build/hex1 ($(wc -c < build/hex1) bytes)"

echo "[3/7] Forging Rung 2 (m0) with hex1..."
./build/hex1 < stage0/m0.hex1 > build/m0
chmod +x build/m0
echo "      OK: build/m0 ($(wc -c < build/m0) bytes)"

echo "[4/7] Forging Rung 3 (fs1 seed compiler) with m0..."
cat stage0/x86_64.m0 \
    stage1/fs1_defs.m0 \
    stage1/fs1_lex.m0 \
    stage1/fs1_sym.m0 \
    stage1/fs1_emit.m0 \
    stage1/fs1_parse.m0 \
    | ./build/m0 > build/fs1
chmod +x build/fs1
echo "      OK: build/fs1 ($(wc -c < build/fs1) bytes)"

COMPILER_CORE="
  compiler/common.fs
  compiler/host_linux.fs
  compiler/host_cpu_x64.fs
  compiler/types.fs
  compiler/lexer.fs
  compiler/ir.fs
  compiler/frontend_decl.fs
  compiler/frontend_expr.fs
  compiler/mem_audit.fs
  compiler/mem_rt.fs
  compiler/ir_opt.fs
  compiler/ra_core.fs
  compiler/enc_x64.fs
  compiler/backend_x64.fs
  compiler/emit_elf64.fs
  compiler/emit_pe64.fs
"

COMPILER_S1_SRCS="$COMPILER_CORE compiler/stub_backends.fs compiler/main.fs"
COMPILER_SRCS="
  compiler/common.fs
  compiler/host_linux.fs
  compiler/host_cpu_x64.fs
  compiler/types.fs
  compiler/lexer.fs
  compiler/ir.fs
  compiler/frontend_decl.fs
  compiler/frontend_expr.fs
  compiler/mem_audit.fs
  compiler/mem_rt.fs
  compiler/ir_opt.fs
  compiler/ra_core.fs
  compiler/enc_x64.fs
  compiler/backend_x64.fs
  compiler/enc_arm64.fs
  compiler/backend_arm64.fs
  compiler/emit_elf64.fs
  compiler/emit_pe64.fs
  compiler/sha256.fs
  compiler/emit_macho64.fs
  compiler/main.fs
"

echo "[5/7] Compiling Rung 4 Stage 1 (ficshc_s1) with fs1..."
./build/fs1 -o build/ficshc_s1 $COMPILER_S1_SRCS
echo "      OK: build/ficshc_s1 ($(wc -c < build/ficshc_s1) bytes)"

echo "[6/7] Self-hosting Stage 2 & Stage 3 at -O2 (triple-stage fixpoint proof)..."
./build/ficshc_s1 -O2 -o build/ficshc_s2 $COMPILER_SRCS
./build/ficshc_s2 -O2 -o build/ficshc_s3 $COMPILER_SRCS
cmp build/ficshc_s2 build/ficshc_s3
cp build/ficshc_s3 build/ficshc
chmod +x build/ficshc
echo "      OK: build/ficshc ($(wc -c < build/ficshc) bytes, stage2 == stage3 BIT-FOR-BIT IDENTICAL!)"

echo "[7/7] Running full verification suite (Core, Full Lang, Stdlib, Dynamic ELF64, Win64 PE32+)..."
./build/ficshc -O2 -o build/test_fs1 tests/test_fs1.fs
./build/test_fs1

./build/ficshc -O2 -o build/test_full_lang tests/test_full_lang.fs
./build/test_full_lang

./build/ficshc -O2 -I . -o build/test_std tests/test_std.fs
./build/test_std

./build/ficshc -O2 -o build/test_dyn_elf tests/test_dyn_elf.fs
./build/test_dyn_elf

./build/ficshc --target x86_64-windows -O2 -o build/test_win64.exe tests/test_win64.fs
echo "      Cross-compiled Windows PE32+: build/test_win64.exe ($(wc -c < build/test_win64.exe) bytes)"

rm -f build/test_fs1 build/test_full_lang build/test_std build/test_dyn_elf

echo ""
echo "=============================================================================="
echo "  FicshScript hex-zero bootstrap & verification SUCCEEDED (zero external CCs)!"
echo "  Compiler ready: $ROOT/build/ficshc"
echo "=============================================================================="
