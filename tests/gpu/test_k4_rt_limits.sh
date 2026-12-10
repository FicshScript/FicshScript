#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# K4-rt regression suite:
#   1. Offline bundle v2 layout check (version == 2, 88B meta stride, +64 lds_bytes,
#      +68 max_wg, +72 regs, +76 reserved == 0, +80 cap_hi across SPIR-V, AMD, NV SASS, NV PTX)
#      plus verify_amd_hsaco.py / verify_nv_cubin.py / PTX .reqntid / .max_flat_workgroup_size checks.
#   2. Live checks per available backend (amd, vulkan, lavapipe):
#      - wg_dyn = 2048 -> GPU_ERR_CONFIG (-6) + stderr diagnostic; positive twin wg = 1024 -> 0
#      - AMD sh48k + dyn32k -> GPU_ERR_CONFIG (-6); positive twin 48k + 16k = 64 KiB -> 0
#      - AMD grid_wrap (gx * wx > 0xFFFFFFFF) -> GPU_ERR_CONFIG (-6); positive twin -> 0
#      - Vulkan / lavapipe grid_y > maxComputeWorkGroupCount[1] -> GPU_ERR_CONFIG (-6)

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
FICSHC_ARG="${1:-${FICSHC:-$ROOT/build/ficshc}}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
# shellcheck source=tests/gpu/gpu_env.sh
source "$ROOT/tests/gpu/gpu_env.sh"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "=== K4-rt bundle v2 & runtime limits (ficshc: $FICSHC) ==="

# -------------------------------------------------------------------------
# 1. Offline bundle v2 layout + verifier checks (SPIR-V, AMD, NV SASS, NV PTX)
# -------------------------------------------------------------------------
cat > "$TMP/bundle_v2.fsc" << 'EOF'
import std.gpu

@kernel
fn k_dyn(out: []global f32, n: u32) {
    @shared var sm: [1024]u32 // 4096 B
    let lid = @local_id_x()
    if lid < 1024u32 { sm[lid] = lid }
    @barrier_workgroup()
    let gid = @global_id_x()
    if gid < n { out[gid] = (sm[gid & 1023u32] as f32) + 1.0f32 }
}

@kernel(workgroup = [256, 1, 1])
fn k_fixed(out: []global u32, n: u32) {
    @shared var sm: [256]u32 // 1024 B
    let lid = @local_id_x()
    if lid < 256u32 { sm[lid] = lid * 3u32 }
    @barrier_workgroup()
    let gid = @global_id_x()
    if gid < n { out[gid] = sm[gid & 255u32] }
}

@kernel
fn k_heavy_dyn(out: []global u64, n: u32) {
    let id = @global_id_x() as u64
    var v0 = id * 1u64 + 3u64; var v1 = id * 2u64 + 4u64; var v2 = id * 3u64 + 5u64; var v3 = id * 4u64 + 6u64
    var v4 = id * 5u64 + 7u64; var v5 = id * 6u64 + 8u64; var v6 = id * 7u64 + 9u64; var v7 = id * 8u64 + 10u64
    var v8 = id * 9u64 + 11u64; var v9 = id * 10u64 + 12u64; var v10 = id * 11u64 + 13u64; var v11 = id * 12u64 + 14u64
    var v12 = id * 13u64 + 15u64; var v13 = id * 14u64 + 16u64; var v14 = id * 15u64 + 17u64; var v15 = id * 16u64 + 18u64
    var v16 = id * 17u64 + 19u64; var v17 = id * 18u64 + 20u64; var v18 = id * 19u64 + 21u64; var v19 = id * 20u64 + 22u64
    var v20 = id * 21u64 + 23u64; var v21 = id * 22u64 + 24u64; var v22 = id * 23u64 + 25u64; var v23 = id * 24u64 + 26u64
    var v24 = id * 25u64 + 27u64; var v25 = id * 26u64 + 28u64; var v26 = id * 27u64 + 29u64; var v27 = id * 28u64 + 30u64
    var v28 = id * 29u64 + 31u64; var v29 = id * 30u64 + 32u64; var v30 = id * 31u64 + 33u64; var v31 = id * 32u64 + 34u64
    var v32 = id * 33u64 + 35u64; var v33 = id * 34u64 + 36u64; var v34 = id * 35u64 + 37u64; var v35 = id * 36u64 + 38u64
    var v36 = id * 37u64 + 39u64; var v37 = id * 38u64 + 40u64; var v38 = id * 39u64 + 41u64; var v39 = id * 40u64 + 42u64
    v0 = v0 ^ (v1 + 7u64); v1 = v1 ^ (v2 + 8u64); v2 = v2 ^ (v3 + 9u64); v3 = v3 ^ (v4 + 10u64)
    v4 = v4 ^ (v5 + 11u64); v5 = v5 ^ (v6 + 12u64); v6 = v6 ^ (v7 + 13u64); v7 = v7 ^ (v8 + 14u64)
    v8 = v8 ^ (v9 + 15u64); v9 = v9 ^ (v10 + 16u64); v10 = v10 ^ (v11 + 17u64); v11 = v11 ^ (v12 + 18u64)
    v12 = v12 ^ (v13 + 19u64); v13 = v13 ^ (v14 + 20u64); v14 = v14 ^ (v15 + 21u64); v15 = v15 ^ (v16 + 22u64)
    v16 = v16 ^ (v17 + 23u64); v17 = v17 ^ (v18 + 24u64); v18 = v18 ^ (v19 + 25u64); v19 = v19 ^ (v20 + 26u64)
    v20 = v20 ^ (v21 + 27u64); v21 = v21 ^ (v22 + 28u64); v22 = v22 ^ (v23 + 29u64); v23 = v23 ^ (v24 + 30u64)
    v24 = v24 ^ (v25 + 31u64); v25 = v25 ^ (v26 + 32u64); v26 = v26 ^ (v27 + 33u64); v27 = v27 ^ (v28 + 34u64)
    v28 = v28 ^ (v29 + 35u64); v29 = v29 ^ (v30 + 36u64); v30 = v30 ^ (v31 + 37u64); v31 = v31 ^ (v32 + 38u64)
    v32 = v32 ^ (v33 + 39u64); v33 = v33 ^ (v34 + 40u64); v34 = v34 ^ (v35 + 41u64); v35 = v35 ^ (v36 + 42u64)
    v36 = v36 ^ (v37 + 43u64); v37 = v37 ^ (v38 + 44u64); v38 = v38 ^ (v39 + 45u64); v39 = v39 ^ (v0 + 46u64)
    if id < (n as u64) {
        out[id] = v0 + v1 + v2 + v3 + v4 + v5 + v6 + v7 + v8 + v9 + v10 + v11 + v12 + v13 + v14 + v15 + v16 + v17 + v18 + v19 +
                  v20 + v21 + v22 + v23 + v24 + v25 + v26 + v27 + v28 + v29 + v30 + v31 + v32 + v33 + v34 + v35 + v36 + v37 + v38 + v39
    }
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 0 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var bf = gpu_alloc[f32](&dev, 256)
    defer gpu_free[f32](&dev, &bf)
    var bu = gpu_alloc[u32](&dev, 256)
    defer gpu_free[u32](&dev, &bu)
    var b64 = gpu_alloc[u64](&dev, 16)
    defer gpu_free[u64](&dev, &b64)
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    let _ = @gpu_launch(&q, cfg, k_dyn, gpu_slice[f32](&bf), 256u32)
    let cfg2 = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 256u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    let _ = @gpu_launch(&q, cfg2, k_fixed, gpu_slice[u32](&bu), 256u32)
    let _ = @gpu_launch(&q, cfg, k_heavy_dyn, gpu_slice[u64](&b64), 16u32)
    return 0
}
EOF

"$FICSHC" -O0 --gpu="vulkan:1.4,amd:gfx1101,amd:gfx908,nvidia:sm_89,nvidia-ptx:sm_80" "$TMP/bundle_v2.fsc" -o "$TMP/bundle_v2_bin" 2>"$TMP/bundle_v2.err"

mkdir -p "$TMP/emit_amd" "$TMP/emit_nv"
"$FICSHC" -O0 --gpu="amd:gfx1101,amd:gfx908" --gpu-emit-only --gpu-emit-dir="$TMP/emit_amd" "$TMP/bundle_v2.fsc" 2>/dev/null
"$FICSHC" -O0 --gpu="nvidia:sm_89,nvidia-ptx:sm_80" --gpu-emit-only --gpu-emit-dir="$TMP/emit_nv" "$TMP/bundle_v2.fsc" 2>/dev/null

python3 - "$TMP/bundle_v2_bin" "$TMP/emit_amd" << 'PY'
import glob, os, struct, subprocess, sys

data = open(sys.argv[1], "rb").read()
pos = data.find(b"FICSHGPU")
assert pos >= 0, "FICSHGPU bundle not found"

magic, ver, k_cnt, blob_cnt, m_cnt, tot = struct.unpack_from("<8sIIIIQ", data, pos)
assert magic == b"FICSHGPU"
assert ver == 2, f"expected bundle version 2, got {ver}"
assert k_cnt == 3, f"expected 3 kernels, got {k_cnt}"
assert m_cnt == 3 * 5, f"expected 15 meta entries (5 targets x 3 kernels), got {m_cnt}"

knames = {}
for ki in range(k_cnt):
    _ab, _wx, _wy, _wz, nm_off, nm_len = struct.unpack_from("<6I", data, pos + 32 + ki * 24)
    knames[ki] = data[pos + nm_off : pos + nm_off + nm_len].decode("ascii")

mbase = pos + 32 + k_cnt * 24
btbl = mbase + m_cnt * 88
assert btbl + blob_cnt * 16 <= pos + tot

blobs = []
for bi in range(blob_cnt):
    boff, blen = struct.unpack_from("<QQ", data, btbl + bi * 16)
    blobs.append(data[pos + boff : pos + boff + blen])

seen = {}
for mi in range(m_cnt):
    off = mbase + mi * 88
    kid, bk, sub, bi, ka, fl, trap, imp, wx, wy, wz, sym_off, sym_len, req_sg, cap_lo = struct.unpack_from("<14IQ", data, off)
    lds, max_wg, regs, rsv, cap_hi = struct.unpack_from("<4IQ", data, off + 64)
    assert rsv == 0, f"reserved field non-zero: {rsv}"
    b = blobs[bi]
    if bk == 1:  # Vulkan SPIR-V
        assert b[:4] == b"\x03\x02\x23\x07", "bad SPIR-V magic"
    elif bk in (2, 3):  # AMD / NV ELF
        assert b[:4] == b"\x7fELF", f"bad ELF magic for bk={bk}"
    elif bk == 4:  # NV PTX
        assert b".entry " in b, "bad PTX blob"
    else:
        raise AssertionError(f"unexpected backend {bk}")
    seen[(knames[kid], bk, sub)] = dict(
        sub=sub, wx=wx, wy=wy, wz=wz, cap_lo=cap_lo,
        lds=lds, max_wg=max_wg, regs=regs, cap_hi=cap_hi,
    )

# Check LDS sizes, max_wg, regs, cap_hi per backend & kernel
for kname, want_lds in [("k_dyn", 4096), ("k_fixed", 1024), ("k_heavy_dyn", 0)]:
    want_wg_bound = 256 if kname == "k_fixed" else 0
    spv = seen[(kname, 1, 14)]
    assert spv["lds"] == want_lds, (kname, spv)
    assert spv["max_wg"] == want_wg_bound and spv["regs"] == 0, (kname, spv)
    if kname == "k_dyn":
        assert spv["cap_hi"] != 0, f"expected SPIR-V cap_hi != 0 for f32 FLOAT_CONTROLS2, got {spv}"

    amd = seen[(kname, 2, 1101)]
    assert amd["lds"] == want_lds, (kname, amd)
    assert 0 < amd["max_wg"] <= 1024, (kname, amd)
    assert amd["regs"] > 0, (kname, amd)
    assert amd["cap_hi"] == 0, (kname, amd)

    amd908 = seen[(kname, 2, 908)]
    assert amd908["lds"] == want_lds, (kname, amd908)
    assert 0 < amd908["max_wg"] <= 1024, (kname, amd908)
    assert amd908["regs"] > 0, (kname, amd908)
    assert amd908["cap_hi"] == 0, (kname, amd908)
    if kname == "k_heavy_dyn":
        assert amd908["max_wg"] < 1024, f"expected gfx908 k_heavy_dyn max_wg < 1024, got {amd908}"

    nv = seen[(kname, 3, 89)]
    assert nv["lds"] == want_lds, (kname, nv)
    assert 0 < nv["max_wg"] <= 1024, (kname, nv)
    assert nv["regs"] > 0, (kname, nv)
    assert nv["cap_hi"] == 0, (kname, nv)

    ptx = seen[(kname, 4, 80)]
    assert ptx["lds"] == want_lds, (kname, ptx)
    assert ptx["max_wg"] == want_wg_bound and ptx["regs"] == 0 and ptx["cap_hi"] == 0, (kname, ptx)

print(f"  ok: bundle v2 layout (stride=88, all 4 backends): k_heavy_dyn gfx908 max_wg={seen[('k_heavy_dyn', 2, 908)]['max_wg']} regs={seen[('k_heavy_dyn', 2, 908)]['regs']}")
PY

# Verify emitted AMD HSACO + .max_flat_workgroup_size + LDS bounds
hsacos=("$TMP/emit_amd"/*.hsaco)
test -f "${hsacos[0]}"
if gpu_tool llvm "AMD HSACO verification"; then
    for h in "${hsacos[@]}"; do
        python3 "$ROOT/tools/verify_amd_hsaco.py" "$h" >/dev/null
    done
    "$LLVM_READELF" --notes "$TMP/emit_amd/"*gfx1101*.hsaco > "$TMP/amd_notes_1101.txt"
    "$LLVM_READELF" --notes "$TMP/emit_amd/"*gfx908*.hsaco > "$TMP/amd_notes_908.txt"
    python3 - "$TMP/amd_notes_1101.txt" "$TMP/amd_notes_908.txt" "$TMP/bundle_v2_bin" << 'PY'
import re, struct, sys

data = open(sys.argv[3], "rb").read()
pos = data.find(b"FICSHGPU")
_magic, _ver, k_cnt, _bc, m_cnt, _tot = struct.unpack_from("<8sIIIIQ", data, pos)
knames = {}
for ki in range(k_cnt):
    _ab, _wx, _wy, _wz, nm_off, nm_len = struct.unpack_from("<6I", data, pos + 32 + ki * 24)
    knames[ki] = data[pos + nm_off : pos + nm_off + nm_len].decode("ascii")
amd_max_wg = {}
mbase = pos + 32 + k_cnt * 24
for mi in range(m_cnt):
    off = mbase + mi * 88
    kid, bk, sub = struct.unpack_from("<3I", data, off)
    if bk == 2:
        _lds, max_wg, _regs, _rsv, _chi = struct.unpack_from("<4IQ", data, off + 64)
        amd_max_wg[(knames[kid], sub)] = max_wg

for notes_path, sub in [(sys.argv[1], 1101), (sys.argv[2], 908)]:
    notes = open(notes_path).read()
    blocks = re.split(r"(?=^\s*-\s*\.args:)", notes, flags=re.MULTILINE)
    found = {}
    for blk in blocks:
        m_nm = re.search(r"\.name:\s*(\S+)", blk)
        if not m_nm:
            continue
        nm = m_nm.group(1)
        m_mf = re.search(r"\.max_flat_workgroup_size:\s*(\d+)", blk)
        m_gs = re.search(r"\.group_segment_fixed_size:\s*(\d+)", blk)
        assert m_mf and m_gs, f"missing note fields for {nm}"
        mf = int(m_mf.group(1))
        gs = int(m_gs.group(1))
        assert 0 < mf <= 1024, f"{nm}: .max_flat_workgroup_size {mf} > 1024"
        assert gs <= 65536, f"{nm}: .group_segment_fixed_size {gs} > 65536"
        found[nm] = mf

    assert found["k_fixed"] == 256, (sub, found)
    assert found["k_dyn"] == min(1024, amd_max_wg[("k_dyn", sub)]), (sub, found["k_dyn"], amd_max_wg[("k_dyn", sub)])
    assert found["k_heavy_dyn"] == min(1024, amd_max_wg[("k_heavy_dyn", sub)]), (sub, found["k_heavy_dyn"], amd_max_wg[("k_heavy_dyn", sub)])
    if sub == 908:
        assert found["k_heavy_dyn"] < 1024, (sub, found)
    print(f"  ok: verify_amd_hsaco + AMDHSA sub={sub} .max_flat_workgroup_size={found} & LDS bounds clean")
PY
fi

# Verify emitted NVIDIA CUBIN + PTX (.reqntid & shared memory bounds)
cubins=("$TMP/emit_nv"/*.cubin)
ptxs=("$TMP/emit_nv"/*.ptx)
test -f "${cubins[0]}"
test -f "${ptxs[0]}"
python3 "$ROOT/tools/verify_nv_cubin.py" "${cubins[0]}" >/dev/null
python3 - "${cubins[0]}" "${ptxs[0]}" << 'PY'
import re, struct, sys

cubin = open(sys.argv[1], "rb").read()
ptx = open(sys.argv[2]).read()

# Verify PTX .reqntid only on k_fixed (256, 1, 1) and shared memory <= 49152
assert re.search(r"\.entry k_fixed\b[\s\S]*?\.reqntid 256, 1, 1\b", ptx), "missing .reqntid 256, 1, 1 on k_fixed"
assert len(re.findall(r"^\s*\.reqntid\b", ptx, re.MULTILINE)) == 1, "unexpected .reqntid on dynamic kernel"
for m in re.finditer(r"\.shared\s+\.align\s+\d+\s+\.b8\s+\w+\[(\d+)\]", ptx):
    assert int(m.group(1)) <= 49152, f"PTX shared {m.group(1)} > 49152"

# Verify CUBIN section headers: every .nv.shared.* section <= 49152
e_shoff, = struct.unpack_from("<Q", cubin, 40)
e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", cubin, 58)
shstr_off, shstr_sz = struct.unpack_from("<QQ", cubin, e_shoff + e_shstrndx * e_shentsize + 24)
shstr = cubin[shstr_off : shstr_off + shstr_sz]
for si in range(e_shnum):
    sh_name, sh_type, _fl, _ad, _off, sh_size = struct.unpack_from("<IIQQQQ", cubin, e_shoff + si * e_shentsize)
    end = shstr.find(b"\x00", sh_name)
    nm = shstr[sh_name:end].decode("ascii", errors="replace")
    if nm.startswith(".nv.shared."):
        assert sh_size <= 49152, f"{nm} size {sh_size} > 49152"
print("  ok: verify_nv_cubin + PTX .reqntid + CUBIN/PTX shared memory bounds clean")
PY

# -------------------------------------------------------------------------
# 2. Live runtime limit checks across available backends (amd, vulkan, lavapipe)
# -------------------------------------------------------------------------
cat > "$TMP/rt_limits.fsc" << 'EOF'
import std.os
import std.io
import std.gpu

@kernel
fn wg_dyn_k(out: []global u32, n: u32) {
    let i = @global_id_x()
    if i < n { out[i] = @workgroup_size_x() + i }
}

@kernel
fn sh48k_k(out: []global u32) {
    @shared var s: [12288]u32 // 49152 bytes = 48 KiB
    let lid = @local_id_x()
    if lid < 64u32 { s[lid] = lid + 10u32 }
    @barrier_workgroup()
    if @global_id_x() == 0u32 { out[0] = s[0] + s[63] }
}

@kernel
fn grid_k(out: []global u32) {
    if @global_id_x() == 0u32 && @global_id_y() == 0u32 { out[0] = 777u32 }
}

fn check_wg(q: *GpuQueue, dev: *GpuDevice) -> i64 {
    var b = gpu_alloc[u32](dev, 1024)
    if b.state == null { return 1 }
    defer gpu_free[u32](dev, &b)

    let cfg_bad = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 2048u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    if @gpu_launch(q, cfg_bad, wg_dyn_k, gpu_slice[u32](&b), 1024u32) != GPU_ERR_CONFIG { return 2 }

    let cfg_ok = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 1024u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    if @gpu_launch(q, cfg_ok, wg_dyn_k, gpu_slice[u32](&b), 1024u32) != GPU_OK { return 3 }

    var host: [1024]u32
    if gpu_download[u32](q, host[0..1024], &b) != GPU_OK { return 4 }
    if host[0] != 1024u32 || host[1023] != 2047u32 { return 5 }
    return 0
}

fn check_amd_lds(q: *GpuQueue, dev: *GpuDevice) -> i64 {
    var b = gpu_alloc[u32](dev, 4)
    if b.state == null { return 10 }
    defer gpu_free[u32](dev, &b)

    let cfg_bad = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 32768u32 }
    if @gpu_launch(q, cfg_bad, sh48k_k, gpu_slice[u32](&b)) != GPU_ERR_CONFIG { return 11 }

    let cfg_ok = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 16384u32 }
    if @gpu_launch(q, cfg_ok, sh48k_k, gpu_slice[u32](&b)) != GPU_OK { return 12 }

    var host: [4]u32
    if gpu_download[u32](q, host[0..4], &b) != GPU_OK { return 13 }
    if host[0] != 83u32 { return 14 } // (0 + 10) + (63 + 10)
    return 0
}

fn check_amd_grid_wrap(q: *GpuQueue, dev: *GpuDevice) -> i64 {
    var b = gpu_alloc[u32](dev, 4)
    if b.state == null { return 20 }
    defer gpu_free[u32](dev, &b)

    // 4194305 * 1024 = 4294968320 > 0xFFFFFFFF (would wrap u32 AQL grid_size_x)
    let cfg_bad = GpuLaunchCfg { grid: Dim3 { x: 4194305u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 1024u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    if @gpu_launch(q, cfg_bad, grid_k, gpu_slice[u32](&b)) != GPU_ERR_CONFIG { return 21 }

    let cfg_ok = GpuLaunchCfg { grid: Dim3 { x: 4u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 1024u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    if @gpu_launch(q, cfg_ok, grid_k, gpu_slice[u32](&b)) != GPU_OK { return 22 }

    var host: [4]u32
    if gpu_download[u32](q, host[0..4], &b) != GPU_OK { return 23 }
    if host[0] != 777u32 { return 24 }
    return 0
}

fn check_vk_grid_y(q: *GpuQueue, dev: *GpuDevice) -> i64 {
    var b = gpu_alloc[u32](dev, 4)
    if b.state == null { return 30 }
    defer gpu_free[u32](dev, &b)

    // RADV & lavapipe maxComputeWorkGroupCount[1] == 65535; 70000 exceeds it
    let cfg_bad = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 70000u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    if @gpu_launch(q, cfg_bad, grid_k, gpu_slice[u32](&b)) != GPU_ERR_CONFIG { return 31 }

    let cfg_ok = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 4u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    if @gpu_launch(q, cfg_ok, grid_k, gpu_slice[u32](&b)) != GPU_OK { return 32 }

    var host: [4]u32
    if gpu_download[u32](q, host[0..4], &b) != GPU_OK { return 33 }
    if host[0] != 777u32 { return 34 }
    return 0
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 99 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)

    let rc1 = check_wg(&q, &dev)
    if rc1 != 0 { return rc1 }

    if dev.backend == GPU_BACKEND_AMD {
        let rc2 = check_amd_lds(&q, &dev)
        if rc2 != 0 { return rc2 }
        let rc3 = check_amd_grid_wrap(&q, &dev)
        if rc3 != 0 { return rc3 }
    } else if dev.backend == GPU_BACKEND_VULKAN {
        let rc4 = check_vk_grid_y(&q, &dev)
        if rc4 != 0 { return rc4 }
    }
    return 0
}
EOF

"$FICSHC" -O2 --gpu="vulkan:1.4,amd:gfx1101" "$TMP/rt_limits.fsc" -o "$TMP/rt_limits_bin"

run_live_backend() {
    local be="$1" val="${2:-0}"
    FICSH_GPU_BACKEND="$be" FICSH_GPU_VK_VALIDATE="$val" "$TMP/rt_limits_bin" > "$TMP/live_${be}.out" 2> "$TMP/live_${be}.err"
    grep -q '\[ficsh-gpu\] @gpu_launch rejected: kernel .*wg_dyn_k.*workgroup 2048x1x1.*exceeds.*returning GPU_ERR_CONFIG' "$TMP/live_${be}.err" \
        || { echo "FAIL: missing wg_dyn 2048 stderr diagnostic on $be"; cat "$TMP/live_${be}.err"; exit 1; }
    if [ "$be" = "amd" ]; then
        grep -q '\[ficsh-gpu\] @gpu_launch rejected: kernel .*sh48k_k.*81920 exceeds the device limit 65536 (backend=amd); returning GPU_ERR_CONFIG' "$TMP/live_${be}.err" \
            || { echo "FAIL: missing AMD LDS stderr diagnostic"; cat "$TMP/live_${be}.err"; exit 1; }
        grep -q '\[ficsh-gpu\] @gpu_launch rejected: kernel .*grid_k.*work-items in X 4294968320 exceeds the AQL packet limit 4294967295 (backend=amd); returning GPU_ERR_CONFIG' "$TMP/live_${be}.err" \
            || { echo "FAIL: missing AMD grid_wrap stderr diagnostic"; cat "$TMP/live_${be}.err"; exit 1; }
    else
        grep -q "\[ficsh-gpu\] @gpu_launch rejected: kernel .*grid_k.*grid Y 70000 exceeds the device limit.*(backend=${be}); returning GPU_ERR_CONFIG" "$TMP/live_${be}.err" \
            || { echo "FAIL: missing $be grid_y stderr diagnostic"; cat "$TMP/live_${be}.err"; exit 1; }
        ! grep -qiE "VUID-|validation error" "$TMP/live_${be}.err" \
            || { echo "FAIL: $be validation error"; cat "$TMP/live_${be}.err"; exit 1; }
    fi
    echo "  ok: live K4-rt limits + positive twins passed on $be"
}

if gpu_has amd "live K4-rt limits (native AMD)"; then
    run_live_backend amd 0
fi
if gpu_has vulkan "live K4-rt limits (Vulkan hardware)"; then
    vk_val=0
    gpu_has vulkan "validation" validate && vk_val=1
    run_live_backend vulkan "$vk_val"
fi
if gpu_has lavapipe "live K4-rt limits (lavapipe)"; then
    run_live_backend lavapipe 0
fi

gpu_summary
echo "PASS: test_k4_rt_limits.sh"
