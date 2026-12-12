# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Check both words of @umulhi against unbounded integer multiplication."""
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import sim_nv_cubin as sass
import sim_nv_ptx as ptx

SOURCE = """
@kernel(workgroup = [64, 1, 1])
fn high_products(dst: []global u64, a: []const global u64, b: []const global u64) {
    let i = @global_id_x()
    dst[i] = @umulhi(a[i], b[i])
}
fn main() -> i64 { return 0 }
"""

# Both cross terms and the sum of their high words can produce carries.
EDGE = (2**64 - 1, 0, 1, 2**32 - 1, 2**32, 2**63, 0xffffffff00000000, 0xfffffffefffffffe)
pairs = [(a, b) for a in EDGE for b in EDGE]
rng = random.Random(10)
pairs.extend((rng.getrandbits(64), rng.getrandbits(64)) for _ in range(192))


def check(obj):
    mem = sass.SimMemory()
    n = len(pairs)
    dst = mem.alloc(n * 8, bytes([0xa5]) * (n * 8))
    x, y = (mem.alloc(n * 8, struct.pack(f"<{n}Q", *col)) for col in zip(*pairs))
    trap = mem.alloc(64)
    args = struct.pack("<7Q", dst, n, x, n, y, n, trap)
    launch = ("high_products", (n // 64, 1, 1), (64, 1, 1), mem, args)
    if obj.suffix == ".ptx":
        ptx.run_kernel(obj.read_text(), *launch)
    else:
        sass.run_kernel(str(obj), *launch)
    assert mem.read_u(trap, 4) == 0, f"{obj.name}: unexpected trap"
    for i, (a, b) in enumerate(pairs):
        got = mem.read_u(dst + 8 * i, 8)
        want = (a * b) >> 64
        assert got == want, f"{obj.name}: @umulhi({a:#x}, {b:#x}) got {got:#x}, expected {want:#x}"


with tempfile.TemporaryDirectory() as d:
    src = Path(d) / "umulhi.fsc"
    src.write_text(SOURCE)
    for opt in ("-O2", "-O0"):
        for sm in (70, 61, 80, 90, 120):
            for backend, ext in (("nvidia", "cubin"), ("nvidia-ptx", "ptx")):
                out = src.with_name(f"sm_{sm}{opt}.{ext}")
                subprocess.run([sys.argv[1], opt, f"--gpu={backend}:sm_{sm}", "--gpu-emit-only",
                                str(src), "-o", str(out)], check=True)
                check(out)
print("NV10: @umulhi exact for 256 pairs on five SASS and PTX targets at -O2 and -O0")
