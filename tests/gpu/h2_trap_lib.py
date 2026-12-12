# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""H2 (K11): the trap record of tests/gpu/h2_trap.fsc, field by field, on SASS, PTX and AMD.

In every kernel exactly one lane fails (an out-of-bounds index, or a loop the watchdog ends), so the record is fixed:

  record   the 64-byte record holds state 2 (published), the kind (1 index out of bounds, 6 watchdog: one numbering on
           every backend), the source line, the global id x/y/z and local linear id of the failing work-item, idx and
           len (the watchdog: both the --gpu-watchdog limit), and zeros elsewhere: the same words on every backend;
  memory   every other lane's output is exact; the failing lane's (and, for the watchdog on AMD, the rest of its
           wave's: AMD ends the whole wave) is untouched;
  barrier  a lane (AMD: a wave) the watchdog ends does not hold back the workgroup barrier: the other lanes finish (the
           simulators run these kernels with exit_releases_barrier, the ISA rule; the bounds cases keep the default,
           under which a lane that exits before a barrier is an error) and a launch never hangs;
  coop     when the watchdog ended a lane of warp 0, @coop_mma's matrix unit path (HMMA, mma.sync: all 32 lanes) is
           skipped, D keeps its value; the per-element path (sm < 75) computes every element but the ended lane's;
  verify   every NVIDIA kernel passes the backend's MIR verifier (--debug-gpu=verify) and tools/verify_nv_cubin.py.

--kinds checks that every GPU_TRAP_KIND_* of compiler/core/config.fsc has its own text in the runtime's
gpu_trap_kind_text (std/gpu.fsc) and that an unknown kind gets a text too.
"""

import glob
import os
import re
import shutil
import struct
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import run_gpu_isa_sim as R  # noqa: E402
import sim_nv_ptx as P  # noqa: E402

SRC = os.path.join(ROOT, "tests", "gpu", "h2_trap.fsc")
SENT = 0xEEEEEEEE
WD = 50    # --gpu-watchdog

NV_TARGETS = ["sm_61", "sm_70", "sm_75", "sm_80", "sm_86", "sm_89", "sm_90", "sm_120"]
PTX_TARGETS = ["sm_70", "sm_89"]
AMD_TARGETS = ["gfx1101", "gfx942"]
WAVE = {"gfx1101": 32, "gfx942": 64}

KIND_OOB = 1
KIND_WATCHDOG = 6


def src_line(kernel, snippet):
    """1-based line of the first line containing `snippet` after `fn <kernel>(` in h2_trap.fsc."""
    lines = open(SRC).read().splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith(f"fn {kernel}("))
    return next(i + 1 for i in range(start, len(lines)) if snippet in lines[i])


def record(kind, line, gid, lid, idx, ln):
    w = [2, kind, 0, line, gid[0], gid[1], gid[2], lid, idx & 0xFFFFFFFF, idx >> 32, ln & 0xFFFFFFFF, ln >> 32]
    return w + [0] * 4


def lid_of(gid, wg):
    t = [gid[d] % wg[d] for d in range(3)]
    return t[0] + t[1] * wg[0] + t[2] * wg[0] * wg[1]


class Case:
    """One launch: grid, workgroup, user arguments, the output buffer and the expected record."""

    def __init__(self, kernel, grid, wg):
        self.kernel, self.grid, self.wg = kernel, grid, wg
        self.args = b""
        self.bufs = []     # (address, expected u32 words, what)
        self.rec = None
        self.ends = False  # a lane ends while others may wait at a barrier (the watchdog)

    def slice_u32(self, mem, init, want=None, what="out"):
        p = mem.alloc(len(init) * 4, struct.pack(f"<{len(init)}I", *init))
        self.args += R.pack_slice(p, len(init))
        if want is not None:
            self.bufs.append((p, want, what))
        return p

    def u32(self, v):
        self.args += b"\0" * (-len(self.args) % 4) + struct.pack("<I", v)


def case_oob(kernel):
    def build(mem, be, tgt):
        c = Case(kernel, (2, 2, 2), (4, 4, 2))
        sel_g = (5, 6, 3)
        sel = sel_g[0] + sel_g[1] * 8 + sel_g[2] * 64
        c.slice_u32(mem, [SENT] * 256, [SENT if i == sel else i for i in range(256)])
        c.u32(sel)
        c.rec = record(KIND_OOB, src_line(kernel, "out[j] = i"), sel_g, lid_of(sel_g, c.wg), sel + 1000, 256)
        return c
    return build


def case_oob_bar(mem, be, tgt):
    c = Case("h2_oob_bar", (2, 1, 1), (64, 1, 1))
    sel = 77
    a = [3 * j + 1 for j in range(128)]
    c.slice_u32(mem, [SENT] * 128, [SENT if i == sel else a[i] + 1 for i in range(128)])
    c.slice_u32(mem, a)
    c.u32(sel)
    c.rec = record(KIND_OOB, src_line("h2_oob_bar", "let v = a[j]"), (sel, 0, 0), sel % 64, sel + 1000, 128)
    return c


def ended(be, tgt, sel):
    """The work-items the watchdog ends: the lane on NVIDIA, its whole wave on AMD."""
    if be == "amd":
        w = WAVE[tgt]
        return set(range(sel - sel % w, sel - sel % w + w))
    return {sel}


def case_wd(mem, be, tgt):
    # sel is lane 0 of its wave, the lane AMD writes the record from (EXEC = lane 0), so the record is the same
    c = Case("h2_wd", (2, 1, 1), (64, 1, 1))
    sel = 64
    gone = ended(be, tgt, sel)
    c.slice_u32(mem, [SENT] * 128, [SENT if i in gone else i + 1 for i in range(128)])
    c.u32(sel)
    c.rec = record(KIND_WATCHDOG, 0, (sel, 0, 0), sel % 64, WD, WD)
    return c


def case_wd_bar(mem, be, tgt):
    c = Case("h2_wd_bar", (2, 1, 1), (64, 1, 1))
    c.ends = True
    sel = 64
    gone = ended(be, tgt, sel)
    c.slice_u32(mem, [SENT] * 128, [SENT if i in gone else i + 1 for i in range(128)])
    c.u32(sel)
    c.rec = record(KIND_WATCHDOG, 0, (sel, 0, 0), sel % 64, WD, WD)
    return c


def f32u(v):
    return struct.unpack("<I", struct.pack("<f", v))[0]


def case_wd_coop(mem, be, tgt, kernel="h2_wd_coop"):
    # one workgroup; A = 1.0, B = 0.5 (f16), C = 0.25 * (r + c), D = -1.0: a full op gives D = C + 8
    c = Case(kernel, (1, 1, 1), (64, 1, 1))
    c.ends = True
    sel = 0
    gone = ended(be, tgt, sel)
    cv = [0.25 * ((e >> 4) + (e & 15)) for e in range(256)]
    for h in (0x3C00, 0x3800):                             # A: 256 f16 1.0, B: 256 f16 0.5
        c.args += R.pack_slice(mem.alloc(512, struct.pack("<256H", *[h] * 256)), 256)
    c.slice_u32(mem, [f32u(v) for v in cv])
    sm = int(tgt.split("_")[1]) if tgt.startswith("sm_") else 0
    if be == "amd" or sm >= 75:
        dwant = [f32u(-1.0)] * 256      # warp 0 (AMD: wave 0) lost lane 0: nobody runs the matrix op
    else:
        dwant = [f32u(-1.0) if e % 64 == sel else f32u(cv[e] + 8.0) for e in range(256)]   # lane l: l, l + 64, ...
    c.slice_u32(mem, [f32u(-1.0)] * 256, dwant, "d")
    c.slice_u32(mem, [SENT] * 64, [SENT if i in gone else i + 1 for i in range(64)])
    c.u32(sel)
    c.rec = record(KIND_WATCHDOG, 0, (sel, 0, 0), sel, WD, WD)
    return c


CASES = [
    ("h2_oob", case_oob("h2_oob")),
    ("h2_oob_dyn", case_oob("h2_oob_dyn")),
    ("h2_oob_bar", case_oob_bar),
    ("h2_wd", case_wd),
    ("h2_wd_bar", case_wd_bar),
    ("h2_wd_coop", case_wd_coop),
    ("h2_wd_coop_sc", lambda mem, be, tgt: case_wd_coop(mem, be, tgt, "h2_wd_coop_sc")),
]


def ptx_params(text, kname, user, trap_addr, grid, wg):
    """The PTX parameter buffer: the user arguments at their natural alignment, the trap pointer, the implicit block."""
    k = P.parse_ptx(text)[kname]
    buf = bytearray(k.param_size)
    uoff = 0
    for name, off, sz in k.params:
        if name.startswith("__fp"):
            al = 8 if sz >= 8 else sz
            uoff = (uoff + al - 1) & ~(al - 1)
            buf[off:off + sz] = user[uoff:uoff + sz]
            uoff += sz
        elif name == "__ficsh_trap":
            struct.pack_into("<Q", buf, off, trap_addr)
        elif name == "__ficsh_impl":
            struct.pack_into("<6I", buf, off, *wg, *grid)
    return bytes(buf)


def compile_one(ficshc, backend, tgt, opt, out_dir, inc, src):
    os.makedirs(out_dir, exist_ok=True)
    cmd = [ficshc, opt, "-I", inc, f"--gpu={backend}:{tgt}", f"--gpu-watchdog={WD}"]
    if backend != "amd":
        cmd.append("--debug-gpu=verify")
    cmd += ["--gpu-emit-only", f"--gpu-emit-dir={out_dir}", src]
    cp = subprocess.run(cmd, capture_output=True, text=True, cwd=out_dir)
    if cp.returncode != 0:
        raise RuntimeError(f"compile failed ({backend}:{tgt} {opt}): rc={cp.returncode}\n{cp.stderr[-1500:]}")
    if backend == "nvidia":
        ok = len(re.findall(r"^\[gpu-verify\] fn h2_\w+ nvidia:\S+: MIR ok", cp.stderr, re.M))
        if ok != len(CASES):
            raise RuntimeError(f"{backend}:{tgt} {opt}: {ok} of {len(CASES)} kernels report 'MIR ok' under --debug-gpu=verify")
    ext = {"nvidia": "cubin", "nvidia-ptx": "ptx", "amd": "hsaco"}[backend]
    objs = sorted(glob.glob(os.path.join(out_dir, f"*.{ext}")))
    if len(objs) != 1:
        raise RuntimeError(f"{backend}:{tgt} {opt}: expected one .{ext}, found {objs}")
    if backend != "amd":
        vcmd = [sys.executable, "-I", os.path.join(ROOT, "tools", "verify_nv_cubin.py"), objs[0], "--require-watchdog"]
        vcmd += ["--ptx"] if backend == "nvidia-ptx" else ["--expect-sm", tgt.split("_")[1]]
        vp = subprocess.run(vcmd, capture_output=True, text=True)
        if vp.returncode != 0:
            raise RuntimeError(f"{backend}:{tgt} {opt}: verify_nv_cubin.py failed:\n{(vp.stdout + vp.stderr)[-1200:]}")
    return objs[0]


def run_case(backend, obj, tgt, build):
    mem = R.make_mem("amd" if backend == "amd" else "nvidia")
    pt = mem.alloc(64, tag="trap")
    c = build(mem, backend, tgt)
    try:
        if backend == "nvidia-ptx":
            text = open(obj).read()
            # a loop that never ends fails in seconds: the longest exact run takes under 80,000 steps in all (PTX)
            # and under 5,000 per warp or wave (SASS, AMD); with the simulators' own limits a never-ending loop takes
            # minutes
            P.run_kernel(text, c.kernel, c.grid, c.wg, mem, ptx_params(text, c.kernel, c.args, pt, c.grid, c.wg),
                         max_steps=2_000_000)
        else:
            R.run_bin(backend, obj, c.kernel, c.grid, c.wg, mem, c.args, trap_addr=pt, has_traps=True,
                      exit_releases_barrier=c.ends, max_steps=20_000)
    except Exception as e:  # a hang (step limit), a fault or a deadlock in the simulator
        return [f"{type(e).__name__}: {str(e)[:300]}"]
    probs = []
    got = list(struct.unpack("<16I", mem.read_bytes(pt, 64)))
    if got != c.rec:
        names = ["state", "kind", "[8]", "line", "gid.x", "gid.y", "gid.z", "lid", "idx.lo", "idx.hi", "len.lo", "len.hi"]
        diff = [f"{names[i] if i < len(names) else f'[{4 * i}]'} {got[i]} (want {c.rec[i]})" for i in range(16) if got[i] != c.rec[i]]
        probs.append("trap record: " + ", ".join(diff))
    for p, want, what in c.bufs:
        g = list(struct.unpack(f"<{len(want)}I", mem.read_bytes(p, len(want) * 4)))
        bad = [i for i in range(len(want)) if g[i] != want[i]]
        if bad:
            i = bad[0]
            probs.append(f"{what}: {len(bad)} wrong word(s), e.g. [{i}] = {g[i]:#x}, expected {want[i]:#x}")
    return probs


def check_target(ficshc, backend, tgt, opt, work, inc, src):
    obj = compile_one(ficshc, backend, tgt, opt, os.path.join(work, f"{backend}_{tgt}{opt}"), inc, src)
    probs = []
    for kn, build in CASES:
        for p in run_case(backend, obj, tgt, build):
            probs.append(f"{backend}:{tgt} {opt} {kn}: {p}")
    return probs


def jobs():
    out = [("nvidia", t, o) for t in NV_TARGETS for o in ("-O0", "-O2")]
    out += [("nvidia-ptx", t, o) for t in PTX_TARGETS for o in ("-O0", "-O2")]
    out += [("amd", t, "-O2") for t in AMD_TARGETS]
    return out


def _one(a):
    ficshc, be, tgt, opt, work, inc, src = a
    try:
        return check_target(ficshc, be, tgt, opt, work, inc, src)
    except Exception as e:
        return [f"{be}:{tgt} {opt}: {type(e).__name__}: {str(e)[:600]}"]


def check_kinds(root):
    """Every GPU_TRAP_KIND_* has its own runtime text; an unknown kind gets one too."""
    cfg = open(os.path.join(root, "compiler", "core", "config.fsc")).read()
    kinds = {n: int(v) for n, v in re.findall(r"^const GPU_TRAP_KIND_(\w+)\s*=\s*(\d+)", cfg, re.M)}
    rt = open(os.path.join(root, "std", "gpu.fsc")).read()
    m = re.search(r"fn gpu_trap_kind_text\(kind: u64\) -> \*const u8 \{(.*?)\n\}", rt, re.S)
    if not m:
        return ["std/gpu.fsc: gpu_trap_kind_text not found"]
    texts = {int(k): t for k, t in re.findall(r'if kind == (\d+)u64 \{ return "([^"]*)" \}', m.group(1))}
    fb = re.findall(r'^\s*return "([^"]*)"\s*$', m.group(1), re.M)
    probs = []
    if len(kinds) < 8 or len(set(kinds.values())) != len(kinds):
        probs.append(f"config.fsc: expected 8 distinct GPU_TRAP_KIND_* constants, found {kinds}")
    for n, v in sorted(kinds.items(), key=lambda x: x[1]):
        if not texts.get(v, "").strip():
            probs.append(f"gpu_trap_kind_text has no text for GPU_TRAP_KIND_{n} = {v}")
    if kinds.get("WATCHDOG") != KIND_WATCHDOG or kinds.get("OOB") != KIND_OOB:
        probs.append(f"config.fsc: OOB must be {KIND_OOB} and WATCHDOG {KIND_WATCHDOG}: {kinds}")
    if not fb or not fb[-1].strip() or fb[-1] in texts.values():
        probs.append(f"gpu_trap_kind_text: an unknown kind needs its own text, got {fb}")
    if len(set(texts.values())) != len(texts):
        probs.append("gpu_trap_kind_text: two kinds share a text")
    return probs


def main():
    import argparse
    import concurrent.futures
    ap = argparse.ArgumentParser()
    ap.add_argument("ficshc", nargs="?")
    ap.add_argument("work", nargs="?")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--include", default=ROOT, help="the -I root holding std/ (a compiler from another tree: that tree)")
    ap.add_argument("--kinds", action="store_true", help="check the kind table of the --include tree and exit")
    a = ap.parse_args()
    inc = os.path.abspath(a.include)
    if a.kinds:
        probs = check_kinds(inc)
        for p in probs:
            print("FAIL: " + p, file=sys.stderr)
        if probs:
            return 1
        print("  ok: every GPU_TRAP_KIND_* (core/config.fsc) has its own text in gpu_trap_kind_text, and an unknown kind one too")
        return 0
    if os.sep in a.ficshc:
        a.ficshc = os.path.abspath(a.ficshc)   # compiles run in their output directory
    src = SRC
    if not os.path.samefile(inc, ROOT):
        # std is found next to the source and in the working directory first: compile a copy outside this tree
        os.makedirs(a.work, exist_ok=True)
        src = os.path.join(os.path.abspath(a.work), os.path.basename(SRC))
        shutil.copyfile(SRC, src)
    todo = [(a.ficshc, be, t, o, a.work, inc, src) for be, t, o in jobs()]
    probs = []
    with concurrent.futures.ProcessPoolExecutor(max_workers=max(1, a.jobs)) as ex:
        for p in ex.map(_one, todo):
            probs += p
    for p in probs:
        print("FAIL: " + p, file=sys.stderr)
    nk = len(CASES) * len(jobs())
    if probs:
        print(f"FAIL: {len(probs)} problem(s) in {nk} kernel runs", file=sys.stderr)
        return 1
    print(f"  ok: {nk} kernel runs exact (SASS {len(NV_TARGETS)} targets and PTX {len(PTX_TARGETS)} at -O0/-O2, AMD "
          f"{len(AMD_TARGETS)} at -O2): the same trap record on every backend (state 2, kind, line, global and local id, "
          f"idx, len), outputs exact, NVIDIA MIR verifier and verify_nv_cubin.py clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
