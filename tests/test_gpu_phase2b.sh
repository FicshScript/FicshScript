#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

. "$ROOT/tests/gpu/gpu_env.sh"

echo "=== GPU Phase 2B Verification Suite (Vulkan 1.0-1.4, CoopMatrix, Async Sync2, Subgroups, GFX1101) ==="

# 1. Offline SPIR-V validation + disassembly checks across Vulkan 1.0..1.4
if gpu_tool spirv "Cat 1-2 spirv-val/spirv-dis checks"; then
    b10="$TMP/spv_base"
    mkdir -p "$b10"
    "$FICSHC" -O2 --gpu=vulkan:1.0,vulkan:1.1,vulkan:1.2,vulkan:1.3,vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$b10" "$ROOT/tests/gpu/p2b_vk10_base.fsc"
    for v in 0 1 2 3 4; do
        spirv-val --target-env "vulkan1.${v}" "$b10/k_base_compute.vk1${v}.spv"
        spirv-val --target-env "vulkan1.${v}" "$b10/k_coop_portable.vk1${v}.spv"
    done

    # Assert exact memory models / decorations / extensions via spirv-dis
    spirv-dis --no-color "$b10/k_base_compute.vk10.spv" > "$TMP/base10.dis"
    grep -q "OpMemoryModel Logical GLSL450" "$TMP/base10.dis"
    grep -q "OpDecorate .* BufferBlock" "$TMP/base10.dis"

    spirv-dis --no-color "$b10/k_base_compute.vk11.spv" > "$TMP/base11.dis"
    grep -q "OpMemoryModel Logical GLSL450" "$TMP/base11.dis"
    grep -q "OpDecorate .* Block" "$TMP/base11.dis"

    spirv-dis --no-color "$b10/k_base_compute.vk12.spv" > "$TMP/base12.dis"
    grep -q "OpMemoryModel PhysicalStorageBuffer64 Vulkan" "$TMP/base12.dis"
    grep -q "SignedZeroInfNanPreserve" "$TMP/base12.dis"
    grep -q "RoundingModeRTE" "$TMP/base12.dis"

    spirv-dis --no-color "$b10/k_base_compute.vk13.spv" > "$TMP/base13.dis"
    grep -q "OpSDot" "$TMP/base13.dis"
    grep -q "OpUDot" "$TMP/base13.dis"

    spirv-dis --no-color "$b10/k_base_compute.vk14.spv" > "$TMP/base14.dis"
    grep -q "FPFastMathDefault" "$TMP/base14.dis"
    grep -q "OpExpectKHR" "$TMP/base14.dis"

    b14="$TMP/spv_caps"
    mkdir -p "$b14"
    "$FICSHC" -O2 --gpu=vulkan:1.1,vulkan:1.2,vulkan:1.3,vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$b14" "$ROOT/tests/gpu/p2b_vk_caps.fsc"
    for v in 1 2 3 4; do
        spirv-val --target-env "vulkan1.${v}" "$b14/k_sg_rotate_dot.vk1${v}.spv"
        spirv-val --target-env "vulkan1.${v}" "$b14/k_coop_16x16.vk1${v}.spv"
    done
    spirv-dis --no-color "$b14/k_sg_rotate_dot.vk14.spv" > "$TMP/caps14.dis"
    grep -q "OpGroupNonUniformRotateKHR" "$TMP/caps14.dis"
    spirv-dis --no-color "$b14/k_coop_16x16.vk14.spv" > "$TMP/coop14.dis"
    grep -q "OpCooperativeMatrixMulAddKHR" "$TMP/coop14.dis"
    echo "  ok: Cat 1 spirv-val (1.0..1.4) + spirv-dis feature checks passed"

    # Determinism check across two independent multi-target emits
    b10_b="$TMP/spv_base_2"
    mkdir -p "$b10_b"
    "$FICSHC" -O2 --gpu=vulkan:1.0,vulkan:1.1,vulkan:1.2,vulkan:1.3,vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$b10_b" "$ROOT/tests/gpu/p2b_vk10_base.fsc"
    for f in "$b10"/*.spv; do
        bn="$(basename "$f")"
        cmp -s "$f" "$b10_b/$bn" || { echo "FAIL: non-deterministic SPIR-V output for $bn"; exit 1; }
    done
    echo "  ok: Cat 2 multi-version SPIR-V determinism check passed"
fi

# 2. Mandatory offline AMD HSACO verifier (--require-watchdog) BEFORE any live AMD run
amd_dir="$TMP/amd_out"
mkdir -p "$amd_dir"
"$FICSHC" -O2 --gpu=amd:gfx1101 --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$amd_dir" "$ROOT/tests/gpu/p2b_vk_caps.fsc"
if gpu_tool llvm "Cat 3 offline AMD HSACO verifier"; then
    for h in "$amd_dir"/*.hsaco; do
        python3 "$ROOT/tools/verify_amd_hsaco.py" --require-watchdog "$h"
    done
    echo "  ok: Cat 3 offline AMD HSACO verifier (--require-watchdog) passed"
fi

# 3. Build host+GPU fat binaries (Vulkan 1.0..1.4 + AMD gfx1101 with watchdog)
"$FICSHC" -O2 --gpu=vulkan:1.0,vulkan:1.1,vulkan:1.2,vulkan:1.3,vulkan:1.4,amd:gfx1101 --gpu-watchdog=1000000 \
    "$ROOT/tests/gpu/p2b_vk10_base.fsc" -o "$TMP/host_base"
"$FICSHC" -O2 --gpu=vulkan:1.1,vulkan:1.2,vulkan:1.3,vulkan:1.4,amd:gfx1101 --gpu-watchdog=1000000 \
    "$ROOT/tests/gpu/p2b_vk_caps.fsc" -o "$TMP/host_caps"
echo "  ok: Cat 4 built fat host+GPU test binaries"

run_vk_checked() {
    local bin="$1"
    local be="$2"
    local ver="$3"
    local outlog="$TMP/out_${be}_${ver}.txt"
    local errlog="$TMP/err_${be}_${ver}.txt"
    if ! FICSH_GPU_BACKEND="$be" FICSH_GPU_VK_VERSION="$ver" FICSH_GPU_VK_VALIDATE=1 "$bin" > "$outlog" 2> "$errlog"; then
        echo "FAIL: $bin failed for backend=$be FICSH_GPU_VK_VERSION=$ver"
        cat "$outlog" "$errlog"
        exit 1
    fi
    if grep -qiE "validation error|VUID-" "$errlog"; then
        echo "FAIL: Vulkan validation layer reported errors for backend=$be ver=$ver:"
        cat "$errlog"
        exit 1
    fi
    cat "$outlog"
}

# 4. Live execution across Vulkan 1.0..1.4 on Lavapipe + RADV (RX 7800 XT) + AMD gfx1101
for be in lavapipe vulkan; do
    if gpu_has "$be" "Cat 5 live Vulkan 1.0..1.4 on $be" validate; then
        for v in 1.0 1.1 1.2 1.3 1.4; do run_vk_checked "$TMP/host_base" "$be" "$v"; done
        for v in 1.1 1.2 1.3 1.4; do run_vk_checked "$TMP/host_caps" "$be" "$v"; done
        echo "  ok: Cat 5 live Vulkan 1.0..1.4 execution on $be passed (0 validation errors)"
    fi
done

if gpu_has amd "Cat 6 live native AMD gfx1101"; then
    FICSH_GPU_BACKEND=amd "$TMP/host_base"
    FICSH_GPU_BACKEND=amd "$TMP/host_caps"
    echo "  ok: Cat 6 live native AMD gfx1101 execution passed"
fi

gpu_summary
echo "PASS: tests/test_gpu_phase2b.sh"
