# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Compare reductions and scans to an independent active-lane oracle on SASS and PTX."""
from pathlib import Path
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests/gpu")]
import run_gpu_isa_sim as R
import sim_nv_ptx as P
from h2_trap_lib import ptx_params

OPS = ("max", "min", "add", "inclusive_add", "exclusive_add")
TYPES = {"i32": "i", "u32": "I", "f32": "f", "i64": "q", "u64": "Q", "f64": "d"}
FULL = 0xffffffff
# A short launch (the negative last warp of p1b_scan_hist), full warp,
# disjoint active ranges, singleton high bit and a divergent tail.
CASES = [(4, FULL), (32, FULL), (32, 0x90804216), (32, 1 << 31), (17, 0x1ab09)]


def kernel(kind):
    lines = [f"@kernel fn fold_{kind}(buf: []global {kind}, mask: u32) {{",
             "    let i = @local_id_x()",
             "    let x = buf[i]",
             "    if (mask & (1u32 << i)) != 0u32 {"]
    for j, op in enumerate(OPS, 1):
        lines.append(f"        buf[{32*j}u32 + i] = @subgroup_{op}(x)")
    lines += ["    }", "}"]
    return "\n".join(lines)


def check(obj, kind, fmt, n, mask):
    name = f"fold_{kind}"
    if fmt in "fd":
        vals = [(i - 35) * 0.25 for i in range(n)]
    elif fmt in "IQ":
        vals = [(1 << (struct.calcsize(fmt) * 8 - 1)) + 11 * i + 1 for i in range(n)]
    else:
        vals = [3 * i - 35 - ((i + 1) << 32 if fmt == "q" else 0) for i in range(n)]
    width = struct.calcsize(fmt)
    count = 32 * (len(OPS) + 1)
    mem = R.make_mem("nvidia")
    data = struct.pack(f"<{count}{fmt}", *(vals + [99] * (count - n)))
    addr = mem.alloc(len(data), data)
    args = R.pack_slice(addr, count) + struct.pack("<I", mask)
    grid, wg = (1, 1, 1), (n, 1, 1)
    if obj.suffix == ".ptx":
        text = obj.read_text()
        params = ptx_params(text, name, args, 0, grid, wg)
        P.run_kernel(text, name, grid, wg, mem, params, max_steps=500000)
    else:
        R.run_bin("nvidia", str(obj), name, grid, wg, mem, args, max_steps=50000)
    active = [vals[i] for i in range(n) if mask >> i & 1]
    prefix = 0
    for i in range(n):
        expected = [99] * len(OPS)
        if mask >> i & 1:
            expected = [max(active), min(active), sum(active), prefix + vals[i], prefix]
            prefix += vals[i]
        for j, want in enumerate(expected, 1):
            if fmt in "IQ":
                want %= 1 << (width * 8)
            got, = struct.unpack("<" + fmt, mem.read_bytes(addr + (32*j + i) * width, width))
            assert got == want, (obj, kind, n, hex(mask), i, OPS[j-1], got, want)


def check_join(cc, work):
    # SM75 failed the u64 sum at lane 0 after the odd-only min.
    # A 64-thread launch avoids any intentionally out-of-mask raw shuffles.
    out = work / "join"
    out.mkdir(exist_ok=True)
    subprocess.run([cc, "-O2", "--debug-gpu=verify", "--gpu-emit-only",
                    "--gpu=nvidia-ptx:sm_75", f"--gpu-emit-dir={out}",
                    str(ROOT / "tests/gpu/p1b_scan_hist.fsc")], check=True)
    obj, = out.glob("*.ptx")
    text = obj.read_text()
    n = 64
    mem = R.make_mem("nvidia")
    oi, ou, meta, trap = mem.alloc(n*64), mem.alloc(n*32), mem.alloc(16), mem.alloc(64)
    args = (R.pack_slice(oi, n*16) + R.pack_slice(ou, n*4) +
            R.pack_slice(meta, 4) + struct.pack("<I", n))
    grid, wg = (1, 1, 1), (n, 1, 1)
    params = ptx_params(text, "subgroup_ops", args, trap, grid, wg)
    P.run_kernel(text, "subgroup_ops", grid, wg, mem, params, max_steps=500000)
    assert mem.read_u(trap, 4) == 0
    for i in range(n):
        vals = [3*l - 50 + 5*(i//32) for l in range(32)]
        odd, = struct.unpack("<i", mem.read_bytes(oi + i*64 + 14*4, 4))
        assert odd == (min(vals[1::2]) if i & 1 else -777), (i, odd)
        got = mem.read_u(ou + i*32, 8)
        want = sum((1 << 32) + v + 100 for v in vals)
        assert got == want, (i, got, want)
    print("  ok: nvidia-ptx sm_75 -O2: odd-lane min followed by full-warp u64 sum")


def main(cc, work):
    src = work / "fold.fsc"
    src.write_text("\n".join(map(kernel, TYPES)) + "\nfn main() -> i64 { return 0 }\n")
    for sm, opt in [(60, "-O0"), (70, "-O2"), (80, "-O2"), (90, "-O2"), (121, "-O2")]:
        for backend, ext in [("nvidia", "cubin"), ("nvidia-ptx", "ptx")]:
            out = work / f"{backend}-{sm}-{opt}"
            out.mkdir(exist_ok=True)
            subprocess.run([cc, opt, "--gpu-trap=off", "--debug-gpu=verify", "--gpu-emit-only",
                            f"--gpu={backend}:sm_{sm}", f"--gpu-emit-dir={out}", str(src)], check=True)
            obj, = out.glob(f"*.{ext}")
            for kind, fmt in TYPES.items():
                for n, mask in CASES:
                    check(obj, kind, fmt, n, mask)
            print(f"  ok: {backend} sm_{sm} {opt}: active-lane reductions and scans")
    check_join(cc, work)


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
