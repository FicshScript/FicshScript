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
  9. The hazard rules of LLVM 23.1.5's GCNHazardRecognizer and AMDGPUWaitSGPRHazards for the target, re-derived from
     the code object, wait states counted as LLVM counts them and taken as the minimum over every CFG path: soft clauses
     (XNACK targets), a VALU-written SGPR read by VMEM and v_div_fmas reading VCC (gfx9); trans forwarding, a
     VALU-written SGPR or VCC read by a VALU and v_readlane/v_readfirstlane reading a VALU result (gfx942/gfx950);
     MFMA/DOT result reads and writes, srcC overwrites and the 64-bit shift amount register bug (gfx90a+);
     VMEM-to-scalar-write, SMEM-to-vector-write and LDS-branch-VMEM WAR (gfx1010-gfx1013); VALU trans use
     (gfx1100-gfx1103); WMMA source overlap (gfx11+); partial forwarding and mask write (gfx11 wave64); and the SGPR
     read hazards s_wait_alu resolves (gfx12). Also check that no instruction reads or overwrites an outstanding
     scalar load destination before lgkmcnt(0) or (gfx12) kmcnt(0).
 10. Wave size: an RDNA kernel whose descriptor clears ENABLE_WAVEFRONT_SIZE32 runs wave64 and is disassembled (and its
     lane masks, VCC and EXEC decoded as SGPR pairs) in that mode; every kernel's descriptor grants at least the VGPRs
     its code uses (GRANULATED_WORKITEM_VGPR_COUNT counts 4 VGPRs per granule in RDNA wave64 and on gfx908, 8 in RDNA
     wave32 and on gfx90a+).
 11. With --listing: the memory model of LLVM 23.1.5's SIMemoryLegalizer (and the waits SIInsertWaitcnts adds for it)
     for every atomic, @atomic_fence and workgroup barrier the listing tags (`// mm:` lines), in the modes the kernel
     descriptor selects (WGP_MODE on gfx10+, TG_SPLIT on gfx90a+): the cache policy of the atomic access; a release
     completes (and on gfx942/gfx950 at agent scope writes back) every earlier memory operation before the access, the
     next access after a fence, or the s_barrier; an acquire completes the access it pairs with and then issues the
     invalidates of its scope, outer cache first, before the next global access, on every CFG path; a seq_cst load
     waits for every earlier operation; an L1/GL0/GL1 invalidate issues with no global load outstanding; on gfx908 (no
     back-off barrier) s_barrier waits for every counter; every s_barrier is a tagged workgroup barrier.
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
    # memory-model cache control (G8): no destination register
    "buffer_wbinvl1_vol",
    "buffer_wbl2",
    "buffer_inv",
    "buffer_gl0_inv",
    "buffer_gl1_inv",
}

# Cache invalidate / writeback instructions of the memory model: VMEM without register operands (MUBUF ones read EXEC).
MM_CACHE_MNEMONICS = {"buffer_wbinvl1_vol", "buffer_wbl2", "buffer_inv", "buffer_gl0_inv", "buffer_gl1_inv", "global_inv"}

MACH_TO_CPU = {
    0x30: "gfx908", 0x3F: "gfx90a", 0x4C: "gfx942", 0x4F: "gfx950",
    0x33: "gfx1010", 0x34: "gfx1011", 0x35: "gfx1012", 0x42: "gfx1013",
    0x36: "gfx1030", 0x37: "gfx1031", 0x38: "gfx1032", 0x39: "gfx1033",
    0x3E: "gfx1034", 0x3D: "gfx1035", 0x45: "gfx1036",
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
                kcode_props = struct.unpack_from("<H", data, koff + 56)[0]
                rsrc3 = struct.unpack_from("<I", data, koff + 44)[0]
                abis[kname] = {
                    "entry_vaddr": st_value + entry_rel,
                    "abi_sgprs": user_sgprs + wg_x + wg_y + wg_z,
                    "tid_dim": tid_dim,
                    "denorm32": (rsrc1 >> 16) & 3,
                    "denorm16_64": (rsrc1 >> 18) & 3,
                    "wave32": bool((kcode_props >> 10) & 1),
                    "vgpr_gran_field": rsrc1 & 63,
                    "wgp_mode": (rsrc1 >> 29) & 1,
                    "tg_split": (rsrc3 >> 16) & 1,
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


def parse_objdump(hsaco_path: str, mcpu: str, wave64: bool = False):
    """Run llvm-objdump and parse per-function instruction streams + encoding words (RDNA wave64 decoding if wave64)."""
    cmd = [LLVM_OBJDUMP, "-d", f"--mcpu={mcpu}", hsaco_path]
    if wave64:
        cmd.insert(2, "--mattr=+wavefrontsize64")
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


# ---------------------------------------------------------------------------------------------------------------------
# Check 9: the hazard rules of LLVM 23.1.5 (GCNHazardRecognizer.cpp, AMDGPUWaitSGPRHazards.cpp), re-derived from the
# final code object. Each rule below names the LLVM function it re-states. Wait states are counted as LLVM counts them
# (s_nop N = N+1, any other instruction 1) and taken as the minimum over every CFG path, so a shorter second path is
# never missed. A rule whose fix is an instruction (s_waitcnt_depctr, s_mov_b32 null, s_waitcnt_vscnt, v_nop) is
# checked by asking whether the hazard pattern still reaches the instruction with no expiring instruction between.
# ---------------------------------------------------------------------------------------------------------------------

HZ_INF = 1 << 30
HZ_VBASE = 256  # register ids: s0..s127 = 0..127 (vcc 106/107, m0 124, null 125, exec 126/127), v0..v255 = 256..511
HZ_VCC = (106, 107)
HZ_M0, HZ_NULL = 124, 125
HZ_EXEC = (126, 127)
HZ_REG_RE = re.compile(r"(?<![\w])(?:([sv])\[(\d+):(\d+)\]|([sv])(\d+)|(vcc_lo|vcc_hi|vcc|exec_lo|exec_hi|exec|m0|null))"
                       r"(?![\w])")
HZ_NAMED = {"vcc_lo": (106,), "vcc_hi": (107,), "vcc": HZ_VCC, "exec_lo": (126,), "exec_hi": (127,), "exec": HZ_EXEC,
            "m0": (HZ_M0,), "null": (HZ_NULL,)}
HZ_MODKV_RE = re.compile(r"^[A-Za-z_]+:")
HZ_MODIFIERS = ("glc", "slc", "dlc", "sc0", "sc1", "nt", "sve", "off")
HZ_SOPP = {"s_nop", "s_endpgm", "s_code_end", "s_branch", "s_waitcnt", "s_waitcnt_depctr", "s_wait_alu", "s_delay_alu",
           "s_barrier", "s_barrier_wait", "s_sleep", "s_setprio", "s_clause", "s_sendmsg", "s_trap", "s_icache_inv",
           "s_wait_idle", "s_wait_loadcnt", "s_wait_storecnt", "s_wait_dscnt", "s_wait_kmcnt", "s_wait_samplecnt",
           "s_wait_bvhcnt", "s_wait_expcnt"}
HZ_TRANS = {"v_exp_f32", "v_exp_f16", "v_log_f32", "v_log_f16", "v_rcp_f32", "v_rcp_f16", "v_rcp_f64", "v_rcp_iflag_f32",
            "v_rsq_f32", "v_rsq_f16", "v_rsq_f64", "v_sqrt_f32", "v_sqrt_f16", "v_sqrt_f64", "v_sin_f32", "v_sin_f16",
            "v_cos_f32", "v_cos_f16", "v_exp_legacy_f32", "v_log_legacy_f32"}
HZ_TWO_DST = ("v_add_co_u32", "v_sub_co_u32", "v_subrev_co_u32", "v_addc_co_u32", "v_subb_co_u32", "v_subbrev_co_u32",
              "v_add_co_ci_u32", "v_sub_co_ci_u32", "v_subrev_co_ci_u32", "v_div_scale_", "v_mad_u64_u32",
              "v_mad_i64_i32")
HZ_SHIFT64 = {"v_lshlrev_b64", "v_lshrrev_b64", "v_ashrrev_i64"}
# VALUs that read VCC as their lane mask without naming it as src2 (VALUMaskWrite) and those whose src2 is the mask
HZ_VCC_MASK_READERS = ("v_cndmask_b32_e32", "v_cndmask_b16_e32", "v_addc_co_u32_e32", "v_add_co_ci_u32_e32",
                       "v_subb_co_u32_e32", "v_sub_co_ci_u32_e32", "v_subbrev_co_u32_e32", "v_subrev_co_ci_u32_e32",
                       "v_div_fmas_f32", "v_div_fmas_f64")
HZ_SRC2_MASK_READERS = ("v_cndmask_b32_e64", "v_cndmask_b16_e64", "v_addc_co_u32_e64", "v_add_co_ci_u32_e64",
                        "v_subb_co_u32_e64", "v_sub_co_ci_u32_e64", "v_subbrev_co_u32_e64", "v_subrev_co_ci_u32_e64")
GFX101X = {"gfx1010", "gfx1011", "gfx1012", "gfx1013", "gfx10-1-generic"}
VALU_TRANS_USE_CPUS = {"gfx1100", "gfx1101", "gfx1102", "gfx1103", "gfx11-generic"}


def hz_regs(text: str):
    out = []
    for m in HZ_REG_RE.finditer(text):
        if m.group(1):
            base = HZ_VBASE if m.group(1) == "v" else 0
            out.extend(base + r for r in range(int(m.group(2)), int(m.group(3)) + 1))
        elif m.group(4):
            out.append((HZ_VBASE if m.group(4) == "v" else 0) + int(m.group(5)))
        else:
            out.extend(HZ_NAMED[m.group(6)])
    return tuple(out)


def hz_base(mn: str) -> str:
    for suf in ("_e32", "_e64", "_e64_dpp", "_dpp", "_sdwa"):
        if mn.endswith(suf):
            return mn[: -len(suf)]
    return mn


def hz_decode(ins, wave64: bool):
    """Operand roles LLVM gives this instruction: explicit defs and uses per operand, implicit defs and uses."""
    mn = ins["mnem"]
    ops = []
    for o in split_operands(ins["ops"]):
        kept = [t for t in o.split() if t.lower() not in HZ_MODIFIERS and not HZ_MODKV_RE.match(t)]
        if kept:
            ops.append(" ".join(kept))
    regs = [hz_regs(o) for o in ops]
    exec_regs = HZ_EXEC if wave64 else HZ_EXEC[:1]
    vcc_regs = HZ_VCC if wave64 else HZ_VCC[:1]
    d = {"cls": "OTHER", "defs": [], "uses": [], "idefs": [], "iuses": [], "store": False}
    if mn.startswith("v_"):
        d["cls"] = "VALU"
        d["iuses"] = [exec_regs]
        if mn == "v_nop":
            pass
        elif mn == "v_swap_b32":
            d["defs"], d["uses"] = regs[:2], regs[:2]
        elif mn.startswith(HZ_TWO_DST):
            d["defs"], d["uses"] = regs[:2], regs[2:]
        elif mn.startswith("v_cmp") and not mn.startswith("v_cmpx") or mn.startswith("v_readfirstlane"):
            d["defs"], d["uses"] = regs[:1], regs[1:]
        elif mn.startswith("v_cmpx"):
            raise ValueError(f"0x{ins['addr']:x}: hazard model has no v_cmpx (EXEC write by a VALU): '{mn}'")
        else:
            d["defs"], d["uses"] = regs[:1], regs[1:]
        if mn.startswith("v_div_fmas"):
            d["iuses"] = [exec_regs, vcc_regs]
    elif mn.startswith(("global_", "scratch_", "flat_", "buffer_")) or mn.startswith("ds_"):
        d["cls"] = "DS" if mn.startswith("ds_") else "VMEM"
        d["iuses"] = [exec_regs] if mn != "global_inv" else []
        atomic = "_atomic" in mn or (mn.startswith("ds_") and ("_rtn" in mn or mn.startswith(("ds_add", "ds_sub", "ds_and", "ds_or", "ds_xor", "ds_min", "ds_max", "ds_cmp", "ds_wrxchg", "ds_storexchg"))))
        toks = ins["ops"].lower().split()
        returns = "_rtn" in mn or "glc" in toks or "sc0" in toks or "th:th_atomic_return" in ins["ops"].lower()
        store = "_store" in mn or mn.startswith("ds_write") or (atomic and d["cls"] == "VMEM")
        d["store"] = store
        if mn in MM_CACHE_MNEMONICS:
            d["store"] = False
        elif mn == "global_inv" or (store and not (atomic and returns)) or (atomic and not returns):
            d["uses"] = regs
        else:
            d["defs"], d["uses"] = regs[:1], regs[1:]
    elif mn.startswith(("s_load", "s_buffer_load", "s_dcache", "s_gl1_inv", "s_scratch_load")):
        d["cls"] = "SMEM"
        if mn.startswith(("s_load", "s_buffer_load", "s_scratch_load")):
            d["defs"], d["uses"] = regs[:1], regs[1:]
    elif mn.startswith("s_"):
        if mn in HZ_SOPP or mn.startswith("s_cbranch_"):
            d["cls"] = "SOPP"
            d["uses"] = regs
            if mn.startswith("s_cbranch_vcc"):
                d["iuses"] = [vcc_regs]
            elif mn.startswith("s_cbranch_exec"):
                d["iuses"] = [exec_regs]
        else:
            d["cls"] = "SALU"
            if mn.startswith(("s_cmp", "s_bitcmp", "s_setpc", "s_waitcnt_", "s_barrier_signal")):
                d["uses"] = regs
            else:
                d["defs"], d["uses"] = regs[:1], regs[1:]
            if "_saveexec_" in mn:
                d["idefs"], d["iuses"] = [exec_regs], [exec_regs]
    else:
        raise ValueError(f"0x{ins['addr']:x}: hazard model does not know '{mn}'")
    base = hz_base(mn)
    d["trans"] = base in HZ_TRANS
    d["mfma"] = mn.startswith("v_mfma")
    d["wmma"] = mn.startswith(("v_wmma", "v_swmmac"))
    d["dot"] = mn.startswith("v_dot")
    d["all_defs"] = frozenset(r for t in d["defs"] + d["idefs"] for r in t)
    d["all_uses"] = frozenset(r for t in d["uses"] + d["iuses"] for r in t)
    d["exp_uses"] = frozenset(r for t in d["uses"] for r in t)
    return d


def hz_ws(ins) -> int:
    return inst_wait_states(ins)


def hz_imm16(ins) -> int:
    return ins["words"][0] & 0xFFFF


def hz_depctr_field(ins, field: str):
    """Value of one s_waitcnt_depctr field (None if ins is not s_waitcnt_depctr / s_wait_alu)."""
    if ins["mnem"] not in ("s_waitcnt_depctr", "s_wait_alu"):
        return None
    imm = hz_imm16(ins)
    lo, width = {"sa_sdst": (0, 1), "va_vcc": (1, 1), "vm_vsrc": (2, 3), "va_sdst": (9, 3), "va_vdst": (12, 4)}[field]
    return (imm >> lo) & ((1 << width) - 1)


class HzKernel:
    """One kernel's CFG with decoded operand roles and the path searches the rules share."""

    def __init__(self, fn_name, insts, bbs, reachable, cpu, xnack, wave64):
        self.fn, self.insts, self.bbs, self.reach = fn_name, insts, bbs, reachable
        self.cpu, self.xnack, self.wave64 = cpu, xnack, wave64
        self.gen = 9 if cpu.startswith("gfx9") else int(cpu[3:5])
        self.gfx90a = cpu in ("gfx90a", "gfx942", "gfx950")
        self.gfx940 = cpu in ("gfx942", "gfx950")
        self.gfx950 = cpu == "gfx950"
        self.d = {id(i): hz_decode(i, wave64) for i in insts}
        self.loc = {}
        for b, bb in enumerate(bbs):
            for p, i in enumerate(bb["insts"]):
                self.loc[id(i)] = (b, p)
        self.violations = []

    def D(self, ins):
        return self.d[id(ins)]

    def report(self, rule, ins, text):
        self.violations.append((rule, f"{self.fn} @ 0x{ins['addr']:x}: [{rule}] '{ins['mnem']} {ins['ops'].strip()}' "
                                      f"{text}"))

    def since(self, ins, is_hazard, limit, count=hz_ws):
        """LLVM getWaitStatesSince: wait states from the nearest is_hazard instruction to ins over every path
        (minimum), or HZ_INF when none is within limit."""
        b0, p0 = self.loc[id(ins)]
        memo = {}

        def walk(b, i, ws):
            insts = self.bbs[b]["insts"]
            while i >= 0:
                if is_hazard(insts[i]):
                    return ws
                ws += count(insts[i])
                if ws >= limit:
                    return HZ_INF
                i -= 1
            key = (b, ws)
            if key in memo:
                return memo[key]
            memo[key] = HZ_INF
            best = HZ_INF
            for p in self.bbs[b]["preds"]:
                if p in self.reach:
                    best = min(best, walk(p, len(self.bbs[p]["insts"]) - 1, ws))
            memo[key] = best
            return best

        return walk(b0, p0 - 1, 0)

    def reaches(self, ins, is_hazard, is_expired, start=None):
        """LLVM getWaitStatesSince with an IsExpired that ignores the count: True when a path back from ins meets an
        is_hazard instruction before an is_expired one."""
        b0, p0 = self.loc[id(start if start is not None else ins)]
        seen = set()
        work = [(b0, p0 - 1)]
        while work:
            b, i = work.pop()
            insts = self.bbs[b]["insts"]
            stopped = False
            while i >= 0:
                if is_hazard(insts[i]):
                    return True
                if is_expired(insts[i]):
                    stopped = True
                    break
                i -= 1
            if not stopped:
                for p in self.bbs[b]["preds"]:
                    if p in self.reach and p not in seen:
                        seen.add(p)
                        work.append((p, len(self.bbs[p]["insts"]) - 1))
        return False

    def has_hazard(self, ins, state, step):
        """LLVM hasHazard<StateT>: step(state, I) -> ('found'|'expired'|None, new_state); states are hashable."""
        b0, p0 = self.loc[id(ins)]
        seen = set()
        work = [(b0, p0 - 1, state)]
        while work:
            b, i, st = work.pop()
            insts = self.bbs[b]["insts"]
            expired = False
            while i >= 0:
                res, st = step(st, insts[i])
                if res == "found":
                    return True
                if res == "expired":
                    expired = True
                    break
                i -= 1
            if not expired:
                for p in self.bbs[b]["preds"]:
                    if p in self.reach and (p, st) not in seen:
                        seen.add((p, st))
                        work.append((p, len(self.bbs[p]["insts"]) - 1, st))
        return False

    def def_since(self, ins, regs, pred, limit):
        regs = frozenset(regs)
        return self.since(ins, lambda I: pred(I) and bool(self.D(I)["all_defs"] & regs), limit)

    # ---- rules ----------------------------------------------------------------------------------------------------

    def is_valu(self, I):
        return self.D(I)["cls"] == "VALU"

    def scalar_load_waits(self):
        """SMEM can complete out of order. Propagate possibly outstanding SGPRs along every CFG edge."""
        incoming = {b: set() for b in self.reach}
        work = set(self.reach)
        while work:
            b = work.pop()
            pending = incoming[b].copy()
            for ins in self.bbs[b]["insts"]:
                d = self.D(ins)
                if pending:
                    if ins["mnem"].startswith("s_wait") and "SMEM" in mm_waited(ins, self.gen):
                        pending.clear()
                    hit = pending & (d["all_uses"] | d["all_defs"])
                    if hit:
                        self.report("smem-wait", ins, f"touches s{min(hit)} before the scalar load completes")
                        return
                if d["cls"] == "SMEM":
                    pending.update(d["all_defs"])
            for succ in self.bbs[b]["succs"]:
                if not pending <= incoming[succ]:
                    incoming[succ].update(pending)
                    work.add(succ)

    def soft_clause(self):
        """checkSoftClauseHazards (XNACK on/any): SMEM on gfx9 and gfx10, VMEM on gfx9; the clause is the run of up to
        5 immediately preceding SMEM (VMEM) instructions in layout order."""
        for k, ins in enumerate(self.insts):
            cls = self.D(ins)["cls"]
            if cls != "SMEM" and not (cls == "VMEM" and self.gen == 9):
                continue
            cdefs, cuses = set(), set()
            j = k - 1
            while j >= 0 and k - j <= 5 and self.D(self.insts[j])["cls"] == cls:
                cdefs |= self.D(self.insts[j])["all_defs"]
                cuses |= self.D(self.insts[j])["all_uses"]
                j -= 1
            if not cdefs:
                continue
            if self.D(ins)["store"]:
                self.report("soft-clause", ins, "stores in a soft clause of loads (needs 1 wait state, has 0)")
                continue
            cdefs |= self.D(ins)["all_defs"]
            cuses |= self.D(ins)["all_uses"]
            if cdefs & cuses:
                self.report("soft-clause", ins, "joins a soft clause that writes a register the clause reads "
                                                "(needs 1 wait state, has 0)")

    def gfx9_rules(self, ins):
        d = self.D(ins)
        if d["cls"] == "VMEM":  # checkVMEMHazards: VALU SGPR write -> VMEM SGPR read
            for r in sorted(r for r in d["all_uses"] if r < HZ_VBASE):
                ws = self.def_since(ins, (r,), self.is_valu, 5)
                if ws < 5:
                    self.report("vmem-sgpr", ins, f"reads s{r} {ws} wait state(s) after a VALU wrote it (needs 5)")
                    break
        if d["cls"] == "VALU" and ins["mnem"].startswith("v_div_fmas"):  # checkDivFMasHazards
            ws = self.def_since(ins, HZ_VCC, self.is_valu, 4)
            if ws < 4:
                self.report("div-fmas", ins, f"reads VCC {ws} wait state(s) after a VALU wrote it (needs 4)")

    def gfx940_valu(self, ins):
        d = self.D(ins)
        if d["cls"] != "VALU":
            return
        uses = d["exp_uses"]
        if not d["trans"]:  # checkVALUHazards: TransDefWaitstates
            def trans_def(I):
                dI = self.D(I)
                return dI["trans"] and bool(frozenset(dI["defs"][0]) & uses)
            ws = self.since(ins, trans_def, 1)
            if ws < 1:
                self.report("trans-forward", ins, "reads the result of the transcendental VALU before it (needs 1)")
        sg = sorted(r for r in d["all_uses"] if r < HZ_VBASE and (r in uses or r in HZ_VCC))
        for r in sg:  # VALUWriteSGPRVALUReadWaitstates (explicit SGPR uses and any VCC read)
            if r in HZ_EXEC:
                continue
            ws = self.def_since(ins, (r,), self.is_valu, 2)
            if ws < 2:
                self.report("valu-sgpr-valu", ins, f"reads s{r} {ws} wait state(s) after a VALU wrote it (needs 2)")
                break
        if ins["mnem"].startswith(("v_readfirstlane", "v_readlane")):  # VALUWriteVGPRReadlaneRead
            ws = self.def_since(ins, d["uses"][0], self.is_valu, 1)
            if ws < 1:
                self.report("readlane-vgpr", ins, "reads a VGPR the VALU right before it wrote (needs 1)")

    def nearest(self, ins, match, limit):
        """[(ws, I)]: the nearest match on every path back from ins with fewer than limit wait states between."""
        b0, p0 = self.loc[id(ins)]
        memo = {}
        byid = {}

        def walk(b, i, ws):
            insts = self.bbs[b]["insts"]
            while i >= 0:
                if match(insts[i]):
                    byid[id(insts[i])] = insts[i]
                    return frozenset([(ws, id(insts[i]))])
                ws += hz_ws(insts[i])
                if ws >= limit:
                    return frozenset()
                i -= 1
            key = (b, ws)
            if key in memo:
                return memo[key]
            memo[key] = frozenset()
            res = frozenset()
            for p in self.bbs[b]["preds"]:
                if p in self.reach:
                    res |= walk(p, len(self.bbs[p]["insts"]) - 1, ws)
            memo[key] = res
            return res

        return [(ws, byid[i]) for ws, i in sorted(walk(b0, p0 - 1, 0))]

    def mfma_info(self, I):
        if I["mnem"] not in ("v_mfma_f32_16x16x16f16", "v_mfma_f32_16x16x16_f16"):
            raise ValueError(f"0x{I['addr']:x}: hazard model has no pass count for '{I['mnem']}'")
        return (4, True) if self.gfx940 else (8, False)  # (passes, XDL)

    def mfma_write_read_need(self, mfma):
        """MFMA result -> VALU, VMEM or DS read, and the VALU / VMEM WAW (same tables in checkMAIVALUHazards)."""
        passes, xdl = self.mfma_info(mfma)
        if self.gfx940:
            return passes + 3 + (1 if self.gfx950 and passes != 2 else 0) if xdl else passes + 2
        return {2: 5, 8: 11, 16: 19}[passes]

    def writes(self, I, regs, pred):
        dI = self.D(I)
        return pred(dI) and bool(dI["defs"]) and bool(frozenset(dI["defs"][0]) & regs)

    def mai_rules(self, ins):
        """checkMAIHazards90A (MFMA) and checkMAIVALUHazards (VALU / VMEM / DS) for gfx90a, gfx942, gfx950."""
        d = self.D(ins)
        if d["mfma"]:
            for slot, use in enumerate(d["uses"][:3]):
                regs = frozenset(use)
                if not regs:
                    continue
                ws = self.def_since(ins, regs, lambda I: self.is_valu(I) and not self.D(I)["mfma"] and
                                    not self.D(I)["dot"], 19)
                if ws < 2:
                    self.report("mai-valu-write", ins, f"reads src{slot} {ws} wait state(s) after a VALU wrote it "
                                                       "(needs 2)")
                for ws, mi1 in self.nearest(ins, lambda I: self.writes(I, regs, lambda x: x["mfma"]), 19):
                    passes, xdl = self.mfma_info(mi1)
                    if slot == 2:
                        if tuple(self.D(mi1)["defs"][0]) == tuple(use):
                            need = 2 if self.gfx940 and passes == 2 else 0
                        elif self.gfx940:
                            need = passes + 1 + (1 if self.gfx950 else 0) if xdl else passes
                        else:
                            need = {2: 2, 8: 8, 16: 16}[passes]
                    elif self.gfx940:
                        need = passes + 3 + (1 if self.gfx950 and passes != 2 else 0) if xdl else passes + 2
                    else:
                        need = {2: 5, 8: 11, 16: 19}[passes]
                    if ws < need:
                        self.report("mfma-mfma", ins, f"reads src{slot} {ws} wait state(s) after an MFMA wrote it "
                                                      f"(needs {need})")
            return
        if d["cls"] not in ("VALU", "VMEM", "DS"):
            return
        mem = d["cls"] != "VALU"
        for slot, use in enumerate(d["uses"]):
            regs = frozenset(use)
            if not regs:
                continue
            for ws, dot in self.nearest(ins, lambda I: self.writes(I, regs, lambda x: x["dot"]), 19):
                need = (0 if slot == 2 else 3) if dot["mnem"] == ins["mnem"] else 3
                if ws < need:
                    self.report("dot-read", ins, f"reads a DOT result {ws} wait state(s) after it (needs {need})")
            for ws, mfma in self.nearest(ins, lambda I: self.writes(I, regs, lambda x: x["mfma"]), 19):
                need = self.mfma_write_read_need(mfma)
                if ws < need:
                    self.report("mfma-read", ins, f"{'VMEM/DS' if mem else 'VALU'} reads an MFMA result {ws} wait "
                                                  f"state(s) after it (needs {need})")
        for dfn in d["defs"]:
            regs = frozenset(dfn)
            if not any(r >= HZ_VBASE for r in regs):
                continue
            for ws, dot in self.nearest(ins, lambda I: self.writes(I, regs, lambda x: x["dot"]), 19):
                if dot["mnem"] != ins["mnem"] and ws < 3:
                    self.report("dot-waw", ins, f"overwrites a DOT result {ws} wait state(s) after it (needs 3)")
            for ws, mfma in self.nearest(ins, lambda I: self.writes(I, regs, lambda x: x["mfma"]), 19):
                need = self.mfma_write_read_need(mfma)
                if ws < need:
                    self.report("mfma-waw", ins, f"overwrites an MFMA result {ws} wait state(s) after it "
                                                 f"(needs {need})")

            def srcc_read(I):
                dI = self.D(I)
                return (dI["mfma"] and len(dI["uses"]) > 2 and bool(frozenset(dI["uses"][2]) & regs) and
                        (not self.gfx940 or self.mfma_info(I)[1]))
            for ws, mfma in self.nearest(ins, srcc_read, 15):
                need = {2: 1, 4: 3, 8: 7}.get(self.mfma_info(mfma)[0], 15)
                if ws < need:
                    self.report("mfma-srcc-war", ins, f"overwrites an MFMA srcC {ws} wait state(s) after the MFMA "
                                                      f"read it (needs {need})")

    def shift64(self, ins, used_vgprs):
        """fixShift64HighRegBug (gfx90a+): a 64-bit shift whose amount is the last VGPR of an 8-register block and the
        next VGPR is unused in the kernel."""
        d = self.D(ins)
        if hz_base(ins["mnem"]) not in HZ_SHIFT64 or not d["uses"] or len(d["uses"][0]) != 1:
            return
        amt = d["uses"][0][0]
        if amt < HZ_VBASE or (amt - HZ_VBASE) & 7 != 7:
            return
        if amt - HZ_VBASE != 255 and (amt + 1) in used_vgprs:
            return
        self.report("shift64-high-reg", ins, f"takes its shift amount from v{amt - HZ_VBASE}, the last VGPR of its "
                                             "allocation block")

    def gfx101x_rules(self, ins, has_lds_and_vmem):
        d = self.D(ins)
        is_vm_ds = lambda I: self.D(I)["cls"] in ("VMEM", "DS")
        if d["cls"] in ("SALU", "SMEM") and d["defs"]:  # fixVMEMtoScalarWriteHazards
            regs = frozenset(r for t in d["defs"] for r in t)

            def vm_reads(I):
                return is_vm_ds(I) and bool(self.D(I)["all_uses"] & regs)

            def expired(I):
                return (self.is_valu(I) or (I["mnem"] == "s_waitcnt" and hz_imm16(I) == 0) or
                        hz_depctr_field(I, "vm_vsrc") == 0)
            if self.reaches(ins, vm_reads, expired):
                self.report("vmem-to-scalar-write", ins, "overwrites an SGPR a VMEM/DS before it reads with no VALU, "
                                                         "s_waitcnt 0 or depctr vm_vsrc(0) between")
        if d["cls"] == "VALU":  # fixSMEMtoVectorWriteHazards
            sdst = None
            if ins["mnem"].startswith(("v_readfirstlane", "v_readlane")) or (ins["mnem"].startswith("v_cmp")):
                sdst = d["defs"][0]
            elif ins["mnem"].startswith(HZ_TWO_DST) and len(d["defs"]) > 1:
                sdst = d["defs"][1]
            if sdst is not None and all(r < HZ_VBASE for r in sdst):
                regs = frozenset(sdst)

                def smem_reads(I):
                    return self.D(I)["cls"] == "SMEM" and bool(self.D(I)["all_uses"] & regs)

                def expired(I):
                    dI = self.D(I)
                    mn = I["mnem"]
                    if dI["cls"] not in ("SALU", "SOPP"):
                        return False
                    if mn in ("s_waitcnt_vscnt", "s_waitcnt_vmcnt", "s_waitcnt_expcnt"):
                        return False
                    if mn == "s_waitcnt_lgkmcnt":
                        return hz_imm16(I) == 0 and HZ_NULL in dI["all_uses"]
                    if mn == "s_waitcnt":
                        return (hz_imm16(I) >> 8) & 0x3F == 0
                    return dI["cls"] == "SALU"
                if self.reaches(ins, smem_reads, expired):
                    self.report("smem-to-vector-write", ins, "writes an SGPR an SMEM before it reads with no SALU or "
                                                             "lgkmcnt(0) between")
        if has_lds_and_vmem and d["cls"] in ("VMEM", "DS"):  # fixLdsBranchVmemWARHazard
            kind = d["cls"]
            vscnt0 = lambda I: I["mnem"] == "s_waitcnt_vscnt" and HZ_NULL in self.D(I)["all_uses"] and \
                hz_imm16(I) == 0

            def branch_after_other(I):
                if I["mnem"] not in BRANCH_MNEMONICS:
                    return False
                return self.reaches(None, lambda J: is_vm_ds(J) and self.D(J)["cls"] != kind,
                                    lambda J: self.D(J)["cls"] == kind or vscnt0(J), start=I)
            if self.reaches(ins, branch_after_other, lambda I: is_vm_ds(I) or vscnt0(I)):
                self.report("lds-branch-vmem-war", ins, "follows a branch after an LDS/VMEM access of the other kind "
                                                        "with no s_waitcnt_vscnt null, 0 between")

    def valu_trans_use(self, ins):
        """fixVALUTransUseHazard (gfx1100-gfx1103, gfx11-generic)."""
        d = self.D(ins)
        if d["cls"] != "VALU":
            return
        srcs = frozenset(r for r in d["exp_uses"] if r >= HZ_VBASE)
        if not srcs:
            return

        def step(st, I):
            valus, trans = st
            if valus > 5 or trans > 1:
                return "expired", st
            dI = self.D(I)
            if dI["cls"] in ("VMEM", "DS") or hz_depctr_field(I, "va_vdst") == 0:
                return "expired", st
            if dI["trans"] and dI["all_defs"] & srcs:
                return "found", st
            return None, (valus + (dI["cls"] == "VALU"), trans + dI["trans"])
        if self.has_hazard(ins, (0, 0), step):
            self.report("valu-trans-use", ins, "reads a transcendental result within 5 VALUs with no depctr "
                                               "va_vdst(0) between")

    def wmma(self, ins):
        """fixWMMAHazards (gfx11, gfx12): src0/src1 overlap the previous WMMA's result with no VALU between."""
        d = self.D(ins)
        if not d["wmma"]:
            return
        ab = frozenset(d["uses"][0]) | frozenset(d["uses"][1])
        if self.reaches(ins, lambda I: self.D(I)["wmma"] and bool(frozenset(self.D(I)["defs"][0]) & ab),
                        self.is_valu):
            self.report("wmma-wmma", ins, "reads the previous WMMA's result as src0/src1 with no VALU between")

    def partial_forwarding(self, ins):
        """fixVALUPartialForwardingHazard (gfx11 wave64)."""
        d = self.D(ins)
        if d["cls"] != "VALU":
            return
        srcs = []
        for t in d["uses"]:
            if t and all(r >= HZ_VBASE for r in t) and t not in srcs:
                srcs.append(t)
        if len(srcs) <= 1:
            return

        def step(st, I):
            defpos, execpos, valus = st
            if valus > 8:
                return "expired", st
            dI = self.D(I)
            if dI["cls"] in ("VMEM", "DS") or hz_depctr_field(I, "va_vdst") == 0:
                return "expired", st
            dp = dict(defpos)
            changed = False
            if dI["cls"] == "VALU":
                for s in srcs:
                    if s not in dp and dI["all_defs"] & frozenset(s):
                        dp[s] = valus
                        changed = True
            elif dI["cls"] in ("SALU", "SOPP") and execpos >= HZ_INF and dp and dI["all_defs"] & frozenset(HZ_EXEC):
                execpos = valus
                changed = True
            nst = (tuple(sorted(dp.items())), execpos, valus)
            res = None
            if valus > 4 and not dp:
                res = "expired"
            elif changed and execpos < HZ_INF:
                pre = min((v for v in dp.values() if v >= execpos), default=HZ_INF)
                post = min((v for v in dp.values() if v < execpos), default=HZ_INF)
                if post < HZ_INF:
                    if post > 4 or (execpos - post) - 1 > 2:
                        res = "expired"
                    elif pre < HZ_INF:
                        i1, i2 = pre - execpos, (execpos - post) - 1
                        res = "expired" if i1 > 2 or i1 + i2 > 2 else "found"
            if res is None:
                nst = (nst[0], nst[1], valus + (dI["cls"] == "VALU"))
            return res, nst
        if self.has_hazard(ins, ((), HZ_INF, 0), step):
            self.report("valu-partial-forwarding", ins, "reads VGPRs written on both sides of an EXEC change with no "
                                                        "depctr va_vdst(0) between")

    def reads_sgpr(self, I) -> bool:
        """An SGPR read as fixVALUMaskWriteHazard counts one: an explicit SGPR operand other than EXEC, M0 and NULL, or
        VCC (also implicit)."""
        d = self.D(I)
        ign = frozenset(HZ_EXEC + (HZ_M0, HZ_NULL))
        if any(r < HZ_VBASE and r not in ign for t in d["uses"] for r in t):
            return True
        return any(t and frozenset(t) <= frozenset(HZ_VCC) for t in d["iuses"])

    def mask_write(self, ins):
        """fixVALUMaskWriteHazard (gfx11 wave64): the SGPR write after a VALU read it as a lane mask is followed by a
        depctr sa_sdst(0) (SALU write), va_sdst(0) or va_vcc(0) (VALU write) in its block before any instruction reads
        an SGPR. LLVM puts the wait right after the write, then folds it into the wait of a later write in the block
        when nothing in between (that later write included) reads an SGPR (the WaitInstrs merge)."""
        d = self.D(ins)
        if d["cls"] not in ("VALU", "SALU", "SOPP"):
            return
        ign = frozenset(HZ_EXEC + (HZ_M0, HZ_NULL))
        hdef = None
        for t in d["defs"]:
            if t and all(r < HZ_VBASE for r in t) and not (frozenset(t) & ign):
                hdef = t
                break
        if hdef is None:
            for t in d["idefs"]:
                if t and frozenset(t) <= frozenset(HZ_VCC):
                    hdef = t
                    break
        if hdef is None:
            return
        is_vcc = frozenset(hdef) <= frozenset(HZ_VCC)

        def step(st, I):
            if not st:
                return "expired", st
            mn = I["mnem"]
            if mn in HZ_VCC_MASK_READERS:
                if is_vcc:
                    return "found", st
            elif mn in HZ_SRC2_MASK_READERS:
                if frozenset(self.D(I)["uses"][2]) & frozenset(hdef):
                    return "found", st
            if mn not in ("s_waitcnt_depctr", "s_wait_alu"):
                st = frozenset(r for r in st if r not in self.D(I)["all_defs"])
            return None, st
        if not self.has_hazard(ins, frozenset(hdef), step):
            return
        b, p = self.loc[id(ins)]
        field = ("va_vcc" if is_vcc else "va_sdst") if d["cls"] == "VALU" else "sa_sdst"
        for J in self.bbs[b]["insts"][p + 1:]:
            if J["mnem"] in ("s_waitcnt_depctr", "s_wait_alu"):
                if hz_depctr_field(J, field) == 0:
                    return
                continue
            if self.reads_sgpr(J):
                break
        self.report("valu-mask-write", ins, f"writes an SGPR a VALU read as a lane mask and is not followed by "
                                            f"depctr {field}(0) before the next SGPR read")

    def sgpr_hazards(self):
        """AMDGPUWaitSGPRHazards (gfx12): the fixed point over the final code needs no further s_wait_alu."""
        empty = (frozenset(), frozenset(), frozenset(), 0)  # tracked pairs, SALU-written, VALU-written, VCC source

        def num(r):
            return None if r in (HZ_M0, HZ_NULL) + HZ_EXEC or r > 127 else r

        def run(b, st, emit):
            tracked, salu, valu, vcc = (set(st[0]), set(st[1]), set(st[2]), st[3])
            for I in self.bbs[b]["insts"]:
                dI = self.D(I)
                if dI["cls"] == "SMEM":
                    salu, valu, vcc = set(), set(), 0
                    continue
                if I["mnem"] in ("s_waitcnt_depctr", "s_wait_alu"):
                    if hz_depctr_field(I, "va_vcc") == 0:
                        vcc &= ~2
                    if hz_depctr_field(I, "sa_sdst") == 0:
                        salu = set()
                        vcc &= ~1
                    if hz_depctr_field(I, "va_sdst") == 0:
                        valu = set()
                    continue
                is_valu = dI["cls"] == "VALU"
                if not is_valu and dI["cls"] not in ("SALU", "SOPP"):
                    continue
                wait = 0
                seen = set()
                for imp, t in [(False, t) for t in dI["uses"]] + [(True, t) for t in dI["iuses"]]:
                    rs = [r for r in t if r < HZ_VBASE]
                    vcc_op = bool(rs) and frozenset(rs) <= frozenset(HZ_VCC)
                    if not rs or (imp and not vcc_op) or tuple(rs) in seen:
                        continue
                    seen.add(tuple(rs))
                    if num(rs[0]) is None:
                        continue
                    pair = (rs[0] >> 1) & 0x3F
                    if pair not in tracked:
                        if is_valu:
                            tracked.add(pair)
                        continue
                    if not is_valu:
                        if vcc_op:
                            if vcc & 2:
                                vcc = 0
                        else:
                            valu = set()
                    for r in rs:
                        if r in salu:
                            wait |= 2
                        if is_valu and r in valu:
                            wait |= 1
                    if vcc_op and vcc:
                        if vcc & 1:
                            wait |= 2
                        if vcc & 2:
                            wait |= 4
                if wait:
                    if emit:
                        need = "|".join(n for bit, n in ((4, "va_vcc"), (2, "sa_sdst"), (1, "va_sdst")) if wait & bit)
                        self.report("sgpr-read-hazard", I, f"reads an SGPR with an uncommitted write and no "
                                                           f"s_wait_alu {need}(0) before it")
                    if wait & 4:
                        vcc &= ~2
                    if wait & 2:
                        salu = set()
                        vcc &= ~1
                    if wait & 1:
                        valu = set()
                seen = set()
                for imp, t in [(False, t) for t in dI["defs"]] + [(True, t) for t in dI["idefs"]]:
                    rs = [r for r in t if r < HZ_VBASE]
                    vcc_op = bool(rs) and frozenset(rs) <= frozenset(HZ_VCC)
                    if not rs or (imp and not vcc_op) or tuple(rs) in seen:
                        continue
                    seen.add(tuple(rs))
                    if num(rs[0]) is None:
                        continue
                    if ((rs[0] >> 1) & 0x3F) not in tracked:
                        continue
                    if vcc_op:
                        vcc = 2 if is_valu else 1
                    else:
                        (valu if is_valu else salu).update(rs)
            return (frozenset(tracked), frozenset(salu), frozenset(valu), vcc)

        order = sorted(self.reach)
        state_in = {b: empty for b in order}
        state_out = {b: empty for b in order}
        npreds = {b: len([p for p in self.bbs[b]["preds"] if p in self.reach]) for b in order}
        work = list(reversed(order))
        inwork = set(work)
        while work:
            b = work.pop()
            inwork.discard(b)
            out = run(b, state_in[b], False)
            if out == state_out[b]:
                continue
            state_out[b] = out
            for s in self.bbs[b]["succs"]:
                if s not in self.reach:
                    continue
                cur = state_in[s]
                if npreds[s] == 1 and s != 0:
                    new = out
                else:
                    new = (cur[0] | out[0], cur[1] | out[1], cur[2] | out[2], cur[3] | out[3])
                if new != cur:
                    state_in[s] = new
                    if s not in inwork:
                        work.append(s)
                        inwork.add(s)
        for b in order:
            run(b, state_in[b], True)


def check_gcn_hazards(fn_name, insts, bbs, reachable, cpu, xnack, wave64):
    """Check 9: return [(rule, message)] for every hazard the final code leaves unresolved."""
    k = HzKernel(fn_name, insts, bbs, reachable, cpu, xnack, wave64)
    used_vgprs = set()
    has_lds = has_vmem = False
    for ins in insts:
        dd = k.D(ins)
        used_vgprs |= {r for r in dd["all_defs"] | dd["all_uses"] if r >= HZ_VBASE}
        has_lds |= dd["cls"] == "DS"
        has_vmem |= dd["cls"] == "VMEM"
    k.scalar_load_waits()
    if xnack and k.gen <= 10:
        k.soft_clause()
    for b in sorted(reachable):
        for ins in bbs[b]["insts"]:
            if k.gen == 9:
                k.gfx9_rules(ins)
                if k.gfx940:
                    k.gfx940_valu(ins)
                if k.gfx90a:
                    k.mai_rules(ins)
                    k.shift64(ins, used_vgprs)
            if cpu in GFX101X:
                k.gfx101x_rules(ins, has_lds and has_vmem)
            if cpu in VALU_TRANS_USE_CPUS:
                k.valu_trans_use(ins)
            if k.gen >= 11:
                k.wmma(ins)
            if k.gen == 11 and wave64:
                k.partial_forwarding(ins)
                k.mask_write(ins)
    if k.gen == 12:
        k.sgpr_hazards()
    return k.violations


# Check 11: the AMD memory model, as LLVM 23.1.5's SIMemoryLegalizer and SIInsertWaitcnts give it (AMDGPUUsage,
# "Memory Model GFX90A, GFX942", "GFX10-GFX11", "GFX12"). The listing tags every language atomic, @atomic_fence and
# workgroup barrier with a line `// mm: <class> <ordering> <scope> <address spaces>` before the instruction the
# operation starts at; the check re-derives from each tag what the target and the kernel descriptor's modes need and
# checks the code object for it. Outstanding memory operations are tracked per class over the CFG (on every path; only
# a wait for 0 on a counter completes the classes it counts):
#   GL  global/flat/scratch loads and returning atomics       GS  stores and non-returning atomics
#   LDS DS (and flat) accesses   SMEM scalar loads   WB buffer_wbl2   INV gfx12 global_inv (in loadcnt)
#   DIRTY  a global store or atomic not yet followed by a buffer_wbl2 sc1 (gfx942/gfx950)
MM_TAG_RE = re.compile(r"^\s*// mm: (load|store|rmw|fence|barrier) (relaxed|acquire|release|acq_rel|seq_cst) "
                       r"(agent|workgroup) (global|lds|all)\s*$")
MM_ORDS = {"relaxed": 0, "acquire": 1, "release": 2, "acq_rel": 3, "seq_cst": 4}
MM_GFX940 = ("gfx940", "gfx941", "gfx942", "gfx950", "gfx9-4-generic")
MM_GFX90A_PLUS = ("gfx90a",) + MM_GFX940
MM_COUNTERS = {
    9: {"vm": {"GL", "GS", "WB"}, "lgkm": {"LDS", "SMEM"}},
    10: {"vm": {"GL"}, "vs": {"GS"}, "lgkm": {"LDS", "SMEM"}},
    11: {"vm": {"GL"}, "vs": {"GS"}, "lgkm": {"LDS", "SMEM"}},
    12: {"load": {"GL", "INV"}, "store": {"GS"}, "ds": {"LDS"}, "km": {"SMEM"}},
}
MM_GFX12_WAITS = {"s_wait_loadcnt": "load", "s_wait_storecnt": "store", "s_wait_dscnt": "ds", "s_wait_kmcnt": "km"}
MM_SMEM_PREFIXES = ("s_load", "s_buffer_load", "s_scratch_load", "s_dcache", "s_gl1_inv", "s_atc_probe", "s_memtime",
                    "s_memrealtime")
MM_GFX12_SCOPES = {"scope:scope_cu": 0, "scope:scope_se": 1, "scope:scope_dev": 2, "scope:scope_sys": 3}


def parse_listing_mm_tags(path: str, target: str):
    """{kernel: {offset: [(class, ordering, scope, address spaces)]}}: the `// mm:` tags of the listing for target."""
    res = {}
    cur = None
    pending = []
    with open(path, errors="replace") as fp:
        for line in fp:
            line = line.rstrip("\n")
            m = LISTING_HDR_RE.match(line)
            if m:
                cur = m.group(1) if m.group(2) == target else None
                if cur is not None:
                    res[cur] = {}
                pending = []
                continue
            if line.startswith("=== "):
                cur = None
                continue
            if cur is None:
                continue
            mt = MM_TAG_RE.match(line)
            if mt:
                pending.append((mt.group(1), MM_ORDS[mt.group(2)], mt.group(3), mt.group(4)))
                continue
            if "// mm:" in line:
                raise ValueError(f"{path}: malformed memory-model tag '{line.strip()}'")
            mi = LISTING_INST_RE.match(line)
            if mi and pending:
                res[cur].setdefault(int(mi.group(3), 16), []).extend(pending)
                pending = []
    return res


def mm_gen(cpu: str) -> int:
    return 9 if cpu.startswith("gfx9") else int(cpu[3:5])


def mm_tokens(ins):
    return set(ins["ops"].lower().replace(",", " ").split())


def mm_is_access(ins) -> bool:
    return ins["mnem"].startswith(("ds_", "global_", "flat_", "buffer_", "scratch_")) and \
        ins["mnem"] not in MM_CACHE_MNEMONICS


def mm_is_global_access(ins) -> bool:
    return mm_is_access(ins) and ins["mnem"].startswith(("global_", "flat_", "buffer_"))


def mm_atomic_returns(ins, cpu: str) -> bool:
    toks = mm_tokens(ins)
    gen = mm_gen(cpu)
    if gen == 12:
        return "th:th_atomic_return" in toks
    if cpu in MM_GFX940:
        return "sc0" in toks
    return "glc" in toks


def mm_events(ins, cpu: str):
    """(classes the instruction makes outstanding, classes it clears without a counter: buffer_wbl2 sc1 -> DIRTY)."""
    mn = ins["mnem"]
    if mn in MM_CACHE_MNEMONICS:
        if mn == "buffer_wbl2":
            return {"WB"}, ({"DIRTY"} if "sc1" in mm_tokens(ins) else set())
        if mn == "global_inv":
            return {"INV"}, set()
        return set(), set()
    if mn.startswith("ds_"):
        return {"LDS"}, set()
    if mn.startswith(("global_", "flat_", "buffer_", "scratch_")):
        priv = mn.startswith("scratch_")
        if "_atomic" in mn:
            ev = {"GL" if mm_atomic_returns(ins, cpu) else "GS"}
            if not priv:
                ev.add("DIRTY")
        elif "_load" in mn:
            ev = {"GL"}
        elif "_store" in mn:
            ev = {"GS"} if priv else {"GS", "DIRTY"}
        else:
            raise ValueError(f"0x{ins['addr']:x}: memory model does not know '{mn}'")
        if mn.startswith("flat_"):
            ev.add("LDS")
        return ev, set()
    if mn.startswith(MM_SMEM_PREFIXES):
        return {"SMEM"}, set()
    return set(), set()


def mm_waited(ins, gen: int):
    """Classes a wait instruction completes (each counter it waits to 0)."""
    mn = ins["mnem"]
    imm = ins["words"][0] & 0xFFFF
    zero = set()
    if mn == "s_waitcnt":
        if gen in (9, 10):
            vm = (imm & 0xF) | (((imm >> 14) & 3) << 4)
            lg = (imm >> 8) & (0xF if gen == 9 else 0x3F)
        else:
            vm = (imm >> 10) & 0x3F
            lg = (imm >> 4) & 0x3F
        if vm == 0:
            zero.add("vm")
        if lg == 0:
            zero.add("lgkm")
    elif mn == "s_waitcnt_vscnt" and gen in (10, 11):
        if ins["ops"].strip().lower().startswith("null") and imm == 0:
            zero.add("vs")
    elif mn in MM_GFX12_WAITS and gen == 12:
        if imm == 0:
            zero.add(MM_GFX12_WAITS[mn])
    elif mn in ("s_wait_loadcnt_dscnt", "s_wait_storecnt_dscnt") and gen == 12:
        if (imm >> 8) & 0x3F == 0:
            zero.add("load" if mn == "s_wait_loadcnt_dscnt" else "store")
        if imm & 0x3F == 0:
            zero.add("ds")
    out = set()
    for c in zero:
        out |= MM_COUNTERS[gen][c]
    return out


def mm_step(state, ins, cpu: str, gen: int):
    done = mm_waited(ins, gen)
    ev, clr = mm_events(ins, cpu)
    return frozenset(((set(state) - done) - clr) | ev)


class MmModes:
    def __init__(self, cpu: str, abi):
        self.cpu = cpu
        self.gen = mm_gen(cpu)
        self.gfx940 = cpu in MM_GFX940
        self.wgp = self.gen >= 10 and bool(abi and abi.get("wgp_mode"))
        self.tgsplit = cpu in MM_GFX90A_PLUS and bool(abi and abi.get("tg_split"))

    def wait_need(self, scope: str, as_: str, ops: str, ordering: int):
        """Classes that must be complete (SIxCacheControl::insertWait; cross-address-space ordering)."""
        need = set()
        rel = ordering in (2, 3, 4)
        if as_ in ("global", "all"):
            sc = scope
            if self.gen == 9:
                if self.tgsplit and sc == "workgroup":
                    sc = "agent"
                hit = sc == "agent"
            else:
                hit = sc == "agent" or (sc == "workgroup" and (self.wgp or rel))
            if hit:
                if "L" in ops:
                    need.add("GL")
                if "S" in ops:
                    need.add("GS")
        if as_ in ("lds", "all") and not self.tgsplit:
            need.add("LDS")
        return need

    def invalidates(self, scope: str, as_: str):
        """[(mnemonic, cache-policy predicate, text)] the acquire issues, in order (insertAcquire)."""
        if as_ == "lds":
            return []
        if self.gen == 9:
            if scope == "agent":
                if self.gfx940:
                    return [("buffer_inv", lambda t: "sc1" in t, "buffer_inv sc1")]
                return [("buffer_wbinvl1_vol", lambda t: True, "buffer_wbinvl1_vol")]
            if self.tgsplit:
                if self.gfx940:
                    return [("buffer_inv", lambda t: "sc0" in t or "sc1" in t, "buffer_inv sc0")]
                return [("buffer_wbinvl1_vol", lambda t: True, "buffer_wbinvl1_vol")]
            return []
        if self.gen in (10, 11):
            if scope == "agent":
                return [("buffer_gl1_inv", lambda t: True, "buffer_gl1_inv"),
                        ("buffer_gl0_inv", lambda t: True, "buffer_gl0_inv")]
            return [("buffer_gl0_inv", lambda t: True, "buffer_gl0_inv")] if self.wgp else []
        if scope == "agent":
            return [("global_inv", lambda t: mm_gfx12_scope(t) >= 2, "global_inv scope:SCOPE_DEV")]
        if self.wgp:
            return [("global_inv", lambda t: mm_gfx12_scope(t) >= 1, "global_inv scope:SCOPE_SE")]
        return []

    def writeback(self, scope: str, as_: str) -> bool:
        """insertWriteback: buffer_wbl2 sc1 needed (gfx942/gfx950 at agent scope)."""
        return self.gfx940 and scope == "agent" and as_ in ("global", "all")

    def cpol_need(self, cls: str, scope: str, ins):
        """What the tagged global access misses of its cache policy (enable{Load,Store,RMW}CacheBypass), or None."""
        toks = mm_tokens(ins)
        if self.gen == 12:
            if mm_gfx12_scope(toks) < (2 if scope == "agent" else 1):
                return "scope:SCOPE_DEV" if scope == "agent" else "scope:SCOPE_SE"
            return None
        if cls == "load":
            if self.gen == 9:
                if scope == "agent" or self.tgsplit:
                    if self.gfx940:
                        want = {"sc1"} if scope == "agent" else {"sc0"}
                    else:
                        want = {"glc"}
                elif self.gfx940:
                    want = {"sc0"}
                else:
                    want = set()
            elif self.gen == 10:
                want = {"glc", "dlc"} if scope == "agent" else ({"glc"} if self.wgp else set())
            else:
                want = {"glc"} if scope == "agent" or self.wgp else set()
        elif cls == "store":
            want = ({"sc1"} if scope == "agent" else {"sc0"}) if self.gfx940 else set()
        else:
            want = set()
        miss = want - toks
        return " ".join(sorted(miss)) if miss else None


def mm_gfx12_scope(toks) -> int:
    for t in toks:
        if t in MM_GFX12_SCOPES:
            return MM_GFX12_SCOPES[t]
    return 0


def check_memory_model(fn_name, insts, bbs, reachable, cpu, abi, tags):
    """Check 11 for one kernel; tags = parse_listing_mm_tags()[fn_name]. Returns [(rule, message)]."""
    md = MmModes(cpu, abi)
    gen = md.gen
    base = insts[0]["addr"]
    viol = []

    def at(ins):
        return f"{fn_name} +0x{ins['addr'] - base:x} '{ins['mnem']} {ins['ops']}'"

    # Outstanding classes before every instruction, on any path from the entry.
    pos = {}
    for b, bb in enumerate(bbs):
        for i, ins in enumerate(bb["insts"]):
            pos[ins["addr"]] = (b, i)
    entry = {b: frozenset() for b in reachable}
    changed = True
    while changed:
        changed = False
        for b in sorted(reachable):
            st = entry[b]
            for ins in bbs[b]["insts"]:
                st = mm_step(st, ins, cpu, gen)
            for s in bbs[b]["succs"]:
                if s in entry and not st <= entry[s]:
                    entry[s] = entry[s] | st
                    changed = True
    before = {}
    for b in reachable:
        st = entry[b]
        for ins in bbs[b]["insts"]:
            before[ins["addr"]] = st
            st = mm_step(st, ins, cpu, gen)

    def after(ins):
        return mm_step(before[ins["addr"]], ins, cpu, gen)

    def successors(b, i):
        """(block, index) of the instructions that can run right after bbs[b]['insts'][i]."""
        if i + 1 < len(bbs[b]["insts"]):
            return [(b, i + 1)]
        return [(s, 0) for s in bbs[b]["succs"]]

    def release_ok(st, scope, as_, ordering):
        need = md.wait_need(scope, as_, "LS", ordering)
        miss = sorted(st & need)
        wb = md.writeback(scope, as_)
        if wb:
            miss += sorted(st & {"WB", "DIRTY"})
        return miss

    def release_at(ins, st, scope, as_, ordering, what):
        miss = release_ok(st, scope, as_, ordering)
        if miss:
            viol.append(("mm-release", f"{at(ins)}: {what}: release at {scope} scope with {', '.join(miss)} "
                                       f"outstanding (needs the earlier operations complete"
                                       f"{' and written back by buffer_wbl2 sc1' if 'DIRTY' in miss else ''})"))

    def release_walk(b, i, st, scope, as_, ordering, what):
        """A release fence starting at bbs[b]['insts'][i]: complete before the next memory access or barrier."""
        seen = set()
        work = [(b, i, st)]
        while work:
            cb, ci, cst = work.pop()
            if (cb, ci, cst) in seen:
                continue
            seen.add((cb, ci, cst))
            ins = bbs[cb]["insts"][ci]
            if mm_is_access(ins) or ins["mnem"] in ("s_barrier", "s_barrier_signal"):
                release_at(ins, cst, scope, as_, ordering, what)
                continue
            if ins["mnem"] in ("s_endpgm", "s_code_end"):
                continue
            nst = mm_step(cst, ins, cpu, gen)
            for nb, ni in successors(cb, ci):
                if nb in reachable:
                    work.append((nb, ni, nst))

    def acquire_walk(b, i, pending, scope, as_, what, origin):
        """From bbs[b]['insts'][i] on: pending completes, then the invalidates, before the next global access."""
        invs = md.invalidates(scope, as_)
        seen = set()
        work = [(b, i, frozenset(pending), 0)]
        reported = set()
        while work:
            cb, ci, pend, k = work.pop()
            if (cb, ci, pend, k) in seen:
                continue
            seen.add((cb, ci, pend, k))
            ins = bbs[cb]["insts"][ci]
            mn = ins["mnem"]
            if mm_is_access(ins):
                if pend and ("p", ins["addr"]) not in reported:
                    reported.add(("p", ins["addr"]))
                    viol.append(("mm-acquire", f"{at(ins)}: {what} at {origin}: acquire at {scope} scope reaches this "
                                               f"access with {', '.join(sorted(pend))} outstanding"))
                if mm_is_global_access(ins):
                    if k < len(invs) and ("i", ins["addr"]) not in reported:
                        reported.add(("i", ins["addr"]))
                        viol.append(("mm-acquire", f"{at(ins)}: {what} at {origin}: acquire at {scope} scope reaches "
                                                   f"this global access without {'; '.join(t for _m, _p, t in invs[k:])}"))
                    continue
            if mn in ("s_endpgm", "s_code_end"):
                continue
            npend = pend - mm_waited(ins, gen)
            nk = k
            if k < len(invs) and mn == invs[k][0] and invs[k][1](mm_tokens(ins)):
                if npend:
                    if ("e", ins["addr"]) not in reported:
                        reported.add(("e", ins["addr"]))
                        viol.append(("mm-acquire", f"{at(ins)}: {what} at {origin}: invalidate issued while "
                                                   f"{', '.join(sorted(npend))} is outstanding"))
                else:
                    nk = k + 1
            for nb, ni in successors(cb, ci):
                if nb in reachable:
                    work.append((nb, ni, npend, nk))

    tagged_barriers = set()
    for off, tlist in sorted(tags.items()):
        ins = None
        addr = base + off
        if addr in pos and pos[addr][0] in reachable:
            ins = bbs[pos[addr][0]]["insts"][pos[addr][1]]
        if ins is None:
            viol.append(("mm-tag", f"{fn_name} +0x{off:x}: memory-model tag on no reachable instruction"))
            continue
        b, i = pos[addr]
        mn = ins["mnem"]
        for cls, ordering, scope, as_ in tlist:
            what = f"{cls} {[k for k, v in MM_ORDS.items() if v == ordering][0]} {scope} {as_}"
            if cls in ("load", "store", "rmw"):
                lds = as_ == "lds"
                if lds:
                    ok = mn.startswith("ds_") and (
                        (cls == "load" and mn.startswith(("ds_load", "ds_read"))) or
                        (cls == "store" and mn.startswith(("ds_store", "ds_write"))) or
                        (cls == "rmw" and "_rtn" in mn))
                    ok = ok and scope == "workgroup"
                else:
                    ok = mn.startswith(("global_", "flat_")) and mn not in MM_CACHE_MNEMONICS and (
                        (cls == "load" and "_load" in mn) or (cls == "store" and "_store" in mn) or
                        (cls == "rmw" and "_atomic" in mn))
                    ok = ok and scope == "agent" and as_ == "global"
                if not ok:
                    viol.append(("mm-tag", f"{at(ins)}: tag '{what}' does not match the instruction"))
                    continue
                if not lds:
                    miss = md.cpol_need(cls, scope, ins)
                    if miss:
                        viol.append(("mm-cpol", f"{at(ins)}: {what}: cache policy lacks {miss}"))
                if cls == "load" and ordering == 4:
                    need = md.wait_need(scope, "all", "LS", ordering)
                    miss = sorted(before[addr] & need)
                    if miss:
                        viol.append(("mm-seqcst", f"{at(ins)}: {what}: {', '.join(miss)} outstanding before the "
                                                  f"seq_cst load"))
                if cls in ("store", "rmw") and ordering in (2, 3, 4):
                    release_at(ins, before[addr], scope, "all", ordering, what)
                if (cls == "load" and ordering in (1, 4)) or (cls == "rmw" and ordering in (1, 3, 4)):
                    if lds:
                        op_cls = {"LDS"}
                        ops = "L"
                    else:
                        returns = cls == "load" or mm_atomic_returns(ins, cpu)
                        op_cls = {"GL"} if returns else {"GS"}
                        ops = "L" if returns else "S"
                    need = md.wait_need(scope, as_, ops, ordering)
                    pend = after(ins) & need & op_cls
                    for nb, ni in successors(b, i):
                        if nb in reachable:
                            acquire_walk(nb, ni, pend, scope, "all", what, f"+0x{off:x}")
            elif cls == "fence":
                if scope != "agent" or as_ != "all":
                    viol.append(("mm-tag", f"{at(ins)}: tag '{what}' is not an agent-scope fence"))
                    continue
                if ordering in (2, 3, 4):
                    release_walk(b, i, before[addr], scope, as_, ordering, what)
                if ordering in (1, 3, 4):
                    pend = before[addr] & md.wait_need(scope, as_, "LS", ordering)
                    acquire_walk(b, i, pend, scope, as_, what, f"+0x{off:x}")
            else:
                sig = "s_barrier_signal" if gen == 12 else "s_barrier"
                if mn != sig or scope != "workgroup" or ordering != 3:
                    viol.append(("mm-tag", f"{at(ins)}: tag '{what}' is not on a workgroup {sig}"))
                    continue
                tagged_barriers.add(addr)
                release_at(ins, before[addr], scope, as_, 2, what)
                wb, wi = b, i
                if gen == 12:
                    nxt = successors(b, i)
                    if len(nxt) != 1 or bbs[nxt[0][0]]["insts"][nxt[0][1]]["mnem"] != "s_barrier_wait":
                        viol.append(("mm-tag", f"{at(ins)}: s_barrier_signal not followed by s_barrier_wait"))
                        continue
                    wb, wi = nxt[0]
                wins = bbs[wb]["insts"][wi]
                pend = after(wins) & md.wait_need(scope, as_, "LS", 1)
                for nb, ni in successors(wb, wi):
                    if nb in reachable:
                        acquire_walk(nb, ni, pend, scope, as_, what, f"+0x{off:x}")

    has_lds = False
    for b in sorted(reachable):
        for ins in bbs[b]["insts"]:
            mn = ins["mnem"]
            st = before[ins["addr"]]
            has_lds |= mn.startswith(("ds_", "flat_"))
            if mn in ("s_barrier", "s_barrier_signal"):
                if ins["addr"] not in tagged_barriers:
                    viol.append(("mm-tag", f"{at(ins)}: barrier without a memory-model tag"))
                if cpu == "gfx908" and st & {"GL", "GS", "WB", "LDS", "SMEM"}:
                    viol.append(("mm-barrier", f"{at(ins)}: gfx908 has no back-off barrier: "
                                               f"{', '.join(sorted(st & {'GL', 'GS', 'WB', 'LDS', 'SMEM'}))} "
                                               f"outstanding at s_barrier"))
            if mn in ("buffer_wbinvl1_vol", "buffer_gl0_inv", "buffer_gl1_inv") and "GL" in st:
                viol.append(("mm-inv", f"{at(ins)}: cache invalidate with a global load outstanding"))
    if md.tgsplit and (has_lds or tagged_barriers):
        viol.append(("mm-mode", f"{fn_name}: kernel descriptor sets TG_SPLIT, but the kernel uses LDS or s_barrier"))
    return viol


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
    return bbs, reachable


def kernel_wave64(mcpu: str, abi) -> bool:
    return mcpu.startswith("gfx9") or not (abi and abi["wave32"])


def disassemble(hsaco_path: str, mcpu: str, abis) -> dict:
    """parse_objdump for every kernel, each in its wave size (check 10): RDNA wave64 kernels decoded in wave64 mode."""
    funcs = parse_objdump(hsaco_path, mcpu)
    if not mcpu.startswith("gfx9") and any(not a["wave32"] for a in abis.values()):
        funcs64 = parse_objdump(hsaco_path, mcpu, wave64=True)
        for k, a in abis.items():
            if not a["wave32"] and k in funcs64:
                funcs[k] = funcs64[k]
    return funcs


VGPR_TOP_RE = re.compile(r"\bv\[(\d+):(\d+)\]|\bv(\d+)\b")


def check_vgpr_budget(fn_name: str, insts, abi, mcpu: str):
    """Check 10: the descriptor's granulated VGPR count covers the highest VGPR the code uses."""
    if not abi:
        return
    if mcpu.startswith("gfx9"):
        gran = 8 if mcpu in ("gfx90a", "gfx942", "gfx950") else 4
    else:
        gran = 8 if abi["wave32"] else 4
    budget = (abi["vgpr_gran_field"] + 1) * gran
    top = -1
    for ins in insts:
        for m in VGPR_TOP_RE.finditer(ins["ops"]):
            top = max(top, int(m.group(2)) if m.group(2) else int(m.group(3)))
    if top >= budget:
        raise ValueError(f"{fn_name}: uses v{top} but its kernel descriptor grants {budget} VGPRs "
                         f"({'wave64' if kernel_wave64(mcpu, abi) else 'wave32'}, {gran} per granule)")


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
    mach_id, funcs, listing = verify_hsaco(args)
    print(f"verify_amd_hsaco PASS: {args.hsaco} ({len(funcs)} kernel(s), mach=0x{mach_id:x}"
          + (", listing=verified" if listing is not None else "")
          + (", watchdog=verified" if args.require_watchdog else "")
          + (", wmma=verified" if args.require_wmma else "")
          + (", mfma=verified" if args.require_mfma else "") + ")")


def verify_hsaco(args):
    """Return the ELF machine ID, decoded kernels and optional listing after all requested checks."""
    with open(args.hsaco, "rb") as fp:
        data = fp.read()

    abis, e_flags = parse_elf_kernel_abis(data)
    mach_id = e_flags & 0xFF
    mcpu = args.mcpu or MACH_TO_CPU.get(mach_id)
    if not mcpu:
        raise SystemExit(f"verify_amd_hsaco ERROR: unknown AMDGPU e_flags mach 0x{mach_id:02x} in {args.hsaco}")
    funcs = disassemble(args.hsaco, mcpu, abis)
    if not funcs:
        raise SystemExit(f"verify_amd_hsaco ERROR: no text kernels disassembled in {args.hsaco}")

    listing = None
    if args.listing:
        target = MACH_TO_CPU.get(mach_id, mcpu)
        listing = parse_listing(args.listing, target)
        mm_tags = parse_listing_mm_tags(args.listing, target)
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
    xnack = (e_flags & 0x300) in (0x100, 0x300)  # EF_AMDGPU_FEATURE_XNACK_ANY_V4 / _ON_V4
    hazards = []
    mm_viol = []
    for fn_name, insts in funcs.items():
        bbs, reachable = verify_kernel(fn_name, insts, abis.get(fn_name), unpacked_tid, args.require_watchdog,
                                       args.verbose, watchdog_sgpr(mcpu), STORE_DATA_HAZARD_WAITS.get(mcpu, 0))
        abi = abis.get(fn_name)
        wave64 = kernel_wave64(mcpu, abi)
        check_vgpr_budget(fn_name, insts, abi, mcpu)
        hazards += check_gcn_hazards(fn_name, insts, bbs, reachable, mcpu, xnack, wave64)
        if listing is not None:
            check_listing(fn_name, insts, listing[fn_name], sizes.get(fn_name, 0))
            mm_viol += check_memory_model(fn_name, insts, bbs, reachable, mcpu, abi, mm_tags.get(fn_name, {}))
        for ins in insts:
            if ins["mnem"].startswith("v_wmma_f32_16x16x16_f16"):
                seen_wmma = True
            if ins["mnem"].startswith("v_mfma_f32_16x16x16"):
                seen_mfma = True

    if hazards:
        raise SystemExit(f"verify_amd_hsaco FAIL: {len(hazards)} unresolved hazard(s) in {args.hsaco}:\n  "
                         + "\n  ".join(m for _, m in hazards[:20]))

    if mm_viol:
        raise SystemExit(f"verify_amd_hsaco FAIL: {len(mm_viol)} memory-model violation(s) in {args.hsaco}:\n  "
                         + "\n  ".join(f"[{r}] {m}" for r, m in mm_viol[:20]))

    if args.require_wmma and not seen_wmma:
        raise SystemExit(f"verify_amd_hsaco FAIL: --require-wmma set, but no v_wmma_f32_16x16x16_f16 found in {args.hsaco}")
    if args.require_mfma and not seen_mfma:
        raise SystemExit(f"verify_amd_hsaco FAIL: --require-mfma set, but no v_mfma_f32_16x16x16*f16 found in {args.hsaco}")

    return mach_id, funcs, listing


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        sys.stderr.write(f"verify_amd_hsaco FAIL: {exc}\n")
        sys.exit(1)
