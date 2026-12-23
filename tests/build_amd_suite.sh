#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
#
# Build a portable x86_64-linux AMD ROCm/HSA CI verification bundle with fat
# multi-target binaries across GFX9 (CDNA), GFX10 (RDNA1/2), GFX11 (RDNA3/3.5),
# and GFX12 (RDNA4), standalone verified .hsaco artifacts, and a standalone
# runner script (run_amd_ci.sh) for community/cloud AMD GPUs.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-build/amd_ci}"
FICSHC="${2:-$ROOT/build/ficshc}"
VERIFIER="$ROOT/tools/verify_amd_hsaco.py"

case "$OUT" in
    /*) ;;
    *) OUT="$ROOT/$OUT" ;;
esac

if [ ! -x "$FICSHC" ]; then
    echo "FAIL: ficshc binary not found at $FICSHC"
    exit 1
fi

# Ship a concrete image for every target, including GPUs whose ROCr cannot
# load the generic COv6 fallback. Keep the generic and CDNA images as well.
AMD_TARGETS="$(python3 -I - "$ROOT/tools/amd_isa_overlay.json" <<'PYEOF'
import json, sys
with open(sys.argv[1], encoding="utf-8") as fp:
    targets = [entry["name"] for entry in json.load(fp)["targets"]]
if not targets or len(set(targets)) != len(targets):
    sys.exit("invalid or duplicate AMD targets")
print(",".join("amd:" + name for name in targets))
PYEOF
)"

mkdir -p "$OUT/src" "$OUT/artifacts"
cp "$VERIFIER" "$OUT/verify_amd_hsaco.py"

cat > "$OUT/src/amd_vec_add.fsc" << 'EOF'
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
        write_str(OS_STDERR, "FAIL: amd_vec_add gpu_init failed\n")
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
                write_str(OS_STDERR, "FAIL: amd_vec_add mismatch\n")
                err = 5
                break
            }
            i += 1
        }
    }

    if err == 0 {
        write_str(OS_STDOUT, "PASS amd_vec_add backend=")
        write_str(OS_STDOUT, gpu_backend_name(&dev))
        write_str(OS_STDOUT, "\n")
    }
    let _ = gpu_sync(&q)
    gpu_free[f32](&dev, &da)
    gpu_free[f32](&dev, &db)
    gpu_free[f32](&dev, &dc)
    heap_free(pa)
    heap_free(pb)
    heap_free(pc)
    gpu_shutdown(&dev)
    return err
}
EOF

cat > "$OUT/src/amd_watchdog_abort.fsc" << 'EOF'
// Copyright (c) 2026 Gavin
// SPDX-License-Identifier: FSPL-1.0

import std.os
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

# Compile fat x86_64-linux binaries for all supported AMD targets
"$FICSHC" -O2 --target=x86_64-linux --gpu="$AMD_TARGETS" "$OUT/src/amd_vec_add.fsc" -o "$OUT/amd_vec_add"
"$FICSHC" -O2 --target=x86_64-linux --gpu="$AMD_TARGETS" "$ROOT/tests/gpu/p1b_sgemm_tiled.fsc" -o "$OUT/amd_sgemm_tiled"
"$FICSHC" -O2 --target=x86_64-linux --gpu="$AMD_TARGETS" "$ROOT/tests/gpu/p1b_scan_hist.fsc" -o "$OUT/amd_scan_hist"
"$FICSHC" -O2 --target=x86_64-linux --gpu="$AMD_TARGETS" "$ROOT/tests/gpu/p2b_vk_caps.fsc" -o "$OUT/amd_vk_caps_mma"
"$FICSHC" -O2 --target=x86_64-linux --gpu="$AMD_TARGETS" "$ROOT/tests/gpu/p1b_strategy_b_trap.fsc" -o "$OUT/amd_trap_strategy_b"
"$FICSHC" -O2 --target=x86_64-linux --gpu="$AMD_TARGETS" --gpu-watchdog=1000 "$OUT/src/amd_watchdog_abort.fsc" -o "$OUT/amd_watchdog_abort"

# Emit standalone .hsaco artifacts and verify offline
"$FICSHC" -O2 --gpu="$AMD_TARGETS" --gpu-emit-only --gpu-emit-dir="$OUT/artifacts" "$OUT/src/amd_vec_add.fsc"
"$FICSHC" -O2 --gpu="$AMD_TARGETS" --gpu-emit-only --gpu-emit-dir="$OUT/artifacts" "$ROOT/tests/gpu/p1b_sgemm_tiled.fsc"
"$FICSHC" -O2 --gpu="$AMD_TARGETS" --gpu-watchdog=1000 --gpu-emit-only --gpu-emit-dir="$OUT/artifacts" "$OUT/src/amd_watchdog_abort.fsc"

IFS=, read -ra targets <<< "$AMD_TARGETS"
for target in "${targets[@]}"; do
    for kernel in vec_add_k sgemm_tiled_16x16 spin_forever_k; do
        file="$OUT/artifacts/$kernel.${target#amd:}.hsaco"
        if [[ ! -s "$file" ]]; then echo "FAIL: missing $file" >&2; exit 1; fi
    done
done
for f in "$OUT"/artifacts/*.hsaco; do
    base="$(basename "$f")"
    case "$base" in
        spin_forever_k*) python3 -I "$VERIFIER" --require-watchdog "$f" >/dev/null ;;
        *)               python3 -I "$VERIFIER" "$f" >/dev/null ;;
    esac
done

cat > "$OUT/run_amd_ci.sh" << 'EOF'
#!/usr/bin/env bash
# Standalone AMD ROCm/HSA hardware CI runner (native HSA code objects)
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
# Exit 77 (skipped) with a message instead of "gpu_init failed" when this machine has no ROCr GPU.
if [ ! -c /dev/kfd ] || { [ ! -e /opt/rocm/lib/libhsa-runtime64.so.1 ] && ! ldconfig -p 2>/dev/null | grep -q 'libhsa-runtime64\.so\.1'; }; then
    echo "SKIP: no AMD GPU runtime on this machine (needs /dev/kfd and libhsa-runtime64.so.1 from ROCm). Nothing was run; no attestation was written."
    exit 77
fi
GPU_ARCH="unknown"
GPU_MKT="unknown"
if command -v rocminfo >/dev/null 2>&1; then
    RINFO="$(rocminfo 2>/dev/null || true)"
    GPU_ARCH="$(printf '%s\n' "$RINFO" | grep -oE 'gfx[0-9a-zA-Z_-]+' | head -n1 || echo unknown)"
    GPU_MKT="$(printf '%s\n' "$RINFO" | awk -F: '/Marketing Name:/{gsub(/^[ \t]+|[ \t]+$/,"",$2); if ($2 ~ /Radeon|Instinct/) {print $2; exit}}' || echo unknown)"
    [ -z "$GPU_MKT" ] && GPU_MKT="unknown"
fi
echo "Running FicshScript AMD CI on GPU='$GPU_MKT' (arch=$GPU_ARCH)"

for bin in amd_vec_add amd_sgemm_tiled amd_scan_hist amd_vk_caps_mma; do
    FICSH_GPU_BACKEND=amd "$DIR/$bin"
done

for trap_bin in amd_trap_strategy_b amd_watchdog_abort; do
    set +e
    out="$(FICSH_GPU_BACKEND=amd "$DIR/$trap_bin" 2>&1)"
    rc=$?
    set -e
    if [ "$rc" -ne 134 ]; then
        echo "FAIL: $trap_bin expected exit 134, got $rc"
        echo "$out"
        exit 1
    fi
    echo "$out" | grep -q '\[ficsh-gpu trap\] backend=amd'
    echo "PASS $trap_bin (amd-hsa) exit=134"
done

cat > "$DIR/amd_l3_attestation.json" << ATT
{
  "target": "amd:${GPU_ARCH}",
  "gpu_name": "${GPU_MKT}",
  "arch": "${GPU_ARCH}",
  "level": "L3",
  "tests": ["amd_vec_add", "amd_sgemm_tiled", "amd_scan_hist", "amd_vk_caps_mma", "amd_trap_strategy_b", "amd_watchdog_abort"],
  "timestamp_utc": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
}
ATT
echo "Wrote L3 attestation: $DIR/amd_l3_attestation.json"
EOF
chmod +x "$OUT/run_amd_ci.sh"

echo "OK: portable AMD CI bundle created at $OUT"
