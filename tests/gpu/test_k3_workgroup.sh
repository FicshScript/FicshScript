#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# K3: one launch-geometry rule on every backend (see docs/gpu.md, "Launching Kernels").
#   Cat 1  SPIR-V for each Vulkan version: fixed kernels keep LocalSize; dynamic kernels are specializable
#          (LocalSizeId on 1.3+, a WorkgroupSize spec-constant composite before), spirv-val clean.   (offline)
#   Cat 2  gpu_rt_resolve_geometry table on a synthetic bundle.                                      (offline)
#   Cat 3  all 6 targets and every --memory mode build a GPU program.                                (offline)
#   Cat 4  AMD / NVIDIA code: .reqntid and .max_flat_workgroup_size only for fixed kernels.          (offline)
#   Cat 5  live: the same 9 launches on RADV 1.0-1.4 modules, lavapipe and native AMD give one golden output.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
FICSHC_ARG="${1:-${FICSHC:-$ROOT/build/ficshc}}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
HERE="$ROOT/tests/gpu"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
if [ -f "$HERE/gpu_env.sh" ]; then . "$HERE/gpu_env.sh"; else
    LLVM_READELF="${LLVM_READELF:-$(command -v llvm-readelf || echo /opt/rocm/llvm/bin/llvm-readelf)}"
    gpu_has() { return 0; }; gpu_tool() { [ -x "$LLVM_READELF" ] || { echo "  skip: $2 -- no llvm-readelf"; return 1; }; }; gpu_summary() { :; }
fi
echo "=== K3 launch geometry (ficshc: $FICSHC) ==="

# --- Cat 1: SPIR-V shape per Vulkan version ---------------------------------------------------------------
if gpu_tool spirv "Cat 1 SPIR-V LocalSize / LocalSizeId / WorkgroupSize per Vulkan 1.0-1.4"; then
    for v in 1.0 1.1 1.2 1.3 1.4; do
        d="$TMP/spv$v"; mkdir -p "$d"
        "$FICSHC" --gpu=vulkan:$v --gpu-emit-only --gpu-emit-dir="$d" "$HERE/k3_wg_probe.fsc" 2>/dev/null
        for k in dyn_probe fixed_probe; do spirv-val --target-env vulkan$v "$d/$k.spv"; spirv-dis --no-color "$d/$k.spv" > "$d/$k.dis"; done
        # fixed: constant LocalSize, nothing to specialize
        grep -q "OpExecutionMode .* LocalSize 128 1 1" "$d/fixed_probe.dis"
        ! grep -q "SpecId\|WorkgroupSize\|LocalSizeId" "$d/fixed_probe.dis"
        # dynamic: SpecId 0,1,2 (defaults 64,1,1) reach the workgroup size on every version
        grep -q "SpecId 0" "$d/dyn_probe.dis"; grep -q "SpecId 1" "$d/dyn_probe.dis"; grep -q "SpecId 2" "$d/dyn_probe.dis"
        if [ "${v#1.}" -ge 3 ]; then
            grep -q "OpExecutionModeId .* LocalSizeId" "$d/dyn_probe.dis"
            ! grep -q "BuiltIn WorkgroupSize" "$d/dyn_probe.dis"
        else
            grep -q "OpExecutionMode .* LocalSize 1 1 1" "$d/dyn_probe.dis"
            grep -q "BuiltIn WorkgroupSize" "$d/dyn_probe.dis"
            ! grep -q "LocalSize 64 1 1" "$d/dyn_probe.dis"
        fi
    done
    echo "  ok: Cat 1 SPIR-V LocalSize / LocalSizeId / WorkgroupSize per Vulkan 1.0-1.4, spirv-val clean"
fi

# --- Cat 2: the rule itself, no device ---------------------------------------------------------------------
"$FICSHC" --gpu=off "$HERE/k3_geom_unit.fsc" -o "$TMP/geom_unit" 2>/dev/null
"$TMP/geom_unit" 2>"$TMP/geom_err" | tee "$TMP/geom_out" | grep -q "^PASS geom_unit"
grep -q "has cfg.workgroup 256x1x1 but the kernel fixes @kernel(workgroup = \[128, 1, 1\])" "$TMP/geom_err"
echo "  ok: Cat 2 gpu_rt_resolve_geometry table (defaults, equal/zero accepted, mismatch -> GPU_ERR_CONFIG)"

# --- Cat 3: every host target and memory mode compiles a GPU program ---------------------------------------
for t in x86_64-linux aarch64-linux aarch64-android x86_64-windows aarch64-macos x86_64-macos; do
    "$FICSHC" --target=$t --gpu=vulkan:1.1,amd:gfx1101,nvidia:sm_89 "$HERE/k3_wg_probe.fsc" -o "$TMP/xt_$t" 2>/dev/null
done
for m in off fast verified strict provenance tsan full; do
    "$FICSHC" --memory=$m -O2 --gpu=vulkan:1.2 "$HERE/k3_wg_probe.fsc" -o "$TMP/mm_$m" 2>/dev/null
done
echo "  ok: Cat 3 6 targets and 7 memory modes build"

# --- Cat 4: native code carries the workgroup only for fixed kernels ---------------------------------------
mkdir -p "$TMP/nv" "$TMP/amd"
"$FICSHC" --gpu=nvidia-ptx:sm_80,nvidia:sm_89 --gpu-emit-only --gpu-emit-dir="$TMP/nv" "$HERE/k3_wg_probe.fsc" 2>/dev/null
[ "$(grep -c '^\.reqntid' "$TMP/nv/dyn_probe.ptx")" = 1 ]      # one file holds both kernels; only fixed_probe has it
grep -q '^\.reqntid 128, 1, 1' "$TMP/nv/dyn_probe.ptx"
"$FICSHC" --gpu=amd:gfx1101 --gpu-emit-only --gpu-emit-dir="$TMP/amd" "$HERE/k3_wg_probe.fsc" 2>/dev/null
if gpu_tool readelf "Cat 4 .max_flat_workgroup_size"; then
    "$LLVM_READELF" --notes "$TMP"/amd/*.hsaco | grep -q "max_flat_workgroup_size: 128"
    "$LLVM_READELF" --notes "$TMP"/amd/*.hsaco | grep -q "max_flat_workgroup_size: 1024"
fi
echo "  ok: Cat 4 PTX .reqntid only on the fixed kernel; AMD max_flat_workgroup_size 128 vs 1024"

# --- Cat 5: live, one golden output everywhere -------------------------------------------------------------
run_live() { # run_live <label> <backend> <vk_instance_version|-> <vulkan-version-to-compile>
    local label="$1" be="$2" iv="$3" mv="$4" bin="$TMP/live_$1"
    "$FICSHC" -O2 --gpu="$mv" "$HERE/k3_wg_probe.fsc" -o "$bin" 2>/dev/null
    local env=(FICSH_GPU_BACKEND="$be")
    [ "$iv" != "-" ] && env+=(FICSH_GPU_VK_VERSION="$iv")
    env "${env[@]}" FICSH_GPU_VK_VALIDATE="${VAL:-0}" "$bin" > "$TMP/live_$label.out" 2> "$TMP/live_$label.err"
    diff -u "$HERE/k3_wg_golden.txt" <(grep -v '^std.gpu:' "$TMP/live_$label.out") || { echo "FAIL: $label differs from golden"; exit 1; }
    ! grep -qE "VUID-|validation error" "$TMP/live_$label.err" || { echo "FAIL: $label validation messages"; cat "$TMP/live_$label.err"; exit 1; }
    grep -c "^std.gpu: launch of kernel 'fixed_probe'" "$TMP/live_$label.err" | grep -qx 2   # both mismatches reported
    echo "  ok: Cat 5 $label"
}
VAL=0
if gpu_has vulkan "Cat 5 RADV/hardware Vulkan"; then
    gpu_has vulkan "validation" validate && VAL=1
    for v in 1.0 1.1 1.2 1.3 1.4; do run_live "vk$v" vulkan "$v" "vulkan:$v"; done
fi
if gpu_has lavapipe "Cat 5 lavapipe"; then
    for v in 1.1 1.2 1.4; do run_live "lvp$v" lavapipe "$v" "vulkan:$v"; done
fi
if gpu_has amd "Cat 5 native AMD gfx1101"; then run_live amd amd - "amd:gfx1101"; fi
gpu_summary
echo "PASS: K3 launch geometry"
