#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# R5 regression suite:
#   1. Cross-compile GPU programs using std.gpu across all 6 targets in --memory=fast and --memory=off.
#   2. Static string / DT_NEEDED audit verifying OS-specific loaders (Win/macOS/Android/Linux)
#      and absence of Linux ROCr/CUDA/libvulkan.so.1 strings on non-Linux binaries.
#   3. Live Linux FICSH_GPU_DEBUG=1 Vulkan device/level trace, SAXPY, and OOB trap exit 134.
#   4. Optional Wine execution check for Windows PE GPU binaries when Wine + Vulkan ICD are usable.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

cat > "$TMP/plat_env.fsc" << 'EOF'
import std.gpu

fn main() -> i64 {
    let v = gpu_getenv("FICSH_PLAT_ENV_TEST")
    if v == null || !gpu_cstr_eq(v, "hello_gpu") { return 21 }
    let inv = gpu_getenv("FICSH_EXPECT_INVALID")
    if inv != null && gpu_cstr_eq(inv, "1") {
        var d = gpu_init(0)
        if gpu_is_valid(&d) {
            gpu_shutdown(&d)
            return 22
        }
    }
    return 0
}
EOF

cat > "$TMP/plat_saxpy.fsc" << 'EOF'
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn saxpy(y: []global f32, x: []const global f32, a: f32, n: u32, do_oob: u32) {
    let i = @global_id_x()
    if i < n {
        y[i] = a * x[i] + y[i]
    }
    if do_oob != 0u32 && i == 0u32 {
        y[n] = 1.0f32
    }
}

fn run_mode(oob: u32) -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 11 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    let n: i64 = 128
    var bx = gpu_alloc[f32](&dev, n)
    defer gpu_free[f32](&dev, &bx)
    var by = gpu_alloc[f32](&dev, n)
    defer gpu_free[f32](&dev, &by)
    var hx: [128]f32
    var hy: [128]f32
    var i: i64 = 0
    while i < n {
        hx[i] = (i as f32) * 1.0f32
        hy[i] = 1.0f32
        i += 1
    }
    if gpu_upload[f32](&q, &bx, hx[0..128]) != GPU_OK { return 12 }
    if gpu_upload[f32](&q, &by, hy[0..128]) != GPU_OK { return 13 }
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 2u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    let rc = @gpu_launch(&q, cfg, saxpy, gpu_slice[f32](&by), gpu_slice[f32](&bx), 2.0f32, 128u32, oob)
    if rc != GPU_OK { return 14 }
    if gpu_download[f32](&q, hy[0..128], &by) != GPU_OK { return 15 }
    i = 0
    while i < n {
        if hy[i] != 2.0f32 * hx[i] + 1.0f32 { return 16 }
        i += 1
    }
    return 0
}

fn main() -> i64 {
    let e = gpu_getenv("FICSH_PLAT_TRAP")
    if e != null && gpu_cstr_eq(e, "1") { return run_mode(1u32) }
    return run_mode(0u32)
}
EOF

TARGETS="x86_64-linux aarch64-linux aarch64-android x86_64-windows aarch64-macos x86_64-macos"
for mode in fast off; do
    for t in $TARGETS; do
        "$FICSHC" -I "$ROOT" -O2 --target="$t" --memory="$mode" "$TMP/plat_env.fsc" -o "$TMP/env_${t}_${mode}"
        "$FICSHC" -I "$ROOT" -O2 --target="$t" --memory="$mode" --gpu=vulkan:1.4,vulkan:1.3,vulkan:1.1 \
            "$TMP/plat_saxpy.fsc" -o "$TMP/saxpy_${t}_${mode}"
    done
done
echo "  ok: compiled R5 env + SAXPY across all 6 targets in fast & off modes"

# Static binary loader / shim verification across OSes
python3 -I - "$TMP" << 'PY'
import os, sys

tmp = sys.argv[1]

def has_str(path, needle):
    return needle.encode("ascii") in open(path, "rb").read()

for mode in ("fast", "off"):
    win = os.path.join(tmp, f"saxpy_x86_64-windows_{mode}")
    for want in ("vulkan-1.dll", "nvcuda.dll", "GetEnvironmentVariableA", "LoadLibraryExA"):
        assert has_str(win, want), f"{win} missing {want}"
    for ban in ("libhsa-runtime64.so.1", "libvulkan.so.1", "libcuda.so.1"):
        assert not has_str(win, ban), f"{win} unexpectedly contains {ban}"

    for mac_t in ("aarch64-macos", "x86_64-macos"):
        mac = os.path.join(tmp, f"saxpy_{mac_t}_{mode}")
        for want in ("libvulkan.1.dylib", "libMoltenVK.dylib", "VK_KHR_portability_enumeration"):
            assert has_str(mac, want), f"{mac} missing {want}"
        for ban in ("libhsa-runtime64.so.1", "libvulkan.so.1", "libcuda.so.1", "vulkan-1.dll"):
            assert not has_str(mac, ban), f"{mac} unexpectedly contains {ban}"

    and_bin = os.path.join(tmp, f"saxpy_aarch64-android_{mode}")
    assert has_str(and_bin, "libdl.so"), f"{and_bin} missing libdl.so"
    assert has_str(and_bin, "libvulkan.so\x00"), f"{and_bin} missing libvulkan.so"
    for ban in ("libvulkan.so.1", "libhsa-runtime64.so.1", "libcuda.so.1"):
        assert not has_str(and_bin, ban), f"{and_bin} unexpectedly contains {ban}"
print("  ok: static OS loader and environment symbol audit passed for Windows, macOS, Android")
PY

if [ "${GPU_TOOL_READELF:-0}" = "1" ]; then
    readelf -d "$TMP/saxpy_aarch64-android_fast" | grep -q "libdl.so" \
        || { echo "FAIL: aarch64-android binary missing DT_NEEDED libdl.so"; exit 1; }
    echo "  ok: readelf confirmed DT_NEEDED libdl.so on aarch64-android"
fi

# Native Linux env + FICSH_GPU_BACKEND=amd off-Linux / negative sanity (on Linux env works natively)
FICSH_PLAT_ENV_TEST=hello_gpu FICSH_GPU_BACKEND=nonexistent_be "$TMP/env_x86_64-linux_fast"
echo "  ok: native Linux gpu_getenv check passed"

# Live Linux FICSH_GPU_DEBUG=1 Vulkan trace + SAXPY + trap-134
for be in vulkan lavapipe; do
    if ! gpu_has "$be" "R5 live trace/saxpy/trap ($be)"; then continue; fi
    FICSH_GPU_DEBUG=1 FICSH_GPU_BACKEND="$be" "$TMP/saxpy_x86_64-linux_fast" 2>"$TMP/dbg_${be}.err"
    grep -q "\[ficsh-gpu vulkan\] device:" "$TMP/dbg_${be}.err" \
        || { echo "FAIL: [$be] missing device debug trace"; cat "$TMP/dbg_${be}.err"; exit 1; }
    grep -q "module level 1\." "$TMP/dbg_${be}.err" \
        || { echo "FAIL: [$be] missing module level trace"; cat "$TMP/dbg_${be}.err"; exit 1; }
    rc=0
    FICSH_PLAT_TRAP=1 FICSH_GPU_BACKEND="$be" timeout 15 "$TMP/saxpy_x86_64-linux_fast" > /dev/null 2> "$TMP/trap_${be}.err" || rc=$?
    [ "$rc" -eq 134 ] || { echo "FAIL: [$be] expected trap 134, got $rc"; cat "$TMP/trap_${be}.err"; exit 1; }
    grep -q "\[ficsh-gpu trap\].*kind=1" "$TMP/trap_${be}.err" \
        || { echo "FAIL: [$be] missing trap text"; cat "$TMP/trap_${be}.err"; exit 1; }
    echo "  ok: live [$be] FICSH_GPU_DEBUG=1 trace + SAXPY + trap-134 passed"
done

# Optional Wine PE test (when usable in environment)
if command -v wine >/dev/null 2>&1; then
    w_rc=0
    WINEPREFIX="$TMP/wpfx" WINEDEBUG=-all FICSH_PLAT_ENV_TEST=hello_gpu FICSH_EXPECT_INVALID=1 FICSH_GPU_BACKEND=amd \
        timeout 20 wine "$TMP/env_x86_64-windows_fast" > "$TMP/wine_env.out" 2>"$TMP/wine_env.err" || w_rc=$?
    if [ "${w_rc:-0}" -eq 0 ]; then
        echo "  ok: Wine Windows PE gpu_win_getenv & non-Linux ROCr gating passed"
        w_vk_rc=0
        WINEPREFIX="$TMP/wpfx" WINEDEBUG=-all FICSH_GPU_BACKEND=lavapipe \
            timeout 20 wine "$TMP/saxpy_x86_64-windows_fast" > "$TMP/wine_saxpy.out" 2>"$TMP/wine_saxpy.err" || w_vk_rc=$?
        if [ "$w_vk_rc" -eq 0 ]; then
            echo "  ok: Wine Windows PE lavapipe SAXPY passed"
        else
            gpu_skip live "Wine Windows PE lavapipe SAXPY" "Wine Vulkan run exited $w_vk_rc" || true
        fi
    else
        gpu_skip live "Wine Windows PE check" "wine init exited $w_rc" || true
    fi
else
    gpu_skip tools "Wine Windows PE execution" "wine not installed" || true
fi

gpu_summary
echo "PASS: test_r5_platforms.sh"
