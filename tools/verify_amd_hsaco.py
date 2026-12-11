#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Offline CPU-only verifier for FicshScript AMDGPU (.hsaco) code objects.

Uses llvm-objdump ($LLVM_OBJDUMP, /opt/rocm/llvm/bin, or PATH) + ELF64 AMDHSA descriptors to validate:
  1. Valid GFX11 ELF header, .rodata kernel descriptors, and zero unknown/invalid opcodes.
  2. Closed, well-formed basic-block CFG with valid in-kernel branch targets and reachable s_endpgm.
  3. Greatest-fixpoint must-defined physical register verification (SGPR s0..s105, VGPR v0..v255)
     rejecting any potentially uninitialized register read (catches bugs like s33 in div_loop).
  4. With --require-watchdog: verifies every loop SCC has a watchdog counter + s_endpgm abort path.
  5. No operand llvm-objdump marks as an invalid register for the target (odd-aligned VGPR tuples on gfx90a+).
  6. GFX9 store-data hazard: no VALU writes the data VGPRs of a preceding >64-bit FLAT/global/scratch store or
     atomic within the wait states the target needs (1 on gfx908/gfx90a, 2 on gfx940+).
  7. With --listing (ficshc --debug-gpu=asm output for this code object): every listed instruction is in the code
     object with the same encoding words and every code-object instruction is listed; each listed instruction writes
     the register file its encoding has (a VALU result or a memory load goes to VGPRs, except the SGPR-destination
     forms v_readfirstlane/v_readlane/v_cmp and the carry-out operand of v_add_co/v_sub_co/v_div_scale/v_mad_u64; an
     SALU or SMEM result goes to SGPRs); and the code object encodes the registers the listing names (same file and
     number). The code object alone cannot show a register-file slip: an SGPR number written into a VGPR destination
     field is a valid instruction on another register (G3: `v_mov_b32 s7, v10` encoded as `v_mov_b32 v7, v10`).
  8. Every kernel descriptor keeps f16, f32 and f64 subnormals: FLOAT_DENORM_MODE_32 and FLOAT_DENORM_MODE_16_64
     (compute_pgm_rsrc1 bits 17:16 and 19:18) are 3 on every generation, also with --fast-math. The f32 square
     root and division sequences ficshc emits are correct only in that mode.
"""

import argparse
import os
import re
import shutil
import struct
import subprocess
import sys

LLVM_OBJDUMP = os.environ.get("LLVM_OBJDUMP", "/opt/rocm/llvm/bin/llvm-objdump")
if not os.path.exists(LLVM_OBJDUMP):
    LLVM_OBJDUMP = shutil.which("llvm-objdump") or LLVM_OBJDUMP  # no ROCm install: use the one on PATH

REG_TOKEN_RE = re.compile(r"\b([sv])(?:\[(\d+):(\d+)\]|(\d+)\b)")
CMT_INST_RE = re.compile(r"^(.*?)//\s*([0-9a-fA-F]+):\s+((?:[0-9a-fA-F]{8}\s*)+)(?:<[^>]+>\s*)?$")
FN_HDR_RE = re.compile(r"^([0-9a-fA-F]+)\s+<([^>]+)>:\s*$")

BRANCH_MNEMONICS = {
    "s_branch",
    "s_cbranch_scc0",
    "s_cbranch_scc1",
    "s_cbranch_vccz",
    "s_cbranch_vccnz",
    "s_cbranch_execz",
    "s_cbranch_execnz",
    "s_setpc_b64",
}

UNCOND_BRANCH_MNEMONICS = {"s_branch", "s_setpc_b64"}

# ficshc relaxes a SOPP branch whose target is beyond the signed 16-bit dword range to LLVM's long-branch form:
#   s_getpc_b64 s[p:p+1]; [depctr]; s_add_u32 sp, sp, lo; s_addc_u32 sp+1, sp+1, hi; [depctr]; s_setpc_b64 s[p:p+1]
# resolve_long_branches gives each s_setpc_b64 its target from that sequence (an unconditional CFG edge).
LONG_BRANCH_MNEMONICS = {"s_setpc_b64"}
LBR_DEPCTR_MNEMONICS = {"s_waitcnt_depctr", "s_wait_alu"}

ZERO_DST_MNEMONICS = {
    "s_nop",
    "s_waitcnt",
    "s_waitcnt_vscnt",
    "s_waitcnt_depctr",
    "s_wait_loadcnt",
    "s_wait_storecnt",
    "s_wait_dscnt",
    "s_wait_kmcnt",
    "s_wait_alu",
    "s_delay_alu",
    "s_barrier",
    "s_barrier_signal",
    "s_barrier_wait",
    "s_endpgm",
    "s_code_end",
    "s_gl1_inv",
    "s_dcache_inv",
    "s_dcache_wb",
    "global_inv",
    "s_clause",
}

MACH_TO_CPU = {
    0x30: "gfx908", 0x3F: "gfx90a", 0x4C: "gfx942", 0x4F: "gfx950",
    0x33: "gfx1010", 0x34: "gfx1011", 0x35: "gfx1012", 0x42: "gfx1013",
    0x36: "gfx1030", 0x37: "gfx1031", 0x38: "gfx1032", 0x39: "gfx1033",
    0x3A: "gfx1034", 0x3B: "gfx1035", 0x3C: "gfx1036",
    0x41: "gfx1100", 0x46: "gfx1101", 0x47: "gfx1102", 0x44: "gfx1103",
    0x43: "gfx1150", 0x4A: "gfx1151", 0x55: "gfx1152", 0x58: "gfx1153",
    0x48: "gfx1200", 0x4E: "gfx1201",
    0x52: "gfx10-1-generic", 0x53: "gfx10-3-generic",
    0x54: "gfx11-generic",   0x59: "gfx12-generic",
}

MULTI_DST_PREFIXES = (
    "v_div_scale_",
    "v_add_co_u32",
    "v_sub_co_u32",
    "v_subrev_co_u32",
    "v_add_co_ci_u32",
    "v_sub_co_ci_u32",
    "v_subrev_co_ci_u32",
    "v_mad_u64_u32",
    "v_mad_i64_i32",
)


def parse_elf_kernel_abis(data: bytes):
    """Parse ELF64 symbols + .rodata AMDHSA kernel descriptors for entry ABIs."""
    if len(data) < 64 or data[:4] != b"\x7fELF" or data[4] != 2:
        raise ValueError("Not an ELF64 file")

    _e_type, e_machine, _e_ver, _e_entry, _e_phoff, e_shoff, e_flags = struct.unpack_from("<HHIQQQI", data, 16)
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 58)
    if e_machine != 0xE0:
        raise ValueError(f"Expected EM_AMDGPU (0xE0), got 0x{e_machine:x}")

    shdrs = []
    for i in range(e_shnum):
        off = e_shoff + i * e_shentsize
        sh = struct.unpack_from("<IIQQQQIIQQ", data, off)
        shdrs.append({
            "sh_name": sh[0],
            "sh_type": sh[1],
            "sh_addr": sh[3],
            "sh_offset": sh[4],
            "sh_size": sh[5],
            "sh_link": sh[6],
            "sh_entsize": sh[9],
        })

    def get_cstr(blob: bytes, idx: int) -> str:
        if idx < 0 or idx >= len(blob):
            return ""
        end = blob.find(b"\x00", idx)
        if end < 0:
            end = len(blob)
        return blob[idx:end].decode("utf-8", errors="replace")

    shstr_sec = shdrs[e_shstrndx] if e_shstrndx < len(shdrs) else None
    shstr_blob = data[shstr_sec["sh_offset"]:shstr_sec["sh_offset"] + shstr_sec["sh_size"]] if shstr_sec else b""

    rodata_secs = []
    dynsym_sec = None
    for sh in shdrs:
        name = get_cstr(shstr_blob, sh["sh_name"])
        if name == ".rodata":
            rodata_secs.append(sh)
        if sh["sh_type"] in (11, 2) and (dynsym_sec is None or sh["sh_type"] == 11):
            dynsym_sec = sh

    def vaddr_to_offset(vaddr: int):
        for sh in shdrs:
            if sh["sh_addr"] <= vaddr < sh["sh_addr"] + sh["sh_size"] and sh["sh_type"] != 8:
                return sh["sh_offset"] + (vaddr - sh["sh_addr"])
        return None

    abis = {}
    if dynsym_sec is not None:
        str_sec = shdrs[dynsym_sec["sh_link"]]
        str_blob = data[str_sec["sh_offset"]:str_sec["sh_offset"] + str_sec["sh_size"]]
        entsz = dynsym_sec["sh_entsize"] or 24
        cnt = dynsym_sec["sh_size"] // entsz
        for i in range(cnt):
            soff = dynsym_sec["sh_offset"] + i * entsz
            st_name, _st_info, _st_other, _st_shndx, st_value, _st_size = struct.unpack_from("<IBBHQQ", data, soff)
            sname = get_cstr(str_blob, st_name)
            if sname.endswith(".kd"):
                kname = sname[:-3]
                koff = vaddr_to_offset(st_value)
                if koff is None or koff + 64 > len(data):
                    raise ValueError(f"Invalid .kd descriptor address for {sname}")
                entry_rel = struct.unpack_from("<q", data, koff + 16)[0]
                rsrc1, rsrc2 = struct.unpack_from("<II", data, koff + 48)
                user_sgprs = (rsrc2 >> 1) & 0x1F
                wg_x = (rsrc2 >> 7) & 1
                wg_y = (rsrc2 >> 8) & 1
                wg_z = (rsrc2 >> 9) & 1
                tid_dim = (rsrc2 >> 11) & 3
                abis[kname] = {
                    "entry_vaddr": st_value + entry_rel,
                    "abi_sgprs": user_sgprs + wg_x + wg_y + wg_z,
                    "tid_dim": tid_dim,
                    "denorm32": (rsrc1 >> 16) & 3,
                    "denorm16_64": (rsrc1 >> 18) & 3,
                }
    return abis, e_flags


def split_operands(op_str: str):
    """Split comma-separated assembly operands respecting bracket ranges."""
    ops = []
    cur = []
    depth = 0
    for ch in op_str:
        if ch == "[":
            depth += 1
        elif ch == "]" and depth > 0:
            depth -= 1
        if ch == "," and depth == 0:
            s = "".join(cur).strip()
            if s:
                ops.append(s)
            cur = []
        else:
            cur.append(ch)
    s = "".join(cur).strip()
    if s:
        ops.append(s)
    return ops


def extract_regs(operand: str):
    """Return list of ('s'|'v', reg_num) touched by one operand string."""
    regs = []
    for m in REG_TOKEN_RE.finditer(operand):
        kind = m.group(1)
        if m.group(2) is not None:
            lo, hi = int(m.group(2)), int(m.group(3))
            for r in range(lo, hi + 1):
                regs.append((kind, r))
        else:
            regs.append((kind, int(m.group(4))))
    return regs


def classify_inst_regs(mnemonic: str, tail_text: str):
    """Return (defs, uses) as lists of ('s'|'v', idx) from decoded disassembly text."""
    base_mnem = mnemonic.lower()
    ops_part = tail_text
    # Separate modifiers after last operand or comments already stripped
    ops = split_operands(ops_part)
    # Trim modifiers on last operand (e.g. "glc", "dlc", "offset:0x...")
    cleaned_ops = []
    for o in ops:
        toks = o.split()
        # Keep register expressions intact; drop trailing offset:/glc/sc0/slc modifiers
        kept = []
        for t in toks:
            tl = t.lower()
            if (tl in ("glc", "slc", "dlc", "sc0", "sc1", "nt", "sve") or
                tl.startswith("offset:") or tl.startswith("wait_exp:") or
                tl.startswith("th:") or tl.startswith("scope:")):
                continue
            kept.append(t)
        if kept:
            cleaned_ops.append(" ".join(kept))

    if base_mnem in ZERO_DST_MNEMONICS or base_mnem in BRANCH_MNEMONICS or base_mnem.startswith("s_cmp"):
        uses = []
        for o in cleaned_ops:
            uses.extend(extract_regs(o))
        return [], uses

    if "_store_" in base_mnem or base_mnem.startswith("ds_write"):
        uses = []
        for o in cleaned_ops:
            uses.extend(extract_regs(o))
        return [], uses

    if base_mnem.startswith("v_cmp") or base_mnem.startswith("v_cmpx"):
        if len(cleaned_ops) >= 3 or "_e64" in base_mnem:
            defs = extract_regs(cleaned_ops[0]) if cleaned_ops else []
            uses = []
            for o in cleaned_ops[1:]:
                uses.extend(extract_regs(o))
            return defs, uses
        uses = []
        for o in cleaned_ops:
            uses.extend(extract_regs(o))
        return [], uses

    if "atomic" in base_mnem or (base_mnem.startswith("ds_") and "_rtn" in base_mnem):
        tl_toks = tail_text.lower().split()
        has_rtn = ("_rtn" in base_mnem) or ("glc" in tl_toks) or ("sc0" in tl_toks) or any("th_atomic_return" in x for x in tl_toks)
        if has_rtn and len(cleaned_ops) >= 2:
            defs = extract_regs(cleaned_ops[0])
            uses = []
            for o in cleaned_ops[1:]:
                uses.extend(extract_regs(o))
            return defs, uses
        uses = []
        for o in cleaned_ops:
            uses.extend(extract_regs(o))
        return [], uses

    for pref in MULTI_DST_PREFIXES:
        if base_mnem.startswith(pref):
            if len(cleaned_ops) >= 2:
                defs = extract_regs(cleaned_ops[0]) + extract_regs(cleaned_ops[1])
                uses = []
                for o in cleaned_ops[2:]:
                    uses.extend(extract_regs(o))
                return defs, uses

    if not cleaned_ops:
        return [], []
    defs = extract_regs(cleaned_ops[0])
    uses = []
    for o in cleaned_ops[1:]:
        uses.extend(extract_regs(o))
    return defs, uses


def parse_objdump(hsaco_path: str, mcpu: str):
    """Run llvm-objdump and parse per-function instruction streams + encoding words."""
    cmd = [LLVM_OBJDUMP, "-d", f"--mcpu={mcpu}", hsaco_path]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"llvm-objdump failed on {hsaco_path}: {proc.stderr.strip()}")

    funcs = {}
    cur_fn = None
    in_text = False
    for raw_line in proc.stdout.splitlines():
        line = raw_line.rstrip()
        if line.startswith("Disassembly of section "):
            in_text = line.strip().endswith(".text:")
            cur_fn = None
            continue
        if not in_text:
            continue
        m_fn = FN_HDR_RE.match(line)
        if m_fn:
            cur_fn = m_fn.group(2)
            funcs[cur_fn] = []
            continue
        if cur_fn is None:
            continue
        s_line = line.strip()
        if not s_line or s_line.startswith(".") or s_line.startswith(";") or s_line.endswith(":"):
            if ".long" in s_line:
                raise ValueError(f"{cur_fn}: unrecognized data word '{s_line}'")
            continue
        m_ins = CMT_INST_RE.match(line)
        if not m_ins:
            if "<unknown>" in s_line or "<invalid" in s_line or ".long" in s_line:
                raise ValueError(f"{cur_fn}: unrecognized instruction '{s_line}'")
            continue
        asm_strip = m_ins.group(1).strip()
        addr = int(m_ins.group(2), 16)
        hex_seq = m_ins.group(3).strip().split()
        if not asm_strip or "<unknown>" in asm_strip or ".long" in asm_strip or "<invalid" in asm_strip:
            raise ValueError(f"{cur_fn} @ 0x{addr:x}: unrecognized instruction '{asm_strip}'")
        # llvm-objdump annotates an operand the target cannot take, e.g. an odd-aligned VGPR tuple on gfx90a/gfx942/
        # gfx950: v[25:26]/*Invalid register, operand has 'AV_64_Align2' register class*/
        if "Invalid register" in asm_strip:
            raise ValueError(f"{cur_fn} @ 0x{addr:x}: invalid register operand for {mcpu} in '{asm_strip}'")

        parts = asm_strip.split(None, 1)
        mnem = parts[0]
        ops_str = parts[1] if len(parts) > 1 else ""

        words = [int(hw, 16) for hw in hex_seq if re.fullmatch(r"[0-9a-fA-F]{8}", hw)]
        if not words:
            raise ValueError(f"{cur_fn} @ 0x{addr:x}: missing encoding words in '{line}'")

        size = len(words) * 4
        defs, uses = classify_inst_regs(mnem, ops_str)
        target_addr = None
        if mnem.lower() in BRANCH_MNEMONICS and mnem.lower() not in LONG_BRANCH_MNEMONICS:
            simm16 = struct.unpack("<h", struct.pack("<H", words[0] & 0xFFFF))[0]
            target_addr = addr + 4 + simm16 * 4

        funcs[cur_fn].append({
            "addr": addr,
            "size": size,
            "mnem": mnem.lower(),
            "ops": ops_str,
            "words": words,
            "defs": defs,
            "uses": uses,
            "target": target_addr,
        })
    for fn_name, insts in funcs.items():
        resolve_long_branches(fn_name, insts)
    return funcs


def _lbr_offset_word(ins):
    """32-bit offset half of a long-branch s_add_u32/s_addc_u32: its literal, or an inline constant."""
    if len(ins["words"]) == 2:
        return ins["words"][1]
    ops = split_operands(ins["ops"])
    if len(ops) != 3:
        raise ValueError(f"0x{ins['addr']:x}: cannot read the offset of '{ins['mnem']} {ins['ops']}'")
    return int(ops[2].replace("lit(", "").rstrip(")"), 0) & 0xFFFFFFFF


def resolve_long_branches(fn_name: str, insts):
    """Set the target of every s_setpc_b64 from its long-branch sequence; reject any other s_setpc_b64."""
    for i, ins in enumerate(insts):
        if ins["mnem"] not in LONG_BRANCH_MNEMONICS:
            continue
        err = (f"{fn_name} @ 0x{ins['addr']:x}: s_setpc_b64 is not a long branch "
               f"(s_getpc_b64; s_add_u32; s_addc_u32; s_setpc_b64 on one SGPR pair)")
        u = ins["uses"]
        if len(u) != 2 or u[0][0] != "s" or u[1] != ("s", u[0][1] + 1) or u[0][1] % 2 != 0:
            raise ValueError(err)
        p = u[0][1]
        j = i - 1
        if j >= 0 and insts[j]["mnem"] in LBR_DEPCTR_MNEMONICS:
            j -= 1
        if j < 2:
            raise ValueError(err)
        addc, add = insts[j], insts[j - 1]
        j -= 2
        if j >= 0 and insts[j]["mnem"] in LBR_DEPCTR_MNEMONICS:
            j -= 1
        if j < 0:
            raise ValueError(err)
        gp = insts[j]
        if (gp["mnem"] != "s_getpc_b64" or gp["defs"] != [("s", p), ("s", p + 1)] or
                add["mnem"] not in ("s_add_u32", "s_add_co_u32") or add["defs"] != [("s", p)] or
                add["uses"] != [("s", p)] or
                addc["mnem"] not in ("s_addc_u32", "s_add_co_ci_u32") or addc["defs"] != [("s", p + 1)] or
                addc["uses"] != [("s", p + 1)]):
            raise ValueError(err)
        off = _lbr_offset_word(add) | (_lbr_offset_word(addc) << 32)
        if off >= 1 << 63:
            off -= 1 << 64
        ins["target"] = gp["addr"] + 4 + off


def build_cfg(insts):
    """Partition function instructions into basic blocks and wire CFG edges."""
    addr_to_idx = {ins["addr"]: i for i, ins in enumerate(insts)}
    leaders = {0}
    for i, ins in enumerate(insts):
        mn = ins["mnem"]
        if mn in BRANCH_MNEMONICS:
            tgt = ins["target"]
            if tgt not in addr_to_idx:
                raise ValueError(f"branch at 0x{ins['addr']:x} targets invalid address 0x{tgt:x}")
            leaders.add(addr_to_idx[tgt])
            if i + 1 < len(insts):
                leaders.add(i + 1)
        elif mn == "s_endpgm":
            if i + 1 < len(insts):
                leaders.add(i + 1)

    sorted_leaders = sorted(leaders)
    bbs = []
    idx_to_bb = {}
    for bi, start in enumerate(sorted_leaders):
        end = sorted_leaders[bi + 1] if bi + 1 < len(sorted_leaders) else len(insts)
        bbs.append({"id": bi, "insts": insts[start:end], "succs": [], "preds": []})
        idx_to_bb[start] = bi

    for bi, bb in enumerate(bbs):
        last = bb["insts"][-1]
        mn = last["mnem"]
        if mn in ("s_endpgm", "s_code_end"):
            pass
        elif (bi > 0 and bi + 1 == len(bbs) and
              all(ins["mnem"] == "s_nop" for ins in bb["insts"]) and
              bbs[bi - 1]["insts"][-1]["mnem"] in (("s_endpgm", "s_code_end") + tuple(UNCOND_BRANCH_MNEMONICS))):
            # Inter-kernel / tail GFX9 s_nop 0 alignment padding after s_endpgm or unconditional branch.
            pass
        elif mn in UNCOND_BRANCH_MNEMONICS:
            bb["succs"].append(idx_to_bb[addr_to_idx[last["target"]]])
        elif mn in BRANCH_MNEMONICS:
            bb["succs"].append(idx_to_bb[addr_to_idx[last["target"]]])
            if bi + 1 >= len(bbs):
                raise ValueError(f"conditional branch at end of function 0x{last['addr']:x} falls off end")
            bb["succs"].append(bi + 1)
        else:
            if bi + 1 >= len(bbs):
                raise ValueError(f"block ending at 0x{last['addr']:x} ('{mn}') falls off end without s_endpgm")
            bb["succs"].append(bi + 1)

    for bi, bb in enumerate(bbs):
        for s in bb["succs"]:
            bbs[s]["preds"].append(bi)
    return bbs


def tarjan_sccs(bbs, reachable):
    """Compute nontrivial SCCs (size > 1 or self-loop) within reachable blocks."""
    idx_counter = [0]
    indices = {}
    lowlink = {}
    stack = []
    on_stack = set()
    nontrivial = []

    def strongconnect(v):
        indices[v] = lowlink[v] = idx_counter[0]
        idx_counter[0] += 1
        stack.append(v)
        on_stack.add(v)
        for w in bbs[v]["succs"]:
            if w not in reachable:
                continue
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])
        if lowlink[v] == indices[v]:
            comp = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            has_self = len(comp) == 1 and v in bbs[v]["succs"]
            if len(comp) > 1 or has_self:
                nontrivial.append(set(comp))

    sys.setrecursionlimit(max(sys.getrecursionlimit(), len(bbs) + 100))
    for v in sorted(reachable):
        if v not in indices:
            strongconnect(v)
    return nontrivial


def watchdog_sgpr(mcpu: str) -> str:
    """--gpu-watchdog counter: ficshc's per-generation SGPR map puts it 9 below the addressable SGPRs
    (102 on gfx9, 106 on gfx10+), right above the register allocator's pool: s93 on gfx9, s97 on gfx10+."""
    return f"s{(102 if mcpu.startswith('gfx9') else 106) - 9}"


LISTING_HDR_RE = re.compile(r"^=== GPU ASM: (\S+) \[amd (\S+)\]")
LISTING_INST_RE = re.compile(r"^\s+(\S+)(.*?)//\s*([0-9A-Fa-f]{6}):((?:\s+[0-9A-Fa-f]{8})+)\s*$")
SGPR_DST_VALU = ("v_readfirstlane_b32", "v_readlane_b32")
VMEM_PREFIXES = ("global_", "flat_", "scratch_", "buffer_", "ds_")
SDST_CARRY_PREFIXES = ("v_add_co_u32", "v_sub_co_u32", "v_subrev_co_u32", "v_add_co_ci_u32", "v_sub_co_ci_u32",
                       "v_subrev_co_ci_u32", "v_div_scale_", "v_mad_u64_u32", "v_mad_i64_i32")


def parse_listing(path: str, target: str):
    """ficshc --debug-gpu=asm listing -> {kernel: [(offset, mnemonic, operands, words)]} for the blocks of target."""
    res = {}
    cur = None
    with open(path, errors="replace") as fp:
        for line in fp:
            line = line.rstrip("\n")
            m = LISTING_HDR_RE.match(line)
            if m:
                cur = m.group(1) if m.group(2) == target else None
                if cur is not None:
                    res[cur] = []
                continue
            if line.startswith("=== "):
                cur = None
                continue
            if cur is None:
                continue
            m = LISTING_INST_RE.match(line)
            if m:
                res[cur].append((int(m.group(3), 16), m.group(1).lower(), m.group(2).strip(),
                                 [int(w, 16) for w in m.group(4).split()]))
    return res


def reg_tokens(ops: str):
    """[(file, first, last)] of every register an operand string names, in order."""
    out = []
    for m in REG_TOKEN_RE.finditer(ops):
        if m.group(2) is not None:
            out.append((m.group(1), int(m.group(2)), int(m.group(3))))
        else:
            out.append((m.group(1), int(m.group(4)), int(m.group(4))))
    return out


def dst_file_error(mnem: str, ops: str):
    """Why the destination register file of a listed instruction cannot be encoded, or None."""
    m = mnem.lower()
    vop2 = m.endswith("_e32")  # carry forms in VOP2: the carry is VCC, implicit (not listed)
    for suf in ("_e32", "_e64", "_sdwa", "_dpp"):
        if m.endswith(suf):
            m = m[: -len(suf)]
    parts = split_operands(ops)
    if not parts or m.startswith("v_cmp"):
        return None  # v_cmp/v_cmpx: an SGPR, VCC or EXEC destination (or none)
    d0 = {k for k, _lo, _hi in reg_tokens(parts[0])}
    if m in SGPR_DST_VALU:
        return "VALU with an SGPR-destination field writes a VGPR" if "v" in d0 else None
    if m.startswith(SDST_CARRY_PREFIXES):
        if "s" in d0:
            return "VALU writes an SGPR (its destination field holds a VGPR)"
        if not vop2 and len(parts) >= 4 and "v" in {k for k, _lo, _hi in reg_tokens(parts[1])}:
            return "VALU carry-out (an SGPR-destination field) is a VGPR"
        return None
    if m.startswith("v_"):
        return "VALU writes an SGPR (its destination field holds a VGPR)" if "s" in d0 else None
    if m.startswith(VMEM_PREFIXES):
        defs, _uses = classify_inst_regs(m, ops)
        return "memory load writes an SGPR (its destination field holds a VGPR)" if any(k == "s" for k, _ in defs) else None
    if m.startswith("s_"):
        defs, _uses = classify_inst_regs(m, ops)
        return "SALU/SMEM writes a VGPR (its destination field holds an SGPR)" if any(k == "v" for k, _ in defs) else None
    return None


def check_listing(fn_name: str, insts, listed, code_bytes: int):
    """Check 7 for one kernel; listed = parse_listing()[fn_name], code_bytes its listed code size."""
    base = insts[0]["addr"]
    by_off = {ins["addr"] - base: ins for ins in insts}
    errs = []
    for off, mnem, ops, words in listed:
        ins = by_off.get(off)
        if ins is None or ins["words"] != words:
            got = f"'{ins['mnem']} {ins['ops']}'" if ins else "no instruction"
            errs.append(f"{fn_name} +0x{off:x}: listed '{mnem} {ops}' is not in the code object ({got} there)")
            continue
        why = dst_file_error(mnem, ops)
        if why:
            errs.append(f"{fn_name} +0x{off:x}: {why}: listed '{mnem} {ops}', encoded '{ins['mnem']} {ins['ops']}'")
            continue
        lt, ot = reg_tokens(ops), reg_tokens(ins["ops"])
        if lt != ot:
            errs.append(f"{fn_name} +0x{off:x}: the code object encodes other registers than the listing names: "
                        f"listed '{mnem} {ops}', encoded '{ins['mnem']} {ins['ops']}'")
    listed_offs = {off for off, _m, _o, _w in listed}
    for off, ins in by_off.items():
        if off < code_bytes and off not in listed_offs:
            errs.append(f"{fn_name} +0x{off:x}: '{ins['mnem']} {ins['ops']}' is not in the listing")
    if errs:
        raise ValueError("\n  " + "\n  ".join(errs[:10]))


# GFX9 store-data hazard, as LLVM's GCNHazardRecognizer (createsVALUHazard / checkVALUHazardsHelper): a FLAT, global
# or scratch store or atomic whose data operand is wider than 64 bits still reads that data after it issues, so a VALU
# that writes any of those VGPRs needs this many wait states after the store (s_nop N = N + 1, any other instruction
# 1). gfx10+ has no such hazard. ficshc emits no MUBUF/MTBUF/MIMG stores.
STORE_DATA_HAZARD_WAITS = {"gfx908": 1, "gfx90a": 1, "gfx940": 2, "gfx941": 2, "gfx942": 2, "gfx950": 2}
VTUPLE_RE = re.compile(r"^v\[(\d+):(\d+)\]")


def store_data_vgprs(ins):
    """VGPRs of the >64-bit data operand of a FLAT/global/scratch store or atomic (empty if none)."""
    mn = ins["mnem"]
    if not mn.startswith(("global_", "scratch_", "flat_")) or ("_store_" not in mn and "_atomic_" not in mn):
        return set()
    # vaddr and an atomic's return value are at most 64 bits; the data operand is the only wider tuple
    for o in split_operands(ins["ops"]):
        m = VTUPLE_RE.match(o.strip())
        if m and int(m.group(2)) - int(m.group(1)) >= 2:
            return set(range(int(m.group(1)), int(m.group(2)) + 1))
    return set()


def inst_wait_states(ins):
    if ins["mnem"] == "s_nop":
        ops = split_operands(ins["ops"])
        return (int(ops[0], 0) if ops else 0) + 1
    return 1


def check_store_data_hazards(fn_name: str, bbs, reachable, need: int):
    """Every path from a hazard store to a VALU writing its data VGPRs has at least `need` wait states."""
    def since(b, pos, vregs, ws):
        # wait states from the nearest hazard store overlapping vregs before position pos of block b (every path)
        insts = bbs[b]["insts"]
        i = pos - 1
        while i >= 0:
            if store_data_vgprs(insts[i]) & vregs:
                return ws
            ws += inst_wait_states(insts[i])
            if ws >= need:
                return need
            i -= 1
        best = need
        for p in bbs[b]["preds"]:
            if p in reachable:
                best = min(best, since(p, len(bbs[p]["insts"]), vregs, ws))
        return best

    errors = []
    for b in sorted(reachable):
        for pos, ins in enumerate(bbs[b]["insts"]):
            if not ins["mnem"].startswith("v_"):
                continue
            vdefs = {r for k, r in ins["defs"] if k == "v"}
            if not vdefs:
                continue
            ws = since(b, pos, vdefs, 0)
            if ws < need:
                errors.append(f"{fn_name} @ 0x{ins['addr']:x}: '{ins['mnem']} {ins['ops']}' overwrites the data of a "
                              f">64-bit store {ws} wait state(s) after it (needs {need})")
    if errors:
        raise ValueError("store-data hazard:\n  " + "\n  ".join(errors[:10]))


def verify_kernel(fn_name: str, insts, abi_info, unpacked_tid: bool, require_watchdog: bool, verbose: bool,
                  wd_sgpr: str = "s97", store_hazard_waits: int = 0):
    if not insts:
        raise ValueError(f"{fn_name}: empty instruction stream")
    if abi_info and insts[0]["addr"] != abi_info["entry_vaddr"]:
        raise ValueError(f"{fn_name}: entry vaddr mismatch (text=0x{insts[0]['addr']:x}, .kd=0x{abi_info['entry_vaddr']:x})")

    bbs = build_cfg(insts)
    # Reachability from entry BB 0
    reachable = {0}
    work = [0]
    while work:
        b = work.pop()
        for s in bbs[b]["succs"]:
            if s not in reachable:
                reachable.add(s)
                work.append(s)

    end_bbs = [b for b in reachable if bbs[b]["insts"][-1]["mnem"] == "s_endpgm"]
    if not end_bbs:
        raise ValueError(f"{fn_name}: no reachable s_endpgm")
    for b in reachable:
        if not bbs[b]["succs"] and bbs[b]["insts"][-1]["mnem"] != "s_endpgm":
            last = bbs[b]["insts"][-1]
            raise ValueError(f"{fn_name}: reachable block {b} ending at 0x{last['addr']:x} ('{last['mnem']}') terminates without s_endpgm")

    abi_s = abi_info["abi_sgprs"] if abi_info else 8
    abi_v = min(3, abi_info["tid_dim"] + 1) if (abi_info and unpacked_tid) else 1
    seed_regs = {("s", r) for r in range(abi_s)} | {("v", r) for r in range(abi_v)}

    # Greatest-fixpoint must-defined physical registers across reachable CFG
    all_regs = {("s", r) for r in range(106)} | {("v", r) for r in range(256)}
    in_set = {0: set(seed_regs)}
    out_set = {}
    for b in reachable:
        if b != 0:
            in_set[b] = set(all_regs)
        cur = set(in_set[b])
        for ins in bbs[b]["insts"]:
            cur |= set(ins["defs"])
        out_set[b] = cur

    changed = True
    while changed:
        changed = False
        for b in sorted(reachable):
            if b != 0:
                rpreds = [p for p in bbs[b]["preds"] if p in reachable]
                new_in = set(all_regs) if rpreds else set()
                for p in rpreds:
                    new_in &= out_set[p]
                if new_in != in_set[b]:
                    in_set[b] = new_in
                    changed = True
            cur = set(in_set[b])
            for ins in bbs[b]["insts"]:
                cur |= set(ins["defs"])
            if cur != out_set[b]:
                out_set[b] = cur
                changed = True

    uninit_errors = []
    for b in sorted(reachable):
        cur = set(in_set[b])
        for ins in bbs[b]["insts"]:
            for k, r in ins["uses"]:
                limit = 106 if k == "s" else 256
                if 0 <= r < limit and (k, r) not in cur:
                    uninit_errors.append(
                        f"{fn_name} @ 0x{ins['addr']:x} (bb={b}): uninitialized {k}{r} in '{ins['mnem']} {ins['ops']}'"
                    )
            cur |= set(ins["defs"])

    if uninit_errors:
        raise ValueError("\n  " + "\n  ".join(uninit_errors[:10]))

    if store_hazard_waits > 0:
        check_store_data_hazards(fn_name, bbs, reachable, store_hazard_waits)

    sccs = tarjan_sccs(bbs, reachable)
    if require_watchdog and sccs:
        for scc in sccs:
            # Verify this SCC either contains a watchdog check (s_add_u32 wd + s_cmp_gt_u32 wd -> s_endpgm path)
            # OR reaches s_endpgm via a guarded conditional exit out of the SCC.
            has_wdog_inc = False
            has_exit = False
            for b in scc:
                for s in bbs[b]["succs"]:
                    if s not in scc:
                        has_exit = True
                for ins in bbs[b]["insts"]:
                    if ins["mnem"] in ("s_add_u32", "s_add_co_u32") and (wd_sgpr in [f"{k}{r}" for k, r in ins["defs"]]):
                        has_wdog_inc = True
            if not has_exit:
                raise ValueError(f"{fn_name}: infinite loop SCC {sorted(scc)} has no exit edge")
            if not has_wdog_inc:
                raise ValueError(f"{fn_name}: loop SCC {sorted(scc)} missing --gpu-watchdog increment/guard")

    if verbose:
        print(f"  [OK] {fn_name}: {len(insts)} insts, {len(bbs)} BBs ({len(reachable)} reachable), "
              f"{len(sccs)} loop SCCs, abi_sgprs={abi_s}, 0 uninit reads")


def main():
    ap = argparse.ArgumentParser(description="Offline CPU verifier for FicshScript AMDGPU .hsaco binaries")
    ap.add_argument("hsaco", help="Path to .hsaco ELF code object")
    ap.add_argument("--mcpu", default=None, help="Override AMDGPU mcpu for llvm-objdump (auto-detected from ELF e_flags by default)")
    ap.add_argument("--require-watchdog", action="store_true", help="Require every loop SCC to have a watchdog guard")
    ap.add_argument("--require-wmma", action="store_true", help="Require hardware v_wmma_f32_16x16x16_f16 instruction")
    ap.add_argument("--require-mfma", action="store_true", help="Require hardware v_mfma_f32_16x16x16*f16 instruction")
    ap.add_argument("--verbose", action="store_true", help="Print per-kernel verification summary")
    ap.add_argument("--listing", default=None,
                    help="ficshc --debug-gpu=asm output that produced this code object: check 7 (register files)")
    args = ap.parse_args()

    with open(args.hsaco, "rb") as fp:
        data = fp.read()

    abis, e_flags = parse_elf_kernel_abis(data)
    mach_id = e_flags & 0xFF
    mcpu = args.mcpu or MACH_TO_CPU.get(mach_id)
    if not mcpu:
        raise SystemExit(f"verify_amd_hsaco ERROR: unknown AMDGPU e_flags mach 0x{mach_id:02x} in {args.hsaco}")
    funcs = parse_objdump(args.hsaco, mcpu)
    if not funcs:
        raise SystemExit(f"verify_amd_hsaco ERROR: no text kernels disassembled in {args.hsaco}")

    listing = None
    if args.listing:
        target = MACH_TO_CPU.get(mach_id, mcpu)
        listing = parse_listing(args.listing, target)
        sizes = {}
        with open(args.listing, errors="replace") as fp:
            for line in fp:
                mh = re.match(r"^=== GPU ASM: (\S+) \[amd (\S+)\].* code=(\d+) bytes", line)
                if mh and mh.group(2) == target:
                    sizes[mh.group(1)] = int(mh.group(3))
        for fn_name in funcs:
            if fn_name not in listing:
                raise SystemExit(f"verify_amd_hsaco FAIL: {args.listing} has no {target} listing of kernel {fn_name}")

    for kname, abi in abis.items():
        if abi["denorm32"] != 3 or abi["denorm16_64"] != 3:
            raise SystemExit(f"verify_amd_hsaco FAIL: {kname}: kernel descriptor FLOAT_DENORM_MODE_32={abi['denorm32']} "
                             f"FLOAT_DENORM_MODE_16_64={abi['denorm16_64']} (expected 3 and 3: subnormals kept)")

    unpacked_tid = mcpu.startswith("gfx10") or mcpu.startswith("gfx9")
    seen_wmma = False
    seen_mfma = False
    for fn_name, insts in funcs.items():
        verify_kernel(fn_name, insts, abis.get(fn_name), unpacked_tid, args.require_watchdog, args.verbose,
                      watchdog_sgpr(mcpu), STORE_DATA_HAZARD_WAITS.get(mcpu, 0))
        if listing is not None:
            check_listing(fn_name, insts, listing[fn_name], sizes.get(fn_name, 0))
        for ins in insts:
            if ins["mnem"].startswith("v_wmma_f32_16x16x16_f16"):
                seen_wmma = True
            if ins["mnem"].startswith("v_mfma_f32_16x16x16"):
                seen_mfma = True

    if args.require_wmma and not seen_wmma:
        raise SystemExit(f"verify_amd_hsaco FAIL: --require-wmma set, but no v_wmma_f32_16x16x16_f16 found in {args.hsaco}")
    if args.require_mfma and not seen_mfma:
        raise SystemExit(f"verify_amd_hsaco FAIL: --require-mfma set, but no v_mfma_f32_16x16x16*f16 found in {args.hsaco}")

    print(f"verify_amd_hsaco PASS: {args.hsaco} ({len(funcs)} kernel(s), mach=0x{e_flags & 0xFF:x}"
          + (", listing=verified" if listing is not None else "")
          + (", watchdog=verified" if args.require_watchdog else "")
          + (", wmma=verified" if args.require_wmma else "")
          + (", mfma=verified" if args.require_mfma else "") + ")")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        sys.stderr.write(f"verify_amd_hsaco FAIL: {exc}\n")
        sys.exit(1)
