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

echo "=== GPU Phase 1A.4 Tests (Fat Bundle, Host Runtime, Live Triple-Oracle & Trap-134) ==="

# Compile and verify zero link-time GPU SDK dependencies
"$FICSHC" -O2 tests/gpu/p1a4_triple_oracle.fsc -o "$TMP/triple_oracle"
if ldd "$TMP/triple_oracle" | grep -qiE "vulkan|hsa|llvm|hip|cuda"; then
    echo "FAIL: executable links GPU SDK directly instead of runtime dlopen:"
    ldd "$TMP/triple_oracle"
    exit 1
fi
echo "  ok: Cat 1 zero link-time GPU SDK deps (zero external compiler invocation)"

# Compile trap-134 OOB binary (default --memory=fast enables --gpu-trap=fast)
"$FICSHC" -O2 tests/gpu/p1a4_trap_oob.fsc -o "$TMP/trap_oob"

# 2. Triple-Oracle numerical execution across live backends
# 2a. Vulkan (RX 7800 XT RADV Vulkan 1.4, N=1,000,003)
out_vk=$(FICSH_GPU_BACKEND=vulkan "$TMP/triple_oracle" 1000003)
echo "$out_vk" | grep -q "PASS backend=vulkan"
echo "  ok: Cat 2a RX 7800 XT RADV Vulkan 1.4 Triple-Oracle passed (N=1,000,003)"

# 2b. Vulkan + Khronos Validation Layers
FICSH_GPU_BACKEND=vulkan FICSH_GPU_VK_VALIDATE=1 "$TMP/triple_oracle" 1000003 >"$TMP/vk_val_out.txt" 2>"$TMP/vk_val_err.txt"
grep -q "PASS backend=vulkan" "$TMP/vk_val_out.txt"
if grep -qiE "validation error|VUID-" "$TMP/vk_val_err.txt"; then
    echo "FAIL: Khronos Validation Layers reported errors on RADV:"
    cat "$TMP/vk_val_err.txt"
    exit 1
fi
echo "  ok: Cat 2b RADV + VK_LAYER_KHRONOS_validation passed (0 validation errors)"

# 2c. Lavapipe software Vulkan + Khronos Validation Layers (N=4099)
FICSH_GPU_BACKEND=lavapipe FICSH_GPU_VK_VALIDATE=1 "$TMP/triple_oracle" 4099 >"$TMP/lvp_out.txt" 2>"$TMP/lvp_err.txt"
grep -q "PASS backend=lavapipe" "$TMP/lvp_out.txt"
if grep -qiE "validation error|VUID-" "$TMP/lvp_err.txt"; then
    echo "FAIL: Khronos Validation Layers reported errors on Lavapipe:"
    cat "$TMP/lvp_err.txt"
    exit 1
fi
echo "  ok: Cat 2c Lavapipe + VK_LAYER_KHRONOS_validation passed (N=4,099, 0 validation errors)"

# 2d. Native AMD gfx1101 ROCr HSA (RX 7800 XT, N=1,000,003)
out_amd=$(FICSH_GPU_BACKEND=amd "$TMP/triple_oracle" 1000003)
echo "$out_amd" | grep -q "PASS backend=amd"
echo "  ok: Cat 2d RX 7800 XT Native gfx1101 ROCr HSA Triple-Oracle passed (N=1,000,003)"

# 2e. Default auto-selection
out_auto=$(env -u FICSH_GPU_BACKEND "$TMP/triple_oracle" 1000003)
echo "$out_auto" | grep -q "PASS backend=amd"
echo "  ok: Cat 2e Default auto-selection passed ($out_auto)"

# 3. Trap-134 live GPU bounds trap verification (15s watchdog)
run_trap_check() {
    local label="$1"
    shift
    set +e
    env "$@" timeout 15 "$TMP/trap_oob" >"$TMP/trap_out.txt" 2>"$TMP/trap_err.txt"
    local rc=$?
    set -e
    if [ "$rc" -ne 134 ]; then
        echo "FAIL: [$label] trap_oob exited with $rc instead of 134"
        cat "$TMP/trap_err.txt"
        exit 1
    fi
    grep -q "\[ficsh-gpu trap\]" "$TMP/trap_err.txt"
    grep -q "len=256" "$TMP/trap_err.txt"
    grep -q "idx=256" "$TMP/trap_err.txt"
    echo "  ok: [$label] live GPU trap-134: $(tr -d '\r' < "$TMP/trap_err.txt" | head -n1)"
}

run_trap_check "RADV Vulkan 1.4" FICSH_GPU_BACKEND=vulkan
run_trap_check "Lavapipe + Validation" FICSH_GPU_BACKEND=lavapipe FICSH_GPU_VK_VALIDATE=1
run_trap_check "Native AMD gfx1101 ROCr" FICSH_GPU_BACKEND=amd

# 4. Also verify --memory=verified compiles cleanly with @gpu_launch
"$FICSHC" -O2 --memory=verified tests/gpu/p1a4_triple_oracle.fsc -o "$TMP/triple_verified"
FICSH_GPU_BACKEND=vulkan "$TMP/triple_verified" 4099 | grep -q "PASS backend=vulkan"
FICSH_GPU_BACKEND=amd "$TMP/triple_verified" 4099 | grep -q "PASS backend=amd"
echo "  ok: Cat 4 --memory=verified GPU compile & execution passed"

echo "PASS: all Phase 1A.4 GPU checks passed"
