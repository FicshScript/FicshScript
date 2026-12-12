#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Compare compiled RDNA kernels with a seeded, bit-exact Python reference.

Offline by default. Uses the same LLVM_OBJDUMP as tools/sim_amd_hsaco.py.
Add --live to also compare the same inputs on gfx1101 via ROCr.
"""

import argparse
import os
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path(__file__).resolve().with_suffix(".fsc")
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tools"))
import sim_amd_hsaco as sim
from rdna_targets import rdna_targets

U32 = 0xffffffff
N = 256
PLANES = ("mix", "wide.lo", "wide.hi", "float", "shuffle", "scan", "ballot.lo", "ballot.hi")
OUTPUT = struct.Struct(f"<{len(PLANES) * N + 16}I")


def inputs(seed):
    rng = random.Random(seed)
    data = [rng.getrandbits(32) for _ in range(N)]
    # Include signed boundaries, extreme shifts and carry chains in every run.
    data[:8] = [0, 1, U32, U32 - 1, 0x80000000, 0x7fffffff, 0x55555555, 0xaaaaaaaa]
    return data


def reference(data):
    mix, low, high, fp = [], [], [], []
    for i, a in enumerate(data):
        b = data[a & 255]
        x = a
        for k in range(1 + (b & 7)):
            shift = (x >> 27) | 1
            rot = ((x << shift) | (x >> (32 - shift))) & U32
            if x & 0x80000000:
                x = rot ^ ((b + k) & U32)
            else:
                x = (rot * 0x9e3779b9 + i) & U32
        mix.append(x)
        wide = x * b + (a << 31)
        low.append(wide & U32)
        high.append((wide >> 32) & U32)
        # Express the entire f32 calculation in eighths, truncating toward zero.
        eighths = ((a & 65535) - 32768) * (b >> 25) + 6
        fp.append(int(eighths / 8) & U32)

    shuffle, scan, mask_lo, mask_hi = [], [], [], []
    hist = [0] * 16
    for v in data:
        hist[v % 16] = (hist[v % 16] + (v >> 4)) & U32
    for base in range(0, N, 128):
        tile = [data[base + (37 * i + 71) % 128] for i in range(128)]
        for start in (0, 64):
            wave = tile[start:start + 64]
            shuffle.extend(wave[32:] + wave[:32])
            mask = sum((v & 1) << j for j, v in enumerate(wave))
            prefix = 0
            for v in wave:
                prefix += v
                scan.append(prefix & U32)
                mask_lo.append(mask & U32)
                mask_hi.append(mask >> 32)
    return mix + low + high + fp + shuffle + scan + mask_lo + mask_hi + hist


def simulate(path, target, raw):
    cpu, kernels = sim.parse_hsaco(path)
    if cpu != target:
        raise ValueError(f"expected {target} HSACO, got {cpu}")
    mem = sim.SimMemory()
    src = mem.alloc(len(raw), raw, tag="data")
    initial = OUTPUT.pack(*([0xdeadbeef] * (len(PLANES) * N) + [0] * 16))
    dst = mem.alloc(len(initial), initial, tag="out")
    trap = mem.alloc(64, tag="trap")
    # Fixed workgroup ABI: two (address, length) slices and the fast trap record.
    args = struct.pack("<5Q", dst, OUTPUT.size // 4, src, N, trap)
    for name, width in (("mix32", 32), ("exchange64", 64)):
        meta = kernels[name]
        if meta["wave_size"] != width or meta["kernarg_size"] != len(args):
            raise ValueError(f"{name}: unexpected wave size or kernarg layout")
        wg = width * 2
        sim.run_kernel(path, name, (N // wg, 1, 1), (wg, 1, 1), mem, args,
                       max_steps_per_wave=50000, check_waits=True)
        record = mem.read_bytes(trap, 64)
        if any(record):
            raise ValueError(f"{name}: unexpected trap {record.hex()}")
        if mem.read_bytes(src, len(raw)) != raw:
            raise ValueError(f"{name}: input modified")
    return mem.read_bytes(dst, OUTPUT.size)


def compare(result, expected):
    if len(result) != OUTPUT.size:
        raise ValueError(f"expected {OUTPUT.size} bytes, got {len(result)}")
    for i, got in enumerate(OUTPUT.unpack(result)):
        if got != expected[i]:
            plane, lane = divmod(i, N)
            label = PLANES[plane] if plane < len(PLANES) else "histogram"
            raise ValueError(f"{label}[{lane}] got {got:#010x}, expected {expected[i]:#010x}")


def main():
    targets = [t["name"] for t in rdna_targets()]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ficshc", type=Path, default=ROOT / "build/ficshc")
    parser.add_argument("--seed", type=lambda s: int(s, 0), default=0x7800)
    parser.add_argument("--target", type=lambda s: s.removeprefix("amd:"), choices=targets)
    parser.add_argument("--live", action="store_true", help="also run gfx1101 or gfx11-generic on ROCr")
    args = parser.parse_args()
    live_target = args.target or "gfx1101"
    if args.live and live_target not in ("gfx1101", "gfx11-generic"):
        parser.error("--live requires gfx1101 or gfx11-generic")
    if args.target:
        targets = [args.target]

    data = inputs(args.seed)
    raw = struct.pack(f"<{N}I", *data)
    expected = reference(data)
    command = [args.ficshc.resolve(), "-O2", "--memory=fast", SOURCE]
    stage = "compile"
    with tempfile.TemporaryDirectory(prefix="rdna-diff-") as tmp:
        try:
            spec = ",".join("amd:" + target for target in targets)
            subprocess.run([*command, f"--gpu={spec}", "--gpu-emit-only",
                            f"--gpu-emit-dir={tmp}"], check=True, cwd=ROOT)
            for target in targets:
                stage = f"sim --target {target}"
                name = f"mix32.{target}.hsaco" if len(targets) > 1 else "mix32.hsaco"
                compare(simulate(Path(tmp) / name, target, raw), expected)
            print(f"RDNA differential PASS seed={args.seed} targets={len(targets)} "
                  f"kernels={2 * len(targets)} words={len(expected) * len(targets)} (simulated)")
            if args.live:
                stage = f"--live --target {live_target}"
                if os.environ.get("FICSH_GPU_LIVE") == "0":
                    print(f"SKIP {live_target} live disabled")
                    return 77
                exe = Path(tmp) / "live"
                subprocess.run([*command, f"--gpu=amd:{live_target}", "-o", exe], check=True, cwd=ROOT)
                run = subprocess.run([exe], input=raw, stdout=subprocess.PIPE, timeout=60,
                                     env={**os.environ, "FICSH_GPU_BACKEND": "amd"})
                if run.returncode == 77:
                    print(f"SKIP {live_target} device unavailable")
                    return 77
                run.check_returncode()
                compare(run.stdout, expected)
                print(f"RDNA differential PASS seed={args.seed} {live_target} ROCr words={len(expected)}")
        except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as exc:
            print(f"RDNA differential FAIL --seed {args.seed} {stage}: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
