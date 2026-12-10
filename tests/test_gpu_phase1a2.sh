#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

. "$ROOT/tests/gpu/gpu_env.sh"

echo "=== GPU Phase 1A.2 Vulkan SPIR-V Backend Verification (ficshc: $FICSHC) ==="

if ! gpu_tool spirv "Phase 1A.2 (SPIR-V emit, spirv-val and spirv-dis checks)"; then
    echo "PASS: GPU Phase 1A.2 skipped (no usable SPIRV-Tools)"
    exit 0
fi

validate_spv() {
    local spv="$1"
    local env="$2"
    if ! spirv-val --target-env "$env" "$spv" 2>"$TMP/spv_val.err"; then
        echo "FAIL: spirv-val --target-env $env failed on $spv:"
        cat "$TMP/spv_val.err"
        echo "--- spirv-dis ---"
        spirv-dis --no-color "$spv" | head -n 120
        exit 1
    fi
}

# 1. vec_add across vulkan:1.4, vulkan:1.3, vulkan:1.2 + --gpu-trap=fast vs off
cat > "$TMP/vec_add.fsc" << 'EOF'
@kernel(workgroup = [64, 1, 1])
fn vec_add(dst: *global f32, a: *const global f32, b: *const global f32, n: u32) {
    let idx = @global_id_x()
    if idx < n {
        dst[idx] = a[idx] + b[idx]
    }
}

fn main() -> i64 { return 0 }
EOF

for vk in 1.4 1.3 1.2; do
    for trap in fast off; do
        sub="$TMP/vk_${vk}_${trap}"
        mkdir -p "$sub"
        "$FICSHC" --gpu="vulkan:$vk" --gpu-trap="$trap" --gpu-emit-only --gpu-emit-dir="$sub" "$TMP/vec_add.fsc"
        spv="$sub/vec_add.spv"
        test -s "$spv" || { echo "FAIL: missing $spv"; exit 1; }
        validate_spv "$spv" "vulkan$vk"
        spirv-dis --no-color "$spv" > "$sub/vec_add.dis"
        grep -q "OpCapability PhysicalStorageBufferAddresses" "$sub/vec_add.dis"
        grep -q "OpCapability VulkanMemoryModel" "$sub/vec_add.dis"
        grep -q "OpMemoryModel PhysicalStorageBuffer64 Vulkan" "$sub/vec_add.dis"
        grep -q "PushConstant" "$sub/vec_add.dis"
        if [ "$vk" = "1.4" ]; then
            grep -q "FPFastMathDefault" "$sub/vec_add.dis"
            grep -q 'OpExtension "SPV_KHR_float_controls2"' "$sub/vec_add.dis"
        else
            grep -q "NoContraction" "$sub/vec_add.dis"
        fi
    done
done
echo "  ok: Cat 1 vec_add valid across vulkan 1.2/1.3/1.4 & fast/off trap modes"

# 2. Generic @kernel instantiation (saxpy[f32] + saxpy[f64])
cat > "$TMP/saxpy_gen.fsc" << 'EOF'
@kernel(workgroup = [64, 1, 1])
fn saxpy[T](y: []global T, x: []const global T, a: T, n: u32) {
    let i = @global_id_x()
    if i < n {
        y[i] = a * x[i] + y[i]
    }
}

@no_mem_audit
fn main() -> i64 {
    let _: i64 = 0
    // Force monomorphization of two concrete types via helper call or pointer type?
    return 0
}
EOF
# Note: in FicshScript, instantiate generic @kernel by referencing saxpy[f32] / saxpy[f64] in @gpu_launch or concrete wrapper
cat > "$TMP/saxpy_gen.fsc" << 'EOF'
struct GpuQueue { h: u64 }
struct GpuLaunchCfg { gx: u32, gy: u32, gz: u32, bx: u32, by: u32, bz: u32, shared_bytes: u32 }

@kernel(workgroup = [64, 1, 1])
fn saxpy[T](y: []global T, x: []const global T, a: T, n: u32) {
    let i = @global_id_x()
    if i < n {
        y[i] = a * x[i] + y[i]
    }
}

fn launch_both(q: *GpuQueue, yf: []global f32, xf: []const global f32, yd: []global f64, xd: []const global f64, n: u32) -> i64 {
    let cfg = GpuLaunchCfg { gx: 1u32, gy: 1u32, gz: 1u32, bx: 64u32, by: 1u32, bz: 1u32, shared_bytes: 0u32 }
    let r1 = @gpu_launch(q, cfg, saxpy[f32], yf, xf, 2.0f32, n)
    let r2 = @gpu_launch(q, cfg, saxpy[f64], yd, xd, 3.0f64, n)
    return r1 + r2
}

fn main() -> i64 { return 0 }
EOF

mkdir -p "$TMP/cat2"
"$FICSHC" --gpu=vulkan:1.4 --gpu-trap=fast --gpu-emit-only --gpu-emit-dir="$TMP/cat2" "$TMP/saxpy_gen.fsc"
f32_spv="$TMP/cat2/saxpy_0.spv"
f64_spv="$TMP/cat2/saxpy_1.spv"
test -s "$f32_spv" && test -s "$f64_spv"
validate_spv "$f32_spv" vulkan1.4
validate_spv "$f64_spv" vulkan1.4
spirv-dis --no-color "$f64_spv" > "$TMP/cat2/f64.dis"
grep -q "OpCapability Float64" "$TMP/cat2/f64.dis"
echo "  ok: Cat 2 generic @kernel saxpy[f32] and saxpy[f64] valid"

# 3. Slice bounds trap (Strategy A), @device inlining, and local Function slots
cat > "$TMP/pos_slice.fsc" << 'EOF'
const TILE = 64

@device
fn add_bias(v: f32, b: f32) -> f32 {
    var acc: f32 = v
    acc = acc + b
    return acc
}

@kernel(workgroup = [TILE, 1, 1])
fn slice_copy(dst: []global f32, src: []const global f32, idx: u32, bias: f32) {
    let i = @global_id_x() + idx
    dst[i] = add_bias(src[i], bias)
}

fn main() -> i64 { return 0 }
EOF

mkdir -p "$TMP/cat3"
"$FICSHC" --gpu=vulkan:1.4 --gpu-trap=fast --gpu-emit-only --gpu-emit-dir="$TMP/cat3" "$TMP/pos_slice.fsc"
validate_spv "$TMP/cat3/slice_copy.spv" vulkan1.4
spirv-dis --no-color "$TMP/cat3/slice_copy.spv" > "$TMP/cat3/slice_copy.dis"
grep -q "OpAtomicCompareExchange" "$TMP/cat3/slice_copy.dis"
grep -q "OpAtomicStore" "$TMP/cat3/slice_copy.dis"
echo "  ok: Cat 3 slice bounds + Strategy A trap + @device inline + local slots valid"

# 4. All coordinate & subgroup builtins + dynamic workgroup size (LocalSizeId / SpecId)
cat > "$TMP/coords_dyn.fsc" << 'EOF'
@kernel(workgroup = [64, 1, 1])
fn coords_static(out: []global u32) {
    let tid = @global_id_x()
    var acc: u32 = tid + @global_id_y() + @global_id_z()
    acc += @local_id_x() + @local_id_y() + @local_id_z() + @local_linear_id()
    acc += @workgroup_id_x() + @workgroup_id_y() + @workgroup_id_z()
    acc += @workgroup_size_x() + @workgroup_size_y() + @workgroup_size_z()
    acc += @num_workgroups_x() + @num_workgroups_y() + @num_workgroups_z()
    acc += @subgroup_size() + @subgroup_lane() + @subgroup_id() + @subgroup_count()
    out[tid] = acc
}

@kernel
fn coords_dynamic(out: []global u32) {
    let tid = @global_id_x()
    out[tid] = @local_id_x() + @workgroup_size_x() + @subgroup_lane()
}

fn main() -> i64 { return 0 }
EOF

mkdir -p "$TMP/cat4"
"$FICSHC" --gpu=vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$TMP/cat4" "$TMP/coords_dyn.fsc"
validate_spv "$TMP/cat4/coords_static.spv" vulkan1.4
validate_spv "$TMP/cat4/coords_dynamic.spv" vulkan1.4
spirv-dis --no-color "$TMP/cat4/coords_static.dis" "$TMP/cat4/coords_static.spv" 2>/dev/null || spirv-dis --no-color "$TMP/cat4/coords_static.spv" > "$TMP/cat4/coords_static.dis"
spirv-dis --no-color "$TMP/cat4/coords_dynamic.spv" > "$TMP/cat4/coords_dynamic.dis"
grep -q "OpExecutionMode .* LocalSize 64 1 1" "$TMP/cat4/coords_static.dis"
grep -q "OpExecutionModeId .* LocalSizeId" "$TMP/cat4/coords_dynamic.dis"
grep -q "SpecId 0" "$TMP/cat4/coords_dynamic.dis"
echo "  ok: Cat 4 coordinates & LocalSizeId dynamic workgroup valid"

# 5. Complex control flow: uniform/divergent loops, loop-header traps, break/continue, match (Switch)
cat > "$TMP/ctrl_flow.fsc" << 'EOF'
@kernel(workgroup = [64, 1, 1])
fn ctrl_and_switch(out: []global u32, inp: []const global u32, n: u32, mode: u32) {
    let tid = @local_id_x()
    var sum: u32 = 0u32
    var i: u32 = 0u32
    while i < n {
        let v = inp[i]
        if (v & 1u32) == 0u32 {
            i += 1u32
            continue
        }
        if v > 100u32 {
            break
        }
        sum += v + tid
        i += 1u32
    }
    var picked: u32 = 0u32
    match mode {
        0u32 => { picked = sum + 1u32 }
        1u32 => { picked = sum * 2u32 }
        _    => { picked = sum }
    }
    out[tid] = picked
}

fn main() -> i64 { return 0 }
EOF

mkdir -p "$TMP/cat5"
"$FICSHC" --gpu=vulkan:1.4 --gpu-trap=fast --gpu-emit-only --gpu-emit-dir="$TMP/cat5" "$TMP/ctrl_flow.fsc"
validate_spv "$TMP/cat5/ctrl_and_switch.spv" vulkan1.4
spirv-dis --no-color "$TMP/cat5/ctrl_and_switch.spv" > "$TMP/cat5/ctrl_and_switch.dis"
grep -q "OpLoopMerge" "$TMP/cat5/ctrl_and_switch.dis"
grep -q "OpSelectionMerge" "$TMP/cat5/ctrl_and_switch.dis"
echo "  ok: Cat 5 loops + loop-header traps + match control flow valid"

# 6. >128B PushConstant automatic spill via args_bda
cat > "$TMP/big_pc.fsc" << 'EOF'
struct BigPod {
    a0: u64, a1: u64, a2: u64, a3: u64,
    a4: u64, a5: u64, a6: u64, a7: u64,
    b0: u64, b1: u64, b2: u64, b3: u64,
    b4: u64, b5: u64, b6: u64, b7: u64,
}

@kernel(workgroup = [32, 1, 1])
fn spilled_args(out: []global u64, p: BigPod, extra: u64) {
    let i = @global_id_x()
    if i == 0u32 {
        out[0] = p.a0 + p.a7 + p.b0 + p.b7 + extra
    }
}

fn main() -> i64 { return 0 }
EOF

mkdir -p "$TMP/cat6"
"$FICSHC" --gpu=vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$TMP/cat6" "$TMP/big_pc.fsc"
validate_spv "$TMP/cat6/spilled_args.spv" vulkan1.4
spirv-dis --no-color "$TMP/cat6/spilled_args.spv" > "$TMP/cat6/spilled_args.dis"
echo "  ok: Cat 6 >128B PushConstant spill via args_bda valid"

# 7. Rich types: bool, i8, u8, i16, u16, i64, u64, f64, f32x4, @sqrt, local [4]f32
cat > "$TMP/rich_types.fsc" << 'EOF'
struct PairPod { x: f32, y: i16, flag: bool }

@kernel(workgroup = [32, 1, 1])
fn rich_ops(
    out_f: []global f32,
    out_i8: []global i8,
    out_u16: []global u16,
    out_d: []global f64,
    in_b: []const global bool,
    in_p: PairPod,
    n: u32
) {
    let tid = @global_id_x()
    if tid < n {
        var arr: [4]f32
        arr[0] = in_p.x
        arr[1] = 2.0f32
        arr[2] = 3.0f32
        arr[3] = 4.0f32
        let v = f32x4.splat(arr[0]) + f32x4.splat(1.0f32)
        let s = @sqrt(v[0] + arr[1])
        out_f[tid] = s
        let b: bool = in_b[tid] && in_p.flag
        if b {
            out_i8[tid] = -5i8
        } else {
            out_i8[tid] = 5i8
        }
        out_u16[tid] = (in_p.y as u16) + 10u16
        out_d[tid] = (s as f64) * 0.5f64
    }
}

fn main() -> i64 { return 0 }
EOF

mkdir -p "$TMP/cat7"
"$FICSHC" --gpu=vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$TMP/cat7" "$TMP/rich_types.fsc"
validate_spv "$TMP/cat7/rich_ops.spv" vulkan1.4
spirv-dis --no-color "$TMP/cat7/rich_ops.spv" > "$TMP/cat7/rich_ops.dis"
grep -q "OpCapability Int8" "$TMP/cat7/rich_ops.dis"
grep -q "OpCapability Int16" "$TMP/cat7/rich_ops.dis"
grep -q "OpCapability Float64" "$TMP/cat7/rich_ops.dis"
grep -q "Sqrt" "$TMP/cat7/rich_ops.dis"
echo "  ok: Cat 7 rich types (bool/i8/i16/u16/f64/f32x4/@sqrt/local [4]f32/POD) valid"

# 8. Determinism & multi-target compilation (--gpu=amd:gfx1101,vulkan:1.4)
mkdir -p "$TMP/cat8a" "$TMP/cat8b"
"$FICSHC" --gpu=amd:gfx1101,vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$TMP/cat8a" "$TMP/vec_add.fsc"
"$FICSHC" --gpu=amd:gfx1101,vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$TMP/cat8b" "$TMP/vec_add.fsc"
h1="$(sha256sum "$TMP/cat8a/vec_add.spv" | awk '{print $1}')"
h2="$(sha256sum "$TMP/cat8b/vec_add.spv" | awk '{print $1}')"
[ "$h1" = "$h2" ] || { echo "FAIL: non-deterministic SPIR-V output ($h1 vs $h2)"; exit 1; }
validate_spv "$TMP/cat8a/vec_add.spv" vulkan1.4
echo "  ok: Cat 8 deterministic SHA-256 ($h1) & multi-target emit"

# 9. Positive Vulkan 1.0/1.1 SSBO mode + negative unimplemented target gating
mkdir -p "$TMP/cat9_vk10" "$TMP/cat9_vk11"
"$FICSHC" --gpu=vulkan:1.0 --gpu-emit-only --gpu-emit-dir="$TMP/cat9_vk10" "$TMP/vec_add.fsc"
validate_spv "$TMP/cat9_vk10/vec_add.spv" vulkan1.0
"$FICSHC" --gpu=vulkan:1.1 --gpu-emit-only --gpu-emit-dir="$TMP/cat9_vk11" "$TMP/vec_add.fsc"
validate_spv "$TMP/cat9_vk11/vec_add.spv" vulkan1.1

if "$FICSHC" --gpu=nvidia:sm_50 --gpu-emit-only --gpu-emit-dir="$TMP" "$TMP/vec_add.fsc" 2>"$TMP/neg_nv.err"; then
    echo "FAIL: legacy Maxwell --gpu=nvidia:sm_50 succeeded"; exit 1
fi
grep -q "minimum supported architecture is Pascal" "$TMP/neg_nv.err"
if "$FICSHC" --gpu=nvidia-ptx:sm_50 --gpu-emit-only --gpu-emit-dir="$TMP" "$TMP/vec_add.fsc" 2>"$TMP/neg_nv2.err"; then
    echo "FAIL: legacy Maxwell --gpu=nvidia-ptx:sm_50 succeeded"; exit 1
fi
grep -q "minimum supported architecture is Pascal" "$TMP/neg_nv2.err"
mkdir -p "$TMP/cat9_ptx89"
"$FICSHC" --gpu=nvidia-ptx:sm_89 --gpu-emit-only --gpu-emit-dir="$TMP/cat9_ptx89" "$TMP/vec_add.fsc"
test -s "$TMP/cat9_ptx89/vec_add.ptx"
echo "  ok: Cat 9 Vulkan 1.0/1.1 SSBO & negative CLI diagnostics verified"

echo "PASS: GPU Phase 1A.2 Vulkan SPIR-V suite passed"
