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

echo "=== GPU Phase 4 Verification Suite (CDNA + Tensor Cores + L4 Benchmarks) ==="

# 1. Machine-readable AMD ISA generator (GFX9/10/11/12) + llvm-mc differential verification
python3 "$ROOT/tools/gen_amd_isa.py" --check --verify-llvm-mc
echo "  ok: Cat 1 gen_amd_isa.py --check --verify-llvm-mc passed"

# 2. All 4 AMD CDNA targets (gfx908, gfx90a, gfx942, gfx950) + MFMA + offset folding + watchdog
for t in gfx908 gfx90a gfx942 gfx950; do
    sub="$TMP/cdna_$t"
    mkdir -p "$sub" "$sub/sg" "$sub/tr"
    "$FICSHC" -O2 --gpu="amd:$t" --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$sub" "$ROOT/tests/gpu/p2b_vk_caps.fsc"
    extra="--require-watchdog"
    if [ "$t" != "gfx908" ]; then extra="$extra --require-mfma"; fi
    python3 "$ROOT/tools/verify_amd_hsaco.py" $extra "$sub/k_sg_rotate_dot.hsaco" >/dev/null

    "$FICSHC" -O2 --gpu="amd:$t" --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$sub/sg" "$ROOT/tests/gpu/p1b_sgemm_tiled.fsc"
    python3 "$ROOT/tools/verify_amd_hsaco.py" --require-watchdog "$sub/sg/sgemm_tiled_16x16.hsaco" >/dev/null

    "$FICSHC" -O2 --gpu="amd:$t" --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$sub/tr" "$ROOT/tests/gpu/p1b_strategy_b_trap.fsc"
    python3 "$ROOT/tools/verify_amd_hsaco.py" --require-watchdog "$sub/tr/"*.hsaco >/dev/null
done
echo "  ok: Cat 2 CDNA Wave64 (gfx908 + gfx90a/gfx942/gfx950 MFMA) verified offline"

# 3. AMD RDNA3/4 WMMA + live RX 7800 XT differential vs Vulkan 1.4 & CPU
for t in gfx1101 gfx1200; do
    sub="$TMP/wmma_$t"
    mkdir -p "$sub"
    "$FICSHC" -O2 --gpu="amd:$t" --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$sub" "$ROOT/tests/gpu/p2b_vk_caps.fsc"
    python3 "$ROOT/tools/verify_amd_hsaco.py" --require-watchdog --require-wmma "$sub/k_sg_rotate_dot.hsaco" >/dev/null
done

"$FICSHC" -O2 --gpu=amd:gfx1101,vulkan:1.4 --gpu-watchdog=1000000 "$ROOT/tests/gpu/p2b_vk_caps.fsc" -o "$TMP/p2b_live"
FICSH_GPU_BACKEND=amd    "$TMP/p2b_live" | grep -q "PASS p2b_vk_caps backend=amd"
FICSH_GPU_BACKEND=vulkan "$TMP/p2b_live" | grep -q "PASS p2b_vk_caps backend=vulkan"

mkdir -p "$TMP/wg_chk"
"$FICSHC" -O2 --gpu=amd:gfx1101 --gpu-watchdog=50000000 --gpu-emit-only --gpu-emit-dir="$TMP/wg_chk" "$ROOT/benchmarks/gpu/bench_wmma_gemm.fsc"
python3 "$ROOT/tools/verify_amd_hsaco.py" --require-watchdog --require-wmma "$TMP/wg_chk/"*.hsaco >/dev/null
"$FICSHC" -O2 --gpu=amd:gfx1101,vulkan:1.4 --gpu-watchdog=50000000 "$ROOT/benchmarks/gpu/bench_wmma_gemm.fsc" -o "$TMP/wg_live"
FICSH_GPU_BACKEND=amd    "$TMP/wg_live" | grep -q "BENCH name=wmma_gemm backend=amd"
FICSH_GPU_BACKEND=vulkan "$TMP/wg_live" | grep -q "BENCH name=wmma_gemm backend=vulkan"
echo "  ok: Cat 3 AMD RDNA3/4 WMMA verified & live RX 7800 XT amd + vulkan:1.4 passed CPU ref"

# 4. NVIDIA Tensor Core HMMA (SM75..SM120) + PTX mma.sync.aligned + Pascal scalar fallback
python3 "$ROOT/tools/verify_nv_cubin.py" --self-test
for sm in 61 75 80 89 90 100 120; do
    sub="$TMP/nv_$sm"
    mkdir -p "$sub"
    "$FICSHC" -O2 --gpu="nvidia:sm_${sm},nvidia-ptx:sm_${sm}" --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$sub" "$ROOT/tests/gpu/p2b_vk_caps.fsc"
    extra=""
    if [ "$sm" -ge 75 ]; then extra="--require-hmma"; fi
    python3 "$ROOT/tools/verify_nv_cubin.py" --expect-sm "$sm" $extra "$sub/"*.cubin >/dev/null
    python3 "$ROOT/tools/verify_nv_cubin.py" --ptx --expect-sm "$sm" $extra "$sub/"*.ptx >/dev/null
done
echo "  ok: Cat 4 NVIDIA CUBIN HMMA + PTX mma.sync verified across sm_61..sm_120"

# 5. Live RX 7800 XT L4 quick benchmark sanity + 50/50 support matrix (0 L0/L1 targets)
python3 "$ROOT/benchmarks/run_gpu_benchmarks.py" --ficshc "$FICSHC" --quick
python3 "$ROOT/tests/tools/check_gpu_support_matrix.py"
python3 - "$ROOT/docs/gpu_support_matrix.json" << 'PYEOF'
import json, sys
with open(sys.argv[1]) as f:
    m = json.load(f)
low = [t["id"] for t in m["targets"] if t["level"] in ("L0", "L1")]
assert not low, f"unexpected L0/L1 targets remaining: {low}"
l4 = {t["id"] for t in m["targets"] if t["level"] == "L4"}
assert {"amd:gfx1101", "vulkan:1.4", "vulkan:1.3"} <= l4, f"missing L4 targets: {l4}"
print(f"  ok: matrix check confirmed 0 L0/L1 across {len(m['targets'])} targets (L4={sorted(l4)})")
PYEOF

echo "PASS: all Phase 4 GPU checks passed"
