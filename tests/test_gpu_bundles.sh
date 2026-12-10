#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Builds the portable AMD and NVIDIA hardware CI bundles (offline: compile, emit and verify every
# artifact), then runs each bundle's runner. A runner exits 77 when the machine has no such GPU.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
. "$ROOT/tests/gpu/gpu_env.sh"

if gpu_tool llvm "AMD bundle (verify_amd_hsaco.py)"; then
    "$ROOT/tests/build_amd_suite.sh" "$TMP/amd_ci" "$FICSHC" >/dev/null
    echo "  ok: AMD CI bundle built and every .hsaco verified"
    if gpu_has amd "AMD bundle runner on hardware"; then
        "$TMP/amd_ci/run_amd_ci.sh" >/dev/null
        echo "  ok: AMD CI bundle ran on this GPU"
    fi
fi
"$ROOT/tests/build_nvidia_suite.sh" "$TMP/nvidia_ci" "$FICSHC" >/dev/null
echo "  ok: NVIDIA CI bundle built and every .cubin/.ptx verified"
if gpu_has nvidia "NVIDIA bundle runner on hardware"; then
    "$TMP/nvidia_ci/run_nvidia_ci.sh" >/dev/null
    echo "  ok: NVIDIA CI bundle ran on this GPU"
fi
gpu_summary
