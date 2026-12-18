#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Parser and AST for the Metal Shading Language subset emitted by ficshc.

The verifier and CPU simulator both use this module.  It deliberately accepts
the regular MSL subset produced by compiler/metal/metal_driver.fsc rather than
all of C++17, and rejects constructs the emitter is not allowed to generate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# ---------------------------------------------------------------------------
# Metadata comments
# ---------------------------------------------------------------------------

@dataclass
class KernelMeta:
    name: str = ""
    kid: int = 0
    arg_bytes: int = 0
    wg: tuple[int, int, int] = (0, 0, 0)
    lds: int = 0
    max_wg: int = 0
    trap: int = 0
    req_sg: int = 0
    stage: int = 0
    line: int = 0


@dataclass
class ModuleMeta:
    ver: int = 0
    target: str = ""
    kernels: list[KernelMeta] = field(default_factory=list)


def parse_metadata(text: str) -> ModuleMeta:
    meta = ModuleMeta()
    for lineno, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s.startswith("// @"):
            continue
        body = s[4:]
        if body.startswith("metal-target"):
            for tok in body.split()[1:]:
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    if k == "ver":
                        meta.ver = int(v)
                    elif k == "name":
                        meta.target = v
        elif body.startswith(("metal-kernel", "metal-vertex", "metal-fragment", "metal-mesh", "metal-object")):
            default_stage = 0
            if body.startswith("metal-vertex"):
                default_stage = 2
            elif body.startswith("metal-fragment"):
                default_stage = 3
            elif body.startswith("metal-mesh"):
                default_stage = 4
            elif body.startswith("metal-object"):
                default_stage = 5
            km = KernelMeta(stage=default_stage, line=lineno)
            for tok in body.split()[1:]:
                if "=" not in tok:
                    continue
                k, v = tok.split("=", 1)
                if k == "name":
                    km.name = v
                elif k == "kid":
                    km.kid = int(v)
                elif k == "arg_bytes":
                    km.arg_bytes = int(v)
                elif k == "wg":
                    parts = [int(x) for x in v.split(",")]
                    if len(parts) != 3:
                        raise SyntaxError(f"line {lineno}: bad wg in kernel metadata")
                    km.wg = (parts[0], parts[1], parts[2])
                elif k == "lds":
                    km.lds = int(v)
                elif k == "max_wg":
                    km.max_wg = int(v)
                elif k == "trap":
                    km.trap = int(v)
                elif k == "req_sg":
                    km.req_sg = int(v)
                elif k == "stage":
                    km.stage = int(v)
            meta.kernels.append(km)
    return meta


# ---------------------------------------------------------------------------
# Lexer
# ---------------------------------------------------------------------------

@dataclass
class Token:
    kind: str
    text: str
    line: int
    col: int


_MULTI_OPS = sorted([
    "<<=", ">>=", "[[", "]]", "::", "==", "!=", "<=", ">=", "&&", "||",
    "<<", ">>", "++", "--", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=",
], key=len, reverse=True)
_SINGLE = set("{}()[];,.?:+-*/%&|^~!<>=")


class LexError(SyntaxError):
    pass


def tokenize(text: str) -> list[Token]:
    toks: list[Token] = []
    i = 0
    line = 1
    col = 1
    n = len(text)
    while i < n:
        c = text[i]
        if c in " \t\r":
            i += 1
            col += 1
            continue
        if c == "\n":
            i += 1
            line += 1
            col = 1
            continue
        if text.startswith("//", i):
            j = text.find("\n", i)
            if j < 0:
                break
            i = j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            if j < 0:
                raise LexError(f"line {line}: unterminated comment")
            for ch in text[i:j + 2]:
                if ch == "\n":
                    line += 1
                    col = 1
                else:
                    col += 1
            i = j + 2
            continue
        if c.isalpha() or c == "_":
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] == "_"):
                j += 1
            toks.append(Token("id", text[i:j], line, col))
            col += j - i
            i = j
            continue
        if c.isdigit():
            j = i
            if text.startswith(("0x", "0X"), j):
                j += 2
                while j < n and (text[j].isalnum() or text[j] in "_"):
                    j += 1
            else:
                while j < n and (text[j].isdigit() or text[j] == "_"):
                    j += 1
                if j < n and text[j] == "." and not text.startswith("..", j):
                    j += 1
                    while j < n and text[j].isdigit():
                        j += 1
                if j < n and text[j] in "eE":
                    j += 1
                    if j < n and text[j] in "+-":
                        j += 1
                    while j < n and text[j].isdigit():
                        j += 1
                while j < n and text[j] in "fFuUlL":
                    j += 1
            toks.append(Token("num", text[i:j], line, col))
            col += j - i
            i = j
            continue
        if c == '"':
            raise LexError(f"line {line}: string literals are not in the Metal MSL subset")
        matched = None
        for op in _MULTI_OPS:
            if text.startswith(op, i):
                matched = op
                break
        if matched is not None:
            toks.append(Token("op", matched, line, col))
            i += len(matched)
            col += len(matched)
            continue
        if c in _SINGLE:
            toks.append(Token("op", c, line, col))
            i += 1
            col += 1
            continue
        raise LexError(f"line {line}:{col}: unexpected character {c!r}")
    toks.append(Token("eof", "", line, col))
    return toks


# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------

QUALIFIERS = {"constant", "device", "threadgroup", "thread", "object_data", "const"}
BUILTIN_TYPES = {
    "void", "bool", "char", "uchar", "short", "ushort", "int", "uint",
    "long", "ulong", "float", "half", "atomic_int", "atomic_uint",
    "atomic_float", "simd_vote", "uint2", "uint3", "ushort3", "float2", "float4",
    "texture2d", "depth2d", "sampler", "mesh", "mesh_grid_properties", "size_t", "ptrdiff_t",
}
FORBIDDEN_TYPES = {"double", "longdouble", "wchar_t", "char16_t", "char32_t"}


@dataclass
class TypeSpec:
    base: str
    quals: list[str] = field(default_factory=list)
    ptr: int = 0
    ref: bool = False
    array: int | None = None
    line: int = 0
    tex_elem: str = ""
    tex_access: str = ""

    def copy(self) -> "TypeSpec":
        return TypeSpec(self.base, list(self.quals), self.ptr, self.ref, self.array, self.line, self.tex_elem, self.tex_access)

    def __str__(self) -> str:
        s = " ".join(self.quals + [self.base])
        if self.ptr:
            s += "*" * self.ptr
        if self.ref:
            s += "&"
        return s


# ---------------------------------------------------------------------------
# AST
# ---------------------------------------------------------------------------

@dataclass
class Expr:
    line: int = 0


@dataclass
class NumLit(Expr):
    text: str = ""
    value: Any = 0
    is_float: bool = False


@dataclass
class BoolLit(Expr):
    value: bool = False


@dataclass
class NullInit(Expr):
    pass


@dataclass
class Name(Expr):
    name: str = ""


@dataclass
class Unary(Expr):
    op: str = ""
    expr: Expr | None = None


@dataclass
class Postfix(Expr):
    op: str = ""
    expr: Expr | None = None


@dataclass
class Binary(Expr):
    op: str = ""
    left: Expr | None = None
    right: Expr | None = None


@dataclass
class Ternary(Expr):
    cond: Expr | None = None
    then: Expr | None = None
    other: Expr | None = None


@dataclass
class Assign(Expr):
    op: str = "="
    target: Expr | None = None
    value: Expr | None = None


@dataclass
class Cast(Expr):
    type: TypeSpec | None = None
    expr: Expr | None = None


@dataclass
class Call(Expr):
    name: str = ""
    args: list[Expr] = field(default_factory=list)
    template_type: TypeSpec | None = None


@dataclass
class Index(Expr):
    base: Expr | None = None
    index: Expr | None = None


@dataclass
class Member(Expr):
    base: Expr | None = None
    name: str = ""


@dataclass
class MethodCall(Expr):
    base: Expr | None = None
    name: str = ""
    args: list[Expr] = field(default_factory=list)


@dataclass
class Stmt:
    line: int = 0


@dataclass
class Block(Stmt):
    stmts: list[Stmt] = field(default_factory=list)


@dataclass
class Decl(Stmt):
    type: TypeSpec | None = None
    name: str = ""
    init: Expr | None = None


@dataclass
class ExprStmt(Stmt):
    expr: Expr | None = None


@dataclass
class IfStmt(Stmt):
    cond: Expr | None = None
    then: Stmt | None = None
    other: Stmt | None = None


@dataclass
class WhileStmt(Stmt):
    cond: Expr | None = None
    body: Stmt | None = None


@dataclass
class SwitchStmt(Stmt):
    cond: Expr | None = None
    cases: list[tuple[Expr | None, Stmt]] = field(default_factory=list)


@dataclass
class BreakStmt(Stmt):
    pass


@dataclass
class ContinueStmt(Stmt):
    pass


@dataclass
class ReturnStmt(Stmt):
    expr: Expr | None = None


@dataclass
class Param:
    type: TypeSpec
    name: str
    attrs: list[str] = field(default_factory=list)
    line: int = 0


@dataclass
class StructDef:
    name: str
    fields: list[tuple[TypeSpec, str]] = field(default_factory=list)
    field_attrs: dict[str, list[str]] = field(default_factory=dict)
    line: int = 0


@dataclass
class KernelDef:
    name: str
    params: list[Param] = field(default_factory=list)
    body: Block | None = None
    attrs: list[str] = field(default_factory=list)
    ret_type: TypeSpec | None = None
    stage: str = "kernel"
    line: int = 0


@dataclass
class Module:
    structs: dict[str, StructDef] = field(default_factory=dict)
    kernels: list[KernelDef] = field(default_factory=list)
    meta: ModuleMeta = field(default_factory=ModuleMeta)


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

class ParseError(SyntaxError):
    pass


class Parser:
    def __init__(self, text: str):
        self.text = text
        self.toks = tokenize(text)
        self.pos = 0
        self.type_names: set[str] = set(BUILTIN_TYPES)
        self.struct_names: set[str] = set()

    def peek(self, off: int = 0) -> Token:
        j = self.pos + off
        if j >= len(self.toks):
            return self.toks[-1]
        return self.toks[j]

    def at(self, text: str, off: int = 0) -> bool:
        t = self.peek(off)
        return t.text == text

    def take(self) -> Token:
        t = self.toks[self.pos]
        self.pos += 1
        return t

    def expect(self, text: str) -> Token:
        t = self.peek()
        if t.text != text:
            raise ParseError(f"line {t.line}:{t.col}: expected {text!r}, got {t.text!r}")
        self.pos += 1
        return t

    def expect_id(self, what: str = "identifier") -> Token:
        t = self.peek()
        if t.kind != "id":
            raise ParseError(f"line {t.line}:{t.col}: expected {what}, got {t.text!r}")
        self.pos += 1
        return t

    def at_type_start(self) -> bool:
        t = self.peek()
        if t.kind != "id":
            return False
        if t.text in QUALIFIERS:
            return True
        return t.text in self.type_names

    def parse_type(self) -> TypeSpec:
        start = self.peek()
        quals: list[str] = []
        while self.peek().kind == "id" and self.peek().text in QUALIFIERS:
            quals.append(self.take().text)
        t = self.peek()
        base = ""
        if t.kind == "id" and t.text == "struct":
            self.take()
            base = self.expect_id("struct name").text
        elif t.kind == "id" and (t.text in self.type_names or t.text in FORBIDDEN_TYPES):
            base = self.take().text
        else:
            raise ParseError(f"line {t.line}:{t.col}: expected a type name, got {t.text!r}")
        if base in FORBIDDEN_TYPES or base in ("long long",):
            raise ParseError(f"line {t.line}:{t.col}: {base} is not available in Metal Shading Language")
        tex_elem = ""
        tex_access = ""
        if base in ("texture2d", "depth2d") and self.at("<"):
            self.take()
            tex_elem = self.expect_id("texture element type").text
            if self.at(","):
                self.take()
                acc = self.expect_id("access qualifier").text
                if self.at("::"):
                    self.take()
                    acc += "::" + self.expect_id("access mode").text
                tex_access = acc
            self.expect(">")
        elif base == "mesh" and self.at("<"):
            self.take()
            depth = 1
            parts: list[str] = []
            while depth > 0:
                tk = self.take()
                if tk.text == "<":
                    depth += 1
                elif tk.text == ">":
                    depth -= 1
                    if depth == 0:
                        break
                elif tk.kind == "eof":
                    raise ParseError(f"line {t.line}: unterminated mesh<...>")
                parts.append(tk.text)
            tex_elem = ",".join(parts)
        ptr = 0
        while self.at("*"):
            self.take()
            ptr += 1
        ref = False
        if self.at("&"):
            self.take()
            ref = True
        return TypeSpec(base=base, quals=quals, ptr=ptr, ref=ref, line=start.line, tex_elem=tex_elem, tex_access=tex_access)

    def parse_attrs(self) -> list[str]:
        attrs: list[str] = []
        while self.at("[["):
            self.take()
            parts: list[str] = []
            while not self.at("]]"):
                if self.at("("):
                    depth = 0
                    while True:
                        t = self.take()
                        parts.append(t.text)
                        if t.text == "(":
                            depth += 1
                        elif t.text == ")":
                            depth -= 1
                            if depth == 0:
                                break
                else:
                    t = self.take()
                    if t.kind == "eof":
                        raise ParseError(f"line {t.line}: unterminated attribute")
                    parts.append(t.text)
            self.expect("]]")
            attrs.append(" ".join(parts))
        return attrs

    def parse_module(self) -> Module:
        mod = Module(meta=parse_metadata(self.text))
        while self.peek().kind != "eof":
            attrs = self.parse_attrs()
            if self.at("struct"):
                self.take()
                name = self.expect_id("struct name").text
                self.expect("{")
                fields: list[tuple[TypeSpec, str]] = []
                field_attrs: dict[str, list[str]] = {}
                while not self.at("}"):
                    ty = self.parse_type()
                    fname = self.expect_id("field name").text
                    if self.at("["):
                        self.take()
                        cnt = self.parse_number()
                        self.expect("]")
                        ty.array = cnt
                    fattrs = self.parse_attrs()
                    self.expect(";")
                    fields.append((ty, fname))
                    if fattrs:
                        field_attrs[fname] = fattrs
                self.expect("}")
                self.expect(";")
                mod.structs[name] = StructDef(name=name, fields=fields, field_attrs=field_attrs, line=self.peek().line)
                self.type_names.add(name)
                self.struct_names.add(name)
                continue
            ty = self.parse_type()
            stage = "kernel"
            if "vertex" in attrs:
                stage = "vertex"
            elif "fragment" in attrs:
                stage = "fragment"
            elif "mesh" in attrs:
                stage = "mesh"
            elif "object" in attrs:
                stage = "object"
            if stage in ("kernel", "mesh", "object"):
                if ty.base != "void" or ty.ptr != 0:
                    raise ParseError(f"line {ty.line}: only void {stage} entry points are in the MSL subset")
            elif ty.ptr != 0 or ty.ref or ty.base == "void":
                raise ParseError(f"line {ty.line}: {stage} entry point must return its stage output struct")
            name = self.expect_id("kernel name").text
            self.expect("(")
            params: list[Param] = []
            while not self.at(")"):
                pty = self.parse_type()
                pname = self.expect_id("parameter name").text
                pattrs = self.parse_attrs()
                params.append(Param(type=pty, name=pname, attrs=pattrs, line=pty.line))
                if self.at(","):
                    self.take()
                else:
                    break
            self.expect(")")
            body = self.parse_block()
            mod.kernels.append(KernelDef(name=name, params=params, body=body, attrs=attrs, ret_type=ty, stage=stage, line=ty.line))
        return mod

    def parse_number(self) -> int:
        t = self.peek()
        if t.kind != "num":
            raise ParseError(f"line {t.line}:{t.col}: expected number, got {t.text!r}")
        self.take()
        s = t.text.rstrip("uUlL")
        return int(s, 0)

    def parse_block(self) -> Block:
        t = self.expect("{")
        stmts: list[Stmt] = []
        while not self.at("}"):
            if self.peek().kind == "eof":
                raise ParseError(f"line {t.line}: unterminated block")
            stmts.append(self.parse_stmt())
        self.expect("}")
        return Block(line=t.line, stmts=stmts)

    def parse_stmt(self) -> Stmt:
        t = self.peek()
        if self.at("{"):
            return self.parse_block()
        if self.at("if"):
            self.take()
            self.expect("(")
            cond = self.parse_expr()
            self.expect(")")
            then = self.parse_stmt()
            other = None
            if self.at("else"):
                self.take()
                other = self.parse_stmt()
            return IfStmt(line=t.line, cond=cond, then=then, other=other)
        if self.at("while"):
            self.take()
            self.expect("(")
            cond = self.parse_expr()
            self.expect(")")
            body = self.parse_stmt()
            return WhileStmt(line=t.line, cond=cond, body=body)
        if self.at("switch"):
            self.take()
            self.expect("(")
            cond = self.parse_expr()
            self.expect(")")
            self.expect("{")
            cases: list[tuple[Expr | None, Stmt]] = []
            while not self.at("}"):
                if self.at("case"):
                    self.take()
                    cexpr = self.parse_expr()
                    self.expect(":")
                    body = self.parse_switch_body()
                    cases.append((cexpr, body))
                elif self.at("default"):
                    self.take()
                    self.expect(":")
                    body = self.parse_switch_body()
                    cases.append((None, body))
                else:
                    raise ParseError(f"line {self.peek().line}: expected case or default")
            self.expect("}")
            return SwitchStmt(line=t.line, cond=cond, cases=cases)
        if self.at("break"):
            self.take()
            self.expect(";")
            return BreakStmt(line=t.line)
        if self.at("continue"):
            self.take()
            self.expect(";")
            return ContinueStmt(line=t.line)
        if self.at("return"):
            self.take()
            e = None
            if not self.at(";"):
                e = self.parse_expr()
            self.expect(";")
            return ReturnStmt(line=t.line, expr=e)
        if self.at_type_start():
            save = self.pos
            try:
                ty = self.parse_type()
                name_tok = self.peek()
                if name_tok.kind != "id":
                    raise ParseError("not a declaration")
                self.take()
                if self.at("["):
                    self.take()
                    cnt = self.parse_number()
                    self.expect("]")
                    ty.array = cnt
                init = None
                if self.at("="):
                    self.take()
                    init = self.parse_expr()
                self.expect(";")
                return Decl(line=t.line, type=ty, name=name_tok.text, init=init)
            except ParseError:
                self.pos = save
        e = self.parse_expr()
        self.expect(";")
        return ExprStmt(line=t.line, expr=e)

    def parse_switch_body(self) -> Stmt:
        t = self.peek()
        if self.at("{"):
            return self.parse_block()
        stmts: list[Stmt] = []
        while not (self.at("case") or self.at("default") or self.at("}") or self.at("eof")):
            stmts.append(self.parse_stmt())
        if len(stmts) == 1:
            return stmts[0]
        return Block(line=t.line, stmts=stmts)

    def _can_start_expr(self, t: Token) -> bool:
        if t.kind in ("id", "num"):
            return t.text not in ("else", "case", "default")
        return t.text in ("(", "{", "!", "~", "-", "+", "*", "&", "++", "--")

    def parse_expr(self, min_prec: int = 0) -> Expr:
        lhs = self.parse_unary()
        # Assignment (right associative)
        if min_prec <= 1 and self.peek().text in ("=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="):
            op = self.take()
            rhs = self.parse_expr(1)
            return Assign(line=op.line, op=op.text, target=lhs, value=rhs)
        # Ternary
        if min_prec <= 2 and self.at("?"):
            q = self.take()
            a = self.parse_expr()
            self.expect(":")
            b = self.parse_expr(2)
            lhs = Ternary(line=q.line, cond=lhs, then=a, other=b)
        precs = {
            "||": 3, "&&": 4, "|": 5, "^": 6, "&": 7,
            "==": 8, "!=": 8,
            "<": 9, "<=": 9, ">": 9, ">=": 9,
            "<<": 10, ">>": 10,
            "+": 11, "-": 11,
            "*": 12, "/": 12, "%": 12,
        }
        while True:
            op = self.peek()
            p = precs.get(op.text)
            if p is None or p < min_prec:
                break
            self.take()
            rhs = self.parse_expr(p + 1)
            lhs = Binary(line=op.line, op=op.text, left=lhs, right=rhs)
        return lhs

    def parse_unary(self) -> Expr:
        t = self.peek()
        if t.text in ("!", "~", "-", "+", "*", "&", "++", "--"):
            self.take()
            return Unary(line=t.line, op=t.text, expr=self.parse_unary())
        # C-style cast: ( type ) unary
        if self.at("(") and self._looks_like_cast():
            self.take()
            ty = self.parse_type()
            self.expect(")")
            e = self.parse_unary()
            return Cast(line=t.line, type=ty, expr=e)
        return self.parse_postfix()

    def _looks_like_cast(self) -> bool:
        save = self.pos
        try:
            self.expect("(")
            if not self.at_type_start():
                return False
            self.parse_type()
            self.expect(")")
            nxt = self.peek()
            return self._can_start_expr(nxt)
        except ParseError:
            return False
        finally:
            self.pos = save

    def parse_postfix(self) -> Expr:
        e = self.parse_primary()
        while True:
            t = self.peek()
            if t.text == "(":
                self.take()
                args: list[Expr] = []
                while not self.at(")"):
                    args.append(self.parse_expr())
                    if self.at(","):
                        self.take()
                    else:
                        break
                self.expect(")")
                if isinstance(e, Member):
                    e = MethodCall(line=t.line, base=e.base, name=e.name, args=args)
                elif isinstance(e, Name):
                    e = Call(line=t.line, name=e.name, args=args)
                else:
                    raise ParseError(f"line {t.line}: only named builtin calls are in the MSL subset")
            elif t.text == "[":
                self.take()
                idx = self.parse_expr()
                self.expect("]")
                e = Index(line=t.line, base=e, index=idx)
            elif t.text == ".":
                self.take()
                m = self.expect_id("member name")
                e = Member(line=t.line, base=e, name=m.text)
            elif t.text in ("++", "--"):
                self.take()
                e = Postfix(line=t.line, op=t.text, expr=e)
            else:
                break
        return e

    def parse_primary(self) -> Expr:
        t = self.peek()
        if t.kind == "num":
            self.take()
            return self.make_num(t)
        if t.text == "true" or t.text == "false":
            self.take()
            return BoolLit(line=t.line, value=(t.text == "true"))
        if t.text == "{":
            self.take()
            self.expect("}")
            return NullInit(line=t.line)
        if t.kind == "id":
            self.take()
            name = t.text
            while self.at("::"):
                self.take()
                name += "::" + self.expect_id("scoped name").text
            if name == "as_type" and self.at("<"):
                self.take()
                ty = self.parse_type()
                self.expect(">")
                self.expect("(")
                arg = self.parse_expr()
                self.expect(")")
                return Call(line=t.line, name="as_type", args=[arg], template_type=ty)
            return Name(line=t.line, name=name)
        if t.text == "(":
            self.take()
            e = self.parse_expr()
            self.expect(")")
            return e
        raise ParseError(f"line {t.line}:{t.col}: expected expression, got {t.text!r}")

    def make_num(self, t: Token) -> Expr:
        s = t.text
        if s.lower().startswith("0x"):
            body = s.rstrip("uUlL")
            return NumLit(line=t.line, text=s, value=int(body, 16), is_float=False)
        is_float = "." in s or s.endswith(("f", "F")) or ("e" in s.lower())
        if is_float:
            body = s.rstrip("fF")
            return NumLit(line=t.line, text=s, value=float(body), is_float=True)
        body = s.rstrip("uUlL")
        return NumLit(line=t.line, text=s, value=int(body, 10), is_float=False)


def parse_msl(text: str) -> Module:
    return Parser(text).parse_module()


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Parse emitted Metal MSL subset")
    ap.add_argument("file")
    ns = ap.parse_args()
    with open(ns.file, "r", encoding="utf-8") as f:
        mod = parse_msl(f.read())
    print(f"structs={len(mod.structs)} kernels={[k.name for k in mod.kernels]}")
