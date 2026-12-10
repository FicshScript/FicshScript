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

READELF="${LLVM_READELF:-llvm-readelf}"
OBJDUMP="${LLVM_OBJDUMP:-llvm-objdump}"

echo "=== GPU Phase 1B Verification Suite (@shared, Barriers, Subgroups, Atomics & Strategy B) ==="

# 1. Standalone GPU artifact validation (.spv across vulkan:1.2/1.3/1.4 + .hsaco for amd:gfx1101)
if gpu_tool spirv "Cat 1a spirv-val"; then
    for vk_ver in 1.2 1.3 1.4; do
        val_env="vulkan${vk_ver}"
        sub="$TMP/vk_${vk_ver}"
        mkdir -p "$sub"
        "$FICSHC" -O2 --gpu="vulkan:${vk_ver}" --gpu-emit-only --gpu-emit-dir="$sub" "$ROOT/tests/gpu/p1b_sgemm_tiled.fsc"
        spirv-val --target-env "$val_env" "$sub/sgemm_tiled_16x16.spv"
        "$FICSHC" -O2 --gpu="vulkan:${vk_ver}" --gpu-emit-only --gpu-emit-dir="$sub" "$ROOT/tests/gpu/p1b_scan_hist.fsc"
        spirv-val --target-env "$val_env" "$sub/hist256_u32.spv"
        spirv-val --target-env "$val_env" "$sub/subgroup_ops.spv"
        "$FICSHC" -O2 --gpu="vulkan:${vk_ver}" --gpu-emit-only --gpu-emit-dir="$sub" "$ROOT/tests/gpu/p1b_strategy_b_trap.fsc"
        spirv-val --target-env "$val_env" "$sub/trap_before_barrier_k.spv"
    done
    echo "  ok: Cat 1a spirv-val passed for sgemm_tiled, hist256_u32, subgroup_ops, strategy_b_trap across vulkan:1.2/1.3/1.4"
fi

# Verify AMD gfx1101 COv5 ELF notes (.group_segment_fixed_size), GFX11 ISA disassembly, and offline watchdog/register verifier
if gpu_tool llvm "Cat 1b llvm-readelf/llvm-objdump/verify_amd_hsaco"; then
    amd_dir="$TMP/amd_out"
    mkdir -p "$amd_dir"
    "$FICSHC" -O2 --gpu=amd:gfx1101 --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$amd_dir" "$ROOT/tests/gpu/p1b_sgemm_tiled.fsc"
    "$READELF" --notes "$amd_dir/sgemm_tiled_16x16.hsaco" > "$TMP/sgemm_notes.txt"
    grep -q "\.group_segment_fixed_size: 2048" "$TMP/sgemm_notes.txt"
    "$OBJDUMP" --triple=amdgcn-amd-amdhsa --mcpu=gfx1101 -d "$amd_dir/sgemm_tiled_16x16.hsaco" > "$TMP/sgemm_disasm.txt"
    grep -q "ds_store_b32" "$TMP/sgemm_disasm.txt"
    grep -q "ds_load_b32" "$TMP/sgemm_disasm.txt"
    grep -q "s_barrier" "$TMP/sgemm_disasm.txt"

    amd_dir2="$TMP/amd_out2"
    mkdir -p "$amd_dir2"
    "$FICSHC" -O2 --gpu=amd:gfx1101 --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$amd_dir2" "$ROOT/tests/gpu/p1b_scan_hist.fsc"
    "$READELF" --notes "$amd_dir2/hist256_u32.hsaco" > "$TMP/scanhist_notes.txt"
    grep -q "\.group_segment_fixed_size: 1024" "$TMP/scanhist_notes.txt"
    "$OBJDUMP" --triple=amdgcn-amd-amdhsa --mcpu=gfx1101 -d "$amd_dir2/hist256_u32.hsaco" > "$TMP/scanhist_disasm.txt"
    grep -q "ds_add_rtn_u32" "$TMP/scanhist_disasm.txt"
    grep -q "global_atomic_add_u32" "$TMP/scanhist_disasm.txt"
    grep -q "ds_bpermute_b32" "$TMP/scanhist_disasm.txt"

    amd_dir3="$TMP/amd_out3"
    mkdir -p "$amd_dir3"
    "$FICSHC" -O2 --gpu=amd:gfx1101 --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$amd_dir3" "$ROOT/tests/gpu/p1b_strategy_b_trap.fsc"

    for h in "$amd_dir"/*.hsaco "$amd_dir2"/*.hsaco "$amd_dir3"/*.hsaco; do
        python3 "$ROOT/tools/verify_amd_hsaco.py" --require-watchdog "$h"
    done
    echo "  ok: Cat 1b AMD gfx1101 COv5 LDS notes, disassembly, and offline HSACO verifier (--require-watchdog) passed"
fi

# 2. Verify static bounds-proof elision on sgemm_tiled @shared & clean zero-warning compile
"$FICSHC" -O2 --check --debug-gpu=ir "$ROOT/tests/gpu/p1b_sgemm_tiled.fsc" > "$TMP/sgemm_ir.txt" 2> "$TMP/sgemm_chk.err"
if grep -q "\[gpu_shared_init\]" "$TMP/sgemm_chk.err"; then
    echo "FAIL: unexpected [gpu_shared_init] warning on valid sgemm_tiled_16x16:"
    cat "$TMP/sgemm_chk.err"
    exit 1
fi
"$FICSHC" -O2 --gpu-watchdog=1000000 "$ROOT/tests/gpu/p1b_sgemm_tiled.fsc" -o "$TMP/sgemm_host"
"$FICSHC" -O2 --gpu-watchdog=1000000 "$ROOT/tests/gpu/p1b_scan_hist.fsc" -o "$TMP/scanhist_host"
"$FICSHC" -O2 --gpu-watchdog=1000000 "$ROOT/tests/gpu/p1b_strategy_b_trap.fsc" -o "$TMP/trapb_host"
echo "  ok: Cat 2 compiled Phase 1B host+GPU fat binaries cleanly (--gpu-watchdog=1000000)"

# 3. Static GPU audit negative diagnostics
cat > "$TMP/neg_div_barrier.fsc" << 'EOF'
import std.gpu
@kernel(workgroup = [64, 1, 1])
fn bad_barrier(out: []global u32) {
    let i = @global_id_x()
    if (i & 1u32) == 0u32 {
        @barrier_workgroup()
    }
    out[i] = i
}
EOF
set +e
"$FICSHC" --check "$TMP/neg_div_barrier.fsc" >"$TMP/n1.out" 2>"$TMP/n1.err"
rc=$?
set -e
if [ "$rc" -eq 0 ] || ! grep -q "\[gpu_barrier_div\]" "$TMP/n1.err"; then
    echo "FAIL: expected [gpu_barrier_div] diagnostic error:"
    cat "$TMP/n1.err"
    exit 1
fi

cat > "$TMP/neg_shared_host.fsc" << 'EOF'
fn main() -> i64 {
    @shared var x: [4]u32
    return 0
}
EOF
set +e
"$FICSHC" --check "$TMP/neg_shared_host.fsc" >"$TMP/n2.out" 2>"$TMP/n2.err"
rc=$?
set -e
if [ "$rc" -eq 0 ]; then
    echo "FAIL: expected error for @shared in host function"
    exit 1
fi

cat > "$TMP/neg_shared_dev.fsc" << 'EOF'
@device
fn helper() -> u32 {
    @shared var x: u32
    return x
}
EOF
set +e
"$FICSHC" --check "$TMP/neg_shared_dev.fsc" >"$TMP/n3.out" 2>"$TMP/n3.err"
rc=$?
set -e
if [ "$rc" -eq 0 ]; then
    echo "FAIL: expected error for @shared in @device function"
    exit 1
fi

cat > "$TMP/neg_shared_init.fsc" << 'EOF'
@kernel(workgroup = [64, 1, 1])
fn bad_init() {
    @shared var x: u32 = 5u32
}
EOF
set +e
"$FICSHC" --check "$TMP/neg_shared_init.fsc" >"$TMP/n4.out" 2>"$TMP/n4.err"
rc=$?
set -e
if [ "$rc" -eq 0 ]; then
    echo "FAIL: expected error for @shared with initializer"
    exit 1
fi

cat > "$TMP/warn_shared_uninit.fsc" << 'EOF'
import std.gpu
@kernel(workgroup = [64, 1, 1])
fn uninit_read(out: []global u32) {
    @shared var s: [64]u32
    let lx = @local_id_x()
    out[lx] = s[lx]
}
EOF
"$FICSHC" --check "$TMP/warn_shared_uninit.fsc" >"$TMP/w1.out" 2>"$TMP/w1.err"
grep -q "\[gpu_shared_init\]" "$TMP/w1.err"
echo "  ok: Cat 3 static GPU audit ([gpu_barrier_div], @shared domain/init, [gpu_shared_init]) verified"

# 4. Live RX 7800 XT execution across RADV Vulkan 1.4, RADV+Validation, Lavapipe+Validation, and Native gfx1101 ROCr HSA
# 4a. RADV Vulkan 1.4
if gpu_has vulkan "Cat 4a RADV sgemm_tiled and scan_hist"; then
    FICSH_GPU_BACKEND=vulkan "$TMP/sgemm_host" | grep -q "PASS sgemm_tiled backend=vulkan"
    FICSH_GPU_BACKEND=vulkan "$TMP/scanhist_host" | grep -q "PASS scan_hist backend=vulkan"
    echo "  ok: Cat 4a RX 7800 XT RADV Vulkan 1.4 sgemm_tiled (256x256x256 + 131x129x137) & scan_hist passed"
fi

# 4b. RADV + Khronos Validation Layers
if gpu_has vulkan "Cat 4b RADV + validation layers" validate; then
    FICSH_GPU_BACKEND=vulkan FICSH_GPU_VK_VALIDATE=1 "$TMP/sgemm_host" >"$TMP/rval1.out" 2>"$TMP/rval1.err"
    grep -q "PASS sgemm_tiled backend=vulkan" "$TMP/rval1.out"
    FICSH_GPU_BACKEND=vulkan FICSH_GPU_VK_VALIDATE=1 "$TMP/scanhist_host" >"$TMP/rval2.out" 2>"$TMP/rval2.err"
    grep -q "PASS scan_hist backend=vulkan" "$TMP/rval2.out"
    if grep -qiE "validation error|VUID-" "$TMP/rval1.err" "$TMP/rval2.err"; then
        echo "FAIL: Khronos Validation Layers reported errors on RADV:"
        cat "$TMP/rval1.err" "$TMP/rval2.err"
        exit 1
    fi
    echo "  ok: Cat 4b RADV + VK_LAYER_KHRONOS_validation passed (0 validation errors)"
fi

# 4c. Lavapipe + Khronos Validation Layers (reduced dimensions)
if gpu_has lavapipe "Cat 4c Lavapipe + validation layers" validate; then
    FICSH_GPU_BACKEND=lavapipe FICSH_GPU_VK_VALIDATE=1 "$TMP/sgemm_host" 67 >"$TMP/lval1.out" 2>"$TMP/lval1.err"
    grep -q "PASS sgemm_tiled backend=lavapipe" "$TMP/lval1.out"
    FICSH_GPU_BACKEND=lavapipe FICSH_GPU_VK_VALIDATE=1 "$TMP/scanhist_host" 8192 >"$TMP/lval2.out" 2>"$TMP/lval2.err"
    grep -q "PASS scan_hist backend=lavapipe" "$TMP/lval2.out"
    if grep -qiE "validation error|VUID-" "$TMP/lval1.err" "$TMP/lval2.err"; then
        echo "FAIL: Khronos Validation Layers reported errors on Lavapipe:"
        cat "$TMP/lval1.err" "$TMP/lval2.err"
        exit 1
    fi
    echo "  ok: Cat 4c Lavapipe + VK_LAYER_KHRONOS_validation passed (0 validation errors)"
fi

# 4d. Native AMD gfx1101 ROCr HSA
if gpu_has amd "Cat 4d native AMD sgemm_tiled and scan_hist"; then
    FICSH_GPU_BACKEND=amd "$TMP/sgemm_host" | grep -q "PASS sgemm_tiled backend=amd"
    FICSH_GPU_BACKEND=amd "$TMP/scanhist_host" | grep -q "PASS scan_hist backend=amd"
    echo "  ok: Cat 4d RX 7800 XT Native gfx1101 ROCr HSA sgemm_tiled & scan_hist passed"
fi

# 5. Live Strategy B barrier-safe trap-134 verification (zero barrier deadlock)
run_trap_b_check() {
    local label="$1"
    shift
    set +e
    env "$@" timeout 15 "$TMP/trapb_host" >"$TMP/tb_out.txt" 2>"$TMP/tb_err.txt"
    local rc=$?
    set -e
    if [ "$rc" -ne 134 ]; then
        echo "FAIL: [$label] trap_before_barrier exited with $rc instead of 134"
        cat "$TMP/tb_err.txt"
        exit 1
    fi
    grep -q "\[ficsh-gpu trap\]" "$TMP/tb_err.txt"
    grep -q "idx=256" "$TMP/tb_err.txt"
    grep -q "len=256" "$TMP/tb_err.txt"
    grep -q "(index out of bounds)" "$TMP/tb_err.txt"
    echo "  ok: [$label] Strategy B trap-134 (0 barrier deadlock): $(tr -d '\r' < "$TMP/tb_err.txt" | head -n1)"
}

if gpu_has vulkan "Cat 5 RADV Strategy B trap"; then run_trap_b_check "RADV Vulkan 1.4" FICSH_GPU_BACKEND=vulkan; fi
if gpu_has lavapipe "Cat 5 Lavapipe Strategy B trap" validate; then run_trap_b_check "Lavapipe + Validation" FICSH_GPU_BACKEND=lavapipe FICSH_GPU_VK_VALIDATE=1; fi
if gpu_has amd "Cat 5 native AMD Strategy B trap"; then run_trap_b_check "Native AMD gfx1101 ROCr" FICSH_GPU_BACKEND=amd; fi

# 6. Watchdog abort verification: deliberate runaway loop aborted safely with trap kind=6 (watchdog)
cat > "$TMP/wdog_inf.fsc" << 'EOF'
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn inf_loop_k(out: []global u32, start: u32) {
    let i = @global_id_x()
    var x: u32 = start + i
    while x < 4294967295u32 {
        x += 1u32
    }
    out[i] = x
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 1 }
    var q = gpu_queue(&dev)
    var obuf = gpu_alloc[u32](&dev, 64)
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    let rc = @gpu_launch(&q, cfg, inf_loop_k, gpu_slice[u32](&obuf), 0u32)
    gpu_free[u32](&dev, &obuf)
    gpu_shutdown(&dev)
    return rc
}
EOF
mkdir -p "$TMP/wdog_amd"
"$FICSHC" -O2 --gpu=amd:gfx1101 --gpu-watchdog=1000 --gpu-emit-only --gpu-emit-dir="$TMP/wdog_amd" "$TMP/wdog_inf.fsc"
if gpu_tool llvm "Cat 6 offline watchdog verifier"; then
    python3 "$ROOT/tools/verify_amd_hsaco.py" --require-watchdog "$TMP/wdog_amd/inf_loop_k.hsaco"
fi
"$FICSHC" -O2 --gpu-watchdog=1000 "$TMP/wdog_inf.fsc" -o "$TMP/wdog_host"
if gpu_has amd "Cat 6 watchdog abort on native AMD"; then
    set +e
    FICSH_GPU_BACKEND=amd timeout 10s "$TMP/wdog_host" >"$TMP/wdog_out.txt" 2>"$TMP/wdog_err.txt"
    wrc=$?
    set -e
    if [ "$wrc" -ne 134 ]; then
        echo "FAIL: watchdog abort exited with $wrc instead of 134"
        cat "$TMP/wdog_err.txt"
        exit 1
    fi
    grep -q "kind=6" "$TMP/wdog_err.txt"
    grep -q "(watchdog: a loop ran more than --gpu-watchdog iterations)" "$TMP/wdog_err.txt"
    echo "  ok: Cat 6 runaway-loop --gpu-watchdog=1000 safe abort (kind=6): $(tr -d '\r' < "$TMP/wdog_err.txt" | head -n1)"
fi

gpu_summary
echo "PASS: all Phase 1B GPU checks passed"
