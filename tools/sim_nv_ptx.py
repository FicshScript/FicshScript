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
"""

import argparse
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim_amd_hsaco import SimError, SimMemory, f16_bits_to_f32, f32_to_f16_bits, f32_to_u32, u32_to_f32  # noqa: E402

M32 = 0xFFFFFFFF
M64 = 0xFFFFFFFFFFFFFFFF
TYPE_BITS = {"b8": 8, "u8": 8, "s8": 8, "b16": 16, "u16": 16, "s16": 16, "f16": 16, "b32": 32, "u32": 32, "s32": 32,
             "f32": 32, "b64": 64, "u64": 64, "s64": 64, "f64": 64, "pred": 1}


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
                raise PtxError(f"{k.name}: unsupported PTX declaration '{ln}'")
            if not ln.endswith(";"):
                raise PtxError(f"{k.name}: cannot parse '{ln}'")
            body = ln[:-1].strip()
            pred, neg = None, False
            pm = re.match(r"^@(!?)(%\w+)\s+(.*)$", body)
            if pm:
                neg, pred, body = pm.group(1) == "!", pm.group(2), pm.group(3)
            parts = body.split(None, 1)
            ops = parse_operands(parts[1]) if len(parts) > 1 else []
            k.insts.append((pred, neg, parts[0].split("."), ops, ln))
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
        self.state = "run"  # run, bar, mma, exit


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
        return None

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
        for name, poff, _sz in self.k.params:
            if name == base:
                return ("param", poff + off)
        self.err(t, f"unknown address base '{base}'")

    def put(self, t, reg, v, bits):
        t.regs[reg] = v & ((1 << bits) - 1) if bits > 1 else (1 if v else 0)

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
        if base == "bar":
            if opc[1:] not in (["sync"],) or ops not in (["0"],):
                self.err(t, "unsupported barrier form")
            t.state = "bar"
            return
        if base == "mma":
            t.state = "mma"
            return
        if base == "mov":
            self.put(t, ops[0], self.val(t, ops[1], bits), bits)
        elif base in ("add", "sub") and ty in ("u32", "s32", "u64", "s64", "b32", "b64"):
            a, b = self.val(t, ops[1], bits), self.val(t, ops[2], bits)
            self.put(t, ops[0], a + b if base == "add" else a - b, bits)
        elif base == "mul" and opc[1] == "lo":
            self.put(t, ops[0], self.val(t, ops[1], bits) * self.val(t, ops[2], bits), bits)
        elif base == "mul" and opc[1] == "wide":
            a, b = self.val(t, ops[1], bits), self.val(t, ops[2], bits)
            if ty[0] == "s":
                a, b = sext(a, bits), sext(b, bits)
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
        elif base == "setp":
            cmp = opc[1]
            if len(opc) != 3:
                self.err(t, "unsupported setp form")
            a, b = self.val(t, ops[1], bits), self.val(t, ops[2], bits)
            if ty[0] == "s":
                a, b = sext(a, bits), sext(b, bits)
            elif ty[0] == "f":
                a, b = to_f32(a), to_f32(b)
                if bits != 32:
                    self.err(t, "unsupported setp type")
            r = {"eq": a == b, "ne": a != b, "lt": a < b, "le": a <= b, "gt": a > b, "ge": a >= b,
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
            if dty[0] in "ub" and sty[0] in "ub":
                r = v
            elif dty[0] in "sub" and sty[0] == "s":
                r = sext(v, TYPE_BITS[sty])
            elif dty == "f32" and sty == "f16":
                r = f32_to_u32(f16_bits_to_f32(v))
            elif dty == "f16" and sty == "f32" and mods == ["rn"]:
                r = f32_to_f16_bits(to_f32(v))
            else:
                self.err(t, f"unsupported conversion cvt.{'.'.join(opc[1:])}")
            self.put(t, ops[0], r, db)
        elif base == "fma" and opc[1:] == ["rn", "f32"]:
            r = to_f32(self.val(t, ops[1], 32)) * to_f32(self.val(t, ops[2], 32)) + to_f32(self.val(t, ops[3], 32))
            self.put(t, ops[0], from_f32(r), 32)
        elif base in ("add", "mul") and opc[1:] == ["rn", "f32"] or (base in ("add", "mul") and opc[1:] == ["f32"]):
            a, b = to_f32(self.val(t, ops[1], 32)), to_f32(self.val(t, ops[2], 32))
            self.put(t, ops[0], from_f32(a + b if base == "add" else a * b), 32)
        elif base == "ld" and opc[1] in ("param", "global"):
            kind, a = self.addr(t, ops[1])
            nb = max(1, bits // 8)
            if opc[1] == "param":
                if kind != "param":
                    self.err(t, "ld.param from a register address")
                raw = int.from_bytes(self.params[a:a + nb], "little")
            else:
                if kind != "reg":
                    self.err(t, "ld.global from a parameter")
                raw = self.mem.read_u(a, nb)
            if ty[0] == "s" and bits < 32:
                raw = sext(raw, bits) & M32
            self.put(t, ops[0], raw, max(bits, 16 if ty == "f16" else bits))
        elif base == "st" and opc[1] == "global":
            kind, a = self.addr(t, ops[0])
            if kind != "reg":
                self.err(t, "st.global to a parameter")
            self.mem.write_u(a, max(1, bits // 8), self.val(t, ops[1], bits))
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
                    if not self.warp_mma(w):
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


def self_test() -> int:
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
