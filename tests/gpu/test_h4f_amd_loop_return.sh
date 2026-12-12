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
src="$ROOT/tests/gpu/cases/H4f_amd_loop_return.fsc"

if gpu_tool llvm "AMD loop return simulation"; then
    python3 -I - "$ROOT/tools" "$FICSHC" "$src" "$WORK" <<'PY'
import pathlib
import struct
import subprocess
import sys

tools, compiler, src, work = sys.argv[1:]
sys.path.insert(0, tools)
import run_gpu_isa_sim as R

untouched = 0xeeeeeeeeeeeeeeee
# Each reference returns (participates in the final ballot, payload).
cases = {
    "early": lambda t: (t % 32 != 5, t if t % 32 != 5 else untouched),
    "nested": lambda t: (t % 8 != 3, t % 8 if t % 8 != 3 else 2),
    "second": lambda t: (t % 4 != 1, min(t, 7) if t % 4 != 1 else untouched),
    "together": lambda t: (t % 32 == 0, 0 if t % 32 == 0 else untouched),
    "sibling": lambda t: (t != 5, t + (t >= 16) if t != 5 else untouched),
    "leave": lambda t: (t != 8, min(t, 2) if t != 8 else untouched),
}
for arch in ("gfx908", "gfx942", "gfx1030", "gfx1101", "gfx1200"):
    width = 64 if arch.startswith("gfx9") else 32
    for opt in ("-O0", "-O2"):
        d = pathlib.Path(work, arch + opt)
        binary = R.compile_gpu(compiler, "amd:" + arch, src, str(d), [opt, "--debug-gpu=asm,verify"])
        listing = d / "all.s"
        listing.write_text("".join(p.read_text() for p in sorted(d.glob("*.s"))))
        subprocess.run([sys.executable, "-I", tools + "/verify_amd_hsaco.py", binary,
                        "--listing", str(listing)], check=True, stdout=subprocess.DEVNULL)
        for kernel, ref in cases.items():
            mem = R.make_mem("amd")
            out = mem.alloc(512, b"\xee" * 512, tag="out")
            trap = mem.alloc(64, bytes(64), tag="trap")
            R.run_bin("amd", binary, kernel, (1, 1, 1), (64, 1, 1), mem, R.pack_slice(out, 64),
                      trap_addr=trap, has_traps=True, max_steps=20000)
            label = f"{arch} {opt} {kernel}"
            if any(mem.read_bytes(trap, 64)):
                raise SystemExit(f"FAIL {label} unexpected trap")
            got = struct.unpack("<64Q", mem.read_bytes(out, 512))
            for base in range(0, 64, width):
                mask = sum(1 << i for i in range(width) if ref(base + i)[0])
                for t in range(base, base + width):
                    live, payload = ref(t)
                    want = payload ^ mask if live else payload
                    if got[t] != want:
                        raise SystemExit(f"FAIL {label} lane {t}: got {got[t]:#x}, want {want:#x}")
print("  ok: AMD loop returns, wave32 and wave64, -O0/-O2, stores and ballots exact")
PY
fi

if ! gpu_has amd "AMD loop returns on ROCr"; then gpu_summary; exit 0; fi
{
    echo 'import std.gpu'
    sed '/^fn main/,$d' "$src"
    cat <<'FSC'
fn main() -> i32 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 77 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var out = gpu_alloc[u64](&dev, 64)
    defer gpu_free(&dev, &out)
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1, y: 1, z: 1 } }
    var got: [64]u64
    let untouched = 0xeeeeeeeeeeeeeeeeu64
    for k in 0..6 {
        for t in 0..64 { got[t] = untouched }
        if gpu_upload[u64](&q, &out, got[..]) != GPU_OK { return 1 }
        var rc: i64
        match k {
            0 => { rc = @gpu_launch(&q, cfg, early, gpu_slice(&out)) }
            1 => { rc = @gpu_launch(&q, cfg, nested, gpu_slice(&out)) }
            2 => { rc = @gpu_launch(&q, cfg, second, gpu_slice(&out)) }
            3 => { rc = @gpu_launch(&q, cfg, together, gpu_slice(&out)) }
            4 => { rc = @gpu_launch(&q, cfg, sibling, gpu_slice(&out)) }
            _ => { rc = @gpu_launch(&q, cfg, leave, gpu_slice(&out)) }
        }
        if rc != GPU_OK { return 2 }
        if gpu_download(&q, got[..], &out) != GPU_OK { return 3 }
        // gfx1101 defaults to wave32. Each half of the group ballots separately.
        for t in 0..64 {
            var want = untouched
            match k {
                0 => { if t % 32 != 5 { want = 0xffffffdfu64 ^ (t as u64) } }
                1 => {
                    want = 0xf7f7f7f7u64 ^ ((t & 7) as u64)
                    if t % 8 == 3 { want = 2u64 }
                }
                2 => {
                    var x = t as u64
                    if t > 7 { x = 7u64 }
                    if t % 4 != 1 { want = 0xddddddddu64 ^ x }
                }
                3 => { if t % 32 == 0 { want = 1u64 } }
                4 => {
                    var x = t as u64
                    if t >= 16 { x += 1u64 }
                    if t >= 32 { want = 0xffffffffu64 ^ x }
                    else if t != 5 { want = 0xffffffdfu64 ^ x }
                }
                _ => {
                    var x = t as u64
                    if t > 2 { x = 2u64 }
                    if t >= 32 { want = 0xffffffffu64 ^ x }
                    else if t != 8 { want = 0xfffffeffu64 ^ x }
                }
            }
            if got[t] != want { return (4 + k) as i32 }
        }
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
echo "  ok: AMD loop returns on ROCr, -O0/-O2"
