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
# Builds the FicshScript compiler directly from the previous versioned `ficshc`
# release (recorded in PREV_RELEASE) with a bit-for-bit stage2 == stage3
# self-hosting fixpoint proof.
#
# To rebuild from raw 252-byte hex bytes completely from scratch, check out the
# final bootstrapped baseline tag `v26.1.0.0`, run `./bootstrap.sh`, and pass
# that resulting `ficshc` binary forward through subsequent releases via this
# script.
#
# Usage:
#   ./build.sh [PREV_FICSHC | --fetch] [--target <triple>] [--memory=fast|off] [--cpu=<p>]
#
# Examples:
#   ./build.sh --fetch
#   ./build.sh /path/to/ficshc-26.1.0.0
#   PREV_FICSHC=./build/ficshc ./build.sh
#   ./build.sh ./build/ficshc --target=aarch64-macos --cpu=apple-m1
# ==============================================================================
set -eu

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
mkdir -p build

PREV_VER="$(tr -d ' \t\r\n' < PREV_RELEASE 2>/dev/null || echo '26.1.0.0')"
PREV_COMPILER="${PREV_FICSHC:-}"
FETCH_PREV=0
TARGET=""
MEM_MODE="fast"
CPU_PROFILE="baseline"

while [ $# -gt 0 ]; do
    case "$1" in
        --fetch)    FETCH_PREV=1; shift ;;
        --target=*) TARGET="${1#--target=}"; shift ;;
        --target)   TARGET="$2"; shift 2 ;;
        --memory=*) MEM_MODE="${1#--memory=}"; shift ;;
        --cpu=*)    CPU_PROFILE="${1#--cpu=}"; shift ;;
        -h|--help)
            sed -n '10,29p' "$0"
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

fetch_prev_release() {
    PLAT="${HOST_OS_NORM}-${HOST_ARCH_NORM}"
    if [ "$HOST_OS_NORM" = "windows" ]; then
        ARCHIVE="ficshscript-${PREV_VER}-${PLAT}.zip"
        BIN_REL="ficshscript-${PREV_VER}-${PLAT}/ficshc.exe"
    else
        ARCHIVE="ficshscript-${PREV_VER}-${PLAT}.tar.gz"
        BIN_REL="ficshscript-${PREV_VER}-${PLAT}/ficshc"
    fi
    CACHED_DIR="build/prev"
    CACHED_BIN="${CACHED_DIR}/${BIN_REL}"
    if [ -x "$CACHED_BIN" ]; then
        PREV_COMPILER="$CACHED_BIN"
        return 0
    fi
    mkdir -p "$CACHED_DIR"
    BASE_URL="https://github.com/FicshScript/FicshScript/releases/download/v${PREV_VER}"
    echo "Fetching verified previous release v${PREV_VER} (${ARCHIVE})..."
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL "${BASE_URL}/${ARCHIVE}" -o "${CACHED_DIR}/${ARCHIVE}"
        curl -fsSL "${BASE_URL}/SHA256SUMS.txt" -o "${CACHED_DIR}/SHA256SUMS.txt"
    elif command -v wget >/dev/null 2>&1; then
        wget -qO "${CACHED_DIR}/${ARCHIVE}" "${BASE_URL}/${ARCHIVE}"
        wget -qO "${CACHED_DIR}/SHA256SUMS.txt" "${BASE_URL}/SHA256SUMS.txt"
    else
        echo "build.sh error: curl or wget required for --fetch" >&2
        exit 1
    fi
    (
        cd "$CACHED_DIR"
        if command -v sha256sum >/dev/null 2>&1; then
            grep "  ${ARCHIVE}\$" SHA256SUMS.txt | sha256sum -c -
        elif command -v shasum >/dev/null 2>&1; then
            grep "  ${ARCHIVE}\$" SHA256SUMS.txt | shasum -a 256 -c -
        fi
        if [ "$HOST_OS_NORM" = "windows" ]; then
            unzip -qo "$ARCHIVE"
        else
            tar -xzf "$ARCHIVE"
        fi
    )
    chmod +x "$CACHED_BIN"
    PREV_COMPILER="$CACHED_BIN"
}

if [ "$FETCH_PREV" -eq 1 ] && [ -z "$PREV_COMPILER" ]; then
    fetch_prev_release
fi

if [ -z "$PREV_COMPILER" ]; then
    CACHED_DEFAULT="build/prev/ficshscript-${PREV_VER}-${HOST_OS_NORM}-${HOST_ARCH_NORM}/ficshc"
    if [ -x "$CACHED_DEFAULT" ]; then
        PREV_COMPILER="$CACHED_DEFAULT"
    elif [ -x "./build/ficshc" ]; then
        PREV_COMPILER="./build/ficshc"
    elif command -v ficshc >/dev/null 2>&1; then
        PREV_COMPILER="$(command -v ficshc)"
    else
        echo "build.sh error: no previous ficshc release specified or found locally." >&2
        echo "  Fetch v${PREV_VER} automatically : ./build.sh --fetch" >&2
        echo "  Or pass a local binary          : ./build.sh /path/to/ficshc-${PREV_VER}" >&2
        echo "  (To build from raw hex bytes, check out tag v26.1.0.0 and run ./bootstrap.sh)" >&2
        exit 1
    fi
fi

if [ ! -x "$PREV_COMPILER" ]; then
    echo "build.sh error: previous compiler is not executable: $PREV_COMPILER" >&2
    exit 1
fi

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
"$PREV_COMPILER" --version 2>&1 || true

if [ "$TARGET" = "$HOST_TRIPLE" ]; then
    "$PREV_COMPILER" -O2 --target="$TARGET" --cpu="$CPU_PROFILE" --memory="$MEM_MODE" $CORE_SRCS -o "build/ficshc_s2${OUT_EXT}"
    chmod +x "build/ficshc_s2${OUT_EXT}"
    "./build/ficshc_s2${OUT_EXT}" -O2 --target="$TARGET" --cpu="$CPU_PROFILE" --memory="$MEM_MODE" $CORE_SRCS -o "build/ficshc_s3${OUT_EXT}"
    cmp "build/ficshc_s2${OUT_EXT}" "build/ficshc_s3${OUT_EXT}"
    cp "build/ficshc_s3${OUT_EXT}" "build/ficshc${OUT_EXT}"
    chmod +x "build/ficshc${OUT_EXT}"
    echo "OK: build/ficshc${OUT_EXT} ($(wc -c < "build/ficshc${OUT_EXT}") bytes, stage2 == stage3 BIT-FOR-BIT IDENTICAL!)"
    "./build/ficshc${OUT_EXT}" --version
else
    OUT_BIN="build/ficshc-${TARGET}${OUT_EXT}"
    "$PREV_COMPILER" -O2 --target="$TARGET" --cpu="$CPU_PROFILE" --memory="$MEM_MODE" $CORE_SRCS -o "$OUT_BIN"
    chmod +x "$OUT_BIN"
    echo "OK: Cross-compiled $OUT_BIN ($(wc -c < "$OUT_BIN") bytes)"
fi
