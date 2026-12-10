#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
#
# `--gpu=off` on programs that contain kernels: host-only build, @gpu_launch == GPU_ERR_UNSUPPORTED (-4),
# gpu_init reports no device, and `when gpu == "off"|"on"`. Needs no GPU, no driver, and no simulator.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
# shellcheck source=tests/gpu/gpu_env.sh
source "$ROOT/tests/gpu/gpu_env.sh"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

cat > "$TMP/off_launch.fsc" << 'FSEOF'
import std.io
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn bump(y: []global f32, a: f32, n: u32) {
    let i = @global_id_x()
    if i < n { y[i] = y[i] + a }
}

@kernel(workgroup = [32, 1, 1])
fn noargs() {
    let _i = @global_id_x()
}

fn launch_cfg() -> GpuLaunchCfg {
    return GpuLaunchCfg {
        grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
}

fn main() -> i64 {
    var dev = gpu_init(0)
    var valid: i64 = 0
    if gpu_is_valid(&dev) { valid = 1 }
    io_print("init valid="); io_print_i64(valid); io_println("")
    io_print("backend="); io_println(gpu_backend_name(&dev))
    var q = gpu_queue(&dev)
    var buf = gpu_alloc[f32](&dev, 64)
    let cfg = launch_cfg()
    let rc1 = @gpu_launch(&q, cfg, bump, gpu_slice(&buf), 1.0f32, 64u32)
    io_print("launch bump rc="); io_print_i64(rc1); io_println("")
    // result ignored
    @gpu_launch(&q, cfg, noargs)
    let rc2 = @gpu_launch(&q, cfg, noargs)
    io_print("launch noargs rc="); io_print_i64(rc2); io_println("")
    var k: i64 = 0
    var last: i64 = 0
    while k < 3 {
        last = @gpu_launch(&q, cfg, bump, gpu_slice(&buf), 2.0f32, 64u32)
        k += 1
    }
    io_print("launch loop rc="); io_print_i64(last); io_println("")
    gpu_free(&dev, &buf)
    gpu_shutdown(&dev)
    return 0
}
FSEOF

cat > "$TMP/off_lib.fsc" << 'FSEOF'
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn addone(y: []global f32, n: u32) {
    let i = @global_id_x()
    if i < n { y[i] = y[i] + 1.0f32 }
}

@export
fn off_lib_launch_rc() -> i64 {
    var dev = gpu_init(0)
    var q = gpu_queue(&dev)
    var dy = gpu_alloc[f32](&dev, 64)
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    let rc = @gpu_launch(&q, cfg, addone, gpu_slice(&dy), 64u32)
    gpu_free(&dev, &dy)
    gpu_shutdown(&dev)
    return rc
}
FSEOF

cat > "$TMP/off_when.fsc" << 'FSEOF'
import std.io
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn k(y: []global f32) { y[@global_id_x()] = 1.0f32 }

fn main() -> i64 {
    when gpu == "off" {
        io_println("gpu=off")
    } else when gpu == "on" {
        io_println("gpu=on")
    }
    return 0
}
FSEOF

EXPECT=$'init valid=0\nbackend=none\nlaunch bump rc=-4\nlaunch noargs rc=-4\nlaunch loop rc=-4'

echo "=== --gpu=off host-only build ==="
for o in -O0 -O2 -O3; do
    "$FICSHC" $o --gpu=off "$TMP/off_launch.fsc" -o "$TMP/off"
    [ "$("$TMP/off")" = "$EXPECT" ] || { echo "FAIL: output at $o"; exit 1; }
    out_env="$(FICSH_GPU_BACKEND=vulkan "$TMP/off")"
    printf '%s\n' "$out_env" | grep -q 'init valid=0' || { echo "FAIL: env override opened a device"; exit 1; }
done
echo "  ok: init valid=0, backend=none, every launch -4 (-O0/-O2/-O3, FICSH_GPU_BACKEND ignored)"

for m in off fast verified strict provenance tsan full; do
    "$FICSHC" --memory=$m --gpu=off "$TMP/off_launch.fsc" -o "$TMP/off_$m"
    [ "$("$TMP/off_$m")" = "$EXPECT" ] || { echo "FAIL: --memory=$m"; exit 1; }
done
echo "  ok: all 7 memory modes"

# No GPU code in the binary: no fat-binary magic; the default build has it.
"$FICSHC" --gpu=off "$TMP/off_launch.fsc" -o "$TMP/off"
"$FICSHC" "$TMP/off_launch.fsc" -o "$TMP/dflt"
if grep -q FICSHGPU "$TMP/off"; then echo "FAIL: FICSHGPU bundle in --gpu=off binary"; exit 1; fi
grep -q FICSHGPU "$TMP/dflt" || { echo "FAIL: default build lost its bundle"; exit 1; }
echo "  ok: no GPU bundle under off, default build keeps it"

# Live check, only when a GPU is present and live tests are enabled: the default build still launches.
if [ "${FICSH_GPU_LIVE:-1}" != "0" ]; then
    "$TMP/dflt" > "$TMP/dflt.out"
    if grep -q 'init valid=1' "$TMP/dflt.out"; then
        grep -q 'launch bump rc=0' "$TMP/dflt.out" || { echo "FAIL: default build launch"; exit 1; }
        echo "  ok: default build launches on the local GPU"
    else
        echo "  skip: live default-build launch -- no GPU device"
        GPU_SKIPPED=$((GPU_SKIPPED + 1))
    fi
else
    echo "  skip: live default-build launch -- live steps disabled (FICSH_GPU_LIVE=0)"
    GPU_SKIPPED=$((GPU_SKIPPED + 1))
fi

echo "=== all 6 targets ==="
for t in x86_64-linux aarch64-linux aarch64-android x86_64-windows aarch64-macos x86_64-macos; do
    "$FICSHC" --target=$t --gpu=off "$TMP/off_launch.fsc" -o "$TMP/o_$t"
done
echo "  ok: host-only build for 6 targets"

echo "=== --shared ==="
"$FICSHC" --shared --gpu=off "$TMP/off_lib.fsc" -o "$TMP/off_lib.so"
if [ "$(uname -s)-$(uname -m)" = "Linux-x86_64" ]; then
    python3 -I - "$TMP/off_lib.so" <<'PYEOF'
import ctypes, sys
l = ctypes.CDLL(sys.argv[1]); l.off_lib_launch_rc.restype = ctypes.c_long
assert l.off_lib_launch_rc() == -4
PYEOF
    echo "  ok: library launch returns -4"
fi

echo "=== --check, frontend checks and the key ==="
"$FICSHC" --check --gpu=off "$TMP/off_launch.fsc"
cat > "$TMP/bad.fsc" <<'FSEOF'
import std.gpu
@kernel(workgroup = [64, 1, 1])
fn k(y: []global f32) -> i64 { return 1 }
fn main() -> i64 { return 0 }
FSEOF
if "$FICSHC" --gpu=off "$TMP/bad.fsc" -o "$TMP/bad" 2> "$TMP/err"; then echo "FAIL: bad kernel accepted"; exit 1; fi
grep -q "'@kernel' function must return void" "$TMP/err" || { echo "FAIL: kernel diagnostic lost"; exit 1; }
"$FICSHC" --gpu=off "$TMP/off_when.fsc" -o "$TMP/w" && [ "$("$TMP/w")" = "gpu=off" ]
"$FICSHC" "$TMP/off_when.fsc" -o "$TMP/w2" && [ "$("$TMP/w2")" = "gpu=on" ]
echo "  ok: --check, kernel diagnostics, when gpu"

echo "=== rejected combinations ==="
if "$FICSHC" --gpu=off --gpu-emit-only "$TMP/off_launch.fsc" 2> "$TMP/err"; then echo "FAIL: off + emit-only accepted"; exit 1; fi
grep -q -- '--gpu-emit-only needs GPU targets' "$TMP/err" || { echo "FAIL: message"; exit 1; }
if "$FICSHC" --gpu=off,vulkan:1.4 "$TMP/off_launch.fsc" -o "$TMP/x" 2> "$TMP/err"; then echo "FAIL: mixed list accepted"; exit 1; fi
grep -q 'invalid --gpu target' "$TMP/err"
echo "  ok: off + --gpu-emit-only and off,<target> are rejected"

echo "=== non-GPU programs are untouched ==="
printf 'import std.io\nfn main() -> i64 { io_println("hi"); return 0 }\n' > "$TMP/hi.fsc"
"$FICSHC" "$TMP/hi.fsc" -o "$TMP/hi_a"; "$FICSHC" --gpu=off "$TMP/hi.fsc" -o "$TMP/hi_b"
cmp "$TMP/hi_a" "$TMP/hi_b"
echo "  ok: identical binary with and without --gpu=off"

gpu_summary
echo "PASS: test_c6_gpu_off.sh"
