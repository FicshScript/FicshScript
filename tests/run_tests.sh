#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Unified entrypoint for the FicshScript Red-Team Test Suite.
# Examples:
#   ./tests/run_tests.sh --tier=smoke
#   ./tests/run_tests.sh --tier=pr
#   ./tests/run_tests.sh --tier=nightly
#   ./tests/run_tests.sh --tier=soak --hours=4
#   ./tests/run_tests.sh --pillar=opt,mem_redteam --only-declarative

set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
exec python3 "$ROOT/tests/runner.py" "$@"
