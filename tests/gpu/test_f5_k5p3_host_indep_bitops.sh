#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# F5 & K5-P3 regression suite:
#   - Host-CPU-independent GPU lowering: default --cpu=baseline and cross-target --target=aarch64-linux
#     compile @fma, @popcnt, @lzcnt, @tzcnt, @bswap32, @bswap64 in @kernel and GPU-only plain helpers
#   - Host ELF --cpu=baseline ISA purity check passes even when GPU-only plain helpers use @fma/@popcnt
#   - Validated across spirv-val (vulkan:1.4 / 1.2), PTX output, all 20 ISA-simulated GPUs, and live GPUs

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

SRC="$WORK/bitops_fma.fsc"
cat > "$SRC" << 'EOF'
import std.gpu

// Plain helper reached ONLY from GPU @kernel: allowed to use @popcnt/@lzcnt/@tzcnt/@bswap*/@fma
// even under host --cpu=baseline, without poisoning host baseline ELF purity.
fn gpu_helper_mix(x: u64, x32: u32, fa: f32, fb: f32, fc: f32, out_mix: *global u64, out_fma: *global f32) {
    let p = @popcnt(x)
    let l = @lzcnt(x)
    let t = @tzcnt(x)
    let b32 = @bswap32(x32)
    *out_mix = (p & 0xFFu64) | ((l & 0xFFu64) << 8u64) | ((t & 0xFFu64) << 16u64) | ((b32 as u64) << 32u64)
    *out_fma = @fma(fa, fb, fc)
}

@kernel(workgroup = [64, 1, 1])
fn bitops_k(
    in64: []const global u64,
    in32: []const global u32,
    fa: []const global f32,
    fb: []const global f32,
    fc: []const global f32,
    out_pop: []global u64,
    out_lz:  []global u64,
    out_tz:  []global u64,
    out_b64: []global u64,
    out_b32: []global u32,
    out_mix: []global u64,
    out_fma: []global f32,
    n: u32
) {
    let i = @global_id_x()
    if i < n {
        let x = in64[i]
        let x32 = in32[i]
        out_pop[i] = @popcnt(x)
        out_lz[i]  = @lzcnt(x)
        out_tz[i]  = @tzcnt(x)
        out_b64[i] = @bswap64(x)
        out_b32[i] = @bswap32(x32)
        gpu_helper_mix(x, x32, fa[i], fb[i], fc[i], &out_mix[i], &out_fma[i])
    }
}

fn fill_inputs(in64: *u64, in32: *u32, fa: *f32, fb: *f32, fc: *f32) {
    in64[0]  = 0u64
    in64[1]  = 1u64
    in64[2]  = 1u64 << 31u64
    in64[3]  = 1u64 << 32u64
    in64[4]  = 1u64 << 63u64
    in64[5]  = 0xFFFFFFFFu64
    in64[6]  = 0xFFFFFFFF00000000u64
    in64[7]  = 0x0123456789ABCDEFu64
    in64[8]  = 0xFFFFFFFFFFFFFFFFu64
    in64[9]  = 0x8000000000000001u64
    in64[10] = 0x0000FFFF00FF0001u64

    in32[0]  = 0u32
    in32[1]  = 1u32
    in32[2]  = 0x12345678u32
    in32[3]  = 0x00FF00FFu32
    in32[4]  = 0x80000001u32
    in32[5]  = 0xABCDEF01u32
    in32[6]  = 0x0F1E2D3Cu32
    in32[7]  = 0x89ABCDEFu32
    in32[8]  = 0xFFFFFFFFu32
    in32[9]  = 0x00000080u32
    in32[10] = 0xDEAD1234u32

    for i in 0..11 {
        fa[i] = (i as f32) + 1.5f32
        fb[i] = 2.5f32
        fc[i] = -3.0f32
    }
}

fn ref_popcnt(x: u64) -> u64 {
    var v = x
    var c: u64 = 0u64
    while v != 0u64 { c += v & 1u64; v = v >> 1u64 }
    return c
}
fn ref_lzcnt(x: u64) -> u64 {
    if x == 0u64 { return 64u64 }
    var c: u64 = 0u64
    var b: i64 = 63
    while b >= 0 {
        if ((x >> (b as u64)) & 1u64) != 0u64 { return c }
        c += 1u64
        b -= 1
    }
    return 64u64
}
fn ref_tzcnt(x: u64) -> u64 {
    if x == 0u64 { return 64u64 }
    var c: u64 = 0u64
    var b: i64 = 0
    while b < 64 {
        if ((x >> (b as u64)) & 1u64) != 0u64 { return c }
        c += 1u64
        b += 1
    }
    return 64u64
}
fn ref_bswap32(x: u32) -> u32 {
    return ((x & 0xFFu32) << 24u32) | ((x & 0xFF00u32) << 8u32) |
           ((x >> 8u32) & 0xFF00u32) | ((x >> 24u32) & 0xFFu32)
}
fn ref_bswap64(x: u64) -> u64 {
    var r: u64 = 0u64
    var k: i64 = 0
    while k < 8 {
        let b = (x >> ((k * 8) as u64)) & 0xFFu64
        r = r | (b << (((7 - k) * 8) as u64))
        k += 1
    }
    return r
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 0 }
    var rc: i64 = 0
    var q = gpu_queue(&dev)
    let N: i64 = 11

    var h_in64: [11]u64; var h_in32: [11]u32
    var h_fa: [11]f32; var h_fb: [11]f32; var h_fc: [11]f32
    fill_inputs(&h_in64[0], &h_in32[0], &h_fa[0], &h_fb[0], &h_fc[0])

    var h_pop: [11]u64; var h_lz: [11]u64; var h_tz: [11]u64
    var h_b64: [11]u64; var h_b32: [11]u32; var h_mix: [11]u64; var h_fma: [11]f32

    var d_in64 = gpu_alloc[u64](&dev, N); var d_in32 = gpu_alloc[u32](&dev, N)
    var d_fa = gpu_alloc[f32](&dev, N);   var d_fb = gpu_alloc[f32](&dev, N); var d_fc = gpu_alloc[f32](&dev, N)
    var d_pop = gpu_alloc[u64](&dev, N);  var d_lz = gpu_alloc[u64](&dev, N); var d_tz = gpu_alloc[u64](&dev, N)
    var d_b64 = gpu_alloc[u64](&dev, N);  var d_b32 = gpu_alloc[u32](&dev, N); var d_mix = gpu_alloc[u64](&dev, N)
    var d_fma = gpu_alloc[f32](&dev, N)

    if gpu_upload[u64](&q, &d_in64, h_in64[0..11]) != GPU_OK { rc = 10 }
    if rc == 0 && gpu_upload[u32](&q, &d_in32, h_in32[0..11]) != GPU_OK { rc = 11 }
    if rc == 0 && gpu_upload[f32](&q, &d_fa, h_fa[0..11]) != GPU_OK { rc = 12 }
    if rc == 0 && gpu_upload[f32](&q, &d_fb, h_fb[0..11]) != GPU_OK { rc = 13 }
    if rc == 0 && gpu_upload[f32](&q, &d_fc, h_fc[0..11]) != GPU_OK { rc = 14 }

    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    if rc == 0 && @gpu_launch(&q, cfg, bitops_k,
        gpu_slice[u64](&d_in64), gpu_slice[u32](&d_in32), gpu_slice[f32](&d_fa), gpu_slice[f32](&d_fb), gpu_slice[f32](&d_fc),
        gpu_slice[u64](&d_pop), gpu_slice[u64](&d_lz), gpu_slice[u64](&d_tz),
        gpu_slice[u64](&d_b64), gpu_slice[u32](&d_b32), gpu_slice[u64](&d_mix), gpu_slice[f32](&d_fma), 11u32) != GPU_OK { rc = 15 }

    if rc == 0 && gpu_download[u64](&q, h_pop[0..11], &d_pop) != GPU_OK { rc = 16 }
    if rc == 0 && gpu_download[u64](&q, h_lz[0..11], &d_lz) != GPU_OK { rc = 17 }
    if rc == 0 && gpu_download[u64](&q, h_tz[0..11], &d_tz) != GPU_OK { rc = 18 }
    if rc == 0 && gpu_download[u64](&q, h_b64[0..11], &d_b64) != GPU_OK { rc = 19 }
    if rc == 0 && gpu_download[u32](&q, h_b32[0..11], &d_b32) != GPU_OK { rc = 20 }
    if rc == 0 && gpu_download[u64](&q, h_mix[0..11], &d_mix) != GPU_OK { rc = 21 }
    if rc == 0 && gpu_download[f32](&q, h_fma[0..11], &d_fma) != GPU_OK { rc = 22 }

    if rc == 0 {
        for i in 0..11 {
            let p = ref_popcnt(h_in64[i]); let l = ref_lzcnt(h_in64[i]); let t = ref_tzcnt(h_in64[i])
            let b32 = ref_bswap32(h_in32[i]); let b64 = ref_bswap64(h_in64[i])
            let mix = (p & 0xFFu64) | ((l & 0xFFu64) << 8u64) | ((t & 0xFFu64) << 16u64) | ((b32 as u64) << 32u64)
            let f_exp = h_fa[i] * h_fb[i] + h_fc[i]
            if h_pop[i] != p { rc = 30; break }
            if h_lz[i]  != l { rc = 31; break }
            if h_tz[i]  != t { rc = 32; break }
            if h_b64[i] != b64 { rc = 33; break }
            if h_b32[i] != b32 { rc = 34; break }
            if h_mix[i] != mix { rc = 35; break }
            if h_fma[i] != f_exp { rc = 36; break }
        }
    }

    gpu_free[u64](&dev, &d_in64); gpu_free[u32](&dev, &d_in32)
    gpu_free[f32](&dev, &d_fa);   gpu_free[f32](&dev, &d_fb); gpu_free[f32](&dev, &d_fc)
    gpu_free[u64](&dev, &d_pop);  gpu_free[u64](&dev, &d_lz); gpu_free[u64](&dev, &d_tz)
    gpu_free[u64](&dev, &d_b64);  gpu_free[u32](&dev, &d_b32); gpu_free[u64](&dev, &d_mix)
    gpu_free[f32](&dev, &d_fma)
    gpu_shutdown(&dev)
    return rc
}
EOF

# 1. Host-CPU independence: default --cpu=baseline and cross-target aarch64-linux compile cleanly
"$FICSHC" -O2 -I "$ROOT" --cpu=baseline --gpu=vulkan:1.4,amd:gfx1101,nvidia:sm_89,nvidia-ptx:sm_89 --check "$SRC"
"$FICSHC" -O2 -I "$ROOT" --target=aarch64-linux --cpu=baseline --gpu=vulkan:1.4,amd:gfx1101,nvidia:sm_89 --check "$SRC"
echo "  ok: bitops + @fma in @kernel and GPU-only plain helper compile under --cpu=baseline and cross-target aarch64-linux"

# 2. Uncalled plain helper using @popcnt must still be rejected on --cpu=baseline
cat > "$WORK/uncalled_pop.fsc" << 'EOF'
import std.gpu
fn unused_pop(x: u64) -> u64 { return @popcnt(x) }
@kernel(workgroup = [32, 1, 1])
fn k(o: []global u64, n: u32) { let i = @global_id_x(); if i < n { o[i] = 1u64 } }
fn main() -> i64 { return 0 }
EOF
if "$FICSHC" -O2 -I "$ROOT" --cpu=baseline --gpu=vulkan:1.4 --check "$WORK/uncalled_pop.fsc" 2>"$WORK/upop.err"; then
    echo "FAIL: uncalled @popcnt helper compiled unexpectedly under --cpu=baseline" >&2; exit 1
fi
grep -qF "@popcnt requires POPCNT" "$WORK/upop.err"
echo "  ok: uncalled host plain helper with @popcnt rejected under --cpu=baseline"

# 3. SPIR-V validation on vulkan:1.4 and vulkan:1.2
if gpu_tool spirv "spirv-val for K5-P3 bitops"; then
    for vk in 1.4 1.2; do
        edir="$WORK/spv_${vk}"
        mkdir -p "$edir"
        "$FICSHC" -O2 -I "$ROOT" --cpu=baseline "--gpu=vulkan:$vk" --gpu-emit-only "--gpu-emit-dir=$edir" "$SRC"
        spv_file="$(ls "$edir"/*.spv | head -n1)"
        spirv-val --target-env "vulkan${vk}" "$spv_file"
    done
    echo "  ok: spirv-val validated vulkan:1.4 and vulkan:1.2 SPIR-V (OpBitCount u32 split + FindUMsb/FindILsb)"
fi

# 4. PTX instruction emission check
mkdir -p "$WORK/ptx_dir"
"$FICSHC" -O2 -I "$ROOT" --cpu=baseline --gpu=nvidia-ptx:sm_89 --gpu-emit-only "--gpu-emit-dir=$WORK/ptx_dir" "$SRC"
ptx_file="$(ls "$WORK/ptx_dir"/*.ptx | head -n1)"
python3 "$ROOT/tools/verify_nv_cubin.py" --ptx --expect-sm 89 "$ptx_file" >/dev/null
for ins in "popc.b64" "clz.b64" "brev.b64" "prmt.b32" "fma.rn.f32"; do
    grep -qF "$ins" "$ptx_file" || { echo "FAIL: missing $ins in $ptx_file" >&2; exit 1; }
done
echo "  ok: PTX emitted popc.b64, clz.b64, brev.b64, prmt.b32, fma.rn.f32"

# 5. 20-target ISA simulation sweep (all 11 AMD + all 9 NVIDIA targets, all edge inputs)
python3 -I - "$ROOT" "$FICSHC" "$SRC" "$WORK" << 'PY'
import os, struct, sys
root, ficshc, src, work = sys.argv[1:5]
sys.path.insert(0, os.path.join(root, "tools"))
import run_gpu_isa_sim as R

IN64 = [
    0, 1, 1 << 31, 1 << 32, 1 << 63,
    0xFFFFFFFF, 0xFFFFFFFF00000000, 0x0123456789ABCDEF,
    0xFFFFFFFFFFFFFFFF, 0x8000000000000001, 0x0000FFFF00FF0001,
]
IN32 = [
    0, 1, 0x12345678, 0x00FF00FF, 0x80000001, 0xABCDEF01,
    0x0F1E2D3C, 0x89ABCDEF, 0xFFFFFFFF, 0x00000080, 0xDEAD1234,
]
FA = [i + 1.5 for i in range(11)]
FB = [2.5] * 11
FC = [-3.0] * 11

def ref_lz(x):
    return 64 if x == 0 else 64 - x.bit_length()
def ref_tz(x):
    return 64 if x == 0 else (x & -x).bit_length() - 1
def ref_b32(x):
    return int.from_bytes(x.to_bytes(4, "little"), "big")
def ref_b64(x):
    return int.from_bytes(x.to_bytes(8, "little"), "big")

exp_pop = [x.bit_count() for x in IN64]
exp_lz  = [ref_lz(x) for x in IN64]
exp_tz  = [ref_tz(x) for x in IN64]
exp_b64 = [ref_b64(x) for x in IN64]
exp_b32 = [ref_b32(x) for x in IN32]
exp_mix = [(exp_pop[i] & 0xFF) | ((exp_lz[i] & 0xFF) << 8) | ((exp_tz[i] & 0xFF) << 16) | (exp_b32[i] << 32) for i in range(11)]
exp_fma = [FA[i] * FB[i] + FC[i] for i in range(11)]

b_in64 = struct.pack("<11Q", *IN64)
b_in32 = struct.pack("<11I", *IN32)
b_fa = struct.pack("<11f", *FA); b_fb = struct.pack("<11f", *FB); b_fc = struct.pack("<11f", *FC)

for backend, tgts in (("amd", R.AMD_TARGETS), ("nvidia", R.NVIDIA_TARGETS)):
    for tgt in tgts:
        b = R.compile_gpu(ficshc, f"{backend}:{tgt}", src, os.path.join(work, f"sim_{backend}_{tgt}"))
        mem = R.make_mem(backend)
        p_i64 = mem.alloc(88, b_in64, tag="i64"); p_i32 = mem.alloc(44, b_in32, tag="i32")
        p_fa = mem.alloc(44, b_fa, tag="fa"); p_fb = mem.alloc(44, b_fb, tag="fb"); p_fc = mem.alloc(44, b_fc, tag="fc")
        p_pop = mem.alloc(88, b"\0" * 88, tag="pop"); p_lz = mem.alloc(88, b"\0" * 88, tag="lz"); p_tz = mem.alloc(88, b"\0" * 88, tag="tz")
        p_b64 = mem.alloc(88, b"\0" * 88, tag="b64"); p_b32 = mem.alloc(44, b"\0" * 44, tag="b32"); p_mix = mem.alloc(88, b"\0" * 88, tag="mix")
        p_fma = mem.alloc(44, b"\0" * 44, tag="fma"); trap = mem.alloc(64, b"\0" * 64, tag="trap")
        args = (R.pack_slice(p_i64, 11) + R.pack_slice(p_i32, 11) +
                R.pack_slice(p_fa, 11) + R.pack_slice(p_fb, 11) + R.pack_slice(p_fc, 11) +
                R.pack_slice(p_pop, 11) + R.pack_slice(p_lz, 11) + R.pack_slice(p_tz, 11) +
                R.pack_slice(p_b64, 11) + R.pack_slice(p_b32, 11) + R.pack_slice(p_mix, 11) +
                R.pack_slice(p_fma, 11) + struct.pack("<I", 11))
        R.run_bin(backend, b, "bitops_k", (1, 1, 1), (64, 1, 1), mem, args, trap_addr=trap, has_traps=True)
        got_pop = list(struct.unpack("<11Q", mem.read_bytes(p_pop, 88)))
        got_lz  = list(struct.unpack("<11Q", mem.read_bytes(p_lz, 88)))
        got_tz  = list(struct.unpack("<11Q", mem.read_bytes(p_tz, 88)))
        got_b64 = list(struct.unpack("<11Q", mem.read_bytes(p_b64, 88)))
        got_b32 = list(struct.unpack("<11I", mem.read_bytes(p_b32, 44)))
        got_mix = list(struct.unpack("<11Q", mem.read_bytes(p_mix, 88)))
        got_fma = list(struct.unpack("<11f", mem.read_bytes(p_fma, 44)))
        assert got_pop == exp_pop, f"{backend}:{tgt} pop: {got_pop} != {exp_pop}"
        assert got_lz  == exp_lz,  f"{backend}:{tgt} lz: {got_lz} != {exp_lz}"
        assert got_tz  == exp_tz,  f"{backend}:{tgt} tz: {got_tz} != {exp_tz}"
        assert got_b64 == exp_b64, f"{backend}:{tgt} b64: {got_b64} != {exp_b64}"
        assert got_b32 == exp_b32, f"{backend}:{tgt} b32: {got_b32} != {exp_b32}"
        assert got_mix == exp_mix, f"{backend}:{tgt} mix: {got_mix} != {exp_mix}"
        assert got_fma == exp_fma, f"{backend}:{tgt} fma: {got_fma} != {exp_fma}"
print("  ok: all 20 ISA-simulated GPU targets passed @popcnt/@lzcnt/@tzcnt/@bswap32/@bswap64/@fma edge suite")
PY

# 6. Host --cpu=baseline ELF ISA purity check + live execution
"$FICSHC" -O2 -I "$ROOT" --cpu=baseline --gpu=vulkan:1.2,vulkan:1.4,amd:gfx1101 "$SRC" -o "$WORK/bitops_bin"
python3 "$ROOT/tests/tools/audit_binaries.py" --x64-baseline "$WORK/bitops_bin"
echo "  ok: host --cpu=baseline binary passed audit_binaries --x64-baseline (GPU-only plain helper did not leak)"

"$WORK/bitops_bin"
for pair in "amd:native AMD" "vulkan:Vulkan hardware" "lavapipe:lavapipe"; do
    bk="${pair%%:*}"; nm="${pair#*:}"
    if gpu_has "$bk" "live K5-P3 bitops ($nm)"; then
        FICSH_GPU_BACKEND="$bk" "$WORK/bitops_bin"
        if [ "$bk" = "vulkan" ] || [ "$bk" = "lavapipe" ]; then
            FICSH_GPU_BACKEND="$bk" FICSH_GPU_VK_VERSION=1.2 "$WORK/bitops_bin"
        fi
        echo "  ok: live K5-P3 bitops + @fma passed on $nm ($bk)"
    fi
done

gpu_summary
