#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# H4b: dynamic convergence and post-loop ballot checks for Pascal and Volta+.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

python3 -I - "$ROOT" "$FICSHC" "$WORK" <<'PY'
import os
import struct
import subprocess
import sys

root, compiler, work = sys.argv[1:]
sys.path.insert(0, os.path.join(root, "tools"))
import run_gpu_isa_sim as R
import sim_nv_cubin as N


def nested(t):
    total = 0
    for i in range(1, (t & 7) + 1):
        for j in range(1, min(i, 6) + 1):
            if j == (t & 3):
                break
            if j == 2:
                continue
            total += (j if t & 8 else t) + i
    return total


cases = {"plain": int, "early": int, "short_circuit": lambda t: min(t, 11), "nested": nested, "split": lambda t: min(t, 25)}
src = os.path.join(root, "tests", "gpu", "h4b_loop.fsc")
# NV8: check the Hopper encoding independently of the verifier and simulator.
# In ptxas SM90 BRA, bits 16..23 hold the low byte of the signed displacement
# in words (e.g. 0x10 means 4 instructions forward when bits 34..81 are zero).
for target in ("sm_90", "sm_90a"):
    obj = R.compile_gpu(compiler, "nvidia:" + target, src, os.path.join(work, target), watchdog=False)
    sm, kernels = N.parse_cubin(obj)
    assert sm == 90
    ops = kernels["plain"]["insts"]
    offsets = []
    for op in ops:
        if op["mnem"] != "BRA":
            continue
        word = op["word"]
        delta = N.bits(word, 16, 8) | (N.sbits(word, 34, 48) << 8)
        dest = op["pc"] + 16 + 4 * delta
        assert dest % 16 == 0 and 0 <= dest < len(ops) * 16, (target, op["pc"], dest)
        offsets.append(delta)
    assert min(offsets) < 0 < max(offsets), (target, offsets)

runs = 0
for target in [*R.NVIDIA_TARGETS, "sm_86"]:
    for opt in ("-O0", "-O2"):
        out_dir = os.path.join(work, target + opt)
        obj = R.compile_gpu(compiler, "nvidia:" + target, src, out_dir, [opt], watchdog=False)
        subprocess.run([sys.executable, "-I", os.path.join(root, "tools", "verify_nv_cubin.py"),
                        obj, "--expect-sm", target[3:]], check=True, stdout=subprocess.DEVNULL)
        sm, kernels = N.parse_cubin(obj)
        for name, ref in cases.items():
            label = f"{target} {opt} {name}"
            ops = kernels[name]["insts"]
            if sm >= 70:
                for op in ops:
                    if op["mnem"] in ("BSSY", "BSYNC"):
                        assert N.bits(op["word"], 73, 1) == (sm >= 100), label
            # A short-circuit condition needs a loop barrier enclosing its own selection barrier.
            if name in ("plain", "early", "short_circuit"):
                pushes = [op for op in ops if op["mnem"] in ("SSY", "BSSY")]
                joins = [op for op in ops if op["mnem"] in ("SYNC", "BSYNC")]
                assert len(pushes) == len(joins) >= (2 if name == "short_circuit" else 1), label
                if sm >= 70 and name == "short_circuit":
                    assert len({N.bits(op["word"], 16, 4) for op in pushes}) >= 2, label
            mem = R.make_mem("nvidia")
            pt = mem.alloc(64, tag="trap")
            out = mem.alloc(128, b"\x55" * 128)
            R.run_bin("nvidia", obj, name, (1, 1, 1), (32, 1, 1), mem, R.pack_slice(out, 32),
                      trap_addr=pt, has_traps=True, max_steps=10000)
            assert mem.read_bytes(pt, 64) == bytes(64), f"{label} unexpected trap"
            got = struct.unpack("<32I", mem.read_bytes(out, 128))
            for t, v in enumerate(got):
                want = ref(t) ^ 0xffffffff
                if name == "early":
                    want = 0x55555555 if t == 5 else ref(t) ^ 0xffffffdf
                assert v == want, f"{label} lane {t} got {v:#x}, expected {want:#x}"
            runs += 1
print(f"  ok: {runs} loop convergence runs, all lanes and ballots exact")

# The 16th live ID is representable. An apparently overflowing sequence of checked stores
# still runs, with each lane writing once. Pascal uses a stack and accepts a 17th nested if.
cases_dir = os.path.join(root, "tests", "gpu", "cases")
for target in ("sm_61", "sm_70", "sm_89", "sm_120"):
    src = os.path.join(cases_dir, "H4b_barriers_ok.fsc")
    obj = R.compile_gpu(compiler, "nvidia:" + target, src, os.path.join(work, target), ["-O0"], watchdog=False)
    sm, kernels = N.parse_cubin(obj)
    if sm >= 70:
        ids = [N.bits(op["word"], 16, 4) for op in kernels["nested"]["insts"] if op["mnem"] == "BSSY"]
        assert sorted(ids) == list(range(16)), (target, ids)
    mem = R.make_mem("nvidia")
    pt = mem.alloc(64, tag="trap")
    out = mem.alloc(128, b"\xff" * 128)
    R.run_bin("nvidia", obj, "sequential", (1, 1, 1), (32, 1, 1), mem, R.pack_slice(out, 32),
              trap_addr=pt, has_traps=True, max_steps=10000)
    assert mem.read_bytes(pt, 64) == bytes(64), target
    assert list(struct.unpack("<32I", mem.read_bytes(out, 128))) == list(range(17)) + [0xffffffff] * 15, target
src = os.path.join(cases_dir, "H4b_barriers_overflow.fsc")
R.compile_gpu(compiler, "nvidia:sm_61", src, os.path.join(work, "stack"), watchdog=False)
print("  ok: 16 live barriers, sequential checked stores and deeper Pascal stack")
PY
