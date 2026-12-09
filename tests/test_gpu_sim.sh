#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
#
# Standalone Functional ISA Simulator regression suite for FicshScript GPUs:
# runs self-tests for both clean-room ISA simulators (AMD HSACO + NVIDIA CUBIN)
# and executes compiled kernels across all 20 supported target architectures.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"

if [ ! -x "$FICSHC" ]; then
    echo "FAIL: ficshc binary not found at $FICSHC"
    exit 1
fi

echo "=== [GPU-SIM] Self-tests ==="
python3 "$ROOT/tools/sim_amd_hsaco.py" --self-test
python3 "$ROOT/tools/sim_nv_cubin.py" --self-test

echo "=== [GPU-SIM] Full 20-target x 6-suite numerical & safety ISA sweep ==="
python3 "$ROOT/tools/run_gpu_isa_sim.py" --ficshc "$FICSHC"

echo "PASS: test_gpu_sim.sh (sim self-tests + 120 target x suite simulation runs OK)"
