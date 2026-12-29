#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# K16 regression suite:
#   - All pure & domain-adapted std.math functions compile & execute cleanly inside @kernel:
#     min_i64, max_i64, abs_i64, clamp_f32, clamp_f64, floor_f64, abs_f32, abs_f64, sin_f64, cos_f64
#   - Edge inputs: -0.0, +0.0, -3.5, MATH_PI/2, MATH_PI, 1.0e8 (Payne-Hanek), -1.0e8, NaN, +inf, -inf
#   - Verified across spirv-val (vulkan:1.4, vulkan:1.2), ISA simulator (AMD + NVIDIA), and live GPUs

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

SRC="$WORK/k16_math.fsc"
cat > "$SRC" << 'EOF'
import std.gpu
import std.math

union Bits64 { f: f64, u: u64 }
union Bits32 { f: f32, u: u32 }

fn f64_from_bits(u: u64) -> f64 { var b: Bits64; b.u = u; return b.f }
fn f64_to_bits(f: f64) -> u64 { var b: Bits64; b.f = f; return b.u }
fn f32_from_bits(u: u32) -> f32 { var b: Bits32; b.u = u; return b.f }
fn f32_to_bits(f: f32) -> u32 { var b: Bits32; b.f = f; return b.u }

@kernel(workgroup = [64, 1, 1])
fn math_k(
    in_f64:    []const global f64,
    in_f32:    []const global f32,
    in_i64:    []const global i64,
    out_abs64: []global f64,
    out_sin64: []global f64,
    out_cos64: []global f64,
    out_flr64: []global f64,
    out_clp64: []global f64,
    out_abs32: []global f32,
    out_clp32: []global f32,
    out_i64:   []global i64,
    n: u32
) {
    let i = @global_id_x()
    if i < n {
        let x = in_f64[i]
        out_abs64[i] = abs_f64(x)
        out_sin64[i] = sin_f64(x)
        out_cos64[i] = cos_f64(x)
        out_flr64[i] = floor_f64(x)
        out_clp64[i] = clamp_f64(x, -2.0, 2.0)

        let y = in_f32[i]
        out_abs32[i] = abs_f32(y)
        out_clp32[i] = clamp_f32(y, -2.0f32, 2.0f32)

        let v = in_i64[i]
        out_i64[i] = abs_i64(min_i64(max_i64(v, -10), 10))
    }
}

@kernel(workgroup = [64, 1, 1])
fn math_loop_k(in_f64: []const global f64, out_sum: []global f64, n: u32) {
    let i = @global_id_x()
    if i < n {
        var acc: f64 = 0.0
        for step in 0..3 {
            let v = in_f64[i] + (step as f64)
            acc = acc + sin_f64(v) + cos_f64(v)
        }
        out_sum[i] = acc
    }
}

@kernel(workgroup = [64, 1, 1])
fn early_ret_k(in_f64: []const global f64, out_er: []global f64, n: u32) {
    let i = @global_id_x()
    if i < n {
        let x = in_f64[i]
        if x < 0.0 {
            if x < -10.0 {
                out_er[i] = -1.0
                return
            }
        }
        out_er[i] = x + 1.0
    }
}

fn fill_inputs(in_f64: *f64, in_f32: *f32, in_i64: *i64) {
    in_f64[0] = f64_from_bits(0x8000000000000000u64) // -0.0
    in_f64[1] = 0.0
    in_f64[2] = -3.5
    in_f64[3] = MATH_HALF_PI
    in_f64[4] = MATH_PI
    in_f64[5] = 1.0e8
    in_f64[6] = -1.0e8
    in_f64[7] = f64_from_bits(0x7FF8000000000000u64) // NaN
    in_f64[8] = f64_from_bits(0x7FF0000000000000u64) // +inf
    in_f64[9] = f64_from_bits(0xFFF0000000000000u64) // -inf

    in_f32[0] = f32_from_bits(0x80000000u32) // -0.0f32
    in_f32[1] = 0.0f32
    in_f32[2] = -3.5f32
    in_f32[3] = 1.25f32
    in_f32[4] = -0.25f32
    in_f32[5] = 100.0f32
    in_f32[6] = -100.0f32
    in_f32[7] = f32_from_bits(0x7FC00000u32) // NaN
    in_f32[8] = f32_from_bits(0x7F800000u32) // +inf
    in_f32[9] = f32_from_bits(0xFF800000u32) // -inf

    in_i64[0] = -42; in_i64[1] = 42; in_i64[2] = -7; in_i64[3] = 7; in_i64[4] = 0
    in_i64[5] = -10; in_i64[6] = 10; in_i64[7] = -1; in_i64[8] = 1; in_i64[9] = -999
}

fn check_f64_near(got: f64, exp: f64) -> bool {
    let gb = f64_to_bits(got)
    let eb = f64_to_bits(exp)
    if (eb & 0x7FFFFFFFFFFFFFFFu64) > 0x7FF0000000000000u64 {
        return (gb & 0x7FFFFFFFFFFFFFFFu64) > 0x7FF0000000000000u64
    }
    if eb == 0x7FF0000000000000u64 || eb == 0xFFF0000000000000u64 { return gb == eb }
    if got == 0.0 && exp == 0.0 { return gb == eb }
    if gb >= eb { return (gb - eb) <= 2u64 }
    return (eb - gb) <= 2u64
}

fn check_f32_exact(got: f32, exp: f32) -> bool {
    let gb = f32_to_bits(got)
    let eb = f32_to_bits(exp)
    if (eb & 0x7FFFFFFFu32) > 0x7F800000u32 { return (gb & 0x7FFFFFFFu32) > 0x7F800000u32 }
    return gb == eb
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 0 }
    var rc: i64 = 0
    var q = gpu_queue(&dev)
    let N: i64 = 10

    var h_f64: [10]f64; var h_f32: [10]f32; var h_i64: [10]i64
    fill_inputs(&h_f64[0], &h_f32[0], &h_i64[0])

    var g_abs64: [10]f64; var g_sin64: [10]f64; var g_cos64: [10]f64; var g_flr64: [10]f64; var g_clp64: [10]f64
    var g_loop64: [10]f64; var g_er64: [10]f64
    var g_abs32: [10]f32; var g_clp32: [10]f32; var g_i64: [10]i64

    var d_in64 = gpu_alloc[f64](&dev, N); var d_in32 = gpu_alloc[f32](&dev, N); var d_ini64 = gpu_alloc[i64](&dev, N)
    var d_abs64 = gpu_alloc[f64](&dev, N); var d_sin64 = gpu_alloc[f64](&dev, N); var d_cos64 = gpu_alloc[f64](&dev, N)
    var d_flr64 = gpu_alloc[f64](&dev, N); var d_clp64 = gpu_alloc[f64](&dev, N)
    var d_loop64 = gpu_alloc[f64](&dev, N); var d_er64 = gpu_alloc[f64](&dev, N)
    var d_abs32 = gpu_alloc[f32](&dev, N); var d_clp32 = gpu_alloc[f32](&dev, N); var d_oi64 = gpu_alloc[i64](&dev, N)

    if gpu_upload[f64](&q, &d_in64, h_f64[0..10]) != GPU_OK { rc = 10 }
    if rc == 0 && gpu_upload[f32](&q, &d_in32, h_f32[0..10]) != GPU_OK { rc = 11 }
    if rc == 0 && gpu_upload[i64](&q, &d_ini64, h_i64[0..10]) != GPU_OK { rc = 12 }

    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    if rc == 0 && @gpu_launch(&q, cfg, math_k,
        gpu_const_slice[f64](&d_in64), gpu_const_slice[f32](&d_in32), gpu_const_slice[i64](&d_ini64),
        gpu_slice[f64](&d_abs64), gpu_slice[f64](&d_sin64), gpu_slice[f64](&d_cos64),
        gpu_slice[f64](&d_flr64), gpu_slice[f64](&d_clp64),
        gpu_slice[f32](&d_abs32), gpu_slice[f32](&d_clp32), gpu_slice[i64](&d_oi64), 10u32) != GPU_OK { rc = 13 }
    if rc == 0 && @gpu_launch(&q, cfg, math_loop_k,
        gpu_const_slice[f64](&d_in64), gpu_slice[f64](&d_loop64), 10u32) != GPU_OK { rc = 22 }
    if rc == 0 && @gpu_launch(&q, cfg, early_ret_k,
        gpu_const_slice[f64](&d_in64), gpu_slice[f64](&d_er64), 10u32) != GPU_OK { rc = 23 }

    if rc == 0 && gpu_download[f64](&q, g_abs64[0..10], &d_abs64) != GPU_OK { rc = 14 }
    if rc == 0 && gpu_download[f64](&q, g_sin64[0..10], &d_sin64) != GPU_OK { rc = 15 }
    if rc == 0 && gpu_download[f64](&q, g_cos64[0..10], &d_cos64) != GPU_OK { rc = 16 }
    if rc == 0 && gpu_download[f64](&q, g_flr64[0..10], &d_flr64) != GPU_OK { rc = 17 }
    if rc == 0 && gpu_download[f64](&q, g_clp64[0..10], &d_clp64) != GPU_OK { rc = 18 }
    if rc == 0 && gpu_download[f64](&q, g_loop64[0..10], &d_loop64) != GPU_OK { rc = 24 }
    if rc == 0 && gpu_download[f64](&q, g_er64[0..10], &d_er64) != GPU_OK { rc = 25 }
    if rc == 0 && gpu_download[f32](&q, g_abs32[0..10], &d_abs32) != GPU_OK { rc = 19 }
    if rc == 0 && gpu_download[f32](&q, g_clp32[0..10], &d_clp32) != GPU_OK { rc = 20 }
    if rc == 0 && gpu_download[i64](&q, g_i64[0..10], &d_oi64) != GPU_OK { rc = 21 }

    if rc == 0 {
        for i in 0..10 {
            let ea64 = abs_f64(h_f64[i])
            if (f64_to_bits(ea64) & 0x7FFFFFFFFFFFFFFFu64) <= 0x7FF0000000000000u64 {
                if f64_to_bits(g_abs64[i]) != f64_to_bits(ea64) { rc = 30; break }
            }
            if !check_f64_near(g_sin64[i], sin_f64(h_f64[i])) { rc = 31; break }
            if !check_f64_near(g_cos64[i], cos_f64(h_f64[i])) { rc = 32; break }
            if !check_f64_near(g_flr64[i], floor_f64(h_f64[i])) { rc = 33; break }
            if !check_f64_near(g_clp64[i], clamp_f64(h_f64[i], -2.0, 2.0)) { rc = 34; break }
            if !check_f32_exact(g_abs32[i], abs_f32(h_f32[i])) { rc = 35; break }
            if !check_f32_exact(g_clp32[i], clamp_f32(h_f32[i], -2.0f32, 2.0f32)) { rc = 36; break }
            let ei = abs_i64(min_i64(max_i64(h_i64[i], -10), 10))
            if g_i64[i] != ei { rc = 37; break }
            var eloop: f64 = 0.0
            for step in 0..3 {
                let v = h_f64[i] + (step as f64)
                eloop = eloop + sin_f64(v) + cos_f64(v)
            }
            let e_eb = f64_to_bits(eloop)
            if (e_eb & 0x7FFFFFFFFFFFFFFFu64) > 0x7FF0000000000000u64 {
                if (f64_to_bits(g_loop64[i]) & 0x7FFFFFFFFFFFFFFFu64) <= 0x7FF0000000000000u64 { rc = 38; break }
            } else {
                let dl = abs_f64(g_loop64[i] - eloop)
                if !(dl <= 1.0e-12 || (eloop != 0.0 && dl <= abs_f64(eloop) * 1.0e-14)) { rc = 38; break }
            }
            var eer = h_f64[i] + 1.0
            if h_f64[i] < -10.0 { eer = -1.0 }
            if (f64_to_bits(eer) & 0x7FFFFFFFFFFFFFFFu64) > 0x7FF0000000000000u64 {
                if (f64_to_bits(g_er64[i]) & 0x7FFFFFFFFFFFFFFFu64) <= 0x7FF0000000000000u64 { rc = 39; break }
            } else if g_er64[i] != eer { rc = 39; break }
        }
    }

    gpu_free[f64](&dev, &d_in64); gpu_free[f32](&dev, &d_in32); gpu_free[i64](&dev, &d_ini64)
    gpu_free[f64](&dev, &d_abs64); gpu_free[f64](&dev, &d_sin64); gpu_free[f64](&dev, &d_cos64)
    gpu_free[f64](&dev, &d_flr64); gpu_free[f64](&dev, &d_clp64)
    gpu_free[f64](&dev, &d_loop64); gpu_free[f64](&dev, &d_er64)
    gpu_free[f32](&dev, &d_abs32); gpu_free[f32](&dev, &d_clp32); gpu_free[i64](&dev, &d_oi64)
    gpu_shutdown(&dev)
    return rc
}
EOF

# 1. Check & SPIR-V validation
for mode in --memory=fast --memory=off; do
    "$FICSHC" -O2 -I "$ROOT" "$mode" --gpu=vulkan:1.4,amd:gfx1101,nvidia:sm_89 --check "$SRC"
done
echo "  ok: std.math GPU functions pass --check in --memory=fast and --memory=off"

if gpu_tool spirv "spirv-val for K16 std.math"; then
    for vk in 1.4 1.2; do
        edir="$WORK/spv_${vk}"
        mkdir -p "$edir"
        "$FICSHC" -O2 -I "$ROOT" "--gpu=vulkan:$vk" --gpu-emit-only "--gpu-emit-dir=$edir" "$SRC"
        spv_file="$(ls "$edir"/*.spv | head -n1)"
        for spv_file in "$edir"/*.spv; do
            spirv-val --target-env "vulkan${vk}" "$spv_file"
        done
    done
    echo "  ok: spirv-val validated vulkan:1.4 and vulkan:1.2 SPIR-V for K16 std.math"
fi

# 2. ISA simulation across AMD & NVIDIA
python3 -I - "$ROOT" "$FICSHC" "$SRC" "$WORK" << 'PY'
import math, os, struct, sys
root, ficshc, src, work = sys.argv[1:5]
sys.path.insert(0, os.path.join(root, "tools"))
import run_gpu_isa_sim as R

u64_f = lambda u: struct.unpack("<d", struct.pack("<Q", u))[0]
f_u64 = lambda f: struct.unpack("<Q", struct.pack("<d", f))[0]
u32_f = lambda u: struct.unpack("<f", struct.pack("<I", u))[0]
f_u32 = lambda f: struct.unpack("<I", struct.pack("<f", f))[0]

IN64 = [-0.0, 0.0, -3.5, math.pi / 2.0, math.pi, 1.0e8, -1.0e8, u64_f(0x7FF8000000000000), float("inf"), float("-inf")]
IN32 = [u32_f(0x80000000), 0.0, -3.5, 1.25, -0.25, 100.0, -100.0, u32_f(0x7FC00000), float("inf"), float("-inf")]
INI64 = [-42, 42, -7, 7, 0, -10, 10, -1, 1, -999]

b64 = struct.pack("<10d", *IN64)
b32 = struct.pack("<10f", *IN32)
bi64 = struct.pack("<10q", *INI64)

def assert_f64_near(got, exp, tag):
    if math.isnan(exp):
        assert math.isnan(got), f"{tag}: expected NaN, got {got}"
    elif math.isinf(exp):
        assert got == exp, f"{tag}: expected {exp}, got {got}"
    elif exp == 0.0:
        assert f_u64(got) == f_u64(exp), f"{tag}: zero sign mismatch {f_u64(got):#x} != {f_u64(exp):#x}"
    else:
        assert abs(got - exp) <= 4.0 * math.ulp(exp), f"{tag}: {got} vs {exp}"

for backend, tgt in (("amd", "gfx1101"), ("amd", "gfx942"), ("nvidia", "sm_89")):
    b = R.compile_gpu(ficshc, f"{backend}:{tgt}", src, os.path.join(work, f"sim_{backend}_{tgt}"))
    mem = R.make_mem(backend)
    p_i64f = mem.alloc(80, b64, tag="i64f"); p_i32f = mem.alloc(40, b32, tag="i32f"); p_i64i = mem.alloc(80, bi64, tag="i64i")
    p_a64 = mem.alloc(80, b"\0"*80, tag="a64"); p_s64 = mem.alloc(80, b"\0"*80, tag="s64"); p_c64 = mem.alloc(80, b"\0"*80, tag="c64")
    p_flr = mem.alloc(80, b"\0"*80, tag="flr"); p_cl64 = mem.alloc(80, b"\0"*80, tag="cl64")
    p_a32 = mem.alloc(40, b"\0"*40, tag="a32"); p_cl32 = mem.alloc(40, b"\0"*40, tag="cl32"); p_oi = mem.alloc(80, b"\0"*80, tag="oi")
    trap = mem.alloc(64, b"\0"*64, tag="trap")
    args = (R.pack_slice(p_i64f, 10) + R.pack_slice(p_i32f, 10) + R.pack_slice(p_i64i, 10) +
            R.pack_slice(p_a64, 10) + R.pack_slice(p_s64, 10) + R.pack_slice(p_c64, 10) +
            R.pack_slice(p_flr, 10) + R.pack_slice(p_cl64, 10) +
            R.pack_slice(p_a32, 10) + R.pack_slice(p_cl32, 10) + R.pack_slice(p_oi, 10) + struct.pack("<I", 10))
    R.run_bin(backend, b, "math_k", (1, 1, 1), (64, 1, 1), mem, args, trap_addr=trap, has_traps=True)
    ga64 = struct.unpack("<10d", mem.read_bytes(p_a64, 80))
    gs64 = struct.unpack("<10d", mem.read_bytes(p_s64, 80))
    gc64 = struct.unpack("<10d", mem.read_bytes(p_c64, 80))
    gflr = struct.unpack("<10d", mem.read_bytes(p_flr, 80))
    gcl64 = struct.unpack("<10d", mem.read_bytes(p_cl64, 80))
    ga32 = struct.unpack("<10I", mem.read_bytes(p_a32, 40))
    gcl32 = struct.unpack("<10f", mem.read_bytes(p_cl32, 40))
    goi = list(struct.unpack("<10q", mem.read_bytes(p_oi, 80)))
    for i in range(10):
        x = IN64[i]
        if not math.isnan(x):
            assert f_u64(ga64[i]) == f_u64(math.fabs(x)), f"{tgt} abs64[{i}]"
        else:
            assert math.isnan(ga64[i])
        assert_f64_near(gs64[i], float("nan") if math.isnan(x) or math.isinf(x) else math.sin(x), f"{tgt} sin64[{i}]")
        assert_f64_near(gc64[i], float("nan") if math.isnan(x) or math.isinf(x) else math.cos(x), f"{tgt} cos64[{i}]")
        assert_f64_near(gflr[i], x if math.isnan(x) or math.isinf(x) or x == 0 else math.floor(x), f"{tgt} floor64[{i}]")
        y = IN32[i]
        if not math.isnan(y):
            assert ga32[i] == f_u32(math.fabs(y)), f"{tgt} abs32[{i}]"
        assert goi[i] == abs(min(max(INI64[i], -10), 10))

    p_loop = mem.alloc(80, b"\0"*80, tag="loop")
    R.run_bin(backend, b, "math_loop_k", (1, 1, 1), (64, 1, 1), mem,
              R.pack_slice(p_i64f, 10) + R.pack_slice(p_loop, 10) + struct.pack("<I", 10),
              trap_addr=trap, has_traps=True)
    gloop = struct.unpack("<10d", mem.read_bytes(p_loop, 80))
    for i in range(10):
        x = IN64[i]
        if math.isnan(x) or math.isinf(x):
            assert math.isnan(gloop[i]), f"{tgt} loop[{i}]"
        else:
            exp_l = sum(math.sin(x + s) + math.cos(x + s) for s in range(3))
            assert abs(gloop[i] - exp_l) <= 1.0e-12 or abs(gloop[i] - exp_l) <= abs(exp_l) * 1.0e-14, f"{tgt} loop[{i}]: {gloop[i]} vs {exp_l}"

    p_er = mem.alloc(80, b"\0"*80, tag="er")
    R.run_bin(backend, b, "early_ret_k", (1, 1, 1), (64, 1, 1), mem,
              R.pack_slice(p_i64f, 10) + R.pack_slice(p_er, 10) + struct.pack("<I", 10),
              trap_addr=trap, has_traps=True)
    ger = struct.unpack("<10d", mem.read_bytes(p_er, 80))
    for i in range(10):
        x = IN64[i]
        if math.isnan(x):
            assert math.isnan(ger[i]), f"{tgt} er[{i}]"
        else:
            exp_er = -1.0 if x < -10.0 else (x + 1.0)
            assert ger[i] == exp_er, f"{tgt} er[{i}]: {ger[i]} vs {exp_er}"
print("  ok: ISA simulation passed std.math suite on amd:gfx1101, amd:gfx942, and nvidia:sm_89")
PY

# 3. Live GPU execution comparing GPU output vs host std.math
"$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:1.2,vulkan:1.4,amd:gfx1101 "$SRC" -o "$WORK/k16_bin"
"$WORK/k16_bin"
for pair in "amd:native AMD" "vulkan:Vulkan hardware" "lavapipe:lavapipe"; do
    bk="${pair%%:*}"; nm="${pair#*:}"
    if gpu_has "$bk" "live K16 std.math ($nm)"; then
        FICSH_GPU_BACKEND="$bk" "$WORK/k16_bin"
        echo "  ok: live K16 std.math passed on $nm ($bk)"
    fi
done

gpu_summary
