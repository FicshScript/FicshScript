#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G6b: launches of a kernel the build skipped for the device's target (@kernel(subgroup_size = N) or
# @kernel(requires = [...]) that the target cannot satisfy). The bundle carries a skip record for each skipped
# (kernel, target) pair, and every backend prints the same line, once per kernel:
#   [ficsh-gpu] @gpu_launch rejected: kernel 'K' requires <what>, which <target> does not support, so the binary has
#   no code for it on this <device>; returning GPU_ERR_UNSUPPORTED
# Before (b2513a0), ROCr said "no AMD code object in this binary runs on GPU ..." (as if the build had no code for the
# GPU at all), and CUDA and Vulkan returned GPU_ERR_UNSUPPORTED without a word.
#
#   1. tests/gpu/g6b_skip_msg.fsc builds for vulkan:1.2, amd:gfx942/gfx1030/gfx1101, nvidia:sm_70/sm_89 and
#      nvidia-ptx:sm_80 with one warning per skip, and its bundle holds exactly the 7 skip records (target, subgroup
#      size, missing capability). Before: no records.
#   2. Mock ROCr (the library of test_r1_r4_r2_runtime.sh): gfx942 rejects sk_sg32 naming subgroup_size = 32, gfx1030
#      rejects sk_mma (twice, one line) naming coop_matrix; a GPU the build has no code for (gfx1200) still gets the
#      "no AMD code object" line.
#   3. Mock CUDA (same source): sm_70 rejects sk_sg64 and sk_mma naming nvidia:sm_70; sm_86 rejects sk_sg64 through
#      the PTX record (nvidia-ptx:sm_80) and runs sk_mma from the PTX.
#   4. Live ROCr gfx1101: every kernel runs and matches (the records do not disturb loading).
#   5. Live RADV, Vulkan 1.2 and 1.4 with validation: sk_mma is rejected with the line (vulkan:1.2), the others run and
#      match; validation clean.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

SRC="$ROOT/tests/gpu/g6b_skip_msg.fsc"
TGTS="vulkan:1.2,amd:gfx942,amd:gfx1030,amd:gfx1101,nvidia:sm_70,nvidia:sm_89,nvidia-ptx:sm_80"
MSG_PRE="\[ficsh-gpu\] @gpu_launch rejected: kernel"
MSG_END="; returning GPU_ERR_UNSUPPORTED$"

# 1. build + skip records
"$FICSHC" -O2 --gpu="$TGTS" "$SRC" -o "$TMP/app" 2> "$TMP/build.err" || fail "build: $(head -n 5 "$TMP/build.err")"
nw="$(grep -c "skipping kernel for this target" "$TMP/build.err" || true)"
[ "$nw" = 7 ] || fail "expected 7 skip warnings, got $nw: $(cat "$TMP/build.err")"
python3 -I - "$TMP/app" << 'PY'
import struct, sys
data = open(sys.argv[1], "rb").read()
pos = data.find(b"FICSHGPU")
assert pos >= 0, "no bundle"
_m, ver, k_cnt, _b, m_cnt, _t = struct.unpack_from("<8sIIIIQ", data, pos)
assert ver == 2, ver
kn = {}
for ki in range(k_cnt):
    _a, _x, _y, _z, no, nl = struct.unpack_from("<6I", data, pos + 32 + ki * 24)
    kn[ki] = data[pos + no:pos + no + nl].decode()
recs = []
for mi in range(m_cnt):
    off = pos + 32 + k_cnt * 24 + mi * 88
    kid, bk, sub, bi, tbe, qual = struct.unpack_from("<6I", data, off)
    if bk != 5:
        continue
    sg, = struct.unpack_from("<I", data, off + 52)
    lo, = struct.unpack_from("<Q", data, off + 56)
    hi, = struct.unpack_from("<Q", data, off + 80)
    assert bi == 0xFFFFFFFF, (kn[kid], bi)
    recs.append((kn[kid], tbe, sub, qual, sg, lo, hi))
recs.sort()
coop = {r[6] for r in recs if r[0] == "sk_mma"}
assert len(coop) == 1 and 0 not in coop and bin(next(iter(coop))).count("1") == 1, recs
c = next(iter(coop))
want = sorted([
    ("sk_mma", 1, 12, 0, 0, 0, c), ("sk_mma", 2, 1030, 0, 0, 0, c), ("sk_mma", 3, 70, 0, 0, 0, c),
    ("sk_sg32", 2, 942, 0, 32, 0, 0),
    ("sk_sg64", 3, 70, 0, 64, 0, 0), ("sk_sg64", 3, 89, 0, 64, 0, 0), ("sk_sg64", 4, 80, 0, 64, 0, 0),
])
assert recs == want, f"skip records:\n  got  {recs}\n  want {want}"
print(f"  ok: 7 skip warnings; the bundle holds the 7 skip records (target, subgroup size, coop_matrix bit {c:#x})")
PY

# extract <heredoc file> <out>: one of the mock libraries of test_r1_r4_r2_runtime.sh
extract() {
    awk -v f="\"\$TMP/$1\" << 'EOF'" 'index($0, f) { on = 1; next } on && $0 == "EOF" { exit } on { print }' \
        "$ROOT/tests/gpu/test_r1_r4_r2_runtime.sh" > "$2"
    [ -s "$2" ] || fail "could not extract $1 from test_r1_r4_r2_runtime.sh"
}
# run <tag> <env...>: runs the app, stdout in $TMP/<tag>.out, stderr in $TMP/<tag>.err
run() {
    local tag="$1"
    shift
    set +e
    env "$@" timeout 60 "$TMP/app" > "$TMP/$tag.out" 2> "$TMP/$tag.err"
    local rc=$?
    set -e
    [ "$rc" = 0 ] || fail "$tag: exit $rc: $(head -c 600 "$TMP/$tag.out" "$TMP/$tag.err")"
}
# expect <tag> <kernel> <rc> [<suffix>]: the app's line for the kernel (sk_mma: both lines)
expect() {
    local n
    n="$(grep -c "^rc $2 $3${4:-}$" "$TMP/$1.out" || true)"
    local want=1
    [ "$2" = sk_mma ] && want=2
    [ "$n" = "$want" ] || fail "$1: expected 'rc $2 $3${4:-}' x$want: $(cat "$TMP/$1.out" "$TMP/$1.err")"
}
# said <tag> <kernel> <what> <target> <device>: the line, exactly once
said() {
    local re="^$MSG_PRE '$2' requires $3, which $4 does not support, so the binary has no code for it on this $5$MSG_END"
    local n
    n="$(grep -c "$re" "$TMP/$1.err" || true)"
    [ "$n" = 1 ] || fail "$1: expected once: '$re'; stderr:
$(cat "$TMP/$1.err")"
}
# rejected <tag>: how many launches printed a rejection
rejected() { grep -c "@gpu_launch rejected" "$TMP/$1.err" || true; }

# 2. mock ROCr
extract mock_hsa.fsc "$TMP/mock_hsa.fsc"
mkdir -p "$TMP/mock_hsa"
"$FICSHC" -O2 --shared --soname libhsa-runtime64.so.1 "$TMP/mock_hsa.fsc" -o "$TMP/mock_hsa/libhsa-runtime64.so.1" \
    2> "$TMP/mh.err" || fail "mock ROCr build: $(head -n 3 "$TMP/mh.err")"
HSA="LD_LIBRARY_PATH=$TMP/mock_hsa FICSH_GPU_BACKEND=amd"
run h942 $HSA MOCK_HSA_ISAS="amdgcn-amd-amdhsa--gfx942:sramecc+:xnack-"
expect h942 sk_plain 0; expect h942 sk_sg32 -4; expect h942 sk_sg64 0; expect h942 sk_mma 0
said h942 sk_sg32 "@kernel(subgroup_size = 32)" "amd:gfx942" "AMD GPU (gfx942:sramecc+:xnack-)"
[ "$(rejected h942)" = 1 ] || fail "h942: $(cat "$TMP/h942.err")"
! grep -q "no AMD code object" "$TMP/h942.err" || fail "h942: still the no-code-object line: $(cat "$TMP/h942.err")"
run h1030 $HSA MOCK_HSA_ISAS="amdgcn-amd-amdhsa--gfx1030"
expect h1030 sk_plain 0; expect h1030 sk_sg32 0; expect h1030 sk_sg64 0; expect h1030 sk_mma -4
said h1030 sk_mma "capability coop_matrix" "amd:gfx1030" "AMD GPU (gfx1030)"
[ "$(rejected h1030)" = 1 ] || fail "h1030: $(cat "$TMP/h1030.err")"
run h1200 $HSA MOCK_HSA_ISAS="amdgcn-amd-amdhsa--gfx1200"
expect h1200 sk_plain -4
grep -q "^ficsh-gpu: no AMD code object in this binary runs on GPU gfx1200; the binary has AMD code for: " "$TMP/h1200.err" || fail "h1200: $(cat "$TMP/h1200.err")"
[ "$(rejected h1200)" = 0 ] || fail "h1200: $(cat "$TMP/h1200.err")"
echo "  ok: mock ROCr: gfx942 names subgroup_size = 32 for sk_sg32, gfx1030 names coop_matrix for sk_mma (once for two launches); gfx1200 (no code) keeps its line"

# 3. mock CUDA
extract mock_cuda_caps.fsc "$TMP/mock_cuda.fsc"
mkdir -p "$TMP/mock_cuda"
"$FICSHC" -O2 --shared --soname libcuda.so.1 "$TMP/mock_cuda.fsc" -o "$TMP/mock_cuda/libcuda.so.1" \
    2> "$TMP/mc.err" || fail "mock CUDA build: $(head -n 3 "$TMP/mc.err")"
CU="LD_LIBRARY_PATH=$TMP/mock_cuda FICSH_GPU_BACKEND=nvidia"
run c70 $CU MOCK_CU_MAJOR=7 MOCK_CU_MINOR=0
expect c70 sk_plain 0; expect c70 sk_sg32 0; expect c70 sk_sg64 -4; expect c70 sk_mma -4
said c70 sk_sg64 "@kernel(subgroup_size = 64)" "nvidia:sm_70" "NVIDIA GPU (sm_70)"
said c70 sk_mma "capability coop_matrix" "nvidia:sm_70" "NVIDIA GPU (sm_70)"
[ "$(rejected c70)" = 2 ] || fail "c70: $(cat "$TMP/c70.err")"
run c86 $CU MOCK_CU_MAJOR=8 MOCK_CU_MINOR=6
expect c86 sk_plain 0; expect c86 sk_sg32 0; expect c86 sk_sg64 -4; expect c86 sk_mma 0
said c86 sk_sg64 "@kernel(subgroup_size = 64)" "nvidia-ptx:sm_80" "NVIDIA GPU (sm_86)"
[ "$(rejected c86)" = 1 ] || fail "c86: $(cat "$TMP/c86.err")"
echo "  ok: mock CUDA: sm_70 names nvidia:sm_70 for sk_sg64 and sk_mma; sm_86 names the PTX record for sk_sg64"

# 4. live ROCr
if gpu_has amd "G6b live ROCr gfx1101"; then
    run amd FICSH_GPU_BACKEND=amd G6B_CHECK=1
    expect amd sk_plain 0 " ok"; expect amd sk_sg32 0 " ok"; expect amd sk_sg64 0 " ok"; expect amd sk_mma 0 " ok"
    [ "$(rejected amd)" = 0 ] || fail "amd: $(cat "$TMP/amd.err")"
    echo "  ok: live gfx1101 (ROCr): all 4 kernels run and match"
fi

# 5. live Vulkan
if gpu_has vulkan "G6b live RADV with validation" validate; then
    for v in 1.2 1.4; do
        tag="vk${v/./}"
        run "$tag" FICSH_GPU_BACKEND=vulkan FICSH_GPU_VK_VERSION=$v FICSH_GPU_VK_VALIDATE=1 G6B_CHECK=1
        expect "$tag" sk_plain 0 " ok"; expect "$tag" sk_sg32 0 " ok"; expect "$tag" sk_sg64 0 " ok"; expect "$tag" sk_mma -4
        said "$tag" sk_mma "capability coop_matrix" "vulkan:1.2" "Vulkan device (api=$v)"
        [ "$(rejected "$tag")" = 1 ] || fail "$tag: $(cat "$TMP/$tag.err")"
        gpu_vk_val_clean "g6b_skip_msg on Vulkan $v" "$TMP/$tag.out" "$TMP/$tag.err" || exit 1
    done
    echo "  ok: live Vulkan 1.2 and 1.4 (RADV): sk_mma names coop_matrix and vulkan:1.2, the others run and match; validation clean"
fi

gpu_summary
echo "PASS: test_g6b_skip_msg.sh (G6b)"
