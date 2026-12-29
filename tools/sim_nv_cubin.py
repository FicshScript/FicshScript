#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Clean-room NVIDIA CUBIN Functional ISA Simulator (Pascal SM 6.x .. Blackwell SM 12.1).

Directly parses ELF64 CUBINs (.text.<kernel>, .nv.constant0.<kernel>, .nv.info.<kernel>,
.nv.shared.<kernel>, .nv.local.<kernel>), decodes raw SM 6.x 256-bit bundles and
SM 7.0..12.1 128-bit SASS instructions, and executes multi-warp CTAs with SIMT
BSSY/BSYNC + SSY/SYNC convergence, BAR.SYNC barriers, bounds-checked global/local/shared
memory, VOTE/SHFL, IDP4, f32/f64 math, and HMMA.1688.F32 / HMMA.16816.F32 Tensor Cores.
"""

import argparse
import math
import os
import struct
import sys

from sim_amd_hsaco import (
    SimError, MemoryFault, SimMemory, fma_ieee, fma_f32_ieee,
    f32_to_u32, u32_to_f32, f64_to_u64, u64_to_f64,
    f16_bits_to_f32, f32_to_f16_bits, i32, i64, i16, i8,
)

ET_EXEC = 2
EM_CUDA = 190
SHT_CUDA_INFO = 0x70000000

EIATTR_PARAM_CBANK = 0x0A04
EIATTR_KPARAM_INFO = 0x1704
EIATTR_CBANK_PARAM_SIZE = 0x1903
EIATTR_EXIT_INSTR_OFFSETS = 0x1C04
EIATTR_REGCOUNT = 0x2F04

EIFMT_NVAL = 1
EIFMT_BVAL = 2
EIFMT_HVAL = 3
EIFMT_SVAL = 4


def bits(w: int, start: int, length: int) -> int:
    return (w >> start) & ((1 << length) - 1)


def sbits(w: int, start: int, length: int) -> int:
    v = bits(w, start, length)
    sign = 1 << (length - 1)
    return v - (1 << length) if (v & sign) else v


def cstr(b: bytes, off: int) -> str:
    end = b.find(b"\x00", off)
    if end < 0:
        end = len(b)
    return b[off:end].decode("ascii", errors="replace")


def parse_nvinfo(raw: bytes):
    attrs = []
    pos = 0
    while pos + 4 <= len(raw):
        fmt, attr_id, hval = struct.unpack_from("<BBH", raw, pos)
        attr = (attr_id << 8) | fmt
        pos += 4
        if fmt == EIFMT_NVAL:
            attrs.append((attr, fmt, 0))
        elif fmt in (EIFMT_BVAL, EIFMT_HVAL):
            attrs.append((attr, fmt, hval))
        elif fmt == EIFMT_SVAL:
            words = list(struct.unpack_from(f"<{hval // 4}I", raw, pos))
            pos += hval
            attrs.append((attr, fmt, words))
        else:
            raise SimError(f"unknown nv.info EIFMT {fmt}")
    return attrs


SM70_ALU_NAMES = {
    0x002: "MOV", 0x007: "SEL", 0x009: "FMNMX", 0x00B: "FSETP",
    0x00C: "ISETP", 0x010: "IADD3", 0x012: "LOP3", 0x019: "SHF",
    0x020: "FMUL", 0x021: "FADD", 0x023: "FFMA", 0x024: "IMAD",
    0x025: "IMAD64", 0x026: "IDP4", 0x028: "DMUL", 0x029: "DADD",
    0x02A: "DSETP", 0x02B: "DFMA", 0x104: "F2F", 0x105: "F2I",
    0x106: "I2F", 0x108: "MUFU", 0x110: "F2F.64", 0x111: "F2I.64",
    0x112: "I2F.64", 0x148: "WARPSYNC",
}

SM70_FULL_NAMES = {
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

SM50_PATTERNS = [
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


def decode_cubin_insts(code: bytes, sm: int):
    insts = []
    if sm < 70:
        if len(code) % 32 != 0:
            raise SimError(f"SM{sm} text len {len(code)} not multiple of 32")
        for b_off in range(0, len(code), 32):
            _sched, w0, w1, w2 = struct.unpack_from("<QQQQ", code, b_off)
            for slot, w in enumerate((w0, w1, w2)):
                pc = b_off + 8 + slot * 8
                op16 = (w >> 48) & 0xFFFF
                mnem = None
                for mask, val, nm in SM50_PATTERNS:
                    if (op16 & mask) == val:
                        mnem = nm
                        break
                if mnem is None:
                    raise SimError(f"SM{sm} @0x{pc:x}: unrecognized op16=0x{op16:04x}")
                if mnem == "ATOM.CAS":
                    words = 4 if (op16 >> 4 == 0xee5 or (op16 >> 4 == 0xeef and op16 & 2)) else 2
                    if bits(w, 20, 8) % words:
                        raise SimError(f"SM{sm} @0x{pc:x}: misaligned Pascal CAS source tuple")
                insts.append({
                    "pc": pc, "size": 8, "mnem": mnem, "w": w,
                    "pred": bits(w, 16, 3), "pred_inv": bits(w, 19, 1),
                    "dst": bits(w, 0, 8), "s0": bits(w, 8, 8), "s1": bits(w, 20, 8), "s2": bits(w, 39, 8),
                })
    else:
        if len(code) % 16 != 0:
            raise SimError(f"SM{sm} text len {len(code)} not multiple of 16")
        for pc in range(0, len(code), 16):
            lo, hi = struct.unpack_from("<QQ", code, pc)
            word = lo | (hi << 64)
            op12 = bits(word, 0, 12)
            op9 = bits(word, 0, 9)
            form = bits(word, 9, 3)
            mnem = SM70_FULL_NAMES.get(op12)
            if op12 == 0x23C:
                mode = bits(word, 72, 8)
                if mode == 0x10 and sm >= 75:
                    mnem = "HMMA.1688.F32"
                elif mode == 0x18 and sm >= 80:
                    mnem = "HMMA.16816.F32"
            if mnem is None and form in (1, 2, 3, 4, 5, 6, 7):
                mnem = SM70_ALU_NAMES.get(op9)
            if mnem is None:
                raise SimError(f"SM{sm} @0x{pc:x}: unrecognized op12=0x{op12:03x}")
            if sm >= 75 and mnem == "LDG" and bits(word, 64, 3):
                raise SimError(f"SM{sm} @0x{pc:x}: LDG has an unexpected predicate operand")
            insts.append({
                "pc": pc, "size": 16, "mnem": mnem, "word": word, "op12": op12, "form": form,
                "pred": bits(word, 12, 3), "pred_inv": bits(word, 15, 1),
                "dst": bits(word, 16, 8), "s0": bits(word, 24, 8), "s1": bits(word, 32, 8), "s2": bits(word, 64, 8),
            })
    return insts


def parse_cubin(path: str):
    data = open(path, "rb").read()
    if len(data) < 64 or data[:4] != b"\x7fELF" or data[4] != 2:
        raise SimError(f"{path}: invalid ELF64")
    ei_osabi = data[7]
    e_type, e_machine, _ev, _ee, _ph, e_shoff, e_flags = struct.unpack_from("<HHIQQQI", data, 16)
    e_shent, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 58)
    if e_type != ET_EXEC or e_machine != EM_CUDA:
        raise SimError(f"{path}: not CUBIN ELF64")
    if ei_osabi == 0x41 and data[8] == 8:
        sm = (e_flags >> 8) & 0xFF
        if sm < 100 or (e_flags & ~8) != (0x06000004 | (sm << 8)):
            raise SimError(f"{path}: invalid Blackwell architecture flags 0x{e_flags:x}")
    elif ei_osabi == 0x33 and data[8] == 7 and (e_flags & 0xFF) < 100:
        sm = e_flags & 0xFF
    else:
        raise SimError(f"{path}: invalid CUDA ELF ABI {ei_osabi:#x}/{data[8]}")

    shdrs = []
    for idx in range(e_shnum):
        sh = struct.unpack_from("<IIQQQQIIQQ", data, e_shoff + idx * e_shent)
        shdrs.append({
            "idx": idx, "sh_name": sh[0], "sh_type": sh[1],
            "sh_offset": sh[4], "sh_size": sh[5],
        })
    shstr = data[shdrs[e_shstrndx]["sh_offset"]:shdrs[e_shstrndx]["sh_offset"] + shdrs[e_shstrndx]["sh_size"]]
    by_name = {}
    for s in shdrs:
        s["name"] = cstr(shstr, s["sh_name"])
        by_name[s["name"]] = s

    kernels = {}
    for s in shdrs:
        if s["name"].startswith(".text."):
            kname = s["name"][6:]
            code = data[s["sh_offset"]:s["sh_offset"] + s["sh_size"]]
            kinfo = by_name.get(f".nv.info.{kname}")
            param_base = 0x140 if sm < 70 else 0x160
            param_size = 0
            if kinfo:
                for attr, _fmt, val in parse_nvinfo(data[kinfo["sh_offset"]:kinfo["sh_offset"] + kinfo["sh_size"]]):
                    if attr == EIATTR_PARAM_CBANK:
                        param_base = val[1] & 0xFFFF
                        param_size = (val[1] >> 16) & 0xFFFF
                    elif attr == EIATTR_CBANK_PARAM_SIZE and param_size == 0:
                        param_size = val & 0xFFFF
            sh_sec = by_name.get(f".nv.shared.{kname}")
            loc_sec = by_name.get(f".nv.local.{kname}")
            insts = decode_cubin_insts(code, sm)
            kernels[kname] = {
                "name": kname, "sm": sm,
                "param_base": param_base, "param_size": param_size,
                "shared_bytes": sh_sec["sh_size"] if sh_sec else 0,
                "local_bytes": loc_sec["sh_size"] if loc_sec else 0,
                "insts": insts,
                "pc_to_idx": {ins["pc"]: idx for idx, ins in enumerate(insts)},
                "end_pc": insts[-1]["pc"] + insts[-1]["size"],
            }
    return sm, kernels


class WarpState:
    def __init__(self, wid: int, sm: int, active_mask: int, kmeta: dict, cbank: bytes,
                 cta_xyz, shared_mem: bytearray, local_mem: list[bytearray],
                 tx_list: list[int], ty_list: list[int], tz_list: list[int]):
        self.wid = wid
        self.sm = sm
        self.kmeta = kmeta
        self.cbank = cbank
        self.cta_xyz = cta_xyz
        self.shared = shared_mem
        self.local = local_mem
        self.tx = tx_list
        self.ty = ty_list
        self.tz = tz_list

        if os.environ.get("FICSH_SIM_NV_POISON", "1") == "1":
            self.gpr = [[0xDEADBEEF if r < 255 else 0 for r in range(256)] for _ in range(32)]  # R255 is RZ (=0)
        else:
            self.gpr = [[0] * 256 for _ in range(32)]  # R255 is RZ (=0)
        self.pred = [[False] * 8 for _ in range(32)]
        for l in range(32):
            self.pred[l][7] = True

        first_pc = kmeta["insts"][0]["pc"]
        self.lane_pc = [first_pc if ((active_mask >> l) & 1) else -1 for l in range(32)]
        self.lane_done = [((active_mask >> l) & 1) == 0 for l in range(32)]
        self.launched = active_mask
        self.lane_cta_bar = [False] * 32
        # BSYNC uses IDs 0..15, WARPSYNC uses 16 + its PC, Pascal SYNC uses the SSY target PC.
        self.lane_bar_wait = [-1] * 32
        self.bar_expected = {}  # convergence ID -> participating lanes
        self.steps = 0

    def rd_gpr(self, l: int, r: int) -> int:
        return 0 if r >= 255 else (self.gpr[l][r] & 0xFFFFFFFF)

    def wr_gpr(self, l: int, r: int, v: int):
        if 0 <= r < 255:
            self.gpr[l][r] = v & 0xFFFFFFFF

    def rd_gpr64(self, l: int, r: int) -> int:
        if r >= 255:
            return 0
        return (self.gpr[l][r] & 0xFFFFFFFF) | ((self.gpr[l][r + 1] & 0xFFFFFFFF) << 32)

    def wr_gpr64(self, l: int, r: int, v: int):
        if 0 <= r < 254:
            self.gpr[l][r] = v & 0xFFFFFFFF
            self.gpr[l][r + 1] = (v >> 32) & 0xFFFFFFFF

    def rd_pred(self, l: int, p: int, inv: int) -> bool:
        b = True if p >= 7 else self.pred[l][p]
        return (not b) if inv else b

    def wr_pred(self, l: int, p: int, val: bool):
        if 0 <= p < 7:
            self.pred[l][p] = bool(val)


def eval_nv_icmp(cmp_op: int, is_s: bool, a: int, b: int) -> bool:
    sa, sb = (i32(a), i32(b)) if is_s else (a & 0xFFFFFFFF, b & 0xFFFFFFFF)
    c = cmp_op & 7
    if c == 0: return False
    if c == 1: return sa < sb
    if c == 2: return sa == sb
    if c == 3: return sa <= sb
    if c == 4: return sa > sb
    if c == 5: return sa != sb
    if c == 6: return sa >= sb
    return True


def eval_nv_fcmp(fcmp: int, a: float, b: float) -> bool:
    unord = (fcmp & 8) != 0
    c = fcmp & 7
    nan = math.isnan(a) or math.isnan(b)
    if nan:
        return unord
    if c == 0: return False
    if c == 1: return a < b
    if c == 2: return a == b
    if c == 3: return a <= b
    if c == 4: return a > b
    if c == 5: return a != b
    if c == 6: return a >= b
    return not nan if not unord else nan


def combine_pset(pset_op: int, val: bool, acc: bool) -> bool:
    if pset_op == 0: return val and acc
    if pset_op == 1: return val or acc
    if pset_op == 2: return val ^ acc
    return val


def eval_mufu(subop: int, fa: float) -> float:
    if subop == 0: return math.cos(fa)
    if subop == 1: return math.sin(fa)
    if subop == 2: return 2.0 ** fa
    if subop == 3: return math.log2(fa) if fa > 0 else math.nan
    if subop == 4: return math.copysign(math.inf, fa) if fa == 0.0 else 1.0 / fa
    if subop in (5, 8):
        if fa < 0 or math.isnan(fa):
            return math.nan
        if fa == 0:
            return math.copysign(math.inf, fa) if subop == 5 else fa
        exact = 1.0 / math.sqrt(fa) if subop == 5 else math.sqrt(fa)
        # Stress the correction steps with the other bracketing f32 (up to
        # one ulp error). This models an estimate, not a specific SM's table.
        u = f32_to_u32(exact)
        rounded = u32_to_f32(u)
        if rounded == exact or os.getenv("FICSH_SIM_NV_TRANS") == "exact":
            return rounded
        return u32_to_f32(u + (1 if rounded < exact else -1))
    raise SimError(f"unsupported MUFU subop {subop}")


def int_to_f32_bits(value):
    """Round an integer to the nearest f32 once (not through f64), ties to even."""
    m, sign = abs(value), (1 << 31) if value < 0 else 0
    drop = max(m.bit_length() - 24, 0)
    q, rest = m >> drop, m & ((1 << drop) - 1)
    if drop and (rest > 1 << (drop - 1) or (rest == 1 << (drop - 1) and q & 1)):
        q += 1
    return sign | f32_to_u32(float(q << drop))


def eval_f2x(mnem: str, dl: int, sl: int, sgn: int, raw_lo: int, raw_hi: int = 0) -> tuple[int, int]:
    # Decode source value based on mnem/sl
    kind = mnem.split(".")[0]
    if kind == "F2F":
        if sl == 1: val = f16_bits_to_f32(raw_lo & 0xFFFF)
        elif sl == 2: val = u32_to_f32(raw_lo)
        else: val = u64_to_f64(raw_lo | (raw_hi << 32))
        # Exercise code that must preserve payloads even on implementations
        # that canonicalize NaNs. Python struct.pack("e") raises on overflow.
        if dl == 1:
            if math.isnan(val): return 0x7FFF, 0
            if abs(val) >= 65520.0: return (0xFC00 if val < 0 else 0x7C00), 0
            return f32_to_f16_bits(val), 0
        if sl == 1 and dl == 2 and math.isnan(val): return 0x7FFFFFFF, 0
        if dl == 2: return f32_to_u32(val), 0
        u = f64_to_u64(val)
        return u & 0xFFFFFFFF, (u >> 32) & 0xFFFFFFFF
    elif kind == "F2I":
        fval = f16_bits_to_f32(raw_lo & 0xFFFF) if sl == 1 else (u32_to_f32(raw_lo) if sl == 2 else u64_to_f64(raw_lo | (raw_hi << 32)))
        iv = 0 if math.isnan(fval) else int(math.trunc(fval))
        if dl == 3:
            u = iv & 0xFFFFFFFFFFFFFFFF
            return u & 0xFFFFFFFF, (u >> 32) & 0xFFFFFFFF
        return iv & 0xFFFFFFFF, 0
    else:  # I2F
        if sl == 3:
            raw64 = raw_lo | (raw_hi << 32)
            whole = i64(raw64) if sgn else (raw64 & 0xFFFFFFFFFFFFFFFF)
        else:
            whole = i32(raw_lo) if sgn else (raw_lo & 0xFFFFFFFF)
        if dl == 2: return int_to_f32_bits(whole), 0
        val = float(whole)
        if dl == 1: return f32_to_f16_bits(val), 0
        u = f64_to_u64(val)
        return u & 0xFFFFFFFF, (u >> 32) & 0xFFFFFFFF


def exec_hmma(w: WarpState, active_lanes: list[int], is_1688: bool, d: int, s0: int, s1: int, s2: int):
    if len(active_lanes) != 32:
        raise SimError(f"HMMA requires a full warp, got {len(active_lanes)} lanes")
    k_dim = 8 if is_1688 else 16
    A = [[0.0] * k_dim for _ in range(16)]
    B = [[0.0] * 8 for _ in range(k_dim)]
    C = [[0.0] * 8 for _ in range(16)]
    for l in range(32):
        grp = l >> 2
        tid4 = l & 3
        k2 = tid4 * 2
        a0 = w.rd_gpr(l, s0); a1 = w.rd_gpr(l, s0 + 1)
        A[grp][k2] = f16_bits_to_f32(a0 & 0xFFFF); A[grp][k2 + 1] = f16_bits_to_f32(a0 >> 16)
        A[grp + 8][k2] = f16_bits_to_f32(a1 & 0xFFFF); A[grp + 8][k2 + 1] = f16_bits_to_f32(a1 >> 16)
        b0 = w.rd_gpr(l, s1)
        B[k2][grp] = f16_bits_to_f32(b0 & 0xFFFF); B[k2 + 1][grp] = f16_bits_to_f32(b0 >> 16)
        if not is_1688:
            a2 = w.rd_gpr(l, s0 + 2); a3 = w.rd_gpr(l, s0 + 3)
            A[grp][k2 + 8] = f16_bits_to_f32(a2 & 0xFFFF); A[grp][k2 + 9] = f16_bits_to_f32(a2 >> 16)
            A[grp + 8][k2 + 8] = f16_bits_to_f32(a3 & 0xFFFF); A[grp + 8][k2 + 9] = f16_bits_to_f32(a3 >> 16)
            b1 = w.rd_gpr(l, s1 + 1)
            B[k2 + 8][grp] = f16_bits_to_f32(b1 & 0xFFFF); B[k2 + 9][grp] = f16_bits_to_f32(b1 >> 16)
        C[grp][k2] = u32_to_f32(w.rd_gpr(l, s2))
        C[grp][k2 + 1] = u32_to_f32(w.rd_gpr(l, s2 + 1))
        C[grp + 8][k2] = u32_to_f32(w.rd_gpr(l, s2 + 2))
        C[grp + 8][k2 + 1] = u32_to_f32(w.rd_gpr(l, s2 + 3))
    for l in active_lanes:
        grp = l >> 2
        tid4 = l & 3
        k2 = tid4 * 2
        coords = ((grp, k2), (grp, k2 + 1), (grp + 8, k2), (grp + 8, k2 + 1))
        for ri, (rr, cc) in enumerate(coords):
            acc = C[rr][cc]
            for kk in range(k_dim):
                acc += A[rr][kk] * B[kk][cc]
            w.wr_gpr(l, d + ri, f32_to_u32(acc))


def read_s2r(w: WarpState, l: int, sr: int) -> int:
    if sr == 0x00: return l
    if sr == 0x21: return w.tx[l]
    if sr == 0x22: return w.ty[l]
    if sr == 0x23: return w.tz[l]
    if sr == 0x25: return w.cta_xyz[0]
    if sr == 0x26: return w.cta_xyz[1]
    if sr == 0x27: return w.cta_xyz[2]
    if sr == 0x38: return 1 << l
    if sr == 0x39: return (1 << l) - 1
    if sr == 0x3A: return (1 << (l + 1)) - 1
    if sr == 0x3B: return (0xFFFFFFFF ^ ((1 << (l + 1)) - 1))
    if sr == 0x3C: return (0xFFFFFFFF ^ ((1 << l) - 1))
    if sr == 0x50: return w.steps & 0xFFFFFFFF
    raise SimError(f"unsupported S2R sr=0x{sr:02x}")


def begin_convergence(w, bid, lanes):
    mask = sum(1 << l for l in lanes)
    if mask:
        participating = w.bar_expected.get(bid, 0)
        if mask & participating:
            raise SimError(f"convergence barrier {bid} re-entered before release")
        w.bar_expected[bid] = participating | mask


def wait_convergence(w, bid, lanes):
    # step_warp advances lane_pc normally. Each blocked lane keeps the PC after its own wait.
    for l in lanes:
        if not (w.bar_expected.get(bid, 0) & (1 << l)):
            raise SimError(f"lane {l} reached convergence barrier {bid} without a matching push")
        w.lane_bar_wait[l] = bid


def step_warp(w: WarpState, mem: SimMemory):
    runnable = [l for l in range(32) if not w.lane_done[l] and not w.lane_cta_bar[l] and w.lane_bar_wait[l] < 0]
    if not runnable:
        return False
    cur_pc = min(w.lane_pc[l] for l in runnable)
    idx = w.kmeta["pc_to_idx"][cur_pc]
    ins = w.kmeta["insts"][idx]
    at_pc = [l for l in runnable if w.lane_pc[l] == cur_pc]
    lanes = [l for l in at_pc if w.rd_pred(l, ins["pred"], ins["pred_inv"])]

    mnem = ins["mnem"]
    d, s0, s1, s2 = ins["dst"], ins["s0"], ins["s1"], ins["s2"]
    nxt_pc = cur_pc + ins["size"]
    if w.sm < 70 and (nxt_pc & 31) == 0:
        nxt_pc += 8
    w.steps += 1
    sm = w.sm
    advance_all = True

    if sm >= 70:
        word = ins["word"]
        form = ins["form"]
        if mnem in ("NOP", "MEMBAR", "ERRBAR", "CGAERRBAR", "CCTL.IVALL"):
            pass
        elif mnem == "WARPSYNC":
            bid = 16 + cur_pc
            w.bar_expected[bid] = bits(word, 32, 32)
            wait_convergence(w, bid, lanes)
        elif mnem == "EXIT":
            for l in lanes:
                w.lane_done[l] = True
            for l in at_pc:
                if l not in lanes:
                    w.lane_pc[l] = nxt_pc
            advance_all = False
        elif mnem == "BAR.SYNC":
            for l in at_pc:
                w.lane_cta_bar[l] = True
                w.lane_pc[l] = nxt_pc
            advance_all = False
        elif mnem == "BSSY":
            begin_convergence(w, bits(word, 16, 4), lanes)
        elif mnem == "BSYNC":
            wait_convergence(w, bits(word, 16, 4), lanes)
        elif mnem == "BRA":
            rel_w = (bits(word, 16, 8) | (sbits(word, 34, 48) << 8)) if sm >= 90 else sbits(word, 34, 48)
            tgt = cur_pc + 16 + (rel_w << 2)
            for l in at_pc:
                w.lane_pc[l] = tgt if l in lanes else nxt_pc
            advance_all = False
        elif mnem == "MOV":
            if form == 4:
                imm = bits(word, 32, 32)
                for l in lanes:
                    w.wr_gpr(l, d, imm)
            else:
                src_r = bits(word, 32, 8)
                for l in lanes:
                    w.wr_gpr(l, d, w.rd_gpr(l, src_r))
        elif mnem == "LDC":
            off = bits(word, 38, 16)
            mt = bits(word, 73, 3)
            nb = 1 if mt <= 1 else (2 if mt <= 3 else (8 if mt == 5 else (16 if mt == 6 else 4)))
            raw = w.cbank[off:off + nb] if off + nb <= len(w.cbank) else b"\x00" * nb
            val = int.from_bytes(raw, "little")
            if mt == 1: val = i8(val) & 0xFFFFFFFF
            elif mt == 3: val = i16(val) & 0xFFFFFFFF
            for l in lanes:
                if nb <= 4: w.wr_gpr(l, d, val)
                else:
                    for j in range(nb // 4): w.wr_gpr(l, d + j, (val >> (32 * j)) & 0xFFFFFFFF)
        elif mnem == "S2R":
            sr = bits(word, 72, 8)
            for l in lanes:
                w.wr_gpr(l, d, read_s2r(w, l, sr))
        elif mnem == "IADD3":
            s1_neg = bits(word, 63, 1)
            for l in lanes:
                a, b, c = w.rd_gpr(l, s0), w.rd_gpr(l, s1), w.rd_gpr(l, s2)
                if s1_neg: b = (-i32(b)) & 0xFFFFFFFF
                w.wr_gpr(l, d, (a + b + c) & 0xFFFFFFFF)
        elif mnem in ("IMAD", "IMAD64"):
            sgn = bits(word, 73, 1)
            for l in lanes:
                a = i32(w.rd_gpr(l, s0)) if sgn else w.rd_gpr(l, s0)
                b = i32(w.rd_gpr(l, s1)) if sgn else w.rd_gpr(l, s1)
                if mnem == "IMAD":
                    c = i32(w.rd_gpr(l, s2)) if sgn else w.rd_gpr(l, s2)
                    w.wr_gpr(l, d, (a * b + c) & 0xFFFFFFFF)
                else:
                    c = i64(w.rd_gpr64(l, s2)) if sgn else w.rd_gpr64(l, s2)
                    w.wr_gpr64(l, d, a * b + c)
        elif mnem == "LOP3":
            lut = bits(word, 72, 8)
            for l in lanes:
                a, b, c = w.rd_gpr(l, s0), w.rd_gpr(l, s1), w.rd_gpr(l, s2)
                res = 0
                for bit_i in range(8):
                    if (lut >> bit_i) & 1:
                        ta = a if (bit_i & 4) else (~a & 0xFFFFFFFF)
                        tb = b if (bit_i & 2) else (~b & 0xFFFFFFFF)
                        tc = c if (bit_i & 1) else (~c & 0xFFFFFFFF)
                        res |= (ta & tb & tc)
                w.wr_gpr(l, d, res)
        elif mnem == "SHF":
            dt = bits(word, 73, 2); wrap = bits(word, 75, 1); right = bits(word, 76, 1); hi_out = bits(word, 80, 1)
            is_s = dt in (0, 2)
            for l in lanes:
                lo_v, sh_v, hi_v = w.rd_gpr(l, s0), w.rd_gpr(l, s1), w.rd_gpr(l, s2)
                sh = (sh_v & 31) if wrap else min(sh_v, 64)
                val64 = lo_v | (hi_v << 32)
                if right:
                    r64 = (i64(val64) >> sh) if is_s else (val64 >> sh)
                else:
                    r64 = (val64 << sh) & 0xFFFFFFFFFFFFFFFF
                w.wr_gpr(l, d, (r64 >> 32) & 0xFFFFFFFF if hi_out else r64 & 0xFFFFFFFF)
        elif mnem == "ISETP":
            sgn = bits(word, 73, 1); pset_op = bits(word, 74, 2); cmp_op = bits(word, 76, 3)
            pdst = bits(word, 81, 3); acc_p = bits(word, 87, 3); acc_inv = bits(word, 90, 1)
            for l in lanes:
                c_res = eval_nv_icmp(cmp_op, sgn != 0, w.rd_gpr(l, s0), w.rd_gpr(l, s1))
                acc_v = w.rd_pred(l, acc_p, acc_inv)
                w.wr_pred(l, pdst, combine_pset(pset_op, c_res, acc_v))
        elif mnem == "SEL":
            psrc = bits(word, 87, 3)
            for l in lanes:
                w.wr_gpr(l, d, w.rd_gpr(l, s0) if w.rd_pred(l, psrc, 0) else w.rd_gpr(l, s1))
        elif mnem == "IDP4":
            sgn_a = bits(word, 73, 1); sgn_b = bits(word, 74, 1)
            for l in lanes:
                va, vb, vc = w.rd_gpr(l, s0), w.rd_gpr(l, s1), w.rd_gpr(l, s2)
                acc = i32(vc) if (sgn_a or sgn_b) else vc
                for bi in range(4):
                    xa = i8((va >> (8 * bi)) & 0xFF) if sgn_a else ((va >> (8 * bi)) & 0xFF)
                    xb = i8((vb >> (8 * bi)) & 0xFF) if sgn_b else ((vb >> (8 * bi)) & 0xFF)
                    acc += xa * xb
                w.wr_gpr(l, d, acc & 0xFFFFFFFF)
        elif mnem in ("HMMA.1688.F32", "HMMA.16816.F32"):
            exec_hmma(w, lanes, mnem == "HMMA.1688.F32", d, s0, s1, s2)
        elif mnem in ("FADD", "FMUL", "FFMA", "FMNMX"):
            s1_neg = bits(word, 63, 1); is_max = bits(word, 90, 1)
            for l in lanes:
                fa, fb = u32_to_f32(w.rd_gpr(l, s0)), u32_to_f32(w.rd_gpr(l, s1))
                if mnem == "FADD": r = fa + (-fb if s1_neg else fb)
                elif mnem == "FMUL": r = fa * fb
                elif mnem == "FFMA": r = fma_f32_ieee(fa, fb, u32_to_f32(w.rd_gpr(l, s2)))
                else: r = fb if math.isnan(fa) else (fa if math.isnan(fb) else (max(fa, fb) if is_max else min(fa, fb)))
                w.wr_gpr(l, d, f32_to_u32(r))
        elif mnem == "FSETP":
            fcmp = bits(word, 76, 4); pdst = bits(word, 81, 3)
            for l in lanes:
                w.wr_pred(l, pdst, eval_nv_fcmp(fcmp, u32_to_f32(w.rd_gpr(l, s0)), u32_to_f32(w.rd_gpr(l, s1))))
        elif mnem == "MUFU":
            subop = bits(word, 74, 6); src_r = bits(word, 32, 8)
            for l in lanes:
                w.wr_gpr(l, d, f32_to_u32(eval_mufu(subop, u32_to_f32(w.rd_gpr(l, src_r)))))
        elif mnem in ("DADD", "DMUL", "DFMA"):
            s1_neg = bits(word, 75, 1) if mnem == "DADD" else bits(word, 63, 1)
            for l in lanes:
                fa = u64_to_f64(w.rd_gpr64(l, s0))
                if mnem == "DADD":
                    fb = u64_to_f64(w.rd_gpr64(l, s2))
                    r = fa + (-fb if s1_neg else fb)
                elif mnem == "DMUL":
                    r = fa * u64_to_f64(w.rd_gpr64(l, s1))
                else:
                    fb = u64_to_f64(w.rd_gpr64(l, s1)); fc = u64_to_f64(w.rd_gpr64(l, s2))
                    r = fma_ieee(fa, -fb if s1_neg else fb, fc)
                w.wr_gpr64(l, d, f64_to_u64(r))
        elif mnem == "DSETP":
            fcmp = bits(word, 76, 4); pdst = bits(word, 81, 3)
            for l in lanes:
                w.wr_pred(l, pdst, eval_nv_fcmp(fcmp, u64_to_f64(w.rd_gpr64(l, s0)), u64_to_f64(w.rd_gpr64(l, s1))))
        elif mnem in ("F2F", "F2I", "I2F", "F2F.64", "F2I.64", "I2F.64"):
            src_r = bits(word, 32, 8)
            dl = bits(word, 75, 2); sl = bits(word, 84, 2)
            sgn = bits(word, 72, 1) if "F2I" in mnem else (bits(word, 74, 1) if "I2F" in mnem else 0)
            for l in lanes:
                rlo = w.rd_gpr(l, src_r)
                rhi = w.rd_gpr(l, src_r + 1) if sl == 3 else 0
                out_lo, out_hi = eval_f2x(mnem, dl, sl, sgn, rlo, rhi)
                w.wr_gpr(l, d, out_lo)
                if dl == 3:
                    w.wr_gpr(l, d + 1, out_hi)
        elif mnem in ("LDG", "LDS", "LDL"):
            off = sbits(word, 40, 24); mt = bits(word, 73, 3)
            nb = 1 if mt <= 1 else (2 if mt <= 3 else (8 if mt == 5 else (16 if mt == 6 else 4)))
            sgn = mt in (1, 3)
            for l in lanes:
                if mnem == "LDG":
                    val = mem.read_u(w.rd_gpr64(l, s0) + off, nb)
                else:
                    buf = w.shared if mnem == "LDS" else w.local[l]
                    a = (w.rd_gpr(l, s0) + off) & 0xFFFFFFFF
                    if a + nb > len(buf): raise MemoryFault(f"{mnem} OOB {a}+{nb} (len={len(buf)})")
                    val = int.from_bytes(buf[a:a + nb], "little")
                if nb <= 4:
                    if sgn: val = (i8(val) if nb == 1 else i16(val)) & 0xFFFFFFFF
                    w.wr_gpr(l, d, val)
                else:
                    for j in range(nb // 4): w.wr_gpr(l, d + j, (val >> (32 * j)) & 0xFFFFFFFF)
        elif mnem in ("STG", "STS", "STL"):
            off = sbits(word, 40, 24); mt = bits(word, 73, 3)
            nb = 1 if mt <= 1 else (2 if mt <= 3 else (8 if mt == 5 else (16 if mt == 6 else 4)))
            for l in lanes:
                val = 0
                for j in range(max(1, nb // 4)):
                    val |= (w.rd_gpr(l, s1 + j) << (32 * j))
                if mnem == "STG":
                    mem.write_u(w.rd_gpr64(l, s0) + off, nb, val)
                else:
                    buf = w.shared if mnem == "STS" else w.local[l]
                    a = (w.rd_gpr(l, s0) + off) & 0xFFFFFFFF
                    if a + nb > len(buf): raise MemoryFault(f"{mnem} OOB {a}+{nb} (len={len(buf)})")
                    buf[a:a + nb] = (val & ((1 << (8 * nb)) - 1)).to_bytes(nb, "little")
        elif mnem in ("ATOMG", "ATOMG.CAS", "ATOMS", "ATOMS.CAS"):
            is_cas = mnem.endswith(".CAS")
            is_g = mnem.startswith("ATOMG")
            off = sbits(word, 40, 23 if (is_g and not is_cas and sm >= 100) else 24)
            aop = 9 if is_cas else bits(word, 87, 4)
            atype = bits(word, 73, 4 if (is_g and sm >= 90) else 3)
            if is_g and sm >= 90:
                if atype == 5:
                    raise SimError(f"SM{sm}: invalid ATOMG type 5")
                if atype == 3:
                    atype = 5  # normalize Hopper+ S64 to the legacy integer type
            nb = 8 if atype in (2, 5) else 4
            if not is_g and nb == 8 and aop not in (8, 9):
                raise SimError("shared 64-bit arithmetic requires a CAS loop")
            for l in lanes:
                if is_cas:
                    cmpr_v = w.rd_gpr64(l, bits(word, 32, 8)) if nb == 8 else w.rd_gpr(l, bits(word, 32, 8))
                    src_v = w.rd_gpr64(l, bits(word, 64, 8)) if nb == 8 else w.rd_gpr(l, bits(word, 64, 8))
                else:
                    src_v = w.rd_gpr64(l, s1) if nb == 8 else w.rd_gpr(l, s1)
                if is_g:
                    addr = w.rd_gpr64(l, s0) + off
                    old = mem.read_u(addr, nb)
                else:
                    a = (w.rd_gpr(l, s0) + off) & 0xFFFFFFFF
                    if a + nb > len(w.shared): raise MemoryFault(f"{mnem} OOB {a}+{nb}")
                    old = int.from_bytes(w.shared[a:a + nb], "little")
                if is_cas: res = src_v if old == cmpr_v else old
                elif aop == 0: res = old + src_v
                elif aop == 1: res = min(old, src_v, key=lambda x: sbits(x, 0, nb * 8)) if atype in (1, 5) else min(old, src_v)
                elif aop == 2: res = max(old, src_v, key=lambda x: sbits(x, 0, nb * 8)) if atype in (1, 5) else max(old, src_v)
                elif aop == 5: res = old & src_v
                elif aop == 6: res = old | src_v
                elif aop == 7: res = old ^ src_v
                elif aop == 8: res = src_v
                else: raise SimError(f"unsupported atomic aop={aop}")
                if is_g: mem.write_u(addr, nb, res)
                else: w.shared[a:a + nb] = (res & ((1 << (8 * nb)) - 1)).to_bytes(nb, "little")
                if nb == 8: w.wr_gpr64(l, d, old)
                else: w.wr_gpr(l, d, old)
        elif mnem == "VOTE":
            vop = bits(word, 72, 2); pdst = bits(word, 81, 3); psrc = bits(word, 87, 3)
            ballot = 0; any_v = False; all_v = True
            for l in lanes:
                pv = w.rd_pred(l, psrc, 0)
                if pv: ballot |= (1 << l); any_v = True
                else: all_v = False
            pred_res = all_v if vop == 0 else (any_v if vop == 1 else (ballot != 0))
            for l in lanes:
                w.wr_gpr(l, d, ballot)
                w.wr_pred(l, pdst, pred_res)
        elif mnem == "SHFL":
            shop = bits(word, 58, 2); c_val = bits(word, 40, 13)
            lane_imm = (ins["op12"] == 0xF89)
            imm_l = bits(word, 53, 5)
            snap = {l: w.rd_gpr(l, s0) for l in lanes}
            cmax = c_val & 0x1F
            for l in lanes:
                arg = imm_l if lane_imm else (w.rd_gpr(l, bits(word, 32, 8)) & 0x1F)
                if shop == 0: src_l = arg & 0x1F
                elif shop == 1: src_l = l - arg if (l - arg) >= cmax else l
                elif shop == 2: src_l = l + arg if (l + arg) <= cmax else l
                else: src_l = l ^ arg
                if src_l not in snap:
                    raise SimError(f"SHFL lane {l} reads inactive lane {src_l}")
                w.wr_gpr(l, d, snap[src_l])
        else:
            raise SimError(f"SM{sm} unimplemented op {mnem}")

    else:
        # SM 6.x Pascal 64-bit instruction semantics
        w64 = ins["w"]
        if mnem == "NOP" or mnem == "MEMBAR":
            pass
        elif mnem == "EXIT":
            for l in lanes: w.lane_done[l] = True
            for l in at_pc:
                if l not in lanes: w.lane_pc[l] = nxt_pc
            advance_all = False
        elif mnem == "BAR.SYNC":
            for l in at_pc:
                w.lane_cta_bar[l] = True; w.lane_pc[l] = nxt_pc
            advance_all = False
        elif mnem == "SSY":
            tgt = cur_pc + 8 + sbits(w64, 20, 24)
            begin_convergence(w, tgt, lanes)
        elif mnem == "SYNC":
            wait_convergence(w, nxt_pc, lanes)
        elif mnem == "BRA":
            tgt = cur_pc + 8 + sbits(w64, 20, 24)
            for l in at_pc:
                w.lane_pc[l] = tgt if l in lanes else nxt_pc
            advance_all = False
        elif mnem == "MOV":
            for l in lanes: w.wr_gpr(l, d, w.rd_gpr(l, s1))
        elif mnem == "MOV32I":
            imm = bits(w64, 20, 32)
            for l in lanes: w.wr_gpr(l, d, imm)
        elif mnem == "LDC":
            off = bits(w64, 20, 16); mt = bits(w64, 48, 3)
            nb = 1 if mt <= 1 else (2 if mt <= 3 else (8 if mt == 5 else 4))
            raw = w.cbank[off:off + nb] if off + nb <= len(w.cbank) else b"\x00" * nb
            val = int.from_bytes(raw, "little")
            if mt == 1: val = i8(val) & 0xFFFFFFFF
            elif mt == 3: val = i16(val) & 0xFFFFFFFF
            for l in lanes:
                if nb <= 4: w.wr_gpr(l, d, val)
                else: w.wr_gpr64(l, d, val)
        elif mnem == "S2R":
            sr = bits(w64, 20, 8)
            for l in lanes: w.wr_gpr(l, d, read_s2r(w, l, sr))
        elif mnem == "IADD":
            sub = bits(w64, 48, 1)
            for l in lanes:
                a, b = w.rd_gpr(l, s0), w.rd_gpr(l, s1)
                w.wr_gpr(l, d, (a - b if sub else a + b) & 0xFFFFFFFF)
        elif mnem == "XMAD":
            a_shift = 16 * bits(w64, 53, 1)
            b_shift = 16 * bits(w64, 35, 1)
            c_shift = 16 * bits(w64, 51, 1)
            prod_shift = 16 * bits(w64, 36, 1)
            for l in lanes:
                a = (w.rd_gpr(l, s0) >> a_shift) & 0xFFFF
                b = (w.rd_gpr(l, s1) >> b_shift) & 0xFFFF
                c = w.rd_gpr(l, s2) >> c_shift
                w.wr_gpr(l, d, ((a * b << prod_shift) + c) & 0xFFFFFFFF)
        elif mnem == "IADD3.RS":
            for l in lanes:
                carry = (w.rd_gpr(l, s0) + w.rd_gpr(l, s1)) >> 16
                w.wr_gpr(l, d, (carry + w.rd_gpr(l, s2)) & 0xFFFFFFFF)
        elif mnem == "LOP":
            inv_b = bits(w64, 40, 1); lop = bits(w64, 41, 2)
            for l in lanes:
                a, b = w.rd_gpr(l, s0), w.rd_gpr(l, s1)
                if inv_b: b = (~b) & 0xFFFFFFFF
                r = (a & b) if lop == 0 else ((a | b) if lop == 1 else ((a ^ b) if lop == 2 else b))
                w.wr_gpr(l, d, r)
        elif mnem == "SHL":
            for l in lanes: w.wr_gpr(l, d, (w.rd_gpr(l, s0) << (w.rd_gpr(l, s1) & 31)) & 0xFFFFFFFF)
        elif mnem == "SHR":
            is_s = bits(w64, 48, 1)
            for l in lanes:
                a = i32(w.rd_gpr(l, s0)) if is_s else w.rd_gpr(l, s0)
                w.wr_gpr(l, d, (a >> (w.rd_gpr(l, s1) & 31)) & 0xFFFFFFFF)
        elif mnem in ("SHF.L", "SHF.R"):
            for l in lanes:
                sh = w.rd_gpr(l, s1) & 31
                pair = w.rd_gpr(l, s0) | (w.rd_gpr(l, s2) << 32)
                result = pair >> sh if mnem == "SHF.R" else (pair << sh) >> 32
                w.wr_gpr(l, d, result & 0xFFFFFFFF)
        elif mnem == "ISETP":
            pdst = bits(w64, 3, 3); acc_p = bits(w64, 39, 3); acc_inv = bits(w64, 42, 1)
            pset_op = bits(w64, 45, 2); sgn = bits(w64, 48, 1); cmp_op = bits(w64, 49, 3)
            for l in lanes:
                c_res = eval_nv_icmp(cmp_op, sgn != 0, w.rd_gpr(l, s0), w.rd_gpr(l, s1))
                w.wr_pred(l, pdst, combine_pset(pset_op, c_res, w.rd_pred(l, acc_p, acc_inv)))
        elif mnem == "SEL":
            psrc = bits(w64, 39, 3)
            for l in lanes: w.wr_gpr(l, d, w.rd_gpr(l, s0) if w.rd_pred(l, psrc, 0) else w.rd_gpr(l, s1))
        elif mnem in ("FADD", "FMUL", "FFMA", "FMNMX"):
            s1_neg = bits(w64, 45, 1); is_max = bits(w64, 42, 1)
            for l in lanes:
                fa, fb = u32_to_f32(w.rd_gpr(l, s0)), u32_to_f32(w.rd_gpr(l, s1))
                if mnem == "FADD": r = fa + (-fb if s1_neg else fb)
                elif mnem == "FMUL": r = fa * fb
                elif mnem == "FFMA": r = fma_f32_ieee(fa, fb, u32_to_f32(w.rd_gpr(l, s2)))
                else: r = fb if math.isnan(fa) else (fa if math.isnan(fb) else (max(fa, fb) if is_max else min(fa, fb)))
                w.wr_gpr(l, d, f32_to_u32(r))
        elif mnem == "FSETP":
            pdst = bits(w64, 3, 3); fcmp = bits(w64, 48, 4)
            for l in lanes: w.wr_pred(l, pdst, eval_nv_fcmp(fcmp, u32_to_f32(w.rd_gpr(l, s0)), u32_to_f32(w.rd_gpr(l, s1))))
        elif mnem == "MUFU":
            subop = bits(w64, 20, 4)
            for l in lanes: w.wr_gpr(l, d, f32_to_u32(eval_mufu(subop, u32_to_f32(w.rd_gpr(l, s0)))))
        elif mnem in ("DADD", "DMUL", "DFMA"):
            s1_neg = bits(w64, 45, 1) if mnem == "DADD" else (bits(w64, 48, 1) if mnem == "DFMA" else 0)
            for l in lanes:
                fa, fb = u64_to_f64(w.rd_gpr64(l, s0)), u64_to_f64(w.rd_gpr64(l, s1))
                if mnem == "DADD": r = fa + (-fb if s1_neg else fb)
                elif mnem == "DMUL": r = fa * fb
                else: r = fma_ieee(fa, -fb if s1_neg else fb, u64_to_f64(w.rd_gpr64(l, s2)))
                w.wr_gpr64(l, d, f64_to_u64(r))
        elif mnem == "DSETP":
            pdst = bits(w64, 3, 3); fcmp = bits(w64, 48, 4)
            for l in lanes: w.wr_pred(l, pdst, eval_nv_fcmp(fcmp, u64_to_f64(w.rd_gpr64(l, s0)), u64_to_f64(w.rd_gpr64(l, s1))))
        elif mnem in ("F2F", "F2I", "I2F"):
            dl = bits(w64, 8, 2); sl = bits(w64, 10, 2)
            sgn = bits(w64, 12, 1) if mnem == "F2I" else (bits(w64, 13, 1) if mnem == "I2F" else 0)
            for l in lanes:
                out_lo, out_hi = eval_f2x(mnem, dl, sl, sgn, w.rd_gpr(l, s1), w.rd_gpr(l, s1 + 1) if sl == 3 else 0)
                w.wr_gpr(l, d, out_lo)
                if dl == 3: w.wr_gpr(l, d + 1, out_hi)
        elif mnem in ("LDG", "LDS", "LDL"):
            off = sbits(w64, 20, 24); mt = bits(w64, 48, 3)
            nb = 1 if mt <= 1 else (2 if mt <= 3 else (8 if mt == 5 else (16 if mt == 6 else 4)))
            sgn = mt in (1, 3)
            for l in lanes:
                if mnem == "LDG": val = mem.read_u(w.rd_gpr64(l, s0) + off, nb)
                else:
                    buf = w.shared if mnem == "LDS" else w.local[l]
                    a = (w.rd_gpr(l, s0) + off) & 0xFFFFFFFF
                    if a + nb > len(buf): raise MemoryFault(f"{mnem} OOB {a}+{nb}")
                    val = int.from_bytes(buf[a:a + nb], "little")
                if nb <= 4:
                    if sgn: val = (i8(val) if nb == 1 else i16(val)) & 0xFFFFFFFF
                    w.wr_gpr(l, d, val)
                else:
                    for j in range(nb // 4): w.wr_gpr(l, d + j, (val >> (32 * j)) & 0xFFFFFFFF)
        elif mnem in ("STG", "STS", "STL"):
            off = sbits(w64, 20, 24); mt = bits(w64, 48, 3)
            nb = 1 if mt <= 1 else (2 if mt <= 3 else (8 if mt == 5 else (16 if mt == 6 else 4)))
            for l in lanes:
                val = 0
                for j in range(max(1, nb // 4)): val |= (w.rd_gpr(l, d + j) << (32 * j))
                if mnem == "STG": mem.write_u(w.rd_gpr64(l, s0) + off, nb, val)
                else:
                    buf = w.shared if mnem == "STS" else w.local[l]
                    a = (w.rd_gpr(l, s0) + off) & 0xFFFFFFFF
                    if a + nb > len(buf): raise MemoryFault(f"{mnem} OOB {a}+{nb}")
                    buf[a:a + nb] = (val & ((1 << (8 * nb)) - 1)).to_bytes(nb, "little")
        elif mnem in ("ATOMG", "ATOM.CAS", "ATOMS"):
            is_cas = (mnem == "ATOM.CAS"); is_g = (mnem == "ATOMG") or (is_cas and bits(w64, 52, 4) == 15)
            off = 0 if (is_cas and bits(w64, 52, 4) != 15) else (sbits(w64, 28, 20) if is_g else (sbits(w64, 30, 22) << 2))
            if is_cas and not is_g:
                atype = 2 if bits(w64, 52, 4) == 5 else 0
                aop = 9
            elif is_cas:
                atype = 2 if bits(w64, 49, 1) else 0
                aop = 9
            else:
                aop = bits(w64, 52, 4)
                atype = bits(w64, 49, 3) if is_g else bits(w64, 28, 2)
            nb = 8 if atype in (2, 5) else 4
            if not is_g and nb == 8 and aop not in (8, 9):
                raise SimError("shared 64-bit arithmetic requires a CAS loop")
            for l in lanes:
                if is_cas:
                    if nb == 8:
                        cmpr_v = w.rd_gpr64(l, s1); src_v = w.rd_gpr64(l, s1 + 2)
                    else:
                        cmpr_v = w.rd_gpr(l, s1); src_v = w.rd_gpr(l, s1 + 1)
                else:
                    src_v = w.rd_gpr64(l, s1) if nb == 8 else w.rd_gpr(l, s1)
                if is_g:
                    addr = w.rd_gpr64(l, s0) + off
                    old = mem.read_u(addr, nb)
                else:
                    a = (w.rd_gpr(l, s0) + off) & 0xFFFFFFFF
                    if a + nb > len(w.shared): raise MemoryFault(f"{mnem} OOB {a}+{nb}")
                    old = int.from_bytes(w.shared[a:a + nb], "little")
                if is_cas: res = src_v if old == cmpr_v else old
                elif aop == 0: res = old + src_v
                elif aop == 1: res = min(old, src_v, key=lambda x: sbits(x, 0, nb * 8)) if atype in (1, 5) else min(old, src_v)
                elif aop == 2: res = max(old, src_v, key=lambda x: sbits(x, 0, nb * 8)) if atype in (1, 5) else max(old, src_v)
                elif aop == 5: res = old & src_v
                elif aop == 6: res = old | src_v
                elif aop == 7: res = old ^ src_v
                elif aop == 8: res = src_v
                else: raise SimError(f"SM6x unsupported atom aop={aop}")
                if is_g: mem.write_u(addr, nb, res)
                else: w.shared[a:a + nb] = (res & ((1 << (8 * nb)) - 1)).to_bytes(nb, "little")
                if nb == 8: w.wr_gpr64(l, d, old)
                else: w.wr_gpr(l, d, old)
        elif mnem == "VOTE":
            vop = bits(w64, 48, 2); pdst = bits(w64, 45, 3); psrc = bits(w64, 39, 3)
            ballot = 0; any_v = False; all_v = True
            for l in lanes:
                pv = w.rd_pred(l, psrc, 0)
                if pv: ballot |= (1 << l); any_v = True
                else: all_v = False
            pred_res = all_v if vop == 0 else (any_v if vop == 1 else (ballot != 0))
            for l in lanes:
                w.wr_gpr(l, d, ballot); w.wr_pred(l, pdst, pred_res)
        elif mnem == "SHFL":
            shop = bits(w64, 30, 2); c_val = bits(w64, 34, 13)
            lane_imm = bits(w64, 28, 1); imm_l = bits(w64, 20, 5); reg_l = bits(w64, 20, 8)
            snap = {l: w.rd_gpr(l, s0) for l in lanes}
            cmax = c_val & 0x1F
            for l in lanes:
                arg = imm_l if lane_imm else (w.rd_gpr(l, reg_l) & 0x1F)
                if shop == 0: src_l = arg & 0x1F
                elif shop == 1: src_l = l - arg if (l - arg) >= cmax else l
                elif shop == 2: src_l = l + arg if (l + arg) <= cmax else l
                else: src_l = l ^ arg
                if src_l not in snap:
                    raise SimError(f"SHFL lane {l} reads inactive lane {src_l}")
                w.wr_gpr(l, d, snap[src_l])
        else:
            raise SimError(f"SM{sm} unimplemented op {mnem}")

    if advance_all:
        for l in at_pc:
            w.lane_pc[l] = nxt_pc

    # EXIT can release a wait too, including one whose entire participating mask has ended.
    if mnem in ("EXIT", "BSYNC", "SYNC", "WARPSYNC"):
        for bid, mask in list(w.bar_expected.items()):
            if all(w.lane_done[l] or w.lane_bar_wait[l] == bid for l in range(32) if (mask >> l) & 1):
                for l in range(32):
                    if w.lane_bar_wait[l] == bid:
                        w.lane_bar_wait[l] = -1
                del w.bar_expected[bid]
    return True


def run_kernel(cubin_path: str, kernel_name: str, grid: tuple[int, int, int],
               workgroup: tuple[int, int, int], mem: SimMemory, kernarg_bytes: bytes,
               trap_addr: int = 0, implicit_wg_args: bytes | None = None,
               max_steps_per_warp: int = 2_000_000, exit_releases_barrier: bool = False):
    """exit_releases_barrier: a lane that has exited does not hold back BAR.SYNC (the PTX ISA rule for exit, which a
    lane the loop watchdog ends relies on); by default a lane that exits while others wait at the barrier is an error,
    the stricter check for a kernel whose lanes must all reach its barriers (Strategy B traps)."""
    sm, kernels = parse_cubin(cubin_path)
    if kernel_name not in kernels:
        raise SimError(f"kernel '{kernel_name}' not in {cubin_path} (found {list(kernels.keys())})")
    km = kernels[kernel_name]

    # Build constant bank c[0x0]
    pbase = km["param_base"]
    psz = max(km["param_size"], len(kernarg_bytes) + 64)
    cbank = bytearray(pbase + psz + 64)
    # Copy user params + optional trap ptr + optional implicit grid/wg dims
    cbank[pbase:pbase + len(kernarg_bytes)] = kernarg_bytes
    if pbase + len(kernarg_bytes) < len(cbank):
        # Heuristic: append trap_addr and grid/wg dims if space exists in param_size
        pass

    gx, gy, gz = grid
    wx, wy, wz = workgroup
    wg_threads = wx * wy * wz
    num_warps = (wg_threads + 31) // 32
    sh_sz = max(km["shared_bytes"], 4)
    loc_sz = max(km["local_bytes"], 4)

    for cta_z in range(gz):
        for cta_y in range(gy):
            for cta_x in range(gx):
                shared = bytearray(sh_sz)
                warps: list[WarpState] = []
                for wid in range(num_warps):
                    active_mask = 0
                    txs, tys, tzs = [], [], []
                    locs = [bytearray(loc_sz) for _ in range(32)]
                    for lane in range(32):
                        lin = wid * 32 + lane
                        if lin < wg_threads:
                            active_mask |= (1 << lane)
                            txs.append(lin % wx)
                            tys.append((lin // wx) % wy)
                            tzs.append(lin // (wx * wy))
                        else:
                            txs.append(0); tys.append(0); tzs.append(0)
                    warps.append(WarpState(
                        wid, sm, active_mask, km, bytes(cbank), (cta_x, cta_y, cta_z),
                        shared, locs, txs, tys, tzs,
                    ))

                while True:
                    if all(all(w.lane_done) for w in warps):
                        break
                    for w in warps:
                        while True:
                            if all(w.lane_done[l] or w.lane_cta_bar[l] or w.lane_bar_wait[l] >= 0 for l in range(32)):
                                break
                            if w.steps >= max_steps_per_warp:
                                raise SimError(f"{kernel_name} (sm_{sm}) exceeded {max_steps_per_warp} steps without exiting")
                            if not step_warp(w, mem):
                                break
                    if all(all(w.lane_done) for w in warps):
                        break
                    if all(all(w.lane_done[l] or w.lane_cta_bar[l] for l in range(32)) for w in warps):
                        any_done_early = any(any(w.lane_done[l] and ((w.launched >> l) & 1) for l in range(32)) for w in warps)
                        any_bar = any(any(w.lane_cta_bar) for w in warps)
                        if any_done_early and any_bar and not exit_releases_barrier:
                            raise SimError(f"BAR.SYNC deadlock in {kernel_name} (sm_{sm})")
                        for w in warps:
                            w.lane_cta_bar = [False] * 32
                    else:
                        # Release any stuck BSYNC or check deadlock
                        raise SimError(f"SIMT convergence deadlock in {kernel_name} (sm_{sm})")

    return {"sm": sm, "warps_per_cta": num_warps}


def self_test() -> int:
    # 1. Verify HMMA.16816.F32 identity-like warp math directly
    w = WarpState(0, 80, 0xFFFFFFFF, {"insts": [{"pc": 0}], "pc_to_idx": {0: 0}}, b"", (0, 0, 0),
                  bytearray(4), [bytearray(4) for _ in range(32)], [0] * 32, [0] * 32, [0] * 32)
    h1 = f32_to_f16_bits(1.0)
    h2 = f32_to_f16_bits(2.0)
    h3 = f32_to_f16_bits(0.5)
    # Constant A=2.0, B=0.5, C=1.0 -> every entry of D = 1.0 + 16*(2.0*0.5) = 17.0
    p2 = h2 | (h2 << 16)
    p3 = h3 | (h3 << 16)
    f1 = f32_to_u32(1.0)
    for l in range(32):
        for r in range(4):
            w.wr_gpr(l, r, p2)       # A = R0..R3
            w.wr_gpr(l, 8 + r, f1)   # C = R8..R11
        w.wr_gpr(l, 4, p3); w.wr_gpr(l, 5, p3)  # B = R4..R5
    exec_hmma(w, list(range(32)), False, 12, 0, 4, 8)
    for l in range(32):
        for r in range(4):
            assert abs(u32_to_f32(w.rd_gpr(l, 12 + r)) - 17.0) < 1e-4
    try:
        exec_hmma(w, list(range(31)), False, 12, 0, 4, 8)
    except SimError:
        pass
    else:
        raise AssertionError("accepted a partial-warp HMMA")

    # Two lanes wait at different BSYNC PCs on B0. Each resumes at its own successor,
    # and the final participant can satisfy the wait by exiting.
    def op(pc, mnem):
        return dict(pc=pc, size=16, mnem=mnem, word=0, form=0, pred=7, pred_inv=0, dst=0, s0=0, s1=0, s2=0)

    meta = {"insts": [op(0, "BSSY"), op(16, "BSYNC"), op(48, "BSYNC"), op(80, "EXIT")],
            "pc_to_idx": {0: 0, 16: 1, 48: 2, 80: 3}}
    w = WarpState(0, 80, 7, meta, b"", (0, 0, 0), bytearray(4), [bytearray(4) for _ in range(32)],
                  [0] * 32, [0] * 32, [0] * 32)
    mem = SimMemory()
    step_warp(w, mem)
    try:
        begin_convergence(w, 0, [1])
    except SimError:
        pass
    else:
        raise AssertionError("accepted a live barrier re-entry")
    w.lane_pc[1:3] = [48, 80]
    step_warp(w, mem)
    step_warp(w, mem)
    assert w.lane_bar_wait[:3] == [0, 0, -1]
    step_warp(w, mem)
    assert w.lane_pc[:2] == [32, 64] and w.lane_done[2] and w.lane_bar_wait[:3] == [-1] * 3
    try:
        wait_convergence(w, 0, [0])
    except SimError:
        pass
    else:
        raise AssertionError("accepted BSYNC without a matching BSSY")
    print("sim_nv_cubin.py: self-test OK")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return self_test()
    print("Use tools/run_gpu_isa_sim.py or import sim_nv_cubin as a module.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
