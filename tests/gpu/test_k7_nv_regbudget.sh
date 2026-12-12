#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# K7 Phase 1 regression test: NVIDIA SASS register budgets, per-word interference verifier,
# poison init under default high-VA + poison simulation, genuine >240-live-var spill stress,
# vote8 divergence/subgroup test, and static WAR/WAW scoreboard hazard audit.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# 1. Verify every tests/gpu/*.fsc compiles cleanly with --debug-gpu=verify and no 253/255 spills
# 2. Check SAXPY & SGEMM register budgets and static WAR/WAW scoreboard hazards on decoded SASS
python3 -I - "$ROOT" "$FICSHC" "$WORK" << 'PY'
import glob, os, struct, subprocess, sys
root, ficshc, work = sys.argv[1:4]
sys.path.insert(0, os.path.join(root, "tools"))
import sim_nv_cubin as N
import verify_nv_cubin as V
import run_gpu_isa_sim as R

def read_cubin_regs(path):
    with open(path, "rb") as f:
        data = f.read()
    e_shoff, = struct.unpack_from("<Q", data, 40)
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 58)
    str_off, str_sz = struct.unpack_from("<QQ", data, e_shoff + e_shstrndx * e_shentsize + 24)
    strtab = data[str_off:str_off + str_sz]
    out = {}
    counts = {}
    symbol = {}
    for i in range(e_shnum):
        sh_name, _, _, _, off, size, _, sh_info = struct.unpack_from("<IIQQQQII", data, e_shoff + i * e_shentsize)
        name = strtab[sh_name:strtab.find(b"\x00", sh_name)].decode("ascii", "replace")
        if name.startswith(".text."):
            symbol[name[6:]] = sh_info & 0xffffff
            out[name[6:]] = sh_info >> 24
        elif name == ".nv.info":
            errors = []
            for attr, _, val in V.parse_nvinfo(data[off:off+size], errors, name):
                if attr == V.EIATTR_REGCOUNT:
                    counts[val[0]] = val[1]
            assert not errors, errors
    sm = data[49] if data[7] == 0x41 else data[48]
    for name, sym in symbol.items():
        assert 1 <= counts[sym] <= 255 and out[name] == (counts[sym] if sm < 90 else 0)
        out[name] = counts[sym]
    return out

def check_cubin_war_waw(path):
    with open(path, "rb") as f:
        data = f.read()
    sm, ks = N.parse_cubin(path)
    e_shoff, = struct.unpack_from("<Q", data, 40)
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 58)
    str_off, str_sz = struct.unpack_from("<QQ", data, e_shoff + e_shstrndx * e_shentsize + 24)
    strtab = data[str_off:str_off + str_sz]
    sec_bytes = {}
    for i in range(e_shnum):
        sh_name, _, _, _, sh_off, sh_sz = struct.unpack_from("<IIQQQQ", data, e_shoff + i * e_shentsize)
        name = strtab[sh_name:strtab.find(b"\x00", sh_name)].decode("ascii", "replace")
        sec_bytes[name] = data[sh_off:sh_off + sh_sz]
    def bits(x, lo, n): return (x >> lo) & ((1 << n) - 1)
    var_ops = {"LDC", "S2R", "MUFU", "LDG", "STG", "LDS", "STS", "LDL", "STL",
               "ATOMG", "ATOMG.CAS", "ATOMS", "ATOMS.CAS", "ATOM.CAS", "VOTE", "SHFL",
               "DADD", "DMUL", "DFMA", "DSETP", "F2F", "F2I", "I2F", "HMMA"}
    rd_ops = {"LDG", "LDS", "LDL", "STG", "STS", "STL", "ATOMG", "ATOMG.CAS", "ATOMS", "ATOMS.CAS", "ATOM.CAS"}
    drain_ops = {"BAR", "MEMBAR", "BSSY", "BSYNC", "SSY", "SYNC", "WARPSYNC", "BRA", "EXIT", "TRAP"}
    for kname, km in ks.items():
        code = sec_bytes[f".text.{kname}"]
        insts = km["insts"]
        active = 0
        gpr_w = [-1] * 256
        gpr_r = [-1] * 256
        for idx, ins in enumerate(insts):
            if sm < 70:
                b_off = (idx // 3) * 32
                slot = idx % 3
                sched, = struct.unpack_from("<Q", code, b_off)
                slot_sched = (sched >> (slot * 21)) & 0x1FFFFF
                wr_b = bits(slot_sched, 5, 3)
                rd_b = bits(slot_sched, 8, 3)
                wt = bits(slot_sched, 11, 6)
            else:
                w = ins["word"]
                wr_b = bits(w, 110, 3)
                rd_b = bits(w, 113, 3)
                wt = bits(w, 116, 6)
            active &= ~wt
            if wt:
                for rr in range(256):
                    if gpr_w[rr] >= 0 and (wt & (1 << gpr_w[rr])):
                        gpr_w[rr] = -1
                    if gpr_r[rr] >= 0 and (wt & (1 << gpr_r[rr])):
                        gpr_r[rr] = -1
            mnem = ins["mnem"]
            if mnem in drain_ops:
                active = 0
                gpr_w = [-1] * 256
                gpr_r = [-1] * 256
                continue
            dst = ins["dst"]
            has_dst = mnem not in {"STG", "STS", "STL", "NOP", "ISETP", "FSETP", "DSETP", "EXIT", "TRAP", "BRA", "BSSY", "BSYNC", "BAR", "MEMBAR", "SSY", "SYNC", "WARPSYNC"}
            dw = 1
            if has_dst and dst < 255:
                if mnem in {"IMAD.WIDE", "DADD", "DMUL", "DFMA"}:
                    dw = 2
                elif mnem in {"LDG", "LDS", "LDL"}:
                    mt = bits(ins["w"], 48, 3) if sm < 70 else bits(ins["word"], 73, 3)
                    dw = 4 if mt == 6 else (2 if mt == 5 else 1)
                elif mnem.startswith("ATOM"):
                    if sm < 70:
                        atype = 2 if bits(ins["w"], 49, 1) else bits(ins["w"], 49, 3)
                    else:
                        atype = bits(ins["word"], 73, 4 if sm >= 90 else 3)
                    dw = 2 if atype == 2 else 1
                for j in range(dw):
                    r = dst + j
                    if r < 255:
                        assert gpr_w[r] < 0 or (active & (1 << gpr_w[r])) == 0, f"{kname} pc=0x{ins['pc']:x} WAW on R{r} (sb={gpr_w[r]})"
                        assert gpr_r[r] < 0 or (active & (1 << gpr_r[r])) == 0, f"{kname} pc=0x{ins['pc']:x} WAR on R{r} (sb={gpr_r[r]})"
            if mnem in var_ops and wr_b < 6:
                if (active & (1 << wr_b)) != 0:
                    raise AssertionError(f"{kname} pc=0x{ins['pc']:x} reused active wr_bar={wr_b}")
                active |= (1 << wr_b)
                if has_dst and dst < 255:
                    for j in range(dw):
                        if dst + j < 255:
                            gpr_w[dst + j] = wr_b
            if mnem in rd_ops and rd_b < 6:
                if (active & (1 << rd_b)) != 0:
                    raise AssertionError(f"{kname} pc=0x{ins['pc']:x} reused active rd_bar={rd_b}")
                active |= (1 << rd_b)
                src_ranges = []
                if mnem in {"LDG", "LDS", "LDL"}:
                    aw = 2 if mnem == "LDG" else 1
                    src_ranges.append((ins["s0"], aw))
                elif mnem in {"STG", "STS", "STL"}:
                    mt = bits(ins["w"], 48, 3) if sm < 70 else bits(ins["word"], 73, 3)
                    vw = 4 if mt == 6 else (2 if mt == 5 else 1)
                    aw = 2 if mnem == "STG" else 1
                    src_ranges.append((ins["s0"], aw))
                    src_ranges.append((ins["dst"] if sm < 70 else ins["s1"], vw))
                else:
                    aw = 2 if "G" in mnem else 1
                    src_ranges.append((ins["s0"], aw))
                    if sm < 70 and mnem == "ATOM.CAS":
                        is_g = True
                        nb_w = 2 if bits(ins["w"], 49, 1) else 1
                        src_ranges.append((ins["s1"], 2 * nb_w))
                    elif sm >= 70 and mnem.endswith(".CAS"):
                        nb_w = 2 if bits(ins["word"], 73, 4 if sm >= 90 else 3) == 2 else 1
                        src_ranges.append((bits(ins["word"], 32, 8), nb_w))
                        src_ranges.append((bits(ins["word"], 64, 8), nb_w))
                    else:
                        src_ranges.append((ins["s1"], 2 if "64" in mnem else 1))
                for sr, sw in src_ranges:
                    if sr < 255:
                        for j in range(sw):
                            if sr + j < 255:
                                gpr_r[sr + j] = rd_b

# Check every tests/gpu/*.fsc with --debug-gpu=verify
files = sorted(glob.glob(os.path.join(root, "tests/gpu/*.fsc")))
checked = 0
no_nv = 0
for f in files:
    if os.path.basename(f) == "gpu_probe.fsc":
        continue
    d = os.path.join(work, "verify_all", os.path.basename(f)[:-4])
    os.makedirs(d, exist_ok=True)
    cp = subprocess.run([ficshc, "-O2", "--gpu=nvidia:sm_89", "--debug-gpu=verify", "--gpu-emit-only", f"--gpu-emit-dir={d}", f],
                        capture_output=True, text=True)
    errs = [l for l in cp.stderr.splitlines() if l.startswith("ficshc error")]
    if cp.returncode == 1 and errs and all("no requested --gpu target satisfies @kernel(subgroup_size = 64)" in l
                                           for l in errs):
        no_nv += 1   # every kernel requires 64-lane subgroups: NVIDIA (32-lane warps) cannot run them
        continue
    assert cp.returncode == 0, f"--debug-gpu=verify failed on {f}:\n{cp.stderr}"
    for cubin in sorted(glob.glob(os.path.join(d, "*.cubin"))):
        for kname, rc in read_cubin_regs(cubin).items():
            assert rc < 253, f"unexpected high reg count {rc} in {os.path.basename(f)}:{kname}"
    checked += 1
print(f"  ok: {checked} tests/gpu/*.fsc files passed --debug-gpu=verify on sm_89 with regs < 253 "
      f"({no_nv} whose kernels all require 64-lane subgroups correctly refused)")

# Check SAXPY and SGEMM budgets & WAR/WAW scoreboards on sm_61/70/89/90
for sm in ("sm_61", "sm_70", "sm_89", "sm_90"):
    for name in ("p1a4_triple_oracle.fsc", "p1b_sgemm_tiled.fsc", "f3_litmus.fsc", "cases/K12_ssbo_resolvable.fsc"):
        d = os.path.join(work, "budget", sm, name[:-4])
        os.makedirs(d, exist_ok=True)
        cp = subprocess.run([ficshc, "-O2", f"--gpu=nvidia:{sm}", "--debug-gpu=verify", "--gpu-emit-only", f"--gpu-emit-dir={d}",
                             os.path.join(root, "tests/gpu", name)], capture_output=True, text=True)
        assert cp.returncode == 0, f"{name} {sm} failed:\n{cp.stderr}"
        for cubin in sorted(glob.glob(os.path.join(d, "*.cubin"))):
            rm = read_cubin_regs(cubin)
            _sm_num, ks = N.parse_cubin(cubin)
            check_cubin_war_waw(cubin)
            for kname, km in ks.items():
                # H4: the trap records consume idx and len in each failure block. The intervals formerly
                # covered unrelated blocks across diamonds and loops (hs_rlx 50, k_all 56 at -O2).
                if kname in ("hs_rlx", "k_all"):
                    assert rm[kname] <= 40, f"{kname} trap register budget exceeded on {sm}: {rm[kname]}"
                if kname == "hs_rlx":
                    assert km["local_bytes"] == 0, f"{kname} spilled on {sm}"
                if kname.startswith("saxpy"):
                    assert rm[kname] <= 24 and km["local_bytes"] <= 32, f"saxpy budget exceeded on {sm}: regs={rm[kname]} local={km['local_bytes']}"
                if kname == "sgemm_tiled_16x16":
                    assert rm[kname] <= 64 and km["local_bytes"] <= 48, f"sgemm budget exceeded on {sm}: regs={rm[kname]} local={km['local_bytes']}"
print("  ok: SAXPY (<=24 regs, <=32B local), SGEMM (<=64 regs, <=48B local), trap intervals (<=40 regs), and 0 WAR/WAW verified on sm_61..sm_90")

# Genuine >240-live-var spill + vote8 simulation under default high-VA + poison
spill_src = os.path.join(work, "spill_vote8.fsc")
with open(spill_src, "w") as sf:
    sf.write(R.build_spill_fsc().replace("fn main() -> i32 { return 0i32 }", """
@kernel(workgroup = [32, 1, 1])
fn vote8_k(out: []global u32, inp: []const global u32, n: u32) {
    let i = @global_id_x()
    if i >= n { return }
    let v = inp[i]
    var r: u32 = 0u32
    if (v & 1u32) != 0u32 {
        let a = @subgroup_any(v > 10u32)
        if a { r += 1u32 }
    } else {
        let b = @subgroup_all(v > 2u32)
        if b { r += 2u32 }
    }
    let b0 = @subgroup_ballot((v & 1u32) != 0u32) as u32
    let b1 = @subgroup_ballot((v & 2u32) != 0u32) as u32
    let b2 = @subgroup_ballot((v & 4u32) != 0u32) as u32
    let b3 = @subgroup_ballot((v & 8u32) != 0u32) as u32
    let b4 = @subgroup_ballot((v & 16u32) != 0u32) as u32
    let b5 = @subgroup_ballot((v & 32u32) != 0u32) as u32
    let b6 = @subgroup_ballot(v > 5u32) as u32
    let b7 = @subgroup_ballot(v == i) as u32
    out[i] = r ^ ((b0 + b1 + b2 + b3) ^ (b4 + b5 + b6 + b7))
}
fn main() -> i32 { return 0i32 }
"""))

for sm in ("sm_70", "sm_89", "sm_90"):
    d = os.path.join(work, "sim", sm)
    cubin = R.compile_gpu(ficshc, f"nvidia:{sm}", spill_src, d)
    check_cubin_war_waw(cubin)
    R.test_spill_stress(ficshc, "nvidia", sm, spill_src, d)
    mem = R.make_mem("nvidia")
    n = 32
    inp = [i * 3 for i in range(n)]
    p_out = mem.alloc(n * 4, tag="out")
    p_in = mem.alloc(n * 4, struct.pack(f"<{n}I", *inp), tag="in")
    p_trap = mem.alloc(64, tag="trap")
    args = R.pack_slice(p_out, n) + R.pack_slice(p_in, n) + struct.pack("<I", n)
    R.run_bin("nvidia", cubin, "vote8_k", (1, 1, 1), (32, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
    got = struct.unpack(f"<{n}I", mem.read_bytes(p_out, n * 4))
    assert any(x != 0 for x in got)
print("  ok: >240-live spill_k + vote8 simulated cleanly under default high-VA + poison on sm_70/89/90")
PY

gpu_summary
