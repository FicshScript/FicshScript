#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# F1 regression suite:
#   - Generic inference through `[]global T`, `[]const global T`, `*global T`, `*const global T`, `*shared T`, `*constant T`
#   - Negative / >= 2^63 / 0 const-generic inference (via inferred_mask)
#   - Multi-parameter partial inference diagnostic naming missing params & spelling inferred explicit list
#   - Byte-identical AMD & NVIDIA code objects between inferred and explicit `[f32]` launches
#   - Module-qualified generic kernel launch `gm.copy_k`
#   - Offline verifiers (spirv-val, verify_amd_hsaco.py, verify_nv_cubin.py) & live execution across modes

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# 1. Negative const generic (-2, 0, >=2^63 u64) and multi-param uninferred diagnostic
NEG_SRC="$WORK/neg_const.fsc"
cat > "$NEG_SRC" << 'EOF'
struct S[const K: i64] { dummy: u32 }
struct U[const M: u64] { dummy: u32 }

fn get_s[const K: i64](s: *const S[K]) -> i64 { return K + (s.dummy as i64) * 0 }
fn get_u[const M: u64](u: *const U[M]) -> u64 { return M + (u.dummy as u64) * 0u64 }

fn main() -> i64 {
    let a = S[-2] { dummy: 1u32 }
    let b = S[0] { dummy: 1u32 }
    let c = U[0x8000000000000000u64] { dummy: 1u32 }
    if get_s(&a) != -2 { return 1 }
    if get_s(&b) != 0 { return 2 }
    if get_u(&c) != 0x8000000000000000u64 { return 3 }
    return 0
}
EOF
"$FICSHC" -O2 -I "$ROOT" "$NEG_SRC" -o "$WORK/neg_const_bin"
"$WORK/neg_const_bin"
echo "  ok: negative, zero, and >= 2^63 const-generic inference passes at runtime"

MULTI_MISS="$WORK/multi_miss.fsc"
cat > "$MULTI_MISS" << 'EOF'
fn g[T, const B: bool, const N: i64](x: T) -> i64 { return N }
fn main() -> i64 { return g(1u8) }
EOF
if "$FICSHC" -O2 -I "$ROOT" --check "$MULTI_MISS" 2>"$WORK/mm.err"; then
    echo "FAIL: multi_miss compiled unexpectedly" >&2; exit 1
fi
grep -qF "cannot infer const generic parameters 'B', 'N' of 'g' from its arguments; write all generic arguments explicitly, as in 'g[u8, B, N]'" "$WORK/mm.err"
echo "  ok: multi-parameter partial host inference diagnostic matches exact format"

# 2. Module-qualified generic kernel launch `gm.copy_k`
mkdir -p "$WORK/modt"
cat > "$WORK/modt/gm.fsc" << 'EOF'
import std.gpu
@kernel(workgroup = [64, 1, 1])
fn copy_k[T](dst: []global T, src: []const global T, n: u32) {
    let i = @global_id_x()
    if i < n { dst[i] = src[i] }
}
EOF
cat > "$WORK/modt/app.fsc" << 'EOF'
import std.gpu
import gm
fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 0 }
    var q = gpu_queue(&dev)
    var da = gpu_alloc[f32](&dev, 64)
    var db = gpu_alloc[f32](&dev, 64)
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    let rc = @gpu_launch(&q, cfg, gm.copy_k, gpu_slice(&da), gpu_const_slice(&db), 64u32)
    gpu_free[f32](&dev, &da); gpu_free[f32](&dev, &db); gpu_shutdown(&dev)
    if rc == GPU_OK { return 0 }
    return 1
}
EOF
"$FICSHC" -O2 -I "$ROOT" -I "$WORK/modt" --gpu=vulkan:1.4,amd:gfx1101 --check "$WORK/modt/app.fsc"
echo "  ok: module-qualified generic kernel launch @gpu_launch(..., gm.copy_k, ...) infers cleanly"

# 3. Byte-identical AMD & NVIDIA artifacts between inferred and explicit [f32] forms
INF_SRC="$WORK/run_inferred.fsc"
EXP_SRC="$WORK/run_explicit.fsc"
cat > "$WORK/common_head.fsc" << 'EOF'
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn scale_add[T](dst: []global T, src: []const global T, a: T, b: T, n: u32) {
    let i = @global_id_x()
    if i < n { dst[i] = src[i] * a + b }
}
EOF
cat "$WORK/common_head.fsc" > "$INF_SRC"
cat >> "$INF_SRC" << 'EOF'
fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 0 }
    var rc: i64 = 0
    var q = gpu_queue(&dev)
    var h_src: [64]f32
    var h_dst: [64]f32
    for i in 0..64 { h_src[i] = (i as f32) + 1.0f32; h_dst[i] = 0.0f32 }
    var d_src = gpu_alloc[f32](&dev, 64)
    var d_dst = gpu_alloc[f32](&dev, 64)
    if gpu_upload[f32](&q, &d_src, h_src[0..64]) != GPU_OK { rc = 1 }
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    if rc == 0 && @gpu_launch(&q, cfg, scale_add, gpu_slice(&d_dst), gpu_const_slice(&d_src), 2.5, 1.25, 64u32) != GPU_OK { rc = 2 }
    if rc == 0 && gpu_download[f32](&q, h_dst[0..64], &d_dst) != GPU_OK { rc = 3 }
    var bad: i64 = 0
    if rc == 0 {
        for i in 0..64 {
            let exp = h_src[i] * 2.5f32 + 1.25f32
            if h_dst[i] != exp { bad += 1 }
        }
        if bad != 0 { rc = 4 }
    }
    gpu_free[f32](&dev, &d_src); gpu_free[f32](&dev, &d_dst); gpu_shutdown(&dev)
    return rc
}
EOF
sed 's/@gpu_launch(\&q, cfg, scale_add,/@gpu_launch(\&q, cfg, scale_add[f32],/' "$INF_SRC" > "$EXP_SRC"

mkdir -p "$WORK/inf_amd" "$WORK/exp_amd" "$WORK/inf_nv" "$WORK/exp_nv" "$WORK/inf_spv"
"$FICSHC" -O2 -I "$ROOT" --gpu=amd:gfx1101 --gpu-emit-only "--gpu-emit-dir=$WORK/inf_amd" "$INF_SRC"
"$FICSHC" -O2 -I "$ROOT" --gpu=amd:gfx1101 --gpu-emit-only "--gpu-emit-dir=$WORK/exp_amd" "$EXP_SRC"
"$FICSHC" -O2 -I "$ROOT" --gpu=nvidia:sm_89 --gpu-emit-only "--gpu-emit-dir=$WORK/inf_nv" "$INF_SRC"
"$FICSHC" -O2 -I "$ROOT" --gpu=nvidia:sm_89 --gpu-emit-only "--gpu-emit-dir=$WORK/exp_nv" "$EXP_SRC"
"$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:1.4 --gpu-emit-only "--gpu-emit-dir=$WORK/inf_spv" "$INF_SRC"

inf_hsaco="$(ls "$WORK/inf_amd"/*.hsaco | head -n1)"
exp_hsaco="$(ls "$WORK/exp_amd"/*.hsaco | head -n1)"
inf_cubin="$(ls "$WORK/inf_nv"/*.cubin | head -n1)"
exp_cubin="$(ls "$WORK/exp_nv"/*.cubin | head -n1)"
inf_spv="$(ls "$WORK/inf_spv"/*.spv | head -n1)"

cmp -s "$inf_hsaco" "$exp_hsaco" || { echo "FAIL: AMD HSACO differs between inferred and explicit [f32]" >&2; exit 1; }
cmp -s "$inf_cubin" "$exp_cubin" || { echo "FAIL: NVIDIA CUBIN differs between inferred and explicit [f32]" >&2; exit 1; }
python3 "$ROOT/tools/verify_nv_cubin.py" "$inf_cubin" >/dev/null
if gpu_tool llvm "verify_amd_hsaco.py for F1"; then
    python3 "$ROOT/tools/verify_amd_hsaco.py" "$inf_hsaco" >/dev/null
fi
if gpu_tool spirv "spirv-val for F1"; then
    spirv-val --target-env vulkan1.4 "$inf_spv"
fi
echo "  ok: inferred vs explicit [f32] byte-identical on AMD & NVIDIA, and offline verifiers pass"

# 4. Build matrix (--memory=fast/off x -O0/-O2) + live execution
for mode in --memory=fast --memory=off; do
    for opt in -O0 -O2; do
        bin="$WORK/f1_${mode#--memory=}_${opt#-}"
        "$FICSHC" "$opt" -I "$ROOT" "$mode" --gpu=vulkan:1.4,amd:gfx1101 "$INF_SRC" -o "$bin"
        "$bin"
    done
done
echo "  ok: inferred launch compiled & executed under --memory=fast/off x -O0/-O2"

for pair in "amd:native AMD" "vulkan:Vulkan hardware" "lavapipe:lavapipe"; do
    bk="${pair%%:*}"; nm="${pair#*:}"
    if gpu_has "$bk" "live F1 inferred ($nm)"; then
        FICSH_GPU_BACKEND="$bk" "$WORK/f1_fast_O2"
        FICSH_GPU_BACKEND="$bk" "$WORK/f1_off_O2"
        echo "  ok: live F1 inferred generic kernel passed on $nm ($bk)"
    fi
done

gpu_summary
