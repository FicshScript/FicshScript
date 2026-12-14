#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

set -euo pipefail

# All three Ubuntu 26.04 jobs run the GPU suite. LLVM 21 encodes unused RDNA
# VOP3 src2 differently, and the hazard and memory-model tests use 23.1.x.
curl -fsSL https://apt.llvm.org/llvm-snapshot.gpg.key -o "$RUNNER_TEMP/llvm.asc"
sudo install -m 644 "$RUNNER_TEMP/llvm.asc" /etc/apt/keyrings/llvm.asc
echo 'deb [signed-by=/etc/apt/keyrings/llvm.asc,6084F3CF814B57C1CF12EFD515CF4D18AF4F7421] https://apt.llvm.org/resolute/ llvm-toolchain-resolute-23 main' | sudo tee /etc/apt/sources.list.d/llvm.list
sudo apt-get update
sudo apt-get install -y --no-install-recommends llvm-23 lld-23 spirv-tools
echo /usr/lib/llvm-23/bin >> "$GITHUB_PATH"
