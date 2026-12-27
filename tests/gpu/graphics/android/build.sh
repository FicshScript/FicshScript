#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
# SPDX-License-Identifier: FSPL-1.0
# Build a local, debug-signed smoke APK. No device access or installation.
set -euo pipefail
src="$(cd "$(dirname "$0")" && pwd)"
cc="${1:-$src/../../../../build/ficshc}"
out="${2:-$PWD/graphics-smoke.apk}"
sdk="${ANDROID_HOME:?Set ANDROID_HOME to an Android SDK with a platform and build-tools}"
bt="$(find "$sdk/build-tools" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -1)"
jar="$(find "$sdk/platforms" -name android.jar | sort -V | tail -1)"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work/lib/arm64-v8a" "$work/classes"
"$cc" -O2 --target=aarch64-android --shared --gpu=vulkan:1.0,vulkan:1.1,vulkan:1.2,vulkan:1.3,vulkan:1.4 \
    "$src/../native_live.fsc" -o "$work/lib/arm64-v8a/libgfx.so"
javac --release 8 -classpath "$jar" -d "$work/classes" "$src/Smoke.java"
"$bt/d8" --min-api 29 --lib "$jar" --output "$work" "$work/classes/org/ficshscript/gfx/Smoke.class"
"$bt/aapt2" link -I "$jar" --manifest "$src/AndroidManifest.xml" -o "$work/base.apk"
(cd "$work" && zip -q base.apk classes.dex lib/arm64-v8a/libgfx.so)
"$bt/zipalign" -f 4 "$work/base.apk" "$work/aligned.apk"
keytool -genkeypair -keystore "$work/debug.p12" -storepass android -alias debug -keyalg RSA -validity 1 -dname "CN=FicshScript Local Test"
"$bt/apksigner" sign --ks "$work/debug.p12" --ks-pass pass:android --out "$out" "$work/aligned.apk"
