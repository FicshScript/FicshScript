#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G6b: Vulkan group operations on 8-, 16- or 64-bit integers (@subgroup_add of a u64, a u64 shuffle, ...) are valid
# only with shaderSubgroupExtendedTypes (VUID-RuntimeSpirv-None-06275): core in Vulkan 1.2, the extension
# VK_KHR_shader_subgroup_extended_types on 1.1. The compiler now marks such kernels' Vulkan modules with the
# subgroup_extended_types capability, and the runtime enables the 1.1 extension when the device has it and refuses
# those kernels (GPU_ERR_UNSUPPORTED and the missing-capability line) when it does not.
# Before (b2513a0): no module carried the capability and the 1.1 device was created without the feature, so the
# validation layer reported VUID-RuntimeSpirv-None-06275 for each such pipeline (e.g. p1b_scan_hist: 16), and a
# device without the feature ran them anyway. No test ran 64-bit subgroup operations on 1.1 with validation:
# test_gpu_phase1b.sh validates only at the device's highest version and K2 only on 1.2-1.4.
#
#   1. tests/gpu/g6b_sgext.fsc for vulkan:1.1 and vulkan:1.2: the metas of sx_u64 and sx_shuf64 carry the
#      subgroup_extended_types bit (cap_lo bit 56) for both versions, sx_u32's do not. Before: no meta did.
#   2. Live RADV Vulkan 1.1 and 1.2 with validation: all 3 kernels run and match the host; validation clean.
#   3. Live RADV with the feature hidden (FICSH_TEST_VK_HIDE=sgext), 1.1 and 1.2, validation on: sx_u32 runs, sx_u64
#      and sx_shuf64 return GPU_ERR_UNSUPPORTED (-4) with "requires capability subgroup_extended_types not supported
#      by this Vulkan device (api=1.N)"; validation clean.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

SRC="$ROOT/tests/gpu/g6b_sgext.fsc"

# 1. the capability in the bundle
"$FICSHC" -O2 --gpu=vulkan:1.1,vulkan:1.2 "$SRC" -o "$TMP/app" 2> "$TMP/build.err" || fail "build: $(head -n 5 "$TMP/build.err")"
python3 -I - "$TMP/app" << 'PY'
import struct, sys
data = open(sys.argv[1], "rb").read()
pos = data.find(b"FICSHGPU")
assert pos >= 0, "no bundle"
_m, ver, k_cnt, _b, m_cnt, _t = struct.unpack_from("<8sIIIIQ", data, pos)
kn = {}
for ki in range(k_cnt):
    _a, _x, _y, _z, no, nl = struct.unpack_from("<6I", data, pos + 32 + ki * 24)
    kn[ki] = data[pos + no:pos + no + nl].decode()
EXT = 1 << 56
got = {}
for mi in range(m_cnt):
    off = pos + 32 + k_cnt * 24 + mi * 88
    kid, bk, sub = struct.unpack_from("<3I", data, off)
    if bk != 1:
        continue
    lo, = struct.unpack_from("<Q", data, off + 56)
    got[(kn[kid], sub)] = bool(lo & EXT)
want = {(k, v): k != "sx_u32" for k in ("sx_u32", "sx_u64", "sx_shuf64") for v in (11, 12)}
assert got == want, f"subgroup_extended_types in the Vulkan metas:\n  got  {sorted(got.items())}\n  want {sorted(want.items())}"
print("  ok: the Vulkan 1.1/1.2 metas of sx_u64 and sx_shuf64 carry subgroup_extended_types, sx_u32's do not")
PY

# run <tag> <env...>
run() {
    local tag="$1"
    shift
    set +e
    env "$@" timeout 60 "$TMP/app" > "$TMP/$tag.out" 2> "$TMP/$tag.err"
    local rc=$?
    set -e
    [ "$rc" = 0 ] || fail "$tag: exit $rc: $(head -c 600 "$TMP/$tag.out" "$TMP/$tag.err")"
    gpu_vk_val_clean "g6b_sgext $tag" "$TMP/$tag.out" "$TMP/$tag.err" || exit 1
}
# expect <tag> <kernel> <line rest>
expect() {
    grep -q "^rc $2 $3$" "$TMP/$1.out" || fail "$1: expected 'rc $2 $3': $(cat "$TMP/$1.out" "$TMP/$1.err")"
}

if gpu_has vulkan "G6b live RADV with validation" validate; then
    # 2. the feature enabled
    for v in 1.1 1.2; do
        tag="vk${v/./}"
        run "$tag" FICSH_GPU_BACKEND=vulkan FICSH_GPU_VK_VERSION=$v FICSH_GPU_VK_VALIDATE=1
        expect "$tag" sx_u32 "0 ok"; expect "$tag" sx_u64 "0 ok"; expect "$tag" sx_shuf64 "0 ok"
        ! grep -q "@gpu_launch rejected" "$TMP/$tag.err" || fail "$tag: $(cat "$TMP/$tag.err")"
    done
    echo "  ok: live Vulkan 1.1 and 1.2 (RADV): the 3 kernels match the host; validation clean"

    # 3. the feature hidden
    gpu_vk_hide_layer "$TMP/layer" || exit 1
    for v in 1.1 1.2; do
        tag="hide${v/./}"
        run "$tag" $GPU_VK_HIDE_ENV FICSH_TEST_VK_HIDE=sgext FICSH_GPU_BACKEND=vulkan FICSH_GPU_VK_VERSION=$v FICSH_GPU_VK_VALIDATE=1
        expect "$tag" sx_u32 "0 ok"; expect "$tag" sx_u64 "-4"; expect "$tag" sx_shuf64 "-4"
        for k in sx_u64 sx_shuf64; do
            grep -q "^\[ficsh-gpu\] @gpu_launch rejected: kernel '$k' requires capability subgroup_extended_types not supported by this Vulkan device (api=$v); returning GPU_ERR_UNSUPPORTED$" \
                "$TMP/$tag.err" || fail "$tag: no missing-capability line for $k: $(cat "$TMP/$tag.err")"
        done
    done
    echo "  ok: live RADV with shaderSubgroupExtendedTypes hidden (1.1, 1.2): sx_u64 and sx_shuf64 refused with the line, sx_u32 runs; validation clean"
fi

gpu_summary
echo "PASS: test_g6b_vk_sgext.sh (G6b)"
