#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Sourced by the GPU test scripts after ROOT and FICSHC are set (`. "$ROOT/tests/gpu/gpu_env.sh"`).
# Detects the GPUs, drivers and offline tools once (tests/gpu/gpu_env.py) and gives each script
# gpu_has / gpu_tool, which either allow a step or print "  skip: <what> (<why>)" and return 1.
#
#   FICSH_GPU_LIVE=0            never run a live (device) step, even when a GPU is present
#   FICSH_GPU_REQUIRE=a,b,...   turn a skip into a failure; entries: tools amd nvidia vulkan lavapipe validation
#                               (a CI job that installed lavapipe sets lavapipe so a broken install cannot pass silently)

GPU_SKIPPED=0
# tests/run_gpu_tests.sh detects once and passes the answer down in FICSH_GPU_ENV_EVAL (saves ~0.25 s per script)
if [ -z "${FICSH_GPU_ENV_EVAL:-}" ]; then
    FICSH_GPU_ENV_EVAL="$(python3 "$ROOT/tests/gpu/gpu_env.py" --ficshc "$FICSHC" --shell)"
fi
eval "$FICSH_GPU_ENV_EVAL"

gpu_required() {
    case ",${FICSH_GPU_REQUIRE:-}," in *",$1,"*) return 0 ;; esac
    return 1
}

gpu_why() { # gpu_why <key>: the detector's note for a key, if any
    local v="GPU_WHY_$(printf '%s' "$1" | tr '[:lower:]' '[:upper:]')"
    printf '%s' "${!v:-}"
}

gpu_default_why() {
    case "$1" in
        amd) printf 'needs /dev/kfd, libhsa-runtime64.so.1 (ROCr) and a gfx1101 GPU' ;;
        nvidia) printf 'needs an NVIDIA GPU and libcuda.so.1' ;;
        vulkan) printf 'needs libvulkan.so.1 and a hardware Vulkan device' ;;
        lavapipe) printf 'needs libvulkan.so.1 and the lavapipe CPU driver (Mesa libvulkan_lvp)' ;;
    esac
}

gpu_skip() { # gpu_skip <required-key> <what> <why>
    if gpu_required "$1"; then
        echo "FAIL: $2 needs $1 but: $3 (FICSH_GPU_REQUIRE=${FICSH_GPU_REQUIRE})" >&2
        exit 1
    fi
    echo "  skip: $2 -- $3"
    GPU_SKIPPED=$((GPU_SKIPPED + 1))
    return 1
}

# gpu_has <amd|nvidia|vulkan|lavapipe> <what> [validate]: 0 when a live step may run.
gpu_has() {
    local be="$1" what="$2" val="${3:-}"
    if [ "${FICSH_GPU_LIVE:-1}" = "0" ] && ! gpu_required "$be"; then
        echo "  skip: $what -- live steps disabled (FICSH_GPU_LIVE=0)"; GPU_SKIPPED=$((GPU_SKIPPED + 1)); return 1
    fi
    local v="GPU_HAVE_$(printf '%s' "$be" | tr '[:lower:]' '[:upper:]')"
    if [ "$be" = amd ] && [ "${GPU_HAVE_AMD:-0}" != "1" ] && [ "${GPU_HAVE_EXPECT_AMD:-0}" = "1" ]; then
        # a supported GPU and ROCr are both there, so a failing gpu_init is a runtime bug, not a missing device
        echo "FAIL: $what: a supported AMD GPU and ROCr are installed but gpu_init(amd) failed" >&2
        exit 1
    fi
    if [ "${!v:-0}" != "1" ]; then
        gpu_skip "$be" "$what" "no usable $be device: $(gpu_default_why "$be")${GPU_WHY_GPU:+; $GPU_WHY_GPU}$(gpu_why "$be" | sed 's/^./; &/')"; return 1
    fi
    if [ -n "$val" ] && [ "${GPU_HAVE_VK_VALIDATE:-0}" != "1" ]; then
        gpu_skip validation "$what" "Vulkan validation layer VK_LAYER_KHRONOS_validation not usable"; return 1
    fi
    return 0
}

# gpu_tool <spirv|llvm|readelf> <what>: 0 when the offline tool is usable.
gpu_tool() {
    local v="GPU_TOOL_$(printf '%s' "$1" | tr '[:lower:]' '[:upper:]')"
    if [ "${!v:-0}" != "1" ]; then
        gpu_skip tools "$2" "$(gpu_why "$1")"; return 1
    fi
    return 0
}

# Messages of the Khronos validation layer (FICSH_GPU_VK_VALIDATE=1). The runtime installs no debug messenger,
# so the layer prints them with its default log callback, to stdout; a layer configured otherwise
# (vk_layer_settings.txt, VK_LAYER_* variables) may print them to stderr. Each message starts with
# "Validation Error:", "Validation Warning:", "Validation Performance Warning:" or "Validation Information:"
# and names its ID (VUID-..., UNASSIGNED-..., SYNC-HAZARD-..., WARNING-...) and "MessageID = 0x...";
# the layer's own failures print "Validation Layer Error:" or "Validation Cache ... Error".
GPU_VK_VAL_RE='validation (error|warning|performance warning|information|layer error|cache)|VUID-|UNASSIGNED-|SYNC-HAZARD-|MessageID = 0x'

# gpu_vk_val_clean <what> <file>...: 0 when no file (a live run's stdout and stderr: pass both) holds a
# validation layer message; otherwise prints "FAIL: <what>: ..." and the first matching lines to stderr
# and returns 1 (callers: `gpu_vk_val_clean "$what" "$out" "$err" || exit 1`).
gpu_vk_val_clean() {
    local what="$1" f
    shift
    if [ $# -eq 0 ]; then echo "FAIL: $what: gpu_vk_val_clean needs the run's output files" >&2; return 1; fi
    for f in "$@"; do
        [ -f "$f" ] || { echo "FAIL: $what: gpu_vk_val_clean: no output file '$f'" >&2; return 1; }
    done
    if grep -aqiE "$GPU_VK_VAL_RE" "$@"; then
        echo "FAIL: $what: Vulkan validation layer messages:" >&2
        grep -aiE -H -m 4 "$GPU_VK_VAL_RE" "$@" | head -n 8 | cut -c 1-400 >&2
        return 1
    fi
    return 0
}

gpu_summary() { # print at the end of a script
    if [ "$GPU_SKIPPED" -gt 0 ]; then echo "  note: $GPU_SKIPPED step(s) skipped (see 'skip:' lines above)"; fi
}
