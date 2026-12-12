#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
#
# Full offline Radeon gate. No GPU, driver or network access required. Provide a
# local copy of https://gpuopen.com/download/AMD_GPU_MR_ISA_XML_2026_08_06.zip
# (checked by SHA-256) as argument 2, AMD_ISA_XML_ZIP or in the ficshc cache.
# Usage: tests/test_rdna.sh [ficshc] [path/to/AMD_GPU_MR_ISA_XML_2026_08_06.zip]
# Set GPU_SIM_JOBS for parallel workers and RDNA_SEED to replay a differential.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/ficshc"
ARCHIVE="${2:-${AMD_ISA_XML_ZIP:-$CACHE/AMD_GPU_MR_ISA_XML_2026_08_06.zip}}"
JOBS="${GPU_SIM_JOBS:-4}"
if [ "$#" -gt 2 ] || [ ! -x "$FICSHC" ]; then
    echo "Usage: $0 [ficshc] [AMD_GPU_MR_ISA_XML_2026_08_06.zip]" >&2
    exit 2
fi
if [ ! -f "$ARCHIVE" ]; then
    echo "Missing AMD XML archive at $ARCHIVE. Supply a local copy via AMD_ISA_XML_ZIP." >&2
    echo "https://gpuopen.com/download/AMD_GPU_MR_ISA_XML_2026_08_06.zip" >&2
    exit 2
fi
python3 -IB "$ROOT/tools/gen_amd_isa.py" --check --verify-llvm-mc --all-rdna
python3 -IB "$ROOT/tests/gpu/rdna_code_objects.py" --ficshc "$FICSHC" --jobs "$JOBS" --isa-zip "$ARCHIVE"
python3 -IB "$ROOT/tests/gpu/test_rdna_waits.py" --ficshc "$FICSHC"
python3 -IB "$ROOT/tests/gpu/rdna_differential.py" --ficshc "$FICSHC" --seed "${RDNA_SEED:-0x7800}"
python3 -IB "$ROOT/tools/run_gpu_isa_sim.py" --ficshc "$FICSHC" --all-rdna --check-waits --jobs "$JOBS"
echo "PASS: full offline RDNA validation"
