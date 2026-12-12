# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""NVIDIA argument widths, read-only aggregate fields, fallback copies and traps."""

from pathlib import Path
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import h2_trap_lib as H
import g5_kernarg_lib as G


def check_small(be, obj):
    mem = H.R.make_mem("nvidia")
    p = mem.alloc(28, b"\xee" * 28)
    want = (54321, -1234, 211, -7, 1, 161, 45678)
    args = struct.pack("<QHhBbBBH", p, *want)
    grid = wg = (1, 1, 1)
    if be == "nvidia":
        size = H.R.sim_nv_cubin.parse_cubin(str(obj))[1]["h4_small"]["param_size"]
    else:
        size = H.P.parse_ptx(obj.read_text())["h4_small"].param_size
    if size != len(args):
        raise AssertionError(f"{obj} h4_small: declared {size} parameter bytes, expected {len(args)}")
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


def check_slots(be, obj, src):
    n = G.N
    x, y, u = G.inputs()
    ref = G.expected()
    if be == "nvidia":
        _, kernels = H.R.sim_nv_cubin.parse_cubin(str(obj))
        local = {k: m["local_bytes"] for k, m in kernels.items()}
    else:
        text = obj.read_text()
        kernels = H.P.parse_ptx(text)
        local = {k: sum(sz for sp, sz in m.vars.values() if sp == "local") for k, m in kernels.items()}
    for k in G.POSITIVE:
        if local[k]:
            raise AssertionError(f"{obj} {k}: still uses {local[k]} local bytes")
    if not local["g5_copy"]:
        raise AssertionError("a whole-struct copy still needs local storage")
    for k in (*G.ALL_KERNELS, "oob"):
        mem = H.R.make_mem("nvidia")
        px = mem.alloc(4 * n, struct.pack(f"<{n}f", *x))
        py = mem.alloc(4 * n, struct.pack(f"<{n}f", *y))
        pu = mem.alloc(4 * n, struct.pack(f"<{n}I", *u))
        po = mem.alloc(48 * n, b"\xee" * (48 * n))
        pt = mem.alloc(64, tag="trap")
        sl = H.R.pack_slice
        dst = po
        record = [0] * 16
        if k in ("g5_saxpy", "oob"):
            dst = py
            if k == "oob":
                k = "g5_saxpy"
                line = G.marker_line(src, "G5_LINE_SAXPY")
                record = H.record(1, line, (n - 1, 0, 0), n - 1, n - 1, n - 1)
                ref[k][-1] = H.f32u(y[-1])
            args = sl(py, n - (record[0] != 0)) + sl(px, n) + struct.pack("<fI", 2.5, n)
        elif k in ("g5_sargs", "g5_copy"):
            dst = py
            args = sl(py, n) + sl(px, n) + struct.pack("<f4xI", 1.5 if k == "g5_sargs" else 0.5, n)
        elif k == "g5_pargs":
            args = struct.pack("<QQI4x", po, pu, n)
        elif k == "g5_mixed":
            m = G.MIXED
            args = sl(po, 12 * n) + struct.pack("<BbhHBxf4xQ8x4I", m["a"], m["d"], m["b"], m["c"], m["e"],
                                               m["f"], m["g"], *m["v"])
        elif k == "g5_loop":
            args = sl(po, n) + sl(pu, G.LOOP_W)
        else:
            raise AssertionError(k)
        grid, wg = (1, 1, 1), (n, 1, 1)
        if be == "nvidia":
            H.R.run_bin(be, str(obj), k, grid, wg, mem, args, trap_addr=pt, has_traps=k != "g5_pargs")
        else:
            H.P.run_kernel(text, k, grid, wg, mem, H.ptx_params(text, k, args, pt, grid, wg))
        got = list(struct.unpack(f"<{len(ref[k])}I", mem.read_bytes(dst, len(ref[k]) * 4)))
        if got != ref[k]:
            i = next(i for i, val in enumerate(got) if val != ref[k][i])
            raise AssertionError(f"{obj} {k}: word {i} got {got[i]:#x}, expected {ref[k][i]:#x}")
        rec = list(struct.unpack("<16I", mem.read_bytes(pt, 64)))
        if rec != record:
            raise AssertionError(f"{obj} {k}: trap {rec}, expected {record}")


def main():
    source = Path(sys.argv[2]) / "g5.fsc"
    source.write_text(G.program())
    for be, sm, opt in H.jobs():
        if be == "amd":
            continue
        work = Path(sys.argv[2]) / f"{be}_{sm}{opt}"
        check_small(be, compile_module(be, sm, opt, HERE / "h4_params.fsc", work / "scalar"))
        check_slots(be, compile_module(be, sm, opt, source, work / "slots"), G.program())
    print("  ok: scalar and aggregate parameters, traps and fallback copies on all NVIDIA simulator targets at -O0 and -O2")


if __name__ == "__main__":
    main()
