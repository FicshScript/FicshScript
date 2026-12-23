#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# gpu_batch_unordered_begin / gpu_batch_unordered_end: launches in the group have no barrier between them, one barrier
# follows the group, and the group stays ordered with the launches around it.
#
#   1. Offline: the program builds for Vulkan 1.0-1.4 at -O0 and -O2.
#   2. Live RADV and lavapipe on Vulkan 1.0, 1.2, 1.3 and 1.4 with the validation layer: exact results, the expected
#      number of barriers where launches are batched (1.2+), no validation message.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

for o in O0 O2; do
    for v in 1.0 1.1 1.2 1.3 1.4; do
        "$FICSHC" "-$o" -I "$ROOT" --gpu="vulkan:$v" "$ROOT/tests/gpu/k19_batch_unordered.fsc" -o "$WORK/k19_${o}_$v" \
            2> "$WORK/err.txt" || fail "-$o vulkan:$v did not build: $(head -n 3 "$WORK/err.txt")"
    done
done
echo "  ok: builds for Vulkan 1.0-1.4 (-O0/-O2)"

vk_live() { # vk_live <backend>
    local be="$1" o v out rc none notes=""
    for o in O0 O2; do
        for v in 1.0 1.2 1.3 1.4; do
            out="$WORK/${be}_${o}_$v"
            rc=0
            FICSH_GPU_BACKEND=$be FICSH_GPU_VK_VALIDATE=1 timeout 60 "$WORK/k19_${o}_$v" > "$out.out" 2> "$out.err" || rc=$?
            if [ "$rc" = 77 ]; then notes="$notes (Vulkan $v: no device)"; continue; fi
            gpu_vk_val_clean "-$o $be Vulkan $v" "$out.out" "$out.err" || exit 1
            [ "$rc" = 0 ] || fail "-$o $be Vulkan $v: exited $rc: $(head -c 600 "$out.out") $(head -c 600 "$out.err")"
            none="$(grep -cx 'launches are not batched' "$out.out" || true)"
            if [ "$v" = 1.0 ]; then
                [ "$none" = 1 ] || fail "-$o $be Vulkan $v: descriptor launches were batched"
            else
                [ "$none" = 0 ] || fail "-$o $be Vulkan $v: launches were not batched"
            fi
        done
    done
    echo "  ok: live $be: results exact on Vulkan 1.0, 1.2, 1.3, 1.4; barrier counts as expected on 1.2+$notes (-O0/-O2; validation layer on, no message)"
}
if gpu_has vulkan "K19 live unordered batch groups (hardware Vulkan)" validate; then
    vk_live vulkan
fi
if gpu_has lavapipe "K19 live unordered batch groups (lavapipe)" validate; then
    vk_live lavapipe
fi

gpu_summary
echo "PASS: test_k19_batch_unordered.sh"
