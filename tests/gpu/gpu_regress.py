# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Runs gpu_regress.fsc and two generated kernels on the AMD, SASS and PTX simulators against Python references."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import os
import random
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(HERE)]
import run_gpu_isa_sim as R
import sim_nv_ptx as P
from h2_trap_lib import ptx_params

N = 32
M = 0xFFFFFFFF
_rng = random.Random(7)
INP = [_rng.getrandbits(32) for _ in range(128)]
for _i in range(0, N, 5):
    INP[_i] &= ~15  # small values, zeros and both parities in the low bits
WORDS = (11, 22, 33, 44)


def s32(v):
    return (v & M) - ((v & 0x80000000) << 1)


def late_exit(t, k):
    i = 0
    while True:
        i += 1
        if t & 1 and i == 1:
            continue
        if i >= k & 7:
            return i


def narrow(t, k):
    x = INP[t]
    return (1 if (x + 1) & M else 0) + (((x | 0xF0) & 255) << 1) + ((~((x & 1) + 10) & 255) << 10) + \
        (((((x & 1) + 100) << 2) & 255) << 20)


def signed_locals(t, k):
    b = ((INP[t] & 0x7F) | 0x80) - 0x100
    h = ((INP[t] & 0x7FFF) | 0x8000) - 0x10000
    return b ^ (h << 1)


def quotient(a, b):
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def round_once(t, k):
    return 0x5D800001  # rounds up; by way of f64 the last bits are lost and the tie goes to even


def checked_latch(t, k):
    w, out = k, 0
    while w > 0:
        w -= 1
        if k < 10 and k == 5:
            break
        out += w
    return out


def pick(a):
    return 3 if a & 1 == 0 else a


def guarded_latch(t, k):
    r = 0
    for i in range(k):
        r ^= pick((INP[t] + i) & M)
    return r


def shared_arm(t, k):
    a = INP[t]
    return 4 if a & 1 == 0 and k > 1 else 32


def around_merge(t, k):
    v = 1
    for i in (5, 4, 3, 2):
        if INP[t] & 1:
            if t & 3 == i:
                break
            v = v * 3 + i
        elif t & 4:
            continue
        v += 7
    return v


def nested_exits(t, k):
    a = INP[t]
    for i in reversed(range(3, k + 3, 2)):
        w = i & 15
        while w > 0:
            w -= 1
            if a >> w & 1:
                if w == 2:
                    break
                if a & 64:
                    return i * 100 + w
    return a & 255


# kernel -> the expected word of lane t for argument k
CASES = {
    "exit_value": lambda t, k: k if INP[t] & 15 < 10 else 0,
    "late_exit": late_exit,
    "meet_after_continue": lambda t, k: sum(range(N)),
    "uniform_break": lambda t, k: k,
    "swap": lambda t, k: (10 + t) * 1000 + 200 + t if k % 2 == 0 else (200 + t) * 1000 + 10 + t,
    "narrow": narrow,
    "signed_locals": signed_locals,
    "constants": lambda t, k: 1,
    "guarded_load": lambda t, k: 0,
    "param_alias": lambda t, k: 14 if t & 1 else 107 + t,
    "uniform_div": lambda t, k: k // 3 + quotient(s32(INP[t]), -3),
    "round_once": round_once,
    "return_in_loop": lambda t, k: t + k if k & 1 and t != k else 7,
    "checked_latch": checked_latch,
    "guarded_latch": guarded_latch,
    "breaks_and_return": shared_arm,
    "around_merge": around_merge,
    "continue_outer": nested_exits,
    "unread_value": lambda t, k: 80 // (8001 % 2 + 1),
    "spilled_phi": lambda t, k: k * 32,
}
EXTRA = {"guarded_load": struct.pack("<5I", 1000000, *WORDS), "param_alias": struct.pack("<3I", 0, 7, 19), "spilled_phi": struct.pack("<3I", 0, 7, 19)}
GENERATED = {"many_arms": lambda t, k: INP[t] % 40 + 1 if INP[t] % 40 < 35 else 99, "many_phis": lambda t, k: 260 * 261 // 2 + 260}


def generated():
    """More nested selections, and more phis at one loop, than the fixed tables of the AMD backend once held"""
    head = "(out: []global u32, inp: []const global u32, k: u32) {\n    let tid = @global_id_x()\n"
    s = ["import std.gpu\n", "@kernel(workgroup = [32, 1, 1])\nfn many_arms" + head +
         "    let x = inp[tid] % 40u32\n    var r: u32 = 0u32\n    "]
    s += [f"if x == {i}u32 {{ r = {i + 1}u32 }} else " for i in range(35)]
    s += ["{ r = 99u32 }\n    out[tid] = r\n}\n", "@kernel(workgroup = [32, 1, 1])\nfn many_phis" + head]
    s += [f"    var v{i}: u32 = {i + 1}u32\n" for i in range(260)]
    s += ["    var i: u32 = 0u32\n    while i < k {\n        if i == 2u32 {\n"]
    s += [f"            v{i} += 1u32\n" for i in range(260)]
    s += ["        }\n        i += 1u32\n    }\n    out[tid] = " + " + ".join(f"v{i}" for i in range(260)) + "\n}\n"]
    return "".join(s)


def run(compiler, work, be, tgt, opt, mem, src):
    cases = GENERATED if src.stem == "generated" else CASES
    label = f"{be}:{tgt} {opt} --memory={mem}"
    d = Path(work) / f"{be}_{tgt}{opt}_{mem}_{src.stem}"
    d.mkdir()
    cmd = [compiler, "-I", str(ROOT), opt, f"--memory={mem}", f"--gpu={be}:{tgt}", "--debug-gpu=verify", "--gpu-emit-only",
           f"--gpu-emit-dir={d}", str(src)]
    cp = subprocess.run(cmd, capture_output=True, text=True)
    if cp.returncode:
        return [f"{label} {src.name}: {(cp.stderr + cp.stdout)[-600:]}"], 0
    obj, = d.glob({"amd": "*.hsaco", "nvidia": "*.cubin", "nvidia-ptx": "*.ptx"}[be])
    bad = []
    runs = 0
    for name, ref in cases.items():
        for k in (5, 8, 11):
            m = R.make_mem("amd" if be == "amd" else "nvidia")
            out, inp, trap = m.alloc(4 * N, bytes(4 * N)), m.alloc(512, struct.pack("<128I", *INP)), m.alloc(64, bytes(64))
            args = R.pack_slice(out, N) + R.pack_slice(inp, 128) + struct.pack("<I", k) + EXTRA.get(name, b"")
            grid, wg = (1, 1, 1), (N, 1, 1)
            try:
                if be == "nvidia-ptx":
                    text = obj.read_text()
                    P.run_kernel(text, name, grid, wg, m, ptx_params(text, name, args, trap, grid, wg), max_steps=2_000_000)
                else:
                    R.run_bin(be, str(obj), name, grid, wg, m, args, trap_addr=trap, has_traps=mem != "off", max_steps=200_000)
            except Exception as e:  # a fault, a deadlock or the step limit
                bad.append(f"{label} {name} k={k}: {type(e).__name__}: {str(e)[:200]}")
                continue
            got = struct.unpack(f"<{N}I", m.read_bytes(out, 4 * N))
            want = [ref(t, k) & M for t in range(N)]
            wrong = [t for t in range(N) if got[t] != want[t]]
            if wrong:
                t = wrong[0]
                bad.append(f"{label} {name} k={k}: {len(wrong)} wrong lanes, lane {t} has {got[t]:#x}, expected {want[t]:#x}")
            if m.read_bytes(trap, 64) != bytes(64):
                bad.append(f"{label} {name} k={k}: a check failed")
            runs += 1
    return bad, runs


def main():
    compiler, work = sys.argv[1:3]
    gen = Path(work) / "generated.fsc"
    gen.write_text(generated())
    jobs = [(compiler, work, be, tgt, opt, mem, src)
            for be, tgt in (("amd", "gfx1101"), ("amd", "gfx90a"), ("nvidia", "sm_61"), ("nvidia", "sm_89"), ("nvidia-ptx", "sm_89"))
            for opt, mem in (("-O0", "fast"), ("-O2", "fast"), ("-O3", "off"))
            for src in (HERE / "gpu_regress.fsc", gen)
            if be != "nvidia" or src != gen]  # SASS has 16 convergence barriers
    bad, runs = [], 0
    with ProcessPoolExecutor(int(os.environ.get("GPU_SIM_JOBS") or os.cpu_count() or 1)) as ex:
        for b, n in ex.map(run, *zip(*jobs)):
            bad += b
            runs += n
    for b in bad:
        print("FAIL:", b)
    if bad:
        sys.exit(1)
    print(f"  ok: {runs} runs of {len(CASES) + len(GENERATED)} kernels give the reference results")


if __name__ == "__main__":
    main()
