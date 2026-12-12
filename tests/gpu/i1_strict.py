# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""I1: validate the actual strict-mode SASS, PTX and AMD trap records."""
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(HERE)]
import h1_poison_lib as h1
import run_gpu_isa_sim as sim
import sim_nv_ptx as ptx


def run(backend, obj, kernel, mode, kind, want=None):
    mem = sim.make_mem(backend)
    trap = mem.alloc(64, tag="trap")
    p = mem.alloc(160, tag="data")
    if kernel in ("raw", "rmw"):
        # The base may precede the argument. The user is allowed to index the complete allocation.
        start, arg, span = p, p + 8, 128
        if mode == "null":
            start, arg, span, mode = 0, 0, 0, 0
        if mode == "tiny":
            arg, span, mode = p, 2, 0
        args = struct.pack("<QI4xQQ", arg, mode, start, span)
    elif kernel == "participation":
        args = struct.pack("<I", mode)
    elif kernel == "pick":
        q = mem.alloc(160, tag="second")
        args = struct.pack("<QQI4xQQQQ", p, q, mode, p, 128, q, 128)
    elif kernel == "whole":
        args = sim.pack_slice(p, 32)
    else:
        args = sim.pack_slice(p, 32) + struct.pack("<I", mode)
    grid, wg = (1, 1, 1), (32, 1, 1)
    if backend == "nvidia-ptx":
        text = obj.read_text()
        ptx.run_kernel(text, kernel, grid, wg, mem, h1.ptx_params(text, kernel, args, trap))
    else:
        sim.run_bin(backend, str(obj), kernel, grid, wg, mem, args, trap_addr=trap, has_traps=True)
    record = tuple(mem.read_u(trap + off, size) for off, size in ((0, 4), (4, 4), (12, 4), (32, 8), (40, 8)))
    label = f"{backend} {kernel}({mode}) {record}"
    assert record[:2] == (2 if kind else 0, kind), label
    if kind:
        assert record[2] > 0, label
    if want:
        assert record[3:] == want, label
    if kernel in ("raw", "rmw"):
        for i in range(40):
            expected = (123 if kernel == "raw" else 3) if not kind and i == mode + 2 else 0
            assert mem.read_u(p + i * 4, 4) == expected, (label, i)
    if not kind and kernel in ("tile", "whole", "shared_ptr", "partial_word"):
        expected = {"tile": lambda i: 331-i, "whole": lambda i: 31-i,
                    "shared_ptr": lambda i: i, "partial_word": lambda i: 0xABCD}[kernel]
        for i in range(32):
            assert mem.read_u(p + 4*i, 4) == expected(i), (label, i)
    if kernel == "pick":
        assert mem.read_u(q + 128, 4) == 0, label
        if not kind:
            for i in range(32):
                assert mem.read_u((p if i < 16 else q) + i * 4, 4) == i, (label, i)


def check(cc, work, target, opt):
    backend = target.split(":")[0]
    out = work / (target.replace(":", "_") + opt)
    out.mkdir()
    subprocess.run([cc, opt, "--memory=off", "--gpu-trap=strict", "--gpu=" + target,
                    "--gpu-emit-only", "--gpu-emit-dir=" + str(out), str(HERE/"i1_strict.fsc")], check=True)
    ext = {"amd": "hsaco", "nvidia": "cubin", "nvidia-ptx": "ptx"}[backend]
    obj, = out.glob("*." + ext)
    if backend != "amd":
        cmd = [sys.executable, "-I", str(ROOT / "tools/verify_nv_cubin.py"), str(obj)]
        if backend == "nvidia-ptx":
            cmd += ["--ptx"]
        else:
            cmd += ["--expect-sm", target.split("_")[1]]
        subprocess.run(cmd, stdout=subprocess.DEVNULL, check=True)
    cases = [("raw", 29, 0), ("raw", 30, 7, (128, 125)), ("raw", "null", 7, (0, 0)),
             ("raw", "tiny", 7, (0, 0)), ("rmw", 29, 0), ("rmw", 30, 7, (128, 125)),
             ("pick", 0, 0), ("pick", 1, 7, (128, 125)),
             ("tile", 32, 0), ("tile", 31, 4), ("whole", 0, 0),
             ("shared_ptr", 0, 0), ("shared_ptr", 1, 7, (128, 125)),
             ("partial_word", 32, 0), ("partial_word", 31, 4),
             ("participation", 32, 0), ("participation", 16, 5)]
    for case in cases:
        run(backend, obj, *case)
    print(f"  ok: {target} {opt}, {len(cases)} launches, exact records and guard words")


if __name__ == "__main__":
    for spec in sys.argv[3:]:
        for level in ("-O0", "-O2"):
            check(sys.argv[1], Path(sys.argv[2]), spec, level)
