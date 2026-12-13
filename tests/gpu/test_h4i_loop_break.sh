#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
src="$ROOT/tests/gpu/cases/H4i_loop_break.fsc"

validate=0
if gpu_tool spirv "multiple loop breaks: spirv-val"; then validate=1; fi
for opt in -O0 -O2; do
    for v in 1.0 1.1 1.2 1.3 1.4; do
        d="$WORK/$v$opt"
        mkdir "$d"
        "$FICSHC" "$opt" --gpu=vulkan:"$v" --debug-gpu=verify --gpu-emit-only --gpu-emit-dir="$d" "$src"
        for k in multibreak carried mixed; do
            test -s "$d/$k.spv"
            if [ "$validate" = 1 ]; then spirv-val --target-env vulkan"$v" "$d/$k.spv"; fi
        done
    done
done
echo "  ok: multiple breaks emitted for Vulkan 1.0–1.4 at -O0 and -O2"

targets="nvidia:sm_61 nvidia:sm_89"
if gpu_tool llvm "AMD multiple loop breaks"; then targets+=" amd:gfx942 amd:gfx1101"; fi
python3 -I - "$ROOT/tools" "$FICSHC" "$src" "$WORK" $targets <<'PY'
import os
import struct
import sys

tools, compiler, src, work, *targets = sys.argv[1:]
sys.path.insert(0, tools)
import run_gpu_isa_sim as R

def carried(t):
    result = 0
    for j in range(3):
        n = (t + j) % 8
        result = result * 100 + (n if 1 <= n <= 5 else 12 if n == 7 else 60)
    return result

cases = {"multibreak": lambda t: t if 1 <= t <= 8 else 9, "carried": carried}
cases["mixed"] = lambda t: 100 if t == 12 else cases["multibreak"](t)
for target in targets:
    backend, arch = target.split(":")
    for opt in ("-O0", "-O2"):
        obj = R.compile_gpu(compiler, target, src, os.path.join(work, arch + opt), [opt, "--debug-gpu=verify"])
        for name, ref in cases.items():
            mem = R.make_mem(backend)
            out = mem.alloc(256, b"\xee" * 256)
            trap = mem.alloc(64, bytes(64), tag="trap")
            R.run_bin(backend, obj, name, (1, 1, 1), (64, 1, 1), mem, R.pack_slice(out, 64),
                      trap_addr=trap, has_traps=True, max_steps=20000)
            label = f"{target} {opt} {name}"
            if any(mem.read_bytes(trap, 64)):
                sys.exit(f"FAIL {label} unexpected trap")
            for t, got in enumerate(struct.unpack("<64I", mem.read_bytes(out, 256))):
                if got != ref(t):
                    sys.exit(f"FAIL {label} lane {t} got {got}, expected {ref(t)}")
print("  ok: multiple breaks and exit values on", *targets)
PY

{
    echo 'import std.gpu'
    sed '/^fn main/,$d' "$src"
    cat <<'FSC'
fn main() -> i32 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 77 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var out = gpu_alloc[u32](&dev, 64)
    defer gpu_free(&dev, &out)
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1, y: 1, z: 1 } }
    var got: [64]u32
    if @gpu_launch(&q, cfg, multibreak, gpu_slice(&out)) != GPU_OK { return 1 }
    if gpu_download(&q, got[..], &out) != GPU_OK { return 2 }
    for t in 0..64 {
        var want = 9u32
        if t > 0 && t < 9 { want = t as u32 }
        if got[t] != want { return 3 }
    }
    if @gpu_launch(&q, cfg, carried, gpu_slice(&out)) != GPU_OK { return 4 }
    if gpu_download(&q, got[..], &out) != GPU_OK { return 5 }
    let value = [60u32, 1u32, 2u32, 3u32, 4u32, 5u32, 60u32, 12u32]
    for t in 0..64 {
        var want = 0u32
        for j in 0..3 { want = want * 100u32 + value[(t + j) & 7] }
        if got[t] != want { return 6 }
    }
    if @gpu_launch(&q, cfg, mixed, gpu_slice(&out)) != GPU_OK { return 7 }
    if gpu_download(&q, got[..], &out) != GPU_OK { return 8 }
    for t in 0..64 {
        var want = 9u32
        if t > 0 && t < 9 { want = t as u32 }
        if t == 12 { want = 100u32 }
        if got[t] != want { return 9 }
    }
    return 0
}
FSC
} > "$WORK/live.fsc"
# The offline checks above always run. gpu_has handles optional live skips
# and fails if a required backend or validation layer is missing.
for backend in amd vulkan lavapipe; do
    if [ "$backend" = amd ]; then
        gpu_has amd "multiple breaks on ROCr" || continue
        "$FICSHC" -O2 -I "$ROOT" --gpu=amd:gfx1101 "$WORK/live.fsc" -o "$WORK/live"
        FICSH_GPU_BACKEND=amd timeout 15 "$WORK/live"
    else
        gpu_has "$backend" "multiple breaks on $backend" validate || continue
        for v in 1.0 1.1 1.2 1.3 1.4; do
            "$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:"$v" "$WORK/live.fsc" -o "$WORK/live"
            FICSH_GPU_BACKEND="$backend" FICSH_GPU_VK_VERSION="$v" FICSH_GPU_VK_VALIDATE=1 \
                timeout 15 "$WORK/live" > "$WORK/log" 2>&1 || { cat "$WORK/log"; exit 1; }
            gpu_vk_val_clean "$backend $v" "$WORK/log" || exit 1
        done
    fi
    echo "  ok: multiple breaks on $backend"
done
gpu_summary
