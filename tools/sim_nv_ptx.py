#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Functional interpreter for the PTX that ficshc emits (--gpu=nvidia-ptx:sm_XX).

There is no ptxas here, so the PTX backend is checked by running its text: every thread of a CTA runs the kernel's
instruction list with its own registers; `bar.sync` waits for every thread of the CTA that has not exited, and
`mma.sync.aligned` waits for all 32 threads of the warp (warps are formed from the local linear thread id) at the same
instruction, then computes the whole warp's tile with the fragment layouts of the PTX ISA (m16n8k16 and m16n8k8,
f16 inputs, f32 accumulators). An `mma.sync.aligned` that a partial warp, or a warp whose threads are at different
instructions, reaches is an error, as it is undefined on hardware. Only the instruction subset ficshc emits for the
kernels the tests run is implemented; anything else stops with "unsupported PTX".

Warp collectives (`activemask`, `shfl.sync`, `vote.sync`, `bar.warp.sync`) wait until no thread of the warp can run;
the threads waiting at the same instruction then execute it together: `activemask` gives exactly those threads, and a
`.sync` instruction needs every lane its member mask names to be there (a named lane that exited, or a shuffle that
reads a lane outside the mask, is an error: undefined on hardware). `.shared` (per CTA) and `.local` (per thread)
variables start filled with 0xA5 bytes, as memory nobody wrote holds garbage on hardware, and an access outside them
is a fault, like a global access outside every allocation (`SimMemory`). Atomics and loads/stores run one thread at a
time, so `membar`/`fence` have nothing to order.
"""

import argparse
import math
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim_nv_cubin import eval_f2x  # noqa: E402
from sim_amd_hsaco import MemoryFault, SimError, SimMemory, f16_bits_to_f32, f32_to_u32, u32_to_f32  # noqa: E402

from sim_amd_hsaco import f64_to_u64, u64_to_f64, fma_ieee, fma_f32_ieee  # noqa: E402

M32 = 0xFFFFFFFF
M64 = 0xFFFFFFFFFFFFFFFF
TYPE_BITS = {"b8": 8, "u8": 8, "s8": 8, "b16": 16, "u16": 16, "s16": 16, "f16": 16, "b32": 32, "u32": 32, "s32": 32,
             "f32": 32, "b64": 64, "u64": 64, "s64": 64, "f64": 64, "pred": 1}


def int_to_f32_bits(value):
    """Round an integer to the nearest f32 once (not through f64), ties to even."""
    m, sign = abs(value), (1 << 31) if value < 0 else 0
    drop = max(m.bit_length() - 24, 0)
    q, rest = m >> drop, m & ((1 << drop) - 1)
    if drop and (rest > 1 << (drop - 1) or (rest == 1 << (drop - 1) and q & 1)):
        q += 1
    return sign | from_f32(float(q << drop))


class PtxError(SimError):
    pass


def parse_operands(text):
    """Split an operand list at top-level commas ({...} vectors and [...] addresses stay whole)."""
    out, depth, cur = [], 0, ""
    for ch in text:
        if ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


class Kernel:
    def __init__(self, name):
        self.name = name
        self.params = []  # (name, offset, bytes)
        self.param_size = 0
        self.insts = []   # (pred, negate, opcode parts, operands, line)
        self.labels = {}
        self.vars = {}    # .shared/.local variable name -> (space, bytes)


def parse_ptx(text):
    """{kernel name: Kernel} for every .entry of a PTX module."""
    kernels = {}
    lines = [ln.split("//")[0].strip() for ln in text.splitlines()]
    i = 0
    while i < len(lines):
        m = re.match(r"(?:\.visible\s+)?\.entry\s+(\w+)\s*\(", lines[i])
        if not m:
            i += 1
            continue
        k = Kernel(m.group(1))
        i += 1
        off = 0
        while not lines[i].startswith(")"):
            pm = re.match(r"\.param\s+(?:\.align\s+(\d+)\s+)?\.(\w+)\s+(\w+)(?:\[(\d+)\])?", lines[i])
            if not pm:
                raise PtxError(f"{k.name}: cannot parse parameter '{lines[i]}'")
            ty = pm.group(2)
            size = (TYPE_BITS[ty] // 8) * (int(pm.group(4)) if pm.group(4) else 1)
            align = int(pm.group(1)) if pm.group(1) else TYPE_BITS[ty] // 8
            off = (off + align - 1) & ~(align - 1)
            k.params.append((pm.group(3), off, size))
            off += size
            i += 1
        k.param_size = off
        while lines[i] != "{":
            i += 1
        i += 1
        depth = 1
        while depth > 0:
            ln = lines[i]
            i += 1
            if ln == "{":
                depth += 1
                continue
            if ln == "}":
                depth -= 1
                continue
            if not ln or ln.startswith(".reg") or ln.startswith(".pragma"):
                continue
            lm = re.match(r"^(\w+):$", ln)
            if lm:
                k.labels[lm.group(1)] = len(k.insts)
                continue
            if ln.startswith(".shared") or ln.startswith(".local"):
                vm = re.match(r"^\.(shared|local)\s+(?:\.align\s+\d+\s+)?\.b8\s+(\w+)\[(\d+)\];$", ln)
                if not vm:
                    raise PtxError(f"{k.name}: unsupported PTX declaration '{ln}'")
                k.vars[vm.group(2)] = (vm.group(1), int(vm.group(3)))
                continue
            if not ln.endswith(";"):
                raise PtxError(f"{k.name}: cannot parse '{ln}'")
            body = ln[:-1].strip()
            pred, neg = None, False
            pm = re.match(r"^@(!?)(%\w+)\s+(.*)$", body)
            if pm:
                neg, pred, body = pm.group(1) == "!", pm.group(2), pm.group(3)
            parts = body.split(None, 1)
            ops = parse_operands(parts[1]) if len(parts) > 1 else []
            opcode = parts[0].split(".")
            # Reject invalid operands even on paths skipped by this launch.
            if opcode[0] == "mad" and any(
                    re.fullmatch(r"%(?:n?tid|n?ctaid)\.[xyz]|%laneid|%warpid|%lanemask_\w+", op) for op in ops):
                raise PtxError(f"{k.name}: special register in mad: '{ln}'")
            if opcode[0] == "ld" and opcode[-1] == "f16":
                raise PtxError(f"{k.name}: invalid f16 load: '{ln}'")
            k.insts.append((pred, neg, opcode, ops, ln))
        kernels[k.name] = k
    return kernels


class Thread:
    def __init__(self, tid, lin):
        self.tid = tid
        self.lin = lin
        self.lane = lin % 32
        self.warp = lin // 32
        self.regs = {}
        self.pc = 0
        self.state = "run"  # run, bar, mma, warp (at a warp collective), exit
        self.lmem = None


def to_f32(bits):
    return u32_to_f32(bits & M32)


def from_f32(v):
    return f32_to_u32(v)


def sext(v, bits):
    v &= (1 << bits) - 1
    return v - (1 << bits) if v >> (bits - 1) else v


class Cta:
    def __init__(self, k, ctaid, grid, block, mem, params):
        self.k, self.ctaid, self.grid, self.block, self.mem, self.params = k, ctaid, grid, block, mem, params
        self.threads = []
        bx, by, bz = block
        for z in range(bz):
            for y in range(by):
                for x in range(bx):
                    self.threads.append(Thread((x, y, z), x + y * bx + z * bx * by))
        self.smem = bytearray(b"\xa5" * sum(sz for sp, sz in k.vars.values() if sp == "shared"))
        lsz = sum(sz for sp, sz in k.vars.values() if sp == "local")
        for t in self.threads:
            t.lmem = bytearray(b"\xa5" * lsz)

    def err(self, t, msg):
        ins = self.k.insts[t.pc][4] if t.pc < len(self.k.insts) else "<end>"
        raise PtxError(f"{self.k.name} cta {self.ctaid} thread {t.tid}: {msg} at '{ins}'")

    def special(self, t, name):
        axis = {"x": 0, "y": 1, "z": 2}
        m = re.match(r"%(tid|ntid|ctaid|nctaid)\.([xyz])$", name)
        if m:
            src = {"tid": t.tid, "ntid": self.block, "ctaid": self.ctaid, "nctaid": self.grid}[m.group(1)]
            return src[axis[m.group(2)]]
        if name == "%laneid":
            return t.lane
        if name == "%warpid":
            return t.warp
        lm = re.match(r"%lanemask_(lt|le|eq|ge|gt)$", name)
        if lm:
            below = (1 << t.lane) - 1
            return {"lt": below, "le": below | (1 << t.lane), "eq": 1 << t.lane,
                    "ge": M32 & ~below, "gt": M32 & ~(below | (1 << t.lane))}[lm.group(1)]
        return None

    def var_off(self, name):
        """Offset of a .shared/.local variable in its space (variables of one space are laid out in order)."""
        sp = self.k.vars[name][0]
        off = 0
        for vn, (vsp, vsz) in self.k.vars.items():
            if vn == name:
                return off
            if vsp == sp:
                off += vsz
        return off

    def val(self, t, op, bits):
        if op.startswith("%"):
            sp = self.special(t, op)
            if sp is not None:
                return sp
            if op not in t.regs:
                self.err(t, f"read of unwritten register {op}")
            return t.regs[op]
        if re.match(r"^0[fF][0-9a-fA-F]{8}$", op):
            return int(op[2:], 16)
        if re.match(r"^0[dD][0-9a-fA-F]{16}$", op):
            return int(op[2:], 16)
        vm = re.match(r"^(\w+)(?:\+(\d+))?$", op)
        if vm and vm.group(1) in self.k.vars:
            return self.var_off(vm.group(1)) + int(vm.group(2) or 0)
        try:
            return int(op, 0) & ((1 << bits) - 1)
        except ValueError:
            self.err(t, f"unsupported operand '{op}'")

    def addr(self, t, op):
        m = re.match(r"^\[\s*([%\w]+)\s*(?:\+\s*(-?\w+))?\s*\]$", op)
        if not m:
            self.err(t, f"unsupported address '{op}'")
        off = int(m.group(2), 0) if m.group(2) else 0
        base = m.group(1)
        if base.startswith("%"):
            return ("reg", (self.val(t, base, 64) + off) & M64)
        if base in self.k.vars:
            return ("var", self.var_off(base) + off)
        for name, poff, _sz in self.k.params:
            if name == base:
                return ("param", poff + off)
        self.err(t, f"unknown address base '{base}'")

    def put(self, t, reg, v, bits):
        t.regs[reg] = v & ((1 << bits) - 1) if bits > 1 else (1 if v else 0)

    def space_buf(self, t, space, kind, a, nb):
        """(bytearray, offset) of an nb-byte access to .shared/.local; outside the space's variables is a fault."""
        if kind not in ("reg", "var"):
            self.err(t, f"{space} access through a parameter address")
        buf = self.smem if space == "shared" else t.lmem
        if a < 0 or a + nb > len(buf):
            raise MemoryFault(f"{self.k.name} cta {self.ctaid} thread {t.tid}: out-of-bounds {space} memory access at "
                              f"0x{a:x} (size={nb}, {len(buf)} bytes declared) at '{self.k.insts[t.pc][4]}'")
        return buf, a

    def mem_read(self, t, space, op, nb):
        kind, a = self.addr(t, op)
        if space == "global":
            if kind != "reg":
                self.err(t, "ld.global from a parameter")
            return self.mem.read_u(a, nb)
        buf, o = self.space_buf(t, space, kind, a, nb)
        return int.from_bytes(buf[o:o + nb], "little")

    def mem_write(self, t, space, op, nb, v):
        kind, a = self.addr(t, op)
        if space == "global":
            if kind != "reg":
                self.err(t, "st.global to a parameter")
            self.mem.write_u(a, nb, v & ((1 << (8 * nb)) - 1))
            return
        buf, o = self.space_buf(t, space, kind, a, nb)
        buf[o:o + nb] = (v & ((1 << (8 * nb)) - 1)).to_bytes(nb, "little")

    def atom(self, t, opc, ops):
        """atom.{global,shared}.<op>.<type> d, [a], b (, c for cas): returns the old value."""
        space, aop, ty = opc[1], opc[2], opc[-1]
        if space not in ("global", "shared") or len(opc) != 4:
            self.err(t, f"unsupported atomic '{'.'.join(opc)}'")
        bits = TYPE_BITS[ty]
        nb = bits // 8
        old = self.mem_read(t, space, ops[1], nb)
        b = self.val(t, ops[2], bits)
        if aop == "add" and ty == "f32":
            new = from_f32(to_f32(old) + to_f32(b))
        elif aop == "add":
            new = old + b
        elif aop == "exch":
            new = b
        elif aop == "cas":
            new = self.val(t, ops[3], bits) if old == b else old
        elif aop in ("min", "max") and ty[0] in "us":
            x, y = (sext(old, bits), sext(b, bits)) if ty[0] == "s" else (old, b)
            new = (min if aop == "min" else max)(x, y)
        elif aop in ("and", "or", "xor") and ty[0] == "b":
            new = old & b if aop == "and" else (old | b if aop == "or" else old ^ b)
        else:
            self.err(t, f"unsupported atomic '{'.'.join(opc)}'")
        self.mem_write(t, space, ops[1], nb, new)
        self.put(t, ops[0], old, bits)

    def step(self, t):
        """Run one instruction of thread t (state 'run')."""
        if t.pc >= len(self.k.insts):
            self.err(t, "ran off the end of the kernel")
        pred, neg, opc, ops, _ln = self.k.insts[t.pc]
        if pred is not None:
            p = self.val(t, pred, 1)
            if (p != 0) == neg:
                t.pc += 1
                return
        base = opc[0]
        # This simulator executes one access at a time. The order and scope
        # themselves are checked against the emitted instructions in H5.
        if base in ("ld", "st", "atom") and opc[1:4] in (["relaxed", "gpu", "global"], ["relaxed", "cta", "shared"]):
            opc = [base, *opc[3:]]
        elif base in ("ld", "st") and opc[1:3] in (["volatile", "global"], ["volatile", "shared"]):
            opc = [base, *opc[2:]]
        ty = opc[-1]
        bits = TYPE_BITS.get(ty, 32)
        nxt = t.pc + 1
        if base in ("exit", "ret"):
            t.state = "exit"
            return
        if base == "bra":
            if ops[0] not in self.k.labels:
                self.err(t, f"unknown label {ops[0]}")
            t.pc = self.k.labels[ops[0]]
            return
        if base == "bar" and opc[1:] != ["warp", "sync"]:
            if opc[1:] not in (["sync"],) or ops not in (["0"],):
                self.err(t, "unsupported barrier form")
            t.state = "bar"
            return
        if base == "mma":
            t.state = "mma"
            return
        if opc == ["match", "any", "sync", "b32"] or base in ("activemask", "shfl", "vote") or (base == "bar" and opc[1:] == ["warp", "sync"]):
            t.state = "warp"
            return
        if base in ("membar", "fence"):
            t.pc = nxt
            return
        if opc == ["mov", "b64"] and ops[0].startswith("{"):
            lo, hi = parse_operands(ops[0].strip("{}"))
            x = self.val(t, ops[1], 64)
            self.put(t, lo, x & M32, 32)
            self.put(t, hi, x >> 32, 32)
        elif opc == ["mov", "b64"] and ops[1].startswith("{"):
            lo, hi = parse_operands(ops[1].strip("{}"))
            self.put(t, ops[0], self.val(t, lo, 32) | self.val(t, hi, 32) << 32, 64)
        elif opc == ["bfind", "u32"]:
            self.put(t, ops[0], self.val(t, ops[1], 32).bit_length() - 1, 32)
        elif base in ("min", "max") and opc[1:] in (["f32"], ["f64"]):
            decode, encode = (to_f32, from_f32) if bits == 32 else (u64_to_f64, f64_to_u64)
            a, b = (decode(self.val(t, op, bits)) for op in ops[1:])
            if a != a or b != b:
                val = b if a != a else a
            elif a == b == 0:
                x, y = (self.val(t, op, bits) for op in ops[1:])
                val = decode(x | y if base == "min" else x & y)
            else:
                val = min(a, b) if base == "min" else max(a, b)
            self.put(t, ops[0], encode(val), bits)
        elif base == "mov":
            self.put(t, ops[0], self.val(t, ops[1], bits), bits)
        elif base in ("add", "sub") and ty in ("u32", "s32", "u64", "s64", "b32", "b64"):
            a, b = self.val(t, ops[1], bits), self.val(t, ops[2], bits)
            self.put(t, ops[0], a + b if base == "add" else a - b, bits)
        elif base == "mul" and opc[1] == "lo":
            self.put(t, ops[0], self.val(t, ops[1], bits) * self.val(t, ops[2], bits), bits)
        elif base == "mul" and (opc[1] == "wide" or (opc[1:] == ["hi", ty] and ty in ("u32", "u64", "s32", "s64"))):
            a, b = self.val(t, ops[1], bits), self.val(t, ops[2], bits)
            if ty[0] == "s":
                a, b = sext(a, bits), sext(b, bits)
            if opc[1] == "hi":
                self.put(t, ops[0], (a * b) >> bits, bits)
            else:
                self.put(t, ops[0], a * b, bits * 2)
        elif base == "mad" and opc[1] == "lo":
            self.put(t, ops[0], self.val(t, ops[1], bits) * self.val(t, ops[2], bits) + self.val(t, ops[3], bits), bits)
        elif base in ("shl", "shr"):
            a, s = self.val(t, ops[1], bits), self.val(t, ops[2], 32)
            if base == "shl":
                r = 0 if s >= bits else a << s
            elif ty[0] == "s":
                r = sext(a, bits) >> min(s, bits - 1)
            else:
                r = 0 if s >= bits else a >> s
            self.put(t, ops[0], r, bits)
        elif base in ("and", "or", "xor"):
            a, b = self.val(t, ops[1], bits), self.val(t, ops[2], bits)
            self.put(t, ops[0], a & b if base == "and" else (a | b if base == "or" else a ^ b), bits)
        elif base == "not":
            self.put(t, ops[0], ~self.val(t, ops[1], bits), bits)
        elif base == "neg" and ty in ("s32", "s64"):
            self.put(t, ops[0], -self.val(t, ops[1], bits), bits)
        elif base == "neg" and ty in ("f32", "f64"):
            self.put(t, ops[0], self.val(t, ops[1], bits) ^ (1 << (bits - 1)), bits)
        elif base in ("div", "rem") and ty in ("u32", "s32", "u64", "s64"):
            a, b = self.val(t, ops[1], bits), self.val(t, ops[2], bits)
            if b == 0:
                self.err(t, "integer division by zero")
            if ty[0] == "s":
                a, b = sext(a, bits), sext(b, bits)
                q = abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)
                r = q if base == "div" else a - q * b
            else:
                r = a // b if base == "div" else a % b
            self.put(t, ops[0], r, bits)
        elif base in ("min", "max") and ty in ("u32", "s32", "u64", "s64"):
            a, b = self.val(t, ops[1], bits), self.val(t, ops[2], bits)
            if ty[0] == "s":
                a, b = sext(a, bits), sext(b, bits)
            self.put(t, ops[0], min(a, b) if base == "min" else max(a, b), bits)
        elif base == "atom":
            self.atom(t, opc, ops)
        elif base == "setp":
            cmp = opc[1]
            if len(opc) != 3:
                self.err(t, "unsupported setp form")
            a, b = self.val(t, ops[1], bits), self.val(t, ops[2], bits)
            if ty[0] == "s":
                a, b = sext(a, bits), sext(b, bits)
            elif ty[0] == "f":
                decode = to_f32 if bits == 32 else u64_to_f64
                a, b = decode(a), decode(b)
            r = {"eq": a == b, "ne": a != b, "neu": a != b, "lt": a < b, "le": a <= b, "gt": a > b, "ge": a >= b,
                 "lo": a < b, "ls": a <= b, "hi": a > b, "hs": a >= b}.get(cmp)
            if r is None:
                self.err(t, f"unsupported comparison {cmp}")
            self.put(t, ops[0], r, 1)
        elif base == "selp":
            p = self.val(t, ops[3], 1)
            self.put(t, ops[0], self.val(t, ops[1], bits) if p else self.val(t, ops[2], bits), bits)
        elif base == "cvt":
            dty, sty = opc[-2], opc[-1]
            mods = opc[1:-2]
            v = self.val(t, ops[1], TYPE_BITS[sty])
            db = TYPE_BITS[dty]
            if dty[0] in "sub" and sty[0] in "ub":
                r = v
            elif dty[0] in "sub" and sty[0] == "s":
                r = sext(v, TYPE_BITS[sty])
            elif dty in ("u32", "s32", "u64", "s64") and sty in ("f32", "f64") and mods == ["rzi"]:
                value = to_f32(v) if sty == "f32" else u64_to_f64(v)
                lo, hi = (0, (1 << db) - 1) if dty[0] == "u" else (-(1 << (db - 1)), (1 << (db - 1)) - 1)
                r = 0 if value != value else lo if value <= lo else hi if value >= hi else int(value)
            elif dty in ("f32", "f64") and sty in ("u32", "s32", "u64", "s64") and mods == ["rn"]:
                value = sext(v, TYPE_BITS[sty]) if sty[0] == "s" else v
                r = f64_to_u64(float(value)) if dty == "f64" else int_to_f32_bits(value)
            elif dty == "f64" and sty == "f32":
                r = f64_to_u64(to_f32(v))
            elif dty == "f32" and sty == "f64" and mods == ["rn"]:
                r = from_f32(u64_to_f64(v))
            elif dty == "f32" and sty == "f16":
                r, _ = eval_f2x("F2F", 2, 1, 0, v)
            elif dty == "f16" and sty == "f32" and mods == ["rn"]:
                r, _ = eval_f2x("F2F", 1, 2, 0, v)
            else:
                self.err(t, f"unsupported conversion cvt.{'.'.join(opc[1:])}")
            self.put(t, ops[0], r, db)
        elif ty in ("f32", "f64") and (opc[1:-1] == ["rn"] or (len(opc) == 2 and base in ("add", "mul"))) and \
                base in ("add", "sub", "mul", "div", "sqrt", "fma"):
            decode, encode = (to_f32, from_f32) if bits == 32 else (u64_to_f64, f64_to_u64)
            a = decode(self.val(t, ops[1], bits))
            if base == "sqrt":
                r = math.nan if a < 0 else math.sqrt(a)
            else:
                b = decode(self.val(t, ops[2], bits))
                if base == "add":
                    r = a + b
                elif base == "sub":
                    r = a - b
                elif base == "mul":
                    r = a * b
                elif base == "fma":
                    fused = fma_f32_ieee if bits == 32 else fma_ieee
                    r = fused(a, b, decode(self.val(t, ops[3], bits)))
                elif b != 0:
                    r = a / b
                elif a == 0 or math.isnan(a):
                    r = math.nan
                else:
                    r = math.copysign(math.inf, a) * math.copysign(1.0, b)
            self.put(t, ops[0], encode(r), bits)
        elif base == "ld" and opc[1] in ("param", "global", "shared", "local") and len(opc) == 3:
            nb = max(1, bits // 8)
            if opc[1] == "param":
                kind, a = self.addr(t, ops[1])
                if kind != "param":
                    self.err(t, "ld.param from a register address")
                raw = int.from_bytes(self.params[a:a + nb], "little")
            else:
                raw = self.mem_read(t, opc[1], ops[1], nb)
            if bits < 32:
                # an 8/16-bit load fills the whole 32-bit register (sign-extended for .s8/.s16)
                if ty[0] == "s":
                    raw = sext(raw, bits) & M32
                self.put(t, ops[0], raw, 32)
            else:
                self.put(t, ops[0], raw, bits)
        elif base == "st" and opc[1] in ("global", "shared", "local") and len(opc) == 3:
            self.mem_write(t, opc[1], ops[0], max(1, bits // 8), self.val(t, ops[1], bits))
        else:
            self.err(t, f"unsupported PTX '{'.'.join(opc)}'")
        t.pc = nxt

    def run_mma(self, warp):
        """Execute the mma.sync.aligned all 32 threads of `warp` wait at."""
        t0 = warp[0]
        _pred, _neg, opc, ops, _ln = self.k.insts[t0.pc]
        shape = opc[3]
        if opc[:3] != ["mma", "sync", "aligned"] or opc[4:] != ["row", "col", "f32", "f16", "f16", "f32"] or \
                shape not in ("m16n8k16", "m16n8k8"):
            self.err(t0, "unsupported mma form")
        kd = 16 if shape == "m16n8k16" else 8
        vec = [[x.strip() for x in o.strip("{}").split(",")] for o in ops]
        if [len(v) for v in vec] != [4, kd // 4, kd // 8, 4]:
            self.err(t0, "mma operand counts do not match the shape")
        A = [[0.0] * kd for _ in range(16)]
        B = [[0.0] * 8 for _ in range(kd)]
        C = [[0.0] * 8 for _ in range(16)]
        for t in warp:
            g, k2 = t.lane >> 2, (t.lane & 3) * 2
            for i, r in enumerate(vec[1]):  # A: {row g, row g + 8} x {k 2t, 2t + 8}
                v = self.val(t, r, 32)
                row, col = g + 8 * (i & 1), k2 + 8 * (i >> 1)
                A[row][col], A[row][col + 1] = f16_bits_to_f32(v & 0xFFFF), f16_bits_to_f32(v >> 16)
            for i, r in enumerate(vec[2]):  # B: k 2t (+ 8), column g
                v = self.val(t, r, 32)
                B[k2 + 8 * i][g], B[k2 + 8 * i + 1][g] = f16_bits_to_f32(v & 0xFFFF), f16_bits_to_f32(v >> 16)
            for i, r in enumerate(vec[3]):  # C: rows g, g + 8; columns 2t, 2t + 1
                C[g + 8 * (i >> 1)][k2 + (i & 1)] = to_f32(self.val(t, r, 32))
        for t in warp:
            g, k2 = t.lane >> 2, (t.lane & 3) * 2
            for i, r in enumerate(vec[0]):
                row, col = g + 8 * (i >> 1), k2 + (i & 1)
                acc = C[row][col]
                for kk in range(kd):
                    acc += A[row][kk] * B[kk][col]
                self.put(t, r, from_f32(acc), 32)
            t.pc += 1
            t.state = "run"

    def warp_mma(self, w):
        """Run the mma.sync.aligned warp w waits at, if all 32 of its threads wait there; False otherwise."""
        full = [t for t in self.threads if t.warp == w]
        at = [t for t in full if t.state == "mma"]
        if not at:
            return False
        if len(full) != 32:
            self.err(at[0], f"mma.sync.aligned in warp {w}, which has {len(full)} threads, not 32")
        if len(at) != 32 or len({t.pc for t in at}) != 1:
            others = sorted({(t.state, t.pc) for t in full if t.state != "mma" or t.pc != at[0].pc})
            self.err(at[0], f"mma.sync.aligned reached by {len(at)}/32 threads of warp {w} (others: {others[:4]})")
        self.run_mma(sorted(at, key=lambda x: x.lane))
        return True

    def warp_sync(self, w):
        """Run the warp collectives warp w's threads wait at (see the module docstring); False when none can run."""
        full = [t for t in self.threads if t.warp == w]
        waiting = [t for t in full if t.state == "warp"]
        progress = False
        for pc in sorted({t.pc for t in waiting}):
            grp = sorted((t for t in waiting if t.pc == pc), key=lambda x: x.lane)
            _pred, _neg, opc, ops, _ln = self.k.insts[pc]
            here = {t.lane for t in grp}
            gmask = sum(1 << ln for ln in here)
            if opc[0] == "activemask":
                for t in grp:
                    self.put(t, ops[0], gmask, 32)
            else:
                mop = ops[0] if opc[0] == "bar" else ops[-1]
                masks = {self.val(t, mop, 32) for t in grp}
                if len(masks) != 1:
                    self.err(grp[0], f"threads at one {'.'.join(opc)} pass different member masks {sorted(masks)}")
                mask = masks.pop()
                named = {ln for ln in range(32) if mask >> ln & 1}
                if opc[0] == "match":
                    # match.sync explicitly names non-exited threads.
                    named &= {t.lane for t in full if t.state != "exit"}
                if here - named:
                    self.err(grp[0], f"{'.'.join(opc)}: lanes {sorted(here - named)} are not in the member mask {mask:#x}")
                gone = [t.lane for t in full if t.lane in named and t.state == "exit"]
                if gone or len(full) <= max(named | {0}):
                    self.err(grp[0], f"{'.'.join(opc)}: member mask {mask:#x} names lanes that exited or do not exist")
                if named - here:
                    continue  # named lanes are still at another collective of this warp
                if opc[0] == "match":
                    values = {t.lane: self.val(t, ops[1], 32) for t in grp}
                    for t in grp:
                        self.put(t, ops[0], sum(1 << l for l, v in values.items() if v == values[t.lane]), 32)
                elif opc[0] == "vote":
                    pv = {}
                    for t in grp:
                        p = ops[1]
                        inv = p.startswith("!")
                        pv[t.lane] = (self.val(t, p.lstrip("!"), 1) != 0) != inv
                    ballot = sum(1 << ln for ln, v in pv.items() if v)
                    for t in grp:
                        if opc[2] == "ballot":
                            self.put(t, ops[0], ballot, 32)
                        elif opc[2] in ("any", "all"):
                            self.put(t, ops[0], ballot != 0 if opc[2] == "any" else ballot == mask, 1)
                        else:
                            self.err(t, f"unsupported vote '{'.'.join(opc)}'")
                elif opc[0] == "shfl":
                    mode = opc[2]
                    if opc[1:] != ["sync", mode, "b32"] or mode not in ("up", "down", "bfly", "idx") or "|" in ops[0]:
                        self.err(grp[0], f"unsupported shuffle '{'.'.join(opc)}'")
                    src = {t.lane: self.val(t, ops[1], 32) for t in grp}
                    res = {}
                    for t in grp:
                        b = self.val(t, ops[2], 32)
                        c = self.val(t, ops[3], 32)
                        clamp, seg = c & 31, (c >> 8) & 31
                        max_l = (t.lane & seg) | (clamp & ~seg)
                        min_l = t.lane & seg
                        if mode == "up":
                            j = t.lane - b
                            ok = j >= max_l
                        elif mode == "down":
                            j = t.lane + b
                            ok = j <= max_l
                        elif mode == "bfly":
                            j = t.lane ^ b
                            ok = j <= max_l
                        else:
                            j = min_l | (b & 31 & ~seg)
                            ok = j <= max_l
                        if not ok:
                            j = t.lane
                        if j not in src:
                            self.err(t, f"shfl.sync reads lane {j}, which is not in the member mask {mask:#x}")
                        res[t.lane] = src[j]
                    for t in grp:
                        self.put(t, ops[0], res[t.lane], 32)
            for t in grp:
                t.pc += 1
                t.state = "run"
            progress = True
        return progress

    def run(self, max_steps):
        """Warps run one after another, each until every thread waits at bar.sync or has exited, so a warp sees all
        memory writes of the warps before it (an order hardware may pick)."""
        steps = 0
        nwarps = (len(self.threads) + 31) // 32
        while True:
            for w in range(nwarps):
                ts = self.threads[w * 32:w * 32 + 32]
                while True:
                    for t in ts:
                        while t.state == "run":
                            self.step(t)
                            steps += 1
                            if steps > max_steps:
                                self.err(t, f"more than {max_steps} steps (endless loop?)")
                    if not (self.warp_mma(w) or self.warp_sync(w)):
                        break
            live = [t for t in self.threads if t.state != "exit"]
            if not live:
                return steps
            if all(t.state == "bar" for t in live):
                if len({t.pc for t in live}) != 1:
                    self.err(live[0], "threads wait at different bar.sync instructions")
                for t in live:
                    t.state = "run"
                    t.pc += 1
                continue
            self.err(live[0], f"deadlock: states {sorted({t.state for t in live})}")


def run_kernel(ptx_text, kname, grid, block, mem, params, max_steps=50_000_000):
    """Run kernel `kname` of a PTX module over `grid` CTAs of `block` threads; params is the packed parameter buffer
    (each .param at its natural alignment, in order)."""
    ks = parse_ptx(ptx_text)
    if kname not in ks:
        raise PtxError(f"no kernel '{kname}' in the module (have {sorted(ks)})")
    k = ks[kname]
    if len(params) < k.param_size:
        raise PtxError(f"{kname}: {len(params)} parameter bytes, the kernel declares {k.param_size}")
    steps = 0
    for z in range(grid[2]):
        for y in range(grid[1]):
            for x in range(grid[0]):
                steps += Cta(k, (x, y, z), grid, block, mem, bytes(params)).run(max_steps)
    return {"steps": steps}


SELF_TEST_PTX = """
.version 7.8
.target sm_80
.address_size 64
.visible .entry t(
	.param .u64 __fp0
)
{
	.reg .b32 %r<8>;
	.reg .f32 %c<4>, %d<4>;
	.reg .b64 %rd<4>;
	.reg .pred %p<2>;
	ld.param.u64 %rd0, [__fp0];
	mov.u32 %r0, %laneid;
	mov.u32 %r1, %tid.x;
	setp.ge.u32 %p0, %r1, 32;
	@%p0 bra DONE;
	mov.b32 %r2, 0x40004000;
	mov.b32 %r3, 0x38003800;
	mov.b32 %r4, 0f3F800000;
	mov.b32 %c0, %r4;
	mov.b32 %c1, %r4;
	mov.b32 %c2, %r4;
	mov.b32 %c3, %r4;
	mma.sync.aligned.m16n8k16.row.col.f32.f16.f16.f32 {%d0, %d1, %d2, %d3}, {%r2, %r2, %r2, %r2}, {%r3, %r3}, {%c0, %c1, %c2, %c3};
	mul.wide.u32 %rd1, %r0, 4;
	add.u64 %rd2, %rd0, %rd1;
	st.global.f32 [%rd2], %d3;
DONE:
	bar.sync 0;
	exit;
}
"""


SELF_TEST_PTX2 = """
.version 7.8
.target sm_80
.address_size 64
.visible .entry t2(
	.param .u64 __fp0
)
{
	.reg .b32 %r<16>;
	.reg .b64 %rd<8>;
	.reg .pred %p<4>;
	.shared .align 16 .b8 __ficsh_smem[256];
	.local .align 16 .b8 __ficsh_loc[16];
	ld.param.u64 %rd0, [__fp0];
	mov.u32 %r0, %tid.x;
	mov.u64 %rd1, __ficsh_smem+0;
	mul.wide.u32 %rd2, %r0, 4;
	add.u64 %rd3, %rd1, %rd2;
	st.shared.b32 [%rd3], %r0;
	mov.u64 %rd4, __ficsh_loc+4;
	st.local.b32 [%rd4], %r0;
	ld.local.b32 %r1, [__ficsh_loc+4];
	bar.sync 0;
	mov.u32 %r2, 1;
	atom.shared.add.u32 %r3, [%rd1+252], %r2;
	activemask.b32 %r4;
	shfl.sync.bfly.b32 %r5, %r1, 1, 31, %r4;
	setp.lt.u32 %p0, %r0, 10;
	vote.sync.ballot.b32 %r6, %p0, %r4;
	vote.sync.any.pred %p1, %p0, %r4;
	selp.u32 %r7, 1, 0, %p1;
	div.u32 %r8, %r0, 3;
	neg.s32 %r9, %r0;
	mul.wide.u32 %rd5, %r0, 32;
	add.u64 %rd6, %rd0, %rd5;
	st.global.b32 [%rd6], %r1;
	st.global.b32 [%rd6+4], %r3;
	st.global.b32 [%rd6+8], %r4;
	st.global.b32 [%rd6+12], %r5;
	st.global.b32 [%rd6+16], %r6;
	st.global.b32 [%rd6+20], %r7;
	st.global.b32 [%rd6+24], %r8;
	st.global.b32 [%rd6+28], %r9;
	bar.sync 0;
	setp.ne.u32 %p2, %r0, 0;
	@%p2 bra DONE;
	ld.shared.b32 %r10, [__ficsh_smem+252];
	st.global.b32 [%rd0+2048], %r10;
DONE:
	exit;
}
.visible .entry t3(
	.param .u64 __fp0
)
{
	.reg .b32 %r<2>;
	.shared .align 16 .b8 __ficsh_smem[256];
	ld.shared.b32 %r0, [__ficsh_smem+256];
	exit;
}
"""


def self_test() -> int:
    # The interpreter used to accept both forms even though ptxas rejects them.
    for bad, reason in (("mad.lo.u32 %r1, %r0, %r0, %tid.x;", "special register in mad"),
                        ("ld.global.f16 %r1, [%rd0];", "invalid f16 load")):
        try:
            parse_ptx(SELF_TEST_PTX.replace("mov.u32 %r1, %tid.x;", bad))
        except PtxError as e:
            assert reason in str(e), e
        else:
            raise AssertionError(f"accepted invalid PTX: {bad}")
    # A = 2.0, B = 0.5, C = 1.0: every element of D = 1 + 16 * (2 * 0.5) = 17; warp 1 skips the mma
    mem = SimMemory()
    p = mem.alloc(128)
    run_kernel(SELF_TEST_PTX, "t", (1, 1, 1), (64, 1, 1), mem, struct.pack("<Q", p))
    got = struct.unpack("<32f", mem.read_bytes(p, 128))
    assert all(v == 17.0 for v in got), got
    # the same kernel with 48 threads: warp 1 is partial but skips the mma; with 16 the only warp is partial
    run_kernel(SELF_TEST_PTX, "t", (1, 1, 1), (48, 1, 1), mem, struct.pack("<Q", p))
    try:
        run_kernel(SELF_TEST_PTX, "t", (1, 1, 1), (16, 1, 1), mem, struct.pack("<Q", p))
    except PtxError as e:
        assert "has 16 threads" in str(e), e
    else:
        raise AssertionError("mma.sync.aligned in a 16-thread warp was not rejected")
    # @shared/local memory, a contended @shared atomic, activemask, shuffle, votes, div/neg (64 threads, 2 warps)
    p = mem.alloc(2052)
    run_kernel(SELF_TEST_PTX2, "t2", (1, 1, 1), (64, 1, 1), mem, struct.pack("<Q", p))
    rows = [struct.unpack("<8I", mem.read_bytes(p + 32 * i, 32)) for i in range(64)]
    for i, row in enumerate(rows):
        want = (i, None, M32, i ^ 1, 0x3FF if i < 32 else 0, 1 if i < 32 else 0, i // 3, -i & M32)
        assert all(w is None or g == w for g, w in zip(row, want)), (i, row, want)
    assert sorted(r[1] for r in rows) == list(range(63, 127)), "atomic add did not return each old value once"
    assert mem.read_u(p + 2048, 4) == 127
    # @shared memory outside the kernel's variables faults
    try:
        run_kernel(SELF_TEST_PTX2, "t3", (1, 1, 1), (32, 1, 1), mem, struct.pack("<Q", p))
    except MemoryFault as e:
        assert "out-of-bounds shared" in str(e), e
    else:
        raise AssertionError("an out-of-bounds ld.shared did not fault")
    print("sim_nv_ptx.py: self-test OK")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return self_test()
    print("Use tools/run_gpu_isa_sim.py or import sim_nv_ptx as a module.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
