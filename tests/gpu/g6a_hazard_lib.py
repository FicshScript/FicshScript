# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""G6a: checks for tests/gpu/test_g6a_amd_hazards.sh (the port of LLVM 23.1.5's GCNHazardRecognizer and
AMDGPUWaitSGPRHazards in compiler/amdgpu/amd_hazard.fsc, and check 9 of tools/verify_amd_hsaco.py).

  mutate <tools> <expect> <hsaco>...
      Every instruction a hazard rule can insert (s_nop, s_waitcnt_depctr / s_wait_alu, s_waitcnt_vscnt null, 0,
      s_mov_b32 null, 0, v_nop) is taken out of the decoded code object in turn (an s_nop N > 0 is shortened by one
      wait state instead); check 9 must then report a hazard. Every (target, rule) in <expect> (target:rule,...) must
      be reported for at least one such instruction, so each rule the kernels expose is covered. Then no over-padding:
      each instruction only the port inserts (an s_nop of 2+ wait states on gfx9, s_waitcnt_depctr 0xffe3 and s_mov_b32
      null, 0 on gfx1010-gfx1013, s_waitcnt_depctr 0x0f9f on gfx1100-gfx1103) is needed where the pass put it: as the
      pass saw the code when it decided (the ones it inserts later in layout order taken out too), shortening or
      removing it leaves a hazard at the instruction it guards.
  patch <tools> <hsaco> <listing> <rule> <regex> [<previous-regex>]
      Patches the first instruction the listing shows matching <regex> (after one matching <previous-regex>) into
      s_nop 0 (an s_nop N > 0 into s_nop N-1) in the code object (<hsaco>.bad); verify_amd_hsaco.py must reject it
      with [<rule>].
  llc-diff <tools> <work>
      For every ported rule a minimal MIR kernel, compiled by llc 23.1.5 with (-start-before=post-RA-hazard-rec) and
      without (-start-after=amdgpu-wait-sgpr-hazards) the hazard passes: check 9 must pass the first and report that
      rule on the second, on every generation the rule applies to.
"""

import difflib
import os
import re
import struct
import subprocess
import sys


def load_v(tools):
    sys.path.insert(0, tools)
    import verify_amd_hsaco as V
    return V


def decode(V, hsaco):
    data = open(hsaco, "rb").read()
    abis, e_flags = V.parse_elf_kernel_abis(data)
    mcpu = V.MACH_TO_CPU[e_flags & 0xFF]
    xnack = (e_flags & 0x300) in (0x100, 0x300)
    out = []
    for fn, insts in V.disassemble(hsaco, mcpu, abis).items():
        insts = [i for i in insts if i["mnem"] != "s_code_end"]
        bbs = V.build_cfg(insts)
        reach = {0}
        work = [0]
        while work:
            b = work.pop()
            for s in bbs[b]["succs"]:
                if s not in reach:
                    reach.add(s)
                    work.append(s)
        wave64 = V.kernel_wave64(mcpu, abis.get(fn))
        out.append((fn, insts, bbs, reach, mcpu, xnack, wave64))
    return out


def is_fix(ins):
    mn, ops = ins["mnem"], ins["ops"].strip()
    if mn in ("s_nop", "s_waitcnt_depctr", "s_wait_alu", "v_nop"):
        return True
    if mn == "s_waitcnt_vscnt":
        return ops.startswith("null") and (ins["words"][0] & 0xFFFF) == 0
    return mn == "s_mov_b32" and ops.startswith("null")


def port_only(ins, mcpu):
    """Instructions only the hazard port inserts (the wait-count pass's own s_nop 0 / depctr use other forms)."""
    mn, imm = ins["mnem"], ins["words"][0] & 0xFFFF
    if mcpu.startswith("gfx9"):
        return mn == "s_nop" and imm >= 1
    if mcpu in ("gfx1010", "gfx1011", "gfx1012", "gfx1013", "gfx10-1-generic"):
        return (mn == "s_waitcnt_depctr" and imm == 0xFFE3) or (mn == "s_mov_b32" and ins["ops"].strip().startswith("null"))
    if mcpu in ("gfx1100", "gfx1101", "gfx1102", "gfx1103", "gfx11-generic"):
        return mn == "s_waitcnt_depctr" and imm == 0x0F9F
    return False


def weaken(V, ins):
    """The instruction one wait state shorter (an s_nop N > 0), or None (taken out)."""
    if ins["mnem"] == "s_nop":
        n = int(V.split_operands(ins["ops"])[0], 0)
        if n > 0:
            return dict(ins, ops=str(n - 1))
    return None


def without(insts, bbs, target, repl, drop=()):
    keep = lambda x: id(x) not in drop and (x is not target or repl is not None)
    sub = lambda x: repl if x is target else x
    return [sub(x) for x in insts if keep(x)], [dict(bb, insts=[sub(x) for x in bb["insts"] if keep(x)]) for bb in bbs]


def cmd_mutate(tools, expect, paths):
    V = load_v(tools)
    want = {tuple(e.split(":")) for e in expect.split(",") if e}
    found, tried, over, nport = set(), 0, [], 0
    for path in paths:
        for fn, insts, bbs, reach, mcpu, xnack, wave64 in decode(V, path):
            base = V.check_gcn_hazards(fn, insts, bbs, reach, mcpu, xnack, wave64)
            if base:
                sys.exit(f"FAIL: {path}:{fn}: check 9 reports {base[0][1]}")
            cands = [k for k, x in enumerate(insts) if is_fix(x)]
            for k in cands:
                x = insts[k]
                if any(t == mcpu and (t, r) not in found for t, r in want):
                    mi, mb = without(insts, bbs, x, weaken(V, x))
                    tried += 1
                    for rule, _ in V.check_gcn_hazards(fn, mi, mb, reach, mcpu, xnack, wave64):
                        found.add((mcpu, rule))
                if not port_only(x, mcpu):
                    continue
                nport += 1
                # as the pass saw it: the port's own instructions later in layout do not exist yet
                nxt = k + 1
                while nxt < len(insts) and is_fix(insts[nxt]):
                    nxt += 1
                if nxt >= len(insts):
                    continue
                guard = insts[nxt]
                later = {id(insts[j]) for j in range(nxt + 1, len(insts)) if port_only(insts[j], mcpu)}
                mi, mb = without(insts, bbs, x, weaken(V, x), later)
                tag = f"@ 0x{guard['addr']:x}:"
                if not any(tag in m for _, m in V.check_gcn_hazards(fn, mi, mb, reach, mcpu, xnack, wave64)):
                    over.append(f"{os.path.basename(path)}:{fn} @ 0x{x['addr']:x}: '{x['mnem']} {x['ops'].strip()}' "
                                f"before '{guard['mnem']} {guard['ops'].strip()}' is not needed")
    missing = sorted(want - found)
    if missing:
        sys.exit("FAIL: no hazard instruction whose removal check 9 reports as " +
                 ", ".join(f"{r} on {t}" for t, r in missing) + " (the kernels lost their cases)")
    if over:
        sys.exit("FAIL: over-padding:\n  " + "\n  ".join(over[:10]))
    rules = sorted({r for _, r in want})
    print(f"  ok: {tried} hazard instructions taken out or shortened one at a time: check 9 reports {', '.join(rules)} "
          f"on the targets each applies to; none of the port's own {nport} is more than its hazard needs")


def text_file_offset(blob):
    """(sh_addr, sh_offset) of .text"""
    shoff = struct.unpack_from("<Q", blob, 0x28)[0]
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", blob, 0x3A)
    hs = [struct.unpack_from("<IIQQQQ", blob, shoff + i * shentsize) for i in range(shnum)]
    so = hs[shstrndx][4]
    for h in hs:
        if blob[so + h[0]: blob.index(b"\0", so + h[0])] == b".text":
            return h[3], h[4]
    sys.exit("FAIL: no .text section")


def cmd_patch(tools, hsaco, listing, rule, rx, prev_rx=None):
    V = load_v(tools)
    enc = re.compile(r"^\s+(\S+)\s*(.*?)//\s*([0-9A-Fa-f]+):((?:\s+[0-9A-Fa-f]{8})+)\s*$")
    lines = [m.groups() for m in map(enc.match, open(listing, errors="replace")) if m]
    text = [f"{mn} {ops.strip()}".strip() for mn, ops, _, _ in lines]
    blob = open(hsaco, "rb").read()
    kern = os.path.basename(listing).split(".amd-")[0]
    funcs = {fn: insts for fn, insts, *_ in decode(V, hsaco)}
    sec_addr, sec_off = text_file_offset(blob)
    for li in range(1, len(lines)):
        w = [int(x, 16) for x in lines[li][3].split()]
        if not re.fullmatch(rx, text[li]) or len(w) != 1 or (prev_rx and not re.fullmatch(prev_rx, text[li - 1])):
            continue
        at = funcs[kern][0]["addr"] - sec_addr + sec_off + int(lines[li][2], 16)
        if blob[at:at + 4] != w[0].to_bytes(4, "little"):
            sys.exit(f"FAIL: {listing}: '{text[li]}' is not at offset 0x{at:x} of {hsaco}")
        short = text[li].startswith("s_nop") and (w[0] & 0xFFFF) > 0
        bad = blob[:at] + ((w[0] - 1) if short else 0xBF800000).to_bytes(4, "little") + blob[at + 4:]
        open(hsaco + ".bad", "wb").write(bad)
        p = subprocess.run([sys.executable, "-I", os.path.join(tools, "verify_amd_hsaco.py"), hsaco + ".bad"],
                           capture_output=True, text=True)
        out = p.stdout + p.stderr
        if p.returncode == 0 or f"[{rule}]" not in out:
            sys.exit(f"FAIL: verify_amd_hsaco did not reject {os.path.basename(listing)}'s '{text[li]}' "
                     f"{'shortened' if short else 'patched out'} as [{rule}] (rc={p.returncode}): {out.strip()[-400:]}")
        print(f"  ok: verify_amd_hsaco rejects the code object with {os.path.basename(listing)}'s '{text[li]}' "
              f"{'one wait state shorter' if short else 'patched out'}: [{rule}]")
        return
    sys.exit(f"FAIL: {listing}: no instruction matching {rx!r} to patch")


# ---- llc 23.1.5 differential ---------------------------------------------------------------------------------------

G9 = ["gfx908", "gfx90a", "gfx942", "gfx950"]
MAI = ["gfx90a", "gfx942", "gfx950"]
G940 = ["gfx942", "gfx950"]
MF = "V_MFMA_F32_16X16X16F16_vgprcd_e64"
D0 = "$vgpr0_vgpr1_vgpr2_vgpr3"
EX = ", implicit $exec"


def mfma(d, a, b, c):
    return f"{d} = {MF} {a}, {b}, {c}, 0, 0, 0, implicit $mode{EX}"


def dot(d, a):
    return f"{d} = V_DOT4_I32_I8 8, {a}, 8, $vgpr2, 8, $vgpr3, 0, 0, 0{EX}"


MF0 = mfma(D0, "$vgpr4_vgpr5", "$vgpr6_vgpr7", "$vgpr8_vgpr9_vgpr10_vgpr11")
WM = "$vgpr16_vgpr17_vgpr18_vgpr19_vgpr20_vgpr21_vgpr22_vgpr23"
VCMP4 = f"$sgpr4_sgpr5 = V_CMP_EQ_U32_e64 $vgpr0, $vgpr1{EX}"
CND4 = f"$vgpr2 = V_CNDMASK_B32_e64 0, $vgpr0, 0, $vgpr1, $sgpr4_sgpr5{EX}"
W64 = "+wavefrontsize64"

# (name, rule, targets, -mattr, MIR body; "#bb." starts a block)
CASES = [
    ("smem_clause", "soft-clause", G9 + ["gfx1010"], "",
     ["$sgpr2 = S_LOAD_DWORD_IMM $sgpr0_sgpr1, 0, 0", "$sgpr0 = S_LOAD_DWORD_IMM $sgpr0_sgpr1, 4, 0"]),
    ("vmem_clause_store", "soft-clause", G9, "",
     [f"$vgpr0 = GLOBAL_LOAD_DWORD $vgpr2_vgpr3, 0, 0{EX}", f"GLOBAL_STORE_DWORD $vgpr4_vgpr5, $vgpr6, 0, 0{EX}"]),
    ("vmem_clause_dep", "soft-clause", G9, "",
     [f"$vgpr0 = GLOBAL_LOAD_DWORD $vgpr2_vgpr3, 0, 0{EX}", f"$vgpr2 = GLOBAL_LOAD_DWORD $vgpr4_vgpr5, 0, 0{EX}"]),
    ("vmem_sgpr", "vmem-sgpr", G9, "",
     [f"$sgpr4 = V_READFIRSTLANE_B32 $vgpr0{EX}", f"$sgpr5 = V_READFIRSTLANE_B32 $vgpr1{EX}",
      f"$vgpr2 = GLOBAL_LOAD_DWORD_SADDR $sgpr4_sgpr5, $vgpr3, 0, 0{EX}"]),
    ("div_fmas", "div-fmas", G9, "",
     [f"$vgpr0, $vcc = V_DIV_SCALE_F32_e64 0, $vgpr1, 0, $vgpr2, 0, $vgpr1, 0, 0{EX}, implicit $mode",
      f"$vgpr4 = V_DIV_FMAS_F32_e64 0, $vgpr5, 0, $vgpr6, 0, $vgpr7, 0, 0, implicit $vcc{EX}, implicit $mode"]),
    ("trans_fwd", "trans-forward", G940, "",
     [f"$vgpr0_vgpr1 = V_RCP_F64_e32 $vgpr2_vgpr3{EX}, implicit $mode", f"$vgpr4 = V_MOV_B32_e32 $vgpr1{EX}"]),
    ("vcc_valu", "valu-sgpr-valu", G940, "",
     [f"$vgpr0, $vcc = V_ADD_CO_U32_e64 $vgpr1, $vgpr2, 0{EX}",
      f"$vgpr3 = V_ADDC_U32_e32 $vgpr4, $vgpr5, implicit-def $vcc, implicit $vcc{EX}"]),
    ("sgpr_valu", "valu-sgpr-valu", G940, "", [VCMP4, CND4]),
    ("readlane", "readlane-vgpr", G940, "",
     [f"$vgpr0 = V_ADD_U32_e32 $vgpr1, $vgpr2{EX}", f"$sgpr4 = V_READFIRSTLANE_B32 $vgpr0{EX}"]),
    ("mfma_valu", "mfma-read", MAI, "", [MF0, f"$vgpr12 = V_MOV_B32_e32 $vgpr1{EX}"]),
    ("mfma_vmem", "mfma-read", MAI, "", [MF0, f"GLOBAL_STORE_DWORD $vgpr12_vgpr13, $vgpr1, 0, 0{EX}"]),
    ("mfma_waw", "mfma-waw", MAI, "", [MF0, f"$vgpr1 = V_MOV_B32_e32 $vgpr12{EX}"]),
    ("mfma_war", "mfma-srcc-war", MAI, "", [MF0, f"$vgpr9 = V_MOV_B32_e32 $vgpr12{EX}"]),
    ("mfma_srcc", "mfma-mfma", MAI, "",
     [MF0, mfma("$vgpr12_vgpr13_vgpr14_vgpr15", "$vgpr4_vgpr5", "$vgpr6_vgpr7", "$vgpr2_vgpr3_vgpr4_vgpr5")]),
    ("mfma_srcab", "mfma-mfma", MAI, "",
     [MF0, mfma("$vgpr12_vgpr13_vgpr14_vgpr15", "$vgpr0_vgpr1", "$vgpr6_vgpr7", "$vgpr8_vgpr9_vgpr10_vgpr11")]),
    ("valu_mfma", "mai-valu-write", MAI, "", [f"$vgpr4 = V_MOV_B32_e32 $vgpr12{EX}", MF0]),
    ("dot_valu", "dot-read", MAI, "", [dot("$vgpr0", "$vgpr1"), f"$vgpr4 = V_MOV_B32_e32 $vgpr0{EX}"]),
    ("dot_dot", "dot-read", MAI, "", [dot("$vgpr0", "$vgpr1"), dot("$vgpr4", "$vgpr0")]),
    ("dot_waw", "dot-waw", MAI, "", [dot("$vgpr0", "$vgpr1"), f"$vgpr0 = V_MOV_B32_e32 $vgpr5{EX}"]),
    ("shift64", "shift64-high-reg", MAI, "", [f"$vgpr0_vgpr1 = V_LSHLREV_B64_e64 $vgpr7, $vgpr2_vgpr3{EX}"]),
    ("vmem_to_scalar", "vmem-to-scalar-write", ["gfx1010"], "",
     [f"$vgpr0 = GLOBAL_LOAD_DWORD_SADDR $sgpr0_sgpr1, $vgpr1, 0, 0{EX}", "$sgpr0 = S_MOV_B32 0"]),
    ("vmem_to_exec", "vmem-to-scalar-write", ["gfx1010"], "",
     [f"$vgpr0 = GLOBAL_LOAD_DWORD $vgpr2_vgpr3, 0, 0{EX}", "$exec_lo = S_MOV_B32 $sgpr4"]),
    ("smem_to_vector", "smem-to-vector-write", ["gfx1010"], "",
     ["$sgpr2 = S_LOAD_DWORD_IMM $sgpr0_sgpr1, 0, 0", f"$sgpr0 = V_READFIRSTLANE_B32 $vgpr0{EX}"]),
    ("smem_to_vcmp", "smem-to-vector-write", ["gfx1010"], "",
     ["$sgpr2 = S_LOAD_DWORD_IMM $sgpr0_sgpr1, 0, 0", f"$sgpr1 = V_CMP_EQ_U32_e64 $vgpr0, $vgpr1{EX}"]),
    ("lds_branch_vmem", "lds-branch-vmem-war", ["gfx1010"], "",
     [f"$vgpr0 = DS_READ_B32_gfx9 $vgpr1, 0, 0{EX}", "S_BRANCH %bb.1", "#bb.1",
      f"$vgpr2 = GLOBAL_LOAD_DWORD $vgpr2_vgpr3, 0, 0{EX}"]),
    ("trans_use", "valu-trans-use", ["gfx1100", "gfx11-generic"], "",
     [f"$vgpr0 = V_RCP_F32_e32 $vgpr1{EX}, implicit $mode", f"$vgpr2 = V_ADD_F32_e32 $vgpr0, $vgpr3{EX}, implicit $mode"]),
    ("trans_use64", "valu-trans-use", ["gfx1100"], "",
     [f"$vgpr0_vgpr1 = V_RSQ_F64_e32 $vgpr2_vgpr3{EX}, implicit $mode"] + [f"$vgpr10 = V_MOV_B32_e32 $vgpr11{EX}"] * 5 +
     [f"$vgpr4 = V_MOV_B32_e32 $vgpr1{EX}"]),
    ("wmma", "wmma-wmma", ["gfx1100", "gfx1150", "gfx1200"], "",
     [f"early-clobber {WM} = WMMA $vgpr0_vgpr1_vgpr2_vgpr3_vgpr4_vgpr5_vgpr6_vgpr7, "
      f"$vgpr8_vgpr9_vgpr10_vgpr11_vgpr12_vgpr13_vgpr14_vgpr15, {WM}",
      f"early-clobber $vgpr24_vgpr25_vgpr26_vgpr27_vgpr28_vgpr29_vgpr30_vgpr31 = WMMA {WM}, "
      f"$vgpr8_vgpr9_vgpr10_vgpr11_vgpr12_vgpr13_vgpr14_vgpr15, $vgpr24_vgpr25_vgpr26_vgpr27_vgpr28_vgpr29_vgpr30_vgpr31"]),
    ("partial_fwd", "valu-partial-forwarding", ["gfx1100"], W64,
     [f"$vgpr0 = V_ADD_U32_e32 $vgpr5, $vgpr6{EX}", "$exec = S_MOV_B64 $sgpr0_sgpr1",
      f"$vgpr1 = V_ADD_U32_e32 $vgpr5, $vgpr6{EX}", f"$vgpr2 = V_ADD_U32_e32 $vgpr0, $vgpr1{EX}"]),
    ("mask_write_salu", "valu-mask-write", ["gfx1100"], W64, [CND4, "$sgpr4 = S_MOV_B32 0"]),
    ("mask_write_valu", "valu-mask-write", ["gfx1100"], W64, [CND4, VCMP4]),
    ("mask_write_vcc", "valu-mask-write", ["gfx1100"], W64,
     [f"$vgpr4 = V_DIV_FMAS_F32_e64 0, $vgpr5, 0, $vgpr6, 0, $vgpr7, 0, 0, implicit $vcc{EX}, implicit $mode",
      f"$vgpr0, $vcc = V_ADD_CO_U32_e64 $vgpr1, $vgpr2, 0{EX}"]),
    # LLVM folds the va_vcc(0) after the VCC write into the sa_sdst(0) after the s5 write (nothing between reads an
    # SGPR): the VCC write is not directly followed by its wait
    ("mask_write_merge", "valu-mask-write", ["gfx1100"], W64,
     [CND4, f"$vgpr3 = V_CNDMASK_B32_e32 $vgpr0, $vgpr1, implicit $vcc{EX}",
      f"$vgpr0, $vcc = V_ADD_CO_U32_e64 $vgpr1, $vgpr2, 0{EX}", "$sgpr5 = S_MOV_B32 0",
      f"$vgpr6 = V_ADDC_U32_e32 $vgpr4, $vgpr5, implicit-def $vcc, implicit $vcc{EX}"]),
    ("sgpr_valu_valu", "sgpr-read-hazard", ["gfx1200", "gfx1201", "gfx12-generic"], "",
     [f"$vgpr2 = V_CNDMASK_B32_e64 0, $vgpr0, 0, $vgpr1, $sgpr4{EX}", f"$sgpr4 = V_CMP_EQ_U32_e64 $vgpr0, $vgpr1{EX}",
      f"$vgpr3 = V_CNDMASK_B32_e64 0, $vgpr0, 0, $vgpr1, $sgpr4{EX}"]),
    ("sgpr_salu_valu", "sgpr-read-hazard", ["gfx1200"], "",
     [f"$vgpr2 = V_ADD_U32_e64 $sgpr4, $vgpr1, 0{EX}", "$sgpr4 = S_MOV_B32 5",
      f"$vgpr3 = V_ADD_U32_e64 $sgpr4, $vgpr1, 0{EX}"]),
    ("sgpr_vcc", "sgpr-read-hazard", ["gfx1200"], "",
     [f"$vgpr2 = V_CNDMASK_B32_e32 $vgpr0, $vgpr1, implicit $vcc{EX}",
      f"$vgpr0, $vcc_lo = V_ADD_CO_U32_e64 $vgpr1, $vgpr2, 0{EX}",
      f"$vgpr3 = V_ADDC_U32_e32 $vgpr4, $vgpr5, implicit-def $vcc, implicit $vcc{EX}"]),
    ("sgpr_loop", "sgpr-read-hazard", ["gfx1200"], "",
     ["S_BRANCH %bb.1", "#bb.1", f"$vgpr3 = V_CNDMASK_B32_e64 0, $vgpr0, 0, $vgpr1, $sgpr4{EX}",
      f"$sgpr4 = V_CMP_EQ_U32_e64 $vgpr0, $vgpr3{EX}", f"$vgpr5 = V_MOV_B32_e32 $vgpr6{EX}",
      "S_CBRANCH_EXECZ %bb.1, implicit $exec", "#bb.2"]),
]
WMMA_OP = {"gfx1100": "V_WMMA_F32_16X16X16_F16_twoaddr_w32", "gfx1150": "V_WMMA_F32_16X16X16_F16_twoaddr_w32",
           "gfx1200": "V_WMMA_F32_16X16X16_F16_w32_twoaddr"}


def mir_of(name, body, cpu):
    blocks = [[]]
    for line in body:
        if line.startswith("#bb."):
            blocks.append([])
            continue
        if " = WMMA " in line:
            d, rest = line.split(" = WMMA ")
            a, b, c = [x.strip() for x in rest.split(",")]
            if cpu.startswith("gfx12"):  # gfx12 wave32 WMMA A/B are 4 VGPRs
                a, b = ["_".join(x.split("_")[:4]) for x in (a, b)]
            line = f"{d} = {WMMA_OP[cpu]} 8, {a}, 8, {b}, 8, {c}, 0, 0{EX}"
        blocks[-1].append(line)
    out = [f"--- |\n  define amdgpu_kernel void @{name}() {{ ret void }}\n...\n---\nname: {name}\nbody: |"]
    for i, bl in enumerate(blocks):
        out.append(f"  bb.{i}:")
        if i + 1 < len(blocks):
            succ = {i + 1} | {int(l.split("%bb.")[1].split(",")[0].split()[0]) for l in bl if "%bb." in l}
            out.append("    successors: " + ", ".join(f"%bb.{s}" for s in sorted(succ)))
        out += ["    " + l for l in bl]
        if i + 1 == len(blocks):
            out.append("    S_ENDPGM 0")
    return "\n".join(out) + "\n...\n"


def llc_build(work, name, cpu, mattr, mir, mode):
    base = os.path.join(work, f"{name}.{cpu}.{mode}")
    open(base + ".mir", "w").write(mir)
    flag = "-start-before=post-RA-hazard-rec" if mode == "with" else "-start-after=amdgpu-wait-sgpr-hazards"
    cmd = ["llc", "-mtriple=amdgcn-amd-amdhsa", f"-mcpu={cpu}"] + ([f"-mattr={mattr}"] if mattr else []) + \
          [flag, "-filetype=obj", "-o", base + ".o", base + ".mir"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode:
        sys.exit(f"FAIL: llc {name} {cpu} {mode}: {p.stderr[-600:]}")
    subprocess.run(["ld.lld", "-shared", base + ".o", "-o", base + ".hsaco"], check=True)
    return base + ".hsaco"


def cmd_llc_diff(tools, work):
    V = load_v(tools)
    rows, bad = [], 0
    rules = set()
    for name, rule, cpus, mattr, body in CASES:
        rules.add(rule)
        for cpu in cpus:
            mir = mir_of(name, body, cpu)
            res = {}
            for mode in ("with", "without"):
                h = llc_build(work, name, cpu, mattr, mir, mode)
                vs, text = [], []
                for fn, insts, bbs, reach, mcpu, xnack, wave64 in decode(V, h):
                    vs += V.check_gcn_hazards(fn, insts, bbs, reach, cpu, xnack, mcpu.startswith("gfx9") or bool(mattr))
                    text += [f"{i['mnem']} {i['ops'].strip()}".strip() for i in insts]
                res[mode] = (vs, text)
            (rw, tw), (rwo, two) = res["with"], res["without"]
            ok = not rw and rule in {r for r, _ in rwo}
            bad += not ok
            ins = "; ".join(l[2:] for l in difflib.ndiff(two, tw) if l.startswith("+ "))
            rows.append(f"{name} {cpu}{' w64' if mattr else ''}: llc inserts '{ins}'" +
                        ("" if ok else f" -- FAIL: with {[r for r, _ in rw]}, without {sorted({r for r, _ in rwo})}"))
    if bad:
        sys.exit("FAIL: check 9 disagrees with llc 23.1.5:\n  " + "\n  ".join(r for r in rows if "FAIL" in r))
    print(f"  ok: llc 23.1.5 differential: {len(rows)} (case, target) pairs over {len(rules)} rules; check 9 passes llc's "
          f"output and reports the case's rule without the hazard passes")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "mutate":
        cmd_mutate(sys.argv[2], sys.argv[3], sys.argv[4:])
    elif cmd == "patch":
        cmd_patch(*sys.argv[2:8])
    elif cmd == "llc-diff":
        cmd_llc_diff(sys.argv[2], sys.argv[3])
    else:
        sys.exit(f"unknown command {cmd}")
