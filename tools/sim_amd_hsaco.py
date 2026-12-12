#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Clean-room AMDGPU Functional ISA Simulator for .hsaco code objects.

Supports Wave32 (RDNA 1/2/3/3.5/4, GFX10..GFX12) and Wave64 (CDNA GFX908..950):
  - Parses ELF64 headers, .rodata 64-byte AMDHSA kernel descriptors (<name>.kd),
    and disassembles .text via llvm-objdump --mcpu=<cpu>.
  - Executes multi-wavefront workgroups cooperatively with LDS, per-lane scratch,
    bounds-checked global memory regions, barriers, atomics, subgroups,
    f32/f64 math, and hardware WMMA (RDNA3/4) & MFMA (CDNA2+) instructions.
"""

import argparse
import math
from fractions import Fraction
import os
import re
import struct
import subprocess
import sys

LLVM_OBJDUMP = os.environ.get("LLVM_OBJDUMP", "/opt/rocm/llvm/bin/llvm-objdump")
if not os.path.exists(LLVM_OBJDUMP):
    LLVM_OBJDUMP = "llvm-objdump"

CMT_INST_RE = re.compile(r"^(.*?)//\s*([0-9a-fA-F]+):\s+((?:[0-9a-fA-F]{8}\s*)+)(?:<[^>]+>\s*)?$")
FN_HDR_RE = re.compile(r"^([0-9a-fA-F]+)\s+<([^>]+)>:\s*$")

MACH_TO_CPU = {
    0x30: "gfx908", 0x3F: "gfx90a", 0x4C: "gfx942", 0x4F: "gfx950",
    0x33: "gfx1010", 0x34: "gfx1011", 0x35: "gfx1012", 0x42: "gfx1013",
    0x36: "gfx1030", 0x37: "gfx1031", 0x38: "gfx1032", 0x39: "gfx1033",
    0x3E: "gfx1034", 0x3D: "gfx1035", 0x45: "gfx1036",
    0x41: "gfx1100", 0x46: "gfx1101", 0x47: "gfx1102", 0x44: "gfx1103",
    0x43: "gfx1150", 0x4A: "gfx1151", 0x55: "gfx1152", 0x58: "gfx1153",
    0x48: "gfx1200", 0x4E: "gfx1201",
    0x52: "gfx10-1-generic", 0x53: "gfx10-3-generic",
    0x54: "gfx11-generic", 0x59: "gfx12-generic",
}

SIM_CODE_VA_SPLIT = 0x7FFF00000000

GENERIC_SIM_FALLBACK = {
    "gfx10-1-generic": "gfx1010",
    "gfx10-3-generic": "gfx1030",
    "gfx11-generic": "gfx1101",
    "gfx12-generic": "gfx1200",
}


class SimError(RuntimeError):
    pass


class MemoryFault(SimError):
    pass


def f32_to_u32(x: float) -> int:
    try:
        return struct.unpack("<I", struct.pack("<f", float(x)))[0]
    except OverflowError:
        return 0x7F800000 if x > 0 else 0xFF800000


def u32_to_f32(u: int) -> float:
    return struct.unpack("<f", struct.pack("<I", u & 0xFFFFFFFF))[0]


def f64_to_u64(x: float) -> int:
    try:
        return struct.unpack("<Q", struct.pack("<d", float(x)))[0]
    except OverflowError:
        return 0x7FF0000000000000 if x > 0 else 0xFFF0000000000000


def u64_to_f64(u: int) -> float:
    return struct.unpack("<d", struct.pack("<Q", u & 0xFFFFFFFFFFFFFFFF))[0]


def fma_ieee(a: float, b: float, c: float) -> float:
    """IEEE fma in f64: inf * 0 and inf - inf give NaN, an overflowing result a signed infinity."""
    try:
        return math.fma(a, b, c)
    except ValueError:
        return math.nan
    except OverflowError:
        return a * b + c


def fma_f32_ieee(a: float, b: float, c: float) -> float:
    """fma of f32 operands, correctly rounded once f32_to_u32 rounds it: the f64 fma is rounded to odd first, so the
    second rounding cannot double-round (53 >= 24 + 2 bits)."""
    s = fma_ieee(a, b, c)
    if math.isfinite(s) and math.isfinite(a) and math.isfinite(b) and math.isfinite(c):
        err = Fraction(a) * Fraction(b) + Fraction(c) - Fraction(s)
        if err != 0 and (f64_to_u64(s) & 1) == 0:
            s = math.nextafter(s, math.inf if err > 0 else -math.inf)
    return s


# Precision of the hardware square-root instructions (FICSH_SIM_AMD_TRANS). "hw" (the default) is no better than what
# the hardware guarantees, so a kernel is exact in the simulator only if its square-root code corrects the results:
#   v_sqrt_f32 / v_rsq_f32: a faithful rounding (one of the two f32 values around the exact result, picked from the
#     input bits), and a subnormal input reads as a zero of its sign. The ISA manuals give 1 ULP; on gfx1101 (2^20
#     inputs each, kernel with IEEE f32 denormals) |err| < 0.9 ulp, v_sqrt_f32(subnormal) = 0, v_rsq_f32 = inf.
#   v_sqrt_f64 / v_rsq_f64: the correctly rounded result moved by up to 2^29 ulp (the manuals' "(2**29)ULP
#     accuracy"; gfx1101 measured up to 2^27.7 ulp, subnormal inputs supported): +2^29 ulp for a quarter of the inputs,
#     -2^29 ulp for another quarter, a uniform offset in between for the rest, picked from the input bits.
# "exact": correctly rounded results (the model before K18). v_rcp_f32/f64 are exact in both modes.
SIM_TRANS_MODE = os.environ.get("FICSH_SIM_AMD_TRANS", "hw")
TRANS_F64_ULPS = 1 << 29


def _trans_hash(bits: int, salt: int) -> int:
    """splitmix64 of the input bits: the simulated hardware error depends only on the instruction and its input."""
    z = (bits + (salt + 1) * 0x9E3779B97F4A7C15) & 0xFFFFFFFFFFFFFFFF
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & 0xFFFFFFFFFFFFFFFF
    return z ^ (z >> 31)


def _trans_special(x: float, rsq: bool):
    """IEEE results of sqrt / rsq for NaN, negative, zero and infinite inputs (None for positive finite x)."""
    if math.isnan(x) or x < 0.0:
        return math.nan
    if x == 0.0:
        return math.copysign(math.inf, x) if rsq else x
    if math.isinf(x):
        return 0.0 if rsq else x
    return None


def _trans_round(x: float, rsq: bool, c: int, to_f):
    """Bracket the exact sqrt(x) or 1/sqrt(x) (x positive finite) between adjacent positive float bit patterns,
    starting from an estimate c within a few ulp. Returns (lo, hi, rn): lo <= exact <= hi, rn correctly rounded."""
    fx = Fraction(x)

    def side(v: Fraction) -> int:           # sign of v - exact
        d = v * v * fx - 1 if rsq else v * v - fx
        return (d > 0) - (d < 0)

    s = side(Fraction(to_f(c)))
    if s == 0:
        return c, c, c
    if s > 0:
        while side(Fraction(to_f(c - 1))) > 0:
            c -= 1
        lo, hi = c - 1, c
    else:
        while side(Fraction(to_f(c + 1))) < 0:
            c += 1
        lo, hi = c, c + 1
    if side(Fraction(to_f(lo))) == 0:
        return lo, lo, lo
    mid = (Fraction(to_f(lo)) + Fraction(to_f(hi))) / 2
    return lo, hi, (lo if side(mid) > 0 else hi)   # never a tie: an irrational result is never a midpoint


def sim_trans_f32(x_bits: int, rsq: bool) -> int:
    """v_sqrt_f32 / v_rsq_f32 of the f32 bits x_bits as the hardware may return them; returns f32 bits."""
    x_bits &= 0xFFFFFFFF
    if (x_bits & 0x7F800000) == 0:          # a subnormal input reads as a zero of its sign
        x_bits &= 0x80000000
    x = u32_to_f32(x_bits)
    sp = _trans_special(x, rsq)
    if sp is not None:
        return f32_to_u32(sp)
    lo, hi, rn = _trans_round(x, rsq, f32_to_u32(1.0 / math.sqrt(x) if rsq else math.sqrt(x)), u32_to_f32)
    if SIM_TRANS_MODE == "exact" or lo == hi:
        return rn
    return hi if (_trans_hash(x_bits, 3 if rsq else 1) & 1) else lo


def sim_trans_f64(x_bits: int, rsq: bool) -> int:
    """v_sqrt_f64 / v_rsq_f64 of the f64 bits x_bits as the hardware may return them; returns f64 bits."""
    x_bits &= 0xFFFFFFFFFFFFFFFF
    x = u64_to_f64(x_bits)
    sp = _trans_special(x, rsq)
    if sp is not None:
        return f64_to_u64(sp)
    if rsq:
        _, _, c = _trans_round(x, True, f64_to_u64(1.0 / math.sqrt(x)), u64_to_f64)
    else:
        c = f64_to_u64(math.sqrt(x))           # correctly rounded
    if SIM_TRANS_MODE == "exact":
        return c
    h = _trans_hash(x_bits, 7 if rsq else 5)
    if h & 3 == 0:
        k = TRANS_F64_ULPS
    elif h & 3 == 1:
        k = -TRANS_F64_ULPS
    else:
        k = (h >> 2) % (2 * TRANS_F64_ULPS + 1) - TRANS_F64_ULPS
    return c + k                               # stays positive, finite and nonzero for every finite x > 0


def sim_ldexp_f64(x_bits: int, e: int) -> int:
    """v_ldexp_f64: x * 2^e rounded once (subnormal results included); e is a signed 32-bit integer."""
    x = u64_to_f64(x_bits)
    if math.isnan(x) or math.isinf(x) or x == 0.0:
        return x_bits & 0xFFFFFFFFFFFFFFFF
    e = max(-2200, min(2200, e))
    try:
        return f64_to_u64(float(Fraction(x) * Fraction(2) ** e))
    except OverflowError:
        return f64_to_u64(math.copysign(math.inf, x))


def sim_fp_class(bits: int, is64: bool, mask: int) -> bool:
    """v_cmp_class_f32/f64: mask bit 0 sNaN, 1 qNaN, 2 -inf, 3 -normal, 4 -subnormal, 5 -0, 6 +0, 7 +subnormal,
    8 +normal, 9 +inf."""
    if is64:
        bits &= 0xFFFFFFFFFFFFFFFF
        neg, ex, man, emax, qbit = bits >> 63, (bits >> 52) & 0x7FF, bits & ((1 << 52) - 1), 0x7FF, 1 << 51
    else:
        bits &= 0xFFFFFFFF
        neg, ex, man, emax, qbit = bits >> 31, (bits >> 23) & 0xFF, bits & ((1 << 23) - 1), 0xFF, 1 << 22
    if ex == emax:
        c = (2 if neg else 9) if man == 0 else (1 if man & qbit else 0)
    elif ex == 0:
        c = (5 if neg else 6) if man == 0 else (4 if neg else 7)
    else:
        c = 3 if neg else 8
    return ((mask >> c) & 1) != 0


def div_scale_exp_f32(num: float, den: float) -> int:
    """The power of two V_DIV_SCALE_F32 multiplies both of its results by in the cases that scale numerator and
    denominator alike (the quotient is unchanged, VCC stays clear), in the ISA's order: a subnormal denominator (64), a
    denominator whose reciprocal is subnormal (-64), a tiny numerator (biased exponent <= 23: 64). The cases that set
    VCC and scale one operand only (a quotient near the largest finite value or subnormal; V_DIV_FMAS undoes it) are
    not modeled: 0, VCC clear, the sequence runs unscaled."""
    if num == 0.0 or den == 0.0 or not math.isfinite(num) or not math.isfinite(den):
        return 0
    en = (f32_to_u32(num) >> 23) & 0xFF
    ed = (f32_to_u32(den) >> 23) & 0xFF
    tiny = Fraction(1, 1 << 126)
    q_sub = abs(Fraction(num) / Fraction(den)) < tiny
    if en - ed >= 96:
        return 0
    if ed == 0:
        return 64
    if abs(Fraction(1) / Fraction(den)) < tiny:
        return 0 if q_sub else -64
    if q_sub:
        return 0
    return 64 if en <= 23 else 0


def div_fixup(q: float, den: float, num: float) -> float:
    """V_DIV_FIXUP_F32/F64 (S0 = quotient, S1 = denominator, S2 = numerator): the special cases of IEEE division,
    else the quotient with the sign of num / den. Exponent over/underflow of finite quotients is not modeled (the
    simulated V_DIV_SCALE does not scale)."""
    neg = (math.copysign(1.0, den) < 0) != (math.copysign(1.0, num) < 0)
    if math.isnan(num) or math.isnan(den):
        return math.nan
    if (den == 0.0 and num == 0.0) or (math.isinf(den) and math.isinf(num)):
        return math.nan
    if den == 0.0 or math.isinf(num):
        return -math.inf if neg else math.inf
    if math.isinf(den) or num == 0.0:
        return -0.0 if neg else 0.0
    return -abs(q) if neg else abs(q)


def f16_bits_to_f32(h: int) -> float:
    h &= 0xFFFF
    return struct.unpack("<e", struct.pack("<H", h))[0]


def f32_to_f16_bits(x: float) -> int:
    return struct.unpack("<H", struct.pack("<e", float(x)))[0]


def i32(u: int) -> int:
    u &= 0xFFFFFFFF
    return u - 0x100000000 if (u & 0x80000000) else u


def i64(u: int) -> int:
    u &= 0xFFFFFFFFFFFFFFFF
    return u - 0x10000000000000000 if (u & 0x8000000000000000) else u


# Integer atomics, decoded exactly from the mnemonic. gfx9/gfx10 global names carry no suffix (32-bit) or `_x2`
# (64-bit) and spell min/max as smin/umin/smax/umax; gfx11+ global names and every DS name carry the type suffix
# (`_u64`, `_i64`, `_b64`, ...), so min/max take their signedness from it. The DS compare-and-store changed name and
# operand order: gfx9/gfx10 `ds_cmpst_rtn` takes the compare value in data0 and the new value in data1, gfx11+
# `ds_cmpstore_rtn` the new value in data0 and the compare value in data1. Global cmpswap packs {new, cmp} in data.
_AMO_SUFFIX = {"": (4, ""), "x2": (8, ""), "b32": (4, ""), "u32": (4, "u"), "i32": (4, "s"),
               "b64": (8, ""), "u64": (8, "u"), "i64": (8, "s")}
_AMO_NAME = {"swap": "swap", "wrxchg": "swap", "storexchg": "swap", "cmpswap": "cas", "cmpst": "cas_cmp_new",
             "cmpstore": "cas_new_cmp", "add": "add", "sub": "sub", "and": "and", "or": "or", "xor": "xor",
             "smin": "smin", "umin": "umin", "smax": "smax", "umax": "umax", "min": "min", "max": "max"}
_AMO_DS_ONLY = {"wrxchg", "storexchg", "cmpst", "cmpstore"}
_AMO_GLOBAL_ONLY = {"swap", "cmpswap", "smin", "umin", "smax", "umax"}
_AMO_GLOBAL_RE = re.compile(r"global_atomic_([a-z]+?)(?:_(x2|[biu]32|[biu]64))?")
_AMO_DS_RE = re.compile(r"ds_([a-z]+)_rtn_([biu]32|[biu]64)")


def amd_atomic_kind(base: str):
    """(kind, nbytes) for an integer global_atomic_* / ds_*_rtn_* mnemonic, else None. kind is one of swap, cas
    (global {new, cmp}), cas_cmp_new / cas_new_cmp (DS data0/data1 order), add, sub, smin, umin, smax, umax, and,
    or, xor."""
    m = _AMO_GLOBAL_RE.fullmatch(base) or _AMO_DS_RE.fullmatch(base)
    if not m:
        return None
    name, sfx = m.group(1), m.group(2) or ""
    if name not in _AMO_NAME or sfx not in _AMO_SUFFIX:
        return None
    is_ds = base.startswith("ds_")
    if name in (_AMO_GLOBAL_ONLY if is_ds else _AMO_DS_ONLY):
        return None
    nb, sign = _AMO_SUFFIX[sfx]
    kind = _AMO_NAME[name]
    if kind in ("min", "max"):
        if not sign:
            return None
        kind = sign + kind
    elif kind in ("smin", "umin", "smax", "umax") and sfx not in ("", "x2"):
        return None
    return kind, nb


def amd_atomic_apply(kind: str, nb: int, old: int, src: int) -> int:
    """New memory value of a non-compare integer atomic; old and src are unsigned nb-byte values."""
    mask = (1 << (8 * nb)) - 1
    sx = i32 if nb == 4 else i64
    if kind == "swap": res = src
    elif kind == "add": res = old + src
    elif kind == "sub": res = old - src
    elif kind == "smin": res = min(sx(old), sx(src))
    elif kind == "smax": res = max(sx(old), sx(src))
    elif kind == "umin": res = min(old, src)
    elif kind == "umax": res = max(old, src)
    elif kind == "and": res = old & src
    elif kind == "or": res = old | src
    elif kind == "xor": res = old ^ src
    else: raise SimError(f"amd_atomic_apply: unsupported kind {kind}")
    return res & mask


def i16(u: int) -> int:
    u &= 0xFFFF
    return u - 0x10000 if (u & 0x8000) else u


def i8(u: int) -> int:
    u &= 0xFF
    return u - 0x100 if (u & 0x80) else u


class SimMemory:
    """Flat 64-bit byte-addressable region manager with strict bounds checks."""

    def __init__(self, high_addr: bool = True):
        self.regions = []  # list of [base, end, bytearray, tag]
        self.next_addr = 0x7ff000000000 if high_addr else 0x10000000

    def alloc(self, size: int, initial: bytes | None = None, align: int = 256, tag: str = "buf") -> int:
        sz = max(1, int(size))
        base = (self.next_addr + align - 1) & ~(align - 1)
        self.next_addr = base + ((sz + 255) & ~255) + 4096
        buf = bytearray(sz)
        if initial is not None:
            cp = min(len(initial), sz)
            buf[:cp] = initial[:cp]
        self.regions.append([base, base + sz, buf, tag])
        return base

    def _find(self, addr: int, nbytes: int):
        a = addr & 0xFFFFFFFFFFFFFFFF
        for base, end, buf, tag in self.regions:
            if base <= a and a + nbytes <= end:
                return buf, a - base
        raise MemoryFault(f"out-of-bounds global memory access at 0x{a:016x} (size={nbytes})")

    def read_bytes(self, addr: int, nbytes: int) -> bytes:
        buf, off = self._find(addr, nbytes)
        return bytes(buf[off:off + nbytes])

    def write_bytes(self, addr: int, data: bytes):
        buf, off = self._find(addr, len(data))
        buf[off:off + len(data)] = data

    def read_u(self, addr: int, nbytes: int) -> int:
        raw = self.read_bytes(addr, nbytes)
        return int.from_bytes(raw, "little")

    def write_u(self, addr: int, nbytes: int, val: int):
        mask = (1 << (8 * nbytes)) - 1
        self.write_bytes(addr, (val & mask).to_bytes(nbytes, "little"))


def split_operands(op_str: str):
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


def parse_hsaco(path: str):
    data = open(path, "rb").read()
    if len(data) < 64 or data[:4] != b"\x7fELF" or data[4] != 2:
        raise SimError(f"{path}: not ELF64")
    _et, e_machine, _ev, _ee, _ph, e_shoff, e_flags = struct.unpack_from("<HHIQQQI", data, 16)
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 58)
    if e_machine != 0xE0:
        raise SimError(f"{path}: expected EM_AMDGPU, got 0x{e_machine:x}")
    mach = e_flags & 0xFF
    cpu = MACH_TO_CPU.get(mach)
    if not cpu:
        raise SimError(f"{path}: unknown mach 0x{mach:x}")

    shdrs = []
    for i in range(e_shnum):
        sh_name, sh_type, sh_flags, sh_addr, sh_offset, sh_size, sh_link, sh_info, sh_align, sh_ent = struct.unpack_from(
            "<IIQQQQIIQQ", data, e_shoff + i * e_shentsize
        )
        shdrs.append({
            "sh_name": sh_name, "sh_type": sh_type, "sh_addr": sh_addr,
            "sh_offset": sh_offset, "sh_size": sh_size, "sh_link": sh_link,
        })
    shstr = data[shdrs[e_shstrndx]["sh_offset"]:shdrs[e_shstrndx]["sh_offset"] + shdrs[e_shstrndx]["sh_size"]]
    by_name = {}
    for s in shdrs:
        end = shstr.find(b"\x00", s["sh_name"])
        nm = shstr[s["sh_name"]:end].decode("ascii", errors="replace")
        s["name"] = nm
        by_name[nm] = s

    dynstr_sec = by_name[".dynstr"]
    dynstr = data[dynstr_sec["sh_offset"]:dynstr_sec["sh_offset"] + dynstr_sec["sh_size"]]
    dynsym_sec = by_name[".dynsym"]
    rodata_sec = by_name[".rodata"]

    def get_str(off):
        e = dynstr.find(b"\x00", off)
        return dynstr[off:e].decode("ascii", errors="replace")

    syms = []
    for off in range(0, dynsym_sec["sh_size"], 24):
        st_name, st_info, st_other, st_shndx, st_val, st_size = struct.unpack_from("<IBBHQQ", data, dynsym_sec["sh_offset"] + off)
        syms.append((get_str(st_name), st_info & 0xF, st_shndx, st_val, st_size))

    kernels = {}
    for nm, stype, shndx, st_val, st_size in syms:
        if nm.endswith(".kd") and st_size == 64:
            kname = nm[:-3]
            kd_off = rodata_sec["sh_offset"] + (st_val - rodata_sec["sh_addr"])
            lds_sz, scratch_sz, kernarg_sz, _r0, entry_off = struct.unpack_from("<IIIIQ", data, kd_off)
            rsrc3, rsrc1, rsrc2, kprops = struct.unpack_from("<IIIH", data, kd_off + 44)
            isa_gen = 9 if cpu.startswith("gfx9") else (10 if cpu.startswith("gfx10") else (12 if cpu.startswith("gfx12") else 11))
            wave_size = 64 if isa_gen == 9 else (64 if (kprops & 0x0400) == 0 else 32)
            kernels[kname] = {
                "name": kname,
                "lds_bytes": lds_sz,
                "scratch_bytes": scratch_sz,
                "kernarg_size": kernarg_sz,
                "rsrc1": rsrc1,
                "rsrc2": rsrc2,
                "kprops": kprops,
                "wave_size": wave_size,
                "isa_gen": isa_gen,
                "enable_wg_x": (rsrc2 >> 7) & 1,
                "enable_wg_y": (rsrc2 >> 8) & 1,
                "enable_wg_z": (rsrc2 >> 9) & 1,
                "tid_dim": (rsrc2 >> 11) & 3,
                "unpacked_tid": isa_gen in (9, 10),
                "denorm32": (rsrc1 >> 16) & 3,
                "denorm16_64": (rsrc1 >> 18) & 3,
            }

    dis_cpu = GENERIC_SIM_FALLBACK.get(cpu, cpu)
    dis_funcs = _disassemble(path, dis_cpu, False)
    # An RDNA kernel runs wave64 when its descriptor clears ENABLE_WAVEFRONT_SIZE32: llvm-objdump must be told, or it
    # prints its SGPR-pair lane masks (vcc, s[n:n+1]) as single SGPRs.
    if any(km["wave_size"] == 64 and km["isa_gen"] != 9 for km in kernels.values()):
        dis64 = _disassemble(path, dis_cpu, True)
        for kn, km in kernels.items():
            if km["wave_size"] == 64 and km["isa_gen"] != 9 and kn in dis64:
                dis_funcs[kn] = dis64[kn]

    for kn, km in kernels.items():
        if kn not in dis_funcs:
            raise SimError(f"kernel '{kn}' missing in disassembled .text")
        insts = dis_funcs[kn]
        km["insts"] = insts
        km["addr_to_idx"] = {ins["addr"]: idx for idx, ins in enumerate(insts)}
        # Simulated load address for s_getpc_b64/s_setpc_b64: the kernel's middle (256-byte aligned) lands on a
        # 4 GiB boundary, so a long branch across it must carry/borrow through the high half (s_addc_u32).
        mid = (insts[0]["addr"] + insts[-1]["addr"]) // 2 if insts else 0
        km["code_va"] = SIM_CODE_VA_SPLIT - (mid & ~0xFF)

    return cpu, kernels


def _disassemble(path: str, dis_cpu: str, wave64: bool) -> dict:
    cmd = [LLVM_OBJDUMP, "-d", f"--mcpu={dis_cpu}", path]
    if wave64:
        cmd.insert(2, "--mattr=+wavefrontsize64")
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise SimError(f"llvm-objdump failed on {path} (--mcpu={dis_cpu}): {res.stderr}")

    dis_funcs = {}
    cur_fn = None
    for line in res.stdout.splitlines():
        m_fn = FN_HDR_RE.match(line)
        if m_fn:
            cur_fn = m_fn.group(2)
            dis_funcs[cur_fn] = []
            continue
        if cur_fn is None:
            continue
        m_ins = CMT_INST_RE.match(line)
        if not m_ins:
            st = line.strip()
            if ".long" in st or "<unknown>" in st or "<invalid" in st:
                raise SimError(f"{cur_fn}: invalid instruction {st}")
            continue
        asm = m_ins.group(1).strip()
        addr = int(m_ins.group(2), 16)
        if not asm or "<unknown>" in asm or ".long" in asm or "<invalid" in asm:
            raise SimError(f"{cur_fn} @ 0x{addr:x}: invalid asm {asm}")
        parts = asm.split(None, 1)
        mnem = parts[0].lower()
        ops_str = parts[1] if len(parts) > 1 else ""
        words = [int(h, 16) for h in m_ins.group(3).strip().split() if re.fullmatch(r"[0-9a-fA-F]{8}", h)]
        simm16 = struct.unpack("<h", struct.pack("<H", words[0] & 0xFFFF))[0]
        target = addr + 4 + simm16 * 4
        dis_funcs[cur_fn].append({
            "addr": addr, "mnem": mnem, "ops_str": ops_str,
            "ops": split_operands(ops_str), "words": words, "target": target,
        })
    return dis_funcs


INLINE_FLOATS = {
    "0.5": 0x3F000000, "-0.5": 0xBF000000,
    "1.0": 0x3F800000, "-1.0": 0xBF800000,
    "2.0": 0x40000000, "-2.0": 0xC0000000,
    "4.0": 0x40800000, "-4.0": 0xC0800000,
    "0.15915494": 0x3E22F983,
}


def parse_imm_val(tok: str) -> int | None:
    t = tok.strip()
    if t.startswith("lit(") and t.endswith(")"):
        t = t[4:-1].strip()
    if t in INLINE_FLOATS:
        return INLINE_FLOATS[t]
    if re.fullmatch(r"-?(?:0x[0-9a-fA-F]+|\d+)", t):
        return int(t, 0) & 0xFFFFFFFFFFFFFFFF
    m = re.fullmatch(r"([+-]?(?:\d+\.\d*|\.\d+|\d+[eE][+-]?\d+|\d+\.\d+[eE][+-]?\d+))", t)
    if m and ("." in t or "e" in t.lower()):
        return f32_to_u32(float(t))
    return None


def parse_reg_spec(tok: str):
    """Parse operand specifier: (kind, base, width, neg, abs_v, imm_val)."""
    t = tok.strip()
    neg = False
    abs_v = False
    while True:
        if t.startswith("neg(") and t.endswith(")"):
            neg = not neg
            t = t[4:-1].strip()
        elif t.startswith("abs(") and t.endswith(")"):
            abs_v = True
            t = t[4:-1].strip()
        elif t.startswith("|") and t.endswith("|") and len(t) >= 3:
            abs_v = True
            t = t[1:-1].strip()
        elif t.startswith("-") and len(t) > 1 and (t[1] in "sv" or t[1:].startswith("vcc") or t[1:].startswith("exec") or t[1:].startswith("abs(") or t[1:].startswith("|")):
            neg = not neg
            t = t[1:].strip()
        else:
            break

    if t == "null" or t == "off":
        return ("null", 0, 1, neg, abs_v, 0)
    if t in ("exec_lo", "exec"):
        return ("exec", 0, 2 if t == "exec" else 1, neg, abs_v, 0)
    if t == "exec_hi":
        return ("exec_hi", 0, 1, neg, abs_v, 0)
    if t in ("vcc_lo", "vcc"):
        return ("vcc", 0, 2 if t == "vcc" else 1, neg, abs_v, 0)
    if t == "vcc_hi":
        return ("vcc_hi", 0, 1, neg, abs_v, 0)
    if t == "m0":
        return ("m0", 0, 1, neg, abs_v, 0)
    if t == "scc":
        return ("scc", 0, 1, neg, abs_v, 0)

    m = re.fullmatch(r"([sv])\[(\d+):(\d+)\]", t)
    if m:
        lo, hi = int(m.group(2)), int(m.group(3))
        return (m.group(1), lo, hi - lo + 1, neg, abs_v, 0)
    m = re.fullmatch(r"([sv])(\d+)", t)
    if m:
        return (m.group(1), int(m.group(2)), 1, neg, abs_v, 0)

    iv = parse_imm_val(t)
    if iv is not None:
        return ("imm", 0, 1, neg, abs_v, iv)
    return ("unknown", 0, 1, neg, abs_v, 0)


def split_asm_modifiers(ops):
    cleaned = []
    mods = []
    offset_imm = 0
    for o in ops:
        toks = o.split()
        kept = []
        for tk in toks:
            tl = tk.lower()
            if tl.startswith("offset:"):
                val_s = tl.split(":", 1)[1]
                off_v = int(val_s, 0)
                if off_v & 0x80000000:
                    off_v -= 0x100000000
                offset_imm = off_v
                mods.append(tl)
            elif tl in ("glc", "slc", "dlc", "sc0", "sc1", "nt", "sve", "clamp", "high", "dpp8"):
                mods.append(tl)
            elif tl.startswith("th:") or tl.startswith("scope:") or tl.startswith("wait_exp:") or tl.startswith("op_sel:") or tl.startswith("neg_lo:") or tl.startswith("neg_hi:") or tl.startswith("dmask:") or tl.startswith("dim:"):
                mods.append(tl)
            else:
                kept.append(tk)
        if kept:
            cleaned.append(" ".join(kept))
    return cleaned, mods, offset_imm


def _atomic_returns(mods):
    return "glc" in mods or "sc0" in mods or "th:th_atomic_return" in mods


class WaitHazard(SimError):
    """An executed instruction depended on an outstanding RDNA memory operation."""


class _CheckedRegisters:
    """Observe actual dword accesses, including tuple halves and direct reads by matrix instructions."""

    def __init__(self, values, waits, lane=None):
        self.values = values
        self.waits = waits
        self.lane = lane

    def __getitem__(self, reg):
        self.waits.touch(self.lane, reg, False)
        return self.values[reg]

    def __setitem__(self, reg, value):
        self.waits.touch(self.lane, reg, True)
        self.values[reg] = value


class _RdnaWaits:
    """Per-wave scoreboard for the memory instructions emitted by ficshc.

    Values are computed eagerly, but a read or overwrite before guaranteed completion fails.
    One queue entry per instruction, irrespective of destination width or active lane count.
    DS stores occupy slots too. Positive waits retire FIFO prefixes of vector loads or pure DS.
    Scalar loads can return out of order, so a mixed LGKM queue needs a full drain.
    """

    def __init__(self, wave, cpu, group):
        self.gen = wave.kmeta["isa_gen"]
        self.context = f"{wave.kmeta['name']} ({cpu}) workgroup {group} wave {wave.wid}"
        self.queues = {}
        self.pending = {}
        self.current = None
        wave.sgpr = _CheckedRegisters(wave.sgpr, self)
        wave.vgpr = [_CheckedRegisters(values, self, lane) for lane, values in enumerate(wave.vgpr)]

    def hazard(self, counter, producer, action):
        raise WaitHazard(f"{self.context}: 0x{self.ins['addr']:x} {self.ins['mnem']} {action} "
                         f"before {counter} completed 0x{producer['addr']:x} {producer['mnem']}")

    def touch(self, lane, reg, write):
        key = (lane, reg)
        if key in self.pending:
            name = f"s{reg}" if lane is None else f"v{reg} lane {lane}"
            self.hazard(*self.pending[key], ("overwrites " if write else "reads ") + name)
        if write and self.current is not None:
            self.current.append(key)
            self.pending[key] = (self.counter, self.ins)

    def wait(self, counter, keep):
        queue = self.queues.get(counter)
        if not queue or keep >= len(queue):
            return
        if keep and any(ins["mnem"].startswith("s_load_") for ins, _ in queue):
            return
        retire = len(queue) - keep
        for _, keys in queue[:retire]:
            for key in keys:
                del self.pending[key]
        del queue[:retire]

    def begin(self, ins, mods):
        self.ins = ins
        self.current = None
        mn = ins["mnem"]
        imm = ins["words"][0] & 0xffff
        if mn == "s_waitcnt":
            if self.gen == 10:
                self.wait("vmcnt", (imm & 15) | ((imm >> 14) << 4))
                self.wait("lgkmcnt", (imm >> 8) & 63)
            else:
                self.wait("vmcnt", imm >> 10)
                self.wait("lgkmcnt", (imm >> 4) & 63)
        elif mn in ("s_wait_loadcnt", "s_wait_kmcnt", "s_wait_dscnt"):
            self.wait(mn[len("s_wait_"):], imm)
        elif mn in ("s_barrier", "s_barrier_signal"):
            # Both workgroup barrier variants release LDS. Global scope needs listing tags.
            counter = "dscnt" if self.gen == 12 else "lgkmcnt"
            for producer, _ in self.queues.get(counter, ()):
                if producer["mnem"].startswith("ds_"):
                    self.hazard(counter, producer, "releases LDS")
        elif mn.startswith("s_load_"):
            self.issue("kmcnt" if self.gen == 12 else "lgkmcnt")
        elif mn.startswith("ds_"):
            self.issue("dscnt" if self.gen == 12 else "lgkmcnt")
        elif mn.startswith(("global_load_", "scratch_load_")) or (
                mn.startswith("global_atomic_") and _atomic_returns(mods)):
            self.issue("loadcnt" if self.gen == 12 else "vmcnt")

    def issue(self, counter):
        queue = self.queues.setdefault(counter, [])
        if len(queue) >= 63:
            raise SimError(f"{self.context}: wait checker exceeded its 63-entry {counter} limit")
        self.counter = counter
        self.current = []
        queue.append((self.ins, self.current))


class WaveState:
    def __init__(self, wid: int, wave_size: int, active_mask: int, kmeta: dict,
                 kernarg_addr: int, wg_xyz, lds: bytearray, scratch_mem: list[bytearray],
                 flat_lane_ids: list[int], lx_list: list[int], ly_list: list[int], lz_list: list[int]):
        self.waits = None
        self.wid = wid
        self.wave_size = wave_size
        self.wave_mask_all = (1 << wave_size) - 1
        self.exec_mask = active_mask & self.wave_mask_all
        self.vcc_mask = 0
        self.scc = 0
        self.m0 = 0
        self.pc = 0
        self.done = False
        self.at_barrier = False
        self.barrier_signaled = False
        self.steps = 0

        self.sgpr = [0] * 112
        self.vgpr = [[0xFFFF0000 | ((r * 7 + l) & 0xFFFF) for r in range(256)] for l in range(wave_size)]
        self.lds = lds
        self.scratch = scratch_mem
        self.kmeta = kmeta
        # FLOAT_DENORM_MODE_32 / FLOAT_DENORM_MODE_16_64 of the kernel descriptor (compute_pgm_rsrc1 bits 17:16 /
        # 19:18): bit 0 clear flushes subnormal operands, bit 1 clear subnormal results, to a zero of the same sign
        self.dn32 = kmeta.get("denorm32", 3)
        self.dn64 = kmeta.get("denorm16_64", 3)

        # AMDHSA initial SGPR layout
        self.sgpr[0] = kernarg_addr & 0xFFFFFFFF
        self.sgpr[1] = (kernarg_addr >> 32) & 0xFFFFFFFF
        si = 2
        if kmeta["enable_wg_x"]:
            self.sgpr[si] = wg_xyz[0] & 0xFFFFFFFF
            si += 1
        if kmeta["enable_wg_y"]:
            self.sgpr[si] = wg_xyz[1] & 0xFFFFFFFF
            si += 1
        if kmeta["enable_wg_z"]:
            self.sgpr[si] = wg_xyz[2] & 0xFFFFFFFF

        # Initial VGPR layout
        for l in range(wave_size):
            launched = (active_mask >> l) & 1
            if launched:
                self.vgpr[l][0] = 0
                self.vgpr[l][1] = 0
                self.vgpr[l][2] = 0
            lx, ly, lz = lx_list[l], ly_list[l], lz_list[l]
            if kmeta["unpacked_tid"]:
                self.vgpr[l][0] = lx
                self.vgpr[l][1] = ly
                self.vgpr[l][2] = lz
            else:
                self.vgpr[l][0] = (lx & 0x3FF) | ((ly & 0x3FF) << 10) | ((lz & 0x3FF) << 20)

    def rf32(self, spec, l: int) -> float:
        """An f32 operand of a VALU float op, flushed if it is subnormal and the f32 mode flushes inputs."""
        u = self.read_lane32(spec, l, True) & 0xFFFFFFFF
        if (self.dn32 & 1) == 0 and (u & 0x7F800000) == 0:
            u &= 0x80000000
        return u32_to_f32(u)

    def fo32(self, u: int) -> int:
        """The f32 result bits u of a VALU float op, flushed if subnormal and the f32 mode flushes results."""
        if (self.dn32 & 2) == 0 and (u & 0x7F800000) == 0:
            u &= 0x80000000
        return u

    def rf64(self, spec, l: int) -> float:
        u = self.read_lane64(spec, l, True, True) & 0xFFFFFFFFFFFFFFFF
        if (self.dn64 & 1) == 0 and (u & 0x7FF0000000000000) == 0:
            u &= 0x8000000000000000
        return u64_to_f64(u)

    def fo64(self, u: int) -> int:
        if (self.dn64 & 2) == 0 and (u & 0x7FF0000000000000) == 0:
            u &= 0x8000000000000000
        return u

    def read_s32(self, spec) -> int:
        kind, base, _w, neg, _av, iv = spec
        if kind == "s":
            v = self.sgpr[base] & 0xFFFFFFFF
        elif kind == "exec":
            v = self.exec_mask & 0xFFFFFFFF
        elif kind == "exec_hi":
            v = (self.exec_mask >> 32) & 0xFFFFFFFF
        elif kind == "vcc":
            v = self.vcc_mask & 0xFFFFFFFF
        elif kind == "vcc_hi":
            v = (self.vcc_mask >> 32) & 0xFFFFFFFF
        elif kind == "m0":
            v = self.m0 & 0xFFFFFFFF
        elif kind == "null":
            v = 0
        elif kind == "imm":
            v = iv & 0xFFFFFFFF
        else:
            raise SimError(f"unsupported scalar source spec {spec}")
        return ((-i32(v)) & 0xFFFFFFFF) if neg else v

    def read_s64(self, spec) -> int:
        kind, base, width, neg, _av, iv = spec
        if kind == "s":
            lo = self.sgpr[base] & 0xFFFFFFFF
            hi = self.sgpr[base + 1] & 0xFFFFFFFF if width >= 2 else 0
            return lo | (hi << 32)
        if kind == "exec":
            return self.exec_mask & self.wave_mask_all
        if kind == "vcc":
            return self.vcc_mask & self.wave_mask_all
        if kind == "imm":
            # Signed 32->64 extension for inline constants like -1
            if iv == 0xFFFFFFFF or (iv & 0x80000000 and iv < 0x100000000):
                return (i32(iv)) & 0xFFFFFFFFFFFFFFFF
            return iv & 0xFFFFFFFFFFFFFFFF
        if kind == "null":
            return 0
        raise SimError(f"unsupported scalar 64-bit source spec {spec}")

    def write_s32(self, spec, val: int):
        v = val & 0xFFFFFFFF
        kind, base, _w, *_ = spec
        if kind == "s":
            self.sgpr[base] = v
        elif kind == "exec":
            self.exec_mask = (self.exec_mask & ~0xFFFFFFFF) | v
            self.exec_mask &= self.wave_mask_all
        elif kind == "exec_hi":
            self.exec_mask = (self.exec_mask & 0xFFFFFFFF) | (v << 32)
            self.exec_mask &= self.wave_mask_all
        elif kind == "vcc":
            self.vcc_mask = (self.vcc_mask & ~0xFFFFFFFF) | v
            self.vcc_mask &= self.wave_mask_all
        elif kind == "vcc_hi":
            self.vcc_mask = (self.vcc_mask & 0xFFFFFFFF) | (v << 32)
            self.vcc_mask &= self.wave_mask_all
        elif kind == "m0":
            self.m0 = v
        elif kind == "null":
            pass
        else:
            raise SimError(f"unsupported scalar dest spec {spec}")

    def write_s64(self, spec, val: int):
        v = val & self.wave_mask_all if spec[0] in ("exec", "vcc") else (val & 0xFFFFFFFFFFFFFFFF)
        kind, base, _w, *_ = spec
        if kind == "s":
            self.sgpr[base] = v & 0xFFFFFFFF
            self.sgpr[base + 1] = (v >> 32) & 0xFFFFFFFF
        elif kind == "exec":
            self.exec_mask = v & self.wave_mask_all
        elif kind == "vcc":
            self.vcc_mask = v & self.wave_mask_all
        elif kind == "null":
            pass
        else:
            raise SimError(f"unsupported scalar 64-bit dest spec {spec}")

    def read_mask(self, spec) -> int:
        if spec[0] == "s" and spec[2] == 1 and self.wave_size == 32:
            return self.read_s32(spec) & self.wave_mask_all
        if spec[0] == "imm":
            iv = spec[5]
            return self.wave_mask_all if (iv == 0xFFFFFFFF or iv == 0xFFFFFFFFFFFFFFFF) else (iv & self.wave_mask_all)
        return self.read_s64(spec) & self.wave_mask_all

    def write_mask(self, spec, m: int):
        m &= self.wave_mask_all
        if spec[0] == "s" and spec[2] == 1:
            self.write_s32(spec, m)
        else:
            self.write_s64(spec, m)

    def read_lane32(self, spec, l: int, as_float: bool = False) -> int:
        kind, base, _w, neg, abs_v, iv = spec
        if kind == "v":
            v = self.vgpr[l][base] & 0xFFFFFFFF
        elif kind == "imm":
            if as_float and spec[4] is False:
                v = iv & 0xFFFFFFFF
            else:
                v = iv & 0xFFFFFFFF
        else:
            v = self.read_s32(("null" if kind == "null" else kind, base, _w, False, False, iv))
        if as_float:
            if abs_v or neg:
                f = u32_to_f32(v)
                if abs_v:
                    f = abs(f)
                if neg:
                    f = -f
                v = f32_to_u32(f)
        else:
            if neg:
                v = (-i32(v)) & 0xFFFFFFFF
        return v

    def read_lane64(self, spec, l: int, as_float: bool = False, sub_op_f64_imm: bool = False) -> int:
        kind, base, width, neg, abs_v, iv = spec
        if kind == "v":
            lo = self.vgpr[l][base] & 0xFFFFFFFF
            hi = self.vgpr[l][base + 1] & 0xFFFFFFFF if width >= 2 else 0
            v = lo | (hi << 32)
        elif kind == "s":
            lo = self.sgpr[base] & 0xFFFFFFFF
            hi = self.sgpr[base + 1] & 0xFFFFFFFF if width >= 2 else 0
            v = lo | (hi << 32)
        elif kind == "imm":
            # Inline float constants for f64: 1.0/0.5/2.0/4.0 etc encoded as f32 -> convert to f64 bits
            if as_float and sub_op_f64_imm and iv in INLINE_FLOATS.values():
                v = f64_to_u64(u32_to_f32(iv))
            elif iv == 0xFFFFFFFF:
                v = 0xFFFFFFFFFFFFFFFF
            elif iv & 0x80000000:
                v = i32(iv) & 0xFFFFFFFFFFFFFFFF
            else:
                v = iv & 0xFFFFFFFFFFFFFFFF
        elif kind == "null":
            v = 0
        else:
            v = self.read_s64((kind, base, width, False, False, iv))
        if as_float:
            if abs_v or neg:
                f = u64_to_f64(v)
                if abs_v:
                    f = abs(f)
                if neg:
                    f = -f
                v = f64_to_u64(f)
        else:
            if neg:
                v = (-i64(v)) & 0xFFFFFFFFFFFFFFFF
        return v

    def write_lane32(self, spec, l: int, val: int):
        kind, base, *_ = spec
        if kind == "v":
            self.vgpr[l][base] = val & 0xFFFFFFFF
        elif kind == "null":
            pass
        else:
            raise SimError(f"unsupported vector dest spec {spec}")

    def write_lane64(self, spec, l: int, val: int):
        kind, base, *_ = spec
        if kind == "v":
            self.vgpr[l][base] = val & 0xFFFFFFFF
            self.vgpr[l][base + 1] = (val >> 32) & 0xFFFFFFFF
        elif kind == "null":
            pass
        else:
            raise SimError(f"unsupported vector64 dest spec {spec}")


def eval_cmp_int(mnem: str, a: int, b: int) -> bool:
    if "_i32" in mnem or "_i64" in mnem:
        sa = i32(a) if "_i32" in mnem else i64(a)
        sb = i32(b) if "_i32" in mnem else i64(b)
    else:
        sa = a & (0xFFFFFFFF if "_u32" in mnem else 0xFFFFFFFFFFFFFFFF)
        sb = b & (0xFFFFFFFF if "_u32" in mnem else 0xFFFFFFFFFFFFFFFF)
    if "_eq_" in mnem:
        return sa == sb
    if "_lg_" in mnem or "_ne_" in mnem:
        return sa != sb
    if "_lt_" in mnem:
        return sa < sb
    if "_le_" in mnem:
        return sa <= sb
    if "_gt_" in mnem:
        return sa > sb
    if "_ge_" in mnem:
        return sa >= sb
    raise SimError(f"unknown int cmp {mnem}")


def eval_cmp_float(mnem: str, fa: float, fb: float) -> bool:
    if "_lt_" in mnem:
        return (not math.isnan(fa) and not math.isnan(fb)) and fa < fb
    if "_eq_" in mnem:
        return (not math.isnan(fa) and not math.isnan(fb)) and fa == fb
    if "_le_" in mnem:
        return (not math.isnan(fa) and not math.isnan(fb)) and fa <= fb
    if "_gt_" in mnem:
        return (not math.isnan(fa) and not math.isnan(fb)) and fa > fb
    if "_ge_" in mnem:
        return (not math.isnan(fa) and not math.isnan(fb)) and fa >= fb
    if "_neq_" in mnem:
        return math.isnan(fa) or math.isnan(fb) or (fa != fb)
    raise SimError(f"unknown float cmp {mnem}")


def exec_wmma_rdna3(w: WaveState, dst_s, s0_s, s1_s, s2_s):
    db, ab, bb, cb = dst_s[1], s0_s[1], s1_s[1], s2_s[1]
    A = [[0.0] * 16 for _ in range(16)]
    B = [[0.0] * 16 for _ in range(16)]
    C = [[0.0] * 16 for _ in range(16)]
    for l in range(32):
        rc = l & 15
        for wi in range(8):
            va = w.vgpr[l][ab + wi]
            A[rc][2 * wi] = f16_bits_to_f32(va & 0xFFFF)
            A[rc][2 * wi + 1] = f16_bits_to_f32((va >> 16) & 0xFFFF)
            vb = w.vgpr[l][bb + wi]
            B[2 * wi][rc] = f16_bits_to_f32(vb & 0xFFFF)
            B[2 * wi + 1][rc] = f16_bits_to_f32((vb >> 16) & 0xFFFF)
            r = (l >> 4) | (wi * 2)
            C[r][rc] = u32_to_f32(w.vgpr[l][cb + wi])
    for l in range(32):
        rc = l & 15
        for wi in range(8):
            r = (l >> 4) | (wi * 2)
            acc = C[r][rc]
            for kk in range(16):
                acc += A[r][kk] * B[kk][rc]
            w.vgpr[l][db + wi] = f32_to_u32(acc)


def exec_wmma_rdna4(w: WaveState, dst_s, s0_s, s1_s, s2_s):
    db, ab, bb, cb = dst_s[1], s0_s[1], s1_s[1], s2_s[1]
    A = [[0.0] * 16 for _ in range(16)]
    B = [[0.0] * 16 for _ in range(16)]
    C = [[0.0] * 16 for _ in range(16)]
    for l in range(32):
        rc = l & 15
        half = l >> 4
        k0 = half * 8
        for wi in range(4):
            va = w.vgpr[l][ab + wi]
            A[rc][k0 + 2 * wi] = f16_bits_to_f32(va & 0xFFFF)
            A[rc][k0 + 2 * wi + 1] = f16_bits_to_f32((va >> 16) & 0xFFFF)
            vb = w.vgpr[l][bb + wi]
            B[k0 + 2 * wi][rc] = f16_bits_to_f32(vb & 0xFFFF)
            B[k0 + 2 * wi + 1][rc] = f16_bits_to_f32((vb >> 16) & 0xFFFF)
        for ci in range(8):
            r = half * 8 + ci
            C[r][rc] = u32_to_f32(w.vgpr[l][cb + ci])
    for l in range(32):
        rc = l & 15
        half = l >> 4
        for ci in range(8):
            r = half * 8 + ci
            acc = C[r][rc]
            for kk in range(16):
                acc += A[r][kk] * B[kk][rc]
            w.vgpr[l][db + ci] = f32_to_u32(acc)


def exec_wmma_wave64(w: WaveState, dst_s, s0_s, s1_s, s2_s, gen: int):
    """v_wmma_f32_16x16x16_f16 in an RDNA wave64 wave; lane l is column/row l & 15 of 16-lane group g = l >> 4.
    gfx11 (measured on gfx1101 with HIP): A and B hold all 16 k in 8 VGPRs, replicated in every group (the copies must
    agree); C and D hold row 4 * i + g in VGPR i (4 VGPRs).
    gfx12 (the wave32 layout spread over 4 groups; not measured): A and B hold k = 4 * g .. 4 * g + 3 in 2 VGPRs; C and D
    hold row 4 * g + i in VGPR i (4 VGPRs)."""
    db, ab, bb, cb = dst_s[1], s0_s[1], s1_s[1], s2_s[1]
    A = [[None] * 16 for _ in range(16)]
    B = [[None] * 16 for _ in range(16)]
    C = [[0.0] * 16 for _ in range(16)]
    nab = 8 if gen == 11 else 2

    def put(M, r, c, v, what):
        if M[r][c] is not None and M[r][c] != v and not (math.isnan(M[r][c]) and math.isnan(v)):
            raise SimError(f"v_wmma (wave64): {what} copies differ between 16-lane groups at [{r}][{c}]")
        M[r][c] = v

    for l in range(64):
        rc = l & 15
        g = l >> 4
        k0 = 0 if gen == 11 else g * 4
        for wi in range(nab):
            va = w.vgpr[l][ab + wi]
            put(A, rc, k0 + 2 * wi, f16_bits_to_f32(va & 0xFFFF), "A")
            put(A, rc, k0 + 2 * wi + 1, f16_bits_to_f32((va >> 16) & 0xFFFF), "A")
            vb = w.vgpr[l][bb + wi]
            put(B, k0 + 2 * wi, rc, f16_bits_to_f32(vb & 0xFFFF), "B")
            put(B, k0 + 2 * wi + 1, rc, f16_bits_to_f32((vb >> 16) & 0xFFFF), "B")
        for ci in range(4):
            r = 4 * ci + g if gen == 11 else 4 * g + ci
            C[r][rc] = u32_to_f32(w.vgpr[l][cb + ci])
    for l in range(64):
        rc = l & 15
        g = l >> 4
        for ci in range(4):
            r = 4 * ci + g if gen == 11 else 4 * g + ci
            acc = C[r][rc]
            for kk in range(16):
                acc += A[r][kk] * B[kk][rc]
            w.vgpr[l][db + ci] = f32_to_u32(acc)


def exec_mfma_cdna(w: WaveState, dst_s, s0_s, s1_s, s2_s):
    db, ab, bb, cb = dst_s[1], s0_s[1], s1_s[1], s2_s[1]
    A = [[0.0] * 16 for _ in range(16)]
    B = [[0.0] * 16 for _ in range(16)]
    C = [[0.0] * 16 for _ in range(16)]
    for l in range(64):
        rc = l & 15
        grp = l >> 4
        k0 = grp * 4
        for wi in range(2):
            va = w.vgpr[l][ab + wi]
            A[rc][k0 + 2 * wi] = f16_bits_to_f32(va & 0xFFFF)
            A[rc][k0 + 2 * wi + 1] = f16_bits_to_f32((va >> 16) & 0xFFFF)
            vb = w.vgpr[l][bb + wi]
            B[k0 + 2 * wi][rc] = f16_bits_to_f32(vb & 0xFFFF)
            B[k0 + 2 * wi + 1][rc] = f16_bits_to_f32((vb >> 16) & 0xFFFF)
        for ci in range(4):
            r = grp * 4 + ci
            C[r][rc] = u32_to_f32(w.vgpr[l][cb + ci])
    for l in range(64):
        rc = l & 15
        grp = l >> 4
        for ci in range(4):
            r = grp * 4 + ci
            acc = C[r][rc]
            for kk in range(16):
                acc += A[r][kk] * B[kk][rc]
            w.vgpr[l][db + ci] = f32_to_u32(acc)


def step_wave(w: WaveState, mem: SimMemory, kmeta: dict):
    ins = kmeta["insts"][w.pc]
    mnem = ins["mnem"]
    raw_ops = ins["ops"]
    ops_s, mods, off_imm = split_asm_modifiers(raw_ops)
    specs = [parse_reg_spec(o) for o in ops_s]

    # Strip _e32/_e64/_u32 etc. helpers cleanly while preserving exact compare suffixes
    base = re.sub(r"(_e32|_e64)$", "", mnem)
    w.steps += 1
    next_pc = w.pc + 1

    if w.waits is not None:
        w.waits.begin(ins, mods)

    # 0. Control, waitcnt, barriers
    if base in ("s_nop", "v_nop", "s_delay_alu", "s_waitcnt", "s_waitcnt_vscnt", "s_waitcnt_depctr",
                "s_wait_loadcnt", "s_wait_storecnt", "s_wait_dscnt", "s_wait_kmcnt",
                "s_wait_alu", "s_gl1_inv", "s_dcache_inv", "s_dcache_wb", "global_inv", "s_clause",
                "buffer_wbinvl1_vol", "buffer_wbl2", "buffer_inv", "buffer_gl0_inv", "buffer_gl1_inv"):
        w.pc = next_pc
        return
    if base == "s_endpgm" or base == "s_code_end":
        w.done = True
        return
    if base == "s_barrier":
        w.at_barrier = True
        w.pc = next_pc
        return
    if base == "s_barrier_signal":
        w.barrier_signaled = True
        w.pc = next_pc
        return
    if base == "s_barrier_wait":
        w.at_barrier = True
        w.pc = next_pc
        return
    if base == "s_branch":
        w.pc = kmeta["addr_to_idx"][ins["target"]]
        return
    if base == "s_getpc_b64":
        w.write_s64(specs[0], kmeta["code_va"] + ins["addr"] + 4)
        w.pc = next_pc
        return
    if base == "s_setpc_b64":
        tgt = (w.read_s64(specs[0]) - kmeta["code_va"]) & 0xFFFFFFFFFFFFFFFF
        if tgt not in kmeta["addr_to_idx"]:
            raise SimError(f"s_setpc_b64 @ 0x{ins['addr']:x}: target 0x{tgt:x} is not an instruction of this kernel")
        w.pc = kmeta["addr_to_idx"][tgt]
        return
    if base == "s_cbranch_scc0":
        w.pc = kmeta["addr_to_idx"][ins["target"]] if w.scc == 0 else next_pc
        return
    if base == "s_cbranch_scc1":
        w.pc = kmeta["addr_to_idx"][ins["target"]] if w.scc != 0 else next_pc
        return
    if base == "s_cbranch_vccz":
        w.pc = kmeta["addr_to_idx"][ins["target"]] if (w.vcc_mask & w.wave_mask_all) == 0 else next_pc
        return
    if base == "s_cbranch_vccnz":
        w.pc = kmeta["addr_to_idx"][ins["target"]] if (w.vcc_mask & w.wave_mask_all) != 0 else next_pc
        return
    if base == "s_cbranch_execz":
        w.pc = kmeta["addr_to_idx"][ins["target"]] if (w.exec_mask & w.wave_mask_all) == 0 else next_pc
        return
    if base == "s_cbranch_execnz":
        w.pc = kmeta["addr_to_idx"][ins["target"]] if (w.exec_mask & w.wave_mask_all) != 0 else next_pc
        return

    # 1. Scalar instructions
    if base in ("s_mov_b32", "s_movk_i32"):
        w.write_s32(specs[0], w.read_s32(specs[1]))
    elif base == "s_mov_b64":
        if specs[0][0] in ("exec", "vcc") or specs[1][0] in ("exec", "vcc"):
            w.write_mask(specs[0], w.read_mask(specs[1]))
        else:
            w.write_s64(specs[0], w.read_s64(specs[1]))
    elif base == "s_and_saveexec_b32":
        old = w.exec_mask & 0xFFFFFFFF
        new = old & w.read_s32(specs[1])
        w.write_s32(specs[0], old)
        w.exec_mask = new & w.wave_mask_all
        w.scc = 1 if w.exec_mask != 0 else 0
    elif base == "s_and_saveexec_b64":
        old = w.exec_mask & w.wave_mask_all
        new = old & w.read_mask(specs[1])
        w.write_mask(specs[0], old)
        w.exec_mask = new & w.wave_mask_all
        w.scc = 1 if w.exec_mask != 0 else 0
    elif base == "s_or_saveexec_b32":
        old = w.exec_mask & 0xFFFFFFFF
        new = old | w.read_s32(specs[1])
        w.write_s32(specs[0], old)
        w.exec_mask = new & w.wave_mask_all
        w.scc = 1 if w.exec_mask != 0 else 0
    elif base == "s_or_saveexec_b64":
        old = w.exec_mask & w.wave_mask_all
        new = old | w.read_mask(specs[1])
        w.write_mask(specs[0], old)
        w.exec_mask = new & w.wave_mask_all
        w.scc = 1 if w.exec_mask != 0 else 0
    elif base == "s_cselect_b32":
        v = w.read_s32(specs[1]) if w.scc else w.read_s32(specs[2])
        w.write_s32(specs[0], v)
    elif base == "s_not_b32":
        v = (~w.read_s32(specs[1])) & 0xFFFFFFFF
        w.write_s32(specs[0], v)
        w.scc = 1 if v != 0 else 0
    elif base in ("s_ctz_i32_b32", "s_ff1_i32_b32"):
        x = w.read_s32(specs[1])
        w.write_s32(specs[0], (x & -x).bit_length() - 1 if x else 0xFFFFFFFF)
    elif base in ("s_ff1_i32_b64", "s_ctz_i32_b64"):
        x = w.read_s64(specs[1])
        w.write_s32(specs[0], (x & -x).bit_length() - 1 if x else 0xFFFFFFFF)
    elif base == "s_bcnt1_i32_b32":
        x = w.read_s32(specs[1])
        cnt = bin(x).count("1")
        w.write_s32(specs[0], cnt)
        w.scc = 1 if cnt != 0 else 0
    elif base == "s_bcnt1_i32_b64":
        x = w.read_s64(specs[1])
        cnt = bin(x).count("1")
        w.write_s32(specs[0], cnt)
        w.scc = 1 if cnt != 0 else 0
    elif base in ("s_add_u32", "s_add_i32", "s_add_co_u32", "s_add_co_i32"):
        a, b = w.read_s32(specs[1]), w.read_s32(specs[2])
        r = a + b
        w.write_s32(specs[0], r)
        w.scc = 1 if r >= 0x100000000 else 0
    elif base in ("s_sub_u32", "s_sub_i32", "s_sub_co_u32", "s_sub_co_i32"):
        a, b = w.read_s32(specs[1]), w.read_s32(specs[2])
        r = (a - b) & 0xFFFFFFFF
        w.write_s32(specs[0], r)
        w.scc = 1 if b > a else 0
    elif base in ("s_addc_u32", "s_add_co_ci_u32"):
        a, b = w.read_s32(specs[1]), w.read_s32(specs[2])
        r = a + b + w.scc
        w.write_s32(specs[0], r)
        w.scc = 1 if r >= 0x100000000 else 0
    elif base in ("s_subb_u32", "s_sub_co_ci_u32"):
        a, b = w.read_s32(specs[1]), w.read_s32(specs[2])
        r = (a - b - w.scc) & 0xFFFFFFFF
        w.write_s32(specs[0], r)
        w.scc = 1 if (b + w.scc) > a else 0
    elif base == "s_lshl_b32":
        a, sh = w.read_s32(specs[1]), w.read_s32(specs[2]) & 31
        r = (a << sh) & 0xFFFFFFFF
        w.write_s32(specs[0], r)
        w.scc = 1 if r != 0 else 0
    elif base == "s_lshr_b32":
        a, sh = w.read_s32(specs[1]), w.read_s32(specs[2]) & 31
        r = (a >> sh) & 0xFFFFFFFF
        w.write_s32(specs[0], r)
        w.scc = 1 if r != 0 else 0
    elif base == "s_ashr_i32":
        a, sh = i32(w.read_s32(specs[1])), w.read_s32(specs[2]) & 31
        r = (a >> sh) & 0xFFFFFFFF
        w.write_s32(specs[0], r)
        w.scc = 1 if r != 0 else 0
    elif base in ("s_and_b32", "s_or_b32", "s_xor_b32", "s_andn2_b32", "s_and_not1_b32"):
        a, b = w.read_s32(specs[1]), w.read_s32(specs[2])
        if base == "s_and_b32": r = a & b
        elif base == "s_or_b32": r = a | b
        elif base == "s_xor_b32": r = a ^ b
        else: r = a & (~b & 0xFFFFFFFF)
        w.write_s32(specs[0], r)
        w.scc = 1 if r != 0 else 0
    elif base in ("s_and_b64", "s_or_b64", "s_xor_b64", "s_andn2_b64", "s_and_not1_b64"):
        a, b = w.read_s64(specs[1]), w.read_s64(specs[2])
        if base == "s_and_b64": r = a & b
        elif base == "s_or_b64": r = a | b
        elif base == "s_xor_b64": r = a ^ b
        else: r = a & (~b & 0xFFFFFFFFFFFFFFFF)
        w.write_s64(specs[0], r)
        w.scc = 1 if r != 0 else 0
    elif base == "s_mul_i32":
        r = (i32(w.read_s32(specs[1])) * i32(w.read_s32(specs[2]))) & 0xFFFFFFFF
        w.write_s32(specs[0], r)
    elif base.startswith("s_cmp_"):
        if "_u64" in base:
            a, b = w.read_s64(specs[0]), w.read_s64(specs[1])
        else:
            a, b = w.read_s32(specs[0]), w.read_s32(specs[1])
        w.scc = 1 if eval_cmp_int(base, a, b) else 0
    elif base in ("s_load_b32", "s_load_dword"):
        so = w.read_s32(specs[2]) if (len(specs) >= 3 and off_imm == 0) else off_imm
        addr = (w.read_s64(specs[1]) + so) & ~3
        w.write_s32(specs[0], mem.read_u(addr, 4))
    elif base in ("s_load_b64", "s_load_dwordx2"):
        so = w.read_s32(specs[2]) if (len(specs) >= 3 and off_imm == 0) else off_imm
        addr = (w.read_s64(specs[1]) + so) & ~3
        w.write_s64(specs[0], mem.read_u(addr, 8))
    elif base in ("s_load_b128", "s_load_dwordx4"):
        so = w.read_s32(specs[2]) if (len(specs) >= 3 and off_imm == 0) else off_imm
        addr = (w.read_s64(specs[1]) + so) & ~3
        for j in range(4):
            w.sgpr[specs[0][1] + j] = mem.read_u(addr + j * 4, 4)

    # 2. Cross-lane & wave ops
    elif base == "v_readfirstlane_b32":
        src_val = 0
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                src_val = w.read_lane32(specs[1], l)
                break
        w.write_s32(specs[0], src_val)
    elif base == "v_readlane_b32":
        lane_sel = w.read_s32(specs[2]) & (w.wave_size - 1)
        w.write_s32(specs[0], w.read_lane32(specs[1], lane_sel))
    elif base == "v_writelane_b32":
        val = w.read_s32(specs[1])
        lane_sel = w.read_s32(specs[2]) & (w.wave_size - 1)
        w.write_lane32(specs[0], lane_sel, val)
    elif base == "v_mbcnt_lo_u32_b32":
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                m = w.read_lane32(specs[1], l)
                acc = w.read_lane32(specs[2], l)
                bit_lo = min(l, 32)
                w.write_lane32(specs[0], l, (acc + bin(m & ((1 << bit_lo) - 1)).count("1")) & 0xFFFFFFFF)
    elif base == "v_mbcnt_hi_u32_b32":
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                m = w.read_lane32(specs[1], l)
                acc = w.read_lane32(specs[2], l)
                hi_bits = max(0, l - 32)
                w.write_lane32(specs[0], l, (acc + bin(m & ((1 << hi_bits) - 1)).count("1")) & 0xFFFFFFFF)
    elif base == "ds_bpermute_b32":
        snap = [w.read_lane32(specs[2], l) for l in range(w.wave_size)]
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                byte_addr = w.read_lane32(specs[1], l) + off_imm
                src_l = (byte_addr >> 2) & (w.wave_size - 1)
                if w.wave_size == 64 and w.kmeta["isa_gen"] != 9:
                    # RDNA wave64: the LDS crossbar permutes within each 32-lane half (measured on gfx1101 with HIP)
                    src_l = (l & 32) | ((byte_addr >> 2) & 31)
                w.write_lane32(specs[0], l, snap[src_l])
    elif base == "v_permlane64_b32":
        # gfx11+: lane l reads lane l ^ 32 (wave64); in wave32 it is a move
        snap = [w.read_lane32(specs[1], l) for l in range(w.wave_size)]
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                w.write_lane32(specs[0], l, snap[l ^ 32] if w.wave_size == 64 else snap[l])
    elif base in ("v_wmma_f32_16x16x16_f16", "v_mfma_f32_16x16x16f16", "v_mfma_f32_16x16x16_f16"):
        if base.startswith("v_mfma_"):
            exec_mfma_cdna(w, specs[0], specs[1], specs[2], specs[3])
        elif w.wave_size == 64:
            exec_wmma_wave64(w, specs[0], specs[1], specs[2], specs[3], w.kmeta["isa_gen"])
        elif w.kmeta["isa_gen"] == 12:
            exec_wmma_rdna4(w, specs[0], specs[1], specs[2], specs[3])
        else:
            exec_wmma_rdna3(w, specs[0], specs[1], specs[2], specs[3])

    # 3. Vector compare -> lanemask
    elif base in ("v_cmp_class_f32", "v_cmp_class_f64"):
        # v_cmp_class_X_e32 (vcc) or _e64 dst, src0 (value), src1 (class mask)
        has_explicit_dst = len(specs) == 3
        dst_sp = specs[0] if has_explicit_dst else ("vcc", 0, 2 if w.wave_size == 64 else 1, False, False, 0)
        s0_sp, s1_sp = (specs[1], specs[2]) if has_explicit_dst else (specs[0], specs[1])
        is64 = base.endswith("_f64")
        mask_out = 0
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                vb = w.read_lane64(s0_sp, l) if is64 else w.read_lane32(s0_sp, l)
                if sim_fp_class(vb, is64, w.read_lane32(s1_sp, l)):
                    mask_out |= (1 << l)
        w.write_mask(dst_sp, mask_out)
    elif base.startswith("v_cmp_"):
        # Note: v_cmp_X_e32 dst_implicit(vcc) or v_cmp_X_e64 dst, s0, s1
        has_explicit_dst = len(specs) == 3
        dst_sp = specs[0] if has_explicit_dst else ("vcc", 0, 2 if w.wave_size == 64 else 1, False, False, 0)
        s0_sp, s1_sp = (specs[1], specs[2]) if has_explicit_dst else (specs[0], specs[1])
        is_f = "_f32" in base or "_f64" in base
        is_64 = "_f64" in base or "_i64" in base or "_u64" in base
        mask_out = 0
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                if is_f:
                    if is_64:
                        ok = eval_cmp_float(base, w.rf64(s0_sp, l), w.rf64(s1_sp, l))
                    else:
                        ok = eval_cmp_float(base, w.rf32(s0_sp, l), w.rf32(s1_sp, l))
                else:
                    if is_64:
                        ok = eval_cmp_int(base, w.read_lane64(s0_sp, l), w.read_lane64(s1_sp, l))
                    else:
                        ok = eval_cmp_int(base, w.read_lane32(s0_sp, l), w.read_lane32(s1_sp, l))
                if ok:
                    mask_out |= (1 << l)
        w.write_mask(dst_sp, mask_out)

    # 4. Vector ALU / Conversions / Math
    elif base == "v_mov_b32":
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                w.write_lane32(specs[0], l, w.read_lane32(specs[1], l))
    elif base == "v_swap_b32":
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                a, b = w.read_lane32(specs[0], l), w.read_lane32(specs[1], l)
                w.write_lane32(specs[0], l, b)
                w.write_lane32(specs[1], l, a)
    elif base == "v_not_b32":
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                w.write_lane32(specs[0], l, (~w.read_lane32(specs[1], l)) & 0xFFFFFFFF)
    elif base == "v_cndmask_b32":
        m_v = w.read_mask(specs[3]) if len(specs) >= 4 else (w.vcc_mask & w.wave_mask_all)
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                val = w.read_lane32(specs[2], l) if ((m_v >> l) & 1) else w.read_lane32(specs[1], l)
                w.write_lane32(specs[0], l, val)
    elif base in ("v_add_f32", "v_sub_f32", "v_subrev_f32", "v_mul_f32", "v_min_f32", "v_max_f32"):
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                fa = w.rf32(specs[1], l)
                fb = w.rf32(specs[2], l)
                if base == "v_add_f32": r = fa + fb
                elif base == "v_sub_f32": r = fa - fb
                elif base == "v_subrev_f32": r = fb - fa
                elif base == "v_mul_f32": r = fa * fb
                elif base == "v_min_f32": r = fb if math.isnan(fa) else (fa if math.isnan(fb) else min(fa, fb))
                else: r = fb if math.isnan(fa) else (fa if math.isnan(fb) else max(fa, fb))
                w.write_lane32(specs[0], l, w.fo32(f32_to_u32(r)))
    elif base in ("v_fma_f32", "v_fmac_f32"):
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                fa = w.rf32(specs[1], l)
                fb = w.rf32(specs[2], l)
                fc = w.rf32(specs[0] if base == "v_fmac_f32" else specs[3], l)
                w.write_lane32(specs[0], l, w.fo32(f32_to_u32(fma_f32_ieee(fa, fb, fc))))
    elif base in ("v_add_f64", "v_mul_f64", "v_min_f64", "v_max_f64"):
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                fa = w.rf64(specs[1], l)
                fb = w.rf64(specs[2], l)
                if base == "v_add_f64": r = fa + fb
                elif base == "v_mul_f64": r = fa * fb
                elif base == "v_min_f64": r = fb if math.isnan(fa) else (fa if math.isnan(fb) else min(fa, fb))
                else: r = fb if math.isnan(fa) else (fa if math.isnan(fb) else max(fa, fb))
                w.write_lane64(specs[0], l, w.fo64(f64_to_u64(r)))
    elif base == "v_fma_f64":
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                fa = w.rf64(specs[1], l)
                fb = w.rf64(specs[2], l)
                fc = w.rf64(specs[3], l)
                w.write_lane64(specs[0], l, w.fo64(f64_to_u64(fma_ieee(fa, fb, fc))))
    elif base == "v_rcp_f32":
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                fa = w.rf32(specs[1], l)
                w.write_lane32(specs[0], l, w.fo32(f32_to_u32(math.copysign(math.inf, fa) if fa == 0.0 else 1.0 / fa)))
    elif base == "v_rcp_f64":
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                fa = w.rf64(specs[1], l)
                w.write_lane64(specs[0], l, w.fo64(f64_to_u64(math.copysign(math.inf, fa) if fa == 0.0 else 1.0 / fa)))
    elif base in ("v_sqrt_f32", "v_rsq_f32"):
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                xb = f32_to_u32(w.rf32(specs[1], l))
                w.write_lane32(specs[0], l, w.fo32(sim_trans_f32(xb, base == "v_rsq_f32")))
    elif base in ("v_sqrt_f64", "v_rsq_f64"):
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                xb = f64_to_u64(w.rf64(specs[1], l))
                w.write_lane64(specs[0], l, w.fo64(sim_trans_f64(xb, base == "v_rsq_f64")))
    elif base == "v_ldexp_f64":
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                xb = f64_to_u64(w.rf64(specs[1], l))
                w.write_lane64(specs[0], l, w.fo64(sim_ldexp_f64(xb, i32(w.read_lane32(specs[2], l)))))
    elif base == "v_bcnt_u32_b32":
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                va = w.read_lane32(specs[1], l) & 0xFFFFFFFF
                vb = w.read_lane32(specs[2], l) & 0xFFFFFFFF
                w.write_lane32(specs[0], l, (va.bit_count() + vb) & 0xFFFFFFFF)
    elif base in ("v_ffbh_u32", "v_clz_i32_u32"):
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                va = w.read_lane32(specs[1], l) & 0xFFFFFFFF
                w.write_lane32(specs[0], l, 0xFFFFFFFF if va == 0 else (32 - va.bit_length()))
    elif base in ("v_ffbl_b32", "v_ctz_i32_b32"):
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                va = w.read_lane32(specs[1], l) & 0xFFFFFFFF
                w.write_lane32(specs[0], l, 0xFFFFFFFF if va == 0 else ((va & -va).bit_length() - 1))
    elif base in ("v_div_scale_f32", "v_div_scale_f64"):
        # S0 = the value to scale, S1 = denominator, S2 = numerator; f32: div_scale_exp_f32; f64 is not scaled
        is64 = base.endswith("_f64")
        cout = 0
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                s0v = w.rf64(specs[2], l) if is64 else w.rf32(specs[2], l)
                if not is64 and len(specs) >= 5:
                    s0v *= 2.0 ** div_scale_exp_f32(w.rf32(specs[4], l), w.rf32(specs[3], l))
                if is64:
                    w.write_lane64(specs[0], l, w.fo64(f64_to_u64(s0v)))
                else:
                    w.write_lane32(specs[0], l, w.fo32(f32_to_u32(s0v)))
        w.write_mask(specs[1], cout)
    elif base in ("v_div_fmas_f32", "v_div_fmas_f64"):
        is64 = base.endswith("_f64")
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                if is64:
                    a, b, c = (w.rf64(specs[i], l) for i in (1, 2, 3))
                    w.write_lane64(specs[0], l, w.fo64(f64_to_u64(fma_ieee(a, b, c))))
                else:
                    a, b, c = (w.rf32(specs[i], l) for i in (1, 2, 3))
                    w.write_lane32(specs[0], l, w.fo32(f32_to_u32(fma_f32_ieee(a, b, c))))
    elif base in ("v_div_fixup_f32", "v_div_fixup_f64"):
        is64 = base.endswith("_f64")
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                if is64:
                    q, b, a = (w.rf64(specs[i], l) for i in (1, 2, 3))
                    w.write_lane64(specs[0], l, w.fo64(f64_to_u64(div_fixup(q, b, a))))
                else:
                    q, b, a = (w.rf32(specs[i], l) for i in (1, 2, 3))
                    w.write_lane32(specs[0], l, w.fo32(f32_to_u32(div_fixup(q, b, a))))
    elif base in ("v_cvt_i32_f32", "v_cvt_u32_f32", "v_cvt_f32_i32", "v_cvt_f32_u32",
                  "v_cvt_f32_f64", "v_cvt_f64_f32", "v_cvt_i32_f64", "v_cvt_f64_i32",
                  "v_cvt_u32_f64", "v_cvt_f64_u32", "v_trunc_f64", "v_floor_f64"):
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                if base == "v_trunc_f64":
                    f = w.rf64(specs[1], l)
                    res = f if (math.isnan(f) or math.isinf(f) or f == 0.0) else math.copysign(float(math.trunc(f)), f)
                    w.write_lane64(specs[0], l, f64_to_u64(res))
                elif base == "v_floor_f64":
                    f = w.rf64(specs[1], l)
                    res = f if (math.isnan(f) or math.isinf(f) or f == 0.0) else (math.copysign(0.0, f) if math.floor(f) == 0 else float(math.floor(f)))
                    w.write_lane64(specs[0], l, f64_to_u64(res))
                elif base == "v_cvt_i32_f32":
                    f = w.rf32(specs[1], l)
                    v = 0 if math.isnan(f) else max(-0x80000000, min(0x7FFFFFFF, int(math.trunc(f))))
                    w.write_lane32(specs[0], l, v & 0xFFFFFFFF)
                elif base == "v_cvt_u32_f32":
                    f = w.rf32(specs[1], l)
                    v = 0 if (math.isnan(f) or f < 0) else min(0xFFFFFFFF, int(math.trunc(f)))
                    w.write_lane32(specs[0], l, v)
                elif base == "v_cvt_f32_i32":
                    w.write_lane32(specs[0], l, f32_to_u32(float(i32(w.read_lane32(specs[1], l)))))
                elif base == "v_cvt_f32_u32":
                    w.write_lane32(specs[0], l, f32_to_u32(float(w.read_lane32(specs[1], l))))
                elif base == "v_cvt_f32_f64":
                    w.write_lane32(specs[0], l, w.fo32(f32_to_u32(w.rf64(specs[1], l))))
                elif base == "v_cvt_f64_f32":
                    w.write_lane64(specs[0], l, w.fo64(f64_to_u64(float(w.rf32(specs[1], l)))))
                elif base == "v_cvt_i32_f64":
                    f = w.rf64(specs[1], l)
                    v = 0 if math.isnan(f) else max(-0x80000000, min(0x7FFFFFFF, int(math.trunc(f))))
                    w.write_lane32(specs[0], l, v & 0xFFFFFFFF)
                elif base == "v_cvt_u32_f64":
                    f = w.rf64(specs[1], l)
                    v = 0 if (math.isnan(f) or f < 0) else min(0xFFFFFFFF, int(math.trunc(f)))
                    w.write_lane32(specs[0], l, v)
                elif base == "v_cvt_f64_i32":
                    w.write_lane64(specs[0], l, f64_to_u64(float(i32(w.read_lane32(specs[1], l)))))
                else:
                    w.write_lane64(specs[0], l, f64_to_u64(float(w.read_lane32(specs[1], l))))
    elif base in ("v_add_nc_u32", "v_add_u32", "v_sub_nc_u32", "v_sub_u32", "v_subrev_nc_u32", "v_subrev_u32",
                  "v_lshlrev_b32", "v_lshrrev_b32", "v_ashrrev_i32",
                  "v_and_b32", "v_or_b32", "v_xor_b32", "v_mul_lo_u32", "v_mul_hi_u32", "v_mul_hi_i32"):
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                a, b = w.read_lane32(specs[1], l), w.read_lane32(specs[2], l)
                if base in ("v_add_nc_u32", "v_add_u32"): r = (a + b) & 0xFFFFFFFF
                elif base in ("v_sub_nc_u32", "v_sub_u32"): r = (a - b) & 0xFFFFFFFF
                elif base in ("v_subrev_nc_u32", "v_subrev_u32"): r = (b - a) & 0xFFFFFFFF
                elif base == "v_lshlrev_b32": r = (b << (a & 31)) & 0xFFFFFFFF
                elif base == "v_lshrrev_b32": r = (b >> (a & 31)) & 0xFFFFFFFF
                elif base == "v_ashrrev_i32": r = (i32(b) >> (a & 31)) & 0xFFFFFFFF
                elif base == "v_and_b32": r = a & b
                elif base == "v_or_b32": r = a | b
                elif base == "v_xor_b32": r = a ^ b
                elif base == "v_mul_lo_u32": r = (a * b) & 0xFFFFFFFF
                elif base == "v_mul_hi_u32": r = ((a * b) >> 32) & 0xFFFFFFFF
                else: r = ((i32(a) * i32(b)) >> 32) & 0xFFFFFFFF
                w.write_lane32(specs[0], l, r)
    elif base in ("v_add_co_u32", "v_sub_co_u32", "v_subrev_co_u32"):
        cmask = 0
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                a, b = w.read_lane32(specs[2], l), w.read_lane32(specs[3], l)
                if base == "v_add_co_u32":
                    r = a + b
                    c = 1 if r >= 0x100000000 else 0
                elif base == "v_sub_co_u32":
                    r = (a - b) & 0xFFFFFFFF
                    c = 1 if b > a else 0
                else:
                    r = (b - a) & 0xFFFFFFFF
                    c = 1 if a > b else 0
                w.write_lane32(specs[0], l, r)
                if c:
                    cmask |= (1 << l)
        w.write_mask(specs[1], cmask)
    elif base in ("v_add_co_ci_u32", "v_addc_co_u32", "v_sub_co_ci_u32", "v_subb_co_u32"):
        # Note: _e32 has 4 specs (dst, s0, s1, cin), _e64 has 5 specs (dst, cout, s0, s1, cin)
        has_cout = len(specs) == 5
        dst_s = specs[0]
        cout_s = specs[1] if has_cout else ("vcc", 0, 2 if w.wave_size == 64 else 1, False, False, 0)
        a_s, b_s, cin_s = (specs[2], specs[3], specs[4]) if has_cout else (specs[1], specs[2], specs[3])
        cin_m = w.read_mask(cin_s)
        cmask = 0
        is_add = "add" in base
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                a, b = w.read_lane32(a_s, l), w.read_lane32(b_s, l)
                ci = (cin_m >> l) & 1
                if is_add:
                    r = a + b + ci
                    c = 1 if r >= 0x100000000 else 0
                else:
                    r = (a - b - ci) & 0xFFFFFFFF
                    c = 1 if (b + ci) > a else 0
                w.write_lane32(dst_s, l, r)
                if c:
                    cmask |= (1 << l)
        w.write_mask(cout_s, cmask)
    elif base in ("v_bfe_u32", "v_bfe_i32"):
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                src = w.read_lane32(specs[1], l)
                sh = w.read_lane32(specs[2], l) & 31
                wd = w.read_lane32(specs[3], l) & 31
                if wd == 0:
                    r = 0
                else:
                    mask = (1 << wd) - 1
                    r = (src >> sh) & mask
                    if base == "v_bfe_i32" and (r & (1 << (wd - 1))):
                        r = (r - (1 << wd)) & 0xFFFFFFFF
                w.write_lane32(specs[0], l, r)
    elif base in ("v_lshlrev_b64", "v_lshrrev_b64", "v_ashrrev_i64"):
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                sh = w.read_lane32(specs[1], l) & 63
                val = w.read_lane64(specs[2], l)
                if base == "v_lshlrev_b64": r = val << sh
                elif base == "v_lshrrev_b64": r = val >> sh
                else: r = i64(val) >> sh
                w.write_lane64(specs[0], l, r)
    elif base in ("v_dot4_i32_i8", "v_dot4_u32_u8"):
        sgn = base == "v_dot4_i32_i8"
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                va, vb, vc = w.read_lane32(specs[1], l), w.read_lane32(specs[2], l), w.read_lane32(specs[3], l)
                acc = i32(vc) if sgn else vc
                for bi in range(4):
                    xa = i8((va >> (8 * bi)) & 0xFF) if sgn else ((va >> (8 * bi)) & 0xFF)
                    xb = i8((vb >> (8 * bi)) & 0xFF) if sgn else ((vb >> (8 * bi)) & 0xFF)
                    acc += xa * xb
                w.write_lane32(specs[0], l, acc & 0xFFFFFFFF)

    # 5. Global memory loads/stores/atomics
    elif base.startswith("global_load_"):
        # Forms: global_load_X vdst, vaddr, off [offset:N]; OR global_load_X vdst, v0, s[base:base+1] [offset:N]
        dst_sp, vaddr_sp = specs[0], specs[1]
        saddr_sp = specs[2] if len(specs) >= 3 and specs[2][0] != "null" else None
        sz = 1 if ("_u8" in base or "_i8" in base or "_ubyte" in base or "_sbyte" in base) else (
             2 if ("_u16" in base or "_i16" in base or "_ushort" in base or "_sshort" in base) else (
             8 if ("_b64" in base or "_dwordx2" in base) else (
             16 if ("_b128" in base or "_dwordx4" in base) else 4)))
        is_signed = ("_i8" in base or "_sbyte" in base or "_i16" in base or "_sshort" in base)
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                addr = (w.read_s64(saddr_sp) + w.read_lane32(vaddr_sp, l) + off_imm) if saddr_sp else (w.read_lane64(vaddr_sp, l) + off_imm)
                if sz <= 4:
                    val = mem.read_u(addr, sz)
                    if is_signed:
                        val = (i8(val) if sz == 1 else i16(val)) & 0xFFFFFFFF
                    w.write_lane32(dst_sp, l, val)
                else:
                    for j in range(sz // 4):
                        w.vgpr[l][dst_sp[1] + j] = mem.read_u(addr + j * 4, 4)
    elif base.startswith("global_store_"):
        vaddr_sp, vdata_sp = specs[0], specs[1]
        saddr_sp = specs[2] if len(specs) >= 3 and specs[2][0] != "null" else None
        sz = 1 if ("_b8" in base or "_byte" in base) else (
             2 if ("_b16" in base or "_short" in base) else (
             8 if ("_b64" in base or "_dwordx2" in base) else (
             16 if ("_b128" in base or "_dwordx4" in base) else 4)))
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                addr = (w.read_s64(saddr_sp) + w.read_lane32(vaddr_sp, l) + off_imm) if saddr_sp else (w.read_lane64(vaddr_sp, l) + off_imm)
                if sz <= 4:
                    mem.write_u(addr, sz, w.read_lane32(vdata_sp, l))
                else:
                    for j in range(sz // 4):
                        mem.write_u(addr + j * 4, 4, w.vgpr[l][vdata_sp[1] + j])
    elif base.startswith("global_atomic_"):
        # llvm-objdump prints vdst first only for the returning form (glc / sc0 / th:TH_ATOMIC_RETURN):
        # returning: vdst, vaddr, vdata[, saddr]; non-returning: vaddr, vdata[, saddr].
        amo = amd_atomic_kind(base)
        if amo is None:
            raise SimError(f"unsupported global_atomic {mnem}")
        kind, nb = amo
        is64 = nb == 8
        if _atomic_returns(mods):
            dst_sp, vaddr_sp, vdata_sp = specs[0], specs[1], specs[2]
            saddr_sp = specs[3] if len(specs) >= 4 and specs[3][0] != "null" else None
        else:
            dst_sp = None
            vaddr_sp, vdata_sp = specs[0], specs[1]
            saddr_sp = specs[2] if len(specs) >= 3 and specs[2][0] != "null" else None
        for l in range(w.wave_size):
            if (w.exec_mask >> l) & 1:
                addr = (w.read_s64(saddr_sp) + w.read_lane32(vaddr_sp, l) + off_imm) if saddr_sp else (w.read_lane64(vaddr_sp, l) + off_imm)
                old = mem.read_u(addr, nb)
                if kind == "cas":
                    new_v = w.vgpr[l][vdata_sp[1]] | ((w.vgpr[l][vdata_sp[1] + 1] << 32) if is64 else 0)
                    cmp_v = (w.vgpr[l][vdata_sp[1] + 2] | (w.vgpr[l][vdata_sp[1] + 3] << 32)) if is64 else w.vgpr[l][vdata_sp[1] + 1]
                    res = new_v if old == cmp_v else old
                else:
                    src_v = w.read_lane64(vdata_sp, l) if is64 else w.read_lane32(vdata_sp, l)
                    res = amd_atomic_apply(kind, nb, old, src_v)
                mem.write_u(addr, nb, res)
                if dst_sp is not None:
                    if is64:
                        w.write_lane64(dst_sp, l, old)
                    else:
                        w.write_lane32(dst_sp, l, old)

    # 6. LDS (DS) instructions
    elif base.startswith("ds_"):
        lds_sz = len(w.lds)
        amo = amd_atomic_kind(base)
        is_load = amo is None and ("load_" in base or "read_" in base)
        is_store = amo is None and ("store_" in base or "write_" in base)
        if is_load:
            dst_sp, addr_sp = specs[0], specs[1]
            sz = 1 if ("_i8" in base or "_u8" in base) else (2 if ("_i16" in base or "_u16" in base) else (8 if ("b64" in base or "b64" in mnem) else 4))
            is_sgn = ("_i8" in base or "_i16" in base)
            for l in range(w.wave_size):
                if (w.exec_mask >> l) & 1:
                    a = (w.read_lane32(addr_sp, l) + off_imm) & 0xFFFFFFFF
                    if a + sz > lds_sz:
                        raise MemoryFault(f"LDS read OOB at {a}+{sz} (lds={lds_sz})")
                    val = int.from_bytes(w.lds[a:a + sz], "little")
                    if sz <= 4:
                        if is_sgn:
                            val = (i8(val) if sz == 1 else i16(val)) & 0xFFFFFFFF
                        w.write_lane32(dst_sp, l, val)
                    else:
                        w.write_lane64(dst_sp, l, val)
        elif is_store:
            addr_sp, data_sp = specs[0], specs[1]
            sz = 1 if ("_b8" in base) else (2 if ("_b16" in base) else (8 if ("b64" in base) else 4))
            for l in range(w.wave_size):
                if (w.exec_mask >> l) & 1:
                    a = (w.read_lane32(addr_sp, l) + off_imm) & 0xFFFFFFFF
                    if a + sz > lds_sz:
                        raise MemoryFault(f"LDS write OOB at {a}+{sz} (lds={lds_sz})")
                    val = w.read_lane64(data_sp, l) if sz == 8 else w.read_lane32(data_sp, l)
                    w.lds[a:a + sz] = (val & ((1 << (8 * sz)) - 1)).to_bytes(sz, "little")
        else:
            # DS atomic rtn ops: dst, vaddr, vdata[, vdata2]
            if amo is None:
                raise SimError(f"unsupported ds op {mnem}")
            kind, nb = amo
            is64 = nb == 8
            dst_sp, addr_sp, d0_sp = specs[0], specs[1], specs[2]
            for l in range(w.wave_size):
                if (w.exec_mask >> l) & 1:
                    a = (w.read_lane32(addr_sp, l) + off_imm) & 0xFFFFFFFF
                    if a + nb > lds_sz:
                        raise MemoryFault(f"LDS atomic OOB at {a}+{nb} (lds={lds_sz})")
                    old = int.from_bytes(w.lds[a:a + nb], "little")
                    s0v = w.read_lane64(d0_sp, l) if is64 else w.read_lane32(d0_sp, l)
                    if kind in ("cas_cmp_new", "cas_new_cmp"):
                        s1v = w.read_lane64(specs[3], l) if is64 else w.read_lane32(specs[3], l)
                        cmp_v, new_v = (s0v, s1v) if kind == "cas_cmp_new" else (s1v, s0v)
                        res = new_v if old == cmp_v else old
                    else:
                        res = amd_atomic_apply(kind, nb, old, s0v)
                    w.lds[a:a + nb] = res.to_bytes(nb, "little")
                    if is64:
                        w.write_lane64(dst_sp, l, old)
                    else:
                        w.write_lane32(dst_sp, l, old)

    # 7. Scratch (private) loads/stores
    elif base.startswith("scratch_load_") or base.startswith("scratch_store_"):
        is_ld = base.startswith("scratch_load_")
        sz = 1 if ("u8" in base or "i8" in base or "ubyte" in base or "sbyte" in base or "_b8" in base or "_byte" in base) else (
             2 if ("u16" in base or "i16" in base or "ushort" in base or "sshort" in base or "_b16" in base or "_short" in base) else (
             8 if ("b64" in base or "dwordx2" in base) else (
             16 if ("b128" in base or "dwordx4" in base) else 4)))
        is_sgn = ("i8" in base or "i16" in base or "sbyte" in base or "sshort" in base)
        if is_ld:
            dst_sp, vaddr_sp = specs[0], specs[1]
            saddr_sp = specs[2] if len(specs) >= 3 and specs[2][0] == "s" else None
            so = w.read_s32(saddr_sp) if saddr_sp else 0
            for l in range(w.wave_size):
                if (w.exec_mask >> l) & 1:
                    vo = w.read_lane32(vaddr_sp, l) if vaddr_sp[0] == "v" else 0
                    a = (vo + so + off_imm) & 0xFFFFFFFF
                    if a + sz > len(w.scratch[l]):
                        raise MemoryFault(f"Scratch read OOB at {a}+{sz} (scratch={len(w.scratch[l])})")
                    val = int.from_bytes(w.scratch[l][a:a + sz], "little")
                    if sz <= 4:
                        if is_sgn:
                            val = (i8(val) if sz == 1 else i16(val)) & 0xFFFFFFFF
                        w.write_lane32(dst_sp, l, val)
                    elif sz == 8:
                        w.write_lane64(dst_sp, l, val)
                    else:
                        for j in range(sz // 4):
                            w.vgpr[l][dst_sp[1] + j] = (val >> (32 * j)) & 0xFFFFFFFF
        else:
            vaddr_sp, vdata_sp = specs[0], specs[1]
            saddr_sp = specs[2] if len(specs) >= 3 and specs[2][0] == "s" else None
            so = w.read_s32(saddr_sp) if saddr_sp else 0
            for l in range(w.wave_size):
                if (w.exec_mask >> l) & 1:
                    vo = w.read_lane32(vaddr_sp, l) if vaddr_sp[0] == "v" else 0
                    a = (vo + so + off_imm) & 0xFFFFFFFF
                    if a + sz > len(w.scratch[l]):
                        raise MemoryFault(f"Scratch write OOB at {a}+{sz} (scratch={len(w.scratch[l])})")
                    if sz == 16:
                        val = sum(w.vgpr[l][vdata_sp[1] + j] << (32 * j) for j in range(4))
                    else:
                        val = w.read_lane64(vdata_sp, l) if sz == 8 else w.read_lane32(vdata_sp, l)
                    w.scratch[l][a:a + sz] = (val & ((1 << (8 * sz)) - 1)).to_bytes(sz, "little")
    else:
        raise SimError(f"unimplemented AMDGPU instruction: '{ins['mnem']} {ins['ops_str']}' @ 0x{ins['addr']:x}")

    w.pc = next_pc


def run_kernel(hsaco_path: str, kernel_name: str, grid: tuple[int, int, int],
               workgroup: tuple[int, int, int], mem: SimMemory, kernarg_bytes: bytes,
               max_steps_per_wave: int = 2_000_000, exit_releases_barrier: bool = False,
               *, check_waits: bool = False):
    """exit_releases_barrier: a wave that has ended does not hold back s_barrier (RDNA ISA, S_BARRIER: "waves that
    have ended do not prevent barriers from being satisfied"; the loop watchdog ends a wave); by default a wave that
    ends while others wait at the barrier is an error, the stricter check for Strategy B kernels.

    check_waits: on RDNA, check executed register dependencies and LDS release at barriers
    against memory waits. This does not simulate timing, cache coherence, store visibility,
    ALU hazards or races. Global store/fence ordering still needs the listing verifier."""
    cpu, kernels = parse_hsaco(hsaco_path)
    if kernel_name not in kernels:
        raise SimError(f"kernel '{kernel_name}' not in {hsaco_path} (found {list(kernels.keys())})")
    km = kernels[kernel_name]
    if check_waits and km["isa_gen"] not in (10, 11, 12):
        raise SimError(f"check_waits requires RDNA, got {cpu}")
    kernarg_addr = mem.alloc(max(km["kernarg_size"], len(kernarg_bytes), 64), initial=kernarg_bytes, tag="kernarg")
    ws = km["wave_size"]
    gx, gy, gz = grid
    wx, wy, wz = workgroup
    wg_threads = wx * wy * wz
    num_waves = (wg_threads + ws - 1) // ws

    lds_sz = max(km["lds_bytes"], 4)
    scr_sz = max(km["scratch_bytes"], 4)

    for wz_id in range(gz):
        for wy_id in range(gy):
            for wx_id in range(gx):
                lds = bytearray(lds_sz)
                waves: list[WaveState] = []
                for wid in range(num_waves):
                    active_mask = 0
                    fids, lxs, lys, lzs = [], [], [], []
                    scr = [bytearray(scr_sz) for _ in range(ws)]
                    for lane in range(ws):
                        lin = wid * ws + lane
                        if lin < wg_threads:
                            active_mask |= (1 << lane)
                            lx = lin % wx
                            ly = (lin // wx) % wy
                            lz = lin // (wx * wy)
                            fids.append(lin)
                            lxs.append(lx); lys.append(ly); lzs.append(lz)
                        else:
                            fids.append(0); lxs.append(0); lys.append(0); lzs.append(0)
                    group = (wx_id, wy_id, wz_id)
                    wave = WaveState(wid, ws, active_mask, km, kernarg_addr, group,
                                     lds, scr, fids, lxs, lys, lzs)
                    if check_waits:
                        wave.waits = _RdnaWaits(wave, cpu, group)
                    waves.append(wave)

                while True:
                    all_done = all(w.done for w in waves)
                    if all_done:
                        break
                    for w in waves:
                        while not w.done and not w.at_barrier:
                            if w.steps >= max_steps_per_wave:
                                raise SimError(f"{kernel_name} ({cpu}) exceeded {max_steps_per_wave} instructions without exiting")
                            step_wave(w, mem, km)
                    if all(w.done for w in waves):
                        break
                    if all(w.at_barrier for w in waves) or exit_releases_barrier:
                        # every wave is at the barrier, or (exit_releases_barrier) every wave that has not ended
                        for w in waves:
                            w.at_barrier = False
                            w.barrier_signaled = False
                    else:
                        # If any wave finished while siblings are waiting at a barrier -> deadlock!
                        waiting = [w.wid for w in waves if w.at_barrier]
                        finished = [w.wid for w in waves if w.done]
                        if waiting and finished:
                            raise SimError(f"Barrier deadlock in {kernel_name} ({cpu}): waves {finished} exited while waves {waiting} waited")

    return {"cpu": cpu, "wave_size": ws, "waves_per_wg": num_waves}


def self_test() -> int:
    # Verify f16/f32/f64 conversion + bounds check + memory R/W
    mem = SimMemory()
    p = mem.alloc(16, tag="test")
    mem.write_u(p, 4, f32_to_u32(3.5))
    assert abs(u32_to_f32(mem.read_u(p, 4)) - 3.5) < 1e-6
    try:
        mem.read_u(p + 16, 4)
        raise AssertionError("expected MemoryFault on OOB")
    except MemoryFault:
        pass
    assert abs(f16_bits_to_f32(f32_to_f16_bits(-1.25)) + 1.25) < 1e-3
    # Atomic mnemonics of every generation decode exactly (xor is not or, 64-bit min/max keep their signedness).
    want = {
        "global_atomic_add": ("add", 4), "global_atomic_or": ("or", 4), "global_atomic_xor": ("xor", 4),
        "global_atomic_smin": ("smin", 4), "global_atomic_umax": ("umax", 4), "global_atomic_cmpswap": ("cas", 4),
        "global_atomic_swap_x2": ("swap", 8), "global_atomic_cmpswap_x2": ("cas", 8), "global_atomic_sub_x2": ("sub", 8),
        "global_atomic_smin_x2": ("smin", 8), "global_atomic_umin_x2": ("umin", 8), "global_atomic_smax_x2": ("smax", 8),
        "global_atomic_umax_x2": ("umax", 8), "global_atomic_and_x2": ("and", 8), "global_atomic_or_x2": ("or", 8),
        "global_atomic_xor_x2": ("xor", 8), "global_atomic_add_u32": ("add", 4), "global_atomic_min_i32": ("smin", 4),
        "global_atomic_max_u32": ("umax", 4), "global_atomic_xor_b32": ("xor", 4), "global_atomic_cmpswap_b32": ("cas", 4),
        "global_atomic_add_u64": ("add", 8), "global_atomic_sub_u64": ("sub", 8), "global_atomic_min_i64": ("smin", 8),
        "global_atomic_min_u64": ("umin", 8), "global_atomic_max_i64": ("smax", 8), "global_atomic_max_u64": ("umax", 8),
        "global_atomic_and_b64": ("and", 8), "global_atomic_or_b64": ("or", 8), "global_atomic_xor_b64": ("xor", 8),
        "global_atomic_swap_b64": ("swap", 8), "global_atomic_cmpswap_b64": ("cas", 8),
        "ds_add_rtn_u32": ("add", 4), "ds_min_rtn_i32": ("smin", 4), "ds_max_rtn_u32": ("umax", 4),
        "ds_xor_rtn_b32": ("xor", 4), "ds_wrxchg_rtn_b32": ("swap", 4), "ds_storexchg_rtn_b32": ("swap", 4),
        "ds_cmpst_rtn_b32": ("cas_cmp_new", 4), "ds_cmpstore_rtn_b32": ("cas_new_cmp", 4),
        "ds_add_rtn_u64": ("add", 8), "ds_sub_rtn_u64": ("sub", 8), "ds_min_rtn_i64": ("smin", 8),
        "ds_min_rtn_u64": ("umin", 8), "ds_max_rtn_i64": ("smax", 8), "ds_max_rtn_u64": ("umax", 8),
        "ds_and_rtn_b64": ("and", 8), "ds_or_rtn_b64": ("or", 8), "ds_xor_rtn_b64": ("xor", 8),
        "ds_wrxchg_rtn_b64": ("swap", 8), "ds_storexchg_rtn_b64": ("swap", 8),
        "ds_cmpst_rtn_b64": ("cas_cmp_new", 8), "ds_cmpstore_rtn_b64": ("cas_new_cmp", 8),
    }
    for mn, kn in want.items():
        assert amd_atomic_kind(mn) == kn, f"{mn}: {amd_atomic_kind(mn)} != {kn}"
    for mn in ("global_atomic_add_f32", "global_atomic_inc", "global_atomic_min_b64", "global_atomic_smin_i64",
               "ds_cmpswap_rtn_b32", "ds_min_rtn_b64", "ds_swap_rtn_b32", "global_atomic_cmpst", "ds_add_u64",
               "global_load_b64", "ds_store_b64", "ds_read_b64"):
        assert amd_atomic_kind(mn) is None, f"{mn} decoded as {amd_atomic_kind(mn)}"
    M64 = 0xFFFFFFFFFFFFFFFF
    assert amd_atomic_apply("xor", 8, 0xF0F0F0F0F0F0F0F0, 0xFF00FF00FF00FF00) == 0x0FF00FF00FF00FF0
    assert amd_atomic_apply("smin", 8, 1, M64) == M64                       # -1 < 1
    assert amd_atomic_apply("umin", 8, 1, M64) == 1
    assert amd_atomic_apply("smax", 8, 0x7FFFFFFFFFFFFFFF, 0x8000000000000000) == 0x7FFFFFFFFFFFFFFF
    assert amd_atomic_apply("smax", 8, 0xFFFFFFFF, 0x100000000) == 0x100000000   # no 32-bit truncation
    assert amd_atomic_apply("smin", 4, 1, 0xFFFFFFFF) == 0xFFFFFFFF
    assert amd_atomic_apply("sub", 8, 0, 1) == M64
    # Square-root instructions: the "hw" model stays within the documented error, "exact" is correctly rounded.
    for xb in (0x3F800000, 0x40000000, 0x00800000, 0x7F7FFFFF, 0x3F800001, 0x4B000001, 0x00000001):
        for rsq in (False, True):
            x = u32_to_f32(xb if xb >= 0x800000 else 0)
            got = sim_trans_f32(xb, rsq)
            if x == 0.0:
                assert got == (0x7F800000 if rsq else 0), (hex(xb), rsq, hex(got))
                continue
            g = Fraction(u32_to_f32(got))
            d = g * g * Fraction(x) - 1 if rsq else g * g - Fraction(x)
            nb = got - 1 if d > 0 else got + 1      # the neighbour on the other side must be across the exact value
            n = Fraction(u32_to_f32(nb))
            dn = n * n * Fraction(x) - 1 if rsq else n * n - Fraction(x)
            assert d == 0 or (d > 0) != (dn > 0), (hex(xb), rsq, hex(got))
    for xb in (0x3FF0000000000001, 0x0000000000000001, 0x7FEFFFFFFFFFFFFF, 0x400921FB54442D18):
        x = u64_to_f64(xb)
        for rsq in (False, True):
            got = u64_to_f64(sim_trans_f64(xb, rsq))
            want = 1.0 / math.sqrt(x) if rsq else math.sqrt(x)
            assert abs(got - want) <= abs(want) * 2.0 ** -22, (hex(xb), rsq, got, want)
    assert u64_to_f64(sim_ldexp_f64(f64_to_u64(1.5), -1074)) == 5e-324 * 2 and sim_ldexp_f64(f64_to_u64(3.0), 2) == f64_to_u64(12.0)
    assert sim_fp_class(0x80000000, False, 0x260) and sim_fp_class(0x7FF0000000000000, True, 0x260)
    assert not sim_fp_class(0xFFF0000000000000, True, 0x260) and not sim_fp_class(0x7FC00000, False, 0x260)
    assert sim_fp_class(0x7FC00000, False, 2) and sim_fp_class(0x00000001, False, 1 << 7)
    print("sim_amd_hsaco.py: self-test OK")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return self_test()
    print("Use tools/run_gpu_isa_sim.py or import sim_amd_hsaco as a module.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
