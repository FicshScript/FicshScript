# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""NVIDIA argument widths, including adjacent arguments with nonzero high bytes."""

from pathlib import Path
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import h2_trap_lib as H


def check_small(be, obj):
    mem = H.R.make_mem("nvidia")
    p = mem.alloc(28, b"\xee" * 28)
    want = (54321, -1234, 211, -7, 1, 161, 45678)
    args = struct.pack("<QHhBbBBH", p, *want)
    grid = wg = (1, 1, 1)
    if be == "nvidia":
        H.R.run_bin(be, str(obj), "h4_small", grid, wg, mem, args)
    else:
        H.P.run_kernel(obj.read_text(), "h4_small", grid, wg, mem, args)
    got = struct.unpack("<7i", mem.read_bytes(p, 28))
    if got != want:
        raise AssertionError(f"{obj} h4_small: got {got}, expected {want}")


def compile_module(be, sm, opt, src, work):
    work.mkdir(parents=True, exist_ok=True)
    cmd = [sys.argv[1], opt, f"--gpu={be}:{sm}", "--debug-gpu=verify",
           "--gpu-emit-only", f"--gpu-emit-dir={work}", str(src)]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    ext = ".cubin" if be == "nvidia" else ".ptx"
    obj, = work.glob("*" + ext)
    opts = ["--expect-sm", sm[3:]] if be == "nvidia" else ["--ptx"]
    subprocess.run([sys.executable, "-I", str(Path(H.ROOT) / "tools/verify_nv_cubin.py"), str(obj), *opts],
                   check=True, stdout=subprocess.DEVNULL)
    return obj


def main():
    for be, sm, opt in H.jobs():
        if be == "amd":
            continue
        work = Path(sys.argv[2]) / f"{be}_{sm}{opt}"
        check_small(be, compile_module(be, sm, opt, HERE / "h4_params.fsc", work))
    print("  ok: scalar parameters on all NVIDIA simulator targets at -O0 and -O2")


if __name__ == "__main__":
    main()
