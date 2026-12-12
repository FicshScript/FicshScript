#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# K5 + NV-P2 regression test: 64-bit @subgroup_ballot (u64), gpu_ballot_* helpers,
# gpu_vk_pick_sg_size + Vulkan bundle flag bit 3 (<=64 lanes), PTX subgroup masks,
# CDNA 64-lane ballot simulation, and live Vulkan/lavapipe/AMD execution.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

SRC="$ROOT/tests/gpu/k5_ballot64.fsc"

# 1. Negative type check: @subgroup_ballot(true) returns u64, must not assign to u32
if "$FICSHC" --check --gpu=vulkan:1.4 "$ROOT/tests/gpu/cases/k5_ballot_type.fsc" 2>"$WORK/type_err.txt"; then
    echo "FAIL: @subgroup_ballot unexpectedly assigned implicitly to u32" >&2
    exit 1
fi
grep -q "type mismatch" "$WORK/type_err.txt"
echo "  ok: @subgroup_ballot returns u64 (rejected implicit narrowing to u32)"

# 2. Offline SPIR-V across vulkan:1.1..1.4 + spirv-val
if gpu_tool spirv "spirv-val on k5_ballot_kernel (vk1.1..1.4)"; then
    HAS_SPIRV=1
else
    HAS_SPIRV=0
fi
for vk in 1.1 1.2 1.3 1.4; do
    d="$WORK/spv_${vk}"
    mkdir -p "$d"
    "$FICSHC" -O2 "--gpu=vulkan:${vk}" --gpu-emit-only "--gpu-emit-dir=$d" "$SRC"
    spv="$d/k5_ballot_kernel.spv"
    test -f "$spv"
    if [ "$HAS_SPIRV" = "1" ]; then
        spirv-val --target-env "vulkan${vk}" "$spv" >/dev/null
    fi
done
echo "  ok: SPIR-V u64 ballot emitted for vulkan:1.1..1.4"

# 3. Offline PTX: surviving lanes after early return, u64 ballot and dynamic sync operands
cat > "$WORK/ptx_sg.fsc" << 'EOF'
import std.gpu
@kernel(workgroup = [32, 1, 1])
fn ptx_sg_k(out: []global u64, inp: []const global u32, n: u32) {
    let i = @global_id_x()
    if i >= n { return }
    let v = inp[i]
    let e = @subgroup_elect()
    let b = @subgroup_ballot((v & 1u32) != 0u32)
    let a = @subgroup_any(v > 10u32)
    let al = @subgroup_all(v > 0u32)
    let s = @subgroup_shuffle(v, (i + 1u32) & 31u32)
    let r = @subgroup_add(v)
    let sc = @subgroup_inclusive_add(v)
    if (v & 3u32) == 0u32 { @barrier_subgroup() }
    var ef: u64 = 0u64
    if e && a && al { ef = 1u64 }
    out[i] = b ^ ((s + r + sc) as u64) ^ ef
}
fn main() -> i64 { return 0 }
EOF
for sm in sm_80 sm_89; do
    mkdir -p "$WORK/ptx_$sm"
    "$FICSHC" -O2 "--gpu=nvidia-ptx:$sm" --gpu-emit-only "--gpu-emit-dir=$WORK/ptx_$sm" "$WORK/ptx_sg.fsc"
    ptx="$(echo "$WORK/ptx_$sm"/*.ptx | awk '{print $1}')"
    test -f "$ptx"
    python3 -I - "$ptx" <<'PYTEST'
import re, sys
from pathlib import Path

lines = [line.strip() for line in Path(sys.argv[1]).read_text().splitlines()]
# Only the entry split can name the entire warp for these seven collectives.
# The separate H5 barrier rendezvous names all non-exited lanes. Reduction
# and scan may compare their computed masks to all ones for the fast path.
entry = "match.any.sync.b32 %sg0, %ts4, 0xffffffff;"
barrier = "match.any.sync.b32 %ts4, 0, 0xffffffff;"
full = "setp.eq.u32 %tp0, %ts4, 0xffffffff;"
assert [s for s in lines if "0xffffffff" in s.lower()] == [entry, full, full, barrier]
assert lines[lines.index(entry) - 1] == "selp.u32 %ts4, 1, 0, %tp0;"
assert lines[lines.index(barrier) + 1] == "bar.warp.sync %ts4;"
assert not any("activemask." in s for s in lines)

active = "match.any.sync.b32 %ts4, 0, %sg0;"
uses = []
for s in lines:
    if s == active:
        uses.append([])
    elif s.startswith(("vote.sync.", "shfl.sync.")):
        assert uses and s.endswith(", %ts4;"), s
        uses[-1].append(s.split()[0])
    elif s.startswith("bar.warp.sync"):
        assert s == "bar.warp.sync %ts4;", s
assert uses == [
    ["vote.sync.ballot.b32"], ["vote.sync.ballot.b32"],
    ["vote.sync.any.pred"], ["vote.sync.all.pred"], ["shfl.sync.idx.b32"],
    ["shfl.sync.idx.b32"] + ["shfl.sync.bfly.b32"] * 5,
    ["shfl.sync.idx.b32"] + ["shfl.sync.up.b32"] * 5,
], uses
assert any(re.fullmatch(r"cvt\.u64\.u32 %rd\d+, %ts1;", s) for s in lines)
PYTEST
    python3 "$ROOT/tools/verify_nv_cubin.py" --ptx --expect-sm "${sm#sm_}" "$ptx" >/dev/null
done
echo "  ok: PTX branch masks, sync operands and u64 ballot verified across sm_80/sm_89"

# 4. Bundle flag bit 3 (8) set for @subgroup_ballot kernel and clear for non-ballot kernel
cat > "$WORK/bundle_flags.fsc" << 'EOF'
import std.gpu
@kernel(workgroup = [64, 1, 1])
fn with_ballot(out: []global u64, n: u32) {
    let i = @global_id_x()
    if i < n { out[i] = @subgroup_ballot((i & 1u32) == 0u32) }
}
@kernel(workgroup = [64, 1, 1])
fn no_ballot(out: []global u64, n: u32) {
    let i = @global_id_x()
    if i < n { out[i] = i as u64 }
}
fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 0 }
    var q = gpu_queue(&dev)
    var dbuf = gpu_alloc[u64](&dev, 64)
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    let _r0 = @gpu_launch(&q, cfg, with_ballot, gpu_slice[u64](&dbuf), 64u32)
    let _r1 = @gpu_launch(&q, cfg, no_ballot, gpu_slice[u64](&dbuf), 64u32)
    gpu_free[u64](&dev, &dbuf)
    gpu_shutdown(&dev)
    return 0
}
EOF
"$FICSHC" -O2 --gpu=vulkan:1.4 "$WORK/bundle_flags.fsc" -o "$WORK/bundle_flags_bin"
python3 -I - "$WORK/bundle_flags_bin" << 'PY'
import struct, sys
data = open(sys.argv[1], "rb").read()
pos = data.find(b"FICSHGPU")
assert pos >= 0, "FICSHGPU bundle not found in host ELF"
_magic, _ver, k_cnt, _blob_cnt, m_cnt, _tot = struct.unpack_from("<8sIIIIQ", data, pos)
assert k_cnt == 2 and m_cnt >= 2, f"unexpected counts k={k_cnt} m={m_cnt}"
knames = {}
for ki in range(k_cnt):
    _ab, _wx, _wy, _wz, nm_off, nm_len = struct.unpack_from("<6I", data, pos + 32 + ki * 24)
    knames[ki] = data[pos + nm_off : pos + nm_off + nm_len].decode("ascii")
flags_by_k = {}
mbase = pos + 32 + k_cnt * 24
for mi in range(m_cnt):
    kid, backend, _ver, _bi, _pcsz, fl = struct.unpack_from("<6I", data, mbase + mi * 88)
    if backend == 1: # Vulkan
        flags_by_k[knames[kid]] = fl
assert (flags_by_k["with_ballot"] & 8) != 0, f"with_ballot missing flag bit 3: {flags_by_k}"
assert (flags_by_k["no_ballot"] & 8) == 0, f"no_ballot unexpectedly set flag bit 3: {flags_by_k}"
print("  ok: Vulkan bundle flag bit 3 (8) set iff kernel uses @subgroup_ballot")
PY

# 5. Host unit test + live RADV / lavapipe / native AMD gfx1101 runs of k5_ballot64.fsc
"$FICSHC" -O2 --gpu=amd:gfx1101,vulkan:1.4 "$SRC" -o "$WORK/k5_ballot64_bin"
# Run host helper checks unconditionally (exits early with rc=0 if gpu_init fails under FICSH_GPU_LIVE=0 or no GPU)
"$WORK/k5_ballot64_bin"

run_live() {
    local name="$1"; local backend="$2"
    FICSH_GPU_BACKEND="$backend" "$WORK/k5_ballot64_bin"
    echo "  ok: live k5_ballot64 passed on $name ($backend)"
}
if gpu_has amd "live k5_ballot64 (native AMD)"; then run_live "native AMD" amd; fi
if gpu_has vulkan "live k5_ballot64 (Vulkan hardware)"; then run_live "Vulkan hardware" vulkan; fi
if gpu_has lavapipe "live k5_ballot64 (lavapipe)"; then run_live "lavapipe" lavapipe; fi

# 6. CDNA wave64 simulator verification (lanes 32..63 must appear in upper 32 bits of u64 ballot)
python3 -I - "$ROOT/tools" "$FICSHC" "$WORK" << 'PY'
import sys, os
tools, ficshc, work = sys.argv[1:4]
sys.path.insert(0, tools)
import run_gpu_isa_sim as R
for tgt in ("gfx908", "gfx942"):
    R.test_subgroup_votes(ficshc, "amd", tgt, os.path.join(work, "sim"))
print("  ok: CDNA wave64 (gfx908, gfx942) 64-lane ballot + gpu_ballot_* verified in simulator")
PY

gpu_summary
