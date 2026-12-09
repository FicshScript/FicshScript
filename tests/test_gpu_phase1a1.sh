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

echo "=== GPU Phase 1A.1 Verification Suite (ficshc: $FICSHC) ==="

# 1. All 20 coordinate & subgroup builtins inside @kernel and @device
cat > "$TMP/coords_all.fsc" << 'EOF'
@device
fn dev_sg_sum() -> u32 {
    return @subgroup_size() + @subgroup_lane() + @subgroup_id() + @subgroup_count()
}

@kernel(workgroup = [64, 1, 1])
fn all_coords(out: []global u32) {
    let tid = @global_id_x()
    var acc: u32 = tid
    acc += @global_id_y() + @global_id_z()
    acc += @local_id_x() + @local_id_y() + @local_id_z() + @local_linear_id()
    acc += @workgroup_id_x() + @workgroup_id_y() + @workgroup_id_z()
    acc += @workgroup_size_x() + @workgroup_size_y() + @workgroup_size_z()
    acc += @num_workgroups_x() + @num_workgroups_y() + @num_workgroups_z()
    acc += dev_sg_sum()
    if tid < 1u32 {
        out[tid] = acc
    }
}

fn main() -> i64 { return 0 }
EOF

"$FICSHC" --check --debug-gpu=ir,verify "$TMP/coords_all.fsc" 2>"$TMP/coords_ir.txt"
"$FICSHC" --gpu=vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$TMP" --debug-gpu=ir,verify "$TMP/coords_all.fsc" 2>"$TMP/coords_emit.txt"
grep -q "@kernel fn all_coords" "$TMP/coords_ir.txt"
if grep -qE "^\s+call\b" "$TMP/coords_ir.txt"; then
    echo "FAIL: residual call remained in all_coords IR after Phase G0 inlining"
    exit 1
fi
echo "  ok: 20/20 coordinate & subgroup builtins compile, inline & verify cleanly"

# 2. Positive @gpu_launch tests (concrete, explicit generic, inferred generic, 0-arg, module-qualified, POD struct)
cat > "$TMP/gpu_mod.fsc" << 'EOF'
@kernel(workgroup = [64, 1, 1])
fn mod_add(out: []global u32, n: u32) {
    let i = @global_id_x()
    if i < n { out[i] = i + 1u32 }
}

@kernel(workgroup = [64, 1, 1])
fn mod_scale[T](out: []global T, scale: T) {
    let i = @global_id_x()
    if i < 4u32 { out[i] = out[i] * scale }
}
EOF

cat > "$TMP/launch_pos.fsc" << 'EOF'
import gpu_mod as gm

struct Dim3 {
    x: u32,
    y: u32,
    z: u32,
}

struct GpuLaunchCfg {
    grid: Dim3,
    workgroup: Dim3,
    shared_bytes: u32,
}

struct GpuQueue {
    handle: i64,
}

struct Vec2 {
    x: f32,
    y: f32,
}

@kernel(workgroup = [64, 1, 1])
fn noop_k() {
    let _ = @global_id_x()
}

@kernel(workgroup = [64, 1, 1])
fn vec_add(a: *const global f32, b: *const global f32, c: *global f32, n: u32) {
    let i = @global_id_x()
    if i < n {
        c[i] = a[i] + b[i]
    }
}

@kernel(workgroup = [64, 1, 1])
fn saxpy[T](x: *const global T, y: *global T, a: T, n: u32) {
    let i = @global_id_x()
    if i < n {
        y[i] = a * x[i] + y[i]
    }
}

@kernel(workgroup = [64, 1, 1])
fn pod_k(out: *global f32, v: Vec2) {
    let i = @global_id_x()
    if i == 0u32 {
        out[0] = v.x + v.y
    }
}

fn dispatch_all(q: *GpuQueue, pa: *const global f32, pb: *const global f32, pc: *global f32, pu: []global u32, pf: []global f32) -> i64 {
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 4u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    var st = @gpu_launch(q, cfg, noop_k)
    st += @gpu_launch(q, cfg, vec_add, pa, pb, pc, 256u32)
    st += @gpu_launch(q, cfg, saxpy[f32], pa, pc, 2.5f32, 256u32)
    st += @gpu_launch(q, cfg, saxpy, pa, pc, 3.0f32, 256u32)
    st += @gpu_launch(q, cfg, gm.mod_add, pu, 128u32)
    st += @gpu_launch(q, cfg, gm.mod_scale[f32], pf, 4.0f32)
    st += @gpu_launch(q, cfg, pod_k, pc, Vec2 { x: 1.0f32, y: 2.0f32 })
    return st
}

fn main() -> i64 { return 0 }
EOF

"$FICSHC" --check -I "$TMP" --debug-gpu=ir,verify "$TMP/launch_pos.fsc" 2>"$TMP/launch_ir.txt"
echo "  ok: positive @gpu_launch (concrete, explicit generic, inferred generic, 0-arg, mod.k, POD struct)"

# 3. Negative Phase 1A.1 diagnostics
check_fail() {
    local name="$1"
    local expect="$2"
    local code="$3"
    printf '%s\n' "$code" > "$TMP/neg1a1.fsc"
    if "$FICSHC" --check --debug-gpu=verify "$TMP/neg1a1.fsc" 2>"$TMP/neg1a1.err"; then
        echo "FAIL: negative test '$name' unexpectedly passed!"
        exit 1
    fi
    if ! grep -qiE "$expect" "$TMP/neg1a1.err"; then
        echo "FAIL: negative test '$name' gave unexpected diagnostic:"
        cat "$TMP/neg1a1.err"
        exit 1
    fi
}

LAUNCH_HDR='
struct Dim3 { x: u32, y: u32, z: u32, }
struct GpuLaunchCfg { grid: Dim3, workgroup: Dim3, shared_bytes: u32, }
struct GpuQueue { handle: i64, }
'

check_fail "host_global_id" "only valid inside @kernel or @device" '
fn main() -> i64 { let x = @global_id_x(); return x as i64 }'

check_fail "host_subgroup_lane" "only valid inside @kernel or @device" '
fn main() -> i64 { let x = @subgroup_lane(); return x as i64 }'

check_fail "launch_in_device" "only be called from host code" "$LAUNCH_HDR"'
@kernel(workgroup = [1, 1, 1]) fn k() {}
@device fn bad(q: *GpuQueue, cfg: GpuLaunchCfg) -> i64 { return @gpu_launch(q, cfg, k) }
fn main() -> i64 { return 0 }'

check_fail "launch_const_queue" "mutable host queue pointer" "$LAUNCH_HDR"'
@kernel(workgroup = [1, 1, 1]) fn k() {}
fn f(q: *const GpuQueue, cfg: GpuLaunchCfg) -> i64 { return @gpu_launch(q, cfg, k) }
fn main() -> i64 { return 0 }'

check_fail "launch_bad_cfg" "GpuLaunchCfg" "$LAUNCH_HDR"'
@kernel(workgroup = [1, 1, 1]) fn k() {}
struct BadCfg { x: u32, }
fn f(q: *GpuQueue, c: BadCfg) -> i64 { return @gpu_launch(q, c, k) }
fn main() -> i64 { return 0 }'

check_fail "launch_non_kernel" "must be a @kernel function" "$LAUNCH_HDR"'
@device fn d() -> i64 { return 1 }
fn f(q: *GpuQueue, cfg: GpuLaunchCfg) -> i64 { return @gpu_launch(q, cfg, d) }
fn main() -> i64 { return 0 }'

check_fail "launch_wrong_arity" "wrong number of kernel arguments" "$LAUNCH_HDR"'
@kernel(workgroup = [1, 1, 1]) fn k(a: u32, b: u32) {}
fn f(q: *GpuQueue, cfg: GpuLaunchCfg) -> i64 { return @gpu_launch(q, cfg, k, 1u32) }
fn main() -> i64 { return 0 }'

check_fail "launch_host_ptr_arg" "argument type mismatch" "$LAUNCH_HDR"'
@kernel(workgroup = [1, 1, 1]) fn k(a: *global f32) {}
fn f(q: *GpuQueue, cfg: GpuLaunchCfg, p: *f32) -> i64 { return @gpu_launch(q, cfg, k, p) }
fn main() -> i64 { return 0 }'

check_fail "kernel_host_ptr_param" "GPU-POD value or global/constant pointer" '
@kernel(workgroup = [1, 1, 1]) fn k(p: *f32) {}
fn main() -> i64 { return 0 }'

check_fail "kernel_shared_ptr_param" "GPU-POD value or global/constant pointer" '
@kernel(workgroup = [1, 1, 1]) fn k(p: *shared f32) {}
fn main() -> i64 { return 0 }'

check_fail "kernel_fnptr_param" "GPU-POD value or global/constant pointer" '
@kernel(workgroup = [1, 1, 1]) fn k(cb: fn() -> i64) {}
fn main() -> i64 { return 0 }'

check_fail "portable_helper_extern" "host-only operation is not allowed" '
extern "libc.so.6" fn puts(s: *const u8) -> i32
fn portable_bad() -> i32 { return puts("hi") }
@kernel(workgroup = [1, 1, 1]) fn k() { let _ = portable_bad() }
fn main() -> i64 { return 0 }'

check_fail "portable_helper_host_global" "host-only operation is not allowed" '
var g_val: i64 = 7
fn portable_read_g() -> i64 { return g_val }
@kernel(workgroup = [1, 1, 1]) fn k(out: *global i64) { out[0] = portable_read_g() }
fn main() -> i64 { return 0 }'

check_fail "portable_helper_recursion" "recursion is not allowed" '
fn p_rec(n: u32) -> u32 { if n == 0u32 { return 0u32 }; return p_rec(n - 1u32) + 1u32 }
@kernel(workgroup = [1, 1, 1]) fn k(out: *global u32) { out[0] = p_rec(4u32) }
fn main() -> i64 { return 0 }'

echo "  ok: 14/14 negative Phase 1A.1 diagnostics verified"

# 4. Middle-end SSA, multi-level inlining, divergence & structurization tests
cat > "$TMP/midend.fsc" << 'EOF'
fn port_clamp(x: u32, hi: u32) -> u32 {
    if x < hi {
        return x
    }
    return hi
}

@device
fn dev_early(v: u32, lim: u32) -> u32 {
    if v == 0u32 { return 1u32 }
    if v > lim { return port_clamp(v, lim + 2u32) }
    return v + 5u32
}

@kernel(workgroup = [64, 1, 1])
fn complex_ctrl(out: []global u32, n: u32) {
    let tid = @local_id_x()
    let wg  = @workgroup_id_x()
    let sg  = @subgroup_id()

    // 1. Workgroup-uniform loop -> must emit gpu_br_uniform
    var u_sum: u32 = 0u32
    for k in 0u32..n {
        if (k & 1u32) == 0u32 { continue }
        u_sum += wg + k
    }

    // 2. Subgroup-uniform if-else diamond -> gpu_br_uniform + join phi [sg_unif]
    var sg_pick: u32 = 0u32
    if sg == 0u32 {
        sg_pick = 10u32
    } else {
        sg_pick = 20u32
    }

    // 3. Divergent nested if-else + multi-level @device/portable inlining -> join phi [div]
    var div_pick: u32 = 0u32
    if tid < 16u32 {
        div_pick = dev_early(tid, 8u32)
    } else {
        div_pick = u_sum + sg_pick
    }

    // 4. Temporal divergence: uniform counter broken divergently -> post-loop value must be [div]
    var tk: u32 = 0u32
    while tk < n {
        if tid == tk { break }
        tk += 1u32
    }

    if tid < 64u32 {
        out[tid] = div_pick + tk
    }
}

fn main() -> i64 { return 0 }
EOF

"$FICSHC" --check --debug-gpu=ir,verify "$TMP/midend.fsc" 2>"$TMP/midend_ir.txt"

if grep -qE "^\s+call\b" "$TMP/midend_ir.txt"; then
    echo "FAIL: uninlined call left in complex_ctrl IR"
    exit 1
fi
grep -q "struct=1, irred=0" "$TMP/midend_ir.txt" || { echo "FAIL: not structurized cleanly"; exit 1; }
grep -q "gpu_phi \[" "$TMP/midend_ir.txt" || { echo "FAIL: missing gpu_phi nodes"; exit 1; }
grep -q "cfg_sel_merge merge=L" "$TMP/midend_ir.txt" || { echo "FAIL: missing cfg_sel_merge"; exit 1; }
grep -q "cfg_loop_merge merge=L" "$TMP/midend_ir.txt" || { echo "FAIL: missing cfg_loop_merge"; exit 1; }
grep -q "gpu_br_uniform" "$TMP/midend_ir.txt" || { echo "FAIL: uniform branch not lowered to gpu_br_uniform"; exit 1; }
grep -q "gpu_wid .*#7 \[wg_unif\]" "$TMP/midend_ir.txt" || { echo "FAIL: workgroup_id_x not tagged [wg_unif]"; exit 1; }
grep -q "gpu_sginfo .*#2 \[sg_unif\]" "$TMP/midend_ir.txt" || { echo "FAIL: subgroup_id not tagged [sg_unif]"; exit 1; }
grep -q "gpu_wid .*#3 \[div\]" "$TMP/midend_ir.txt" || { echo "FAIL: local_id_x not tagged [div]"; exit 1; }

# Focused check for temporal divergence & subgroup/divergent join phis in clean small kernels
cat > "$TMP/div_focus.fsc" << 'EOF'
@kernel(workgroup = [64, 1, 1])
fn k_sg_join(out: *global u32) {
    var x: u32 = 1u32
    if @subgroup_id() == 0u32 {
        x = 2u32
    } else {
        x = 3u32
    }
    out[0] = x
}

@kernel(workgroup = [64, 1, 1])
fn k_div_join(out: *global u32) {
    var x: u32 = 1u32
    if @local_id_x() < 16u32 {
        x = 2u32
    } else {
        x = 3u32
    }
    out[@local_id_x()] = x
}

@kernel(workgroup = [64, 1, 1])
fn k_temporal(out: *global u32, n: u32) {
    var k: u32 = 0u32
    while k < n {
        if @local_id_x() == k { break }
        k += 1u32
    }
    out[@local_id_x()] = k
}

fn main() -> i64 { return 0 }
EOF

"$FICSHC" --check --debug-gpu=ir,verify "$TMP/div_focus.fsc" 2>"$TMP/div_ir.txt"

python3 - "$TMP/div_ir.txt" << 'PY'
import re, sys

text = open(sys.argv[1]).read()
secs = {}
cur = None
for line in text.splitlines():
    m = re.match(r'^@kernel fn (\S+)', line)
    if m:
        cur = m.group(1)
        secs[cur] = []
    elif cur:
        secs[cur].append(line)

sg_ir = "\n".join(secs["k_sg_join"])
assert "gpu_br_uniform" in sg_ir, f"k_sg_join missing gpu_br_uniform:\n{sg_ir}"
assert re.search(r'gpu_phi \[.*\] \[sg_unif\]', sg_ir), f"k_sg_join join phi not [sg_unif]:\n{sg_ir}"

div_ir = "\n".join(secs["k_div_join"])
assert "gpu_br_uniform" not in div_ir, f"k_div_join erroneously lowered divergent branch:\n{div_ir}"
assert re.search(r'gpu_phi \[.*\] \[div\]', div_ir), f"k_div_join join phi not [div]:\n{div_ir}"

tmp_ir = "\n".join(secs["k_temporal"])
m_store = re.search(r'gpu_store_as v\d+ (v\d+)', tmp_ir)
assert m_store, f"k_temporal missing gpu_store_as:\n{tmp_ir}"
stored_v = m_store.group(1)
m_def = re.search(rf'^\s*{re.escape(stored_v)} = .*\[([^\]]+)\]\s*$', tmp_ir, re.M)
assert m_def and m_def.group(1) == "div", f"k_temporal stored {stored_v} expected [div], got {m_def and m_def.group(1)}:\n{tmp_ir}"
print("  ok: divergence precision (sg_unif phi, div phi, gpu_br_uniform, temporal break) verified")
PY

echo "=== All GPU Phase 1A.1 checks PASSED ==="
