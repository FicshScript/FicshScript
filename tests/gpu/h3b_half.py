# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Bit-exact binary16 conversions on NVIDIA, including overflow, ties and NaN payloads."""

from concurrent.futures import ProcessPoolExecutor
import os
from pathlib import Path
import random
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import g5c_half_lib as H
from h3b_fp import build, run


def half_case(obj, kernel, xs):
    narrow = kernel == "g5c_h"
    fi, fo = ("I", "H") if narrow else ("H", "I")
    ref = H.f32_to_f16 if narrow else H.f16_to_f32
    n = len(xs)
    src = struct.pack(f"<{n}{fi}", *xs)
    raw = run(obj, kernel, src, n, n * struct.calcsize(fo), dst_first=True)
    bad = [(hex(x), hex(y), hex(ref(x))) for x, y in zip(xs, struct.unpack(f"<{n}{fo}", raw)) if y != ref(x)]
    if bad:
        raise AssertionError(f"{obj} {kernel}: {len(bad)}/{n} wrong (input, got, expected): {bad[:3]}")


def half_jobs(ficshc, work):
    src = work / "half.fsc"
    src.write_text(H.KERNELS + "\nfn main() {}\n")
    # Every input exponent, both signs, normal and subnormal ties, overflow
    # boundaries and every retained payload bit of quiet and signaling NaNs.
    rng = random.Random(H.SEED)
    small = [0, 1, 0x7fffff, 0x32ffffff, 0x33000000, 0x33000001, 0x33c00000,
             0x387fe000, 0x38800000, 0x3f801000, 0x3f803000, 0x477fefff,
             0x477ff000, 0x477ff001, 0x7f7fffff, 0x7f800000]
    small.extend(0x7f800000 | (1 << k) for k in range(23))
    small.extend((e << 23) | rng.getrandbits(23) for e in range(256))
    small.extend(0x7f800000 | (m << 13) for m in range(1024))
    small += [x | 0x80000000 for x in small]
    small += [0] * (-len(small) % 64)
    halves = list(range(0x7c00, 0x8000)) + list(range(0xfc00, 0x10000))
    halves += list(range(0x401)) + list(range(0x8000, 0x8401)) + [0x3c00] * 62
    for arch in ("89", "61", "120", "ptx"):
        for opt in ("O2", "O0", "fast"):
            obj = build(ficshc, work, src, arch, opt)
            if arch == "ptx":
                text = obj.read_text()
                if "cvt.rn.f16.f32" not in text or "cvt.f32.f16" not in text:
                    raise AssertionError(f"{obj}: missing PTX conversion")
            for name, vals in (("g5c_h", small), ("g5c_g", halves)):
                if arch == "89" and opt == "O2":
                    if name == "g5c_g":
                        vals = list(range(65536))
                    else:
                        vals = vals + H.edge_inputs()[::17]
                        vals += [0] * (-len(vals) % 64)
                for start in range(0, len(vals), 4096):
                    yield obj, name, vals[start:start+4096]
                if arch != "ptx":
                    text = (obj.parent / f"{name}.nvidia-sm_{arch}.s").read_text()
                    if ("F2F.F16.F32" if name == "g5c_h" else "F2F.F32.F16") not in text:
                        raise AssertionError(f"{obj} {name}: missing SASS conversion")


def main(ficshc, work):
    cases = half_jobs(ficshc, work)
    # Run the numerical repro first, even on older compilers without listings.
    first = next(cases)
    half_case(*first)
    jobs = list(cases)
    with ProcessPoolExecutor(max_workers=min(8, int(os.getenv("GPU_SIM_JOBS", "4")))) as pool:
        results = [pool.submit(half_case, *job) for job in jobs]
        for result in results:
            result.result()
    print(f"  ok: {len(first[2]) + sum(len(j[2]) for j in jobs)} NVIDIA half conversions exact on SASS and PTX")


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
