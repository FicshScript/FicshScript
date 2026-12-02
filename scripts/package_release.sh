#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# ==============================================================================
# scripts/package_release.sh — Package Multi-Platform FicshScript Release Bundles
# ==============================================================================
# Usage:
#   ./scripts/package_release.sh <version> [out_dir] [compiler_bin]
#
# Produces ready-to-run release archives (compiler binary + std/ + LICENSE.md +
# README.md) for all 5 native host platforms plus SHA256SUMS.txt:
#   - ficshscript-<ver>-linux-x86_64.tar.gz
#   - ficshscript-<ver>-linux-aarch64.tar.gz
#   - ficshscript-<ver>-windows-x86_64.zip
#   - ficshscript-<ver>-macos-aarch64.tar.gz
#   - ficshscript-<ver>-macos-x86_64.tar.gz
#   - SHA256SUMS.txt
# ==============================================================================
set -eu

if [ $# -lt 1 ]; then
    echo "usage: $0 <version> [out_dir] [compiler_bin]" >&2
    exit 1
fi

VER="$1"
OUT="${2:-build/release}"
COMP="${3:-./build/ficshc}"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ ! -x "$COMP" ]; then
    echo "package_release.sh error: compiler not executable: $COMP" >&2
    exit 1
fi

VER_OUT="$("$COMP" --version 2>&1)"
echo "Packaging compiler: $VER_OUT"
case "$VER_OUT" in
    "ficshc ${VER} "*) ;;
    *)
        echo "package_release.sh error: version mismatch (expected 'ficshc ${VER} ...', got '$VER_OUT')" >&2
        exit 1
        ;;
esac

rm -rf "$OUT"
mkdir -p "$OUT/stage" "$OUT/raw"
OUT_ABS="$(cd "$OUT" && pwd)"

# 1. Copy verified Linux x86-64 compiler and cross-build the other 4 host binaries
cp "$COMP" "$OUT/raw/ficshc-linux-x86_64"
chmod +x "$OUT/raw/ficshc-linux-x86_64"

./build.sh "$COMP" --target=aarch64-linux --cpu=baseline --memory=fast
cp build/ficshc-aarch64-linux "$OUT/raw/ficshc-linux-aarch64"
chmod +x "$OUT/raw/ficshc-linux-aarch64"

./build.sh "$COMP" --target=x86_64-windows --cpu=baseline --memory=fast
cp build/ficshc-x86_64-windows.exe "$OUT/raw/ficshc-windows-x86_64.exe"

./build.sh "$COMP" --target=aarch64-macos --cpu=apple-m1 --memory=fast
cp build/ficshc-aarch64-macos "$OUT/raw/ficshc-macos-aarch64"
chmod +x "$OUT/raw/ficshc-macos-aarch64"

./build.sh "$COMP" --target=x86_64-macos --cpu=baseline --memory=fast
cp build/ficshc-x86_64-macos "$OUT/raw/ficshc-macos-x86_64"
chmod +x "$OUT/raw/ficshc-macos-x86_64"

# 2. Helper to stage a single platform bundle directory
stage_bundle() {
    PLAT="$1"
    RAW_BIN="$2"
    BIN_NAME="$3"
    DIR="$OUT/stage/ficshscript-${VER}-${PLAT}"
    mkdir -p "$DIR"
    cp "$RAW_BIN" "$DIR/$BIN_NAME"
    chmod +x "$DIR/$BIN_NAME"
    cp -R std "$DIR/std"
    cp LICENSE.md README.md "$DIR/"
}

stage_bundle "linux-x86_64"   "$OUT/raw/ficshc-linux-x86_64"      "ficshc"
stage_bundle "linux-aarch64"  "$OUT/raw/ficshc-linux-aarch64"     "ficshc"
stage_bundle "windows-x86_64" "$OUT/raw/ficshc-windows-x86_64.exe" "ficshc.exe"
stage_bundle "macos-aarch64"  "$OUT/raw/ficshc-macos-aarch64"     "ficshc"
stage_bundle "macos-x86_64"   "$OUT/raw/ficshc-macos-x86_64"      "ficshc"

# 3. Create reproducible archives
for plat in linux-x86_64 linux-aarch64 macos-aarch64 macos-x86_64; do
    tar -C "$OUT/stage" -czf "$OUT/ficshscript-${VER}-${plat}.tar.gz" "ficshscript-${VER}-${plat}"
done

if command -v zip >/dev/null 2>&1; then
    (cd "$OUT_ABS/stage" && zip -qr "$OUT_ABS/ficshscript-${VER}-windows-x86_64.zip" "ficshscript-${VER}-windows-x86_64")
else
    python3 - "$OUT_ABS/stage" "$OUT_ABS/ficshscript-${VER}-windows-x86_64.zip" "ficshscript-${VER}-windows-x86_64" << 'PY'
import os, sys, zipfile
base, out_zip, root_dir = sys.argv[1], sys.argv[2], sys.argv[3]
with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
    top = os.path.join(base, root_dir)
    for dp, dns, fns in os.walk(top):
        dns.sort()
        fns.sort()
        for fn in fns:
            full = os.path.join(dp, fn)
            rel = os.path.relpath(full, base)
            zf.write(full, rel)
PY
fi

# 4. Generate SHA256SUMS.txt (archives + raw compiler binaries)
(
    cd "$OUT"
    sha256sum \
        "ficshscript-${VER}-linux-x86_64.tar.gz" \
        "ficshscript-${VER}-linux-aarch64.tar.gz" \
        "ficshscript-${VER}-windows-x86_64.zip" \
        "ficshscript-${VER}-macos-aarch64.tar.gz" \
        "ficshscript-${VER}-macos-x86_64.tar.gz"
    cd raw
    sha256sum \
        ficshc-linux-x86_64 \
        ficshc-linux-aarch64 \
        ficshc-windows-x86_64.exe \
        ficshc-macos-aarch64 \
        ficshc-macos-x86_64
) > "$OUT/SHA256SUMS.txt"

rm -rf "$OUT/stage" "$OUT/raw"

echo "=== Packaged FicshScript ${VER} release artifacts in ${OUT} ==="
ls -lh "$OUT"
cat "$OUT/SHA256SUMS.txt"
