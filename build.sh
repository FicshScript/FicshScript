#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# ==============================================================================
# FicshScript Self-Hosted Compiler Build Script (Previous-Release Chain)
# ==============================================================================
# Starting after release 26.1.0.0 (the final from-scratch hex-zero bootstrapped
# release), new FicshScript compiler versions are built directly from the
# previous versioned `ficshc` release with a bit-for-bit stage2 == stage3
# self-hosting fixpoint proof.
#
# Usage:
#   ./build.sh [PREV_FICSHC] [--target <triple>] [--memory=fast|off] [--cpu=<p>]
#
# Examples:
#   ./build.sh /path/to/ficshc-26.1.0.0
#   PREV_FICSHC=./build/ficshc ./build.sh
#   ./build.sh ./build/ficshc --target=aarch64-macos --cpu=apple-m1
# ==============================================================================
set -eu

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
mkdir -p build

PREV_COMPILER="${PREV_FICSHC:-}"
TARGET=""
MEM_MODE="fast"
CPU_PROFILE="baseline"

while [ $# -gt 0 ]; do
    case "$1" in
        --target=*) TARGET="${1#--target=}"; shift ;;
        --target)   TARGET="$2"; shift 2 ;;
        --memory=*) MEM_MODE="${1#--memory=}"; shift ;;
        --cpu=*)    CPU_PROFILE="${1#--cpu=}"; shift ;;
        -h|--help)
            sed -n '10,25p' "$0"
            exit 0
            ;;
        *)
            if [ -z "$PREV_COMPILER" ]; then
                PREV_COMPILER="$1"
            else
                echo "build.sh error: unexpected argument: $1" >&2
                exit 1
            fi
            shift
            ;;
    esac
done

if [ -z "$PREV_COMPILER" ]; then
    if [ -x "./build/ficshc" ]; then
        PREV_COMPILER="./build/ficshc"
    elif command -v ficshc >/dev/null 2>&1; then
        PREV_COMPILER="$(command -v ficshc)"
    else
        echo "build.sh error: no previous ficshc release specified or found on PATH." >&2
        echo "  Pass one explicitly: ./build.sh /path/to/ficshc-26.1.0.0" >&2
        echo "  (Or run ./bootstrap.sh to forge the 26.1.0.0 bootstrap baseline.)" >&2
        exit 1
    fi
fi

if [ ! -x "$PREV_COMPILER" ]; then
    echo "build.sh error: previous compiler is not executable: $PREV_COMPILER" >&2
    exit 1
fi

# Detect host triple
HOST_OS="$(uname -s)"
HOST_ARCH="$(uname -m)"
case "$HOST_OS" in
    Linux)  HOST_OS_NORM="linux" ;;
    Darwin) HOST_OS_NORM="macos" ;;
    MINGW*|MSYS*|CYGWIN*) HOST_OS_NORM="windows" ;;
    *) echo "build.sh error: unsupported host OS: $HOST_OS" >&2; exit 1 ;;
esac
case "$HOST_ARCH" in
    x86_64|amd64)  HOST_ARCH_NORM="x86_64" ;;
    arm64|aarch64) HOST_ARCH_NORM="aarch64" ;;
    *) echo "build.sh error: unsupported host arch: $HOST_ARCH" >&2; exit 1 ;;
esac
HOST_TRIPLE="${HOST_ARCH_NORM}-${HOST_OS_NORM}"

if [ -z "$TARGET" ]; then
    TARGET="$HOST_TRIPLE"
fi

case "$TARGET" in
    x86_64-linux)    HOST_SHIMS="compiler/host_linux.fs compiler/host_cpu_x64.fs";        OUT_EXT="" ;;
    aarch64-linux)   HOST_SHIMS="compiler/host_linux_arm64.fs compiler/host_cpu_arm64.fs"; OUT_EXT="" ;;
    x86_64-windows)  HOST_SHIMS="compiler/host_win64.fs compiler/host_cpu_x64.fs";        OUT_EXT=".exe" ;;
    x86_64-macos)    HOST_SHIMS="compiler/host_macos.fs compiler/host_cpu_x64.fs";        OUT_EXT="" ;;
    aarch64-macos)   HOST_SHIMS="compiler/host_macos.fs compiler/host_cpu_arm64.fs";      OUT_EXT="" ;;
    *) echo "build.sh error: unsupported compiler host target: $TARGET" >&2; exit 1 ;;
esac

CORE_SRCS="
  compiler/common.fs
  $HOST_SHIMS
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

echo "Building ficshc for $TARGET (--cpu=$CPU_PROFILE --memory=$MEM_MODE) using: $PREV_COMPILER"

if [ "$TARGET" = "$HOST_TRIPLE" ]; then
    "$PREV_COMPILER" -O2 --target="$TARGET" --cpu="$CPU_PROFILE" --memory="$MEM_MODE" $CORE_SRCS -o "build/ficshc_next_s2${OUT_EXT}"
    chmod +x "build/ficshc_next_s2${OUT_EXT}"
    "./build/ficshc_next_s2${OUT_EXT}" -O2 --target="$TARGET" --cpu="$CPU_PROFILE" --memory="$MEM_MODE" $CORE_SRCS -o "build/ficshc_next_s3${OUT_EXT}"
    cmp "build/ficshc_next_s2${OUT_EXT}" "build/ficshc_next_s3${OUT_EXT}"
    cp "build/ficshc_next_s3${OUT_EXT}" "build/ficshc${OUT_EXT}"
    chmod +x "build/ficshc${OUT_EXT}"
    rm -f "build/ficshc_next_s2${OUT_EXT}" "build/ficshc_next_s3${OUT_EXT}"
    echo "OK: build/ficshc${OUT_EXT} ($(wc -c < "build/ficshc${OUT_EXT}") bytes, stage2 == stage3 BIT-FOR-BIT IDENTICAL!)"
    "./build/ficshc${OUT_EXT}" --version
else
    OUT_BIN="build/ficshc-${TARGET}${OUT_EXT}"
    "$PREV_COMPILER" -O2 --target="$TARGET" --cpu="$CPU_PROFILE" --memory="$MEM_MODE" $CORE_SRCS -o "$OUT_BIN"
    chmod +x "$OUT_BIN"
    echo "OK: Cross-compiled $OUT_BIN ($(wc -c < "$OUT_BIN") bytes)"
fi
