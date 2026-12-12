# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Check SASS poison-guarded 32-bit and 64-bit load spill writeback."""

from pathlib import Path
import re
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from sim_nv_cubin import MemoryFault, SimMemory, run_kernel

SOURCE = ROOT / "tests/gpu/h2b_nv_spill.fsc"
TARGETS = (61, 70, 75, 80, 86, 89, 90, 120)
LANES = 32
LOADS = 20
LENGTH = LANES * LOADS
SENTINEL = 0xEEEEEEEE


def check_spill_stores(listing, width):
    suffix = r"\.64" if width == 64 else ""
    pairs = re.findall(
        rf"(@!?P\d+) LDG\.[\w.]+ (R\d+), [^\n]+\n"
        rf"\s*/\*[\da-f]+\*/\s+(?:(@!?P\d+) )?STL{suffix} \[[^\]]+\], (R\d+)",
        listing,
    )
    spills = [(load_pred, store_pred) for load_pred, dst, store_pred, src in pairs if dst == src]
    if not spills or any(load_pred != store_pred for load_pred, store_pred in spills):
        raise SystemExit(f"expected {width}-bit spill stores with the same predicates as their loads: {spills}")


def first_load_line(kernel):
    lines = SOURCE.read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"fn {kernel}("))
    return next(i + 1 for i in range(start, len(lines)) if "let x0 = a[k]" in lines[i])


def check_kernel(cubin, kernel, width):
    # The 64-bit input has both words nonzero so the result checks both.
    words_per_value = 3 if width == 64 else 1
    value = struct.pack("<Q", (2 << 32) + 1) if width == 64 else struct.pack("<I", 1)
    mem = SimMemory()
    inp = mem.alloc(LENGTH * len(value), value * LENGTH)
    out = mem.alloc(LANES * 4, struct.pack("<I", SENTINEL) * LANES)
    trap = mem.alloc(64)
    args = struct.pack("<5Q", inp, LENGTH, out, LANES, trap)
    try:
        run_kernel(str(cubin), kernel, (1, 1, 1), (LANES, 1, 1), mem, args, max_steps_per_warp=20_000)
    except MemoryFault as exc:
        raise SystemExit(f"{kernel}: MemoryFault: {exc}") from exc

    subgroup_sum = (LANES - 1) * LOADS * words_per_value
    actual = struct.unpack("<32I", mem.read_bytes(out, LANES * 4))
    for lane, result in enumerate(actual):
        expected = SENTINEL if lane == 1 else subgroup_sum
        if result != expected:
            raise SystemExit(f"{kernel}: lane {lane} output {result}, expected {expected}")

    line = first_load_line(kernel)
    expected_trap = (2, 1, 0, line, 1, 0, 0, 1, 0x01000001, 0, LENGTH, 0, 0, 0, 0, 0)
    actual_trap = struct.unpack("<16I", mem.read_bytes(trap, 64))
    if actual_trap != expected_trap:
        raise SystemExit(f"{kernel}: trap record {actual_trap}, expected {expected_trap}")


def main(ficshc, work):
    for sm in TARGETS:
        for opt in ("-O0", "-O2"):
            target = f"nvidia:sm_{sm}"
            out_dir = work / f"sm_{sm}{opt}"
            out_dir.mkdir()
            cmd = [ficshc, opt, f"--gpu={target}", "--debug-gpu=asm", "--debug-gpu=verify",
                   "--gpu-emit-only", f"--gpu-emit-dir={out_dir}", str(SOURCE)]
            result = subprocess.run(cmd, text=True, capture_output=True)
            if result.returncode:
                raise SystemExit(result.stderr)
            cubin, = out_dir.glob("*.cubin")
            subprocess.run(
                [sys.executable, "-I", str(ROOT / "tools/verify_nv_cubin.py"), str(cubin), "--expect-sm", str(sm)],
                check=True, stdout=subprocess.DEVNULL,
            )
            for width in (32, 64):
                kernel = f"spill{width}"
                check_kernel(cubin, kernel, width)
                listing = out_dir / f"{kernel}.nvidia-sm_{sm}.s"
                check_spill_stores(listing.read_text(), width)
            print(f"  ok: {target} {opt}: 32-bit and 64-bit guarded spills, subgroup sum and bounds trap")


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
