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

echo "=== GPU Phase 4 Verification Suite (CDNA + Tensor Cores + L4 Benchmarks) ==="

# 1-2. AMD ISA generator vs llvm-mc, and the CDNA code objects, need LLVM 20+ (gfx950)
if gpu_tool llvm "Cat 1-2 gen_amd_isa.py --verify-llvm-mc and CDNA verification"; then
    # 1. Machine-readable AMD ISA generator (GFX9/10/11/12) + llvm-mc differential verification
    python3 "$ROOT/tools/gen_amd_isa.py" --check --verify-llvm-mc
    echo "  ok: Cat 1 gen_amd_isa.py --check --verify-llvm-mc passed"

    # 2. All 4 AMD CDNA targets (gfx908, gfx90a, gfx942, gfx950) + MFMA + offset folding + watchdog.
    # k_sg_rotate_dot requires subgroup_size = 32, which CDNA (64-lane waves only) cannot run: build it with the one
    # subgroup size CDNA has.
    sed 's/subgroup_size = 32/subgroup_size = 64/' "$ROOT/tests/gpu/p2b_vk_caps.fsc" > "$TMP/p2b_vk_caps_sg64.fsc"
    grep -q "subgroup_size = 64" "$TMP/p2b_vk_caps_sg64.fsc"
    for t in gfx908 gfx90a gfx942 gfx950; do
        sub="$TMP/cdna_$t"
        mkdir -p "$sub" "$sub/sg" "$sub/tr"
        "$FICSHC" -O2 --gpu="amd:$t" --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$sub" "$TMP/p2b_vk_caps_sg64.fsc"
        extra="--require-watchdog"
        if [ "$t" != "gfx908" ]; then extra="$extra --require-mfma"; fi
        python3 "$ROOT/tools/verify_amd_hsaco.py" $extra "$sub/k_sg_rotate_dot.hsaco" >/dev/null

        "$FICSHC" -O2 --gpu="amd:$t" --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$sub/sg" "$ROOT/tests/gpu/p1b_sgemm_tiled.fsc"
        python3 "$ROOT/tools/verify_amd_hsaco.py" --require-watchdog "$sub/sg/sgemm_tiled_16x16.hsaco" >/dev/null

        "$FICSHC" -O2 --gpu="amd:$t" --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$sub/tr" "$ROOT/tests/gpu/p1b_strategy_b_trap.fsc"
        python3 "$ROOT/tools/verify_amd_hsaco.py" --require-watchdog "$sub/tr/"*.hsaco >/dev/null
    done
    echo "  ok: Cat 2 CDNA Wave64 (gfx908 + gfx90a/gfx942/gfx950 MFMA) verified offline"
fi

# 3. AMD RDNA3/4 WMMA + live RX 7800 XT differential vs Vulkan 1.4 & CPU
if gpu_tool llvm "Cat 3 WMMA code-object verification"; then
    for t in gfx1101 gfx1200; do
        sub="$TMP/wmma_$t"
        mkdir -p "$sub"
        "$FICSHC" -O2 --gpu="amd:$t" --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$sub" "$ROOT/tests/gpu/p2b_vk_caps.fsc"
        python3 "$ROOT/tools/verify_amd_hsaco.py" --require-watchdog --require-wmma "$sub/k_sg_rotate_dot.hsaco" >/dev/null
    done
fi

"$FICSHC" -O2 --gpu=amd:gfx1101,vulkan:1.4 --gpu-watchdog=1000000 "$ROOT/tests/gpu/p2b_vk_caps.fsc" -o "$TMP/p2b_live"
if gpu_has amd "Cat 3 live WMMA p2b_vk_caps on native AMD"; then
    FICSH_GPU_BACKEND=amd "$TMP/p2b_live" | grep -q "PASS p2b_vk_caps backend=amd"
fi
if gpu_has vulkan "Cat 3 live WMMA p2b_vk_caps on Vulkan 1.4"; then
    FICSH_GPU_BACKEND=vulkan "$TMP/p2b_live" | grep -q "PASS p2b_vk_caps backend=vulkan"
fi

mkdir -p "$TMP/wg_chk"
"$FICSHC" -O2 --gpu=amd:gfx1101 --gpu-watchdog=50000000 --gpu-emit-only --gpu-emit-dir="$TMP/wg_chk" "$ROOT/benchmarks/gpu/bench_wmma_gemm.fsc"
if gpu_tool llvm "Cat 3 bench_wmma_gemm code-object verification"; then
    python3 "$ROOT/tools/verify_amd_hsaco.py" --require-watchdog --require-wmma "$TMP/wg_chk/"*.hsaco >/dev/null
fi
"$FICSHC" -O2 --gpu=amd:gfx1101,vulkan:1.4 --gpu-watchdog=50000000 "$ROOT/benchmarks/gpu/bench_wmma_gemm.fsc" -o "$TMP/wg_live"
if gpu_has amd "Cat 3 live bench_wmma_gemm on native AMD"; then
    FICSH_GPU_BACKEND=amd "$TMP/wg_live" | grep -q "BENCH name=wmma_gemm backend=amd"
fi
if gpu_has vulkan "Cat 3 live bench_wmma_gemm on Vulkan 1.4"; then
    FICSH_GPU_BACKEND=vulkan "$TMP/wg_live" | grep -q "BENCH name=wmma_gemm backend=vulkan"
fi
echo "  ok: Cat 3 AMD RDNA3/4 WMMA code objects verified (and run against the CPU reference on the devices above)"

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
    # Check executable sections independently of the simulator and verifier.
    # ptxas 12.8 (sm_75) and 13.1 (sm_80+) use 0x23c for both tile shapes.
    # The previous 0x73c was illegal and bare 0x23c accumulated in F16.
    if [ "$sm" -ge 75 ]; then
        python3 -I - "$sm" "$sub/"*.cubin <<'PY'
import struct, sys
from pathlib import Path
sm, data = int(sys.argv[1]), Path(sys.argv[2]).read_bytes()
shoff, = struct.unpack_from("<Q", data, 40)
entsize, count = struct.unpack_from("<HH", data, 58)
forms = []
for i in range(count):
    flags, _, off, size = struct.unpack_from("<QQQQ", data, shoff + i * entsize + 8)
    if flags & 4:  # SHF_EXECINSTR
        for lo, hi in struct.iter_unpack("<QQ", data[off:off + size]):
            if (lo & 0xfff) in (0x23c, 0x73c):
                forms.append((lo & 0xfff, (hi >> 8) & 0xff))
expected = [(0x23c, 0x10)] * 4 if sm == 75 else [(0x23c, 0x18)] * 2
assert forms == expected, f"sm_{sm} wrong HMMA opcodes and modes: {forms}"
PY
    fi
done
echo "  ok: Cat 4 NVIDIA CUBIN HMMA + PTX mma.sync verified across sm_61..sm_120"

# 5. Live RX 7800 XT L4 quick benchmark sanity + 50/50 support matrix (0 L0/L1 targets)
if gpu_has amd "Cat 5 quick L4 benchmark (amd:gfx1101 and vulkan)" && gpu_has vulkan "Cat 5 quick L4 benchmark (amd:gfx1101 and vulkan)"; then
    python3 "$ROOT/benchmarks/run_gpu_benchmarks.py" --ficshc "$FICSHC" --quick
fi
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

gpu_summary
echo "PASS: all Phase 4 GPU checks passed"
