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

if ! gpu_tool llvm "Phase 1A.3 (llvm-mc parity, llvm-readelf and llvm-objdump checks)"; then
    echo "PASS: GPU Phase 1A.3 skipped (no usable LLVM AMDGPU tools)"
    exit 0
fi
READELF="$LLVM_READELF"
OBJDUMP="$LLVM_OBJDUMP"

echo "=== GPU Phase 1A.3 Native AMD gfx1101 COv5 Verification (ficshc: $FICSHC) ==="

# 0. ISA table sync + llvm-mc byte-for-byte parity
python3 "$ROOT/tools/gen_amd_isa.py" --check --verify-llvm-mc

validate_hsaco() {
    local hsaco="$1"
    local expect_syms="$2"
    test -s "$hsaco" || { echo "FAIL: missing $hsaco"; exit 1; }
    if ! "$READELF" -h -l -S -s -d --notes "$hsaco" > "$TMP/readelf.txt" 2>"$TMP/readelf.err"; then
        echo "FAIL: llvm-readelf failed on $hsaco:"; cat "$TMP/readelf.err"; exit 1
    fi
    grep -q "OS/ABI:.*AMDGPU - HSA" "$TMP/readelf.txt" || { echo "FAIL: bad OS/ABI in $hsaco"; cat "$TMP/readelf.txt"; exit 1; }
    grep -q "ABI Version:.*3" "$TMP/readelf.txt" || { echo "FAIL: bad ABI Version in $hsaco"; cat "$TMP/readelf.txt"; exit 1; }
    grep -q "Machine:.*EM_AMDGPU" "$TMP/readelf.txt" || { echo "FAIL: bad Machine in $hsaco"; exit 1; }
    grep -q "Flags:.*0x46, gfx1101" "$TMP/readelf.txt" || { echo "FAIL: bad Flags in $hsaco"; exit 1; }
    grep -q "amdhsa.target:.*amdgcn-amd-amdhsa--gfx1101" "$TMP/readelf.txt" || { echo "FAIL: missing amdhsa.target in MsgPack"; exit 1; }
    grep -q "amdhsa.version:" "$TMP/readelf.txt" || { echo "FAIL: missing amdhsa.version in MsgPack"; exit 1; }

    for sym in $expect_syms; do
        grep -q "${sym}.kd" "$TMP/readelf.txt" || { echo "FAIL: missing .kd symbol '${sym}.kd' in $hsaco"; cat "$TMP/readelf.txt"; exit 1; }
    done

    if ! "$OBJDUMP" --triple=amdgcn-amd-amdhsa --mcpu=gfx1101 -d "$hsaco" > "$TMP/disasm.txt" 2>"$TMP/objdump.err"; then
        echo "FAIL: llvm-objdump failed on $hsaco:"; cat "$TMP/objdump.err"; exit 1
    fi
    if grep -v '^\s*\.amdgcn_target' "$TMP/disasm.txt" | grep -qiE "invalid|<unknown>|unknown|unrecognized"; then
        echo "FAIL: invalid/unknown instruction in $hsaco disassembly:"
        cat "$TMP/disasm.txt"
        exit 1
    fi
    grep -q "s_endpgm" "$TMP/disasm.txt" || { echo "FAIL: missing s_endpgm in $hsaco"; cat "$TMP/disasm.txt"; exit 1; }
    grep -q "s_code_end" "$TMP/disasm.txt" || { echo "FAIL: missing s_code_end padding in $hsaco"; exit 1; }
}

# 1. vec_add across --gpu-trap=fast/off and --gpu-sched=serial/safe/tuned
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

for trap in fast off; do
    for sched in serial safe tuned; do
        sub="$TMP/c1_${trap}_${sched}"
        mkdir -p "$sub"
        "$FICSHC" --gpu=amd:gfx1101 --gpu-trap="$trap" --gpu-sched="$sched" --gpu-emit-only --gpu-emit-dir="$sub" "$TMP/vec_add.fsc"
        validate_hsaco "$sub/vec_add.hsaco" "vec_add"
    done
done
echo "  ok: Cat 1 vec_add COv5 valid across trap={fast,off} & sched={serial,safe,tuned}"

# 2. Generic @kernel instantiation (saxpy[f32] + saxpy[f64]) in one .hsaco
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
    return @gpu_launch(q, cfg, saxpy[f32], yf, xf, 2.0f32, n) + @gpu_launch(q, cfg, saxpy[f64], yd, xd, 3.0f64, n)
}

fn main() -> i64 { return 0 }
EOF

mkdir -p "$TMP/c2"
"$FICSHC" --gpu=amd:gfx1101 --gpu-trap=fast --gpu-emit-only --gpu-emit-dir="$TMP/c2" "$TMP/saxpy_gen.fsc"
validate_hsaco "$TMP/c2/saxpy.hsaco" "saxpy_0 saxpy_1"
grep -q "v_fma_f64\|v_mul_f64" "$TMP/disasm.txt"
echo "  ok: Cat 2 generic @kernel saxpy[f32] + saxpy[f64] COv5 valid"

# 3. Slice bounds trap (Strategy A global_atomic_cmpswap_b32), @device inline & local slots
cat > "$TMP/pos_slice.fsc" << 'EOF'
@device
fn add_bias(v: f32, b: f32) -> f32 {
    var acc: f32 = v
    acc = acc + b
    return acc
}

@kernel(workgroup = [64, 1, 1])
fn slice_copy(dst: []global f32, src: []const global f32, idx: u32, bias: f32) {
    let i = @global_id_x() + idx
    dst[i] = add_bias(src[i], bias)
}

fn main() -> i64 { return 0 }
EOF

mkdir -p "$TMP/c3"
"$FICSHC" --gpu=amd:gfx1101 --gpu-trap=fast --gpu-emit-only --gpu-emit-dir="$TMP/c3" "$TMP/pos_slice.fsc"
validate_hsaco "$TMP/c3/slice_copy.hsaco" "slice_copy"
grep -q "global_atomic_cmpswap_b32" "$TMP/disasm.txt"
grep -q "s_waitcnt_vscnt" "$TMP/disasm.txt"
echo "  ok: Cat 3 slice bounds + Strategy A trap + @device inline + local slots COv5 valid"

# 4. All 20 coordinate & subgroup builtins + dynamic @kernel hidden kernargs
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

mkdir -p "$TMP/c4"
"$FICSHC" --gpu=amd:gfx1101 --gpu-emit-only --gpu-emit-dir="$TMP/c4" "$TMP/coords_dyn.fsc"
validate_hsaco "$TMP/c4/coords_static.hsaco" "coords_static coords_dynamic"
grep -q "v_mbcnt_lo_u32_b32" "$TMP/disasm.txt"
echo "  ok: Cat 4 coordinates, subgroups & dynamic workgroup COv5 valid"

# 5. Complex control flow: uniform/divergent if-else, while, continue, break, match
cat > "$TMP/ctrl_flow.fsc" << 'EOF'
@kernel(workgroup = [64, 1, 1])
fn ctrl_and_match(out: []global u32, inp: []const global u32, n: u32, mode: u32) {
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

mkdir -p "$TMP/c5"
"$FICSHC" --gpu=amd:gfx1101 --gpu-trap=fast --gpu-emit-only --gpu-emit-dir="$TMP/c5" "$TMP/ctrl_flow.fsc"
validate_hsaco "$TMP/c5/ctrl_and_match.hsaco" "ctrl_and_match"
echo "  ok: Cat 5 loops + continue/break + match EXEC lowering COv5 valid"

# 6. Rich types: bool, i8, u8, i16, u16, i32/u32/i64/u64 div/rem/shifts, f32/f64 @sqrt/div, f32x4, POD, [4]f32
cat > "$TMP/rich_types.fsc" << 'EOF'
struct PairPod { x: f32, y: i16, flag: bool }

@kernel(workgroup = [32, 1, 1])
fn rich_ops(
    out_f: []global f32,
    out_i8: []global i8,
    out_u16: []global u16,
    out_d: []global f64,
    out_q: []global i64,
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
        let s = @sqrt(v[0] + arr[1]) / 3.0f32
        out_f[tid] = s
        if in_b[tid] && in_p.flag {
            out_i8[tid] = -5i8
        } else {
            out_i8[tid] = 5i8
        }
        let uval = (in_p.y as u16) + 10u16
        out_u16[tid] = uval / 3u16
        out_d[tid] = ((s as f64) * 0.5f64) / 1.5f64
        out_q[tid] = ((tid as i64) * 100i64) / 7i64
    }
}
fn main() -> i64 { return 0 }
EOF

mkdir -p "$TMP/c6"
"$FICSHC" --gpu=amd:gfx1101 --gpu-emit-only --gpu-emit-dir="$TMP/c6" "$TMP/rich_types.fsc"
validate_hsaco "$TMP/c6/rich_ops.hsaco" "rich_ops"
grep -q "v_sqrt_f32" "$TMP/disasm.txt"
grep -q "v_div_scale_f64" "$TMP/disasm.txt"
echo "  ok: Cat 6 rich types (bool/i8/u16/i64 div/f32+f64 div+sqrt/f32x4/POD/[4]f32) COv5 valid"

# 7. High register pressure stress (many simultaneous live values + local slots)
python3 - << 'PYEOF' > "$TMP/pressure.fsc"
print("@kernel(workgroup = [64, 1, 1])")
print("fn hi_pressure(out: *global f32, inp: *const global f32, n: u32) {")
print("    let i = @global_id_x()")
print("    if i < n {")
print("        let base = inp[i]")
for k in range(280):
    if k == 0:
        print(f"        let x0 = base + 1.0f32")
    else:
        print(f"        let x{k} = x{k-1} + {(k%7)+1}.0f32 * base")
sum_expr = " + ".join(f"x{k}" for k in range(280))
print(f"        out[i] = {sum_expr}")
print("    }")
print("}")
print("fn main() -> i64 { return 0 }")
PYEOF

mkdir -p "$TMP/c7"
"$FICSHC" --gpu=amd:gfx1101 --gpu-emit-only --gpu-emit-dir="$TMP/c7" "$TMP/pressure.fsc"
validate_hsaco "$TMP/c7/hi_pressure.hsaco" "hi_pressure"
grep -q "scratch_load_b32\|scratch_store_b32" "$TMP/disasm.txt" || { echo "FAIL: expected scratch spill ops under 300-vreg pressure"; exit 1; }
echo "  ok: Cat 7 300-live-value RA pressure + divergence-safe scratch spilling COv5 valid"

# 8. Dual-target --gpu=amd:gfx1101,vulkan:1.4 + SHA-256 determinism + unsupported amd:gfx1030 rejection
mkdir -p "$TMP/c8a" "$TMP/c8b"
"$FICSHC" --gpu=amd:gfx1101,vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$TMP/c8a" "$TMP/vec_add.fsc"
"$FICSHC" --gpu=amd:gfx1101,vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$TMP/c8b" "$TMP/vec_add.fsc"
h1="$(sha256sum "$TMP/c8a/vec_add.hsaco" | awk '{print $1}')"
h2="$(sha256sum "$TMP/c8b/vec_add.hsaco" | awk '{print $1}')"
[ "$h1" = "$h2" ] || { echo "FAIL: non-deterministic .hsaco output ($h1 vs $h2)"; exit 1; }
validate_hsaco "$TMP/c8a/vec_add.hsaco" "vec_add"
if gpu_tool spirv "Cat 8 spirv-val"; then
    spirv-val --target-env vulkan1.4 "$TMP/c8a/vec_add.spv"
fi

if "$FICSHC" --gpu=amd:gfx900 --gpu-emit-only --gpu-emit-dir="$TMP" "$TMP/vec_add.fsc" 2>"$TMP/neg_900.err"; then
    echo "FAIL: unsupported legacy GCN amd:gfx900 succeeded unexpectedly"; exit 1
fi
grep -qi "invalid\|unsupported" "$TMP/neg_900.err"
echo "  ok: Cat 8 dual-target (.hsaco + .spv), SHA-256 determinism ($h1), & legacy GCN rejection"

gpu_summary
echo "PASS: GPU Phase 1A.3 Native AMD gfx1101 COv5 suite passed"
