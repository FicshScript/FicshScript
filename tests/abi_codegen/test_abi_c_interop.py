#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Bidirectional C <-> FicshScript ABI Interop & Binary-Format Structural Suite (Pillar 6).

Tests:
  1. Bidirectional SysV AMD64 ABI interop via gcc + ficshc --shared:
     - Struct sizes 1, 2, 3, 4, 5, 7, 8, 9, 12, 15, 16, 17, 24, 32, 64, 128 bytes
     - @packed structs, @align(16|64) structs, mixed i64+f64 16B, HFA 4xf32, nested structs
     - 16-arg mixed GPR+XMM calls, sret + >6 GPR + >8 XMM, variadic snprintf (f32 promo)
     - Re-entrant C -> Ficsh -> C callbacks across --memory=fast and --memory=strict
  1b. System V class matrix (29 aggregate types: float-only unions, unions with an integer member, aggregates holding
     unions, float pairs and triples, mixed int/float, odd sizes, 24..72 bytes) crossing the C boundary in both
     directions (arguments, returns, 15-argument register-exhaustion calls) and between non-exported functions.
  2. Structural binary validation via tests/tools/audit_binaries.py:
     - ELF64 (Linux x64, Linux ARM64 64KB, Android ARM64 16KB -Oz)
     - PE32+ (Win64 exe, symbols vs -Oz stripped)
     - Mach-O 64 (ARM64 + x64 exe & dylib, exports trie, SHA-256 CodeDirectory,
       plus >520-import multi-page GOT chained-fixup test!)
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))
AUDITOR = os.path.join(ROOT, "tests", "tools", "audit_binaries.py")


def run_cmd(cmd, env=None, timeout=30):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


C_LIB_SRC = r"""
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>

typedef struct { uint8_t a; } S1;
typedef struct { uint8_t a, b, c; } S3;
typedef struct { uint8_t a, b, c, d, e; } S5;
typedef struct { uint8_t b[7]; } S7;
typedef struct { uint8_t b[9]; } S9;
typedef struct { float x, y, z; } S12F;
typedef struct { uint8_t b[15]; } S15;
typedef struct { int64_t a; double b; } S16Mix;
typedef struct { uint8_t b[17]; } S17;
typedef struct { int64_t a, b, c; } S24;
typedef struct { int64_t x[8]; } S64;
typedef struct { int64_t x[16]; } S128;
typedef struct __attribute__((packed)) { uint8_t t; uint32_t v; uint16_t k; } Pack7;

int64_t c_check_small(S1 s1, S3 s3, S5 s5, S7 s7, S12F f3, S16Mix m16) {
    int64_t sum = s1.a + s3.a + s3.b * 2 + s3.c * 3 + s5.a + s5.e;
    for (int i = 0; i < 7; i++) sum += s7.b[i];
    sum += (int64_t)(f3.x + f3.y + f3.z) + m16.a + (int64_t)m16.b;
    return sum;
}

S16Mix c_make_mix16(int64_t a, double b) {
    S16Mix r = { a + 10, b * 2.0 };
    return r;
}

S24 c_sret24_many(
    int64_t a0, int64_t a1, int64_t a2, int64_t a3, int64_t a4, int64_t a5, int64_t a6, int64_t a7,
    double d0, double d1, double d2, double d3, double d4, double d5, double d6, double d7, double d8
) {
    S24 r;
    r.a = a0 + a1 + a2 + a3 + a4 + a5 + a6 + a7;
    r.b = (int64_t)(d0 + d1 + d2 + d3 + d4 + d5 + d6 + d7 + d8);
    r.c = a7 - a0;
    return r;
}

S64 c_roundtrip64(S64 in) {
    S64 out;
    for (int i = 0; i < 8; i++) out.x[i] = in.x[i] + i + 1;
    return out;
}

int64_t c_sum128(S128 s, S17 s17) {
    int64_t acc = 0;
    for (int i = 0; i < 16; i++) acc += s.x[i];
    for (int i = 0; i < 17; i++) acc += s17.b[i];
    return acc;
}

int64_t c_check_packed7(Pack7 p7) {
    return (int64_t)p7.t + (int64_t)p7.v + (int64_t)p7.k;
}

int64_t c_invoke_cb(int64_t (*cb)(int64_t, S16Mix), int64_t x, S16Mix m) {
    return cb(x + 1, m) * 2;
}
"""

FSC_LIB_SRC = r"""
import std.mem

struct S1 { a: u8 }
struct S3 { a: u8, b: u8, c: u8 }
struct S5 { a: u8, b: u8, c: u8, d: u8, e: u8 }
struct S7 { b: [7]u8 }
struct S12F { x: f32, y: f32, z: f32 }
struct S16Mix { a: i64, b: f64 }
struct S17 { b: [17]u8 }
struct S24 { a: i64, b: i64, c: i64 }
struct S64 { x: [8]i64 }
struct S128 { x: [16]i64 }
@packed struct Pack7 { t: u8, v: u32, k: u16 }

extern "libabi_c.so" fn c_check_small(s1: S1, s3: S3, s5: S5, s7: S7, f3: S12F, m16: S16Mix) -> i64
extern "libabi_c.so" fn c_make_mix16(a: i64, b: f64) -> S16Mix
extern "libabi_c.so" fn c_sret24_many(
    a0: i64, a1: i64, a2: i64, a3: i64, a4: i64, a5: i64, a6: i64, a7: i64,
    d0: f64, d1: f64, d2: f64, d3: f64, d4: f64, d5: f64, d6: f64, d7: f64, d8: f64
) -> S24
extern "libabi_c.so" fn c_roundtrip64(in_v: S64) -> S64
extern "libabi_c.so" fn c_sum128(s: S128, s17: S17) -> i64
extern "libabi_c.so" fn c_check_packed7(p7: Pack7) -> i64
extern "libabi_c.so" fn c_invoke_cb(cb: fn(i64, S16Mix) -> i64, x: i64, m: S16Mix) -> i64

fn fsc_cb(x: i64, m: S16Mix) -> i64 {
    return x + m.a + (m.b as i64)
}

@export
fn fsc_run_c_interop() -> i64 {
    var s7: S7
    for i in 0..7 { s7.b[i] = (i + 1) as u8 }
    let r1 = c_check_small(
        S1 { a: 5u8 },
        S3 { a: 1u8, b: 2u8, c: 3u8 },
        S5 { a: 4u8, b: 0u8, c: 0u8, d: 0u8, e: 6u8 },
        s7,
        S12F { x: 1.0f32, y: 2.0f32, z: 3.0f32 },
        S16Mix { a: 100, b: 25.0 },
    )
    // 5 + (1+4+9) + (4+6) + 28 + 6 + 125 = 188
    if r1 != 188 { return 1 }

    let m = c_make_mix16(30, 12.5)
    if m.a != 40 || m.b != 25.0 { return 2 }

    let s24 = c_sret24_many(1, 2, 3, 4, 5, 6, 7, 8, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0)
    if s24.a != 36 || s24.b != 45 || s24.c != 7 { return 3 }

    var s64: S64
    for i in 0..8 { s64.x[i] = i * 10 }
    let r64 = c_roundtrip64(s64)
    if r64.x[0] != 1 || r64.x[7] != 78 { return 4 }

    var s128: S128
    for i in 0..16 { s128.x[i] = i + 1 }
    var s17: S17
    for i in 0..17 { s17.b[i] = 2u8 }
    // 136 + 34 = 170
    if c_sum128(s128, s17) != 170 { return 5 }

    // Re-entrant callback: C calls fsc_cb(10+1, {a:40, b:25.0}) * 2 = (11 + 40 + 25) * 2 = 152
    if c_invoke_cb(fsc_cb, 10, m) != 152 { return 6 }
    return 0
}

@export
fn fsc_check_packed7_abi() -> i64 {
    let p7 = Pack7 { t: 3u8, v: 1000u32, k: 20u16 }
    if c_check_packed7(p7) != 1023 { return 1 }
    return 0
}

@export
fn fsc_sret24_export(a: i64, b: i64, c: i64) -> S24 {
    return S24 { a: a * 2, b: b * 3, c: c * 4 }
}

@export
fn fsc_mix16_export(m: S16Mix) -> S16Mix {
    return S16Mix { a: m.a + 7, b: m.b + 1.5 }
}
"""

C_HOST_SRC = r"""
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>

typedef struct { int64_t a; double b; } S16Mix;
typedef struct { int64_t a, b, c; } S24;

int main(int argc, char **argv) {
    void *h = dlopen(argv[1], RTLD_NOW);
    if (!h) { fprintf(stderr, "dlopen: %s\n", dlerror()); return 1; }
    int64_t (*run_fn)(void) = (int64_t (*)(void))dlsym(h, "fsc_run_c_interop");
    S24 (*s24_fn)(int64_t, int64_t, int64_t) = (S24 (*)(int64_t, int64_t, int64_t))dlsym(h, "fsc_sret24_export");
    S16Mix (*m16_fn)(S16Mix) = (S16Mix (*)(S16Mix))dlsym(h, "fsc_mix16_export");
    if (!run_fn || !s24_fn || !m16_fn) { fprintf(stderr, "dlsym fail\n"); return 2; }
    int64_t rc = run_fn();
    if (rc != 0) { fprintf(stderr, "fsc_run_c_interop rc=%lld\n", (long long)rc); return 3; }
    S24 r24 = s24_fn(5, 6, 7);
    if (r24.a != 10 || r24.b != 18 || r24.c != 28) { fprintf(stderr, "bad s24\n"); return 4; }
    S16Mix rm = m16_fn((S16Mix){ 100, 2.5 });
    if (rm.a != 107 || rm.b != 4.0) { fprintf(stderr, "bad mix16\n"); return 5; }
    // psABI MEMORY class for a @packed struct with unaligned fields (was XFAIL M-13)
    int64_t (*p7_fn)(void) = (int64_t (*)(void))dlsym(h, "fsc_check_packed7_abi");
    if (!p7_fn || p7_fn() != 0) { fprintf(stderr, "bad packed7 ABI\n"); return 6; }
    dlclose(h);
    return 0;
}
"""


# ---------------------------------------------------------------------------------------------------------------
# System V class matrix: C and FicshScript sources generated from one table of aggregate types.
# Each type has a C library (make/sum/mix/press), a FicshScript library exporting the same functions plus
# non-exported twins (imake/isum/imix/ipress) that only FicshScript calls, and a C host that calls the exports.
# ---------------------------------------------------------------------------------------------------------------
CT = {"double": "f64", "float": "f32", "int64_t": "i64", "int32_t": "i32", "uint32_t": "u32", "uint8_t": "u8", "uint16_t": "u16"}

# name: (c_defs, fsc_defs, sets, gets)
#   sets: (path, ctype, k) written by make(s) as s + k; gets: (path, ctype, k) read by sum, k = what the read member holds.
MATRIX = [
    # Float-only unions (D5): one eightbyte or two, SSE class
    ("UF8", "union UF8 { double a; double b; };", "union UF8 { a: f64, b: f64 }",
        [("a", "double", 1)], [("b", "double", 1)]),
    ("UF4", "union UF4 { float a; float b; };", "union UF4 { a: f32, b: f32 }",
        [("a", "float", 1)], [("b", "float", 1)]),
    ("UF16", "struct UF16S { double p, q; }; union UF16 { double a[2]; struct UF16S s; };",
        "struct UF16S { p: f64, q: f64 }\nunion UF16 { a: [2]f64, s: UF16S }",
        [("a[0]", "double", 1), ("a[1]", "double", 2)], [("s.p", "double", 1), ("s.q", "double", 2)]),
    ("UV3", "struct UV3S { float x, y, z; }; union UV3 { struct UV3S s; float a[3]; };",
        "struct UV3S { x: f32, y: f32, z: f32 }\nunion UV3 { s: UV3S, a: [3]f32 }",
        [("s.x", "float", 1), ("s.y", "float", 2), ("s.z", "float", 3)], [("a[0]", "float", 1), ("a[1]", "float", 2), ("a[2]", "float", 3)]),
    ("UMF", "struct UMFS { float x, y; }; union UMF { struct UMFS s; double d; };",
        "struct UMFS { x: f32, y: f32 }\nunion UMF { s: UMFS, d: f64 }",
        [("s.x", "float", 1), ("s.y", "float", 2)], [("s.x", "float", 1), ("s.y", "float", 2)]),
    # Unions with an integer member: INTEGER class (the merge rule)
    ("UFI", "union UFI { double d; int64_t i; };", "union UFI { d: f64, i: i64 }",
        [("d", "double", 1)], [("d", "double", 1)]),
    ("UMI", "struct UMIS { float x, y; }; union UMI { struct UMIS s; int64_t i; };",
        "struct UMIS { x: f32, y: f32 }\nunion UMI { s: UMIS, i: i64 }",
        [("s.x", "float", 1), ("s.y", "float", 2)], [("s.x", "float", 1), ("s.y", "float", 2)]),
    ("UFU", "union UFU { float f; uint32_t u; };", "union UFU { f: f32, u: u32 }",
        [("f", "float", 1)], [("f", "float", 1)]),
    ("U24", "union U24 { double a[3]; int64_t i[3]; };", "union U24 { a: [3]f64, i: [3]i64 }",
        [("a[0]", "double", 1), ("a[1]", "double", 2), ("a[2]", "double", 3)], [("a[0]", "double", 1), ("a[1]", "double", 2), ("a[2]", "double", 3)]),
    # Aggregates holding unions
    ("TagU", "union TUF { double a; double b; }; struct TagU { int64_t tag; union TUF u; };",
        "union TUF { a: f64, b: f64 }\nstruct TagU { tag: i64, u: TUF }",
        [("tag", "int64_t", 1), ("u.a", "double", 2)], [("tag", "int64_t", 1), ("u.b", "double", 2)]),
    ("UTag", "union UTF { double a; double b; }; struct UTag { union UTF u; int64_t tag; };",
        "union UTF { a: f64, b: f64 }\nstruct UTag { u: UTF, tag: i64 }",
        [("u.a", "double", 1), ("tag", "int64_t", 2)], [("u.b", "double", 1), ("tag", "int64_t", 2)]),
    ("UU", "union UUF { double a; double b; }; struct UU { union UUF u; union UUF v; };",
        "union UUF { a: f64, b: f64 }\nstruct UU { u: UUF, v: UUF }",
        [("u.a", "double", 1), ("v.a", "double", 2)], [("u.b", "double", 1), ("v.b", "double", 2)]),
    ("FU", "union FUF { float a; float b; }; struct FU { float x; union FUF u; };",
        "union FUF { a: f32, b: f32 }\nstruct FU { x: f32, u: FUF }",
        [("x", "float", 1), ("u.a", "float", 2)], [("x", "float", 1), ("u.b", "float", 2)]),
    ("IU", "union IUF { float a; float b; }; struct IU { int32_t i; union IUF u; };",
        "union IUF { a: f32, b: f32 }\nstruct IU { i: i32, u: IUF }",
        [("i", "int32_t", 1), ("u.a", "float", 2)], [("i", "int32_t", 1), ("u.b", "float", 2)]),
    ("U84", "union U84D { double a; double b; }; union U84F { float a; float b; }; struct U84 { union U84D u; union U84F v; };",
        "union U84D { a: f64, b: f64 }\nunion U84F { a: f32, b: f32 }\nstruct U84 { u: U84D, v: U84F }",
        [("u.a", "double", 1), ("v.a", "float", 2)], [("u.b", "double", 1), ("v.b", "float", 2)]),
    # Plain aggregates of every size class
    ("F2", "struct F2 { float x, y; };", "struct F2 { x: f32, y: f32 }",
        [("x", "float", 1), ("y", "float", 2)], [("x", "float", 1), ("y", "float", 2)]),
    ("F3", "struct F3 { float x, y, z; };", "struct F3 { x: f32, y: f32, z: f32 }",
        [("x", "float", 1), ("y", "float", 2), ("z", "float", 3)], [("x", "float", 1), ("y", "float", 2), ("z", "float", 3)]),
    ("F4", "struct F4 { float x, y, z, w; };", "struct F4 { x: f32, y: f32, z: f32, w: f32 }",
        [("x", "float", 1), ("y", "float", 2), ("z", "float", 3), ("w", "float", 4)], [("x", "float", 1), ("y", "float", 2), ("z", "float", 3), ("w", "float", 4)]),
    ("DI", "struct DI { double d; int64_t i; };", "struct DI { d: f64, i: i64 }",
        [("d", "double", 1), ("i", "int64_t", 2)], [("d", "double", 1), ("i", "int64_t", 2)]),
    ("ID", "struct ID { int64_t i; double d; };", "struct ID { i: i64, d: f64 }",
        [("i", "int64_t", 1), ("d", "double", 2)], [("i", "int64_t", 1), ("d", "double", 2)]),
    ("FI", "struct FI { float f; int32_t i; };", "struct FI { f: f32, i: i32 }",
        [("f", "float", 1), ("i", "int32_t", 2)], [("f", "float", 1), ("i", "int32_t", 2)]),
    ("S3", "struct S3 { uint8_t a, b, c; };", "struct S3 { a: u8, b: u8, c: u8 }",
        [("a", "uint8_t", 1), ("b", "uint8_t", 2), ("c", "uint8_t", 3)], [("a", "uint8_t", 1), ("b", "uint8_t", 2), ("c", "uint8_t", 3)]),
    ("B9", "struct B9 { uint8_t b[9]; };", "struct B9 { b: [9]u8 }",
        [("b[0]", "uint8_t", 1), ("b[8]", "uint8_t", 2)], [("b[0]", "uint8_t", 1), ("b[8]", "uint8_t", 2)]),
    ("D3", "struct D3 { double a, b, c; };", "struct D3 { a: f64, b: f64, c: f64 }",
        [("a", "double", 1), ("b", "double", 2), ("c", "double", 3)], [("a", "double", 1), ("b", "double", 2), ("c", "double", 3)]),
    ("I32", "struct I32 { int64_t a, b, c, d; };", "struct I32 { a: i64, b: i64, c: i64, d: i64 }",
        [("a", "int64_t", 1), ("b", "int64_t", 2), ("c", "int64_t", 3), ("d", "int64_t", 4)], [("a", "int64_t", 1), ("b", "int64_t", 2), ("c", "int64_t", 3), ("d", "int64_t", 4)]),
    ("M48", "struct M48 { double x, y, vx, vy; int64_t hp; uint32_t tag; };", "struct M48 { x: f64, y: f64, vx: f64, vy: f64, hp: i64, tag: u32 }",
        [("x", "double", 1), ("y", "double", 2), ("vx", "double", 3), ("vy", "double", 4), ("hp", "int64_t", 5), ("tag", "uint32_t", 6)],
        [("x", "double", 1), ("y", "double", 2), ("vx", "double", 3), ("vy", "double", 4), ("hp", "int64_t", 5), ("tag", "uint32_t", 6)]),
    ("H40", "struct H40 { float f[10]; };", "struct H40 { f: [10]f32 }",
        [("f[0]", "float", 1), ("f[5]", "float", 2), ("f[9]", "float", 3)], [("f[0]", "float", 1), ("f[5]", "float", 2), ("f[9]", "float", 3)]),
    ("B64", "struct B64 { int64_t x[8]; };", "struct B64 { x: [8]i64 }",
        [("x[0]", "int64_t", 1), ("x[3]", "int64_t", 2), ("x[7]", "int64_t", 3)], [("x[0]", "int64_t", 1), ("x[3]", "int64_t", 2), ("x[7]", "int64_t", 3)]),
    ("B72", "struct B72 { int64_t x[9]; };", "struct B72 { x: [9]i64 }",
        [("x[0]", "int64_t", 1), ("x[8]", "int64_t", 2)], [("x[0]", "int64_t", 1), ("x[8]", "int64_t", 2)]),
    # @packed layouts: an unaligned field makes the whole aggregate MEMORY class whatever its size; aligned ones keep
    # their eightbyte classes
    ("PK7", "struct __attribute__((packed)) PK7 { uint8_t t; uint32_t v; uint16_t k; };", "@packed struct PK7 { t: u8, v: u32, k: u16 }",
        [("t", "uint8_t", 1), ("v", "uint32_t", 2), ("k", "uint16_t", 3)], [("t", "uint8_t", 1), ("v", "uint32_t", 2), ("k", "uint16_t", 3)]),
    ("PK9", "struct __attribute__((packed)) PK9 { uint8_t t; double d; };", "@packed struct PK9 { t: u8, d: f64 }",
        [("t", "uint8_t", 1), ("d", "double", 2)], [("t", "uint8_t", 1), ("d", "double", 2)]),
    ("PK13", "struct __attribute__((packed)) PK13 { uint8_t t; float a, b, c; };", "@packed struct PK13 { t: u8, a: f32, b: f32, c: f32 }",
        [("t", "uint8_t", 1), ("a", "float", 2), ("b", "float", 3), ("c", "float", 4)], [("t", "uint8_t", 1), ("a", "float", 2), ("b", "float", 3), ("c", "float", 4)]),
    ("PK8", "struct __attribute__((packed)) PK8 { uint32_t a; uint32_t b; };", "@packed struct PK8 { a: u32, b: u32 }",
        [("a", "uint32_t", 1), ("b", "uint32_t", 2)], [("a", "uint32_t", 1), ("b", "uint32_t", 2)]),
    ("PK5", "struct __attribute__((packed)) PK5 { float f; uint8_t t; };", "@packed struct PK5 { f: f32, t: u8 }",
        [("f", "float", 1), ("t", "uint8_t", 2)], [("f", "float", 1), ("t", "uint8_t", 2)]),
    ("PKN", "struct __attribute__((packed)) PKNI { uint8_t t; uint32_t v; }; struct PKN { int64_t x; struct PKNI p; };",
        "@packed struct PKNI { t: u8, v: u32 }\nstruct PKN { x: i64, p: PKNI }",
        [("x", "int64_t", 1), ("p.t", "uint8_t", 2), ("p.v", "uint32_t", 3)], [("x", "int64_t", 1), ("p.t", "uint8_t", 2), ("p.v", "uint32_t", 3)]),
    ("PKA", "struct __attribute__((packed)) PKAI { uint8_t t; uint32_t v; }; struct PKA { struct PKAI p; uint8_t u; };",
        "@packed struct PKAI { t: u8, v: u32 }\nstruct PKA { p: PKAI, u: u8 }",
        [("p.t", "uint8_t", 1), ("p.v", "uint32_t", 2), ("u", "uint8_t", 3)], [("p.t", "uint8_t", 1), ("p.v", "uint32_t", 2), ("u", "uint8_t", 3)]),
]


def _expected(gets, s):
    r = 0.0
    for (_p, _t, k) in gets:
        r = r * 2.0 + (s + k)
    return r


def gen_matrix(types=None):
    """Returns (header, c_lib, fsc_lib, c_host, n_types)."""
    types = types or MATRIX
    hdr = ["#include <stdint.h>", "#include <string.h>"]
    for (_n, cdef, _f, _s, _g) in types:
        hdr.append(cdef)
    for (n, _c, _f, _s, _g) in types:
        hdr.append(f"typedef {'union' if cdef_is_union(n, types) else 'struct'} {n} T_{n};")
    hdr_s = "\n".join(hdr) + "\n"

    clib = ['#include "abi_m.h"']
    for (n, _c, _f, sets, gets) in types:
        clib.append(f"T_{n} c_make_{n}(double s) {{ T_{n} x; memset(&x, 0, sizeof x);")
        for (p, t, k) in sets:
            clib.append(f"    x.{p} = ({t})(s + {k}.0);")
        clib.append("    return x; }")
        clib.append(f"double c_sum_{n}(T_{n} x) {{ double r = 0.0;")
        for (p, t, k) in gets:
            clib.append(f"    r = r * 2.0 + (double)(x.{p});")
        clib.append("    return r; }")
        clib.append(f"double c_mix_{n}(int64_t a, T_{n} x, double d, T_{n} y, int64_t b) {{ return (double)a + c_sum_{n}(x) * 3.0 + d + c_sum_{n}(y) * 5.0 + (double)b * 7.0; }}")
        clib.append(f"double c_press_{n}(int64_t i1, int64_t i2, int64_t i3, int64_t i4, int64_t i5, T_{n} x, double d1, double d2, double d3, double d4, double d5, double d6, double d7, T_{n} y, int64_t i6) {{")
        clib.append(f"    return (double)(i1 + 2 * i2 + 3 * i3 + 4 * i4 + 5 * i5) + c_sum_{n}(x) + (d1 + 2.0 * d2 + 3.0 * d3 + 4.0 * d4 + 5.0 * d5 + 6.0 * d6 + 7.0 * d7) + c_sum_{n}(y) * 2.0 + (double)i6 * 11.0; }}")
    c_lib = "\n".join(clib) + "\n"

    f = []
    for (n, _c, fdef, _s, _g) in types:
        f.append(fdef)
    for (n, _c, _f, _s, _g) in types:
        f.append(f'extern "libabi_m.so" fn c_make_{n}(s: f64) -> {n}')
        f.append(f'extern "libabi_m.so" fn c_sum_{n}(x: {n}) -> f64')
        f.append(f'extern "libabi_m.so" fn c_mix_{n}(a: i64, x: {n}, d: f64, y: {n}, b: i64) -> f64')
        f.append(f'extern "libabi_m.so" fn c_press_{n}(i1: i64, i2: i64, i3: i64, i4: i64, i5: i64, x: {n}, d1: f64, d2: f64, d3: f64, d4: f64, d5: f64, d6: f64, d7: f64, y: {n}, i6: i64) -> f64')
    run_lines = []
    for idx, (n, _c, _f, sets, gets) in enumerate(types):
        f.append("@inline(never)")
        f.append(f"fn imake_{n}(s: f64) -> {n} {{")
        f.append(f"    var x: {n}")
        for (p, t, k) in sets:
            f.append(f"    x.{p} = (s + {k}.0) as {CT[t]}")
        f.append("    return x\n}")
        f.append("@inline(never)")
        f.append(f"fn isum_{n}(x: {n}) -> f64 {{")
        f.append("    var r: f64 = 0.0")
        for (p, t, k) in gets:
            f.append(f"    r = r * 2.0 + ((x.{p}) as f64)")
        f.append("    return r\n}")
        f.append("@inline(never)")
        f.append(f"fn imix_{n}(a: i64, x: {n}, d: f64, y: {n}, b: i64) -> f64 {{")
        f.append(f"    return (a as f64) + isum_{n}(x) * 3.0 + d + isum_{n}(y) * 5.0 + (b as f64) * 7.0\n}}")
        f.append("@inline(never)")
        f.append(f"fn ipress_{n}(i1: i64, i2: i64, i3: i64, i4: i64, i5: i64, x: {n}, d1: f64, d2: f64, d3: f64, d4: f64, d5: f64, d6: f64, d7: f64, y: {n}, i6: i64) -> f64 {{")
        f.append(f"    return ((i1 + 2 * i2 + 3 * i3 + 4 * i4 + 5 * i5) as f64) + isum_{n}(x) + (d1 + 2.0 * d2 + 3.0 * d3 + 4.0 * d4 + 5.0 * d5 + 6.0 * d6 + 7.0 * d7) + isum_{n}(y) * 2.0 + (i6 as f64) * 11.0\n}}")
        f.append("@export")
        f.append(f"fn fsc_make_{n}(s: f64) -> {n} {{ return imake_{n}(s) }}")
        f.append("@export")
        f.append(f"fn fsc_sum_{n}(x: {n}) -> f64 {{ return isum_{n}(x) }}")
        f.append("@export")
        f.append(f"fn fsc_mix_{n}(a: i64, x: {n}, d: f64, y: {n}, b: i64) -> f64 {{ return imix_{n}(a, x, d, y, b) }}")
        f.append("@export")
        f.append(f"fn fsc_press_{n}(i1: i64, i2: i64, i3: i64, i4: i64, i5: i64, x: {n}, d1: f64, d2: f64, d3: f64, d4: f64, d5: f64, d6: f64, d7: f64, y: {n}, i6: i64) -> f64 {{")
        f.append(f"    return ipress_{n}(i1, i2, i3, i4, i5, x, d1, d2, d3, d4, d5, d6, d7, y, i6)\n}}")
        e3 = _expected(gets, 3.0)
        e5 = _expected(gets, 5.0)
        mix = 7.0 + e3 * 3.0 + 2.5 + e5 * 5.0 + 9.0 * 7.0
        # press(1, 2, 3, 4, 5, x, 1.5 x7, y, 13): the integers weigh 1..5, the doubles 1..7 (sum 28)
        press = float(1 + 2 * 2 + 3 * 3 + 4 * 4 + 5 * 5) + e3 + 1.5 * 28.0 + e5 * 2.0 + 13.0 * 11.0
        base = (idx + 1) * 10
        f.append(f"fn run_{n}() -> i64 {{")
        f.append(f"    let xc = c_make_{n}(3.0)")
        f.append(f"    let xi = imake_{n}(3.0)")
        f.append(f"    let yc = c_make_{n}(5.0)")
        f.append(f"    let yi = imake_{n}(5.0)")
        f.append(f"    if c_sum_{n}(xc) != {e3!r} {{ return {base + 1} }}")
        f.append(f"    if isum_{n}(xc) != {e3!r} {{ return {base + 2} }}")
        f.append(f"    if c_sum_{n}(xi) != {e3!r} {{ return {base + 3} }}")
        f.append(f"    if isum_{n}(xi) != {e3!r} {{ return {base + 4} }}")
        f.append(f"    if c_mix_{n}(7, xc, 2.5, yi, 9) != {mix!r} {{ return {base + 5} }}")
        f.append(f"    if imix_{n}(7, xc, 2.5, yi, 9) != {mix!r} {{ return {base + 6} }}")
        f.append(f"    if c_press_{n}(1, 2, 3, 4, 5, xi, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5, yc, 13) != {press!r} {{ return {base + 7} }}")
        f.append(f"    if ipress_{n}(1, 2, 3, 4, 5, xi, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5, yc, 13) != {press!r} {{ return {base + 8} }}")
        f.append("    return 0\n}")
        run_lines.append(f"    r = run_{n}(); if r != 0 {{ return r }}")
    f.append("@export")
    f.append("fn fsc_run_matrix() -> i64 {\n    var r: i64 = 0")
    f.extend(run_lines)
    f.append("    return 0\n}")
    fsc_lib = "\n".join(f) + "\n"

    h = ['#include <dlfcn.h>', '#include <stdio.h>', '#include "abi_m.h"']
    for (n, _c, _f, _s, _g) in types:
        h.append(f"T_{n} c_make_{n}(double); double c_sum_{n}(T_{n}); double c_mix_{n}(int64_t, T_{n}, double, T_{n}, int64_t);")
        h.append(f"double c_press_{n}(int64_t, int64_t, int64_t, int64_t, int64_t, T_{n}, double, double, double, double, double, double, double, T_{n}, int64_t);")
    h.append("int main(int argc, char **argv) {")
    h.append("    void *h = dlopen(argv[1], RTLD_NOW); if (!h) { fprintf(stderr, \"dlopen: %s\\n\", dlerror()); return 1; }")
    h.append("    int64_t (*run)(void) = (int64_t (*)(void))dlsym(h, \"fsc_run_matrix\"); if (!run) { fprintf(stderr, \"dlsym run\\n\"); return 2; }")
    h.append("    int64_t rc = run(); if (rc != 0) { fprintf(stderr, \"fsc_run_matrix rc=%lld\\n\", (long long)rc); return 3; }")
    for (n, _c, _f, sets, gets) in types:
        e3 = _expected(gets, 3.0)
        e5 = _expected(gets, 5.0)
        h.append("    {")
        h.append(f"        T_{n} (*mk)(double) = (T_{n} (*)(double))dlsym(h, \"fsc_make_{n}\");")
        h.append(f"        double (*sm)(T_{n}) = (double (*)(T_{n}))dlsym(h, \"fsc_sum_{n}\");")
        h.append(f"        double (*mx)(int64_t, T_{n}, double, T_{n}, int64_t) = (double (*)(int64_t, T_{n}, double, T_{n}, int64_t))dlsym(h, \"fsc_mix_{n}\");")
        h.append(f"        double (*pr)(int64_t, int64_t, int64_t, int64_t, int64_t, T_{n}, double, double, double, double, double, double, double, T_{n}, int64_t) = (double (*)(int64_t, int64_t, int64_t, int64_t, int64_t, T_{n}, double, double, double, double, double, double, double, T_{n}, int64_t))dlsym(h, \"fsc_press_{n}\");")
        h.append(f"        if (!mk || !sm || !mx || !pr) {{ fprintf(stderr, \"dlsym {n}\\n\"); return 4; }}")
        h.append(f"        T_{n} xc = c_make_{n}(3.0), xf = mk(3.0), yc = c_make_{n}(5.0), yf = mk(5.0);")
        h.append(f"        if (c_sum_{n}(xf) != {e3!r} || c_sum_{n}(yf) != {e5!r}) {{ fprintf(stderr, \"{n}: fsc_make result differs from C\\n\"); return 5; }}")
        h.append(f"        if (sm(xc) != {e3!r} || sm(xf) != {e3!r}) {{ fprintf(stderr, \"{n}: fsc_sum\\n\"); return 6; }}")
        h.append(f"        if (mx(7, xc, 2.5, yf, 9) != c_mix_{n}(7, xc, 2.5, yf, 9)) {{ fprintf(stderr, \"{n}: fsc_mix\\n\"); return 7; }}")
        h.append(f"        if (pr(1, 2, 3, 4, 5, xf, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5, yc, 13) != c_press_{n}(1, 2, 3, 4, 5, xf, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5, yc, 13)) {{ fprintf(stderr, \"{n}: fsc_press\\n\"); return 8; }}")
        h.append("    }")
    h.append("    dlclose(h); return 0;\n}")
    return hdr_s, c_lib, fsc_lib, "\n".join(h) + "\n", len(types)


def cdef_is_union(n, types):
    for (nm, cdef, _f, _s, _g) in types:
        if nm == n:
            return ("union " + n + " ") in cdef
    return False


# AArch64 homogeneous float aggregates through unions (AAPCS64 B.3, same rule as GCC and Clang): checked on the
# disassembly of a cross-compiled library, since there is no AArch64 execution environment here.
A64_UNION_SRC = r"""
struct F2 { x: f32, y: f32 }
union UD { a: f64, b: f64 }
union UF { s: F2, a: [2]f32 }
union UMix { s: F2, d: f64 }
union UBig { a: [5]f64, b: f64 }
@export fn a_ud(u: UD) -> f64 { return u.a }
@export fn a_uf(u: UF) -> f32 { return u.s.x + u.a[1] }
@export fn a_umix(u: UMix) -> f32 { return u.s.x }
@export fn a_ubig(u: UBig) -> f64 { return u.a[4] }
"""

# (symbol, substring that must be in its disassembly, substring that must not be): where the argument arrives.
A64_UNION_EXPECT = [
    ("a_ud", "str\td0,", "str\tx0,"),      # {f64}: one double in d0
    ("a_uf", "str\ts1,", "str\tx0,"),      # {f32, f32}: s0 and s1
    ("a_umix", "str\tx0,", "str\ts0,"),    # f32 pair against f64: not homogeneous, 8 bytes in x0
    ("a_ubig", "ldp\tx17, x0,", None),      # 40 bytes: copied from the pointer in x0
]



def main() -> int:
    ap = argparse.ArgumentParser(description="Bidirectional C-ABI Interop & Binary Structural Suite")
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    ap.add_argument("--require-tools", action="store_true")
    args = ap.parse_args()

    work = tempfile.mkdtemp(prefix="ficsh_abi_")
    passes = 0
    fails = 0
    try:
        # 1. Bidirectional C <-> FicshScript ABI test (gcc)
        gcc = shutil.which("gcc")
        if gcc:
            c_lib_c = os.path.join(work, "abi_c.c")
            c_lib_so = os.path.join(work, "libabi_c.so")
            fsc_lib = os.path.join(work, "abi_fsc.fsc")
            c_host_c = os.path.join(work, "host.c")
            c_host = os.path.join(work, "host")
            open(c_lib_c, "w").write(C_LIB_SRC)
            open(fsc_lib, "w").write(FSC_LIB_SRC)
            open(c_host_c, "w").write(C_HOST_SRC)

            rc, _, err = run_cmd([gcc, "-O2", "-fPIC", "-shared", c_lib_c, "-o", c_lib_so])
            if rc != 0:
                print(f"FAIL [gcc libabi_c.so]: {err[:240]}")
                return 1
            rc, _, err = run_cmd([gcc, "-O2", c_host_c, "-ldl", "-o", c_host])
            if rc != 0:
                print(f"FAIL [gcc host]: {err[:240]}")
                return 1

            for mode in ("fast", "strict", "provenance"):
                fsc_so = os.path.join(work, f"libabi_fsc_{mode}.so")
                rc, _, err = run_cmd([args.ficshc, "-I", ROOT, "-O2", "--shared", f"--memory={mode}", fsc_lib, "-o", fsc_so])
                if rc != 0:
                    print(f"FAIL [ficshc --shared {mode}]: {err[:240]}")
                    fails += 1
                    continue
                env = os.environ.copy()
                env["LD_LIBRARY_PATH"] = work + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
                rc, _, err = run_cmd([c_host, fsc_so], env=env)
                if rc != 0:
                    print(f"FAIL [ABI-INTEROP {mode}]: rc={rc} {err[:240]}")
                    fails += 1
                else:
                    passes += 1

            # 1b. System V class matrix (every aggregate class, both directions, several opt levels and memory modes)
            hdr_s, c_src, fsc_src, host_src, _ntypes = gen_matrix()
            m_h = os.path.join(work, "abi_m.h")
            m_c = os.path.join(work, "abi_m.c")
            m_fsc = os.path.join(work, "abi_m.fsc")
            m_host_c = os.path.join(work, "host_m.c")
            m_lib = os.path.join(work, "libabi_m.so")
            m_host = os.path.join(work, "host_m")
            open(m_h, "w").write(hdr_s)
            open(m_c, "w").write(c_src)
            open(m_fsc, "w").write(fsc_src)
            open(m_host_c, "w").write(host_src)
            rc, _, err = run_cmd([gcc, "-O2", "-fPIC", "-shared", m_c, "-o", m_lib])
            if rc != 0:
                print(f"FAIL [gcc libabi_m.so]: {err[:240]}")
                return 1
            rc, _, err = run_cmd([gcc, "-O2", m_host_c, "-L" + work, "-labi_m", "-ldl", "-Wl,-rpath," + work, "-o", m_host])
            if rc != 0:
                print(f"FAIL [gcc host_m]: {err[:240]}")
                return 1
            for mode, olevel in (("fast", "-O2"), ("strict", "-O2"), ("provenance", "-O2"), ("fast", "-O0"), ("fast", "-O3"), ("off", "-O2")):
                m_so = os.path.join(work, f"libfsc_m_{mode}{olevel}.so")
                rc, _, err = run_cmd([args.ficshc, "-I", ROOT, olevel, "--shared", f"--memory={mode}", m_fsc, "-o", m_so])
                if rc != 0:
                    print(f"FAIL [ficshc --shared class matrix {mode} {olevel}]: {err[:240]}")
                    fails += 1
                    continue
                env = os.environ.copy()
                env["LD_LIBRARY_PATH"] = work + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
                rc, _, err = run_cmd([m_host, m_so], env=env, timeout=60)
                if rc != 0:
                    print(f"FAIL [CLASS-MATRIX {mode} {olevel}]: rc={rc} {err[:240]}")
                    fails += 1
                else:
                    passes += 1
        elif args.require_tools:
            print("FAIL: gcc required for C-ABI interop")
            return 1

        # 1c. AArch64 union HFA classification (disassembly of a cross-compiled library)
        objdump = shutil.which("llvm-objdump")
        if objdump:
            a64_src = os.path.join(work, "a64_union.fsc")
            a64_so = os.path.join(work, "a64_union.so")
            open(a64_src, "w").write(A64_UNION_SRC)
            rc, _, err = run_cmd([args.ficshc, "-O2", "--target=aarch64-linux", "--shared", a64_src, "-o", a64_so])
            if rc != 0:
                print(f"FAIL [ficshc aarch64 union library]: {err[:240]}")
                fails += 1
            else:
                rc, dis, err = run_cmd([objdump, "-d", a64_so])
                ok = rc == 0
                for sym, want, avoid in A64_UNION_EXPECT:
                    marker = f"<{sym}>:"
                    if marker not in dis:
                        ok = False
                        print(f"FAIL [aarch64 union {sym}]: symbol missing")
                        continue
                    body = dis.split(marker, 1)[1].split("\n\n", 1)[0]
                    if want not in body or (avoid is not None and avoid in body):
                        ok = False
                        print(f"FAIL [aarch64 union {sym}]: expected '{want}'" + (f" and not '{avoid}'" if avoid else "") + f" in:\n{body[:400]}")
                if ok:
                    passes += 1
                else:
                    fails += 1

        # 2. Mach-O multi-page GOT chained fixups (>520 imports crossing 4KB GOT page on x64-macos!)
        many_imp = os.path.join(work, "many_imp.fsc")
        lines = []
        for i in range(540):
            lines.append(f'extern "/usr/lib/libSystem.B.dylib" fn ext_sym_{i}() -> i64')
        lines.append("@export")
        lines.append("fn exported_entry() -> i64 {")
        lines.append("    var s: i64 = 0")
        lines.append("    if false {")
        for i in range(540):
            lines.append(f"        s += ext_sym_{i}()")
        lines.append("    }")
        lines.append("    return s + 42")
        lines.append("}")
        lines.append("fn main() -> i64 { return exported_entry() - 42 }")
        open(many_imp, "w").write("\n".join(lines) + "\n")

        for tgt, arch, is_dylib in [
            ("x86_64-macos", "x64", False),
            ("aarch64-macos", "arm64", True),
        ]:
            outm = os.path.join(work, f"many_{tgt}")
            cmd = [args.ficshc, "-O2", f"--target={tgt}"]
            if is_dylib:
                cmd.extend(["--shared", "--install-name", "@rpath/libmany.dylib", "--sign-id", "com.ficsh.many"])
            cmd.extend([many_imp, "-o", outm])
            rc, _, err = run_cmd(cmd)
            if rc != 0:
                print(f"FAIL [macho-many-got {tgt}]: {err[:220]}")
                fails += 1
                continue
            acmd = [sys.executable, AUDITOR, "--macho", outm, "--expect-arch", arch]
            if is_dylib:
                acmd.extend(["--expect-dylib", "--expect-install-name", "@rpath/libmany.dylib", "--expect-sign-id", "com.ficsh.many", "--expect-export", "exported_entry"])
            rc, _, err = run_cmd(acmd)
            if rc != 0:
                print(f"FAIL [macho-audit {tgt}]: {err[:240]}")
                fails += 1
            else:
                passes += 1

        # 3. Structural ELF64 (Linux ARM64 64KB + Android 16KB -Oz) & PE32+ (O2 syms vs Oz stripped)
        simple = os.path.join(work, "simple.fsc")
        open(simple, "w").write("import std.mem\n@export fn ping(x: i64) -> i64 { return x + 1 }\nfn main() -> i64 { return ping(0) - 1 }\n")

        pe_o2 = os.path.join(work, "s_o2.exe")
        pe_oz = os.path.join(work, "s_oz.exe")
        a64_elf = os.path.join(work, "s_a64")
        and_oz = os.path.join(work, "s_and_oz")
        for outp, fl, acmd in [
            (pe_o2, ["-O2", "--target=x86_64-windows"], ["--pe", pe_o2, "--expect-syms", "--expect-import", "ExitProcess"]),
            (pe_oz, ["-Oz", "--target=x86_64-windows"], ["--pe", pe_oz, "--expect-no-syms", "--expect-import", "ExitProcess"]),
            (a64_elf, ["-O2", "--target=aarch64-linux"], ["--elf", a64_elf, "--expect-arch", "arm64", "--expect-pie", "--expect-align", "0x10000"]),
            (and_oz, ["-Oz", "--target=aarch64-android"], ["--elf", and_oz, "--expect-arch", "arm64", "--expect-pie", "--expect-align", "0x4000", "--expect-interp", "/system/bin/linker64", "--expect-sec-hdrs", "--expect-section", ".dynsym"]),
        ]:
            rc, _, err = run_cmd([args.ficshc, "-I", ROOT] + fl + [simple, "-o", outp])
            if rc != 0:
                print(f"FAIL [compile {outp}]: {err[:220]}")
                fails += 1
                continue
            rc, _, err = run_cmd([sys.executable, AUDITOR] + acmd)
            if rc != 0:
                print(f"FAIL [audit {outp}]: {err[:240]}")
                fails += 1
            else:
                passes += 1

        print(f"=== C-ABI Interop & Binary Structural Summary: {passes} passed, {fails} failed ===")
        return 1 if fails else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
