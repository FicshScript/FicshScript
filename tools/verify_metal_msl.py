#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Offline verifier for FicshScript's emitted Metal Shading Language subset.

This is the Metal analogue of spirv-val: it parses the emitted MSL and checks
the subset's syntax, types, address spaces, kernel ABI and MSL restrictions.
It does not replace Apple's Metal compiler; it is the project's L2 offline
contract checker.  With --bundle it also validates the embedded FICSHGPU
metadata against the MSL module.
"""

from __future__ import annotations

import argparse
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path

from metal_msl import (
    Assign, Binary, Block, BoolLit, BreakStmt, Call, Cast, ContinueStmt, Decl,
    Expr, ExprStmt, IfStmt, Index, KernelDef, Member, MethodCall, Module, Name, NullInit,
    NumLit, ParseError, Postfix, ReturnStmt, SwitchStmt, Ternary, TypeSpec,
    Unary, WhileStmt, parse_msl,
)

ATOMIC_ELEM = {"atomic_int": "int", "atomic_uint": "uint", "atomic_float": "float"}
INT_INFO = {
    "bool": (1, False), "char": (8, True), "uchar": (8, False),
    "short": (16, True), "ushort": (16, False),
    "int": (32, True), "uint": (32, False),
    "long": (64, True), "ulong": (64, False),
}
MEM_ORDERS = {
    "memory_order_relaxed", "memory_order_acquire", "memory_order_release",
    "memory_order_acq_rel", "memory_order_seq_cst",
}
MEM_FLAGS = {
    "mem_flags::mem_none", "mem_flags::mem_device", "mem_flags::mem_threadgroup",
    "mem_flags::mem_texture", "mem_flags::mem_threadgroup_imageblock",
    "mem_flags::mem_object_data",
}
SCOPES = {
    "thread_scope_thread", "thread_scope_simdgroup",
    "thread_scope_threadgroup", "thread_scope_device",
}
ADDR_QUALS = {"device": "device", "threadgroup": "threadgroup", "thread": "thread", "constant": "constant", "object_data": "object_data"}


@dataclass
class Ty:
    kind: str
    name: str = ""
    bits: int = 0
    signed: bool = False
    space: str | None = None
    elem: "Ty | None" = None
    count: int | None = None
    fields: dict[str, "Ty"] | None = None
    is_ref: bool = False
    quals: frozenset[str] = frozenset()
    tex_access: str = ""

    def is_int(self) -> bool:
        return self.kind == "int"

    def is_arith(self) -> bool:
        return self.kind in ("int", "float", "half")

    def is_scalar(self) -> bool:
        return self.kind in ("int", "float", "half", "bool")

    def is_ptr(self) -> bool:
        return self.kind == "ptr"

    def is_struct(self) -> bool:
        return self.kind == "struct"

    def is_aggregate(self) -> bool:
        return self.kind in ("struct", "array")

    def deref(self) -> "Ty":
        return self.elem if self.elem is not None else TY_VOID

    def copy(self, **kw) -> "Ty":
        d = dict(kind=self.kind, name=self.name, bits=self.bits, signed=self.signed,
                 space=self.space, elem=self.elem, count=self.count, fields=self.fields,
                 is_ref=self.is_ref, quals=self.quals, tex_access=self.tex_access)
        d.update(kw)
        return Ty(**d)


TY_VOID = Ty("void", name="void")
TY_BOOL = Ty("bool", name="bool", bits=8)
TY_U8 = Ty("int", name="uchar", bits=8, signed=False)
TY_I32 = Ty("int", name="int", bits=32, signed=True)
TY_U32 = Ty("int", name="uint", bits=32, signed=False)
TY_U64 = Ty("int", name="ulong", bits=64, signed=False)
TY_F32 = Ty("float", name="float", bits=32)
TY_F2 = Ty("floatvec2", name="float2", bits=32)
TY_F4 = Ty("floatvec", name="float4", bits=32)
TY_U2 = Ty("intvec2", name="uint2", bits=32, signed=False)
TY_SAMPLER = Ty("sampler", name="sampler")
TY_LEVEL = Ty("level", name="level")
TY_MESH = Ty("mesh", name="mesh")
TY_MGP = Ty("mesh_grid_properties", name="mesh_grid_properties")
TY_HALF = Ty("half", name="half", bits=16)
TY_VOTE = Ty("vote", name="simd_vote", bits=64)
TY_ENUM = Ty("enum", name="enum")


@dataclass
class Issue:
    line: int
    msg: str

    def __str__(self) -> str:
        return f"line {self.line}: {self.msg}" if self.line else self.msg


class Verifier:
    def __init__(self, mod: Module, target_ver: int | None = None):
        self.mod = mod
        self.ver = target_ver or mod.meta.ver or 32
        self.issues: list[Issue] = []
        self.struct_tys: dict[str, Ty] = {}
        self.build_structs()

    def err(self, line: int, msg: str) -> None:
        self.issues.append(Issue(line, msg))

    def build_structs(self) -> None:
        for name, sd in self.mod.structs.items():
            self.struct_tys[name] = Ty("struct", name=name, fields={})
        for name, sd in self.mod.structs.items():
            fields: dict[str, Ty] = {}
            for fty, fname in sd.fields:
                ty = self.resolve_type(fty)
                if fname in fields:
                    self.err(sd.line, f"duplicate struct field {name}.{fname}")
                fields[fname] = ty
            self.struct_tys[name] = Ty("struct", name=name, fields=fields)

    def resolve_type(self, ts: TypeSpec) -> Ty:
        if ts.base in ("double", "longdouble") or ts.base in ("long long",):
            self.err(ts.line, f"{ts.base} is not available in Metal Shading Language")
            return TY_VOID
        quals = frozenset(ts.quals)
        if ts.base in INT_INFO:
            bits, signed = INT_INFO[ts.base]
            base = Ty("bool" if ts.base == "bool" else "int", name=ts.base, bits=bits, signed=signed, quals=quals)
        elif ts.base == "float":
            base = TY_F32.copy(quals=quals)
        elif ts.base == "float2":
            base = TY_F2.copy(quals=quals)
        elif ts.base == "float4":
            base = TY_F4.copy(quals=quals)
        elif ts.base == "uint2":
            base = TY_U2.copy(quals=quals)
        elif ts.base == "texture2d":
            if ts.tex_elem != "float" or ts.tex_access not in ("access::sample", "access::read", "access::write"):
                self.err(ts.line, f"unsupported texture2d<{ts.tex_elem}, {ts.tex_access}>")
            base = Ty("texture2d", name="texture2d", tex_access=ts.tex_access, quals=quals)
        elif ts.base == "depth2d":
            if ts.tex_elem != "float" or ts.tex_access != "access::sample":
                self.err(ts.line, f"unsupported depth2d<{ts.tex_elem}, {ts.tex_access}>")
            base = Ty("depth2d", name="depth2d", tex_access=ts.tex_access, quals=quals)
        elif ts.base == "sampler":
            base = TY_SAMPLER.copy(quals=quals)
        elif ts.base == "mesh":
            base = TY_MESH.copy(quals=quals)
        elif ts.base == "mesh_grid_properties":
            base = TY_MGP.copy(quals=quals)
        elif ts.base == "half":
            base = TY_HALF.copy(quals=quals)
        elif ts.base in ("uint3", "ushort3"):
            base = Ty("intvec", name=ts.base, bits=32 if ts.base == "uint3" else 16, signed=False, quals=quals)
        elif ts.base in ATOMIC_ELEM:
            base = Ty("atomic", name=ts.base, bits=32 if ts.base != "atomic_float" else 32, quals=quals)
        elif ts.base == "simd_vote":
            base = TY_VOTE.copy(quals=quals)
        elif ts.base == "void":
            base = TY_VOID.copy(quals=quals)
        elif ts.base in self.struct_tys:
            base = self.struct_tys[ts.base].copy(quals=quals)
        else:
            self.err(ts.line, f"unknown type {ts.base}")
            return TY_VOID
        ty = base
        for _ in range(ts.ptr):
            space = None
            for q in ts.quals:
                if q in ADDR_QUALS:
                    space = ADDR_QUALS[q]
            ty = Ty("ptr", name="ptr", bits=64, signed=False, space=space, elem=ty,
                    is_ref=ts.ref if ts.ptr == 0 else False, quals=frozenset())
        if ts.array is not None:
            arr_space = next((ADDR_QUALS[q] for q in ts.quals if q in ADDR_QUALS), None)
            ty = Ty("array", name="array", bits=0, elem=ty.copy(quals=frozenset()), count=ts.array, space=arr_space)
        if ts.ref and ts.ptr == 0:
            ty = ty.copy(is_ref=True, space=next((ADDR_QUALS[q] for q in ts.quals if q in ADDR_QUALS), None))
        return ty

    def check(self) -> list[Issue]:
        if not self.mod.meta.kernels:
            self.err(0, "module has no @metal-kernel metadata")
        by_name = {k.name: k for k in self.mod.kernels}
        if len(by_name) != len(self.mod.kernels):
            self.err(0, "duplicate kernel definition")
        meta_names = [m.name for m in self.mod.meta.kernels]
        if sorted(meta_names) != sorted(by_name):
            self.err(0, f"kernel metadata names {meta_names} do not match module kernels {list(by_name)}")
        for m in self.mod.meta.kernels:
            if m.name not in by_name:
                continue
            self.check_metadata(m, by_name[m.name])
        for k in self.mod.kernels:
            self.check_kernel(k)
        self.check_varying_interface()
        return self.issues

    def check_varying_interface(self) -> None:
        vs_sd = self.mod.structs.get("__ficsh_vs_out")
        fs_sd = self.mod.structs.get("__ficsh_fs_in")
        if fs_sd is None:
            return
        if vs_sd is None:
            self.err(fs_sd.line, "__ficsh_fs_in requires a matching __ficsh_vs_out in the module")
            return
        def user_map(sd) -> dict[str, bool]:
            out: dict[str, bool] = {}
            for _ft, fn in sd.fields:
                for a in sd.field_attrs.get(fn, []):
                    compact = a.replace(" ", "")
                    if "user(" in compact:
                        start = compact.find("user(") + 5
                        end = compact.find(")", start)
                        if end > start:
                            loc = compact[start:end]
                            out[loc] = ",flat" in compact or compact.endswith("flat")
            return out
        vs_locs = user_map(vs_sd)
        fs_locs = user_map(fs_sd)
        for loc, is_flat in fs_locs.items():
            if loc not in vs_locs:
                self.err(fs_sd.line, f"fragment varying [[user({loc})]] has no matching output in __ficsh_vs_out")
            elif vs_locs[loc] != is_flat:
                self.err(fs_sd.line, f"varying [[user({loc})]] interpolation qualifier mismatch (flat={vs_locs[loc]} vs {is_flat})")

    def check_metadata(self, m, k: KernelDef) -> None:
        if self.mod.meta.ver not in (32, 41):
            self.err(0, f"unsupported MSL target version {self.mod.meta.ver}")
        if m.arg_bytes < 0:
            self.err(m.line, "negative arg_bytes in kernel metadata")
        if m.wg[0] < 0 or m.wg[1] < 0 or m.wg[2] < 0:
            self.err(m.line, "negative workgroup dimension in kernel metadata")
        if m.wg[0] > 0 and m.wg[0] * m.wg[1] * m.wg[2] > 1024:
            self.err(m.line, "fixed workgroup exceeds Metal's 1024-thread limit")
        if m.lds < 0 or m.lds > 32768:
            self.err(m.line, f"threadgroup memory {m.lds} exceeds the conservative 32 KiB Metal floor")
        if m.max_wg < 0 or m.max_wg > 1024:
            self.err(m.line, f"invalid max_wg {m.max_wg}")
        if m.trap not in (0, 1):
            self.err(m.line, "trap metadata must be 0 or 1")
        if m.req_sg not in (0, 32, 64):
            self.err(m.line, f"unsupported required subgroup size {m.req_sg}")
        want_stage = {"kernel": 0, "vertex": 2, "fragment": 3, "mesh": 4, "object": 5}[k.stage]
        if m.stage != want_stage:
            self.err(m.line, f"{k.name}: metadata stage {m.stage} does not match [[{k.stage}]]")
        if k.stage in ("vertex", "fragment"):
            if m.wg != (0, 0, 0):
                self.err(m.line, f"{k.name}: graphics stage must have wg=0,0,0")
            if m.lds != 0:
                self.err(m.line, f"{k.name}: graphics stage must not declare threadgroup memory")
            if m.req_sg != 0:
                self.err(m.line, f"{k.name}: graphics stage must not require a subgroup size")
        arg_name = f"__ficsh_args_{m.kid}"
        if arg_name not in self.struct_tys:
            self.err(m.line, f"missing argument struct {arg_name}")
        else:
            data = self.struct_tys[arg_name].fields.get("data")
            if data is None or data.kind != "array":
                self.err(m.line, f"{arg_name} must contain an array named data")
            else:
                want = max(1, m.arg_bytes)
                if data.count != want:
                    self.err(m.line, f"{arg_name}.data has {data.count} bytes, metadata says {want}")
        # The kernel's parameter list must name the right argument blob.
        if k.params and k.params[0].type.base != arg_name:
            self.err(k.line, f"kernel {k.name} uses {k.params[0].type.base}, metadata expects {arg_name}")

    def check_entry_resource_params(self, k: KernelDef, start_idx: int, param_types: dict[str, Ty], seen_attrs: set[str]) -> None:
        for p in k.params[start_idx:]:
            ty = self.resolve_type(p.type)
            if p.name in param_types:
                self.err(p.line, f"{k.name}: duplicate parameter {p.name}")
            param_types[p.name] = ty
            if k.stage == "mesh" and ty.kind == "mesh" and not p.attrs:
                continue
            if k.stage == "object" and ty.kind == "mesh_grid_properties" and not p.attrs:
                continue
            if len(p.attrs) != 1:
                self.err(p.line, f"{k.name}: parameter {p.name} needs exactly one attribute")
                continue
            attr = p.attrs[0].replace(" ", "")
            if attr in seen_attrs:
                self.err(p.line, f"{k.name}: duplicate parameter attribute {attr}")
            seen_attrs.add(attr)
            if k.stage in ("mesh", "object") and attr == "payload":
                if not (ty.is_struct() and ty.name == "__ficsh_payload" and ty.is_ref and ty.space == "object_data"):
                    self.err(p.line, f"{k.name}: [[payload]] parameter must be object_data [const] __ficsh_payload&")
            elif k.stage == "fragment" and attr == "stage_in":
                if not (ty.is_struct() and ty.name == "__ficsh_fs_in"):
                    self.err(p.line, f"{k.name}: [[stage_in]] parameter must be __ficsh_fs_in")
            elif attr.startswith("texture(") and attr.endswith(")"):
                if ty.kind not in ("texture2d", "depth2d"):
                    self.err(p.line, f"{k.name}: [[{attr}]] parameter must be texture2d or depth2d")
            elif attr.startswith("sampler(") and attr.endswith(")"):
                if ty.kind != "sampler":
                    self.err(p.line, f"{k.name}: [[{attr}]] parameter must be sampler")
            else:
                self.err(p.line, f"{k.name}: unexpected parameter attribute [[{attr}]] on {p.name}")

    def check_kernel(self, k: KernelDef) -> None:
        if k.stage == "vertex":
            self.check_graphics_stage(k, "vertex", "__ficsh_vs_out", "position", "position", [
                ("uint", "vertex_id"),
                ("uint", "instance_id"),
            ])
            return
        if k.stage == "fragment":
            self.check_graphics_stage(k, "fragment", "__ficsh_fs_out", "color", "color(0)", [
                ("float4", "position"),
                ("bool", "front_facing"),
            ])
            return
        if k.stage not in k.attrs:
            self.err(k.line, f"{k.name}: top-level MSL {k.stage} function needs [[{k.stage}]]")
        if len(k.params) < 11:
            self.err(k.line, f"{k.name}: expected at least 11 fixed ABI parameters (args, trap, 5 uint3 ids, 4 uint simd ids), got {len(k.params)}")
        param_types: dict[str, Ty] = {}
        seen_attrs: set[str] = set()
        expected_tail = [
            ("uint3", "thread_position_in_grid"),
            ("uint3", "thread_position_in_threadgroup"),
            ("uint3", "threadgroup_position_in_grid"),
            ("uint3", "threads_per_threadgroup"),
            ("uint3", "threadgroups_per_grid"),
            ("uint", "threads_per_simdgroup"),
            ("uint", "thread_index_in_simdgroup"),
            ("uint", "simdgroup_index_in_threadgroup"),
            ("uint", "simdgroups_per_threadgroup"),
        ]
        for i, p in enumerate(k.params[:11]):
            ty = self.resolve_type(p.type)
            if p.name in param_types:
                self.err(p.line, f"{k.name}: duplicate parameter {p.name}")
            param_types[p.name] = ty
            if len(p.attrs) != 1:
                self.err(p.line, f"{k.name}: parameter {p.name} needs exactly one attribute")
                continue
            attr = p.attrs[0].replace(" ", "")
            if attr in seen_attrs:
                self.err(p.line, f"{k.name}: duplicate parameter attribute {attr}")
            seen_attrs.add(attr)
            if i == 0:
                want_struct = k.params[0].type.base
                if not (ty.is_struct() and ty.is_ref and ty.space == "constant" and attr == "buffer(0)"):
                    self.err(p.line, f"{k.name}: first parameter must be 'constant {want_struct}& __args [[buffer(0)]]'")
            elif i == 1:
                if not (ty.is_ptr() and ty.space == "device" and ty.elem.name == "uchar" and attr == "buffer(1)"):
                    self.err(p.line, f"{k.name}: second parameter must be 'device uchar* __trap [[buffer(1)]]'")
            elif i - 2 < len(expected_tail):
                want_ty, want_attr = expected_tail[i - 2]
                if attr != want_attr or ty.name != want_ty:
                    self.err(p.line, f"{k.name}: parameter {p.name} must be {want_ty} [[{want_attr}]]")
        if len(k.params) > 11:
            self.check_entry_resource_params(k, 11, param_types, seen_attrs)
        scopes: list[dict[str, Ty]] = [param_types]
        self.check_block(k.body, scopes, k, in_loop=False, in_switch=False)

    def check_graphics_stage(self, k: KernelDef, stage: str, ret_struct: str, field_name: str,
                             field_attr: str, tail: list[tuple[str, str]]) -> None:
        if stage not in k.attrs:
            self.err(k.line, f"{k.name}: graphics entry needs [[{stage}]]")
        if k.ret_type is None or k.ret_type.base != ret_struct or k.ret_type.ptr != 0 or k.ret_type.ref:
            self.err(k.line, f"{k.name}: [[{stage}]] must return {ret_struct}")
        sd = self.mod.structs.get(ret_struct)
        if sd is None:
            self.err(k.line, f"{k.name}: missing stage output struct {ret_struct}")
        else:
            fmap = {fn: ft for ft, fn in sd.fields}
            if stage == "fragment" and "color0" in fmap:
                check_fn, check_attr = "color0", "color(0)"
            else:
                check_fn, check_attr = field_name, field_attr
            if check_fn not in fmap or fmap[check_fn].base != "float4":
                self.err(sd.line, f"{ret_struct} must contain float4 {check_fn} [[{check_attr}]]")
            fattrs = [a.replace(" ", "") for a in sd.field_attrs.get(check_fn, [])]
            if check_attr not in fattrs:
                self.err(sd.line, f"{ret_struct}.{check_fn} must carry [[{check_attr}]]")
        want_n = 2 + len(tail)
        if len(k.params) < want_n:
            self.err(k.line, f"{k.name}: expected at least {want_n} ABI parameters for [[{stage}]], got {len(k.params)}")
        param_types: dict[str, Ty] = {}
        seen_attrs: set[str] = set()
        for i, p in enumerate(k.params[:want_n]):
            ty = self.resolve_type(p.type)
            if p.name in param_types:
                self.err(p.line, f"{k.name}: duplicate parameter {p.name}")
            param_types[p.name] = ty
            if len(p.attrs) != 1:
                self.err(p.line, f"{k.name}: parameter {p.name} needs exactly one attribute")
                continue
            attr = p.attrs[0].replace(" ", "")
            if attr in seen_attrs:
                self.err(p.line, f"{k.name}: duplicate parameter attribute {attr}")
            seen_attrs.add(attr)
            if i == 0:
                want_struct = k.params[0].type.base
                if not (ty.is_struct() and ty.is_ref and ty.space == "constant" and attr == "buffer(0)"):
                    self.err(p.line, f"{k.name}: first parameter must be 'constant {want_struct}& __args [[buffer(0)]]'")
            elif i == 1:
                if not (ty.is_ptr() and ty.space == "device" and ty.elem.name == "uchar" and attr == "buffer(1)"):
                    self.err(p.line, f"{k.name}: second parameter must be 'device uchar* __trap [[buffer(1)]]'")
            elif i - 2 < len(tail):
                want_ty, want_attr = tail[i - 2]
                if attr != want_attr or ty.name != want_ty:
                    self.err(p.line, f"{k.name}: parameter {p.name} must be {want_ty} [[{want_attr}]]")
        if len(k.params) > want_n:
            self.check_entry_resource_params(k, want_n, param_types, seen_attrs)
        scopes: list[dict[str, Ty]] = [param_types]
        self.check_block(k.body, scopes, k, in_loop=False, in_switch=False)

    # ---- type helpers ----

    def common_type(self, a: Ty, b: Ty) -> Ty:
        if a.kind == b.kind and a.name == b.name and a.space == b.space:
            return a
        if a.kind == "int" and b.kind == "int":
            bits = max(a.bits, b.bits, 32)
            signed = a.signed or b.signed
            name = ("long" if signed else "ulong") if bits == 64 else ("int" if signed else "uint")
            return Ty("int", name=name, bits=bits, signed=signed)
        if a.kind in ("float", "half") or b.kind in ("float", "half"):
            if (a.kind == "float" and b.kind == "float") or (a.kind == "half" and b.kind == "half"):
                return a
            return TY_F32
        return TY_VOID

    def compatible(self, dst: Ty, src: Ty, line: int, what: str = "assignment") -> None:
        if dst.kind == "void" or src.kind == "void":
            self.err(line, f"{what}: void type")
            return
        if dst.is_ref:
            dst = dst.copy(is_ref=False)
        if src.is_ref:
            src = src.copy(is_ref=False)
        if dst.kind in ("int", "bool", "float", "half") and src.kind in ("int", "bool", "float", "half"):
            return
        if dst.kind == "enum" or src.kind == "enum":
            return
        if dst.kind == "vote" and src.kind in ("int", "vote"):
            return
        if src.kind == "vote" and dst.kind in ("int",):
            return
        if dst.is_ptr() and src.is_ptr():
            if dst.space != src.space:
                self.err(line, f"{what}: pointer cast between address spaces {src.space} and {dst.space}")
                return
            return
        if dst.kind == "floatvec" and src.kind == "floatvec":
            return
        if dst.is_struct() and src.is_struct():
            if dst.name != src.name:
                self.err(line, f"{what}: struct type mismatch {src.name} -> {dst.name}")
            return
        if dst.kind == "array" and src.kind == "array":
            return
        if src.kind == "null":
            return
        self.err(line, f"{what}: cannot convert {src.kind}:{src.name} to {dst.kind}:{dst.name}")

    def decay(self, t: Ty) -> Ty:
        if t.kind == "array":
            return Ty("ptr", name="ptr", bits=64, space=t.space, elem=t.elem)
        return t

    def lookup(self, scopes: list[dict[str, Ty]], name: str, line: int) -> Ty:
        if name in MEM_ORDERS or name in MEM_FLAGS or name in SCOPES:
            return TY_ENUM
        for sc in reversed(scopes):
            if name in sc:
                return sc[name]
        self.err(line, f"undeclared identifier {name}")
        return TY_VOID

    def is_lvalue(self, e: Expr, scopes: list[dict[str, Ty]]) -> bool:
        if isinstance(e, Name):
            return any(e.name in sc for sc in reversed(scopes))
        if isinstance(e, Index):
            return True
        if isinstance(e, Member):
            return True
        if isinstance(e, Unary) and e.op == "*":
            return True
        return False

    # ---- expressions ----

    def check_expr(self, e: Expr, scopes: list[dict[str, Ty]], k: KernelDef) -> Ty:
        if isinstance(e, NumLit):
            if e.is_float:
                return TY_F32
            return TY_I32 if e.value < (1 << 31) else TY_U32 if e.value < (1 << 32) else TY_U64
        if isinstance(e, BoolLit):
            return TY_BOOL
        if isinstance(e, NullInit):
            return Ty("null")
        if isinstance(e, Name):
            return self.lookup(scopes, e.name, e.line)
        if isinstance(e, Unary):
            if e.op == "&":
                if not self.is_lvalue(e.expr, scopes):
                    self.err(e.line, "address-of requires an lvalue")
                t = self.check_expr(e.expr, scopes, k)
                return Ty("ptr", name="ptr", bits=64, space="thread", elem=t)
            t = self.check_expr(e.expr, scopes, k)
            if e.op == "*":
                if not t.is_ptr():
                    self.err(e.line, "dereference of a non-pointer")
                    return TY_VOID
                return t.elem
            if e.op == "!":
                if not (t.is_scalar() or t.kind == "ptr"):
                    self.err(e.line, "! needs a scalar or pointer")
                return TY_BOOL
            if e.op in ("~",):
                if not t.is_int():
                    self.err(e.line, "~ needs an integer")
                return t
            if e.op in ("-", "+", "++", "--"):
                if not t.is_arith():
                    self.err(e.line, f"unary {e.op} needs a numeric operand")
                if e.op in ("++", "--") and not self.is_lvalue(e.expr, scopes):
                    self.err(e.line, f"{e.op} needs an lvalue")
                return t
            self.err(e.line, f"unsupported unary operator {e.op}")
            return TY_VOID
        if isinstance(e, Postfix):
            t = self.check_expr(e.expr, scopes, k)
            if not t.is_arith():
                self.err(e.line, f"postfix {e.op} needs a numeric operand")
            if not self.is_lvalue(e.expr, scopes):
                self.err(e.line, f"postfix {e.op} needs an lvalue")
            return t
        if isinstance(e, Binary):
            a = self.decay(self.check_expr(e.left, scopes, k))
            b = self.decay(self.check_expr(e.right, scopes, k))
            op = e.op
            if op in ("&&", "||"):
                if not (a.is_scalar() or a.kind in ("ptr", "enum")) or not (b.is_scalar() or b.kind in ("ptr", "enum")):
                    self.err(e.line, f"{op} needs scalar operands")
                return TY_BOOL
            if op in ("==", "!=", "<", "<=", ">", ">="):
                if a.is_ptr() or b.is_ptr():
                    if not (a.is_ptr() and b.is_ptr() and a.space == b.space) and b.kind != "null" and a.kind != "null":
                        if not (op in ("==", "!=") and (a.is_ptr() and b.kind == "int" or b.is_ptr() and a.kind == "int")):
                            self.err(e.line, f"invalid pointer comparison with {op}")
                elif not ((a.is_scalar() or a.kind == "enum") and (b.is_scalar() or b.kind == "enum")):
                    self.err(e.line, f"invalid operands to {op}: {a.name}, {b.name}")
                return TY_BOOL
            if op in ("+", "-"):
                if a.is_ptr() and b.is_int():
                    return a
                if a.is_int() and b.is_ptr() and op == "+":
                    return b
                if a.is_ptr() and b.is_ptr() and op == "-":
                    return TY_U64
                if not (a.is_arith() and b.is_arith()):
                    self.err(e.line, f"invalid operands to {op}: {a.name}, {b.name}")
                    return TY_VOID
                return self.common_type(a, b)
            if op in ("*", "/", "%"):
                if not (a.is_arith() and b.is_arith()):
                    self.err(e.line, f"invalid operands to {op}: {a.name}, {b.name}")
                    return TY_VOID
                if op == "%" and not (a.is_int() and b.is_int()):
                    self.err(e.line, "% needs integer operands")
                return self.common_type(a, b)
            if op in ("<<", ">>"):
                if not (a.is_int() and b.is_int()):
                    self.err(e.line, f"shift needs integers, got {a.name}, {b.name}")
                return a
            if op in ("&", "|", "^"):
                if a.kind == "enum" or b.kind == "enum":
                    return TY_ENUM
                if not (a.is_int() and b.is_int()):
                    self.err(e.line, f"bitwise {op} needs integers")
                return self.common_type(a, b)
            self.err(e.line, f"unsupported binary operator {op}")
            return TY_VOID
        if isinstance(e, Ternary):
            c = self.check_expr(e.cond, scopes, k)
            if not (c.is_scalar() or c.kind == "ptr"):
                self.err(e.line, "ternary condition must be scalar")
            a = self.check_expr(e.then, scopes, k)
            b = self.check_expr(e.other, scopes, k)
            if a.is_ptr() or b.is_ptr():
                if a.is_ptr() and b.is_ptr() and a.space == b.space:
                    return a
                if a.kind == "null" or b.kind == "null":
                    return b if a.kind == "null" else a
                self.err(e.line, "ternary pointer branches must have the same address space")
                return TY_VOID
            return self.common_type(a, b)
        if isinstance(e, Assign):
            if not self.is_lvalue(e.target, scopes):
                self.err(e.line, "assignment target is not an lvalue")
            dst = self.check_expr(e.target, scopes, k)
            src = self.check_expr(e.value, scopes, k)
            if e.op == "=":
                self.compatible(dst, src, e.line)
            else:
                if not (dst.is_arith() or (e.op in ("&=", "|=", "^=", "<<=", ">>=") and dst.is_int())):
                    self.err(e.line, f"compound assignment {e.op} on {dst.name}")
                if e.op in ("&=", "|=", "^=", "<<=", ">>=") and not src.is_int():
                    self.err(e.line, f"compound assignment {e.op} needs an integer rhs")
            return dst
        if isinstance(e, Cast):
            dst = self.resolve_type(e.type)
            src = self.check_expr(e.expr, scopes, k)
            if src.kind == "null":
                return dst
            if dst.is_ptr():
                cast_space = next((ADDR_QUALS[q] for q in e.type.quals if q in ADDR_QUALS), None)
                null_lit = isinstance(e.expr, NumLit) and not e.expr.is_float and e.expr.value == 0
                if cast_space is None:
                    # `(T*)` from integer is only used for raw GPU addresses; require 64-bit integer.
                    if not (src.is_int() and src.bits == 64) and not null_lit:
                        self.err(e.line, f"pointer cast from non-64-bit integer {src.name}")
                elif src.is_ptr():
                    if dst.space != src.space:
                        self.err(e.line, f"pointer cast between address spaces {src.space} and {dst.space}")
                elif not ((src.is_int() and src.bits == 64) or null_lit):
                    self.err(e.line, f"pointer cast from {src.name}")
                # pointer target base must be a byte pointer or an atomic pointer
                if dst.elem is not None and dst.elem.kind not in ("int", "float", "half", "atomic", "struct"):
                    self.err(e.line, f"invalid pointee {dst.elem.kind} in pointer cast")
                return dst
            if src.is_ptr():
                if not (dst.is_int() and dst.bits == 64):
                    self.err(e.line, "pointer can only be cast to a 64-bit integer")
                return dst
            if src.kind == "vote":
                if not (dst.is_int() and dst.bits == 64):
                    self.err(e.line, "simd_vote can only be cast to uint64_t")
                return dst
            if dst.kind == "enum" or src.kind == "enum":
                return dst
            if not (dst.is_scalar() and src.is_scalar()):
                self.err(e.line, f"invalid cast from {src.name} to {dst.name}")
            return dst
        if isinstance(e, Index):
            base = self.check_expr(e.base, scopes, k)
            idx = self.check_expr(e.index, scopes, k)
            if not idx.is_int():
                self.err(e.line, "index must be an integer")
            if base.is_ptr():
                return base.elem
            if base.kind == "array":
                return base.elem
            if base.is_struct():
                self.err(e.line, "struct is not indexable")
                return TY_VOID
            self.err(e.line, f"cannot index {base.kind}:{base.name}")
            return TY_VOID
        if isinstance(e, Member):
            base = self.check_expr(e.base, scopes, k)
            if base.kind == "intvec" and e.name in ("x", "y", "z"):
                return Ty("int", name="uint" if base.bits == 32 else "ushort", bits=base.bits, signed=False)
            if base.kind == "floatvec" and e.name in ("x", "y", "z", "w"):
                return TY_F32
            if base.kind == "atomic" or base.is_ptr() or base.kind == "array":
                self.err(e.line, f"member access .{e.name} on {base.kind}")
                return TY_VOID
            if not base.is_struct() or base.fields is None:
                self.err(e.line, f"member access .{e.name} on non-struct {base.kind}")
                return TY_VOID
            if e.name not in base.fields:
                self.err(e.line, f"no field {e.name} in struct {base.name}")
                return TY_VOID
            return base.fields[e.name]
        if isinstance(e, Call):
            return self.check_call(e, scopes, k)
        if isinstance(e, MethodCall):
            return self.check_method_call(e, scopes, k)
        self.err(getattr(e, "line", 0), f"unhandled expression {type(e).__name__}")
        return TY_VOID

    def check_method_call(self, e: MethodCall, scopes: list[dict[str, Ty]], k: KernelDef) -> Ty:
        base = self.check_expr(e.base, scopes, k)
        m = e.name
        if base.kind == "texture2d":
            if m in ("get_width", "get_height"):
                if e.args:
                    self.err(e.line, f"{m} takes no arguments")
                return TY_U32
            if m == "sample":
                if base.tex_access != "access::sample":
                    self.err(e.line, f"texture2d.sample requires access::sample, got {base.tex_access}")
                if len(e.args) not in (2, 3):
                    self.err(e.line, f"texture2d.sample expects 2 or 3 arguments, got {len(e.args)}")
                    return TY_F4
                st = self.check_expr(e.args[0], scopes, k)
                ut = self.check_expr(e.args[1], scopes, k)
                if st.kind != "sampler":
                    self.err(e.args[0].line, "sample argument 0 must be sampler")
                if ut.kind != "floatvec2":
                    self.err(e.args[1].line, "sample argument 1 must be float2")
                if len(e.args) == 3:
                    lt = self.check_expr(e.args[2], scopes, k)
                    if lt.kind != "level":
                        self.err(e.args[2].line, "sample argument 2 must be level(f)")
                elif k.stage != "fragment":
                    self.err(e.line, "implicit-LOD sample() is only valid in [[fragment]]; pass level(lod)")
                return TY_F4
            if m == "gather":
                if base.tex_access != "access::sample":
                    self.err(e.line, f"texture2d.gather requires access::sample, got {base.tex_access}")
                if len(e.args) != 2:
                    self.err(e.line, "texture2d.gather expects 2 arguments")
                    return TY_F4
                st = self.check_expr(e.args[0], scopes, k)
                ut = self.check_expr(e.args[1], scopes, k)
                if st.kind != "sampler" or ut.kind != "floatvec2":
                    self.err(e.line, "texture2d.gather expects (sampler, float2)")
                return TY_F4
            if m == "read":
                if base.tex_access != "access::read":
                    self.err(e.line, f"texture2d.read requires access::read, got {base.tex_access}")
                if len(e.args) != 1 or self.check_expr(e.args[0], scopes, k).kind != "intvec2":
                    self.err(e.line, "texture2d.read expects (uint2)")
                return TY_F4
            if m == "write":
                if base.tex_access != "access::write":
                    self.err(e.line, f"texture2d.write requires access::write, got {base.tex_access}")
                if len(e.args) != 2:
                    self.err(e.line, "texture2d.write expects (float4, uint2)")
                    return TY_VOID
                vt = self.check_expr(e.args[0], scopes, k)
                ct = self.check_expr(e.args[1], scopes, k)
                if vt.kind != "floatvec" or ct.kind != "intvec2":
                    self.err(e.line, "texture2d.write expects (float4, uint2)")
                return TY_VOID
            self.err(e.line, f"unsupported texture2d method .{m}")
            return TY_VOID
        if base.kind == "mesh":
            if k.stage != "mesh":
                self.err(e.line, f"mesh.{m} is only valid in [[mesh]] functions")
            if m == "set_vertex":
                if len(e.args) != 2:
                    self.err(e.line, "mesh.set_vertex expects (uint, __ficsh_vs_out)")
                else:
                    self.check_expr(e.args[0], scopes, k)
                    self.check_expr(e.args[1], scopes, k)
                return TY_VOID
            if m == "set_index":
                if len(e.args) != 2:
                    self.err(e.line, "mesh.set_index expects (uint, uint)")
                else:
                    self.check_expr(e.args[0], scopes, k)
                    self.check_expr(e.args[1], scopes, k)
                return TY_VOID
            if m == "set_primitive_count":
                if len(e.args) != 1:
                    self.err(e.line, "mesh.set_primitive_count expects (uint)")
                else:
                    self.check_expr(e.args[0], scopes, k)
                return TY_VOID
            self.err(e.line, f"unsupported mesh method .{m}")
            return TY_VOID
        if base.kind == "mesh_grid_properties":
            if k.stage != "object":
                self.err(e.line, f"mesh_grid_properties.{m} is only valid in [[object]] functions")
            if m == "set_threadgroups_per_grid":
                if len(e.args) != 1:
                    self.err(e.line, "set_threadgroups_per_grid expects (uint3)")
                else:
                    self.check_expr(e.args[0], scopes, k)
                return TY_VOID
            self.err(e.line, f"unsupported mesh_grid_properties method .{m}")
            return TY_VOID
        if base.kind == "depth2d":
            if m in ("get_width", "get_height"):
                return TY_U32
            if m == "sample_compare":
                if len(e.args) != 3:
                    self.err(e.line, "depth2d.sample_compare expects (sampler, float2, float)")
                    return TY_F32
                st = self.check_expr(e.args[0], scopes, k)
                ut = self.check_expr(e.args[1], scopes, k)
                ct = self.check_expr(e.args[2], scopes, k)
                if st.kind != "sampler" or ut.kind != "floatvec2" or not ct.is_arith():
                    self.err(e.line, "depth2d.sample_compare expects (sampler, float2, float)")
                return TY_F32
            self.err(e.line, f"unsupported depth2d method .{m}")
            return TY_VOID
        self.err(e.line, f"method call .{m} on unsupported type {base.name}")
        return TY_VOID

    def check_call(self, e: Call, scopes: list[dict[str, Ty]], k: KernelDef) -> Ty:
        name = e.name
        if name == "discard_fragment":
            if k.stage != "fragment":
                self.err(e.line, "discard_fragment() is only valid in [[fragment]] functions")
            if e.args:
                self.err(e.line, "discard_fragment() takes no arguments")
            return TY_VOID
        if name in ("dfdx", "dfdy", "fwidth"):
            if k.stage != "fragment":
                self.err(e.line, f"{name}() is only valid in [[fragment]] functions")
            if len(e.args) != 1 or not self.check_expr(e.args[0], scopes, k).is_arith():
                self.err(e.line, f"{name}() expects 1 numeric argument")
            return TY_F32
        if name == "float2":
            if len(e.args) not in (1, 2):
                self.err(e.line, f"float2 constructor expects 1 or 2 arguments, got {len(e.args)}")
            for a in e.args:
                if not self.check_expr(a, scopes, k).is_arith():
                    self.err(a.line, "float2 component must be numeric")
            return TY_F2
        if name == "uint3":
            if len(e.args) not in (1, 3):
                self.err(e.line, f"uint3 constructor expects 1 or 3 arguments, got {len(e.args)}")
            for a in e.args:
                if not self.check_expr(a, scopes, k).is_arith():
                    self.err(a.line, "uint3 component must be numeric")
            return Ty("intvec", name="uint3", bits=32, signed=False)
        if name == "uint2":
            if len(e.args) not in (1, 2):
                self.err(e.line, f"uint2 constructor expects 1 or 2 arguments, got {len(e.args)}")
            for a in e.args:
                if not self.check_expr(a, scopes, k).is_arith():
                    self.err(a.line, "uint2 component must be numeric")
            return TY_U2
        if name == "level":
            if len(e.args) != 1 or not self.check_expr(e.args[0], scopes, k).is_arith():
                self.err(e.line, "level() expects 1 numeric argument")
            return TY_LEVEL
        if k.stage in ("vertex", "fragment") and (
            name in ("threadgroup_barrier", "simdgroup_barrier") or name.startswith("simd_")
        ):
            self.err(e.line, f"{name} is not available in [[{k.stage}]] functions")
            return TY_VOID
        if name == "float4":
            if len(e.args) not in (1, 4):
                self.err(e.line, f"float4 constructor expects 1 or 4 arguments, got {len(e.args)}")
                return TY_F4
            for a in e.args:
                t = self.check_expr(a, scopes, k)
                if not t.is_arith():
                    self.err(a.line, f"float4 component must be numeric, got {t.name}")
            return TY_F4
        if name == "as_type":
            if e.template_type is None or len(e.args) != 1:
                self.err(e.line, "as_type needs a template type and one argument")
                return TY_VOID
            dst = self.resolve_type(e.template_type)
            src = self.check_expr(e.args[0], scopes, k)
            ok = (dst.name, src.name) in {
                ("float", "uint"), ("float", "int"), ("uint", "float"), ("int", "float"),
                ("half", "ushort"), ("half", "short"), ("ushort", "half"), ("short", "half"),
            }
            if not ok:
                self.err(e.line, f"unsupported as_type<{dst.name}>({src.name})")
            return dst
        if name in ("sqrt", "fma"):
            ts = [self.check_expr(a, scopes, k) for a in e.args]
            want = 1 if name == "sqrt" else 3
            if len(ts) != want:
                self.err(e.line, f"{name} expects {want} arguments, got {len(ts)}")
                return TY_F32
            for t in ts:
                if t.kind != "float":
                    self.err(e.line, f"{name} expects float operands, got {t.name}")
            return TY_F32
        if name in ("popcount", "clz", "ctz"):
            ts = [self.check_expr(a, scopes, k) for a in e.args]
            if len(ts) != 1 or not ts[0].is_int():
                self.err(e.line, f"{name} expects one integer argument")
                return TY_I32
            return ts[0]
        if name in ("threadgroup_barrier", "simdgroup_barrier"):
            ts = [self.check_expr(a, scopes, k) for a in e.args]
            if not ts or any(t.kind != "enum" for t in ts):
                self.err(e.line, f"{name} expects mem_flags arguments")
            return TY_VOID
        if name.startswith("atomic_"):
            return self.check_atomic_call(e, scopes, k)
        if name.startswith("simd_"):
            return self.check_simd_call(e, scopes, k)
        self.err(e.line, f"unknown function call {name} (only the MSL subset built-ins are allowed)")
        return TY_VOID

    def check_atomic_call(self, e: Call, scopes: list[dict[str, Ty]], k: KernelDef) -> Ty:
        name = e.name
        ts = [self.check_expr(a, scopes, k) for a in e.args]
        if name == "atomic_thread_fence":
            if len(ts) != 3:
                self.err(e.line, "atomic_thread_fence needs (mem_flags, memory_order, thread_scope)")
            else:
                if not any(t.kind == "enum" for t in ts):
                    self.err(e.line, "atomic_thread_fence needs enum arguments")
                if self.ver < 41:
                    # MSL 3.2 exposes only seq_cst fences; all args are enum but check literal names.
                    if isinstance(e.args[1], Name) and e.args[1].name != "memory_order_seq_cst":
                        self.err(e.line, "MSL 3.2 atomic_thread_fence only supports memory_order_seq_cst")
            return TY_VOID
        if name in ("atomic_load_explicit", "atomic_store_explicit", "atomic_exchange_explicit") or name.startswith("atomic_fetch_"):
            if len(ts) < 2:
                self.err(e.line, f"{name} needs an atomic pointer")
                return TY_VOID
            p = ts[0]
            if not (p.is_ptr() and p.elem is not None and p.elem.kind == "atomic"):
                self.err(e.line, f"{name} first argument must point to an atomic type")
                return TY_VOID
            if p.space not in ("device", "threadgroup"):
                self.err(e.line, "Metal atomics can only operate on device or threadgroup memory")
            atomic_name = p.elem.name
            if atomic_name not in ATOMIC_ELEM:
                self.err(e.line, f"unsupported atomic element type {atomic_name}")
            if atomic_name == "atomic_float" and p.space == "threadgroup" and self.ver < 41:
                self.err(e.line, "atomic_float in threadgroup memory requires MSL 4.1")
            elem_ty = self.resolve_atomic_elem(atomic_name)
            # Last argument is a memory_order enum.
            if not isinstance(e.args[-1], Name) or e.args[-1].name not in MEM_ORDERS:
                self.err(e.line, f"{name} needs a memory_order argument")
            elif self.ver < 41 and e.args[-1].name != "memory_order_relaxed":
                self.err(e.line, f"{e.args[-1].name} on {name} requires MSL 4.1")
            if name == "atomic_load_explicit":
                if len(ts) != 2:
                    self.err(e.line, "atomic_load_explicit expects (ptr, order)")
                return elem_ty
            if name == "atomic_store_explicit":
                if len(ts) != 3:
                    self.err(e.line, "atomic_store_explicit expects (ptr, value, order)")
                elif len(ts) == 3:
                    self.compatible(elem_ty, ts[1], e.line, "atomic store value")
                return TY_VOID
            if name == "atomic_exchange_explicit":
                if len(ts) != 3:
                    self.err(e.line, "atomic_exchange_explicit expects (ptr, value, order)")
                elif len(ts) == 3:
                    self.compatible(elem_ty, ts[1], e.line, "atomic exchange value")
                return elem_ty
            if len(ts) != 3:
                self.err(e.line, f"{name} expects (ptr, value, order)")
            elif len(ts) == 3:
                self.compatible(elem_ty, ts[1], e.line, f"{name} value")
                if atomic_name == "atomic_float" and not name.endswith(("_add_explicit", "_sub_explicit")):
                    self.err(e.line, "atomic_float supports only add/sub fetch operations")
            return elem_ty
        if name == "atomic_compare_exchange_weak_explicit":
            if len(ts) != 5:
                self.err(e.line, "atomic_compare_exchange_weak_explicit expects (ptr, expected_ptr, desired, success_order, failure_order)")
                return TY_BOOL
            p, ep = ts[0], ts[1]
            if not (p.is_ptr() and p.elem is not None and p.elem.kind == "atomic"):
                self.err(e.line, "CAS first argument must point to an atomic type")
                return TY_BOOL
            if p.space not in ("device", "threadgroup"):
                self.err(e.line, "Metal atomics can only operate on device or threadgroup memory")
            atomic_name = p.elem.name
            if atomic_name not in ATOMIC_ELEM:
                self.err(e.line, f"unsupported atomic element type {atomic_name}")
            elem_ty = self.resolve_atomic_elem(atomic_name)
            if not (ep.is_ptr() and ep.space == "thread" and ep.elem is not None and ep.elem.kind == "int" and
                    ep.elem.bits == elem_ty.bits and ep.elem.signed == elem_ty.signed):
                self.err(e.line, "CAS expected pointer must be a thread pointer to the matching scalar type")
            self.compatible(elem_ty, ts[2], e.line, "CAS desired value")
            for idx in (3, 4):
                if not isinstance(e.args[idx], Name) or e.args[idx].name not in MEM_ORDERS:
                    self.err(e.line, "CAS needs memory_order arguments")
                elif self.ver < 41 and e.args[idx].name != "memory_order_relaxed":
                    self.err(e.line, f"{e.args[idx].name} on atomic CAS requires MSL 4.1")
            return TY_BOOL
        self.err(e.line, f"unknown atomic built-in {name}")
        return TY_VOID

    def resolve_atomic_elem(self, atomic_name: str) -> Ty:
        n = ATOMIC_ELEM.get(atomic_name, "int")
        if n == "float":
            return TY_F32
        if n == "uint":
            return TY_U32
        return TY_I32

    def check_simd_call(self, e: Call, scopes: list[dict[str, Ty]], k: KernelDef) -> Ty:
        name = e.name
        ts = [self.check_expr(a, scopes, k) for a in e.args]
        if name == "simd_is_first":
            if ts:
                self.err(e.line, "simd_is_first takes no arguments")
            return TY_BOOL
        if name in ("simd_all", "simd_any", "simd_ballot"):
            if len(ts) != 1:
                self.err(e.line, f"{name} expects one boolean argument")
            elif not (ts[0].kind in ("bool", "int", "float", "half")):
                self.err(e.line, f"{name} needs a scalar argument, got {ts[0].name}")
            return TY_VOTE if name == "simd_ballot" else TY_BOOL
        if name in ("simd_broadcast", "simd_shuffle", "simd_shuffle_xor", "simd_shuffle_up",
                    "simd_shuffle_down", "simd_shuffle_rotate_down", "simd_shuffle_rotate_up"):
            if len(ts) != 2:
                self.err(e.line, f"{name} expects (data, lane/delta)")
                return TY_VOID
            data = ts[0]
            if not (data.kind in ("int", "float", "half") and data.bits <= 32):
                self.err(e.line, f"{name} data type {data.name} is not available in MSL SIMD-group permutes (no 64-bit or bool data)")
            if not ts[1].is_int() or ts[1].bits > 32:
                self.err(e.line, f"{name} lane/delta must be a 16/32-bit integer")
            return data
        if name in ("simd_sum", "simd_min", "simd_max", "simd_prefix_inclusive_sum",
                    "simd_prefix_exclusive_sum", "simd_product", "simd_and", "simd_or", "simd_xor"):
            if len(ts) != 1:
                self.err(e.line, f"{name} expects one data argument")
                return TY_VOID
            data = ts[0]
            if not (data.kind in ("int", "float", "half") and data.bits <= 32):
                self.err(e.line, f"{name} data type {data.name} is not available in MSL SIMD-group reductions (no 64-bit or bool data)")
            if name.endswith(("_and", "_or", "_xor")) and not data.is_int():
                self.err(e.line, f"{name} needs an integer data type")
            return data
        self.err(e.line, f"unknown SIMD-group built-in {name}")
        return TY_VOID

    # ---- statements ----

    def check_block(self, b: Block | None, scopes: list[dict[str, Ty]], k: KernelDef,
                    in_loop: bool, in_switch: bool) -> None:
        if b is None:
            return
        scopes.append({})
        for s in b.stmts:
            self.check_stmt(s, scopes, k, in_loop, in_switch)
        scopes.pop()

    def check_stmt(self, s, scopes, k: KernelDef, in_loop: bool, in_switch: bool) -> None:
        if isinstance(s, Block):
            self.check_block(s, scopes, k, in_loop, in_switch)
        elif isinstance(s, Decl):
            ty = self.resolve_type(s.type)
            if ty.kind == "void":
                self.err(s.line, f"variable {s.name} has void type")
            if s.init is not None:
                it = self.check_expr(s.init, scopes, k)
                if isinstance(s.init, NullInit):
                    if not (ty.is_struct() or ty.is_ptr() or ty.kind == "array"):
                        self.err(s.line, f"{s.name}: {{}} initializer needs a struct/pointer type")
                else:
                    self.compatible(ty, it, s.line, f"initializer for {s.name}")
            if s.name in scopes[-1]:
                self.err(s.line, f"redeclaration of {s.name}")
            scopes[-1][s.name] = ty
        elif isinstance(s, ExprStmt):
            self.check_expr(s.expr, scopes, k)
        elif isinstance(s, IfStmt):
            c = self.check_expr(s.cond, scopes, k)
            if not (c.is_scalar() or c.kind in ("ptr", "enum")):
                self.err(s.line, "if condition must be scalar")
            self.check_stmt(s.then, scopes, k, in_loop, in_switch)
            if s.other is not None:
                self.check_stmt(s.other, scopes, k, in_loop, in_switch)
        elif isinstance(s, WhileStmt):
            c = self.check_expr(s.cond, scopes, k)
            if not (c.is_scalar() or c.kind in ("ptr", "enum")):
                self.err(s.line, "while condition must be scalar")
            self.check_stmt(s.body, scopes, k, True, in_switch)
        elif isinstance(s, SwitchStmt):
            c = self.check_expr(s.cond, scopes, k)
            if not c.is_int():
                self.err(s.line, "switch condition must be an integer")
            for ce, body in s.cases:
                if ce is not None:
                    ct = self.check_expr(ce, scopes, k)
                    if not ct.is_int():
                        self.err(s.line, "case label must be an integer")
                self.check_stmt(body, scopes, k, in_loop, True)
        elif isinstance(s, BreakStmt):
            if not (in_loop or in_switch):
                self.err(s.line, "break outside loop or switch")
        elif isinstance(s, ContinueStmt):
            if not in_loop:
                self.err(s.line, "continue outside loop")
        elif isinstance(s, ReturnStmt):
            if k.stage in ("kernel", "mesh", "object"):
                if s.expr is not None:
                    self.err(s.line, f"{k.stage} return must not have a value")
            else:
                want = "__ficsh_vs_out" if k.stage == "vertex" else "__ficsh_fs_out"
                if s.expr is None:
                    self.err(s.line, f"[[{k.stage}]] return must produce {want}")
                else:
                    rt = self.check_expr(s.expr, scopes, k)
                    if not (rt.is_struct() and rt.name == want):
                        self.err(s.line, f"[[{k.stage}]] return must have type {want}, got {rt.name}")
        else:
            self.err(getattr(s, "line", 0), f"unhandled statement {type(s).__name__}")


# ---------------------------------------------------------------------------
# Bundle checks
# ---------------------------------------------------------------------------

def _cstr(data: bytes, base: int, off: int, limit: int) -> str:
    if off < 0 or off >= limit:
        raise ValueError(f"string offset {off} outside string table")
    end = data.find(b"\x00", base + off, base + limit)
    if end < 0:
        raise ValueError("unterminated bundle string")
    return data[base + off:end].decode("utf-8", errors="replace")


def _cstr_bounded(data: bytes, off: int, slen: int, limit: int) -> str:
    if off < 0 or slen < 0 or off + slen > limit:
        raise ValueError(f"string range {off}+{slen} outside string table")
    return data[off:off + slen].decode("utf-8", errors="replace")


def verify_bundle_bytes(raw: bytes, expected_module: Module | None = None) -> list[str]:
    errs: list[str] = []
    pos = raw.find(b"FICSHGPU")
    if pos < 0:
        return ["no FICSHGPU bundle found"]
    if pos + 32 > len(raw):
        return ["truncated FICSHGPU header"]
    magic, ver, kcnt, bcnt, mcnt, total = struct.unpack_from("<8sIIIIQ", raw, pos)
    if magic != b"FICSHGPU":
        return ["bad bundle magic"]
    if ver != 2:
        errs.append(f"unsupported bundle version {ver}")
    if total < 32 or pos + total > len(raw):
        errs.append(f"bundle length {total} exceeds input")
    end = min(len(raw), pos + total)
    meta_off = pos + 32 + kcnt * 24
    blob_off = meta_off + mcnt * 88
    str_base = blob_off + bcnt * 16
    if str_base > end:
        return errs + ["bundle tables exceed bundle length"]
    # Kernel table
    ktbl = []
    for ki in range(kcnt):
        o = pos + 32 + ki * 24
        ab, wx, wy, wz, noff, nlen = struct.unpack_from("<IIIIII", raw, o)
        try:
            nm = _cstr_bounded(raw, pos + noff, nlen, pos + total)
        except Exception as ex:
            errs.append(f"kernel table entry {ki}: {ex}")
            nm = "?"
        ktbl.append((ab, wx, wy, wz, nm))
    # Blob table
    blobs = []
    for bi in range(bcnt):
        o = blob_off + bi * 16
        boff, blen = struct.unpack_from("<QQ", raw, o)
        if boff + blen > total or pos + boff + blen > len(raw):
            errs.append(f"blob {bi} range {boff}+{blen} outside bundle")
            blobs.append(b"")
        else:
            blobs.append(raw[pos + boff:pos + boff + blen])
    metal_blob_seen: set[int] = set()
    metal_meta_by_kid: dict[int, list[tuple]] = {}
    for mi in range(mcnt):
        o = meta_off + mi * 88
        f = struct.unpack_from("<IIIIIIIIIIIIIIQ", raw, o)
        (kid, be, sub, bi, arg_size, flags, trap_off, imp_off, wx, wy, wz,
         symoff, symlen, req_sg, cap_lo) = f
        tail = struct.unpack_from("<IIIIQ", raw, o + 64)
        lds, max_wg, regs, stage, cap_hi = tail
        if kid >= kcnt:
            errs.append(f"meta {mi}: kernel id {kid} out of range")
        if be == 6:  # Metal
            metal_meta_by_kid.setdefault(kid, []).append((sub, bi, arg_size, flags, trap_off, imp_off, wx, wy, wz, lds, max_wg, req_sg, tail))
            if sub not in (32, 41):
                errs.append(f"meta {mi}: unsupported Metal/MSL version {sub}")
            if bi >= bcnt:
                errs.append(f"meta {mi}: blob index {bi} out of range")
                continue
            metal_blob_seen.add(bi)
            if flags != 0:
                errs.append(f"meta {mi}: Metal flags must be zero, got {flags}")
            if imp_off != 0xFFFFFFFF:
                errs.append(f"meta {mi}: Metal implicit_off must be -1")
            if trap_off not in (0xFFFFFFFF, 0):
                errs.append(f"meta {mi}: Metal trap_off must be -1 or 0 (buffer 1), got {trap_off}")
            try:
                sym = _cstr_bounded(raw, pos + symoff, symlen, pos + total)
            except Exception as ex:
                errs.append(f"meta {mi}: bad symbol string: {ex}")
                sym = "?"
            blob = blobs[bi]
            if not blob:
                errs.append(f"meta {mi}: empty/missing MSL blob")
                continue
            if blob.endswith(b"\x00"):
                blob = blob[:-1]
            if len(blob) == 0 or len(blob) > 4_000_000:
                errs.append(f"meta {mi}: unreasonable MSL blob size {len(blob)}")
                continue
            try:
                text = blob.decode("utf-8")
                mod = parse_msl(text)
            except Exception as ex:
                errs.append(f"meta {mi} ({sym}): MSL does not parse: {ex}")
                continue
            if mod.meta.ver != sub:
                errs.append(f"meta {mi}: bundle version {sub} != module target {mod.meta.ver}")
            kmeta = {km.name: km for km in mod.meta.kernels}
            if sym not in kmeta:
                errs.append(f"meta {mi}: symbol {sym} has no matching @metal-kernel/@metal-vertex/@metal-fragment metadata in blob")
                continue
            km = kmeta[sym]
            if km.kid != kid:
                errs.append(f"meta {mi}: metadata kid {km.kid} != bundle kid {kid}")
            if km.stage != stage:
                errs.append(f"meta {mi} ({sym}): bundle stage {stage} != module metadata stage {km.stage}")
            if km.arg_bytes != arg_size:
                errs.append(f"meta {mi} ({sym}): arg_bytes {arg_size} != module metadata {km.arg_bytes}")
            if (km.wg[0], km.wg[1], km.wg[2]) != (wx, wy, wz):
                errs.append(f"meta {mi} ({sym}): wg mismatch {km.wg} vs {(wx, wy, wz)}")
            if km.lds != lds:
                errs.append(f"meta {mi} ({sym}): lds mismatch {km.lds} vs {lds}")
            if km.max_wg != max_wg:
                errs.append(f"meta {mi} ({sym}): max_wg mismatch {km.max_wg} vs {max_wg}")
            if km.req_sg != req_sg:
                errs.append(f"meta {mi} ({sym}): req_sg mismatch {km.req_sg} vs {req_sg}")
            if km.trap != (0 if trap_off == 0xFFFFFFFF else 1):
                errs.append(f"meta {mi} ({sym}): trap metadata mismatch (trap_off={trap_off:#x}, module trap={km.trap})")
            if cap_lo != 0 or cap_hi != 0:
                errs.append(f"meta {mi} ({sym}): native Metal caps in bundle must be zero")
            if kid < len(ktbl):
                ab, kx, ky, kz, knm = ktbl[kid]
                if (ab, kx, ky, kz) != (arg_size, wx, wy, wz):
                    errs.append(f"meta {mi} ({sym}): kernel table mismatch")
            if expected_module is not None and sym not in {k.name for k in expected_module.kernels}:
                errs.append(f"meta {mi}: symbol {sym} not in verified module")
            # Validate emitted module statically too.
            issues = Verifier(mod).check()
            for iss in issues[:5]:
                errs.append(f"meta {mi} ({sym}) blob verify: {iss}")
        elif be == 5:
            # Skip record: backend field at +16 names the skipped backend.
            be_skipped = struct.unpack_from("<I", raw, o + 16)[0]
            if be_skipped == 6:
                if sub not in (32, 41):
                    errs.append(f"skip meta {mi}: unsupported Metal version {sub}")
                if lds != 0 or max_wg != 0:
                    errs.append(f"skip meta {mi}: Metal skip tail must be zero")
        elif be not in (1, 2, 3, 4):
            errs.append(f"meta {mi}: unknown backend {be}")
    # All Metal blobs should be referenced if they contain code.
    for bi in range(bcnt):
        if bi not in metal_blob_seen and blobs[bi].startswith(b"// FicshScript Metal Shading Language module"):
            errs.append(f"Metal blob {bi} is not referenced by a Metal meta entry")
    # Duplicate (kid, ver) pairs for Metal.
    for kid, entries in metal_meta_by_kid.items():
        vers = [e[0] for e in entries]
        if len(vers) != len(set(vers)):
            errs.append(f"kernel id {kid}: duplicate Metal metas for versions {vers}")
    return errs


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify FicshScript emitted Metal MSL offline")
    ap.add_argument("file", help="emitted .metal module")
    ap.add_argument("--bundle", metavar="PATH", help="verify FICSHGPU bundle or host binary too")
    ap.add_argument("--target", choices=("metal:3.2", "metal:4.1"), help="override target language version")
    ns = ap.parse_args(argv)
    try:
        text = Path(ns.file).read_text(encoding="utf-8")
    except OSError as ex:
        print(f"verify_metal_msl: {ex}", file=sys.stderr)
        return 1
    try:
        mod = parse_msl(text)
    except SyntaxError as ex:
        print(f"FAIL {ns.file}: parse error: {ex}", file=sys.stderr)
        return 1
    target_ver = None
    if ns.target:
        target_ver = 32 if ns.target == "metal:3.2" else 41
    issues = Verifier(mod, target_ver).check()
    bundle_errs: list[str] = []
    if ns.bundle:
        try:
            raw = Path(ns.bundle).read_bytes()
        except OSError as ex:
            print(f"verify_metal_msl: {ex}", file=sys.stderr)
            return 1
        bundle_errs = verify_bundle_bytes(raw, mod)
    all_errs = [str(i) for i in issues] + bundle_errs
    if all_errs:
        for e in all_errs:
            print(f"FAIL {ns.file}: {e}", file=sys.stderr)
        return 1
    ks = ",".join(k.name for k in mod.kernels)
    extra = " + bundle" if ns.bundle else ""
    print(f"ok: {ns.file} ({mod.meta.target}, kernels={ks}){extra}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
