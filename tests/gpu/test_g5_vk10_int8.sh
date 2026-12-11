#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G5 Part C: on Vulkan 1.0 the runtime enables shaderInt8 (VK_KHR_shader_float16_int8, queried through
# VK_KHR_get_physical_device_properties2) when the device offers it, so kernels with 8-bit integer values run there as
# on Vulkan 1.1+. Before, every such kernel was refused on Vulkan 1.0 ("requires capability i8", GPU_ERR_UNSUPPORTED).
#
#   1. g5_int8 (tests/gpu/g5_vk10_int8_lib.py: u8/i8 + - * / % << >> & | ^ ~, unary -, compares, i8 sign extension)
#      compiles for vulkan:1.0..1.4 at -O0/-O2; spirv-val passes every module and the Vulkan 1.0 module declares Int8.
#   2. Live on RADV and lavapipe with FICSH_GPU_VK_VERSION=1.0 (and 1.2), with the validation layer when it is
#      installed, -O0/-O2: FICSH_GPU_DEBUG names the outcome. "shaderInt8 enabled" -> exit 0, results exact, no
#      validation message (the layer writes to stdout, so both streams are checked); "no shaderInt8" (a device without
#      the extension or feature) -> the launch is refused with GPU_ERR_UNSUPPORTED and "requires capability i8".

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

python3 -I - "$ROOT/tests/gpu" "$WORK" << 'PY'
import sys
sys.path.insert(0, sys.argv[1])
import g5_vk10_int8_lib as L
open(f"{sys.argv[2]}/i8.fsc", "w").write(L.program())
open(f"{sys.argv[2]}/i8_live.fsc", "w").write(L.program(live=True))
PY

VKS="1.0 1.1 1.2 1.3 1.4"

# 1. compile + spirv-val
for o in O0 O2; do
    d="$WORK/vk$o"
    mkdir -p "$d"
    "$FICSHC" -$o -I "$ROOT" --gpu="$(for v in $VKS; do printf 'vulkan:%s,' "$v"; done | sed 's/,$//')" --gpu-emit-only \
        --gpu-emit-dir="$d" "$WORK/i8.fsc" 2> "$d/err.txt" || fail "Vulkan compile (-$o): $(head -n 3 "$d/err.txt")"
done
echo "  ok: g5_int8 compiles for Vulkan 1.0-1.4 (-O0/-O2)"
if gpu_tool spirv "spirv-val of the G5 int8 kernel"; then
    for o in O0 O2; do
        d="$WORK/vk$o"
        for v in $VKS; do
            spirv-val --target-env "vulkan$v" "$d/g5_int8.vk${v/./}.spv" > "$d/val.txt" 2>&1 ||
                fail "-$o vulkan:$v: spirv-val: $(head -n 3 "$d/val.txt")"
        done
        spirv-dis "$d/g5_int8.vk10.spv" > "$d/vk10.spvasm" 2>&1 || fail "-$o: spirv-dis: $(head -n 3 "$d/vk10.spvasm")"
        grep -q "OpCapability Int8" "$d/vk10.spvasm" || fail "-$o: the Vulkan 1.0 module does not declare Int8"
    done
    echo "  ok: spirv-val passes Vulkan 1.0-1.4 (-O0/-O2); the Vulkan 1.0 module declares Int8"
fi

# 2. live
vk_live() { # vk_live <backend> <validate 0|1>
    local be="$1" val="$2" o v out rc v10="exact on Vulkan 1.0 (shaderInt8 enabled) and 1.2"
    for o in O0 O2; do
        [ -x "$WORK/i8_$o" ] || "$FICSHC" -$o -I "$ROOT" --gpu=vulkan:1.0,vulkan:1.2 "$WORK/i8_live.fsc" -o "$WORK/i8_$o" ||
            fail "build i8_$o"
        for v in 1.0 1.2; do
            out="$WORK/${be}_${o}_$v"
            set +e
            FICSH_GPU_BACKEND=$be FICSH_GPU_VK_VERSION=$v FICSH_GPU_VK_VALIDATE=$val FICSH_GPU_DEBUG=1 timeout 60 \
                "$WORK/i8_$o" > "$out.out" 2> "$out.err"
            rc=$?
            set -e
            ! grep -aqiE "VUID-|validation error" "$out.out" "$out.err" ||
                fail "-$o $be Vulkan $v: validation messages: $(grep -ahiE -m 2 "VUID-|validation error" "$out.out" "$out.err" | head -c 400)"
            if [ "$v" = 1.0 ] && grep -q "Vulkan 1.0: no shaderInt8" "$out.err"; then
                [ "$rc" = 4 ] && grep -q "'g5_int8' requires capability i8 " "$out.err" ||
                    fail "-$o $be Vulkan 1.0 without shaderInt8: expected the launch refused (exit 4, 'requires capability i8'), got exit $rc: $(head -c 400 "$out.err")"
                v10="refused on Vulkan 1.0 (no shaderInt8: GPU_ERR_UNSUPPORTED, 'requires capability i8'), exact on 1.2"
                continue
            fi
            if [ "$v" = 1.0 ] && ! grep -q "Vulkan 1.0: shaderInt8 enabled via VK_KHR_shader_float16_int8" "$out.err"; then
                fail "-$o $be Vulkan 1.0: the runtime did not say whether it enabled shaderInt8 (exit $rc): $(head -c 400 "$out.err")"
            fi
            [ "$rc" = 0 ] || fail "-$o $be Vulkan $v: exited $rc: $(head -c 400 "$out.err")"
            python3 -I - "$ROOT/tests/gpu" "$out.out" "-$o $be Vulkan $v" << 'PY' || fail "-$o $be Vulkan $v: wrong results"
import sys
sys.path.insert(0, sys.argv[1])
import g5_vk10_int8_lib as L
try:
    L.check(open(sys.argv[2], "rb").read(), sys.argv[3])
except AssertionError as e:
    print(f"FAIL: {e}", file=sys.stderr)
    sys.exit(1)
PY
        done
    done
    local vtxt="without the validation layer"
    [ "$val" = 1 ] && vtxt="validation layer on, no messages"
    echo "  ok: live $be: g5_int8 $v10 (-O0/-O2; $vtxt)"
}
if gpu_has vulkan "G5 live Vulkan 1.0 int8 (hardware)"; then
    VAL=0
    gpu_has vulkan "G5 Vulkan validation layer" validate && VAL=1
    vk_live vulkan "$VAL"
fi
if gpu_has lavapipe "G5 live Vulkan 1.0 int8 (lavapipe)"; then
    VAL=0
    gpu_has lavapipe "G5 Vulkan validation layer (lavapipe)" validate && VAL=1
    vk_live lavapipe "$VAL"
fi

gpu_summary
echo "PASS: test_g5_vk10_int8.sh (G5 Part C)"
