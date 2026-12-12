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
src="$ROOT/tests/gpu/cases/H4g_amd_smem.fsc"

if gpu_tool llvm "AMD scalar memory waits"; then
    python3 -I - "$ROOT/tools" "$FICSHC" "$src" "$WORK" <<'PY'
from pathlib import Path
import subprocess
import sys

tools, compiler, src, work = sys.argv[1:]
sys.path.insert(0, tools)
import verify_amd_hsaco as V

for arch, gen in (("gfx1101", 11), ("gfx908", 9), ("gfx942", 9), ("gfx1030", 10), ("gfx1200", 12)):
    for opt in ("-O2", "-O0"):
        d = Path(work, arch + opt)
        d.mkdir()
        subprocess.run([compiler, opt, "--gpu=amd:" + arch, "--gpu-emit-only",
                        "--gpu-emit-dir=" + str(d), src], check=True)
        binary, = d.glob("*.hsaco")
        subprocess.run([sys.executable, "-I", tools + "/verify_amd_hsaco.py", str(binary)], check=True)
        if opt != "-O2":
            continue

        # Unlike the synchronous simulator, the verifier must reject a nonzero count at first use.
        abis, _ = V.parse_elf_kernel_abis(binary.read_bytes())
        funcs = V.disassemble(str(binary), arch, abis)
        insts = funcs["scalar"]
        wait = next(i for i in insts if "SMEM" in V.mm_waited(i, gen))
        wait["words"][0] |= {9: 256, 10: 256, 11: 16, 12: 1}[gen]
        bbs, reach = V.verify_kernel("scalar", insts, abis["scalar"], gen <= 10, False, False)
        errors = V.check_gcn_hazards("scalar", insts, bbs, reach, arch, False, gen == 9)
        if not any(rule == "smem-wait" for rule, _ in errors):
            raise SystemExit(f"FAIL: {arch} accepted partial scalar wait")

        # A later drain can hide a bad overflow wait from a pure dependency check.
        loads = 0
        for ins in funcs["pressure"]:
            if ins["mnem"].startswith("s_load"):
                loads += 1
            if "SMEM" in V.mm_waited(ins, gen):
                loads = 0
            if loads > 15:
                raise SystemExit(f"FAIL: {arch} scalar queue overflow without a drain")
print("  ok: scalar load dependencies, overflow and verifier mutations on gfx9–12")
PY
fi

if ! gpu_has amd "AMD scalar loads on ROCr"; then gpu_summary; exit 0; fi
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
    if @gpu_launch(&q, cfg, scalar, gpu_ptr(&out), 11u32, 27u32, 511u32, 99u32, 43u32) != GPU_OK { return 2 }
    var got: [64]u32
    if gpu_download(&q, got[..], &out) != GPU_OK { return 3 }
    for t in 0..64 {
        let i = t as u32
        if got[t] != ((i + 11) ^ (i + 27) ^ (i + 511) ^ (i + 99) ^ (i + 43)) { return 4 }
    }
    return 0
}
FSC
} > "$WORK/live.fsc"
"$FICSHC" -O2 --gpu=amd:gfx1101 "$WORK/live.fsc" -o "$WORK/live"
FICSH_GPU_BACKEND=amd timeout 10 "$WORK/live"
gpu_summary
echo "  ok: scalar load results on ROCr"
