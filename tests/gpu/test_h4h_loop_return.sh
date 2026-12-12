#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
src="$ROOT/tests/gpu/h4h_loop_return.fsc"
versions=(1.0 1.1 1.2 1.3 1.4)

if gpu_tool spirv "H4h loop exits"; then
    for v in "${versions[@]}"; do
        for opt in -O0 -O2; do
            d="$WORK/$v$opt"
            mkdir -p "$d"
            "$FICSHC" "$opt" -I "$ROOT" --gpu="vulkan:$v" --gpu-emit-only --gpu-emit-dir="$d" "$src"
            for kernel in retire leave_or_break nested_return; do
                spirv-val --target-env "vulkan$v" "$d/$kernel.spv"
            done
        done
    done
    echo "  ok: spirv-val accepted 30 loop return modules"
fi

for be in vulkan lavapipe; do
    gpu_has "$be" "H4h loop returns on $be" || continue
    val=0
    gpu_has "$be" "H4h validation on $be" validate && val=1
    if [[ ! -x "$WORK/run" ]]; then
        "$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:1.0,vulkan:1.1,vulkan:1.2,vulkan:1.3,vulkan:1.4 "$src" -o "$WORK/run"
    fi
    for v in "${versions[@]}"; do
        rc=0
        FICSH_GPU_BACKEND=$be FICSH_GPU_VK_VERSION=$v FICSH_GPU_VK_VALIDATE=$val \
            timeout 30 "$WORK/run" > "$WORK/log" 2>&1 || rc=$?
        gpu_vk_val_clean "H4h $be $v" "$WORK/log"
        if [[ $rc != 0 ]] || ! grep -qx 'PASS h4h' "$WORK/log"; then
            echo "FAIL: H4h $be Vulkan $v exited $rc" >&2
            cat "$WORK/log" >&2
            exit 1
        fi
    done
    echo "  ok: $be Vulkan 1.0-1.4, all lane results (validation=$val)"
done
gpu_summary
