#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Weaken individual waits in emitted RDNA code objects and execute them offline."""

import argparse
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import run_gpu_isa_sim as runner
import sim_amd_hsaco as sim


KERNEL = "hist256_u32"


def execute(path, km, check, n=251):
    # Eight waves, one partially active for the input load. Every lane joins both barriers.
    grid, wg = (1, 1, 1), (256, 1, 1)
    mem = sim.SimMemory()
    values = [(i * 37 + 11) % 113 for i in range(256)]
    src = mem.alloc(1024, struct.pack("<256I", *values))
    dst = mem.alloc(1024)
    trap = mem.alloc(64)
    user = runner.pack_slice(dst, 256) + runner.pack_slice(src, 256) + struct.pack("<I", n)
    args = runner.pack_kernargs(user, km["kernarg_size"], trap, grid, wg, True, backend="amd")
    sim.run_kernel(str(path), KERNEL, grid, wg, mem, args, check_waits=check)
    expected = [0] * 256
    for x in values[:n]:
        expected[x] += 1
    if mem.read_bytes(dst, 1024) != struct.pack("<256I", *expected) or mem.read_u(trap, 4):
        raise AssertionError(f"{path}: wrong histogram or trap")


def weaken(data, wait, bit):
    """Translate the decoded PC through an executable ELF64 section and change count 0 to 1."""
    address = wait["addr"]
    shoff, = struct.unpack_from("<Q", data, 40)
    stride, count = struct.unpack_from("<HH", data, 58)
    for i in range(count):
        flags, va, off, size = struct.unpack_from("<QQQQ", data, shoff + i * stride + 8)
        if flags & 4 and va <= address and address + 4 <= va + size:
            pos = off + address - va
            word, = struct.unpack_from("<I", data, pos)
            if [word] != wait["words"] or word & bit:
                raise AssertionError(f"unexpected wait encoding at 0x{address:x}")
            return data[:pos] + struct.pack("<I", word | bit) + data[pos + 4:]
    raise AssertionError(f"no executable section for wait at 0x{address:x}")


def check_target(ficshc, target, tmp):
    path = Path(runner.compile_gpu(ficshc, f"amd:{target}", str(ROOT / "tests/gpu/p1b_scan_hist.fsc"),
                                   str(tmp / target)))
    cpu, kernels = sim.parse_hsaco(str(path))
    km = kernels[KERNEL]
    execute(path, km, True)
    insts = km["insts"]
    gen = km["isa_gen"]
    for prefixes, kind, action in [
        (("global_load_",), "load", "reads v"),
        (("global_atomic_add",), "load", "reads v"),
        (("ds_add_rtn_",), "ds", "reads v"),
        (("s_load_b64", "s_load_dwordx2"), "km", "reads s"),
        (("ds_load_", "ds_read_"), "ds", "reads v"),
        (("ds_store_", "ds_write_"), "ds", "releases LDS"),
    ]:
        index = next(i for i, ins in enumerate(insts) if ins["mnem"].startswith(prefixes))
        producer = insts[index]
        if gen == 12:
            mnemonic, bit = f"s_wait_{kind}cnt", 1
        else:
            mnemonic = "s_waitcnt"
            bit = {10: 1, 11: 1024}[gen] if kind == "load" else {10: 256, 11: 16}[gen]
        wait = next(ins for ins in insts[index + 1:] if ins["mnem"] == mnemonic)
        mutated = tmp / "weak.hsaco"
        mutated.write_bytes(weaken(path.read_bytes(), wait, bit))
        # Functional simulation alone cannot see the error. The checked run must name
        # this producer, and a skipped global load must not create a phantom dependency.
        execute(mutated, km, False)
        if kind == "load":
            execute(mutated, km, True, n=0)
        try:
            execute(mutated, km, True)
        except sim.WaitHazard as exc:
            if action not in str(exc) or f"0x{producer['addr']:x} {producer['mnem']}" not in str(exc):
                raise
        else:
            raise AssertionError(f"{cpu}: missed weakened {kind} wait at 0x{wait['addr']:x}")
    print(f"{cpu}: histogram passed, skipped load passed, 6 weakened waits detected")


def check_partial_waits():
    # Isolate FIFO retirement, lane identity and the second dword of a scratch reload
    # without relying on the allocator picking a particular spill or overwrite.
    wave = SimpleNamespace(kmeta={"name": "partial", "isa_gen": 11}, wid=0,
                           sgpr=[0], vgpr=[[0, 0, 0], [0, 0, 0]])
    waits = sim._RdnaWaits(wave, "gfx1101", (0, 0, 0))

    def issue(pc, mnemonic, imm=0):
        waits.begin({"mnem": mnemonic, "addr": pc, "words": [imm]}, [])

    issue(0, "global_load_b32")
    wave.vgpr[0][0] = 1
    issue(8, "scratch_load_b64")
    wave.vgpr[0][1] = wave.vgpr[0][2] = 2
    issue(16, "s_waitcnt", 0x07f7)  # gfx11 vmcnt(1)
    issue(20, "v_mov_b32_e32")
    wave.vgpr[1][2] = wave.vgpr[0][0]  # earlier load ready, other lane independent
    try:
        wave.vgpr[0][2] = 3
    except sim.WaitHazard as exc:
        if "overwrites v2 lane 0" not in str(exc):
            raise
    else:
        raise AssertionError("vmcnt(1) retired both loads")
    issue(24, "s_waitcnt", 0x03f7)  # gfx11 vmcnt(0)
    issue(28, "ds_load_b32")
    wave.vgpr[0][2] = 4
    issue(36, "s_load_b32")
    wave.sgpr[0] = 5
    issue(44, "s_waitcnt", 0xfc17)  # gfx11 lgkmcnt(1), mixed DS and scalar
    issue(48, "v_mov_b32_e32")
    try:
        wave.vgpr[0][1] = wave.vgpr[0][2]
    except sim.WaitHazard as exc:
        if "reads v2 lane 0" not in str(exc):
            raise
    else:
        raise AssertionError("lgkmcnt(1) incorrectly assumed FIFO for a mixed queue")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ficshc", default=runner.FICSHC)
    args = parser.parse_args()
    check_partial_waits()
    with tempfile.TemporaryDirectory(prefix="rdna-waits-") as tmp:
        for target in ("gfx1010", "gfx1030", "gfx1101", "gfx1150", "gfx1200"):
            check_target(args.ficshc, target, Path(tmp))


if __name__ == "__main__":
    main()
