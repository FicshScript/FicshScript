# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""NVIDIA bitwise checks for kernels with an input slice and an output slice."""

from concurrent.futures import ProcessPoolExecutor
import os
from pathlib import Path
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "tools")]
from h2_trap_lib import ptx_params
import k18_sqrt_lib as K
import run_gpu_isa_sim as R
import sim_nv_cubin as S
import sim_nv_ptx as P
import verify_nv_cubin as V


def build(ficshc, work, src, arch, opt):
    out = work / f"{src.stem}-{arch}-{opt}"
    out.mkdir()
    target = "nvidia-ptx:sm_89" if arch == "ptx" else f"nvidia:sm_{arch}"
    options = ["-O2", "--fast-math"] if opt == "fast" else [f"-{opt}"]
    cmd = [ficshc, *options, f"--gpu={target}", "--debug-gpu=asm,verify",
           "--gpu-emit-only", f"--gpu-emit-dir={out}", str(src)]
    cp = subprocess.run(cmd, stderr=subprocess.PIPE, text=True)
    if cp.returncode:
        raise RuntimeError(f"{cmd} failed:\n{cp.stderr[-1200:]}")
    if arch == "ptx":
        obj, = out.glob("*.ptx")
        errors = V.verify_ptx_file(str(obj), 89)
    else:
        obj, = out.glob("*.cubin")
        errors = V.verify_cubin(str(obj), int(arch), None, False, False)
    if errors:
        raise AssertionError(f"{obj}: {errors}")
    return obj


def run(obj, kernel, src, n, out_len, dst_first=False):
    mem = S.SimMemory(high_addr=True)
    x = mem.alloc(len(src), src, tag="input")
    r = mem.alloc(out_len, b"\xee" * out_len, tag="output")
    trap = mem.alloc(64, bytes(64), tag="trap")
    args = b"".join(R.pack_slice(addr, n) for addr in ((r, x) if dst_first else (x, r)))
    grid, wg = (n // 64, 1, 1), (64, 1, 1)
    if obj.suffix == ".ptx":
        text = obj.read_text()
        P.run_kernel(text, kernel, grid, wg, mem, ptx_params(text, kernel, args, trap, grid, wg))
    else:
        R.run_bin("nvidia", str(obj), kernel, grid, wg, mem, args, trap_addr=trap, has_traps=True)
    if mem.read_bytes(trap, 64) != bytes(64):
        raise AssertionError(f"{obj} {kernel}: unexpected trap")
    return mem.read_bytes(r, out_len)


def sqrt_case(obj, kernel, xs):
    bits, per = K.KERNELS[kernel]
    fmt = f"<{len(xs)}" + ("Q" if bits == 64 else "I")
    src = struct.pack(fmt, *xs)
    got = run(obj, kernel, src, len(xs) // per, len(src))
    K.check(bits, xs, struct.unpack(fmt, got), f"{obj} {kernel}")


def sqrt_jobs(ficshc, work):
    # Keep the scalar repro independent of support for SIMD on older compilers.
    kernels = K.kernels()
    scalar = kernels[:kernels.rindex("@kernel", 0, kernels.index("fn k_v64"))]
    for name, code in (("scalar", scalar), ("vector", kernels[len(scalar):])):
        src = work / f"{name}.fsc"
        src.write_text(code + "\nfn main() {}\n")
        for arch in ("89", "61", "120", "ptx"):
            for opt in ("O2", "O0", "fast"):
                obj = build(ficshc, work, src, arch, opt)
                for bits in (64, 32):
                    kernel = f"k_{name[0]}{bits}"
                    lanes = K.KERNELS[kernel][1]
                    # Full edge and random coverage on sm_89, both encodings
                    # see near-midpoints and subnormals at every optimisation.
                    xs = K.inputs(bits, K.RAND_N if arch == "89" and opt == "O2" else 512)
                    if arch == "ptx" or opt != "O2":
                        xs = xs[:256] + xs[-1024:-256]
                    for start in range(0, len(xs), 4096):
                        yield obj, kernel, xs[start:start+4096]
                    if arch == "ptx":
                        if obj.read_text().count(f"sqrt.rn.f{bits}") != lanes:
                            raise AssertionError(f"{obj}: expected {lanes} sqrt.rn.f{bits}")
                    else:
                        asm = (obj.parent / f"{kernel}.nvidia-sm_{arch}.s").read_text()
                        if asm.count("MUFU.RSQ") != lanes or ("DFMA" if bits == 64 else "FFMA") not in asm:
                            raise AssertionError(f"{obj} {kernel}: missing fused sqrt refinement")


def main(ficshc, work):
    os.environ["FICSH_SIM_NV_TRANS"] = "hw"
    cases = sqrt_jobs(ficshc, work)
    # Run the numerical repro first, even on older compilers without listings.
    first = next(cases)
    sqrt_case(*first)
    jobs = list(cases)
    with ProcessPoolExecutor(max_workers=min(8, int(os.getenv("GPU_SIM_JOBS", "4")))) as pool:
        results = [pool.submit(sqrt_case, *job) for job in jobs]
        for result in results:
            result.result()
    print(f"  ok: {len(first[2]) + sum(len(j[2]) for j in jobs)} NVIDIA sqrt results, exact on SASS and PTX")


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
