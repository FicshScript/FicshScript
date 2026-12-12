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
src="$ROOT/tests/gpu/cases/H4e_amd_loop_entry.fsc"

if gpu_tool llvm "AMD loop entry simulation"; then
    python3 -I - "$ROOT/tools" "$FICSHC" "$src" "$WORK" <<'PY'
import struct
import sys

tools, compiler, src, work = sys.argv[1:]
sys.path.insert(0, tools)
import run_gpu_isa_sim as R

expected = {
    "single": [0 if t == 9 else t + 3 for t in range(32)],
    "split": [min(t, 25) ^ 0xffffffff for t in range(32)],
    "repeat": [t + 4 - (t & 1) for t in range(32)],
    "direct": [t + 4 for t in range(32)],
}
for arch in ("gfx908", "gfx942", "gfx1030", "gfx1101", "gfx1200"):
    for opt in ("-O0", "-O2"):
        binary = R.compile_gpu(compiler, "amd:" + arch, src, f"{work}/{arch}{opt}",
                               extra_flags=[opt, "--debug-gpu=verify"])
        for kernel, want in expected.items():
            mem = R.make_mem("amd")
            out = mem.alloc(128, b"\xee" * 128, tag="out")
            trap = mem.alloc(64, b"\0" * 64, tag="trap")
            R.run_bin("amd", binary, kernel, (1, 1, 1), (32, 1, 1), mem, R.pack_slice(out, 32),
                      trap_addr=trap, has_traps=True, max_steps=20000)
            got = list(struct.unpack("<32I", mem.read_bytes(out, 128)))
            if got != want or any(mem.read_bytes(trap, 64)):
                raise SystemExit(f"FAIL {arch} {opt} {kernel}: got {got}, want {want}, trap {mem.read_bytes(trap, 64)}")
print("  ok: AMD loop entry simulator, wave32 and wave64, -O0/-O2")
PY
fi

if ! gpu_has amd "AMD loop entry on ROCr"; then gpu_summary; exit 0; fi
{
    echo 'import std.gpu'
    sed '/^fn main/,$d' "$src"
    cat <<'FSC'
fn main() -> i32 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 77 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var out = gpu_alloc[u32](&dev, 32)
    defer gpu_free(&dev, &out)
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1, y: 1, z: 1 } }
    var got: [32]u32
    if @gpu_launch(&q, cfg, single, gpu_slice(&out)) != GPU_OK { return 1 }
    if gpu_download(&q, got[..], &out) != GPU_OK { return 2 }
    for t in 0..32 {
        var want = t as u32 + 3u32
        if t == 9 { want = 0u32 }
        if got[t] != want { return 3 }
    }
    if @gpu_launch(&q, cfg, split, gpu_slice(&out)) != GPU_OK { return 4 }
    if gpu_download(&q, got[..], &out) != GPU_OK { return 5 }
    for t in 0..32 {
        var want = t as u32
        if t > 25 { want = 25u32 }
        if got[t] != ~want { return 6 }
    }
    if @gpu_launch(&q, cfg, repeat, gpu_slice(&out)) != GPU_OK { return 7 }
    if gpu_download(&q, got[..], &out) != GPU_OK { return 8 }
    for t in 0..32 {
        if got[t] != (t + 4 - (t & 1)) as u32 { return 9 }
    }
    if @gpu_launch(&q, cfg, direct, gpu_slice(&out)) != GPU_OK { return 10 }
    if gpu_download(&q, got[..], &out) != GPU_OK { return 11 }
    for t in 0..32 {
        if got[t] != t as u32 + 4u32 { return 12 }
    }
    return 0
}
FSC
} > "$WORK/live.fsc"
for opt in -O0 -O2; do
    "$FICSHC" "$opt" --gpu=amd:gfx1101 --debug-gpu=verify "$WORK/live.fsc" -o "$WORK/live"
    FICSH_GPU_BACKEND=amd timeout 15 "$WORK/live"
done
gpu_summary
echo "  ok: AMD loop entry on ROCr, -O0/-O2"
