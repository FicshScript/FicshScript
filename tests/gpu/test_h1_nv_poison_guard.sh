#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# H1 (K7 Phase 2): Strategy B poison guards on NVIDIA. In a kernel with a workgroup barrier, a lane that fails a check
# records the trap, is poisoned and keeps running to the barriers; every later load, store, atomic, struct copy and
# @coop_mma it reaches must not run, and a guarded load or atomic reads 0 (the value SPIR-V gives). Before, SASS and
# PTX guarded only stores (and SASS missed a store lowered before the kernel's first check), so a poisoned lane loaded
# from and ran atomics on the out-of-bounds address: a fault on hardware, or a change to the memory next to the buffer.
#
#   1. tools/sim_nv_ptx.py --self-test (the PTX interpreter: @shared/local memory, atomics, warp collectives).
#   2. tests/gpu/h1_poison.fsc (12 kernels, tests/gpu/h1_poison_lib.py has the inputs and the exact memory) on
#      sm_61/70/75/80/86/89/90/120 (sim_nv_cubin.py: registers start poisoned, buffers at high addresses) and PTX
#      sm_70/89 (sim_nv_ptx.py) at -O0/-O2, and the cases that do not depend on the value of a poisoned load on AMD
#      gfx1101/gfx942 (sim_amd_hsaco.py): output memory and the guard words after it exact, trap record exact, every
#      global/@shared access predicated (SASS listing, PTX), --debug-gpu=verify and verify_nv_cubin.py clean.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

python3 -I "$ROOT/tools/sim_nv_ptx.py" --self-test >/dev/null
echo "  ok: sim_nv_ptx.py self-test (@shared/local memory, atomics, activemask/shfl/vote, faults outside the variables)"

python3 -I "$ROOT/tests/gpu/h1_poison_lib.py" "$FICSHC" "$WORK" --jobs "${GPU_SIM_JOBS:-$(nproc 2>/dev/null || echo 1)}"

gpu_summary
