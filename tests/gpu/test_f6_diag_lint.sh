#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# F6 Part 1: verify no new GPU diagnostic literals carry internal phase/milestone/IR names.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

python3 -I "$ROOT/tests/tools/lint_gpu_diag_text.py" "$ROOT"
echo "  ok: GPU diagnostic style lint passed (0 unallowlisted findings)"
gpu_summary
