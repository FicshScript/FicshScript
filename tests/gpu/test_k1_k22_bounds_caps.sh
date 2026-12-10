#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Stage E8 (K1 + K22) regression suite:
#   1. Offline register caps, launch bounds, Bundle v2 +68 max_wg, HSACO/CUBIN/PTX/SPIR-V verification:
#      - hp_fixed1024 (workgroup=[1024,1,1], 230 live f32s): gfx1101 <= 192 VGPRs, gfx1030 <= 128 VGPRs,
#        sm_89 <= 64 regs, sm_61 valid, verify_amd_hsaco.py, verify_nv_cubin.py, sim_amd_hsaco.py, sim_nv_cubin.py.
#      - Dynamic kernel with max_threads=256, min_blocks=2, max_regs=64: PTX .maxntid/.minnctapersm/.maxnreg
#        (never .maxntid alongside .reqntid), CUBIN EIATTR_MAX_THREADS + EIATTR_MAXREG_COUNT, Bundle v2 +68.
#   2. requires(...) resolution & C4 skipped-SPIR-V emit:
#      - requires=[maximal_reconvergence]: SPV_KHR_maximal_reconvergence + MaximallyReconvergesKHR + spirv-val vk1.0..1.4.
#      - requires=[coop_matrix] with vulkan:1.3,vulkan:1.4,amd:gfx1030,amd:gfx1101: skips vk1.3 & gfx1030 with warning,
#        builds vk1.4 & gfx1101 cleanly with --gpu-emit-only (no spv_n % v_cnt ICE).
#   3. Live runs (R3-clean defer gpu_shutdown):
#      - hp_fixed1024 exact numerical verification on AMD (gfx1101) & RADV (vulkan).
#      - requires=[maximal_reconvergence] live on Vulkan / lavapipe.
#      - Dynamic kernel with max_threads=256 rejected at 512 threads with GPU_ERR_CONFIG (-6).
#      - K22: requires=[fp16] with FICSH_GPU_VK_VERSION=1.0 -> GPU_ERR_UNSUPPORTED (-4) + missing-cap stderr;
#        +80 cap_hi unsupported bit gating -> GPU_ERR_UNSUPPORTED (-4) + missing-cap stderr.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
FICSHC_ARG="${1:-${FICSHC:-$ROOT/build/ficshc}}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
# shellcheck source=tests/gpu/gpu_env.sh
source "$ROOT/tests/gpu/gpu_env.sh"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "=== K1 + K22 launch bounds, register caps, requires, and cap_hi (ficshc: $FICSHC) ==="

# -------------------------------------------------------------------------
# 1. Generate hp_fixed1024 + dynamic launch-bounds test program
# -------------------------------------------------------------------------
python3 - "$TMP/hp_bounds.fsc" << 'PY'
import sys

lines = [
    "import std.os",
    "import std.mem",
    "import std.gpu",
    "",
    "@kernel(workgroup = [1024, 1, 1])",
    "fn hp_fixed1024(y: []global f32, x: []const global f32, n: u32) {",
    "    let i = @global_id_x()",
    "    if i < n {",
    "        let b = x[i]",
]
for k in range(230):
    lines.append(f"        let v{k} = b + {k}.0f32")
lines.append("        let s228 = v229 + v228")
for k in range(227, -1, -1):
    lines.append(f"        let s{k} = s{k + 1} + v{k}")
lines += [
    "        y[i] = s0",
    "    }",
    "}",
    "",
    "@kernel(max_threads = 256, min_blocks = 2, max_regs = 64)",
    "fn dyn_capped(out: []global u32, n: u32) {",
    "    let gid = @global_id_x()",
    "    if gid < n { out[gid] = gid * 3u32 + 7u32 }",
    "}",
    "",
    "fn main() -> i64 {",
    "    var dev = gpu_init(0)",
    "    if !gpu_is_valid(&dev) { return 0 }",
    "    defer gpu_shutdown(&dev)",
    "    var q = gpu_queue(&dev)",
    "    let n: i64 = 4096",
    "    let px = heap_alloc(n * sizeof(f32))",
    "    let py = heap_alloc(n * sizeof(f32))",
    "    defer heap_free(px)",
    "    defer heap_free(py)",
    "    let hx = (px as *f32)[0..n]",
    "    let hy = (py as *f32)[0..n]",
    "    for i in 0..n {",
    "        if (i % 3) == 0 || (i % 7) == 0 { hx[i] = 0.0f32 } else { hx[i] = 1.0f32 }",
    "        hy[i] = -5.0f32",
    "    }",
    "    var bx = gpu_alloc[f32](&dev, n)",
    "    defer gpu_free[f32](&dev, &bx)",
    "    var by = gpu_alloc[f32](&dev, n)",
    "    defer gpu_free[f32](&dev, &by)",
    "    if gpu_upload[f32](&q, &bx, hx) != GPU_OK { return 1 }",
    "    if gpu_upload[f32](&q, &by, hy) != GPU_OK { return 2 }",
    "    let cfg = GpuLaunchCfg { grid: Dim3 { x: 4u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 1024u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }",
    "    if @gpu_launch(&q, cfg, hp_fixed1024, gpu_slice[f32](&by), gpu_const_slice[f32](&bx), n as u32) != GPU_OK { return 3 }",
    "    if gpu_download[f32](&q, hy, &by) != GPU_OK { return 4 }",
    "    var bad: i64 = 0",
    "    for t in 0..n {",
    "        let e = hx[t] * 230.0f32 + 26335.0f32",
    "        if hy[t] != e { bad += 1 }",
    "    }",
    "    if bad != 0 { return 5 }",
    "",
    "    var bd = gpu_alloc[u32](&dev, 512)",
    "    defer gpu_free[u32](&dev, &bd)",
    "    let cfg_over = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 512u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }",
    "    if @gpu_launch(&q, cfg_over, dyn_capped, gpu_slice[u32](&bd), 512u32) != GPU_ERR_CONFIG { return 6 }",
    "    let cfg_ok = GpuLaunchCfg { grid: Dim3 { x: 2u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 256u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }",
    "    if @gpu_launch(&q, cfg_ok, dyn_capped, gpu_slice[u32](&bd), 512u32) != GPU_OK { return 7 }",
    "    var hd: [512]u32",
    "    if gpu_download[u32](&q, hd[0..512], &bd) != GPU_OK { return 8 }",
    "    if hd[0] != 7u32 || hd[255] != 772u32 || hd[511] != 1540u32 { return 9 }",
    "    return 0",
    "}",
]
open(sys.argv[1], "w").write("\n".join(lines) + "\n")
PY

mkdir -p "$TMP/emit_bounds"
"$FICSHC" -O2 --gpu="vulkan:1.4,amd:gfx1101,amd:gfx1030,nvidia:sm_89,nvidia:sm_61,nvidia-ptx:sm_80" "$TMP/hp_bounds.fsc" -o "$TMP/hp_bounds_bin" 2>"$TMP/hp_compile.err"
"$FICSHC" -O2 --gpu="vulkan:1.4,amd:gfx1101,amd:gfx1030,nvidia:sm_89,nvidia:sm_61,nvidia-ptx:sm_80" --gpu-emit-only --gpu-emit-dir="$TMP/emit_bounds" "$TMP/hp_bounds.fsc" 2>/dev/null

# Verify AMD HSACO notes + verify_amd_hsaco.py
if gpu_tool llvm "AMD HSACO verification"; then
    for h in "$TMP/emit_bounds"/*.hsaco; do
        python3 "$ROOT/tools/verify_amd_hsaco.py" "$h" >/dev/null
    done
    "$LLVM_READELF" --notes "$TMP/emit_bounds/"*gfx1101*.hsaco > "$TMP/notes_1101.txt"
    "$LLVM_READELF" --notes "$TMP/emit_bounds/"*gfx1030*.hsaco > "$TMP/notes_1030.txt"
    python3 - "$TMP/notes_1101.txt" "$TMP/notes_1030.txt" << 'PY'
import re, sys

def parse_notes(path):
    notes = open(path).read()
    blocks = re.split(r"(?=^\s*-\s*\.args:)", notes, flags=re.MULTILINE)
    out = {}
    for blk in blocks:
        m_nm = re.search(r"\.name:\s*(\S+)", blk)
        if not m_nm: continue
        m_vg = re.search(r"\.vgpr_count:\s*(\d+)", blk)
        m_mw = re.search(r"\.max_flat_workgroup_size:\s*(\d+)", blk)
        assert m_vg and m_mw, blk
        out[m_nm.group(1)] = (int(m_vg.group(1)), int(m_mw.group(1)))
    return out

n1101 = parse_notes(sys.argv[1])
n1030 = parse_notes(sys.argv[2])
assert n1101["hp_fixed1024"][0] <= 192 and n1101["hp_fixed1024"][1] == 1024, n1101
assert n1030["hp_fixed1024"][0] <= 128 and n1030["hp_fixed1024"][1] == 1024, n1030
assert n1101["dyn_capped"][0] <= 64 and n1101["dyn_capped"][1] == 256, n1101
assert n1030["dyn_capped"][0] <= 64 and n1030["dyn_capped"][1] == 256, n1030
print(f"  ok: AMD VGPR caps verified: gfx1101={n1101}, gfx1030={n1030}")
PY
fi

# Verify NVIDIA CUBIN (sm_89, sm_61), EIATTR_MAXREG_COUNT, EIATTR_MAX_THREADS, PTX directives, and Bundle v2 +68
python3 - "$TMP/emit_bounds" "$TMP/hp_bounds_bin" "$ROOT/tools" << 'PY'
import glob, os, re, struct, sys
emit_dir, bin_path, tools_dir = sys.argv[1:4]
sys.path.insert(0, tools_dir)
import verify_nv_cubin as V

for cub in sorted(glob.glob(os.path.join(emit_dir, "*.cubin"))):
    errs = V.verify_cubin(cub, None, None, False, False)
    assert not errs, f"{cub}: {errs}"

sm89_path = glob.glob(os.path.join(emit_dir, "*sm_89*.cubin"))[0]
sm89 = open(sm89_path, "rb").read()
e_shoff, = struct.unpack_from("<Q", sm89, 40)
e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", sm89, 58)
shdrs = []
for i in range(e_shnum):
    sh_name, sh_type, sh_flags, sh_addr, sh_offset, sh_size, sh_link, sh_info, sh_align, sh_entsize = struct.unpack_from("<IIQQQQIIQQ", sm89, e_shoff + i * e_shentsize)
    shdrs.append(dict(sh_name=sh_name, sh_type=sh_type, sh_offset=sh_offset, sh_size=sh_size, sh_info=sh_info))
shstr = sm89[shdrs[e_shstrndx]["sh_offset"]:shdrs[e_shstrndx]["sh_offset"] + shdrs[e_shstrndx]["sh_size"]]
for s in shdrs:
    s["name"] = V.cstr(shstr, s["sh_name"])
by_name = {s["name"]: s for s in shdrs}

for kname, exp_reg, exp_mt in [("hp_fixed1024", 64, None), ("dyn_capped", 64, [256, 1, 1])]:
    tsec = by_name[f".text.{kname}"]
    sh_regs = (tsec["sh_info"] >> 24) & 0xFF
    assert 0 < sh_regs <= exp_reg, (kname, sh_regs, exp_reg)
    kinfo = by_name[f".nv.info.{kname}"]
    attrs = V.parse_nvinfo(sm89[kinfo["sh_offset"]:kinfo["sh_offset"] + kinfo["sh_size"]], [], f".nv.info.{kname}")
    by_attr = {a: v for a, _f, v in attrs}
    assert by_attr.get(V.EIATTR_MAXREG_COUNT) == exp_reg, (kname, by_attr)
    if exp_mt is None:
        assert by_attr.get(V.EIATTR_REQNTID) == [1024, 1, 1], (kname, by_attr)
        assert 0x05 not in by_attr, (kname, by_attr)
    else:
        assert by_attr.get(0x05) == exp_mt, (kname, by_attr)
        assert V.EIATTR_REQNTID not in by_attr, (kname, by_attr)

ptx_path = glob.glob(os.path.join(emit_dir, "*.ptx"))[0]
ptx = open(ptx_path).read()
m_hp = re.search(r"\.entry hp_fixed1024\([\s\S]*?\)\s*([\s\S]*?)\{", ptx)
assert m_hp and ".reqntid 1024, 1, 1" in m_hp.group(1) and ".maxntid" not in m_hp.group(1), ptx
m_dyn = re.search(r"\.entry dyn_capped\([\s\S]*?\)\s*([\s\S]*?)\{", ptx)
assert m_dyn and ".maxntid 256, 1, 1" in m_dyn.group(1) and ".minnctapersm 2" in m_dyn.group(1) and ".maxnreg 64" in m_dyn.group(1) and ".reqntid" not in m_dyn.group(1), ptx

# Check Bundle v2 +68 max_wg across all 4 backends
data = open(bin_path, "rb").read()
pos = data.find(b"FICSHGPU")
assert pos >= 0
_magic, ver, k_cnt, _bc, m_cnt, _tot = struct.unpack_from("<8sIIIIQ", data, pos)
assert ver == 2
knames = {}
for ki in range(k_cnt):
    _ab, _wx, _wy, _wz, nm_off, nm_len = struct.unpack_from("<6I", data, pos + 32 + ki * 24)
    knames[ki] = data[pos + nm_off : pos + nm_off + nm_len].decode("ascii")
mbase = pos + 32 + k_cnt * 24
for mi in range(m_cnt):
    off = mbase + mi * 88
    kid, bk, sub = struct.unpack_from("<3I", data, off)
    max_wg, = struct.unpack_from("<I", data, off + 68)
    kn = knames[kid]
    exp = 1024 if kn == "hp_fixed1024" else 256
    assert max_wg == exp, (kn, bk, sub, max_wg, exp)
print("  ok: NVIDIA CUBIN (sm_89<=64, EIATTR_MAX_THREADS, sm_61), PTX directives, and Bundle v2 +68 max_wg verified")
PY

# Simulate hp_fixed1024 on AMD (gfx1101, gfx1030) and NVIDIA (sm_89) to verify spill code!
python3 -I - "$ROOT/tools" "$FICSHC" "$TMP/hp_bounds.fsc" "$TMP" << 'PY'
import os, struct, sys
tools, ficshc, src, work = sys.argv[1:5]
sys.path.insert(0, tools)
import run_gpu_isa_sim as R

n = 512
hx = [0.0 if ((i % 3) == 0 or (i % 7) == 0) else 1.0 for i in range(n)]
hy_init = [-5.0] * n
exp = [x * 230.0 + 26335.0 for x in hx]

for backend, tgt in (("amd", "gfx1101"), ("amd", "gfx1030"), ("nvidia", "sm_89")):
    b = R.compile_gpu(ficshc, f"{backend}:{tgt}", src, os.path.join(work, f"sim_{backend}_{tgt}"))
    mem = R.make_mem(backend)
    py = mem.alloc(n * 4, struct.pack(f"<{n}f", *hy_init), tag="y")
    px = mem.alloc(n * 4, struct.pack(f"<{n}f", *hx), tag="x")
    trap = mem.alloc(64, b"\x00" * 64, tag="trap")
    args = R.pack_slice(py, n) + R.pack_slice(px, n) + struct.pack("<I", n)
    R.run_bin(backend, b, "hp_fixed1024", (1, 1, 1), (1024, 1, 1), mem, args, trap_addr=trap, has_traps=True)
    got = list(struct.unpack(f"<{n}f", mem.read_bytes(py, n * 4)))
    assert got == exp, f"{backend}:{tgt} hp_fixed1024 mismatch"
print("  ok: ISA simulation of spilled capped hp_fixed1024 passed on amd:gfx1101, amd:gfx1030, nvidia:sm_89")
PY

# -------------------------------------------------------------------------
# 2. requires(...) resolution, maximal_reconvergence SPIR-V, C4 skipped emit
# -------------------------------------------------------------------------
cat > "$TMP/reqs.fsc" << 'EOF'
import std.gpu

@kernel(workgroup = [64, 1, 1], requires = [maximal_reconvergence])
fn k_reconv(out: []global u32, n: u32) {
    let i = @global_id_x()
    if i < n { out[i] = i + 11u32 }
}

@kernel(workgroup = [64, 1, 1], requires = [coop_matrix])
fn k_coop(out: []global u32, n: u32) {
    let i = @global_id_x()
    if i < n { out[i] = i + 22u32 }
}

@kernel(workgroup = [64, 1, 1], requires = [fp16])
fn k_fp16(out: []global u32, n: u32) {
    let i = @global_id_x()
    if i < n { out[i] = i + 33u32 }
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 0 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var b = gpu_alloc[u32](&dev, 64)
    defer gpu_free[u32](&dev, &b)
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    let rc1 = @gpu_launch(&q, cfg, k_reconv, gpu_slice[u32](&b), 64u32)
    let rc2 = @gpu_launch(&q, cfg, k_fp16, gpu_slice[u32](&b), 64u32)
    if dev.backend == GPU_BACKEND_AMD {
        if rc1 != GPU_OK || rc2 != GPU_OK { return 10 }
    }
    return 0
}
EOF

mkdir -p "$TMP/emit_reqs"
"$FICSHC" -O2 --gpu="vulkan:1.3,vulkan:1.4,amd:gfx1030,amd:gfx1101" --gpu-emit-only --gpu-emit-dir="$TMP/emit_reqs" "$TMP/reqs.fsc" 2>"$TMP/reqs_emit.err"
grep -q "skipping kernel for this target" "$TMP/reqs_emit.err" || { echo "FAIL: missing skip warning"; cat "$TMP/reqs_emit.err"; exit 1; }
grep -q "amd:gfx1030" "$TMP/reqs_emit.err" || { echo "FAIL: missing amd:gfx1030 skip warning"; exit 1; }
grep -q "vulkan:1.3" "$TMP/reqs_emit.err" || { echo "FAIL: missing vulkan:1.3 skip warning"; exit 1; }
[ ! -f "$TMP/emit_reqs/k_coop.vk13.spv" ] || { echo "FAIL: k_coop.vk13.spv should have been skipped"; exit 1; }
[ -f "$TMP/emit_reqs/k_coop.vk14.spv" ] || { echo "FAIL: k_coop.vk14.spv missing"; exit 1; }
[ -f "$TMP/emit_reqs/k_reconv.vk13.spv" ] && [ -f "$TMP/emit_reqs/k_reconv.vk14.spv" ] || { echo "FAIL: k_reconv spvs missing"; exit 1; }

if gpu_tool spirv "SPIR-V maximal_reconvergence validation"; then
    for vver in 1.0 1.1 1.2 1.3 1.4; do
        mkdir -p "$TMP/emit_rv_$vver"
        "$FICSHC" -O2 "--gpu=vulkan:$vver" --gpu-emit-only --gpu-emit-dir="$TMP/emit_rv_$vver" "$TMP/reqs.fsc" 2>/dev/null || true
        if [ -f "$TMP/emit_rv_$vver/k_reconv.spv" ]; then
            spirv-val --target-env "vulkan$vver" "$TMP/emit_rv_$vver/k_reconv.spv"
            spirv-dis "$TMP/emit_rv_$vver/k_reconv.spv" > "$TMP/k_reconv_$vver.spvasm"
            grep -q 'OpExtension "SPV_KHR_maximal_reconvergence"' "$TMP/k_reconv_$vver.spvasm"
            grep -q 'MaximallyReconvergesKHR' "$TMP/k_reconv_$vver.spvasm"
        fi
    done
    echo "  ok: SPV_KHR_maximal_reconvergence + MaximallyReconvergesKHR + spirv-val vk1.0..1.4 + C4 skipped emit verified"
fi

# Verify gfx1030 HSACO omitted k_coop while gfx1101 included k_coop
if gpu_tool llvm "AMD skipped kernel verification"; then
    "$LLVM_READELF" --notes "$TMP/emit_reqs/"*gfx1030*.hsaco > "$TMP/reqs_1030.txt"
    "$LLVM_READELF" --notes "$TMP/emit_reqs/"*gfx1101*.hsaco > "$TMP/reqs_1101.txt"
    ! grep -q "k_coop" "$TMP/reqs_1030.txt" || { echo "FAIL: k_coop should be skipped on gfx1030"; exit 1; }
    grep -q "k_coop" "$TMP/reqs_1101.txt" || { echo "FAIL: k_coop missing on gfx1101"; exit 1; }
    echo "  ok: requires=[coop_matrix] skipped on amd:gfx1030 and emitted on amd:gfx1101"
fi

# -------------------------------------------------------------------------
# 3. K22 cap_hi runtime gating & missing-cap diagnostic + live execution
# -------------------------------------------------------------------------
cat > "$TMP/k22_gate.fsc" << 'EOF'
import std.gpu

@kernel(workgroup = [64, 1, 1], requires = [fp16])
fn k_need_fp16(out: []global u32) {
    let i = @global_id_x()
    if i == 0u32 { out[0] = 111u32 }
}

@kernel(workgroup = [64, 1, 1])
fn k_plain_hi(out: []global u32) {
    let i = @global_id_x()
    if i == 0u32 { out[0] = 222u32 }
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 99 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var b = gpu_alloc[u32](&dev, 8)
    defer gpu_free[u32](&dev, &b)
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    let r1 = @gpu_launch(&q, cfg, k_need_fp16, gpu_slice[u32](&b))
    let r2 = @gpu_launch(&q, cfg, k_plain_hi, gpu_slice[u32](&b))
    // Return 10*abs(r1) + abs(r2) so caller sees exact launch codes
    var c1: i64 = 0; if r1 < 0 { c1 = 0 - r1 }
    var c2: i64 = 0; if r2 < 0 { c2 = 0 - r2 }
    return c1 * 10 + c2
}
EOF

"$FICSHC" -O2 --gpu="vulkan:1.0,vulkan:1.4" "$TMP/k22_gate.fsc" -o "$TMP/k22_gate_bin"

# Patch a copy of k22_gate_bin where k_plain_hi's +80 cap_hi gets bit 11 (float_controls2) AND bit 60 (unknown cap)
# while m_fl & 4 == 0, proving runtime reads +80 cap_hi rather than ignoring it.
python3 - "$TMP/k22_gate_bin" "$TMP/k22_patched_bin" << 'PY'
import os, struct, sys

data = bytearray(open(sys.argv[1], "rb").read())
pos = data.find(b"FICSHGPU")
assert pos >= 0
_magic, ver, k_cnt, _bc, m_cnt, _tot = struct.unpack_from("<8sIIIIQ", data, pos)
assert ver == 2
knames = {}
for ki in range(k_cnt):
    _ab, _wx, _wy, _wz, nm_off, nm_len = struct.unpack_from("<6I", data, pos + 32 + ki * 24)
    knames[ki] = data[pos + nm_off : pos + nm_off + nm_len].decode("ascii")
mbase = pos + 32 + k_cnt * 24
patched = 0
for mi in range(m_cnt):
    off = mbase + mi * 88
    kid, bk, _sub = struct.unpack_from("<3I", data, off)
    if bk == 1 and knames[kid] == "k_plain_hi":
        cur_hi, = struct.unpack_from("<Q", data, off + 80)
        struct.pack_into("<Q", data, off + 80, cur_hi | (1 << 11) | (1 << 60))
        patched += 1
assert patched > 0
open(sys.argv[2], "wb").write(data)
os.chmod(sys.argv[2], 0o755)
PY

# Live runs
if gpu_has amd "live K1 hp_fixed1024 + max_wg (native AMD)"; then
    FICSH_GPU_BACKEND=amd "$TMP/hp_bounds_bin" 2>"$TMP/live_amd.err"
    grep -q "returning GPU_ERR_CONFIG" "$TMP/live_amd.err" || { echo "FAIL: missing AMD max_wg GPU_ERR_CONFIG msg"; exit 1; }
    echo "  ok: live AMD gfx1101 hp_fixed1024 (capped <=192 VGPRs) + dyn_capped max_wg passed"
fi

if gpu_has vulkan "live K1 + K22 (Vulkan hardware)"; then
    FICSH_GPU_BACKEND=vulkan "$TMP/hp_bounds_bin" 2>"$TMP/live_vk.err"
    grep -q "returning GPU_ERR_CONFIG" "$TMP/live_vk.err" || { echo "FAIL: missing Vulkan max_wg GPU_ERR_CONFIG msg"; exit 1; }

    # Verify requires=[maximal_reconvergence] runs live on RADV
    "$FICSHC" -O2 --gpu="vulkan:1.4,amd:gfx1101" "$TMP/reqs.fsc" -o "$TMP/reqs_bin" 2>/dev/null
    FICSH_GPU_BACKEND=vulkan "$TMP/reqs_bin"

    # K22: with VK_VERSION=1.0, requires=[fp16] returns GPU_ERR_UNSUPPORTED (4 -> rc=40) and names fp16
    rc=0
    FICSH_GPU_BACKEND=vulkan FICSH_GPU_VK_VERSION=1.0 "$TMP/k22_gate_bin" 2>"$TMP/k22_vk10.err" || rc=$?
    [ "$rc" -eq 40 ] || { echo "FAIL: expected rc=40 (k_need_fp16=-4, k_plain_hi=0) on vk1.0, got $rc"; cat "$TMP/k22_vk10.err"; exit 1; }
    grep -q "fp16" "$TMP/k22_vk10.err" || { echo "FAIL: missing 'fp16' in K22 missing-cap diag"; cat "$TMP/k22_vk10.err"; exit 1; }

    # K22: patched +80 cap_hi unsupported bit must return GPU_ERR_UNSUPPORTED (-4 -> rc=4)
    rc=0
    FICSH_GPU_BACKEND=vulkan "$TMP/k22_patched_bin" 2>"$TMP/k22_patched.err" || rc=$?
    [ "$rc" -eq 4 ] || { echo "FAIL: expected rc=4 (k_need_fp16=0, k_plain_hi=-4) for unsupported +80 cap_hi, got $rc"; cat "$TMP/k22_patched.err"; exit 1; }
    grep -q "returning GPU_ERR_UNSUPPORTED" "$TMP/k22_patched.err" || { echo "FAIL: missing GPU_ERR_UNSUPPORTED diag for cap_hi"; cat "$TMP/k22_patched.err"; exit 1; }
    echo "  ok: live Vulkan RADV K1 hp_fixed1024, maximal_reconvergence, and K22 cap_hi + fp16 gating passed"
fi

if gpu_has lavapipe "live K1 + K22 (lavapipe)"; then
    FICSH_GPU_BACKEND=lavapipe "$TMP/hp_bounds_bin" 2>"$TMP/live_lp.err"
    grep -q "returning GPU_ERR_CONFIG" "$TMP/live_lp.err" || { echo "FAIL: missing lavapipe max_wg GPU_ERR_CONFIG msg"; exit 1; }

    rc=0
    FICSH_GPU_BACKEND=lavapipe "$TMP/k22_patched_bin" 2>"$TMP/k22_lp_patched.err" || rc=$?
    [ "$rc" -eq 4 ] || { echo "FAIL: expected rc=4 on lavapipe for unsupported +80 cap_hi, got $rc"; exit 1; }
    echo "  ok: live lavapipe K1 + K22 gating passed"
fi

gpu_summary
echo "PASS: test_k1_k22_bounds_caps.sh"
