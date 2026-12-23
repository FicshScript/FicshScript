#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
#
# Build a portable x86_64-linux NVIDIA CI verification bundle with fat SASS+PTX
# binaries across SM 6.1..SM 12.0, standalone verified .cubin/.ptx artifacts,
# and a standalone runner script (run_nvidia_ci.sh) for community/cloud GPUs.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-build/nvidia_ci}"
FICSHC="${2:-$ROOT/build/ficshc}"
VERIFIER="$ROOT/tools/verify_nv_cubin.py"

case "$OUT" in
    /*) ;;
    *) OUT="$ROOT/$OUT" ;;
esac

if [ ! -x "$FICSHC" ]; then
    echo "FAIL: ficshc binary not found at $FICSHC"
    exit 1
fi

NV_TARGETS="nvidia:sm_61,nvidia:sm_75,nvidia:sm_80,nvidia:sm_86,nvidia:sm_89,nvidia:sm_90,nvidia:sm_100,nvidia:sm_120,nvidia-ptx:sm_75,nvidia-ptx:sm_89,nvidia-ptx:sm_120"

mkdir -p "$OUT/src" "$OUT/artifacts"
cp "$VERIFIER" "$OUT/verify_nv_cubin.py"

cat > "$OUT/src/nv_vec_add.fsc" << 'EOF'
// Copyright (c) 2026 Gavin
// SPDX-License-Identifier: FSPL-1.0

import std.os
import std.mem
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn vec_add_k(out: []global f32, a: []const global f32, b: []const global f32, n: u32) {
    let i = @global_id_x()
    if i < n {
        out[i] = a[i] + b[i]
    }
}

fn write_str(fd: i64, s: *const u8) {
    var l: i64 = 0
    while s[l] != 0u8 { l += 1 }
    let _ = os_write(fd, s, l)
}

fn main() -> i64 {
    let n: i64 = 4096
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) {
        write_str(OS_STDERR, "FAIL: nv_vec_add gpu_init failed\n")
        return 1
    }
    var q = gpu_queue(&dev)

    let pa = heap_alloc(n * sizeof(f32))
    let pb = heap_alloc(n * sizeof(f32))
    let pc = heap_alloc(n * sizeof(f32))
    let ha = (pa as *f32)[0..n]
    let hb = (pb as *f32)[0..n]
    let hc = (pc as *f32)[0..n]
    var i: i64 = 0
    while i < n {
        ha[i] = (i as f32) * 0.5f32
        hb[i] = ((n - i) as f32) * 0.25f32
        hc[i] = -1.0f32
        i += 1
    }

    var da = gpu_alloc[f32](&dev, n)
    var db = gpu_alloc[f32](&dev, n)
    var dc = gpu_alloc[f32](&dev, n)
    var err: i64 = 0
    if gpu_upload[f32](&q, &da, ha) != GPU_OK { err = 1 }
    if err == 0 && gpu_upload[f32](&q, &db, hb) != GPU_OK { err = 2 }

    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    if err == 0 && @gpu_launch(&q, cfg, vec_add_k, gpu_slice[f32](&dc), gpu_const_slice[f32](&da), gpu_const_slice[f32](&db), n as u32) != GPU_OK {
        err = 3
    }
    if err == 0 && gpu_download[f32](&q, hc, &dc) != GPU_OK { err = 4 }

    if err == 0 {
        i = 0
        while i < n {
            let exp = ha[i] + hb[i]
            var d = hc[i] - exp
            if d < 0.0f32 { d = -d }
            if d > 0.0001f32 {
                write_str(OS_STDERR, "FAIL: nv_vec_add mismatch\n")
                err = 5
                break
            }
            i += 1
        }
    }

    if err == 0 {
        write_str(OS_STDOUT, "PASS nv_vec_add backend=")
        write_str(OS_STDOUT, gpu_backend_name(&dev))
        write_str(OS_STDOUT, "\n")
    }
    let _ = gpu_sync(&q)
    gpu_free[f32](&dev, &da)
    gpu_free[f32](&dev, &db)
    gpu_free[f32](&dev, &dc)
    gpu_shutdown(&dev)
    heap_free(pa)
    heap_free(pb)
    heap_free(pc)
    return err
}
EOF

cat > "$OUT/src/nv_sgemm_const_generic.fsc" << 'EOF'
// Copyright (c) 2026 Gavin
// SPDX-License-Identifier: FSPL-1.0

import std.os
import std.mem
import std.gpu

@kernel(workgroup = [16, 16, 1])
fn sgemm_cg[T, const TILE: u32](c: []global T, a: []const global T, b: []const global T, m: u32, n: u32, k: u32) {
    @shared var tile_a: [TILE * TILE]T
    @shared var tile_b: [TILE * TILE]T

    let tx = @local_id_x()
    let ty = @local_id_y()
    let row = @workgroup_id_y() * TILE + ty
    let col = @workgroup_id_x() * TILE + tx

    var acc: T = 0.0f32 as T
    let tiles = (k + TILE - 1u32) / TILE
    var t: u32 = 0u32
    while t < tiles {
        let a_col = t * TILE + tx
        if row < m && a_col < k {
            tile_a[ty * TILE + tx] = a[row * k + a_col]
        } else {
            tile_a[ty * TILE + tx] = 0.0f32 as T
        }
        let b_row = t * TILE + ty
        if b_row < k && col < n {
            tile_b[ty * TILE + tx] = b[b_row * n + col]
        } else {
            tile_b[ty * TILE + tx] = 0.0f32 as T
        }
        @barrier_workgroup()
        var ii: u32 = 0u32
        while ii < TILE {
            acc = acc + tile_a[ty * TILE + ii] * tile_b[ii * TILE + tx]
            ii += 1u32
        }
        @barrier_workgroup()
        t += 1u32
    }
    if row < m && col < n {
        c[row * n + col] = acc
    }
}

fn write_str(fd: i64, s: *const u8) {
    var l: i64 = 0
    while s[l] != 0u8 { l += 1 }
    let _ = os_write(fd, s, l)
}

fn main() -> i64 {
    let m: i64 = 64
    let n: i64 = 64
    let k: i64 = 64
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) {
        write_str(OS_STDERR, "FAIL: nv_sgemm_const_generic gpu_init failed\n")
        return 1
    }
    var q = gpu_queue(&dev)

    let na = m * k; let nb = k * n; let nc = m * n
    let pa = heap_alloc(na * sizeof(f32))
    let pb = heap_alloc(nb * sizeof(f32))
    let pc = heap_alloc(nc * sizeof(f32))
    let ha = (pa as *f32)[0..na]
    let hb = (pb as *f32)[0..nb]
    let hc = (pc as *f32)[0..nc]

    var i: i64 = 0
    while i < na { ha[i] = (((i % 13) - 6) as f32) * 0.125f32; i += 1 }
    i = 0
    while i < nb { hb[i] = (((i % 17) - 8) as f32) * 0.0625f32; i += 1 }
    i = 0
    while i < nc { hc[i] = -777.0f32; i += 1 }

    var da = gpu_alloc[f32](&dev, na)
    var db = gpu_alloc[f32](&dev, nb)
    var dc = gpu_alloc[f32](&dev, nc)
    var err: i64 = 0
    if gpu_upload[f32](&q, &da, ha) != GPU_OK { err = 1 }
    if err == 0 && gpu_upload[f32](&q, &db, hb) != GPU_OK { err = 2 }

    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 4u32, y: 4u32, z: 1u32 },
        workgroup: Dim3 { x: 16u32, y: 16u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    if err == 0 && @gpu_launch(&q, cfg, sgemm_cg[f32, 16], gpu_slice[f32](&dc), gpu_const_slice[f32](&da), gpu_const_slice[f32](&db), m as u32, n as u32, k as u32) != GPU_OK {
        err = 3
    }
    if err == 0 && gpu_download[f32](&q, hc, &dc) != GPU_OK { err = 4 }

    if err == 0 {
        var r: i64 = 0
        while r < m && err == 0 {
            var c: i64 = 0
            while c < n {
                var sum: f32 = 0.0f32
                var kk: i64 = 0
                while kk < k {
                    sum = sum + ha[r * k + kk] * hb[kk * n + c]
                    kk += 1
                }
                var d = hc[r * n + c] - sum
                if d < 0.0f32 { d = -d }
                if d > 0.001f32 {
                    write_str(OS_STDERR, "FAIL: nv_sgemm_const_generic mismatch\n")
                    err = 5
                    break
                }
                c += 1
            }
            r += 1
        }
    }

    if err == 0 {
        write_str(OS_STDOUT, "PASS nv_sgemm_const_generic backend=")
        write_str(OS_STDOUT, gpu_backend_name(&dev))
        write_str(OS_STDOUT, "\n")
    }
    let _ = gpu_sync(&q)
    gpu_free[f32](&dev, &da)
    gpu_free[f32](&dev, &db)
    gpu_free[f32](&dev, &dc)
    gpu_shutdown(&dev)
    heap_free(pa); heap_free(pb); heap_free(pc)
    return err
}
EOF

cat > "$OUT/src/nv_async_xfer.fsc" << 'EOF'
// Copyright (c) 2026 Gavin
// SPDX-License-Identifier: FSPL-1.0

import std.os
import std.mem
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn scale_k(out: []global u32, inp: []const global u32, n: u32) {
    let i = @global_id_x()
    if i < n {
        out[i] = inp[i] * 3u32 + 7u32
    }
}

fn write_str(fd: i64, s: *const u8) {
    var l: i64 = 0
    while s[l] != 0u8 { l += 1 }
    let _ = os_write(fd, s, l)
}

fn main() -> i64 {
    let n: i64 = 512
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 1 }
    var caps: GpuDeviceCaps
    if gpu_device_caps(&dev, &caps) != GPU_OK { gpu_shutdown(&dev); return 2 }
    var q = gpu_queue(&dev)

    let pi = heap_alloc(n * sizeof(u32))
    let po = heap_alloc(n * sizeof(u32))
    let hi = (pi as *u32)[0..n]
    let ho = (po as *u32)[0..n]
    var i: i64 = 0
    while i < n {
        hi[i] = (i as u32) + 10u32
        ho[i] = 0u32
        i += 1
    }

    var di = gpu_alloc[u32](&dev, n)
    var do_buf = gpu_alloc[u32](&dev, n)
    var t_up: u64 = 0u64
    var t_dn: u64 = 0u64
    var err: i64 = 0
    if gpu_upload_async[u32](&dev, &di, pi as *const u8, n * sizeof(u32), &t_up) != GPU_OK { err = 3 }
    if err == 0 && gpu_wait(&dev, t_up) != GPU_OK { err = 4 }

    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 8u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    if err == 0 && @gpu_launch(&q, cfg, scale_k, gpu_slice[u32](&do_buf), gpu_const_slice[u32](&di), n as u32) != GPU_OK {
        err = 5
    }
    if err == 0 && gpu_sync(&q) != GPU_OK { err = 6 }
    if err == 0 && gpu_download_async[u32](&dev, po as *u8, &do_buf, n * sizeof(u32), &t_dn) != GPU_OK { err = 7 }
    if err == 0 && gpu_wait(&dev, t_dn) != GPU_OK { err = 8 }

    if err == 0 {
        i = 0
        while i < n {
            let exp = ((i as u32) + 10u32) * 3u32 + 7u32
            if ho[i] != exp {
                write_str(OS_STDERR, "FAIL: nv_async_xfer mismatch\n")
                err = 9
                break
            }
            i += 1
        }
    }

    if err == 0 {
        write_str(OS_STDOUT, "PASS nv_async_xfer backend=")
        write_str(OS_STDOUT, gpu_backend_name(&dev))
        write_str(OS_STDOUT, "\n")
    }
    gpu_free[u32](&dev, &di)
    gpu_free[u32](&dev, &do_buf)
    gpu_shutdown(&dev)
    heap_free(pi); heap_free(po)
    return err
}
EOF

cat > "$OUT/src/nv_watchdog_abort.fsc" << 'EOF'
// Copyright (c) 2026 Gavin
// SPDX-License-Identifier: FSPL-1.0

import std.gpu

@kernel(workgroup = [64, 1, 1])
fn spin_forever_k(out: []global u32, limit: u32) {
    let i = @global_id_x()
    var x = i + 1u32
    while x != 0u32 {
        x = (x + 1u32) | 1u32
    }
    if i < limit {
        out[i] = x
    }
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 1 }
    var q = gpu_queue(&dev)
    var dbuf = gpu_alloc[u32](&dev, 64)
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    let rc = @gpu_launch(&q, cfg, spin_forever_k, gpu_slice[u32](&dbuf), 64u32)
    gpu_free[u32](&dev, &dbuf)
    gpu_shutdown(&dev)
    return rc
}
EOF

# Compile fat x86_64-linux binaries (all 8 SASS SM targets + 3 PTX targets)
"$FICSHC" -O2 --target=x86_64-linux --gpu="$NV_TARGETS" "$OUT/src/nv_vec_add.fsc" -o "$OUT/nv_vec_add"
"$FICSHC" -O2 --target=x86_64-linux --gpu="$NV_TARGETS" "$OUT/src/nv_sgemm_const_generic.fsc" -o "$OUT/nv_sgemm_const_generic"
"$FICSHC" -O2 --target=x86_64-linux --gpu="$NV_TARGETS" "$ROOT/tests/gpu/p1b_scan_hist.fsc" -o "$OUT/nv_scan_hist"
"$FICSHC" -O2 --target=x86_64-linux --gpu="$NV_TARGETS" "$OUT/src/nv_async_xfer.fsc" -o "$OUT/nv_async_xfer"
"$FICSHC" -O2 --target=x86_64-linux --gpu="$NV_TARGETS" "$ROOT/tests/gpu/p1b_strategy_b_trap.fsc" -o "$OUT/nv_trap_strategy_b"
"$FICSHC" -O2 --target=x86_64-linux --gpu="$NV_TARGETS" --gpu-watchdog=1000 "$OUT/src/nv_watchdog_abort.fsc" -o "$OUT/nv_watchdog_abort"

# Emit standalone .cubin + .ptx artifacts and verify offline
"$FICSHC" -O2 --gpu="$NV_TARGETS" --gpu-emit-only --gpu-emit-dir="$OUT/artifacts" "$OUT/src/nv_vec_add.fsc"
"$FICSHC" -O2 --gpu="$NV_TARGETS" --gpu-emit-only --gpu-emit-dir="$OUT/artifacts" "$OUT/src/nv_sgemm_const_generic.fsc"
"$FICSHC" -O2 --gpu="$NV_TARGETS" --gpu-watchdog=1000 --gpu-emit-only --gpu-emit-dir="$OUT/artifacts" "$OUT/src/nv_watchdog_abort.fsc"

for f in "$OUT"/artifacts/*.cubin; do
    base="$(basename "$f")"
    case "$base" in
        spin_forever_k*) python3 "$VERIFIER" --require-watchdog "$f" >/dev/null ;;
        *)               python3 "$VERIFIER" "$f" >/dev/null ;;
    esac
done
for f in "$OUT"/artifacts/*.ptx; do
    base="$(basename "$f")"
    case "$base" in
        spin_forever_k*) python3 "$VERIFIER" --ptx --require-watchdog "$f" >/dev/null ;;
        *)               python3 "$VERIFIER" --ptx "$f" >/dev/null ;;
    esac
done

cat > "$OUT/run_nvidia_ci.sh" << 'EOF'
#!/usr/bin/env bash
# Standalone NVIDIA hardware CI runner (native SASS + FICSH_GPU_NV_PREFER_PTX=1)
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
# Exit 77 (skipped) with a message instead of "gpu_init failed" when this machine has no NVIDIA GPU.
if [ ! -c /dev/nvidiactl ] || ! ldconfig -p 2>/dev/null | grep -q 'libcuda\.so\.1'; then
    echo "SKIP: no NVIDIA GPU runtime on this machine (needs /dev/nvidiactl and libcuda.so.1). Nothing was run; no attestation was written."
    exit 77
fi
GPU_NAME="unknown"
SM_RAW="unknown"
if command -v nvidia-smi >/dev/null 2>&1; then
    GPU_NAME="$(nvidia-smi --query-gpu=name --format=csv,noheader | head -n1 || echo unknown)"
    SM_RAW="$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader | head -n1 || echo unknown)"
fi
echo "Running FicshScript NVIDIA CI on GPU='$GPU_NAME' (compute_cap=$SM_RAW)"

run_mode() {
    local mode_name="$1"
    local prefer_ptx="$2"
    echo "=== Mode: $mode_name (FICSH_GPU_NV_PREFER_PTX=$prefer_ptx) ==="

    for bin in nv_vec_add nv_sgemm_const_generic nv_scan_hist nv_async_xfer; do
        FICSH_GPU_BACKEND=nvidia FICSH_GPU_NV_PREFER_PTX="$prefer_ptx" "$DIR/$bin"
    done

    for trap_bin in nv_trap_strategy_b nv_watchdog_abort; do
        set +e
        local out
        out="$(FICSH_GPU_BACKEND=nvidia FICSH_GPU_NV_PREFER_PTX="$prefer_ptx" "$DIR/$trap_bin" 2>&1)"
        local rc=$?
        set -e
        if [ "$rc" -ne 134 ]; then
            echo "FAIL: $trap_bin expected exit 134, got $rc"
            echo "$out"
            exit 1
        fi
        echo "$out" | grep -q '\[ficsh-gpu trap\] backend=nvidia-cuda'
        echo "PASS $trap_bin ($mode_name) exit=134"
    done
}

run_mode "native_sass" "0"
run_mode "ptx_interop" "1"

SM_KEY="nvidia:sm_$(echo "$SM_RAW" | tr -d '.')"
cat > "$DIR/nvidia_l3_attestation.json" << ATT
{
  "target": "$SM_KEY",
  "gpu_name": "$GPU_NAME",
  "compute_cap": "$SM_RAW",
  "level": "L3",
  "modes": ["native_sass", "ptx_interop"],
  "tests": ["nv_vec_add", "nv_sgemm_const_generic", "nv_scan_hist", "nv_async_xfer", "nv_trap_strategy_b", "nv_watchdog_abort"],
  "timestamp_utc": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
}
ATT
echo "Wrote L3 attestation: $DIR/nvidia_l3_attestation.json"
EOF
chmod +x "$OUT/run_nvidia_ci.sh"

echo "OK: portable NVIDIA CI bundle created at $OUT"
