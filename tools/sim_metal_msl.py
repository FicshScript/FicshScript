#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""CPU reference simulator for the emitted Metal Shading Language subset.

Executes the actual MSL text emitted by ficshc on a deterministic workgroup /
SIMD-group model.  It models threadgroup barriers, SIMD-group collectives,
32-bit atomics, trap records and byte-addressed GPU pointers; it does not
model GPU timing or a weak hardware memory model.
"""

from __future__ import annotations

import argparse
import math
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from metal_msl import (
    Assign, Binary, Block, BoolLit, BreakStmt, Call, Cast, ContinueStmt, Decl,
    Expr, ExprStmt, IfStmt, Index, KernelDef, Member, MethodCall, Module, Name, NullInit,
    NumLit, ParseError, Postfix, ReturnStmt, SwitchStmt, Ternary, TypeSpec,
    Unary, WhileStmt, parse_msl,
)
from verify_metal_msl import ATOMIC_ELEM, INT_INFO, Verifier, verify_bundle_bytes


class SimError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Values and helpers
# ---------------------------------------------------------------------------

class _Break(Exception):
    pass


class _Continue(Exception):
    pass


class _Return(Exception):
    def __init__(self, value: Any = None):
        super().__init__()
        self.value = value


class _Discard(Exception):
    pass


@dataclass
class DerivReq:
    kind: str  # dfdx / dfdy / fwidth
    site: int
    val: float


class MeshOutput:
    def __init__(self, max_verts: int = 64, max_prims: int = 64):
        self.max_verts = max_verts
        self.max_prims = max_prims
        self.verts: dict[int, tuple[float, float, float, float]] = {}
        self.varys: dict[int, dict[str, tuple[float, float, float, float]]] = {}
        self.indices: dict[int, int] = {}
        self.prim_count: int = 0

    def set_vertex(self, vid: int, v: StructVal) -> None:
        if 0 <= vid < self.max_verts and "position" in v.fields:
            p = v.fields["position"]
            self.verts[vid] = tuple(float(c) for c in p.vals)
            vd: dict[str, tuple[float, float, float, float]] = {}
            for fn, fv in v.fields.items():
                if fn != "position" and isinstance(fv, VectorVal) and len(fv.vals) == 4:
                    vd[fn] = tuple(float(c) for c in fv.vals)
            self.varys[vid] = vd

    def set_index(self, idx: int, vid: int) -> None:
        if 0 <= idx < self.max_prims * 3:
            self.indices[idx] = int(vid)

    def set_primitive_count(self, cnt: int) -> None:
        self.prim_count = max(0, min(self.max_prims, int(cnt)))


class MeshGridProps:
    def __init__(self):
        self.grid: tuple[int, int, int] = (0, 0, 0)

    def set_threadgroups_per_grid(self, g: VectorVal) -> None:
        self.grid = (int(g.vals[0]), int(g.vals[1]), int(g.vals[2]))


class Sampler2D:
    def __init__(self, filt: str = "nearest", address: str = "clamp", compare: str = "lequal"):
        self.filt = filt
        self.address = address
        self.compare = compare


class Texture2D:
    def __init__(self, width: int, height: int, data: list[tuple[float, float, float, float]] | None = None,
                 mips: list[tuple[int, int, list[tuple[float, float, float, float]]]] | None = None,
                 is_depth: bool = False):
        self.width = width
        self.height = height
        self.is_depth = is_depth
        if data is not None:
            self.data = [tuple(f32(c) for c in px) for px in data]
        else:
            self.data = [(0.0, 0.0, 0.0, 1.0)] * (width * height)
        self.mips = mips  # optional list of (w, h, data) for lod >= 1

    def _mip(self, lod: int) -> tuple[int, int, list[tuple[float, float, float, float]]]:
        if lod <= 0 or not self.mips:
            return self.width, self.height, self.data
        idx = min(lod - 1, len(self.mips) - 1)
        return self.mips[idx]

    def _wrap(self, idx: int, size: int, address: str) -> int:
        if address == "repeat":
            return idx % size
        return max(0, min(size - 1, idx))

    def read(self, x: int, y: int) -> tuple[float, float, float, float]:
        if x < 0 or y < 0 or x >= self.width or y >= self.height:
            return (0.0, 0.0, 0.0, 0.0)
        return self.data[y * self.width + x]

    def write(self, x: int, y: int, rgba: tuple[float, float, float, float]) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            self.data[y * self.width + x] = tuple(f32(c) for c in rgba)

    def sample(self, samp: Sampler2D, u: float, v: float, lod: float = 0.0) -> tuple[float, float, float, float]:
        w, h, buf = self._mip(int(max(0.0, round(lod))))
        if samp.filt == "linear":
            fx = u * w - 0.5
            fy = v * h - 0.5
            x0 = math.floor(fx)
            y0 = math.floor(fy)
            tx = fx - x0
            ty = fy - y0
            c00 = buf[self._wrap(y0, h, samp.address) * w + self._wrap(x0, w, samp.address)]
            c10 = buf[self._wrap(y0, h, samp.address) * w + self._wrap(x0 + 1, w, samp.address)]
            c01 = buf[self._wrap(y0 + 1, h, samp.address) * w + self._wrap(x0, w, samp.address)]
            c11 = buf[self._wrap(y0 + 1, h, samp.address) * w + self._wrap(x0 + 1, w, samp.address)]
            out = []
            for k in range(4):
                top = c00[k] * (1.0 - tx) + c10[k] * tx
                bot = c01[k] * (1.0 - tx) + c11[k] * tx
                out.append(f32(top * (1.0 - ty) + bot * ty))
            return tuple(out)
        ix = self._wrap(math.floor(u * w), w, samp.address)
        iy = self._wrap(math.floor(v * h), h, samp.address)
        return buf[iy * w + ix]

    def gather(self, samp: Sampler2D, u: float, v: float) -> tuple[float, float, float, float]:
        w, h, buf = self.width, self.height, self.data
        x0 = math.floor(u * w - 0.5)
        y0 = math.floor(v * h - 0.5)
        # Metal gather order: (0,1), (1,1), (1,0), (0,0) red channel
        pts = [(x0, y0 + 1), (x0 + 1, y0 + 1), (x0 + 1, y0), (x0, y0)]
        return tuple(f32(buf[self._wrap(py, h, samp.address) * w + self._wrap(px, w, samp.address)][0]) for px, py in pts)

    def sample_compare(self, samp: Sampler2D, u: float, v: float, cmp_val: float) -> float:
        d = self.sample(samp, u, v)[0]
        if samp.compare == "less":
            return 1.0 if cmp_val < d else 0.0
        if samp.compare == "greater":
            return 1.0 if cmp_val > d else 0.0
        if samp.compare == "gequal":
            return 1.0 if cmp_val >= d else 0.0
        return 1.0 if cmp_val <= d else 0.0


def f32(x: float) -> float:
    return struct.unpack("<f", struct.pack("<f", float(x)))[0]


def f16(x: float) -> float:
    return struct.unpack("<e", struct.pack("<e", float(x)))[0]


def to_unsigned(v: Any, bits: int) -> int:
    if isinstance(v, bool):
        v = int(v)
    if isinstance(v, float):
        v = math.trunc(v)
    m = (1 << bits) - 1
    return int(v) & m


def to_signed(v: Any, bits: int) -> int:
    u = to_unsigned(v, bits)
    if u & (1 << (bits - 1)):
        return u - (1 << bits)
    return u


def c_div(a: int, b: int) -> int:
    if b == 0:
        raise SimError("integer division by zero")
    q = abs(a) // abs(b)
    return -q if (a < 0) ^ (b < 0) else q


def c_rem(a: int, b: int) -> int:
    return a - c_div(a, b) * b


@dataclass
class VectorVal:
    ty: str  # uint3 / ushort3 / float4
    vals: tuple[Any, ...]


@dataclass
class StructVal:
    ty: str
    fields: dict[str, Any]


@dataclass
class ArrayVal:
    elem_ty: TypeSpec
    count: int
    buf: bytearray
    addr: int
    readonly: bool = False


@dataclass
class Cell:
    ty: TypeSpec
    value: Any
    addr: int = 0


class Env:
    def __init__(self) -> None:
        self.scopes: list[dict[str, Cell]] = []

    def push(self) -> None:
        self.scopes.append({})

    def pop(self) -> None:
        self.scopes.pop()

    def declare(self, name: str, ty: TypeSpec, value: Any) -> Cell:
        c = Cell(ty=ty, value=value)
        self.scopes[-1][name] = c
        return c

    def find(self, name: str) -> Cell | None:
        for sc in reversed(self.scopes):
            if name in sc:
                return sc[name]
        return None

    def get(self, name: str) -> Any:
        c = self.find(name)
        if c is None:
            raise SimError(f"undeclared variable {name}")
        return c.value

    def set(self, name: str, value: Any) -> None:
        c = self.find(name)
        if c is None:
            raise SimError(f"undeclared variable {name}")
        c.value = value


class Memory:
    def __init__(self) -> None:
        self.regions: list[tuple[int, bytearray, str]] = []
        self._next_global = 0x10000000

    def add_region(self, addr: int, size: int, kind: str) -> bytearray:
        size = max(1, int(size))
        buf = bytearray(size)
        self.regions.append((addr, buf, kind))
        return buf

    def alloc(self, data: bytes | bytearray | int, align: int = 64, kind: str = "global") -> int:
        size = data if isinstance(data, int) else len(data)
        size = max(1, size)
        if kind == "global":
            addr = (self._next_global + align - 1) // align * align
            self._next_global = ((addr + size + 0xFFF) // 0x1000 + 16) * 0x1000
        else:
            addr = 0
        buf = self.add_region(addr, size, kind)
        if not isinstance(data, int):
            buf[:len(data)] = data
        return addr

    def find(self, addr: int, n: int = 1) -> tuple[bytearray, int, str]:
        for base, buf, kind in self.regions:
            if base <= addr and addr + n <= base + len(buf):
                return buf, addr - base, kind
        raise SimError(f"memory access at {addr:#x} ({n} bytes) is outside every allocation")

    def read_bytes(self, addr: int, n: int) -> bytes:
        buf, off, _ = self.find(addr, n)
        return bytes(buf[off:off + n])

    def write_bytes(self, addr: int, data: bytes) -> None:
        buf, off, _ = self.find(addr, len(data))
        buf[off:off + len(data)] = data

    def read_u32(self, addr: int) -> int:
        return struct.unpack("<I", self.read_bytes(addr, 4))[0]

    def write_u32(self, addr: int, v: int) -> None:
        self.write_bytes(addr, struct.pack("<I", v & 0xFFFFFFFF))


# ---------------------------------------------------------------------------
# Requests yielded by thread generators
# ---------------------------------------------------------------------------

@dataclass
class BarrierReq:
    scope: str  # workgroup / subgroup
    site: int
    flags: tuple[str, ...]


@dataclass
class SimdReq:
    kind: str
    site: int
    args: list[Any]


# ---------------------------------------------------------------------------
# Thread execution context
# ---------------------------------------------------------------------------

@dataclass
class ThreadCtx:
    sim: "MetalSim"
    thread_id: int
    wg_linear: int
    wg_id: tuple[int, int, int]
    wg_size: tuple[int, int, int]
    groups: tuple[int, int, int]
    gid: tuple[int, int, int]
    lid: tuple[int, int, int]
    local_linear: int
    simd_size: int
    simd_lane: int
    simd_gid: int
    simd_groups: int
    smem_addr: int
    smem_buf: bytearray | None
    priv_addr: int
    priv_buf: bytearray
    trap_addr: int
    env: Env
    local_cells: dict[int, Cell] = field(default_factory=dict)
    next_cell_addr: int = 0
    _cell_alloc: int = 0

    def alloc_cell(self, cell: Cell) -> int:
        if cell.addr == 0:
            base = self.priv_addr + len(self.priv_buf) + self._cell_alloc * 16
            self._cell_alloc += 1
            cell.addr = base
            self.local_cells[base] = cell
        return cell.addr


# ---------------------------------------------------------------------------
# Simulator
# ---------------------------------------------------------------------------

class MetalSim:
    def __init__(self, mod: Module, simd_size: int = 32):
        self.mod = mod
        self.simd_size = simd_size
        self.ver = mod.meta.ver or 32
        self.mem = Memory()
        self.trap_addr = 0
        self.wg_shared_alloc: dict[int, tuple[int, bytearray]] = {}
        self._next_shared = 0x400000000000
        self._next_priv = 0x500000000000
        self.verifier = Verifier(mod)
        self.textures: dict[int, Texture2D] = {}
        self.samplers: dict[int, Sampler2D] = {}

    def bind_texture(self, slot: int, tex: Texture2D) -> None:
        self.textures[slot] = tex

    def bind_sampler(self, slot: int, samp: Sampler2D) -> None:
        self.samplers[slot] = samp

    def _bind_resources(self, ctx: ThreadCtx, kdef: KernelDef) -> None:
        for p in kdef.params:
            if p.type.base == "mesh":
                ctx.env.declare(p.name, p.type, getattr(self, "_active_mesh", MeshOutput()))
                continue
            if p.type.base == "mesh_grid_properties":
                ctx.env.declare(p.name, p.type, getattr(self, "_active_mgp", MeshGridProps()))
                continue
            if p.attrs and p.attrs[0].replace(" ", "") == "payload":
                payload = getattr(self, "_active_payload", None)
                if payload is None:
                    pbuf = bytearray(16 * 4)
                    payload = StructVal("__ficsh_payload", {"data": ArrayVal(elem_ty=TypeSpec(base="uint"), count=16, buf=pbuf, addr=0)})
                    self._active_payload = payload
                ctx.env.declare(p.name, p.type, payload)
                continue
            if not p.attrs:
                continue
            attr = p.attrs[0].replace(" ", "")
            if attr.startswith("texture(") and attr.endswith(")"):
                slot = int(attr[8:-1])
                tex = self.textures.get(slot)
                if tex is None:
                    tex = Texture2D(1, 1, [(0.0, 0.0, 0.0, 1.0)], is_depth=(p.type.base == "depth2d"))
                ctx.env.declare(p.name, p.type, tex)
            elif attr.startswith("sampler(") and attr.endswith(")"):
                slot = int(attr[8:-1])
                samp = self.samplers.get(slot, Sampler2D())
                ctx.env.declare(p.name, p.type, samp)

    def check(self) -> None:
        issues = self.verifier.check()
        if issues:
            raise SimError("MSL verification failed: " + "; ".join(str(i) for i in issues[:6]))

    def alloc_global(self, data: bytes | bytearray | int = 1024, align: int = 64) -> int:
        return self.mem.alloc(data, align=align, kind="global")

    def write_bytes(self, addr: int, data: bytes) -> None:
        self.mem.write_bytes(addr, data)

    def read_bytes(self, addr: int, n: int) -> bytes:
        return self.mem.read_bytes(addr, n)

    def read_struct(self, addr: int, fmt: str) -> tuple:
        return struct.unpack(fmt, self.read_bytes(addr, struct.calcsize(fmt)))

    def _alloc_shared(self, wg_linear: int, size: int) -> tuple[int, bytearray]:
        if wg_linear in self.wg_shared_alloc:
            return self.wg_shared_alloc[wg_linear]
        addr = self._next_shared
        self._next_shared += 0x100000
        buf = self.mem.add_region(addr, max(1, size), "shared")
        self.wg_shared_alloc[wg_linear] = (addr, buf)
        return addr, buf

    def _alloc_priv(self) -> tuple[int, bytearray]:
        addr = self._next_priv
        self._next_priv += 0x1000
        buf = bytearray()  # replaced by caller's region
        return addr, buf

    def _decl_byte_size(self, k: KernelDef, name: str) -> int:
        for s in (k.body.stmts if k.body else []):
            if isinstance(s, Decl) and s.name == name and s.type is not None and s.type.array is not None:
                return max(1, s.type.array)
        return 0

    def launch(self, kernel_name: str, args: bytes = b"", *,
               wg: tuple[int, int, int] | None = None,
               groups: tuple[int, int, int] = (1, 1, 1),
               trap: bytes | None = None,
               simd_size: int | None = None) -> bytes:
        self.check()
        kdef = next((k for k in self.mod.kernels if k.name == kernel_name), None)
        if kdef is None:
            raise SimError(f"kernel {kernel_name} not found")
        kmeta = next((m for m in self.mod.meta.kernels if m.name == kernel_name), None)
        if kmeta is None:
            raise SimError(f"kernel {kernel_name} has no metadata")
        if wg is None:
            wg = kmeta.wg
        if wg[0] <= 0 or wg[1] <= 0 or wg[2] <= 0:
            raise SimError("workgroup size must be positive")
        if groups[0] <= 0 or groups[1] <= 0 or groups[2] <= 0:
            raise SimError("group count must be positive")
        threads = wg[0] * wg[1] * wg[2]
        if threads > 1024:
            raise SimError(f"workgroup has {threads} threads (Metal limit 1024)")
        ss = simd_size if simd_size is not None else self.simd_size
        if ss not in (8, 16, 32, 64):
            raise SimError(f"unsupported SIMD width {ss}")
        if kmeta.req_sg not in (0, ss):
            raise SimError(f"kernel requires subgroup size {kmeta.req_sg}, device/SIMD width is {ss}")
        if len(args) < kmeta.arg_bytes:
            raise SimError(f"argument buffer has {len(args)} bytes, metadata needs {kmeta.arg_bytes}")

        self._launch_groups = groups
        self.trap_addr = self.mem.alloc(64, align=64, kind="global")
        if trap is not None:
            self.write_bytes(self.trap_addr, trap[:64])

        priv_size = max(1, self._decl_byte_size(kdef, "__priv"))
        smem_size = self._decl_byte_size(kdef, "__smem")

        for gz in range(groups[2]):
            for gy in range(groups[1]):
                for gx in range(groups[0]):
                    wg_id = (gx, gy, gz)
                    wg_linear = gx + gy * groups[0] + gz * groups[0] * groups[1]
                    smem_addr, smem_buf = self._alloc_shared(wg_linear, smem_size) if smem_size > 0 else (0, None)
                    # Clear shared memory for deterministic repeated launches.
                    if smem_buf is not None:
                        for i in range(len(smem_buf)):
                            smem_buf[i] = 0
                    self._run_workgroup(kdef, kmeta, args, wg, wg_id, smem_addr, smem_buf,
                                       priv_size, ss)
        return bytes(self.read_bytes(self.trap_addr, 64))

    def _run_stage(self, entry_name: str, expected_stage: str, args: bytes, extra_env: dict[str, tuple[TypeSpec, Any]],
                   coords: tuple[int, int, int] = (0, 0, 0)) -> tuple[Any, bytes]:
        kdef = next((k for k in self.mod.kernels if k.name == entry_name), None)
        if kdef is None:
            raise SimError(f"unknown entry point {entry_name}")
        if kdef.stage != expected_stage:
            raise SimError(f"{entry_name} is [[{kdef.stage}]], expected [[{expected_stage}]]")
        kmeta = next((m for m in self.mod.meta.kernels if m.name == entry_name), None)
        if kmeta is None:
            raise SimError(f"missing metadata for {entry_name}")
        if len(args) < kmeta.arg_bytes:
            raise SimError(f"argument buffer has {len(args)} bytes, metadata needs {kmeta.arg_bytes}")
        trap_addr = self.mem.alloc(64, align=64, kind="global")
        self.trap_addr = trap_addr
        priv_size = max(1, self._decl_byte_size(kdef, "__priv"))
        paddr = self._next_priv
        self._next_priv += max(0x1000, ((priv_size + 0xFFF) & ~0xFFF))
        pbuf = self.mem.add_region(paddr, priv_size, "local")
        env = Env()
        ctx = ThreadCtx(
            sim=self, thread_id=0, wg_linear=0,
            wg_id=(0, 0, 0), wg_size=(1, 1, 1), groups=(1, 1, 1),
            gid=coords, lid=(0, 0, 0), local_linear=0,
            simd_size=self.simd_size, simd_lane=0, simd_gid=0, simd_groups=1,
            smem_addr=0, smem_buf=None, priv_addr=paddr, priv_buf=pbuf,
            trap_addr=trap_addr, env=env,
        )
        ctx.env.push()
        arg_struct = f"__ficsh_args_{kmeta.kid}"
        data_arr = ArrayVal(elem_ty=TypeSpec(base="uchar"), count=max(1, len(args)), buf=bytearray(args), addr=0, readonly=True)
        ctx.env.declare("__args", TypeSpec(base=arg_struct, quals=["constant"], ref=True), StructVal(arg_struct, {"data": data_arr}))
        ctx.env.declare("__trap", TypeSpec(base="uchar", quals=["device"], ptr=1), trap_addr)
        for ename, (ety, eval_) in extra_env.items():
            ctx.env.declare(ename, ety, eval_)
        self._bind_resources(ctx, kdef)
        gen = self._exec_block(kdef.body, ctx, new_scope=False)
        ret_val = None
        discarded = False
        deriv_trace: dict[int, float] = {}
        try:
            while True:
                req = next(gen)
                if isinstance(req, DerivReq):
                    deriv_trace[req.site] = req.val
                    cb = getattr(self, "_deriv_resolver", None)
                    dv = cb(req) if cb is not None else 0.0
                    req = gen.send(dv)
                    while isinstance(req, DerivReq):
                        deriv_trace[req.site] = req.val
                        dv = cb(req) if cb is not None else 0.0
                        req = gen.send(dv)
                    raise SimError(f"[[{expected_stage}]] entry {entry_name} issued unsupported request {type(req).__name__}")
                raise SimError(f"[[{expected_stage}]] entry {entry_name} issued unsupported request {type(req).__name__}")
        except StopIteration:
            pass
        except _Discard:
            discarded = True
        except _Return as r:
            ret_val = r.value
        self._last_discarded = discarded
        self._last_deriv_trace = deriv_trace
        return ret_val, bytes(self.read_bytes(trap_addr, 64))

    def _run_stage_full(self, entry_name: str, expected_stage: str, args: bytes,
                        extra_env: dict[str, tuple[TypeSpec, Any]],
                        coords: tuple[int, int, int] = (0, 0, 0)) -> tuple[Any, bool, dict[int, float], bytes]:
        ret, trap = self._run_stage(entry_name, expected_stage, args, extra_env, coords=coords)
        return ret, getattr(self, "_last_discarded", False), dict(getattr(self, "_last_deriv_trace", {})), trap

    def run_vertex_full(self, vs_name: str, args: bytes = b"", *, vertex_id: int = 0, instance_id: int = 0
                        ) -> tuple[tuple[float, float, float, float], dict[str, tuple[float, float, float, float]], bytes]:
        ret, trap = self._run_stage(vs_name, "vertex", args, {
            "__vid": (TypeSpec(base="uint"), to_unsigned(vertex_id, 32)),
            "__iid": (TypeSpec(base="uint"), to_unsigned(instance_id, 32)),
        }, coords=(vertex_id, instance_id, 0))
        if not isinstance(ret, StructVal) or "position" not in ret.fields:
            raise SimError(f"vertex shader {vs_name} did not return __ficsh_vs_out")
        p = ret.fields["position"]
        if not isinstance(p, VectorVal) or len(p.vals) != 4:
            raise SimError(f"vertex shader {vs_name} returned invalid position {p!r}")
        varys: dict[str, tuple[float, float, float, float]] = {}
        for fn, fv in ret.fields.items():
            if fn != "position" and isinstance(fv, VectorVal) and len(fv.vals) == 4:
                varys[fn] = tuple(float(c) for c in fv.vals)
        return (float(p.vals[0]), float(p.vals[1]), float(p.vals[2]), float(p.vals[3])), varys, trap

    def run_vertex(self, vs_name: str, args: bytes = b"", *, vertex_id: int = 0, instance_id: int = 0) -> tuple[tuple[float, float, float, float], bytes]:
        pos, _varys, trap = self.run_vertex_full(vs_name, args, vertex_id=vertex_id, instance_id=instance_id)
        return pos, trap

    def _make_fs_env(self, frag_coord: tuple[float, float, float, float], front_facing: bool,
                     varyings: dict[str, tuple[float, float, float, float]] | None) -> dict[str, tuple[TypeSpec, Any]]:
        fc = VectorVal("float4", tuple(f32(c) for c in frag_coord))
        env: dict[str, tuple[TypeSpec, Any]] = {
            "__frag_coord": (TypeSpec(base="float4"), fc),
            "__front_facing": (TypeSpec(base="bool"), bool(front_facing)),
        }
        fs_in_sd = self.mod.structs.get("__ficsh_fs_in")
        if fs_in_sd is not None:
            fields = {}
            for _ft, fn in fs_in_sd.fields:
                v = (varyings or {}).get(fn, (0.0, 0.0, 0.0, 0.0))
                fields[fn] = VectorVal("float4", tuple(f32(c) for c in v))
            env["__in"] = (TypeSpec(base="__ficsh_fs_in"), StructVal("__ficsh_fs_in", fields))
        return env

    def run_fragment_full(self, fs_name: str, args: bytes = b"", *,
                          frag_coord: tuple[float, float, float, float] = (0.5, 0.5, 0.0, 1.0),
                          front_facing: bool = True,
                          varyings: dict[str, tuple[float, float, float, float]] | None = None
                          ) -> tuple[dict[int, tuple[float, float, float, float]], float | None, bool, bytes]:
        env = self._make_fs_env(frag_coord, front_facing, varyings)
        ret, discarded, _trace, trap = self._run_stage_full(fs_name, "fragment", args, env, coords=(int(frag_coord[0]), int(frag_coord[1]), 0))
        if discarded:
            return {}, None, True, trap
        if not isinstance(ret, StructVal):
            raise SimError(f"fragment shader {fs_name} did not return __ficsh_fs_out")
        colors: dict[int, tuple[float, float, float, float]] = {}
        if "color" in ret.fields and isinstance(ret.fields["color"], VectorVal):
            colors[0] = tuple(float(c) for c in ret.fields["color"].vals)
        for ci in range(4):
            key = f"color{ci}"
            if key in ret.fields and isinstance(ret.fields[key], VectorVal):
                colors[ci] = tuple(float(c) for c in ret.fields[key].vals)
        depth_override = float(ret.fields["depth"]) if "depth" in ret.fields else None
        return colors, depth_override, False, trap

    def run_fragment(self, fs_name: str, args: bytes = b"", *,
                     frag_coord: tuple[float, float, float, float] = (0.5, 0.5, 0.0, 1.0),
                     front_facing: bool = True,
                     varyings: dict[str, tuple[float, float, float, float]] | None = None
                     ) -> tuple[tuple[float, float, float, float], bytes]:
        colors, _d, discarded, trap = self.run_fragment_full(fs_name, args, frag_coord=frag_coord, front_facing=front_facing, varyings=varyings)
        if discarded:
            return (0.0, 0.0, 0.0, 0.0), trap
        return colors.get(0, (0.0, 0.0, 0.0, 0.0)), trap

    def _fs_uses_deriv(self, fs_name: str) -> bool:
        kdef = next((k for k in self.mod.kernels if k.name == fs_name), None)
        if kdef is None or kdef.body is None:
            return False
        def walk(node) -> bool:
            if isinstance(node, Call) and node.name in ("dfdx", "dfdy", "fwidth"):
                return True
            if isinstance(node, (list, tuple)):
                return any(walk(x) for x in node)
            if hasattr(node, "__dict__"):
                return any(walk(v) for v in node.__dict__.values())
            return False
        return walk(kdef.body)

    def _interp_varyings(self, fs_flat: dict[str, bool], v0: dict, v1: dict, v2: dict,
                         b0: float, b1: float, b2: float, w0: float, w1: float, w2: float, inv_w: float
                         ) -> dict[str, tuple[float, float, float, float]]:
        out: dict[str, tuple[float, float, float, float]] = {}
        for fn, is_flat in fs_flat.items():
            a0 = v0.get(fn, (0.0, 0.0, 0.0, 0.0))
            if is_flat or inv_w == 0.0:
                out[fn] = a0
            else:
                a1 = v1.get(fn, (0.0, 0.0, 0.0, 0.0))
                a2 = v2.get(fn, (0.0, 0.0, 0.0, 0.0))
                out[fn] = tuple(
                    (b0 * a0[k] / w0 + b1 * a1[k] / w1 + b2 * a2[k] / w2) / inv_w
                    for k in range(4)
                )
        return out

    def render_triangles_mrt(self, vs_name: str, fs_name: str, vs_args: bytes, fs_args: bytes, *,
                             width: int, height: int, vertex_count: int, instance_count: int = 1,
                             clear_color: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0),
                             depth_test: bool = True, cull_back: bool = False
                             ) -> tuple[dict[int, list[tuple[float, float, float, float]]], list[float], bytes]:
        fs_out_sd = self.mod.structs.get("__ficsh_fs_out")
        color_slots = [0]
        if fs_out_sd is not None:
            mrt = [int(fn[5:]) for _ft, fn in fs_out_sd.fields if fn.startswith("color") and fn[5:].isdigit()]
            if mrt:
                color_slots = sorted(mrt)
        mrt_bufs: dict[int, list[tuple[float, float, float, float]]] = {s: [clear_color] * (width * height) for s in color_slots}
        depth_buf: list[float] = [1.0] * (width * height)
        fs_flat: dict[str, bool] = {}
        fs_in_sd = self.mod.structs.get("__ficsh_fs_in")
        if fs_in_sd is not None:
            for _ft, fn in fs_in_sd.fields:
                attrs = "".join(fs_in_sd.field_attrs.get(fn, [])).replace(" ", "")
                fs_flat[fn] = "flat" in attrs
        uses_deriv = self._fs_uses_deriv(fs_name)
        last_trap = bytes(64)
        for iid in range(instance_count):
            verts: list[tuple[tuple[float, float, float, float], dict]] = []
            for vid in range(vertex_count):
                pos, varys, trap = self.run_vertex_full(vs_name, vs_args, vertex_id=vid, instance_id=iid)
                last_trap = trap
                if struct.unpack_from("<I", trap, 0)[0] != 0:
                    return mrt_bufs, depth_buf, trap
                verts.append((pos, varys))
            for ti in range(0, len(verts) - 2, 3):
                (p0, va0), (p1, va1), (p2, va2) = verts[ti], verts[ti + 1], verts[ti + 2]
                if p0[3] <= 0.0 or p1[3] <= 0.0 or p2[3] <= 0.0:
                    continue
                n0 = (p0[0] / p0[3], p0[1] / p0[3], p0[2] / p0[3])
                n1 = (p1[0] / p1[3], p1[1] / p1[3], p1[2] / p1[3])
                n2 = (p2[0] / p2[3], p2[1] / p2[3], p2[2] / p2[3])
                area_ndc = (n1[0] - n0[0]) * (n2[1] - n0[1]) - (n1[1] - n0[1]) * (n2[0] - n0[0])
                if area_ndc == 0.0:
                    continue
                front = area_ndc > 0.0
                if cull_back and not front:
                    continue
                s0 = ((n0[0] * 0.5 + 0.5) * width, (1.0 - (n0[1] * 0.5 + 0.5)) * height, n0[2])
                s1 = ((n1[0] * 0.5 + 0.5) * width, (1.0 - (n1[1] * 0.5 + 0.5)) * height, n1[2])
                s2 = ((n2[0] * 0.5 + 0.5) * width, (1.0 - (n2[1] * 0.5 + 0.5)) * height, n2[2])
                area = (s1[0] - s0[0]) * (s2[1] - s0[1]) - (s1[1] - s0[1]) * (s2[0] - s0[0])
                if area == 0.0:
                    continue
                min_x = max(0, int(math.floor(min(s0[0], s1[0], s2[0]))))
                max_x = min(width - 1, int(math.ceil(max(s0[0], s1[0], s2[0]))))
                min_y = max(0, int(math.floor(min(s0[1], s1[1], s2[1]))))
                max_y = min(height - 1, int(math.ceil(max(s0[1], s1[1], s2[1]))))
                for py in range(min_y, max_y + 1):
                    cy = py + 0.5
                    for px in range(min_x, max_x + 1):
                        cx = px + 0.5
                        e0 = (s2[0] - s1[0]) * (cy - s1[1]) - (s2[1] - s1[1]) * (cx - s1[0])
                        e1 = (s0[0] - s2[0]) * (cy - s2[1]) - (s0[1] - s2[1]) * (cx - s2[0])
                        e2 = (s1[0] - s0[0]) * (cy - s0[1]) - (s1[1] - s0[1]) * (cx - s0[0])
                        b0, b1, b2 = e0 / area, e1 / area, e2 / area
                        if b0 < 0.0 or b1 < 0.0 or b2 < 0.0:
                            continue
                        z = b0 * s0[2] + b1 * s1[2] + b2 * s2[2]
                        if z < 0.0 or z > 1.0:
                            continue
                        idx = py * width + px
                        inv_w = b0 / p0[3] + b1 / p1[3] + b2 / p2[3]
                        interp = self._interp_varyings(fs_flat, va0, va1, va2, b0, b1, b2, p0[3], p1[3], p2[3], inv_w)
                        if uses_deriv:
                            def eval_pt(qx: float, qy: float) -> dict[int, float]:
                                qe0 = (s2[0] - s1[0]) * (qy - s1[1]) - (s2[1] - s1[1]) * (qx - s1[0])
                                qe1 = (s0[0] - s2[0]) * (qy - s2[1]) - (s0[1] - s2[1]) * (qx - s2[0])
                                qe2 = (s1[0] - s0[0]) * (qy - s0[1]) - (s1[1] - s0[1]) * (qx - s0[0])
                                qb0, qb1, qb2 = qe0 / area, qe1 / area, qe2 / area
                                qiw = qb0 / p0[3] + qb1 / p1[3] + qb2 / p2[3]
                                qz = qb0 * s0[2] + qb1 * s1[2] + qb2 * s2[2]
                                qi = self._interp_varyings(fs_flat, va0, va1, va2, qb0, qb1, qb2, p0[3], p1[3], p2[3], qiw)
                                _r, _d, tr, _t = self._run_stage_full(fs_name, "fragment", fs_args, self._make_fs_env((qx, qy, qz, qiw), front, qi))
                                return tr
                            self._deriv_resolver = None
                            tr_c = eval_pt(cx, cy)
                            tr_x = eval_pt(cx + 1.0, cy)
                            tr_y = eval_pt(cx, cy + 1.0)
                            def _resolve(req: DerivReq, tc=tr_c, tx=tr_x, ty=tr_y) -> float:
                                dx = tx.get(req.site, req.val) - tc.get(req.site, req.val)
                                dy = ty.get(req.site, req.val) - tc.get(req.site, req.val)
                                if req.kind == "dfdx":
                                    return f32(dx)
                                if req.kind == "dfdy":
                                    return f32(dy)
                                return f32(abs(dx) + abs(dy))
                            self._deriv_resolver = _resolve
                        else:
                            self._deriv_resolver = None
                        try:
                            colors, depth_ovr, discarded, trap = self.run_fragment_full(
                                fs_name, fs_args, frag_coord=(cx, cy, z, inv_w), front_facing=front, varyings=interp
                            )
                        finally:
                            self._deriv_resolver = None
                        last_trap = trap
                        if struct.unpack_from("<I", trap, 0)[0] != 0:
                            return mrt_bufs, depth_buf, trap
                        if discarded:
                            continue
                        final_z = z if depth_ovr is None else depth_ovr
                        if final_z < 0.0 or final_z > 1.0:
                            continue
                        if depth_test and final_z >= depth_buf[idx]:
                            continue
                        depth_buf[idx] = final_z
                        for s in color_slots:
                            if s in colors:
                                mrt_bufs[s][idx] = colors[s]
        return mrt_bufs, depth_buf, last_trap

    def run_object(self, obj_name: str, args: bytes = b"", *, wg=(32, 1, 1), groups=(1, 1, 1), payload: StructVal | None = None) -> tuple[tuple[int, int, int], bytes]:
        mgp = MeshGridProps()
        self._active_mgp = mgp
        if payload is not None:
            self._active_payload = payload
        try:
            trap = self.launch(obj_name, args, wg=wg, groups=groups)
        finally:
            self._active_mgp = None
        return mgp.grid, trap

    def run_mesh(self, ms_name: str, args: bytes = b"", *, wg=(32, 1, 1), groups=(1, 1, 1), payload: StructVal | None = None) -> tuple[MeshOutput, bytes]:
        mo = MeshOutput()
        self._active_mesh = mo
        if payload is not None:
            self._active_payload = payload
        try:
            trap = self.launch(ms_name, args, wg=wg, groups=groups)
        finally:
            self._active_mesh = None
        return mo, trap

    def render_mesh(self, obj_name: str | None, ms_name: str, fs_name: str,
                    obj_args: bytes, ms_args: bytes, fs_args: bytes, *,
                    width: int, height: int, wg=(32, 1, 1),
                    clear_color: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0),
                    depth_test: bool = True) -> tuple[list[tuple[float, float, float, float]], list[float], tuple[int, int, int], bytes]:
        payload = StructVal("__ficsh_payload", {"data": ArrayVal(elem_ty=TypeSpec(base="uint"), count=16, buf=bytearray(16 * 4), addr=0)})
        grid = (1, 1, 1)
        if obj_name is not None:
            grid, trap = self.run_object(obj_name, obj_args, wg=wg, groups=(1, 1, 1), payload=payload)
            if struct.unpack_from("<I", trap, 0)[0] != 0 or grid[0] <= 0 or grid[1] <= 0 or grid[2] <= 0:
                return [clear_color] * (width * height), [1.0] * (width * height), grid, trap
        color_buf = [clear_color] * (width * height)
        depth_buf = [1.0] * (width * height)
        fs_flat: dict[str, bool] = {}
        fs_in_sd = self.mod.structs.get("__ficsh_fs_in")
        if fs_in_sd is not None:
            for _ft, fn in fs_in_sd.fields:
                attrs = "".join(fs_in_sd.field_attrs.get(fn, [])).replace(" ", "")
                fs_flat[fn] = "flat" in attrs
        last_trap = bytes(64)
        mo, trap = self.run_mesh(ms_name, ms_args, wg=wg, groups=grid, payload=payload)
        last_trap = trap
        if struct.unpack_from("<I", trap, 0)[0] != 0:
            return color_buf, depth_buf, grid, trap
        for pi in range(mo.prim_count):
            i0, i1, i2 = mo.indices.get(pi * 3, 0), mo.indices.get(pi * 3 + 1, 0), mo.indices.get(pi * 3 + 2, 0)
            p0, p1, p2 = mo.verts[i0], mo.verts[i1], mo.verts[i2]
            va0, va1, va2 = mo.varys.get(i0, {}), mo.varys.get(i1, {}), mo.varys.get(i2, {})
            if p0[3] <= 0.0 or p1[3] <= 0.0 or p2[3] <= 0.0:
                continue
            n0 = (p0[0] / p0[3], p0[1] / p0[3], p0[2] / p0[3])
            n1 = (p1[0] / p1[3], p1[1] / p1[3], p1[2] / p1[3])
            n2 = (p2[0] / p2[3], p2[1] / p2[3], p2[2] / p2[3])
            area_ndc = (n1[0] - n0[0]) * (n2[1] - n0[1]) - (n1[1] - n0[1]) * (n2[0] - n0[0])
            if area_ndc == 0.0:
                continue
            front = area_ndc > 0.0
            s0 = ((n0[0] * 0.5 + 0.5) * width, (1.0 - (n0[1] * 0.5 + 0.5)) * height, n0[2])
            s1 = ((n1[0] * 0.5 + 0.5) * width, (1.0 - (n1[1] * 0.5 + 0.5)) * height, n1[2])
            s2 = ((n2[0] * 0.5 + 0.5) * width, (1.0 - (n2[1] * 0.5 + 0.5)) * height, n2[2])
            area = (s1[0] - s0[0]) * (s2[1] - s0[1]) - (s1[1] - s0[1]) * (s2[0] - s0[0])
            if area == 0.0:
                continue
            min_x = max(0, int(math.floor(min(s0[0], s1[0], s2[0]))))
            max_x = min(width - 1, int(math.ceil(max(s0[0], s1[0], s2[0]))))
            min_y = max(0, int(math.floor(min(s0[1], s1[1], s2[1]))))
            max_y = min(height - 1, int(math.ceil(max(s0[1], s1[1], s2[1]))))
            for py in range(min_y, max_y + 1):
                cy = py + 0.5
                for px in range(min_x, max_x + 1):
                    cx = px + 0.5
                    e0 = (s2[0] - s1[0]) * (cy - s1[1]) - (s2[1] - s1[1]) * (cx - s1[0])
                    e1 = (s0[0] - s2[0]) * (cy - s2[1]) - (s0[1] - s2[1]) * (cx - s2[0])
                    e2 = (s1[0] - s0[0]) * (cy - s0[1]) - (s1[1] - s0[1]) * (cx - s0[0])
                    b0, b1, b2 = e0 / area, e1 / area, e2 / area
                    if b0 < 0.0 or b1 < 0.0 or b2 < 0.0:
                        continue
                    z = b0 * s0[2] + b1 * s1[2] + b2 * s2[2]
                    if z < 0.0 or z > 1.0:
                        continue
                    idx = py * width + px
                    inv_w = b0 / p0[3] + b1 / p1[3] + b2 / p2[3]
                    interp = self._interp_varyings(fs_flat, va0, va1, va2, b0, b1, b2, p0[3], p1[3], p2[3], inv_w)
                    colors, depth_ovr, discarded, trap = self.run_fragment_full(
                        fs_name, fs_args, frag_coord=(cx, cy, z, inv_w), front_facing=front, varyings=interp
                    )
                    last_trap = trap
                    if struct.unpack_from("<I", trap, 0)[0] != 0:
                        return color_buf, depth_buf, grid, trap
                    if discarded:
                        continue
                    final_z = z if depth_ovr is None else depth_ovr
                    if depth_test and final_z >= depth_buf[idx]:
                        continue
                    depth_buf[idx] = final_z
                    color_buf[idx] = colors.get(0, color_buf[idx])
        return color_buf, depth_buf, grid, last_trap

    def render_triangles(self, vs_name: str, fs_name: str, vs_args: bytes, fs_args: bytes, *,
                         width: int, height: int, vertex_count: int, instance_count: int = 1,
                         clear_color: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0),
                         depth_test: bool = True, cull_back: bool = False
                         ) -> tuple[list[tuple[float, float, float, float]], list[float], bytes]:
        mrt_bufs, depth_buf, trap = self.render_triangles_mrt(
            vs_name, fs_name, vs_args, fs_args,
            width=width, height=height, vertex_count=vertex_count, instance_count=instance_count,
            clear_color=clear_color, depth_test=depth_test, cull_back=cull_back,
        )
        return mrt_bufs.get(0, [clear_color] * (width * height)), depth_buf, trap

    def _run_workgroup(self, kdef: KernelDef, kmeta, args: bytes, wg, wg_id,
                       smem_addr: int, smem_buf: bytearray | None, priv_size: int, ss: int) -> None:
        wg_len = wg[0] * wg[1] * wg[2]
        active: dict[int, "_ThreadState"] = {}
        ntg = getattr(self, "_launch_groups", (1, 1, 1))
        for lz in range(wg[2]):
            for ly in range(wg[1]):
                for lx in range(wg[0]):
                    linear = lx + ly * wg[0] + lz * wg[0] * wg[1]
                    base = wg_id[0] * wg[0] + lx
                    gid = (base, wg_id[1] * wg[1] + ly, wg_id[2] * wg[2] + lz)
                    # Allocate this thread's private region in the unified memory map.
                    paddr = self._next_priv
                    self._next_priv += 0x1000
                    pbuf = self.mem.add_region(paddr, max(1, priv_size), "local")
                    for i in range(len(pbuf)):
                        pbuf[i] = 0
                    env = Env()
                    # The kernel body's first block declares top-level vars.
                    ctx = ThreadCtx(
                        sim=self, thread_id=linear, wg_linear=self._wg_linear(wg_id),
                        wg_id=wg_id, wg_size=wg, groups=ntg, gid=gid, lid=(lx, ly, lz),
                        local_linear=linear, simd_size=ss, simd_lane=linear % ss,
                        simd_gid=linear // ss, simd_groups=(wg_len + ss - 1) // ss,
                        smem_addr=smem_addr, smem_buf=smem_buf, priv_addr=paddr, priv_buf=pbuf,
                        trap_addr=self.trap_addr, env=env,
                    )
                    self._install_params(ctx, kdef, args)
                    gen = self._exec_block(kdef.body, ctx, new_scope=False)
                    active[linear] = _ThreadState(gen=gen, ctx=ctx)
        if not active:
            return
        # Resolve until all threads in the workgroup have returned.
        waiting = 0
        iters = 0
        while active:
            iters += 1
            if iters > 5_000_000:
                raise SimError("simulation watchdog: too many scheduling steps (possible deadlock)")
            progressed = False
            for lid in list(active.keys()):
                st = active[lid]
                if st.waiting is not None:
                    continue
                try:
                    if st.resume:
                        req = st.gen.send(st.resume_value)
                        st.resume = False
                        st.resume_value = None
                    else:
                        req = next(st.gen)
                except StopIteration:
                    del active[lid]
                    progressed = True
                    continue
                except _Return:
                    del active[lid]
                    progressed = True
                    continue
                except SimError:
                    raise
                except Exception as ex:
                    raise SimError(f"thread {lid} runtime error: {ex}") from ex
                if isinstance(req, (BarrierReq, SimdReq)):
                    st.waiting = req
                    progressed = True
                else:
                    raise SimError("thread yielded an unknown request")
            # Try resolving pending workgroup barriers.
            if active:
                reqs = {lid: st.waiting for lid, st in active.items() if st.waiting is not None}
                if len(reqs) == len(active):
                    # All non-finished threads are blocked. Resolve matching groups or report a deadlock.
                    resolved = self._resolve_waiters(active, reqs, wg[0] * wg[1] * wg[2], ss)
                    if not resolved:
                        desc = ", ".join(f"tid {lid}: {type(st.waiting).__name__}"
                                         for lid, st in list(active.items())[:8])
                        raise SimError(f"workgroup deadlock or divergent barrier/collective ({desc})")
                    progressed = True
            if not progressed:
                # Should not happen: threads waiting for work that cannot arrive.
                reqs = {lid: st.waiting for lid, st in active.items() if st.waiting is not None}
                if reqs and not self._resolve_waiters(active, reqs, wg[0] * wg[1] * wg[2], ss):
                    raise SimError("workgroup deadlock: pending barrier/collective cannot make progress")
    def _wg_linear(self, wg_id: tuple[int, int, int]) -> int:
        g = getattr(self, "_launch_groups", (1, 1, 1))
        return wg_id[0] + wg_id[1] * g[0] + wg_id[2] * g[0] * g[1]

    def _install_params(self, ctx: ThreadCtx, kdef: KernelDef, args: bytes) -> None:
        env = ctx.env
        env.push()
        arg_struct = f"__ficsh_args_{next((m.kid for m in self.mod.meta.kernels if m.name == kdef.name), 0)}"
        data_arr = ArrayVal(elem_ty=TypeSpec(base="uchar"), count=max(1, len(args)), buf=bytearray(args), addr=0, readonly=True)
        env.declare("__args", TypeSpec(base=arg_struct, quals=["constant"], ref=True), StructVal(arg_struct, {"data": data_arr}))
        env.declare("__trap", TypeSpec(base="uchar", quals=["device"], ptr=1), ctx.trap_addr)
        env.declare("__gid", TypeSpec(base="uint3"), VectorVal("uint3", ctx.gid))
        env.declare("__lid", TypeSpec(base="uint3"), VectorVal("uint3", ctx.lid))
        env.declare("__tgid", TypeSpec(base="uint3"), VectorVal("uint3", ctx.wg_id))
        env.declare("__tgsize", TypeSpec(base="uint3"), VectorVal("uint3", ctx.wg_size))
        env.declare("__ntg", TypeSpec(base="uint3"), VectorVal("uint3", ctx.groups))
        env.declare("__simd_size", TypeSpec(base="uint"), ctx.simd_size)
        env.declare("__simd_lane", TypeSpec(base="uint"), ctx.simd_lane)
        env.declare("__simd_gid", TypeSpec(base="uint"), ctx.simd_gid)
        env.declare("__simd_groups", TypeSpec(base="uint"), ctx.simd_groups)
        self._bind_resources(ctx, kdef)

    def _resolve_waiters(self, active, reqs, wg_len: int, ss: int) -> bool:
        # Workgroup barrier: every active (non-returned) thread must be waiting on the same WG barrier site.
        all_wg_bar = all(isinstance(r, BarrierReq) and r.scope == "workgroup" for r in reqs.values())
        if all_wg_bar:
            sites = {r.site for r in reqs.values()}
            if len(sites) != 1:
                raise SimError("threads reached different workgroup barriers")
            for st in active.values():
                st.waiting = None
                st.resume = True
                st.resume_value = None
            return True
        # Otherwise resolve per SIMD group.
        by_sg: dict[int, list[int]] = {}
        for lid, st in active.items():
            by_sg.setdefault(lid // ss, []).append(lid)
        any_resolved = False
        for sg, lids in by_sg.items():
            # If every lane in this subgroup is blocked, its requests must be uniform and compatible.
            if not all(active[lid].waiting is not None for lid in lids):
                continue
            rs = [active[lid].waiting for lid in lids]
            if all(isinstance(r, BarrierReq) and r.scope == "subgroup" for r in rs):
                if len({r.site for r in rs}) != 1:
                    raise SimError("lanes in a SIMD group reached different simdgroup barriers")
                for lid in lids:
                    st = active[lid]
                    st.waiting = None
                    st.resume = True
                    st.resume_value = None
                any_resolved = True
            elif all(isinstance(r, SimdReq) for r in rs):
                kinds = {(r.kind, r.site) for r in rs}
                if len(kinds) != 1:
                    raise SimError(f"lanes in a SIMD group diverged into different collectives: {sorted(kinds)}")
                r0: SimdReq = rs[0]
                lanes = sorted(lids)
                vals = self._simd_collective(r0.kind, r0.args, [active[lid].waiting.args for lid in lids], lanes, ss)
                for lid, v in zip(lids, vals):
                    st = active[lid]
                    st.waiting = None
                    st.resume = True
                    st.resume_value = v
                any_resolved = True
        return any_resolved

    def _simd_collective(self, kind: str, _args0: list[Any], all_args: list[list[Any]], lanes: list[int], ss: int) -> list[Any]:
        # lanes are local_linear values of the existing active lanes in this subgroup; lane ids are modulo ss.
        lane_ids = [lid % ss for lid in lanes]
        n = len(lanes)
        if kind == "is_first":
            return [i == 0 for i in range(n)]
        if kind == "all":
            v = all(bool(a[0]) for a in all_args)
            return [v] * n
        if kind == "any":
            v = any(bool(a[0]) for a in all_args)
            return [v] * n
        if kind == "ballot":
            mask = 0
            for lid, a in zip(lane_ids, all_args):
                if bool(a[0]):
                    mask |= 1 << lid
            return [mask] * n
        if kind == "sum":
            vals = [a[0] for a in all_args]
            return [self._simd_reduce(vals, "sum")] * n
        if kind in ("min", "max"):
            vals = [a[0] for a in all_args]
            return [self._simd_reduce(vals, kind)] * n
        if kind in ("prefix_inclusive_sum", "prefix_exclusive_sum"):
            vals = [a[0] for a in all_args]
            out: list[Any] = []
            acc = 0 if not isinstance(vals[0], float) else 0.0
            for v in vals:
                if kind == "prefix_exclusive_sum":
                    out.append(acc)
                acc = self._add_like(acc, v)
                if kind == "prefix_inclusive_sum":
                    out.append(acc)
            return out
        if kind == "broadcast":
            src_lane = int(all_args[0][1])
            idx = next((i for i, lid in enumerate(lane_ids) if lid == src_lane), None)
            if idx is None:
                raise SimError(f"simd_broadcast source lane {src_lane} is not active")
            return [all_args[idx][0]] * n
        if kind in ("shuffle", "shuffle_xor", "shuffle_up", "shuffle_down", "shuffle_rotate_down", "shuffle_rotate_up"):
            width = ss
            # Existing lanes are the first wg-remaining lanes of the group; map lane id -> position in active list.
            lane_map = {lid: i for i, lid in enumerate(lane_ids)}
            active_count = len(lane_ids)
            out = []
            for pos, lid in enumerate(lane_ids):
                data, param = all_args[pos][0], int(all_args[pos][1])
                if kind == "shuffle":
                    target = param & (width - 1) if width and (width & (width - 1)) == 0 else param % width
                    target = param % width
                elif kind == "shuffle_xor":
                    target = lid ^ (param % width)
                elif kind == "shuffle_up":
                    target = lid - param
                elif kind == "shuffle_down":
                    target = lid + param
                elif kind == "shuffle_rotate_down":
                    target = (lid + param) % width
                else:
                    target = (lid - param) % width
                if kind in ("shuffle_up", "shuffle_down"):
                    if target < 0 or target >= width or target not in lane_map:
                        out.append(data)
                        continue
                if target not in lane_map:
                    raise SimError(f"{kind} target lane {target} is not active")
                out.append(all_args[lane_map[target]][0])
            return out
        raise SimError(f"unsupported SIMD collective {kind}")

    def _add_like(self, a: Any, b: Any) -> Any:
        if isinstance(a, float) or isinstance(b, float):
            return f32(a + b)
        return a + b

    def _simd_reduce(self, vals: list[Any], kind: str) -> Any:
        if kind == "sum":
            acc = 0.0 if isinstance(vals[0], float) else 0
            for v in vals:
                acc = self._add_like(acc, v)
            return acc
        if kind == "min":
            r = vals[0]
            for v in vals[1:]:
                r = v if v < r else r
            return r
        r = vals[0]
        for v in vals[1:]:
            r = v if v > r else r
        return r

    # ---- normalization, lvalues, casts ----

    def _default_value(self, ts: TypeSpec) -> Any:
        if ts.ptr > 0:
            return 0
        if ts.base in INT_INFO:
            return False if ts.base == "bool" else 0
        if ts.base == "float":
            return 0.0
        if ts.base == "half":
            return 0.0
        if ts.base == "simd_vote":
            return 0
        if ts.base == "uint3":
            return VectorVal("uint3", (0, 0, 0))
        if ts.base == "ushort3":
            return VectorVal("ushort3", (0, 0, 0))
        if ts.base == "float4":
            return VectorVal("float4", (0.0, 0.0, 0.0, 0.0))
        if ts.base in self.mod.structs:
            sd = self.mod.structs[ts.base]
            fields = {}
            for fty, fname in sd.fields:
                fields[fname] = self._default_value(fty)
            return StructVal(ts.base, fields)
        return 0

    def _normalize(self, ts: TypeSpec, v: Any) -> Any:
        if isinstance(v, NullInit):
            return self._default_value(ts)
        if ts.ptr > 0:
            return int(v) if not isinstance(v, (StructVal, ArrayVal, VectorVal)) else v
        base = ts.base
        if base == "bool":
            return bool(v)
        if base in INT_INFO:
            bits, signed = INT_INFO[base]
            return to_signed(v, bits) if signed else to_unsigned(v, bits)
        if base == "float":
            return f32(float(v))
        if base == "half":
            return f16(float(v))
        return v

    def _read_cell(self, cell: Cell) -> Any:
        return cell.value

    def _write_cell(self, cell: Cell, v: Any) -> None:
        cell.value = self._normalize(cell.ty, v)

    def _lvalue(self, e: Expr, ctx: ThreadCtx) -> tuple[Any, Any, TypeSpec]:
        env = ctx.env
        if isinstance(e, Name):
            c = env.find(e.name)
            if c is None:
                raise SimError(f"undeclared variable {e.name}")
            return (lambda c=c: c.value), (lambda v, c=c: self._write_cell(c, v)), c.ty
        if isinstance(e, Member):
            base_lv, base_set, bty = self._lvalue(e.base, ctx)
            base_obj = base_lv() if callable(base_lv) else base_lv
            if not isinstance(base_obj, StructVal):
                raise SimError(f"member .{e.name} on non-struct")
            if e.name not in base_obj.fields:
                raise SimError(f"struct {base_obj.ty} has no field {e.name}")
            # find field type
            fty = None
            for ft, fn in self.mod.structs[base_obj.ty].fields:
                if fn == e.name:
                    fty = ft
                    break
            if fty is None:
                raise SimError(f"unknown field {e.name} on {base_obj.ty}")
            def setter(v, obj=base_obj, nm=e.name, ty=fty):
                obj.fields[nm] = self._normalize(ty, v)
            return (lambda o=base_obj, nm=e.name: o.fields[nm]), setter, fty
        if isinstance(e, Index):
            base = self._eval_expr_now(e.base, ctx)
            idx = int(self._eval_expr_now(e.index, ctx))
            if isinstance(base, ArrayVal):
                elem_ty = base.elem_ty
                buf = base.buf
                esz = self._type_size(elem_ty)
                off = idx * esz
                addr = base.addr + off
                if idx < 0 or off + esz > len(buf):
                    raise SimError(f"array index {idx} out of bounds")
                def _read_elem(b=buf, o=off, ty=elem_ty, s=esz):
                    if s == 1:
                        return self._normalize(ty, b[o])
                    if ty.base == "float":
                        return struct.unpack_from("<f", b, o)[0]
                    if ty.base == "uint":
                        return struct.unpack_from("<I", b, o)[0]
                    if ty.base == "int":
                        return struct.unpack_from("<i", b, o)[0]
                    if ty.base == "ulong":
                        return struct.unpack_from("<Q", b, o)[0]
                    if ty.base == "long":
                        return struct.unpack_from("<q", b, o)[0]
                    return self._normalize(ty, b[o])
                def setter(v, b=buf, o=off, ty=elem_ty, s=esz, ro=base.readonly):
                    if ro:
                        raise SimError("write to constant array")
                    nv = self._normalize(ty, v)
                    if s == 1:
                        b[o] = int(nv) & 0xFF
                    elif ty.base == "float":
                        struct.pack_into("<f", b, o, float(nv))
                    elif ty.base == "uint":
                        struct.pack_into("<I", b, o, to_unsigned(nv, 32))
                    elif ty.base == "int":
                        struct.pack_into("<i", b, o, to_signed(nv, 32))
                    elif ty.base == "ulong":
                        struct.pack_into("<Q", b, o, to_unsigned(nv, 64))
                    elif ty.base == "long":
                        struct.pack_into("<q", b, o, to_signed(nv, 64))
                    else:
                        b[o] = int(nv) & 0xFF
                return _read_elem, setter, elem_ty
            if isinstance(base, int):
                elem_ty = self._ptr_elem_type(e, ctx)
                size = self._type_size(elem_ty)
                addr = base + idx * size
                def getter(addr=addr, ty=elem_ty):
                    return self._load_mem(addr, ty)
                def setter(v, addr=addr, ty=elem_ty):
                    self._store_mem(addr, ty, v)
                return getter, setter, elem_ty
            raise SimError("indexing a non-array, non-pointer value")
        raise SimError(f"expression {type(e).__name__} is not an lvalue")

    def _ptr_elem_type(self, e: Expr, ctx: ThreadCtx) -> TypeSpec:
        # Generated byte-pointer indexing is always the base type of the pointer.
        if isinstance(e, Name):
            c = ctx.env.find(e.name)
            if c is not None and c.ty.ptr > 0:
                t = c.ty.copy()
                t.ptr -= 1
                return t
        if isinstance(e, Cast) and e.type is not None and e.type.ptr > 0:
            t = e.type.copy()
            t.ptr -= 1
            return t
        if isinstance(e, Index):
            return TypeSpec(base="uchar")
        return TypeSpec(base="uchar")

    def _type_size(self, ts: TypeSpec) -> int:
        if ts.ptr > 0:
            return 8
        if ts.base == "bool":
            return 1
        if ts.base in INT_INFO:
            return max(1, INT_INFO[ts.base][0] // 8)
        if ts.base == "float":
            return 4
        if ts.base == "float4":
            return 16
        if ts.base == "half":
            return 2
        if ts.base in self.mod.structs:
            return self._struct_size(ts.base)
        return 1

    def _struct_size(self, name: str) -> int:
        off = 0
        for ft, fn in self.mod.structs[name].fields:
            if ft.array is not None:
                off += self._type_size(ft) * ft.array
            else:
                off += self._type_size(ft)
        return off

    def _load_mem(self, addr: int, ts: TypeSpec) -> Any:
        if ts.ptr > 0:
            return struct.unpack("<Q", self.mem.read_bytes(addr, 8))[0]
        n = self._type_size(ts)
        data = self.mem.read_bytes(addr, n)
        if ts.base == "float":
            return struct.unpack("<f", data)[0]
        if ts.base == "half":
            return struct.unpack("<e", data)[0]
        if ts.base == "bool":
            return data[0] != 0
        u = int.from_bytes(data, "little")
        return self._normalize(ts, u)

    def _store_mem(self, addr: int, ts: TypeSpec, v: Any) -> None:
        if ts.ptr > 0:
            self.mem.write_bytes(addr, struct.pack("<Q", int(v) & 0xFFFFFFFFFFFFFFFF))
            return
        n = self._type_size(ts)
        v = self._normalize(ts, v)
        if ts.base == "float":
            data = struct.pack("<f", float(v))
        elif ts.base == "half":
            data = struct.pack("<e", float(v))
        elif ts.base == "bool":
            data = bytes([1 if v else 0])
        else:
            data = (int(v) & ((1 << (n * 8)) - 1)).to_bytes(n, "little")
        self.mem.write_bytes(addr, data)

    def _eval_expr_now(self, e: Expr, ctx: ThreadCtx) -> Any:
        # Evaluate an expression that cannot contain a collective/barrier (used for lvalue indices).
        if isinstance(e, Name):
            c = ctx.env.find(e.name)
            if c is None:
                raise SimError(f"undeclared variable {e.name}")
            return c.value
        if isinstance(e, NumLit):
            return e.value
        if isinstance(e, BoolLit):
            return e.value
        if isinstance(e, Unary):
            v = self._eval_expr_now(e.expr, ctx)
            if e.op == "-": return -v
            if e.op == "+": return v
            if e.op == "!": return not bool(v)
            if e.op == "~": return ~int(v)
        if isinstance(e, Binary):
            a = self._eval_expr_now(e.left, ctx)
            b = self._eval_expr_now(e.right, ctx)
            return self._binary_now(e.op, a, b)
        if isinstance(e, Cast):
            v = self._eval_expr_now(e.expr, ctx)
            return self._cast_value(e.type, v)
        if isinstance(e, Member):
            base = self._eval_expr_now(e.base, ctx)
            if isinstance(base, VectorVal) and e.name in ("x", "y", "z", "w"):
                idx = "xyzw".index(e.name)
                if idx < len(base.vals):
                    return base.vals[idx]
            if isinstance(base, StructVal):
                return base.fields[e.name]
        if isinstance(e, Call):
            if e.name == "as_type" and e.template_type is not None:
                return self._as_type(e.template_type, self._eval_expr_now(e.args[0], ctx))
            if e.name == "sqrt":
                return f32(math.sqrt(float(self._eval_expr_now(e.args[0], ctx))))
            if e.name == "fma":
                a = float(self._eval_expr_now(e.args[0], ctx))
                b = float(self._eval_expr_now(e.args[1], ctx))
                c = float(self._eval_expr_now(e.args[2], ctx))
                return f32(a * b + c)
        raise SimError("expression in an lvalue/constant context is not supported by the simulator")

    def _binary_now(self, op: str, a: Any, b: Any) -> Any:
        if isinstance(a, str) or isinstance(b, str):
            if op == "|":
                return f"{a}|{b}"
            if op == "&":
                return f"({a}&{b})"
            if op == "==":
                return a == b
            if op == "!=":
                return a != b
            return a
        if op == "+":
            if isinstance(a, float) or isinstance(b, float): return f32(float(a) + float(b))
            return int(a) + int(b)
        if op == "-":
            if isinstance(a, float) or isinstance(b, float): return f32(float(a) - float(b))
            return int(a) - int(b)
        if op == "*":
            if isinstance(a, float) or isinstance(b, float): return f32(float(a) * float(b))
            return int(a) * int(b)
        if op == "/":
            if isinstance(a, float) or isinstance(b, float): return f32(float(a) / float(b))
            return c_div(int(a), int(b))
        if op == "%":
            if isinstance(a, float) or isinstance(b, float):
                return math.fmod(float(a), float(b))
            return c_rem(int(a), int(b))
        if op == "<<": return int(a) << int(b)
        if op == ">>": return int(a) >> int(b)
        if op == "&": return int(a) & int(b)
        if op == "|": return int(a) | int(b)
        if op == "^": return int(a) ^ int(b)
        if op == "==": return a == b
        if op == "!=": return a != b
        if op == "<": return a < b
        if op == "<=": return a <= b
        if op == ">": return a > b
        if op == ">=": return a >= b
        if op == "&&": return bool(a) and bool(b)
        if op == "||": return bool(a) or bool(b)
        raise SimError(f"unsupported binary operator {op}")

    def _cast_value(self, ts: TypeSpec, v: Any) -> Any:
        if ts.ptr > 0:
            return int(v) if not isinstance(v, (StructVal, ArrayVal)) else v
        base = ts.base
        if base == "bool":
            return bool(v)
        if base in INT_INFO:
            bits, signed = INT_INFO[base]
            if base == "bool":
                return bool(v)
            if isinstance(v, float):
                v = math.trunc(v)
            elif isinstance(v, bool):
                v = int(v)
            return to_signed(v, bits) if signed else to_unsigned(v, bits)
        if base == "float":
            return f32(float(v))
        if base == "half":
            return f16(float(v))
        if base == "simd_vote":
            return int(v)
        return v

    def _as_type(self, ts: TypeSpec, v: Any) -> Any:
        b = ts.base
        if b == "float":
            return struct.unpack("<f", struct.pack("<I", to_unsigned(v, 32)))[0]
        if b in ("uint", "int"):
            return struct.unpack("<I", struct.pack("<f", f32(float(v))))[0]
        if b in ("ushort", "short"):
            return struct.unpack("<H", struct.pack("<e", f16(float(v))))[0]
        if b == "half":
            return struct.unpack("<e", struct.pack("<H", to_unsigned(v, 16)))[0]
        raise SimError(f"unsupported as_type<{b}>")

    # ---- expression evaluation (generators) ----

    def _eval_expr(self, e: Expr, ctx: ThreadCtx) -> Iterator[Any]:
        env = ctx.env
        if isinstance(e, NumLit):
            return e.value
        if isinstance(e, BoolLit):
            return e.value
        if isinstance(e, NullInit):
            return NullInit()
        if isinstance(e, Name):
            if e.name.startswith("mem_flags::"):
                return e.name
            if e.name.startswith("memory_order_"):
                return e.name
            if e.name.startswith("thread_scope_"):
                return e.name
            c = env.find(e.name)
            if c is None:
                raise SimError(f"undeclared variable {e.name}")
            return c.value
        if isinstance(e, Unary):
            if e.op == "&":
                getter, setter, ty = self._lvalue(e.expr, ctx)
                # Only local scalar variables are address-taken by the emitted subset (CAS expected).
                if isinstance(e.expr, Name):
                    c = env.find(e.expr.name)
                    assert c is not None
                    return ctx.alloc_cell(c)
                raise SimError("address-of only supports scalar thread-local variables")
            if e.op in ("++", "--"):
                getter, setter, ty = self._lvalue(e.expr, ctx)
                old = getter()
                nv = old + 1 if e.op == "++" else old - 1
                setter(nv)
                return old
            v = yield from self._eval_expr(e.expr, ctx)
            if e.op == "!":
                return not bool(v)
            if e.op == "~":
                return ~int(v)
            if e.op == "-":
                return f32(-float(v)) if isinstance(v, float) else -int(v)
            if e.op == "+":
                return v
            if e.op == "*":
                ty = self._ptr_elem_type(e, ctx)
                return self._load_mem(int(v), ty)
            raise SimError(f"unsupported unary {e.op}")
        if isinstance(e, Postfix):
            getter, setter, ty = self._lvalue(e.expr, ctx)
            old = getter()
            setter(old + 1 if e.op == "++" else old - 1)
            return old
        if isinstance(e, Binary):
            if e.op == "&&":
                a = yield from self._eval_expr(e.left, ctx)
                if not bool(a):
                    return False
                b = yield from self._eval_expr(e.right, ctx)
                return bool(b)
            if e.op == "||":
                a = yield from self._eval_expr(e.left, ctx)
                if bool(a):
                    return True
                b = yield from self._eval_expr(e.right, ctx)
                return bool(b)
            a = yield from self._eval_expr(e.left, ctx)
            b = yield from self._eval_expr(e.right, ctx)
            # Array decay in addition: __priv + (ulong)offset
            if isinstance(a, ArrayVal) and e.op in ("+", "-"):
                a = a.addr
            if isinstance(b, ArrayVal) and e.op == "+":
                b = b.addr
            return self._binary_now(e.op, a, b)
        if isinstance(e, Ternary):
            c = yield from self._eval_expr(e.cond, ctx)
            if bool(c):
                return (yield from self._eval_expr(e.then, ctx))
            return (yield from self._eval_expr(e.other, ctx))
        if isinstance(e, Assign):
            rhs = yield from self._eval_expr(e.value, ctx)
            getter, setter, ty = self._lvalue(e.target, ctx)
            if e.op == "=":
                setter(rhs)
            else:
                old = getter()
                op = e.op[:-1]
                nv = self._binary_now(op, old, rhs)
                setter(nv)
            return getter()
        if isinstance(e, Cast):
            v = yield from self._eval_expr(e.expr, ctx)
            if isinstance(v, ArrayVal):
                v = v.addr
            return self._cast_value(e.type, v)
        if isinstance(e, Index):
            base = yield from self._eval_expr(e.base, ctx)
            idx = yield from self._eval_expr(e.index, ctx)
            idx = int(idx)
            if isinstance(base, ArrayVal):
                esz = self._type_size(base.elem_ty)
                off = idx * esz
                if idx < 0 or off + esz > len(base.buf):
                    raise SimError(f"array index {idx} out of bounds")
                if esz == 1:
                    return self._normalize(base.elem_ty, base.buf[off])
                if base.elem_ty.base == "float":
                    return struct.unpack_from("<f", base.buf, off)[0]
                if base.elem_ty.base == "uint":
                    return struct.unpack_from("<I", base.buf, off)[0]
                if base.elem_ty.base == "int":
                    return struct.unpack_from("<i", base.buf, off)[0]
                if base.elem_ty.base == "ulong":
                    return struct.unpack_from("<Q", base.buf, off)[0]
                if base.elem_ty.base == "long":
                    return struct.unpack_from("<q", base.buf, off)[0]
                return self._normalize(base.elem_ty, base.buf[off])
            if isinstance(base, int):
                ty = self._ptr_elem_type(e, ctx)
                size = self._type_size(ty)
                return self._load_mem(base + idx * size, ty)
            raise SimError("indexing non-array/non-pointer")
        if isinstance(e, Member):
            # Fast path for builtins without generators in the base.
            base = yield from self._eval_expr(e.base, ctx)
            if isinstance(base, VectorVal) and e.name in ("x", "y", "z", "w"):
                idx = "xyzw".index(e.name)
                if idx < len(base.vals):
                    return base.vals[idx]
            if isinstance(base, StructVal):
                if e.name not in base.fields:
                    raise SimError(f"struct {base.ty} has no field {e.name}")
                return base.fields[e.name]
            raise SimError(f"member .{e.name} on non-struct value")
        if isinstance(e, Call):
            return (yield from self._eval_call(e, ctx))
        if isinstance(e, MethodCall):
            return (yield from self._eval_method_call(e, ctx))
        raise SimError(f"unsupported expression {type(e).__name__}")

    def _eval_method_call(self, e: MethodCall, ctx: ThreadCtx) -> Iterator[Any]:
        base = yield from self._eval_expr(e.base, ctx)
        vals = []
        for a in e.args:
            vals.append((yield from self._eval_expr(a, ctx)))
        if isinstance(base, MeshOutput):
            if e.name == "set_vertex":
                base.set_vertex(int(vals[0]), vals[1])
                return None
            if e.name == "set_index":
                base.set_index(int(vals[0]), int(vals[1]))
                return None
            if e.name == "set_primitive_count":
                base.set_primitive_count(int(vals[0]))
                return None
        if isinstance(base, MeshGridProps):
            if e.name == "set_threadgroups_per_grid":
                base.set_threadgroups_per_grid(vals[0])
                return None
        if isinstance(base, Texture2D):
            m = e.name
            if m == "get_width":
                return base.width
            if m == "get_height":
                return base.height
            if m == "sample":
                samp, uv = vals[0], vals[1]
                lod = vals[2] if len(vals) == 3 else 0.0
                return VectorVal("float4", base.sample(samp, float(uv.vals[0]), float(uv.vals[1]), float(lod)))
            if m == "gather":
                samp, uv = vals[0], vals[1]
                return VectorVal("float4", base.gather(samp, float(uv.vals[0]), float(uv.vals[1])))
            if m == "read":
                c = vals[0]
                return VectorVal("float4", base.read(int(c.vals[0]), int(c.vals[1])))
            if m == "write":
                v, c = vals[0], vals[1]
                base.write(int(c.vals[0]), int(c.vals[1]), tuple(float(x) for x in v.vals))
                return None
            if m == "sample_compare":
                samp, uv, cmp_v = vals[0], vals[1], vals[2]
                return f32(base.sample_compare(samp, float(uv.vals[0]), float(uv.vals[1]), float(cmp_v)))
        raise SimError(f"unsupported method call .{e.name} on {type(base).__name__}")

    # ---- builtins ----

    def _eval_call(self, e: Call, ctx: ThreadCtx) -> Iterator[Any]:
        name = e.name
        if name == "discard_fragment":
            raise _Discard()
        if name in ("dfdx", "dfdy", "fwidth"):
            v = yield from self._eval_expr(e.args[0], ctx)
            res = yield DerivReq(name, id(e), float(v))
            return f32(float(res))
        if name == "threadgroup_barrier":
            v = yield from self._eval_expr(e.args[0], ctx)
            yield BarrierReq("workgroup", id(e), (str(v),))
            return None
        if name == "simdgroup_barrier":
            v = yield from self._eval_expr(e.args[0], ctx)
            yield BarrierReq("subgroup", id(e), (str(v),))
            return None
        if name.startswith("simd_"):
            args = []
            for a in e.args:
                args.append((yield from self._eval_expr(a, ctx)))
            kind = name[5:]
            res = yield SimdReq(kind, id(e), args)
            return res
        if name.startswith("atomic_"):
            return (yield from self._eval_atomic(e, ctx))
        vals = []
        for a in e.args:
            vals.append((yield from self._eval_expr(a, ctx)))
        if name == "float2":
            if len(vals) == 1:
                c = f32(float(vals[0]))
                return VectorVal("float2", (c, c))
            if len(vals) == 2:
                return VectorVal("float2", (f32(float(vals[0])), f32(float(vals[1]))))
            raise SimError(f"float2 expects 1 or 2 args, got {len(vals)}")
        if name == "uint3":
            if len(vals) == 1:
                c = to_unsigned(vals[0], 32)
                return VectorVal("uint3", (c, c, c))
            if len(vals) == 3:
                return VectorVal("uint3", tuple(to_unsigned(v, 32) for v in vals))
            raise SimError(f"uint3 expects 1 or 3 args, got {len(vals)}")
        if name == "uint2":
            if len(vals) == 1:
                c = to_unsigned(vals[0], 32)
                return VectorVal("uint2", (c, c))
            if len(vals) == 2:
                return VectorVal("uint2", (to_unsigned(vals[0], 32), to_unsigned(vals[1], 32)))
            raise SimError(f"uint2 expects 1 or 2 args, got {len(vals)}")
        if name == "level":
            return f32(float(vals[0]))
        if name == "float4":
            if len(vals) == 1:
                c = f32(float(vals[0]))
                return VectorVal("float4", (c, c, c, c))
            if len(vals) == 4:
                return VectorVal("float4", tuple(f32(float(v)) for v in vals))
            raise SimError(f"float4 expects 1 or 4 args, got {len(vals)}")
        if name == "as_type":
            if e.template_type is None:
                raise SimError("as_type missing template type")
            return self._as_type(e.template_type, vals[0])
        if name == "sqrt":
            return f32(math.sqrt(float(vals[0])))
        if name == "fma":
            a, b, c = float(vals[0]), float(vals[1]), float(vals[2])
            try:
                return f32(math.fma(a, b, c))
            except AttributeError:
                return f32(a * b + c)
        if name == "popcount":
            return to_unsigned(vals[0], 64).bit_count()
        if name == "clz":
            v = to_unsigned(vals[0], 32)
            return 32 if v == 0 else 32 - v.bit_length()
        if name == "ctz":
            v = to_unsigned(vals[0], 32)
            return 32 if v == 0 else (v & -v).bit_length() - 1
        raise SimError(f"unknown builtin call {name}")

    def _atomic_elem_kind(self, e: Call) -> str:
        a0 = e.args[0]
        if isinstance(a0, Cast) and a0.type is not None:
            b = a0.type.base
            if b in ("atomic_int", "atomic_uint", "atomic_float"):
                return b
        return "atomic_uint"

    def _atomic_read(self, addr: int, kind: str) -> Any:
        raw = self.mem.read_u32(addr)
        if kind == "atomic_float":
            return struct.unpack("<f", struct.pack("<I", raw))[0]
        if kind == "atomic_int":
            return to_signed(raw, 32)
        return raw

    def _atomic_write(self, addr: int, kind: str, v: Any) -> None:
        if kind == "atomic_float":
            raw = struct.unpack("<I", struct.pack("<f", f32(float(v))))[0]
        else:
            raw = to_unsigned(v, 32)
        self.mem.write_u32(addr, raw)

    def _eval_atomic(self, e: Call, ctx: ThreadCtx) -> Iterator[Any]:
        name = e.name
        if name == "atomic_thread_fence":
            for a in e.args:
                yield from self._eval_expr(a, ctx)
            return None
        kind = self._atomic_elem_kind(e)
        vals = []
        for a in e.args:
            vals.append((yield from self._eval_expr(a, ctx)))
        addr = int(vals[0])
        if name == "atomic_load_explicit":
            return self._atomic_read(addr, kind)
        if name == "atomic_store_explicit":
            self._atomic_write(addr, kind, vals[1])
            return None
        if name == "atomic_exchange_explicit":
            old = self._atomic_read(addr, kind)
            self._atomic_write(addr, kind, vals[1])
            return old
        if name == "atomic_compare_exchange_weak_explicit":
            exp_addr = int(vals[1])
            cell = ctx.local_cells.get(exp_addr)
            if cell is None:
                raise SimError(f"atomic CAS expected pointer {exp_addr:#x} is not a thread-local cell")
            exp_val = self._normalize(cell.ty, cell.value)
            old_raw = self.mem.read_u32(addr)
            exp_raw = to_unsigned(exp_val, 32) if kind != "atomic_float" else struct.unpack("<I", struct.pack("<f", f32(float(exp_val))))[0]
            if old_raw == exp_raw:
                self._atomic_write(addr, kind, vals[2])
                return True
            # update expected with old value
            old_val = self._atomic_read(addr, kind)
            cell.value = self._normalize(cell.ty, old_val)
            return False
        if name == "atomic_fetch_min_explicit" or name == "atomic_fetch_max_explicit":
            old = self._atomic_read(addr, kind)
            newval = vals[1]
            if name == "atomic_fetch_min_explicit":
                chosen = newval if newval < old else old
            else:
                chosen = newval if newval > old else old
            self._atomic_write(addr, kind, chosen)
            return old
        if name.startswith("atomic_fetch_") and name.endswith("_explicit"):
            op = name[len("atomic_fetch_"):-len("_explicit")]
            old = self._atomic_read(addr, kind)
            v = vals[1]
            if kind == "atomic_float":
                if op == "add": nv = f32(float(old) + float(v))
                elif op == "sub": nv = f32(float(old) - float(v))
                else: raise SimError(f"unsupported atomic_float operation {op}")
            else:
                a = int(old) & 0xFFFFFFFF
                b = to_unsigned(v, 32)
                if op == "add": nv = (a + b) & 0xFFFFFFFF
                elif op == "sub": nv = (a - b) & 0xFFFFFFFF
                elif op == "and": nv = a & b
                elif op == "or": nv = a | b
                elif op == "xor": nv = a ^ b
                else: raise SimError(f"unsupported atomic operation {op}")
                nv = self._normalize(TySpecFor(kind), nv)
            self._atomic_write(addr, kind, nv)
            return old
        raise SimError(f"unsupported atomic builtin {name}")

    # ---- statements ----

    def _exec_block(self, b: Block | None, ctx: ThreadCtx, new_scope: bool = True) -> Iterator[Any]:
        if b is None:
            return
        if new_scope:
            ctx.env.push()
        try:
            for s in b.stmts:
                yield from self._exec_stmt(s, ctx)
        finally:
            if new_scope:
                ctx.env.pop()

    def _exec_stmt(self, s, ctx: ThreadCtx) -> Iterator[Any]:
        env = ctx.env
        if isinstance(s, Block):
            yield from self._exec_block(s, ctx, True)
        elif isinstance(s, Decl):
            if s.type is None:
                raise SimError("declaration without type")
            ty = s.type
            # Special byte-array regions shared by the emitted kernel.
            if ty.array is not None and s.name == "__smem":
                val = ArrayVal(elem_ty=TypeSpec(base="uchar"), count=ty.array, buf=ctx.smem_buf, addr=ctx.smem_addr)
                env.declare(s.name, ty, val)
                return
            if ty.array is not None and s.name == "__priv":
                val = ArrayVal(elem_ty=TypeSpec(base="uchar"), count=ty.array, buf=ctx.priv_buf, addr=ctx.priv_addr)
                env.declare(s.name, ty, val)
                return
            if s.init is not None:
                init = yield from self._eval_expr(s.init, ctx)
                if isinstance(init, NullInit):
                    val = self._default_value(ty)
                else:
                    if ty.array is not None and isinstance(init, ArrayVal):
                        val = init
                    else:
                        val = self._normalize(ty, init)
            else:
                val = self._default_value(ty)
            if ty.array is not None and not isinstance(val, ArrayVal):
                elem_ty = TypeSpec(base=ty.base, quals=list(ty.quals), ptr=ty.ptr)
                esz = self._type_size(elem_ty)
                buf = bytearray(max(1, ty.array * esz))
                addr = self.mem.alloc(len(buf), align=max(1, min(16, esz)), kind="local")
                val = ArrayVal(elem_ty=elem_ty, count=ty.array, buf=buf, addr=addr)
            env.declare(s.name, ty, val)
        elif isinstance(s, ExprStmt):
            yield from self._eval_expr(s.expr, ctx)
        elif isinstance(s, IfStmt):
            c = yield from self._eval_expr(s.cond, ctx)
            if bool(c):
                yield from self._exec_stmt(s.then, ctx)
            elif s.other is not None:
                yield from self._exec_stmt(s.other, ctx)
        elif isinstance(s, WhileStmt):
            while True:
                c = yield from self._eval_expr(s.cond, ctx)
                if not bool(c):
                    break
                try:
                    yield from self._exec_stmt(s.body, ctx)
                except _Break:
                    break
                except _Continue:
                    continue
        elif isinstance(s, SwitchStmt):
            v = yield from self._eval_expr(s.cond, ctx)
            match = None
            default = None
            for idx, (ce, body) in enumerate(s.cases):
                if ce is None:
                    default = idx
                else:
                    cv = yield from self._eval_expr(ce, ctx)
                    if match is None and cv == v:
                        match = idx
            start = match if match is not None else default
            if start is not None:
                try:
                    for idx in range(start, len(s.cases)):
                        yield from self._exec_stmt(s.cases[idx][1], ctx)
                except _Break:
                    pass
        elif isinstance(s, BreakStmt):
            raise _Break()
        elif isinstance(s, ContinueStmt):
            raise _Continue()
        elif isinstance(s, ReturnStmt):
            val = None
            if s.expr is not None:
                val = yield from self._eval_expr(s.expr, ctx)
            raise _Return(val)
        else:
            raise SimError(f"unsupported statement {type(s).__name__}")


def TySpecFor(kind: str) -> TypeSpec:
    if kind == "atomic_float":
        return TypeSpec(base="float")
    if kind == "atomic_int":
        return TypeSpec(base="int")
    return TypeSpec(base="uint")


@dataclass
class _ThreadState:
    gen: Iterator[Any]
    ctx: ThreadCtx
    waiting: Any = None
    resume: bool = False
    resume_value: Any = None


# ---------------------------------------------------------------------------
# High-level helpers and CLI
# ---------------------------------------------------------------------------

def load_bundle_metal_module(raw: bytes, symbol: str | None = None) -> str:
    """Extract one MSL module from a FICSHGPU bundle or host binary."""
    errs = verify_bundle_bytes(raw)
    if errs:
        raise SimError("bundle verification failed: " + "; ".join(errs[:5]))
    pos = raw.find(b"FICSHGPU")
    magic, ver, kcnt, bcnt, mcnt, total = struct.unpack_from("<8sIIIIQ", raw, pos)
    meta_off = pos + 32 + kcnt * 24
    blob_off = meta_off + mcnt * 88
    blobs: list[bytes] = []
    for bi in range(bcnt):
        boff, blen = struct.unpack_from("<QQ", raw, blob_off + bi * 16)
        blobs.append(raw[pos + boff:pos + boff + blen])
    for mi in range(mcnt):
        f = struct.unpack_from("<IIIIII", raw, meta_off + mi * 88)
        kid, be, sub, bi, arg_size, flags = f
        if be != 6:
            continue
        symoff, symlen = struct.unpack_from("<II", raw, meta_off + mi * 88 + 44)
        sym = raw[pos + symoff:pos + symoff + symlen].decode()
        if symbol is None or sym == symbol:
            b = blobs[bi]
            if b.endswith(b"\x00"):
                b = b[:-1]
            return b.decode("utf-8")
    raise SimError("no matching Metal module in bundle")


def pack_args(*parts: tuple[Any, TypeSpec]) -> bytes:
    """Pack kernel argument values using the compiler's natural-alignment ABI."""
    out = bytearray()
    sizes = {"char": 1, "uchar": 1, "short": 2, "ushort": 2, "int": 4, "uint": 4,
             "long": 8, "ulong": 8, "float": 4, "half": 2, "bool": 1}
    for val, ts in parts:
        if ts.ptr > 0:
            size, al = 8, 8
        elif ts.base in sizes:
            size = sizes[ts.base]
            al = size
        else:
            raise SimError(f"pack_args: unsupported type {ts.base}")
        while len(out) % al:
            out.append(0)
        if ts.base == "float":
            out += struct.pack("<f", f32(float(val)))
        elif ts.base == "half":
            out += struct.pack("<e", f16(float(val)))
        elif ts.ptr > 0:
            out += struct.pack("<Q", int(val) & 0xFFFFFFFFFFFFFFFF)
        else:
            out += (int(val) & ((1 << (size * 8)) - 1)).to_bytes(size, "little")
    return bytes(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Simulate a FicshScript-emitted Metal kernel offline")
    ap.add_argument("file", help="emitted .metal module")
    ap.add_argument("--kernel", required=True)
    ap.add_argument("--wg", default=None, help="workgroup size x,y,z (default: metadata)")
    ap.add_argument("--groups", default="1,1,1", help="threadgroup count x,y,z")
    ap.add_argument("--simd", type=int, default=32)
    ns = ap.parse_args(argv)
    try:
        mod = parse_msl(Path(ns.file).read_text(encoding="utf-8"))
        wg = None
        if ns.wg:
            wg = tuple(int(x) for x in ns.wg.split(","))
        groups = tuple(int(x) for x in ns.groups.split(","))
        sim = MetalSim(mod, simd_size=ns.simd)
        sim.launch(ns.kernel, b"", wg=wg, groups=groups)
    except Exception as ex:
        print(f"sim_metal_msl: {ex}", file=sys.stderr)
        return 1
    print("ok")
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main())
