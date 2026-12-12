#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
#
# Standalone Functional ISA Simulator regression suite for FicshScript GPUs:
# runs self-tests for the clean-room ISA simulators (AMD HSACO, NVIDIA CUBIN, NVIDIA PTX)
# and executes compiled kernels across representative AMD and NVIDIA architectures.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"

if [ ! -x "$FICSHC" ]; then
    echo "FAIL: ficshc binary not found at $FICSHC"
    exit 1
fi

. "$ROOT/tests/gpu/gpu_env.sh"

# The AMD simulator disassembles code objects with llvm-objdump (LLVM 20+ for gfx950); NVIDIA needs nothing but Python.
SIM_ARGS=()
if gpu_tool llvm "AMD ISA simulator (sim_amd_hsaco.py)"; then
    SIM_AMD=1
else
    SIM_AMD=0
    SIM_ARGS+=(--nvidia-only)
fi

echo "=== [GPU-SIM] Self-tests ==="
if [ "$SIM_AMD" = 1 ]; then
    python3 "$ROOT/tools/sim_amd_hsaco.py" --self-test
    python3 -I "$ROOT/tests/gpu/test_rdna_waits.py" --ficshc "$FICSHC"
    python3 -I "$ROOT/tests/gpu/rdna_differential.py" --ficshc "$FICSHC" --target gfx1101
fi
python3 "$ROOT/tools/sim_nv_cubin.py" --self-test
python3 "$ROOT/tools/sim_nv_ptx.py" --self-test
python3 -I "$ROOT/tests/gpu/nv10_umulhi.py" "$FICSHC"
python3 -I "$ROOT/tests/gpu/nv11_atomic_types.py" "$FICSHC"

echo "=== [GPU-SIM] Representative numerical & safety ISA sweep ==="
python3 "$ROOT/tools/run_gpu_isa_sim.py" --ficshc "$FICSHC" --jobs "${GPU_SIM_JOBS:-$(nproc 2>/dev/null || echo 1)}" "${SIM_ARGS[@]}"
gpu_summary

echo "PASS: test_gpu_sim.sh (ISA simulator self-tests and target x suite simulation runs OK)"
