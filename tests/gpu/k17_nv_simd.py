# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""K17 NVIDIA offline tests. Run through test_k17_nv_simd.sh."""

import concurrent.futures
import os
from pathlib import Path
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "tools")]
import k17_simd_lib as ref
import sim_nv_cubin as sass
import sim_nv_ptx as ptx
import verify_nv_cubin as verify

SMS = (60, 61, 62, 70, 72, 75, 80, 86, 87, 89, 90, 100, 103, 110, 120, 121)


class Launch:
    """All kernels have fixed workgroups, bounds checks and naturally aligned parameters."""

    def __init__(self, obj):
        self.obj = obj
        self.mem = sass.SimMemory()
        self.args = bytearray()

    def arg(self, raw, align):
        self.args.extend(bytes(-len(self.args) % align) + raw)

    def buf(self, raw, unit):
        p = self.mem.alloc(len(raw), raw)
        self.arg(struct.pack("<QQ", p, len(raw) // unit), 8)
        return lambda: self.mem.read_bytes(p, len(raw))

    def run(self, name, groups=1, threads=32, poisoned=False):
        trap = self.mem.alloc(64)
        self.arg(struct.pack("<Q", trap), 8)
        grid, wg = (groups, 1, 1), (threads, 1, 1)
        if self.obj.suffix == ".ptx":
            ptx.run_kernel(self.obj.read_text(), name, grid, wg, self.mem, bytes(self.args))
        else:
            sass.run_kernel(str(self.obj), name, grid, wg, self.mem, bytes(self.args))
        state = self.mem.read_u(trap, 4)
        if state != (2 if poisoned else 0):
            raise AssertionError(f"{name}: unexpected trap state {state}")


def check_types(obj):
    for t in ref.TYPES:
        c = Launch(obj)
        for raw in ref.input_raw(t):
            c.buf(raw, 16)
        nr, ns, nm, nq = ref.sizes(t)
        size = 8 if t == "f64x2" else 4
        r, s = c.buf(bytes(nr), 16), c.buf(bytes(ns), size)
        c.arg(ref.param_bits(t).to_bytes(size, "little"), size)
        if nm:
            m, q = c.buf(bytes(nm), 4), c.buf(bytes(nq), 8)
        c.run(f"k_{t}", 2, 64)
        ref.check(t, r(), s(), m() if nm else b"", q() if nq else b"", mode="exact")

    # Vector parameter, @device call and struct field.
    c = Launch(obj)
    for raw in ref.input_raw("u8x16"):
        c.buf(raw, 16)
    r = c.buf(bytes(ref.NL * ref.U8W_NR * 16), 16)
    q = c.buf(bytes(ref.NL * ref.U8W_NQ * 8), 8)
    c.arg(bytes(ref.U8W_P), 16)
    st = c.buf(ref.u8w_st_input(), 32)
    c.run("k_u8x16w", 2, 64)
    ref.check_u8w(r(), q(), st())


def check_copies(obj):
    data = bytes((i * 31 + 17) & 255 for i in range(512))
    for name, unit, raw in (("k_copy", 16, data), ("k_bytes", 1, b"\0" + data)):
        c = Launch(obj)
        c.buf(raw, unit)
        out = c.buf(bytes(len(raw)), unit)
        c.run(name)
        if out() != raw:
            raise AssertionError(f"{name}: got {out()[:17].hex()}, expected {raw[:17].hex()}")

    c = Launch(obj)
    packets = b"".join(b"X" + data[i:i + 16] for i in range(0, len(data), 16))
    c.buf(packets, 17)
    out = c.buf(bytes(len(packets)), 17)
    c.run("k_packed")
    if out() != b"".join(b"\0" + data[i:i + 16] for i in range(0, len(data), 16)):
        raise AssertionError("k_packed: vector fields at byte offsets")

    c = Launch(obj)
    a, b = c.buf(data, 16), c.buf(data[::-1], 16)
    c.arg(struct.pack("<I", 3), 4)
    c.run("k_swap")
    if a() != data[::-1] or b() != data:
        raise AssertionError("k_swap: cyclic vector phis did not exchange all four words")


def check_spill(obj):
    c = Launch(obj)
    words = list(range(1, 32 * 8 * 4 + 1))
    c.buf(struct.pack("<1024I", *words), 16)
    out = c.buf(bytes([0xA5]) * 128, 4)
    c.run("k_spill", poisoned=True)
    total = sum(x for i, x in enumerate(words) if (i // 4) % 2 == 0)
    got = struct.unpack("<32I", out())
    if got != (total, 0xA5A5A5A5) * 16:
        raise AssertionError(f"k_spill: expected {total} in even lanes and no writes in odd lanes, got {got}")
    if obj.suffix == ".cubin" and sass.parse_cubin(str(obj))[1]["k_spill"]["local_bytes"] <= 32:
        raise AssertionError("k_spill: expected local storage beyond the two parameter slots")


def check_division(obj):
    # nextDown(1) exposes the midpoint in the Newton correction. Include
    # both signs, ties at zero and each possible subnormal shift count.
    one = 1023 << 52
    tiny = 1 << 52
    pairs = [(x, one - 1) for x in (tiny, one, one + tiny)]
    pairs += [(1, one), (1, one + tiny), (3, one + tiny), (tiny, 1), (one, 1), (1, tiny)]
    pairs += [(tiny + (1 << (n - 1)), one + n * tiny) for n in range(1, 54)]
    pairs += [(tiny + 1, one + tiny + 1), (tiny + 3, one + tiny - 1)]
    pairs = [(x | (s >> 1) << 63, y | (s & 1) << 63) for x, y in pairs for s in range(4)]
    c = Launch(obj)
    for values in zip(*pairs):
        c.buf(struct.pack("<256Q", *values), 16)
    out = c.buf(bytes(2048), 16)
    c.run("k_div64", 4)
    for (x, y), got in zip(pairs, struct.unpack("<256Q", out())):
        want = ref.fop("div", 64, (x, y))
        if got != want:
            raise AssertionError(f"k_div64: {x:#x} / {y:#x} gave {got:#x}, expected {want:#x}")


def simulate(obj):
    try:
        check_copies(obj)
        check_spill(obj)
        check_division(obj)
        check_types(obj)
    except Exception as e:
        raise RuntimeError(f"{obj}: {e}") from e


def main(fc, work):
    work.mkdir(exist_ok=True, parents=True)
    src = work / "k17.fsc"
    src.write_text(ref.kernels() + ref.U8W_KERNEL + "\n" + (HERE / "cases/K17_nv_simd.fsc").read_text())
    targets = ",".join(f"{be}:sm_{sm}" for be in ("nvidia", "nvidia-ptx") for sm in SMS)
    jobs = []
    for opt in ("-O0", "-O2"):
        out = work / opt
        out.mkdir()
        cmd = [fc, opt, f"--gpu={targets}", "--debug-gpu=verify", "--gpu-emit-only", f"--gpu-emit-dir={out}", src]
        result = subprocess.run(cmd, text=True, capture_output=True)
        if result.returncode:
            raise RuntimeError(result.stderr)
        for sm in SMS:
            cubin = out / f"k_f32x4.sm_{sm}.cubin"
            text = out / f"k_f32x4.sm_{sm}.ptx"
            errors = verify.verify_cubin(str(cubin), sm, "base", False, False)
            errors += verify.verify_ptx_file(str(text), sm, "base")
            if errors:
                raise AssertionError(f"{opt} sm_{sm}: {errors}")
            # These two operations must be safe at odd addresses. The
            # functional simulators allow unaligned wide accesses.
            kernels = ptx.parse_ptx(text.read_text())
            for name in ("k_bytes", "k_packed"):
                accesses = [op for _, _, op, _, _ in kernels[name].insts if op[:2] in (["ld", "global"], ["st", "global"])]
                if sum(op == ["ld", "global", "u8"] for op in accesses) != 16 or \
                        sum(op == ["st", "global", "u8"] for op in accesses) != 16:
                    raise AssertionError(f"{name}: expected 16 byte loads and 16 byte stores")
            if sm in (61, 89, 120):
                jobs.append(cubin)
            if sm in (61, 89):
                jobs.append(text)
        print(f"  ok: {opt} 16 SASS and 16 PTX modules verified")
    workers = max(1, min(len(jobs), int(os.environ.get("GPU_SIM_JOBS", os.cpu_count() or 1))))
    with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
        list(pool.map(simulate, jobs))
    print("  ok: 12 kernels exact at -O0/-O2 on sm_61/89/120 SASS and sm_61/89 PTX")


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
