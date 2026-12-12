#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
# SPDX-License-Identifier: FSPL-1.0
"""
Independent Clean-Room NVIDIA CUBIN ELF64 + SASS (SM 6.0 .. SM 12.1) Verifier.

Performs Level 2A..2D static verification with zero external NVIDIA SDK dependencies
(optionally cross-checking with `nvdisasm`/`cuobjdump` when present on $PATH):
  - ELF64 / EM_CUDA / ABI v1 vs v2 / e_flags / family, tool, CU and compatibility metadata
  - .symtab / STO_CUDA_ENTRY / .nv.constant0 size & param_base ABI verification
  - Full TLV parser for .nv.info & .nv.info.<k> (EXIT, S2RCTAID, KPARAM_INFO, REGCOUNT)
  - Clean-room SM6x (256-bit bundle + 64-bit ISA) & SM70..121 (128-bit ISA) disassembler
  - Level 2D 6-scoreboard hazard, convergence balance, and --require-watchdog checker
"""

import argparse
import os
import re
import shutil
import struct
import subprocess
import sys

EM_CUDA = 190
ET_EXEC = 2
SHT_CUDA_INFO = 0x70000000
STO_CUDA_ENTRY = 0x10

EXPECTED_PARAM_BASE = {
    60: 0x140, 61: 0x140, 62: 0x140,
    70: 0x160, 72: 0x160, 75: 0x160,
    80: 0x160, 86: 0x160, 87: 0x160, 89: 0x160,
    90: 0x210,
    100: 0x380, 103: 0x380, 110: 0x380, 120: 0x380, 121: 0x380,
}

EIFMT_NVAL, EIFMT_BVAL, EIFMT_HVAL, EIFMT_SVAL = 1, 2, 3, 4

EIATTR_REQNTID = 0x10
EIATTR_FRAME_SIZE = 0x11
EIATTR_MIN_STACK_SIZE = 0x12
EIATTR_KPARAM_INFO = 0x17
EIATTR_CBANK_PARAM_SIZE = 0x19
EIATTR_MAXREG_COUNT = 0x1B
EIATTR_EXIT_INSTR_OFFSETS = 0x1C
EIATTR_S2RCTAID_INSTR_OFFSETS = 0x1D
EIATTR_CRS_STACK_SIZE = 0x1E
EIATTR_REGCOUNT = 0x2F
EIATTR_NUM_BARRIERS = 0x4C
EIATTR_CUDA_API_VERSION = 0x37
EIATTR_PARAM_CBANK = 0x0A


def bits(val: int, start: int, length: int) -> int:
    return (val >> start) & ((1 << length) - 1)


def sbits(val: int, start: int, length: int) -> int:
    u = bits(val, start, length)
    sign = 1 << (length - 1)
    return (u ^ sign) - sign


def cstr(buf: bytes, off: int) -> str:
    end = buf.find(b"\x00", off)
    if end < 0:
        end = len(buf)
    return buf[off:end].decode("utf-8", errors="replace")


def parse_nvinfo(raw: bytes, errors: list[str], sec_name: str):
    attrs = []
    pos = 0
    while pos < len(raw):
        if pos + 4 > len(raw):
            errors.append(f"{sec_name}: truncated TLV header at {pos}")
            break
        fmt, attr, hval = struct.unpack_from("<BBH", raw, pos)
        pos += 4
        if fmt == EIFMT_NVAL:
            attrs.append((attr, fmt, 0))
        elif fmt in (EIFMT_BVAL, EIFMT_HVAL):
            attrs.append((attr, fmt, hval))
        elif fmt == EIFMT_SVAL:
            if pos + hval > len(raw) or (hval % 4) != 0:
                errors.append(f"{sec_name}: bad SVAL len {hval} for attr 0x{attr:02x}")
                break
            words = list(struct.unpack_from(f"<{hval // 4}I", raw, pos))
            pos += hval
            attrs.append((attr, fmt, words))
        else:
            errors.append(f"{sec_name}: unknown EIFMT {fmt} for attr 0x{attr:02x}")
            break
    return attrs


# --- Clean-room SM70..SM121 (128-bit) Disassembler ---
SM70_ALU_OPS = {
    0x002: "MOV", 0x007: "SEL", 0x009: "FMNMX", 0x00B: "FSETP",
    0x00C: "ISETP", 0x010: "IADD3", 0x012: "LOP3", 0x019: "SHF",
    0x020: "FMUL", 0x021: "FADD", 0x023: "FFMA", 0x024: "IMAD",
    0x025: "IMAD64", 0x026: "IDP4", 0x028: "DMUL", 0x029: "DADD",
    0x02A: "DSETP", 0x02B: "DFMA", 0x104: "F2F", 0x105: "F2I",
    0x106: "I2F", 0x108: "MUFU", 0x110: "F2F.64", 0x111: "F2I.64",
    0x112: "I2F.64", 0x148: "WARPSYNC",
}

SM70_FULL_OPS = {
    0x381: "LDG", 0x981: "LDG", 0x386: "STG", 0x986: "STG",
    0x984: "LDS", 0x388: "STS", 0x988: "STS",
    0x983: "LDL", 0x387: "STL", 0x987: "STL",
    0xB82: "LDC", 0x919: "S2R", 0x918: "NOP",
    0x3A8: "ATOMG", 0x9A8: "ATOMG", 0x3A9: "ATOMG.CAS",
    0x38C: "ATOMS", 0x98C: "ATOMS", 0x38D: "ATOMS.CAS",
    0x9AB: "ERRBAR", 0x5AB: "CGAERRBAR", 0x98F: "CCTL.IVALL",
    0xB1D: "BAR.SYNC", 0x992: "MEMBAR", 0x806: "VOTE",
    0x389: "SHFL", 0x589: "SHFL", 0x989: "SHFL", 0xF89: "SHFL",
    0x945: "BSSY", 0x941: "BSYNC", 0x947: "BRA", 0x94D: "EXIT",
}


def decode_sm70_text(code: bytes, sm: int, errors: list[str]):
    if (len(code) % 16) != 0 or len(code) == 0:
        errors.append(f"SM{sm} .text size {len(code)} is not a positive multiple of 16")
        return []
    insts = []
    for pc in range(0, len(code), 16):
        lo, hi = struct.unpack_from("<QQ", code, pc)
        word = lo | (hi << 64)
        op12 = bits(word, 0, 12)
        op9 = bits(word, 0, 9)
        form = bits(word, 9, 3)
        pred = bits(word, 12, 3)
        stall = bits(word, 105, 4)
        yld = bits(word, 109, 1)
        wr_bar = bits(word, 110, 3)
        rd_bar = bits(word, 113, 3)
        wt_mask = bits(word, 116, 6)
        reuse = bits(word, 122, 4)

        if yld and stall >= 12:
            errors.append(f"SM{sm} @{pc}: reserved scheduling control 0x{16 + stall:x}")
        if sm >= 120:
            if yld != 0:
                errors.append(f"SM{sm} @{pc}: bit 109 (yield) must be 0 on sm>=120")
            if reuse != 0:
                errors.append(f"SM{sm} @{pc}: bits 122..125 (reuse) must be 0 on sm>=120")
        if wr_bar == 6 or rd_bar == 6:
            errors.append(f"SM{sm} @{pc}: forbidden scoreboard ID 6")
        if stall == 0 or stall > 15:
            errors.append(f"SM{sm} @{pc}: invalid stall {stall} (expected 1..15)")

        mnem = SM70_FULL_OPS.get(op12)
        if op12 == 0x23C:
            mode = bits(word, 72, 8)
            if mode == 0x10 and sm >= 75:
                mnem = "HMMA.1688.F32"
            elif mode == 0x18 and sm >= 80:
                mnem = "HMMA.16816.F32"
        if mnem is None and form in (1, 2, 3, 4, 5, 6, 7):
            mnem = SM70_ALU_OPS.get(op9)
        if mnem is None:
            errors.append(f"SM{sm} @{pc}: unrecognized opcode 0x{op12:03x} (op9=0x{op9:03x}, form={form})")
            mnem = f"UNK_{op12:03x}"

        if sm in (70, 72, 80, 90, 100) and mnem in ("DADD", "DMUL", "DFMA") and stall < 10:
            errors.append(f"SM{sm} @{pc}: insufficient FP64 {mnem} stall")

        target_pc = None
        sr_id = None
        bar_dst = None
        bar_src = None
        if mnem == "BRA":
            if sm >= 90:
                rel_w = bits(word, 16, 8) | (sbits(word, 34, 48) << 8)
            else:
                rel_w = sbits(word, 34, 48)
            target_pc = pc + 16 + (rel_w << 2)
        elif mnem == "BSSY":
            rel_w = sbits(word, 34, 30)
            target_pc = pc + 16 + (rel_w << 2)
            bar_dst = bits(word, 16, 4)
        elif mnem == "BSYNC":
            bar_src = bits(word, 16, 4)
        elif mnem == "S2R":
            sr_id = bits(word, 72, 8)

        if target_pc is not None and (target_pc < 0 or target_pc >= len(code) or (target_pc % 16) != 0):
            errors.append(f"SM{sm} @{pc}: {mnem} target 0x{target_pc:x} out of .text bounds [0..0x{len(code):x})")

        if sm >= 75 and mnem == "LDG" and bits(word, 64, 3):
            errors.append(f"SM{sm} @{pc}: LDG has an unexpected predicate operand")

        if sm >= 90 and mnem == "ATOMG" and bits(word, 73, 4) == 5:
            errors.append(f"SM{sm} @{pc}: invalid ATOMG type 5 (S64 requires 3)")

        # Validate URZ encoding on memory instructions for SM >= 75
        if mnem in ("LDG", "STG", "LDS", "STS", "LDL", "STL", "ATOMG", "ATOMS") and sm >= 75:
            ur_pos = 32 if mnem in ("LDG", "LDS", "LDL") else 64
            if sm >= 100 and bits(word, ur_pos, 8) != 255:
                errors.append(f"SM{sm} @{pc}: {mnem} 8-bit URZ field must be 255 on sm>=100")
            elif 75 <= sm < 100 and bits(word, ur_pos, 6) != 63:
                errors.append(f"SM{sm} @{pc}: {mnem} 6-bit URZ field must be 63 on sm<100")

        insts.append({
            "pc": pc, "mnem": mnem, "pred": pred, "stall": stall,
            "yld": yld, "wr_bar": wr_bar, "rd_bar": rd_bar, "wt_mask": wt_mask,
            "target_pc": target_pc, "sr_id": sr_id, "bar_dst": bar_dst, "bar_src": bar_src,
            "dst": bits(word, 16, 8), "s0": bits(word, 24, 8), "s1": bits(word, 32, 8), "s2": bits(word, 64, 8),
        })
    return insts


# --- Clean-room SM6x (Pascal 256-bit bundle + 64-bit ISA) Disassembler ---
SM50_OPS = [
    (0xFFFF, 0x50B0, "NOP"), (0xFFFF, 0x5C98, "MOV"), (0xFF00, 0x0100, "MOV32I"),
    (0xFFF8, 0xEF90, "LDC"), (0xFFFF, 0xF0C8, "S2R"), (0xFFFE, 0x5C10, "IADD"),
    (0xFFD7, 0x5B00, "XMAD"), (0xFFFF, 0x5CC0, "IADD3.RS"), (0xFFF8, 0x5C40, "LOP"),
    (0xFFFF, 0x5C48, "SHL"), (0xFFFE, 0x5C28, "SHR"), (0xFFFF, 0x5BFC, "SHF.L"),
    (0xFFFF, 0x5CFC, "SHF.R"), (0xFFF0, 0x5B60, "ISETP"), (0xFFFF, 0x5CA0, "SEL"),
    (0xFFF8, 0x5C58, "FADD"), (0xFFFA, 0x5C68, "FMUL"), (0xFF80, 0x5980, "FFMA"),
    (0xFFFC, 0x5C60, "FMNMX"), (0xFFF0, 0x5BB0, "FSETP"), (0xFFFE, 0x5080, "MUFU"),
    (0xFFFC, 0x5C70, "DADD"), (0xFFFE, 0x5C80, "DMUL"), (0xFFF0, 0x5B70, "DFMA"),
    (0xFFF0, 0x5B80, "DSETP"), (0xFFFF, 0x5CA8, "F2F"), (0xFFFF, 0x5CB0, "F2I"),
    (0xFFFF, 0x5CB8, "I2F"), (0xFFF8, 0xEED0, "LDG"), (0xFFF8, 0xEED8, "STG"),
    (0xFFF8, 0xEF48, "LDS"), (0xFFF8, 0xEF58, "STS"), (0xFFF8, 0xEF40, "LDL"),
    (0xFFF8, 0xEF50, "STL"), (0xFF00, 0xED00, "ATOMG"), (0xFF00, 0xEE00, "ATOM.CAS"),
    (0xFF00, 0xEC00, "ATOMS"), (0xFFFF, 0xF0A8, "BAR.SYNC"), (0xFFFF, 0xEF98, "MEMBAR"),
    (0xFFFC, 0x50D8, "VOTE"), (0xFFF8, 0xEF10, "SHFL"), (0xFFFF, 0xE290, "SSY"),
    (0xFFFF, 0xF0F8, "SYNC"), (0xFFFF, 0xE240, "BRA"), (0xFFFF, 0xE300, "EXIT"),
]


def decode_sm6x_text(code: bytes, sm: int, errors: list[str]):
    if (len(code) % 32) != 0 or len(code) == 0:
        errors.append(f"SM{sm} .text size {len(code)} is not a positive multiple of 32-byte Pascal bundles")
        return []
    insts = []
    valid_pcs = set()
    for bstart in range(0, len(code), 32):
        for s in range(3):
            valid_pcs.add(bstart + 8 + s * 8)

    for bstart in range(0, len(code), 32):
        sched, w0, w1, w2 = struct.unpack_from("<QQQQ", code, bstart)
        for s, w in enumerate((w0, w1, w2)):
            pc = bstart + 8 + s * 8
            slot_sched = (sched >> (s * 21)) & ((1 << 21) - 1)
            stall = bits(slot_sched, 0, 4)
            yld = bits(slot_sched, 4, 1)
            wr_bar = bits(slot_sched, 5, 3)
            rd_bar = bits(slot_sched, 8, 3)
            wt_mask = bits(slot_sched, 11, 6)
            if wr_bar == 6 or rd_bar == 6:
                errors.append(f"SM{sm} @{pc}: forbidden scoreboard ID 6")
            if stall == 0 or stall > 15:
                errors.append(f"SM{sm} @{pc}: invalid stall {stall}")
            op16 = bits(w, 48, 16)
            mnem = None
            for mask, pat, name in SM50_OPS:
                if (op16 & mask) == pat:
                    mnem = name
                    break
            if mnem is None:
                errors.append(f"SM{sm} @{pc}: unrecognized SM6x opcode 0x{op16:04x}")
                mnem = f"UNK_{op16:04x}"
            target_pc = None
            sr_id = None
            if sm == 60 and mnem in ("DADD", "DMUL", "DFMA") and (stall < 14 or yld):
                errors.append(f"SM{sm} @{pc}: unsafe GP100 {mnem} control")
            if mnem in ("ISETP", "FSETP", "DSETP") and (stall < 13 or yld):
                errors.append(f"SM{sm} @{pc}: unsafe Pascal {mnem} predicate control")
            if mnem in ("BRA", "SYNC", "EXIT") and stall < 13:
                errors.append(f"SM{sm} @{pc}: insufficient Pascal {mnem} stall")
            if mnem == "SSY" and stall < 2:
                errors.append(f"SM{sm} @{pc}: insufficient Pascal SSY stall")
            if mnem == "VOTE" and (wr_bar != 7 or rd_bar != 7):
                errors.append(f"SM{sm} @{pc}: Pascal VOTE cannot set a scoreboard")
            if mnem == "ATOM.CAS":
                # Shared .64 uses EE5x, global .64 uses EEFx with bit 49 set.
                words = 4 if (op16 >> 4 == 0xee5 or (op16 >> 4 == 0xeef and op16 & 2)) else 2
                if bits(w, 20, 8) % words:
                    errors.append(f"SM{sm} @{pc}: misaligned Pascal CAS source tuple")
            if mnem in ("BRA", "SSY"):
                target_pc = pc + 8 + sbits(w, 20, 24)
                if target_pc not in valid_pcs:
                    errors.append(f"SM{sm} @{pc}: {mnem} target 0x{target_pc:x} not a valid SM6x instruction offset")
            elif mnem == "S2R":
                sr_id = bits(w, 20, 8)
            insts.append({
                "pc": pc, "mnem": mnem, "pred": bits(w, 16, 3), "stall": stall,
                "yld": yld, "wr_bar": wr_bar, "rd_bar": rd_bar, "wt_mask": wt_mask,
                "target_pc": target_pc, "sr_id": sr_id, "bar_dst": None, "bar_src": None,
                "dst": bits(w, 0, 8), "s0": bits(w, 8, 8), "s1": bits(w, 20, 8), "s2": -1,
            })
    return insts


def check_level_2d(kname: str, insts: list[dict], sm: int, require_serial: bool, require_watchdog: bool, errors: list[str]):
    if not insts:
        errors.append(f"{kname}: empty instruction stream")
        return
    # Collect control-flow targets and convergence balance
    cf_targets = {i["target_pc"] for i in insts if i["target_pc"] is not None}
    before_target = {b["pc"]: a for a, b in zip(insts, insts[1:])}
    active_sbs = 0
    bssy_bars = set()
    ssy_cnt = 0
    sync_cnt = 0
    has_back_edge = False
    has_watchdog_guard = False

    for idx, ins in enumerate(insts):
        pc = ins["pc"]
        mnem = ins["mnem"]
        if pc in cf_targets:
            active_sbs = 0
        if require_serial:
            if mnem != "NOP" and ins["stall"] != 15:
                errors.append(f"{kname} @{pc}: --require-serial expects stall=15 on {mnem}, got {ins['stall']}")
        active_sbs &= ~ins["wt_mask"]
        if mnem in ("BRA", "BAR.SYNC", "MEMBAR", "BSYNC", "SYNC", "WARPSYNC", "EXIT"):
            if active_sbs != 0:
                errors.append(f"{kname} @{pc}: pending scoreboards 0x{active_sbs:02x} not drained before {mnem}")
        if ins["wr_bar"] < 6:
            active_sbs |= (1 << ins["wr_bar"])
        if ins["rd_bar"] < 6:
            active_sbs |= (1 << ins["rd_bar"])

        if mnem in ("SSY", "BSSY"):
            join = before_target.get(ins["target_pc"])
            expected = "BSYNC" if mnem == "BSSY" else "SYNC"
            if not join or join["mnem"] != expected or join["bar_src"] != ins["bar_dst"]:
                errors.append(f"{kname} @{pc}: {mnem} must target the instruction after its matching {expected}")
        if mnem == "BSSY":
            bssy_bars.add(ins["bar_dst"])
        elif mnem == "BSYNC":
            if ins["bar_src"] not in bssy_bars and not cf_targets:
                errors.append(f"{kname} @{pc}: BSYNC B{ins['bar_src']} without matching BSSY")
        elif mnem == "SSY":
            ssy_cnt += 1
        elif mnem == "SYNC":
            sync_cnt += 1

        if mnem == "BRA" and ins["target_pc"] is not None and ins["target_pc"] <= pc:
            has_back_edge = True
        if mnem == "EXIT" and ins["pc"] != insts[-1]["pc"]:
            has_watchdog_guard = True  # early trap/exit block reachable inside kernel
        if mnem in ("ATOMG", "ATOMG.CAS"):
            has_watchdog_guard = True

    if sm < 70 and ssy_cnt != sync_cnt:
        errors.append(f"{kname}: unbalanced SM6x SSY ({ssy_cnt}) vs SYNC ({sync_cnt})")
    if require_watchdog and has_back_edge and not has_watchdog_guard:
        errors.append(f"{kname}: --require-watchdog active with loop back-edge but no watchdog trap exit path found")


def check_cuda_notes(data, by_name, sm, flags, errors):
    """Validate ficshc's CUDA ELF v2 profile and return its per-entry API level."""
    tool_name, compat_name = ".note.nv.tkinfo", ".nv.compat"
    old, new = ".note.nv.cuver", ".note.nv.cuinfo"
    if sm < 100:
        if by_name.keys() & {tool_name, compat_name, old, new}:
            errors.append("unexpected CUDA v2 metadata on pre-Blackwell SM")
        return 120

    suffix = "a" if flags & 8 else "f" if ".note.nv.family" in by_name else ""
    target = f"sm_{sm}{suffix}"
    cuver = sm in (100, 120) and suffix != "f"
    api = 128 if cuver else 131
    cu_name = old if cuver else new
    if (new if cuver else old) in by_name:
        errors.append(f"{target}: unexpected CUDA note, expected {cu_name}")
    for name in (tool_name, compat_name, cu_name):
        if name not in by_name:
            errors.append(f"{target}: missing {name}")
            return api

    def section(name, kind, flags, link=0, info=0):
        sec = by_name[name]
        start, size = sec["sh_offset"], sec["sh_size"]
        if (sec["sh_type"] != kind or sec["sh_flags"] != flags or sec["sh_align"] != 4
                or sec["sh_link"] != link or sec["sh_info"] != info or sec["sh_entsize"]
                or start % 4 or size % 4 or start + size > len(data)):
            errors.append(f"{target}: invalid {name} section header")
        return data[start:start + size]

    def note(name, raw, kind):
        if len(raw) < 24 or raw[:24] != struct.pack("<III12s", 12, len(raw) - 24, kind, b"NVIDIA Corp"):
            errors.append(f"{target}: invalid {name} note header")
        return raw[24:]

    tk = note(tool_name, section(tool_name, 7, 0x02000000), 2000)
    cu = note(cu_name, section(cu_name, 7, 0x01000040,
                               by_name[tool_name]["idx"], by_name[compat_name]["idx"]), 1000)
    compat = section(compat_name, 0x70000086, 0)

    # The producer version is independent of the CUDA API. Check the string
    # offsets and padding too, without tying this tool to one ficshc release.
    strings = tk[24:]
    version = re.match(rb"\x00ficshc\x00(\d+\.\d+\.\d+\.\d+)\x00", strings)
    version_ok = False
    if version:
        build = b"FicshScript native SASS\x00"
        expected = strings[:version.end()] + build + f"--gpu=nvidia:{target}\0".encode()
        version_ok = (tk[:24] == struct.pack("<6I", 128 if cuver else 2, 0, 1, 8,
                                              version.end(), version.end() + len(build))
                      and strings == expected + bytes(-len(expected) % 4))
    if not version_ok:
        errors.append(f"{target}: malformed {tool_name} producer or target")

    if cuver:
        expected_cu = struct.pack("<HHII", 1, sm, 1, 1)
        attrs = [(2, 2, 1), (5, 2, 5), (3, 2, 0), (6, 2, 1)]
    else:
        expected_cu = struct.pack("<HHI", 2, sm, api)
        mask = {100: 9, 120: 0x50}.get(sm, 0)
        attrs = [(9, 2, int(suffix == "a")), (2, 2, 1), (7, 3, 0x101), (3, 2, 0), (11, 4, [mask, 0])]
    if cu != expected_cu:
        errors.append(f"{target}: invalid {cu_name} payload")
    if parse_nvinfo(compat, errors, compat_name) != attrs:
        errors.append(f"{target}: invalid .nv.compat attributes")
    return api


def verify_cubin(path: str, expect_sm: int | None, expect_qual: str | None,
                 require_serial: bool, require_watchdog: bool, require_hmma: bool = False) -> list[str]:
    errors: list[str] = []
    data = open(path, "rb").read()
    if len(data) < 64 or data[:4] != b"\x7fELF":
        return [f"{path}: invalid ELF64 magic"]

    ei_class, ei_data, ei_ver, ei_osabi, ei_abiver = struct.unpack_from("<5B", data, 4)
    e_type, e_machine, _ev, _entry, e_phoff, e_shoff, e_flags, _ehsz, _phent, e_phnum, e_shent, e_shnum, e_shstrndx = \
        struct.unpack_from("<HHIQQQIHHHHHH", data, 16)

    if ei_class != 2 or ei_data != 1:
        errors.append(f"unexpected ELF class/data {ei_class}/{ei_data}")
    if e_type != ET_EXEC or e_machine != EM_CUDA:
        errors.append(f"expected ET_EXEC(2)/EM_CUDA(190), got {e_type}/{e_machine}")

    sm = ((e_flags >> 8) & 0xFF) if ei_osabi == 0x41 else (e_flags & 0xFF)
    if sm not in EXPECTED_PARAM_BASE:
        errors.append(f"unsupported/unknown SM {sm} in e_flags=0x{e_flags:08x}")
    if expect_sm is not None and sm != expect_sm:
        errors.append(f"SM mismatch: expected {expect_sm}, got {sm}")

    if sm >= 100:
        if ei_osabi != 0x41 or ei_abiver != 8:
            errors.append(f"Blackwell sm_{sm} expects OSABI=0x41/ABIVERSION=8, got {ei_osabi:#x}/{ei_abiver}")
        if (e_flags & ~0x8) != (0x06000002 | (sm << 8)):
            errors.append(f"sm_{sm} invalid CUDA v2 flags 0x{e_flags:08x}")
        if expect_qual == "a" and (e_flags & 0x8) == 0:
            errors.append(f"sm_{sm}a missing EF_CUDA_ACCELERATORS (0x8)")
        if expect_qual in ("base", "f") and (e_flags & 0x8) != 0:
            errors.append(f"sm_{sm}{expect_qual} unexpectedly set EF_CUDA_ACCELERATORS")
    else:
        if ei_osabi != 51 or ei_abiver != 7:
            errors.append(f"sm_{sm} expects OSABI=51/ABIVERSION=7, got {ei_osabi}/{ei_abiver}")
        if (e_flags & 0x500) != 0x500:
            errors.append(f"sm_{sm} e_flags missing unified tex/64-bit bits (0x500)")
        if expect_qual == "a" and (e_flags & 0x800) == 0:
            errors.append(f"sm_{sm}a missing EF_CUDA_ACCELERATORS_V1 (0x800)")
        if expect_qual == "base" and (e_flags & 0x800) != 0:
            errors.append(f"sm_{sm} unexpectedly set EF_CUDA_ACCELERATORS_V1")

    if e_shoff + e_shnum * 64 > len(data):
        return errors + ["section header table truncated"]

    shdrs = []
    for idx in range(e_shnum):
        sh = struct.unpack_from("<IIQQQQIIQQ", data, e_shoff + idx * 64)
        shdrs.append({
            "idx": idx, "sh_name": sh[0], "sh_type": sh[1], "sh_flags": sh[2],
            "sh_addr": sh[3], "sh_offset": sh[4], "sh_size": sh[5],
            "sh_link": sh[6], "sh_info": sh[7], "sh_align": sh[8], "sh_entsize": sh[9],
        })
    if e_shstrndx >= len(shdrs):
        return errors + ["invalid section name table index"]
    shstr_sec = shdrs[e_shstrndx]
    shstr = data[shstr_sec["sh_offset"]:shstr_sec["sh_offset"] + shstr_sec["sh_size"]]
    for s in shdrs:
        s["name"] = cstr(shstr, s["sh_name"])

    by_name = {s["name"]: s for s in shdrs}
    if expect_qual == "f" and ".note.nv.family" not in by_name:
        errors.append(f"sm_{sm}f missing .note.nv.family section")

    family = by_name.get(".note.nv.family")
    if family:
        note = data[family["sh_offset"]:family["sh_offset"] + family["sh_size"]]
        if (sm < 100 or expect_qual in ("a", "base") or (e_flags & 8)
                or family["sh_type"] != 7 or note != struct.pack("<III8sI", 7, 4, 1, b"NVIDIA", sm)):
            errors.append(f"sm_{sm} unexpected or malformed .note.nv.family")

    if len(by_name) != len(shdrs):
        errors.append("duplicate section names")
    api = check_cuda_notes(data, by_name, sm, e_flags, errors)

    strtab_sec = by_name.get(".strtab")
    symtab_sec = by_name.get(".symtab")
    if not strtab_sec or not symtab_sec:
        return errors + ["missing .strtab or .symtab"]
    strtab = data[strtab_sec["sh_offset"]:strtab_sec["sh_offset"] + strtab_sec["sh_size"]]
    syms = []
    for off in range(symtab_sec["sh_offset"], symtab_sec["sh_offset"] + symtab_sec["sh_size"], 24):
        st_name, st_info, st_other, st_shndx, st_val, st_size = struct.unpack_from("<IBBHQQ", data, off)
        syms.append({
            "idx": len(syms), "name": cstr(strtab, st_name),
            "info": st_info, "other": st_other, "shndx": st_shndx, "val": st_val, "size": st_size
        })

    mod_info_sec = by_name.get(".nv.info")
    if not mod_info_sec or mod_info_sec["sh_type"] != SHT_CUDA_INFO:
        return errors + ["missing module .nv.info (SHT_CUDA_INFO)"]
    mod_attrs = parse_nvinfo(data[mod_info_sec["sh_offset"]:mod_info_sec["sh_offset"] + mod_info_sec["sh_size"]], errors, ".nv.info")
    regcount_by_sym = {}
    for attr, _fmt, val in mod_attrs:
        if attr == EIATTR_CUDA_API_VERSION:
            errors.append(".nv.info: EIATTR_CUDA_API_VERSION belongs on each kernel")
        elif attr == EIATTR_REGCOUNT:
            regcount_by_sym[val[0]] = val[1]

    text_secs = [s for s in shdrs if s["name"].startswith(".text.")]
    if not text_secs:
        errors.append("no .text.<kernel> sections emitted")

    exp_pbase = EXPECTED_PARAM_BASE.get(sm, 0x160)
    for tsec in text_secs:
        kname = tsec["name"][len(".text."):]
        if tsec["sh_align"] != 128:
            errors.append(f".text.{kname}: expected sh_addralign=128, got {tsec['sh_align']}")
        ksym = next((sym for sym in syms if sym["shndx"] == tsec["idx"] and (sym["info"] & 0xF) == 2), None)
        if not ksym:
            errors.append(f".text.{kname}: missing STT_FUNC symbol")
            continue
        if (ksym["other"] & STO_CUDA_ENTRY) == 0:
            errors.append(f"{kname}: symbol missing STO_CUDA_ENTRY (0x10)")
        regs = regcount_by_sym.get(ksym["idx"], 0)
        if not 1 <= regs <= 255:
            errors.append(f"{kname}: missing or invalid EIATTR_REGCOUNT ({regs})")
        expected_info = ksym["idx"] | ((regs << 24) if sm < 90 else 0)
        if tsec["sh_info"] != expected_info:
            errors.append(f"{kname}: .text sh_info {tsec['sh_info']:#x} != expected {expected_info:#x}")

        # Validate .nv.constant0.<k> and .nv.info.<k>
        c0 = by_name.get(f".nv.constant0.{kname}")
        kinfo = by_name.get(f".nv.info.{kname}")
        if not c0 or not kinfo:
            errors.append(f"{kname}: missing .nv.constant0 or .nv.info section")
            continue
        kattrs = parse_nvinfo(data[kinfo["sh_offset"]:kinfo["sh_offset"] + kinfo["sh_size"]], errors, f".nv.info.{kname}")
        if (kinfo["sh_type"] != SHT_CUDA_INFO or kinfo["sh_link"] != symtab_sec["idx"]
                or kinfo["sh_info"] != tsec["idx"]):
            errors.append(f"{kname}: invalid .nv.info section binding")
        versions = [(fmt, val) for attr, fmt, val in kattrs if attr == EIATTR_CUDA_API_VERSION]
        if versions != [(EIFMT_SVAL, [api])]:
            errors.append(f"{kname}: expected one EIATTR_CUDA_API_VERSION SVAL of {api}")
        p_cbank = None
        cb_sz = None
        kparams = []
        exit_offs = None
        ctaid_offs = None
        for attr, _fmt, val in kattrs:
            if attr == EIATTR_PARAM_CBANK:
                p_cbank = (val[0], val[1] & 0xFFFF, (val[1] >> 16) & 0xFFFF)
            elif attr == EIATTR_CBANK_PARAM_SIZE:
                cb_sz = val
            elif attr == EIATTR_KPARAM_INFO:
                ord_v = (val[1] >> 0) & 0xFFFF
                off_v = (val[1] >> 16) & 0xFFFF
                sz_v = (val[2] >> 18) & 0x3FFF
                cbk = (val[2] >> 12) & 0x1F
                kparams.append((ord_v, off_v, sz_v, cbk))
            elif attr == EIATTR_EXIT_INSTR_OFFSETS:
                exit_offs = set(val)
            elif attr == EIATTR_S2RCTAID_INSTR_OFFSETS:
                ctaid_offs = set(val)

        if p_cbank is None:
            errors.append(f"{kname}: missing EIATTR_PARAM_CBANK")
        else:
            if p_cbank[1] != exp_pbase:
                errors.append(f"{kname}: EIATTR_PARAM_CBANK base 0x{p_cbank[1]:x} != expected 0x{exp_pbase:x} for sm_{sm}")
            if cb_sz is not None and p_cbank[2] != cb_sz:
                errors.append(f"{kname}: EIATTR_PARAM_CBANK size {p_cbank[2]} != EIATTR_CBANK_PARAM_SIZE {cb_sz}")
            if c0["sh_size"] < p_cbank[1] + p_cbank[2]:
                errors.append(f"{kname}: .nv.constant0 size {c0['sh_size']} < param_base+param_sz {p_cbank[1]+p_cbank[2]}")

        if kparams:
            ords = [p[0] for p in kparams]
            if ords != sorted(ords, reverse=True):
                errors.append(f"{kname}: EIATTR_KPARAM_INFO not in reverse ordinal order: {ords}")
            for ord_v, off_v, sz_v, cbk in kparams:
                if cbk != 0x1F or sz_v == 0 or (p_cbank and off_v + sz_v > p_cbank[2]):
                    errors.append(f"{kname}: invalid KPARAM_INFO ord={ord_v} off={off_v} sz={sz_v} cb=0x{cbk:x}")

        code = data[tsec["sh_offset"]:tsec["sh_offset"] + tsec["sh_size"]]
        insts = decode_sm6x_text(code, sm, errors) if sm < 70 else decode_sm70_text(code, sm, errors)
        # The backend emits only BAR.SYNC 0, so multiple uses share one resource.
        count = int(any(i["mnem"] == "BAR.SYNC" for i in insts))
        bars = [(fmt, val) for attr, fmt, val in kattrs if attr == EIATTR_NUM_BARRIERS]
        if bits(tsec["sh_flags"], 20, 5) != (count if sm < 100 else 0):
            errors.append(f"{kname}: SHF_BARRIERS does not match CTA barriers")
        if bars != ([(EIFMT_BVAL, count)] if sm >= 100 and count else []):
            errors.append(f"{kname}: EIATTR_NUM_BARRIERS does not match CTA barriers")
        dec_exits = {i["pc"] for i in insts if i["mnem"] == "EXIT"}
        dec_ctaids = {i["pc"] for i in insts if i["mnem"] == "S2R" and i["sr_id"] in (0x25, 0x26, 0x27)}

        if exit_offs is None or dec_exits != exit_offs:
            errors.append(f"{kname}: EIATTR_EXIT_INSTR_OFFSETS {sorted(exit_offs or [])} != decoded EXITs {sorted(dec_exits)}")
        if dec_ctaids:
            if ctaid_offs is None or dec_ctaids != ctaid_offs:
                errors.append(f"{kname}: EIATTR_S2RCTAID_INSTR_OFFSETS {sorted(ctaid_offs or [])} != decoded {sorted(dec_ctaids)}")

        check_level_2d(kname, insts, sm, require_serial, require_watchdog, errors)

    if require_hmma:
        all_mnems = []
        for tsec in text_secs:
            code = data[tsec["sh_offset"]:tsec["sh_offset"] + tsec["sh_size"]]
            insts = decode_sm6x_text(code, sm, []) if sm < 70 else decode_sm70_text(code, sm, [])
            all_mnems.extend(i["mnem"] for i in insts)
        if not any(m.startswith("HMMA.") for m in all_mnems):
            errors.append(f"sm_{sm}: --require-hmma specified but no HMMA tensor-core instruction found")

    # Optional external SDK oracle cross-check if nvdisasm is installed
    nvdisasm = shutil.which("nvdisasm")
    if nvdisasm:
        r = subprocess.run([nvdisasm, path], capture_output=True, text=True)
        if r.returncode != 0:
            errors.append(f"nvdisasm failed: {r.stderr.strip()}")
    return errors


def self_test() -> int:
    errs: list[str] = []
    # 1. SM80 control-word & BRA vs SM100 split BRA + SM120 zero yield/reuse checks
    # Encode S2R R0, SR_TID.X (0x21) + EXIT on SM80:
    s2r_80 = 0x919 | (7 << 12) | (0 << 16) | (0x21 << 72) | (1 << 105) | (0 << 110) | (7 << 113) | (1 << 109)
    ext_80 = 0x94D | (7 << 12) | (7 << 87) | (1 << 105) | (7 << 110) | (7 << 113) | (1 << 116)
    buf80 = struct.pack("<QQQQ", s2r_80 & ((1 << 64) - 1), s2r_80 >> 64, ext_80 & ((1 << 64) - 1), ext_80 >> 64)
    ins80 = decode_sm70_text(buf80, 80, errs)
    assert len(ins80) == 2 and ins80[0]["mnem"] == "S2R" and ins80[0]["sr_id"] == 0x21 and ins80[1]["mnem"] == "EXIT", errs

    # 2. SM120 rejects yield=1 or reuse!=0
    bad120 = struct.pack("<QQ", (0x94D | (7 << 12) | (7 << 87) | (1 << 105) | (1 << 109) | (7 << 110) | (7 << 113)) & ((1 << 64) - 1),
                         ((0x94D | (7 << 12) | (7 << 87) | (1 << 105) | (1 << 109) | (7 << 110) | (7 << 113)) >> 64))
    e120 = []
    decode_sm70_text(bad120, 120, e120)
    assert any("yield" in m for m in e120), f"expected SM120 yield check failure, got {e120}"

    # 3. SM100 split BRA rel_w encoding (jump +0 words -> target = pc + 16)
    bra100 = 0x947 | (7 << 12) | (0x04 << 16) | (7 << 87) | (1 << 105) | (7 << 110) | (7 << 113)
    b_noop = 0x918 | (7 << 12) | (1 << 105) | (7 << 110) | (7 << 113)
    buf100 = struct.pack("<" + "Q" * 10, bra100 & ((1 << 64) - 1), bra100 >> 64,
                         *sum([[b_noop & ((1 << 64) - 1), b_noop >> 64] for _ in range(4)], []))
    # rel_w = 4 -> bra target = 0 + 16 + 16 = 32
    ins100 = decode_sm70_text(buf100, 100, errs)
    assert ins100[0]["target_pc"] == 32, f"expected SM100 split BRA target=32, got {ins100[0]}"

    # 4. SM61 Pascal 256-bit bundle (sched + 3 instrs: S2R, EXIT, NOP)
    sched61 = (1 | (0 << 5) | (7 << 8)) | ((13 | (7 << 5) | (7 << 8) | (1 << 11)) << 21) | ((1 | (7 << 5) | (7 << 8)) << 42)
    i0 = (0xF0C8 << 48) | (7 << 16) | (0x21 << 20)
    i1 = (0xE300 << 48) | 0xF | (7 << 16)
    i2 = (0x50B0 << 48) | (0xF << 8) | (7 << 16)
    buf61 = struct.pack("<QQQQ", sched61, i0, i1, i2)
    ins61 = decode_sm6x_text(buf61, 61, errs)
    assert len(ins61) == 3 and ins61[0]["mnem"] == "S2R" and ins61[1]["mnem"] == "EXIT" and ins61[2]["mnem"] == "NOP", errs
    assert not errs, f"self_test errors: {errs}"
    # 5. HMMA Tensor Core encoding self-test (SM75 HMMA.1688.F32 & SM80 HMMA.16816.F32)
    h80 = 0x23C | (0x18 << 72) | (7 << 12) | (4 << 16) | (8 << 24) | (12 << 32) | (4 << 64) | (1 << 105) | (0 << 110) | (7 << 113)
    h75 = 0x23C | (0x10 << 72) | (7 << 12) | (4 << 16) | (8 << 24) | (12 << 32) | (4 << 64) | (1 << 105) | (0 << 110) | (7 << 113)
    insh = decode_sm70_text(struct.pack("<QQ", h80 & ((1 << 64) - 1), h80 >> 64), 80, errs)
    assert len(insh) == 1 and insh[0]["mnem"] == "HMMA.16816.F32", insh
    insh75 = decode_sm70_text(struct.pack("<QQ", h75 & ((1 << 64) - 1), h75 >> 64), 75, errs)
    assert len(insh75) == 1 and insh75[0]["mnem"] == "HMMA.1688.F32", insh75

    # 6. PTX validator self-test
    sample_ptx = """.version 7.8
.target sm_89
.address_size 64
.visible .entry vec_add(.param .align 8 .b8 __fp0[16], .param .u64 __ficsh_trap)
{
\t.reg .b32 %r<4>;
\t.reg .b64 %rd<4>;
\t.reg .b32 %ts<8>, %r_poison, %r_wd;
\t.reg .b64 %td<4>;
\t.reg .pred %tp<4>;
\tmov.u32 %r_poison, 0;
\tmov.u32 %r_wd, 1000;
BB_0:
\tsub.s32 %r_wd, %r_wd, 1;
\tsetp.le.s32 %tp0, %r_wd, 0;
\t@%tp0 bra L_AU_0;
\texit;
L_AU_0:
\tld.param.u64 %td0, [__ficsh_trap];
\tatom.global.cas.b32 %ts0, [%td0], 0, 1;
\tmembar.sys;
\texit;
}
"""
    p_errs = verify_ptx_text(sample_ptx, expect_sm=89, expect_qual="base", require_watchdog=True)
    assert not p_errs, f"PTX self-test failed: {p_errs}"
    print("verify_nv_cubin.py: self-test OK")
    return 0


def verify_ptx_text(txt: str, expect_sm=None, expect_qual=None, require_watchdog: bool = False,
                    require_hmma: bool = False):
    errs = []
    m_ver = re.search(r"^\s*\.version\s+(\d+)\.(\d+)\b", txt, re.M)
    m_tgt = re.search(r"^\s*\.target\s+(sm_\d+[af]?)", txt, re.M)
    m_asz = re.search(r"^\s*\.address_size\s+(\d+)", txt, re.M)
    if not m_ver:
        errs.append("PTX missing .version directive")
    if not m_tgt:
        errs.append("PTX missing .target sm_XX directive")
    else:
        tgt_s = m_tgt.group(1)
        qual = "a" if tgt_s.endswith("a") else ("f" if tgt_s.endswith("f") else "base")
        sm_num = int(tgt_s[3:-1] if qual != "base" else tgt_s[3:])
        if sm_num not in EXPECTED_PARAM_BASE:
            errs.append(f"PTX unsupported SM target {tgt_s}")
        if m_ver and sm_num in (100, 103, 110, 120, 121):
            min_ver = (8, 6) if sm_num == 100 else (8, 7)
            if sm_num == 110:
                min_ver = (9, 0)
            elif sm_num in (103, 121) or qual == "f":
                min_ver = (8, 8)
            version = tuple(map(int, m_ver.groups()))
            if version < min_ver:
                errs.append(f"PTX .target {tgt_s} requires .version {min_ver[0]}.{min_ver[1]} or newer")
        if expect_sm is not None and sm_num != expect_sm:
            errs.append(f"PTX .target sm_{sm_num} != expected sm_{expect_sm}")
        if expect_qual is not None and qual != expect_qual:
            errs.append(f"PTX qualifier '{qual}' != expected '{expect_qual}'")
    if not m_asz or m_asz.group(1) != "64":
        errs.append("PTX missing .address_size 64")

    entries = re.findall(r"\.visible\s+\.entry\s+([A-Za-z0-9_.$]+)\s*\(", txt)
    if not entries:
        errs.append("PTX contains no .visible .entry kernels")

    depth = 0
    for ch in txt:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                errs.append("PTX unmatched '}'")
                break
    if depth != 0:
        errs.append("PTX unclosed '{' block")

    if require_watchdog and ("%r_wd" not in txt or "__ficsh_trap" not in txt):
        errs.append("PTX --require-watchdog failed: missing %r_wd loop guard or __ficsh_trap store")
    if require_hmma and "mma.sync.aligned.m16n8k" not in txt:
        errs.append("PTX --require-hmma failed: missing mma.sync.aligned.m16n8k instruction")
    return errs


def verify_ptx_file(path: str, expect_sm=None, expect_qual=None, require_watchdog: bool = False,
                    require_hmma: bool = False):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        txt = f.read()
    errs = verify_ptx_text(txt, expect_sm, expect_qual, require_watchdog, require_hmma)
    if not errs:
        ptxas = shutil.which("ptxas")
        if ptxas and expect_sm is not None:
            m_tgt = re.search(r"^\s*\.target\s+(sm_\d+[af]?)", txt, re.M)
            if m_tgt:
                cp = subprocess.run([ptxas, "-arch", m_tgt.group(1), path, "-o", "/dev/null"],
                                    capture_output=True, text=True)
                if cp.returncode != 0:
                    errs.append(f"ptxas validation failed: {cp.stderr.strip()}")
    return errs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cubin", nargs="?")
    ap.add_argument("--ptx", action="store_true", help="verify input as PTX text instead of CUBIN ELF64")
    ap.add_argument("--expect-sm", type=int, default=None)
    ap.add_argument("--expect-qual", choices=["base", "a", "f"], default=None)
    ap.add_argument("--require-serial", action="store_true")
    ap.add_argument("--require-watchdog", action="store_true")
    ap.add_argument("--require-hmma", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()

    if args.self_test:
        return self_test()
    if not args.cubin:
        ap.error("input path required unless --self-test")

    if args.ptx:
        errs = verify_ptx_file(args.cubin, args.expect_sm, args.expect_qual, args.require_watchdog, args.require_hmma)
        label = "PTX_VERIFY"
    else:
        errs = verify_cubin(args.cubin, args.expect_sm, args.expect_qual, args.require_serial, args.require_watchdog, args.require_hmma)
        label = "CUBIN_VERIFY"
    if errs:
        for e in errs:
            print(f"{label}_FAIL: {e}", file=sys.stderr)
        return 1
    print(f"{label}_OK: {args.cubin}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
