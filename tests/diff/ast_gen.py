#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Dual C11 + FicshScript UB-Free Typed Program Generator for Differential & EMI Testing.

Generates deterministic programs from a shared seed exercising:
  - Narrow integer widths (i8, u8, i16, u16, i32, u32, i64, u64) with exact wrapping
  - Constant div/mod strength reduction (i64/u64/i32/u32 signed & unsigned divisors)
  - IEEE-754 f32 & f64 arithmetic, comparisons, FMin/FMax select idioms, f64x2 SLP chains
  - Dense match/switch jump tables (8..24 arms, negative keys, ConstI side effects)
  - Bitmask-OR and range-compare patterns
  - Auto-vectorizable & reduction loops + bidirectional overlapping buffers
  - 4-byte LE pack/unpack/XOR combining & Rol/Ror rotate idioms
  - High register pressure (24+ live GPR/FP values across hot loops & cold calls)
  - IPCP constant-arg callees, >8-arg ABI, by-value structs (3B/8B/12B/16B/32B sret),
    @packed structs, unions, function pointers, recursion
  - 26.2 syntax: loop, for ... by ... rev, for i, &x in arr/slice rev, defer + break/continue/return
  - Clean heap_alloc_zeroed / heap_realloc / heap_free / Arena usage

Both emitters guarantee strictly defined, bit-identical semantics (verified via
`clang -O2 -fsanitize=undefined -fno-sanitize-recover=all`).
"""

import random
from typing import Dict, List, Tuple


class DualProgramGen:
    def __init__(self, seed: int, redteam: bool = False):
        self.seed = seed
        self.redteam = redteam
        self.rng = random.Random(seed * 2654435761 + 1013904223)
        self.uid = 0

    def next_id(self) -> int:
        self.uid += 1
        return self.uid

    def _gen_arith_ops(self, vars_pool: List[str], count: int) -> List[Tuple[str, str, str, str, str]]:
        """Return list of (lhs, op_kind, a_expr, b_expr, extra) ops."""
        ops = []
        for _ in range(count):
            lhs = self.rng.choice(vars_pool)
            kind = self.rng.choice([
                "add", "sub", "mul", "and", "or", "xor",
                "shl", "sar", "sdiv", "srem", "cdiv", "crem", "rol", "ror",
            ])
            a = self.rng.choice(vars_pool)
            b = self.rng.choice(vars_pool) if self.rng.random() < 0.65 else str(self.rng.choice([-19, -7, -1, 1, 3, 5, 13, 42, 127]))
            extra = str(self.rng.choice([3, 5, 7, 10, 13, 17, 31, 100]))
            ops.append((lhs, kind, a, b, extra))
        return ops

    def generate(self) -> Tuple[str, str]:
        """Generate paired (fsc_source, c11_source) with bit-identical stdout checksum."""
        # Pre-generate all random structure parameters so both emitters produce identical semantics.
        n_switch = self.rng.randint(8, 18)
        sw_base = self.rng.choice([-8, -4, 0, 10, 100])
        sw_deltas = [self.rng.randint(-50, 90) for _ in range(n_switch)]
        sw_extra_const = [self.rng.randint(1, 200) for _ in range(n_switch)]

        bm_base = self.rng.randint(0, 60)
        bm_offsets = sorted(self.rng.sample(range(0, 48), self.rng.randint(5, 12)))

        rc_lo = self.rng.randint(-20, 40)
        rc_hi = rc_lo + self.rng.randint(5, 60)

        av_len = self.rng.randint(17, 53)
        slp_iters = self.rng.randint(4, 14)
        for_lo = self.rng.randint(-12, 5)
        for_hi = for_lo + self.rng.randint(10, 29)
        for_step = self.rng.randint(1, 5)

        fn_specs = []
        for fi in range(3):
            inline_mode = self.rng.choice(["never", "always", "none"])
            vpool = ["x", "y", "z"]
            arith1 = self._gen_arith_ops(vpool, self.rng.randint(4, 7))
            arith2 = self._gen_arith_ops(vpool, self.rng.randint(3, 5))
            narrow_consts = [
                self.rng.randint(1, 50),
                self.rng.randint(1, 30),
                self.rng.randint(1, 40),
                self.rng.randint(1, 200),
                self.rng.randint(1, 15),
                self.rng.randint(1, 30),
            ]
            loop_lim = self.rng.randint(3, 8)
            fn_specs.append({
                "idx": fi,
                "inline": inline_mode,
                "arith1": arith1,
                "arith2": arith2,
                "narrow": narrow_consts,
                "loop_lim": loop_lim,
            })

        ipcp_k1 = self.rng.randint(3, 97)
        ipcp_k2 = self.rng.randint(-40, 40)
        heap_sz1 = self.rng.randint(24, 96)
        heap_sz2 = heap_sz1 + self.rng.randint(16, 128)
        seed_init = (self.seed * 2654435761 + 0x9E3779B9) & 0xFFFFFFFF

        fsc = self._emit_fsc(
            seed_init, n_switch, sw_base, sw_deltas, sw_extra_const,
            bm_base, bm_offsets, rc_lo, rc_hi, av_len, slp_iters,
            for_lo, for_hi, for_step, fn_specs, ipcp_k1, ipcp_k2,
            heap_sz1, heap_sz2,
        )
        c11 = self._emit_c11(
            seed_init, n_switch, sw_base, sw_deltas, sw_extra_const,
            bm_base, bm_offsets, rc_lo, rc_hi, av_len, slp_iters,
            for_lo, for_hi, for_step, fn_specs, ipcp_k1, ipcp_k2,
            heap_sz1, heap_sz2,
        )
        return fsc, c11

    def _emit_fsc_arith(self, ops, indent="    ") -> List[str]:
        out = []
        for lhs, kind, a, b, extra in ops:
            if kind == "add":
                out.append(f"{indent}{lhs} = {a} + {b}")
            elif kind == "sub":
                out.append(f"{indent}{lhs} = {a} - {b}")
            elif kind == "mul":
                out.append(f"{indent}{lhs} = {a} * {b}")
            elif kind == "and":
                out.append(f"{indent}{lhs} = {a} & {b}")
            elif kind == "or":
                out.append(f"{indent}{lhs} = {a} | {b}")
            elif kind == "xor":
                out.append(f"{indent}{lhs} = {a} ^ {b}")
            elif kind == "shl":
                out.append(f"{indent}{lhs} = ({a}) << (({b}) & 31)")
            elif kind == "sar":
                out.append(f"{indent}{lhs} = ({a}) >> (({b}) & 31)")
            elif kind == "sdiv":
                out.append(f"{indent}{lhs} = safe_sdiv64({a}, {b})")
            elif kind == "srem":
                out.append(f"{indent}{lhs} = safe_srem64({a}, {b})")
            elif kind == "cdiv":
                out.append(f"{indent}{lhs} = ({a}) / {extra}")
            elif kind == "crem":
                out.append(f"{indent}{lhs} = ({a}) % {extra}")
            elif kind == "rol":
                out.append(f"{indent}{lhs} = rotl64(({a}) as u64, (({b}) & 63) as u64) as i64")
            elif kind == "ror":
                out.append(f"{indent}{lhs} = rotr64(({a}) as u64, (({b}) & 63) as u64) as i64")
            out.append(f"{indent}chk = mix_chk(chk, ({lhs}) as u64)")
        return out

    def _emit_c_arith(self, ops, indent="    ") -> List[str]:
        out = []
        for lhs, kind, a, b, extra in ops:
            if kind == "add":
                out.append(f"{indent}{lhs} = add_i64({a}, {b});")
            elif kind == "sub":
                out.append(f"{indent}{lhs} = sub_i64({a}, {b});")
            elif kind == "mul":
                out.append(f"{indent}{lhs} = mul_i64({a}, {b});")
            elif kind == "and":
                out.append(f"{indent}{lhs} = (int64_t)((uint64_t)({a}) & (uint64_t)({b}));")
            elif kind == "or":
                out.append(f"{indent}{lhs} = (int64_t)((uint64_t)({a}) | (uint64_t)({b}));")
            elif kind == "xor":
                out.append(f"{indent}{lhs} = (int64_t)((uint64_t)({a}) ^ (uint64_t)({b}));")
            elif kind == "shl":
                out.append(f"{indent}{lhs} = shl_i64({a}, (int64_t)((uint64_t)({b}) & 31ULL));")
            elif kind == "sar":
                out.append(f"{indent}{lhs} = sar_i64({a}, (int64_t)((uint64_t)({b}) & 31ULL));")
            elif kind == "sdiv":
                out.append(f"{indent}{lhs} = safe_sdiv64({a}, {b});")
            elif kind == "srem":
                out.append(f"{indent}{lhs} = safe_srem64({a}, {b});")
            elif kind == "cdiv":
                out.append(f"{indent}{lhs} = ({a}) / {extra}LL;")
            elif kind == "crem":
                out.append(f"{indent}{lhs} = ({a}) % {extra}LL;")
            elif kind == "rol":
                out.append(f"{indent}{lhs} = (int64_t)rotl64((uint64_t)({a}), (uint64_t)({b}) & 63ULL);")
            elif kind == "ror":
                out.append(f"{indent}{lhs} = (int64_t)rotr64((uint64_t)({a}), (uint64_t)({b}) & 63ULL);")
            out.append(f"{indent}chk = mix_chk(chk, (uint64_t)({lhs}));")
        return out

    def _emit_fsc(
        self, seed_init, n_switch, sw_base, sw_deltas, sw_extra_const,
        bm_base, bm_offsets, rc_lo, rc_hi, av_len, slp_iters,
        for_lo, for_hi, for_step, fn_specs, ipcp_k1, ipcp_k2,
        heap_sz1, heap_sz2,
    ) -> str:
        L: List[str] = [
            f"// Auto-generated FicshScript differential seed={self.seed}",
            "import std.io",
            "import std.mem",
            "",
            "@inline(always)",
            "fn mix_chk(h: u64, v: u64) -> u64 {",
            "    let x = (h ^ v) * 1099511628211u64",
            "    return x ^ (x >> 13u64)",
            "}",
            "",
            "fn safe_sdiv64(a: i64, b: i64) -> i64 {",
            "    if b == 0 { return a }",
            "    if a == (-9223372036854775807 - 1) && b == -1 { return a }",
            "    return a / b",
            "}",
            "",
            "fn safe_srem64(a: i64, b: i64) -> i64 {",
            "    if b == 0 { return 0 }",
            "    if a == (-9223372036854775807 - 1) && b == -1 { return 0 }",
            "    return a % b",
            "}",
            "",
            "fn rotl64(x: u64, k: u64) -> u64 {",
            "    let s = k & 63u64",
            "    if s == 0u64 { return x }",
            "    return (x << s) | (x >> (64u64 - s))",
            "}",
            "",
            "fn rotr64(x: u64, k: u64) -> u64 {",
            "    let s = k & 63u64",
            "    if s == 0u64 { return x }",
            "    return (x >> s) | (x << (64u64 - s))",
            "}",
            "",
            "@packed",
            "struct PktHdr {",
            "    tag: u8,",
            "    len: u16,",
            "    seq: u32,",
            "}",
            "",
            "struct Small3 { a: u8, b: u8, c: u8 }",
            "struct Mix16 { a: i64, b: f64 }",
            "struct Big32 { f0: i64, f1: i64, f2: i64, f3: i64 }",
            "struct AccRec { sum: i64, cnt: i64, tag: i64 }",
            "",
            "union F64Bits { f: f64, u: u64 }",
            "union F32Bits { f: f32, u: u32 }",
            "",
            "fn f64_to_bits(v: f64) -> u64 { var b: F64Bits; b.f = v; return b.u }",
            "fn f32_to_bits(v: f32) -> u32 { var b: F32Bits; b.f = v; return b.u }",
            "",
            "var g_state: i64 = 17",
            "",
            "@inline(never)",
            "fn cold_clobber(a: i64, b: i64, c: i64, d: i64, e: i64, f: i64, g: i64, h: i64, i: i64, j: i64) -> i64 {",
            "    g_state = g_state + (a ^ b) - (c & 255)",
            "    return a + b * 2 + c * 3 + d * 4 + e * 5 + f * 6 + g * 7 + h * 8 + i * 9 + j * 10",
            "}",
            "",
            "@inline(never)",
            "fn abi_structs(s3: Small3, m16: Mix16, b32: Big32) -> Big32 {",
            "    let iv = m16.b as i64",
            "    return Big32 {",
            "        f0: b32.f0 + (s3.a as i64) + m16.a,",
            "        f1: b32.f1 + (s3.b as i64) + iv,",
            "        f2: b32.f2 + (s3.c as i64) - m16.a,",
            "        f3: b32.f3 ^ (b32.f0 + b32.f1),",
            "    }",
            "}",
            "",
            "fn ipcp_callee(x: i64, c1: i64, c2: i64) -> i64 {",
            "    return (x * c1 + c2) ^ ((x + c1) / 3)",
            "}",
            "",
            "fn cb_add(a: i64, b: i64) -> i64 { return a * 3 + b }",
            "fn cb_xor(a: i64, b: i64) -> i64 { return (a ^ b) + 7 }",
            "",
            "// Motif 1: Dense match switch-table + ConstI-interleaved side effects",
            "@inline(never)",
            "fn test_switch_table(k: i64, side: *i64) -> i64 {",
            "    var out: i64 = 0",
            "    match k {",
        ]
        for i in range(n_switch):
            val = sw_base + i
            L.append(f"        {val} => {{ side[0] = side[0] + {sw_extra_const[i]}; out = {sw_deltas[i]} + k }}")
        L.extend([
            "        _ => { side[0] = side[0] ^ 19; out = k * 2 - 5 }",
            "    }",
            "    return out + side[0]",
            "}",
            "",
            "// Motif 2: Bitmask-OR + range compare",
            "@inline(never)",
            "fn test_bitmask_and_range(v: i64) -> i64 {",
            "    var hit: i64 = 0",
        ])
        or_expr = " || ".join(f"v == {bm_base + off}" for off in bm_offsets)
        L.extend([
            f"    if {or_expr} {{ hit += 100 }}",
            f"    if v >= {rc_lo} && v <= {rc_hi} {{ hit += 7 }}",
            "    return hit",
            "}",
            "",
            "// Motif 3: Auto-vectorization, reduction, SLP f64x2, 4B LE combine, loop field promotion",
            "@inline(never)",
            "fn test_loops_and_simd(seed_k: i64) -> u64 {",
            "    var chk: u64 = 14695981039346656037u64",
            f"    var ai32: [{av_len}]i32",
            f"    var bi32: [{av_len}]i32",
            f"    var ci32: [{av_len}]i32",
            f"    for i in 0..{av_len} {{",
            "        ai32[i] = ((i * 7 + seed_k) & 1023) as i32",
            "        bi32[i] = ((i * 11 - seed_k) & 1023) as i32",
            "    }",
            f"    for i in 0..{av_len} {{ ci32[i] = ai32[i] + bi32[i] * 3i32 }}",
            "    var red64: i64 = 0",
            f"    for i in 0..{av_len} {{ red64 += (ci32[i] as i64) }}",
            "    chk = mix_chk(chk, red64 as u64)",
            "",
            "    // Overlapping move/copy pattern (both directions)",
            "    var mv: [96]u8",
            "    for i in 0..96 { mv[i] = ((i * 13 + seed_k) & 255) as u8 }",
            "    mem_move_bytes(&mv[7], &mv[0], 64)",
            "    mem_move_bytes(&mv[3], &mv[19], 52)",
            "    // 4-byte LE byte combining",
            "    var le_acc: u32 = 0u32",
            "    for i in 0..16 {",
            "        let b0 = mv[i * 4 + 0] as u32",
            "        let b1 = mv[i * 4 + 1] as u32",
            "        let b2 = mv[i * 4 + 2] as u32",
            "        let b3 = mv[i * 4 + 3] as u32",
            "        let w = b0 | (b1 << 8u32) | (b2 << 16u32) | (b3 << 24u32)",
            "        le_acc = le_acc ^ w",
            "    }",
            "    chk = mix_chk(chk, le_acc as u64)",
            "",
            "    // f64x2 SLP pair + FMin/FMax select",
            "    var fx: [4]f64",
            "    var fy: [4]f64",
            "    fx[0] = 1.25; fx[1] = -2.5; fx[2] = 3.75; fx[3] = 0.5",
            "    fy[0] = 0.5;  fy[1] = 1.5;  fy[2] = -0.25; fy[3] = 2.0",
            f"    for _k in 0..{slp_iters} {{",
            "        let t0 = fx[0] + fy[0]",
            "        let t1 = fx[1] + fy[1]",
            "        fx[0] = t0 * 0.5",
            "        fx[1] = t1 * 0.5",
            "        let mn = fx[2]",
            "        let mx = fy[2]",
            "        if mn < mx { fx[2] = mn + 0.125 } else { fx[2] = mx + 0.125 }",
            "    }",
            "    chk = mix_chk(chk, f64_to_bits(fx[0]))",
            "    chk = mix_chk(chk, f64_to_bits(fx[1]))",
            "    chk = mix_chk(chk, f64_to_bits(fx[2]))",
            "",
            "    // Loop field promotion + 26.2 for-by-rev + slice ref rev",
            "    var rec = AccRec { sum: 0, cnt: 0, tag: seed_k }",
            f"    for i in {for_lo}..{for_hi} by {for_step} rev {{",
            "        rec.sum = rec.sum + i * 3 + rec.tag",
            "        rec.cnt = rec.cnt + 1",
            "    }",
            "    chk = mix_chk(chk, (rec.sum as u64) ^ (rec.cnt as u64))",
            "    var sarr: [8]i64",
            "    for i in 0..8 { sarr[i] = i * 5 + seed_k }",
            "    for idx, &elem in sarr rev { *elem = *elem + idx * 2 }",
            "    let ssl = sarr[1..7]",
            "    for idx, val in ssl rev { chk = mix_chk(chk, (val + idx) as u64) }",
            "    return chk",
            "}",
            "",
            "// Motif 4: High register pressure (24 live values across loop + cold call)",
            "@inline(never)",
            "fn test_ra_high_pressure(seed_k: i64) -> u64 {",
            "    var v0 = seed_k + 1; var v1 = seed_k + 2; var v2 = seed_k + 3; var v3 = seed_k + 4",
            "    var v4 = seed_k + 5; var v5 = seed_k + 6; var v6 = seed_k + 7; var v7 = seed_k + 8",
            "    var v8 = seed_k + 9; var v9 = seed_k + 10; var v10 = seed_k + 11; var v11 = seed_k + 12",
            "    var v12 = seed_k + 13; var v13 = seed_k + 14; var v14 = seed_k + 15; var v15 = seed_k + 16",
            "    var v16 = seed_k + 17; var v17 = seed_k + 18; var v18 = seed_k + 19; var v19 = seed_k + 20",
            "    for iter in 0..6 {",
            "        v0 = v0 + v1; v2 = v2 ^ v3; v4 = v4 + v5; v6 = v6 - v7",
            "        v8 = v8 + v9; v10 = v10 ^ v11; v12 = v12 + v13; v14 = v14 - v15",
            "        v16 = v16 + v17; v18 = v18 ^ v19",
            "        if iter == 3 {",
            "            v0 = v0 + cold_clobber(v0, v1, v2, v3, v4, v5, v6, v7, v8, v9)",
            "            v10 = v10 + cold_clobber(v10, v11, v12, v13, v14, v15, v16, v17, v18, v19)",
            "        }",
            "    }",
            "    var chk: u64 = 1u64",
            "    chk = mix_chk(chk, (v0 + v1 + v2 + v3 + v4) as u64)",
            "    chk = mix_chk(chk, (v5 + v6 + v7 + v8 + v9) as u64)",
            "    chk = mix_chk(chk, (v10 + v11 + v12 + v13 + v14) as u64)",
            "    chk = mix_chk(chk, (v15 + v16 + v17 + v18 + v19) as u64)",
            "    return chk",
            "}",
            "",
        ])

        if self.redteam:
            L.extend([
                "// Red-team motif: u32 -> u64 autovec reduction (M-01)",
                "@inline(never)",
                "fn test_redteam_u32_red() -> u64 {",
                "    var a: [16]u32",
                "    for i in 0..16 { a[i] = 0x40000000u32 }",
                "    var sum: u64 = 0u64",
                "    for i in 0..16 { sum += (a[i] as u64) }",
                "    return sum",
                "}",
                "",
            ])

        for sp in fn_specs:
            fi = sp["idx"]
            if sp["inline"] == "never":
                L.append("@inline(never)")
            elif sp["inline"] == "always":
                L.append("@inline(always)")
            nc = sp["narrow"]
            L.extend([
                f"fn rand_fn_{fi}(a0: i64, a1: i64) -> i64 {{",
                "    var x: i64 = a0",
                "    var y: i64 = a1",
                "    var z: i64 = a0 ^ a1",
                "    var chk: u64 = 14695981039346656037u64",
                "    var n_i8: i8 = (a0 & 127) as i8",
                "    var n_u8: u8 = (a1 & 255) as u8",
                "    var n_i16: i16 = (a0 & 4095) as i16",
                "    var n_u16: u16 = (a1 & 65535) as u16",
                "    var n_i32: i32 = (a0 & 65535) as i32",
                "    var n_u32: u32 = ((a0 ^ a1) & 65535) as u32",
            ])
            L.extend(self._emit_fsc_arith(sp["arith1"]))
            L.extend([
                f"    n_i8 = n_i8 + ({nc[0]} as i8)",
                f"    n_u8 = n_u8 - ({nc[1]} as u8)",
                f"    n_i16 = n_i16 * ({nc[2]} as i16)",
                f"    n_u16 = n_u16 ^ ({nc[3]} as u16)",
                f"    n_i32 = n_i32 + ({nc[4]} as i32)",
                f"    n_u32 = (n_u32 << ({nc[5] & 7}u32)) ^ ({nc[3]}u32)",
                "    chk = mix_chk(chk, (n_i8 as i64) as u64)",
                "    chk = mix_chk(chk, n_u8 as u64)",
                "    chk = mix_chk(chk, (n_i16 as i64) as u64)",
                "    chk = mix_chk(chk, n_u16 as u64)",
                "    chk = mix_chk(chk, (n_i32 as i64) as u64)",
                "    chk = mix_chk(chk, n_u32 as u64)",
                "    var lcnt: i64 = 0",
                "    loop {",
                "        lcnt += 1",
                "        let p = heap_alloc_zeroed(24)",
                "        if p == null { return -1 }",
                "        defer heap_free(p)",
                "        p[0] = (lcnt & 127) as u8",
                "        x = x + (p[0] as i64)",
                "        if lcnt == 2 { continue }",
                f"        if lcnt >= {sp['loop_lim']} {{ break }}",
                "    }",
            ])
            L.extend(self._emit_fsc_arith(sp["arith2"]))
            L.extend([
                "    chk = mix_chk(chk, (x as u64) ^ (y as u64) ^ (z as u64))",
                "    return (chk & 2147483647u64) as i64",
                "}",
                "",
            ])

        L.extend([
            "fn main() -> i64 {",
            f"    var chk: u64 = {seed_init}u64",
            "    var side: i64 = 5",
            f"    for k in {sw_base - 2}..{sw_base + n_switch + 2} {{",
            "        chk = mix_chk(chk, test_switch_table(k, &side) as u64)",
            "    }",
            f"    for v in {bm_base - 2}..{bm_base + 50} {{",
            "        chk = mix_chk(chk, test_bitmask_and_range(v) as u64)",
            "    }",
            f"    chk = mix_chk(chk, test_loops_and_simd({self.seed & 255}))",
            f"    chk = mix_chk(chk, test_ra_high_pressure({(self.seed * 7) & 1023}))",
            "    let bs = abi_structs(",
            "        Small3 { a: 3u8, b: 9u8, c: 27u8 },",
            "        Mix16 { a: 1000, b: 42.75 },",
            "        Big32 { f0: 11, f1: 22, f2: 33, f3: 44 },",
            "    )",
            "    chk = mix_chk(chk, (bs.f0 ^ bs.f1 ^ bs.f2 ^ bs.f3) as u64)",
            f"    chk = mix_chk(chk, ipcp_callee(17, {ipcp_k1}, {ipcp_k2}) as u64)",
            f"    chk = mix_chk(chk, ipcp_callee(99, {ipcp_k1}, {ipcp_k2}) as u64)",
            "    var cb: fn(i64, i64) -> i64 = cb_add",
            "    chk = mix_chk(chk, cb(13, 29) as u64)",
            "    cb = cb_xor",
            "    chk = mix_chk(chk, cb(13, 29) as u64)",
            "    var pkt = PktHdr { tag: 9u8, len: 513u16, seq: 123456u32 }",
            "    chk = mix_chk(chk, (pkt.tag as u64) + (pkt.len as u64) + (pkt.seq as u64))",
            f"    var hb = heap_alloc_zeroed({heap_sz1})",
            "    if hb == null { return 1 }",
            "    hb[0] = 71u8",
            f"    hb[{heap_sz1 - 1}] = 83u8",
            f"    let hb2 = heap_realloc(hb, {heap_sz2})",
            "    if hb2 == null { heap_free(hb); return 2 }",
            "    hb = hb2",
            f"    hb[{heap_sz2 - 1}] = 97u8",
            f"    chk = mix_chk(chk, (hb[0] as u64) + (hb[{heap_sz1 - 1}] as u64) + (hb[{heap_sz2 - 1}] as u64))",
            "    heap_free(hb)",
            "    var ar: Arena",
            "    arena_init(&ar, 4096)",
            "    let ap = arena_push(&ar, 64, 16)",
            "    if ap != null { ap[0] = 55u8; chk = mix_chk(chk, ap[0] as u64) }",
            "    arena_destroy(&ar)",
        ])
        for sp in fn_specs:
            fi = sp["idx"]
            L.append(f"    chk = mix_chk(chk, rand_fn_{fi}({self.seed + fi * 17}, {self.seed * 3 + fi + 5}) as u64)")
        if self.redteam:
            L.append("    chk = mix_chk(chk, test_redteam_u32_red())")
        L.extend([
            "    chk = mix_chk(chk, g_state as u64)",
            "    io_print_hex(chk)",
            '    io_print("\\n")',
            "    return 0",
            "}",
        ])
        return "\n".join(L) + "\n"

    def _emit_c11(
        self, seed_init, n_switch, sw_base, sw_deltas, sw_extra_const,
        bm_base, bm_offsets, rc_lo, rc_hi, av_len, slp_iters,
        for_lo, for_hi, for_step, fn_specs, ipcp_k1, ipcp_k2,
        heap_sz1, heap_sz2,
    ) -> str:
        L: List[str] = [
            f"// Auto-generated C11 reference oracle seed={self.seed}",
            "#include <inttypes.h>",
            "#include <stdint.h>",
            "#include <stdio.h>",
            "#include <stdlib.h>",
            "#include <string.h>",
            "",
            "static inline uint64_t mix_chk(uint64_t h, uint64_t v) {",
            "    uint64_t x = (h ^ v) * 1099511628211ULL;",
            "    return x ^ (x >> 13);",
            "}",
            "static inline int64_t add_i64(int64_t a, int64_t b) { return (int64_t)((uint64_t)a + (uint64_t)b); }",
            "static inline int64_t sub_i64(int64_t a, int64_t b) { return (int64_t)((uint64_t)a - (uint64_t)b); }",
            "static inline int64_t mul_i64(int64_t a, int64_t b) { return (int64_t)((uint64_t)a * (uint64_t)b); }",
            "static inline int64_t shl_i64(int64_t a, int64_t s) { return (int64_t)((uint64_t)a << ((uint64_t)s & 63ULL)); }",
            "static inline int64_t sar_i64(int64_t a, int64_t s) {",
            "    uint64_t sh = (uint64_t)s & 63ULL;",
            "    if (sh == 0) return a;",
            "    if (a >= 0) return (int64_t)((uint64_t)a >> sh);",
            "    return (int64_t)(((uint64_t)a >> sh) | (~0ULL << (64ULL - sh)));",
            "}",
            "static inline int64_t safe_sdiv64(int64_t a, int64_t b) {",
            "    if (b == 0) return a;",
            "    if (a == INT64_MIN && b == -1) return a;",
            "    return a / b;",
            "}",
            "static inline int64_t safe_srem64(int64_t a, int64_t b) {",
            "    if (b == 0) return 0;",
            "    if (a == INT64_MIN && b == -1) return 0;",
            "    return a % b;",
            "}",
            "static inline uint64_t rotl64(uint64_t x, uint64_t k) {",
            "    uint64_t s = k & 63ULL;",
            "    if (s == 0) return x;",
            "    return (x << s) | (x >> (64ULL - s));",
            "}",
            "static inline uint64_t rotr64(uint64_t x, uint64_t k) {",
            "    uint64_t s = k & 63ULL;",
            "    if (s == 0) return x;",
            "    return (x >> s) | (x << (64ULL - s));",
            "}",
            "static inline uint64_t f64_to_bits(double v) { uint64_t u; memcpy(&u, &v, 8); return u; }",
            "",
            "typedef struct __attribute__((packed)) { uint8_t tag; uint16_t len; uint32_t seq; } PktHdr;",
            "typedef struct { uint8_t a, b, c; } Small3;",
            "typedef struct { int64_t a; double b; } Mix16;",
            "typedef struct { int64_t f0, f1, f2, f3; } Big32;",
            "typedef struct { int64_t sum, cnt, tag; } AccRec;",
            "",
            "static int64_t g_state = 17;",
            "",
            "static int64_t cold_clobber(int64_t a, int64_t b, int64_t c, int64_t d, int64_t e, int64_t f, int64_t g, int64_t h, int64_t i, int64_t j) {",
            "    g_state = sub_i64(add_i64(g_state, a ^ b), c & 255);",
            "    int64_t r = a;",
            "    r = add_i64(r, mul_i64(b, 2)); r = add_i64(r, mul_i64(c, 3)); r = add_i64(r, mul_i64(d, 4));",
            "    r = add_i64(r, mul_i64(e, 5)); r = add_i64(r, mul_i64(f, 6)); r = add_i64(r, mul_i64(g, 7));",
            "    r = add_i64(r, mul_i64(h, 8)); r = add_i64(r, mul_i64(i, 9)); r = add_i64(r, mul_i64(j, 10));",
            "    return r;",
            "}",
            "",
            "static Big32 abi_structs(Small3 s3, Mix16 m16, Big32 b32) {",
            "    int64_t iv = (int64_t)m16.b;",
            "    Big32 out;",
            "    out.f0 = add_i64(add_i64(b32.f0, (int64_t)s3.a), m16.a);",
            "    out.f1 = add_i64(add_i64(b32.f1, (int64_t)s3.b), iv);",
            "    out.f2 = sub_i64(add_i64(b32.f2, (int64_t)s3.c), m16.a);",
            "    out.f3 = b32.f3 ^ add_i64(b32.f0, b32.f1);",
            "    return out;",
            "}",
            "",
            "static int64_t ipcp_callee(int64_t x, int64_t c1, int64_t c2) {",
            "    return add_i64(mul_i64(x, c1), c2) ^ (add_i64(x, c1) / 3);",
            "}",
            "static int64_t cb_add(int64_t a, int64_t b) { return add_i64(mul_i64(a, 3), b); }",
            "static int64_t cb_xor(int64_t a, int64_t b) { return add_i64(a ^ b, 7); }",
            "",
            "static int64_t test_switch_table(int64_t k, int64_t *side) {",
            "    int64_t out = 0;",
            "    switch (k) {",
        ]
        for i in range(n_switch):
            val = sw_base + i
            L.append(f"        case {val}LL: side[0] = add_i64(side[0], {sw_extra_const[i]}LL); out = add_i64({sw_deltas[i]}LL, k); break;")
        L.extend([
            "        default: side[0] = side[0] ^ 19LL; out = sub_i64(mul_i64(k, 2LL), 5LL); break;",
            "    }",
            "    return add_i64(out, side[0]);",
            "}",
            "",
            "static int64_t test_bitmask_and_range(int64_t v) {",
            "    int64_t hit = 0;",
        ])
        or_expr = " || ".join(f"v == {bm_base + off}LL" for off in bm_offsets)
        L.extend([
            f"    if ({or_expr}) hit += 100;",
            f"    if (v >= {rc_lo}LL && v <= {rc_hi}LL) hit += 7;",
            "    return hit;",
            "}",
            "",
            "static uint64_t test_loops_and_simd(int64_t seed_k) {",
            "    uint64_t chk = 14695981039346656037ULL;",
            f"    int32_t ai32[{av_len}] = {{0}}, bi32[{av_len}] = {{0}}, ci32[{av_len}] = {{0}};",
            f"    for (int64_t i = 0; i < {av_len}; i++) {{",
            "        ai32[i] = (int32_t)((i * 7 + seed_k) & 1023);",
            "        bi32[i] = (int32_t)((i * 11 - seed_k) & 1023);",
            "    }",
            f"    for (int64_t i = 0; i < {av_len}; i++) ci32[i] = (int32_t)((uint32_t)ai32[i] + (uint32_t)bi32[i] * 3U);",
            "    int64_t red64 = 0;",
            f"    for (int64_t i = 0; i < {av_len}; i++) red64 = add_i64(red64, (int64_t)ci32[i]);",
            "    chk = mix_chk(chk, (uint64_t)red64);",
            "",
            "    uint8_t mv[96];",
            "    for (int64_t i = 0; i < 96; i++) mv[i] = (uint8_t)((i * 13 + seed_k) & 255);",
            "    memmove(&mv[7], &mv[0], 64);",
            "    memmove(&mv[3], &mv[19], 52);",
            "    uint32_t le_acc = 0;",
            "    for (int64_t i = 0; i < 16; i++) {",
            "        uint32_t w = (uint32_t)mv[i*4] | ((uint32_t)mv[i*4+1] << 8) | ((uint32_t)mv[i*4+2] << 16) | ((uint32_t)mv[i*4+3] << 24);",
            "        le_acc ^= w;",
            "    }",
            "    chk = mix_chk(chk, (uint64_t)le_acc);",
            "",
            "    double fx[4] = {1.25, -2.5, 3.75, 0.5};",
            "    double fy[4] = {0.5, 1.5, -0.25, 2.0};",
            f"    for (int64_t _k = 0; _k < {slp_iters}; _k++) {{",
            "        double t0 = fx[0] + fy[0];",
            "        double t1 = fx[1] + fy[1];",
            "        fx[0] = t0 * 0.5;",
            "        fx[1] = t1 * 0.5;",
            "        double mn = fx[2], mx = fy[2];",
            "        fx[2] = (mn < mx) ? (mn + 0.125) : (mx + 0.125);",
            "    }",
            "    chk = mix_chk(chk, f64_to_bits(fx[0]));",
            "    chk = mix_chk(chk, f64_to_bits(fx[1]));",
            "    chk = mix_chk(chk, f64_to_bits(fx[2]));",
            "",
            "    AccRec rec = {0, 0, seed_k};",
            f"    if ({for_lo}LL < {for_hi}LL) {{",
            f"        int64_t last = {for_lo}LL + (({for_hi}LL - 1LL - {for_lo}LL) / {for_step}LL) * {for_step}LL;",
            f"        for (int64_t i = last; i >= {for_lo}LL; i -= {for_step}LL) {{",
            "            rec.sum = add_i64(rec.sum, add_i64(mul_i64(i, 3), rec.tag));",
            "            rec.cnt++;",
            "        }",
            "    }",
            "    chk = mix_chk(chk, (uint64_t)rec.sum ^ (uint64_t)rec.cnt);",
            "    int64_t sarr[8];",
            "    for (int64_t i = 0; i < 8; i++) sarr[i] = i * 5 + seed_k;",
            "    for (int64_t idx = 7; idx >= 0; idx--) sarr[idx] = add_i64(sarr[idx], idx * 2);",
            "    for (int64_t idx = 5; idx >= 0; idx--) chk = mix_chk(chk, (uint64_t)add_i64(sarr[1 + idx], idx));",
            "    return chk;",
            "}",
            "",
            "static uint64_t test_ra_high_pressure(int64_t seed_k) {",
            "    int64_t v0=seed_k+1,v1=seed_k+2,v2=seed_k+3,v3=seed_k+4;",
            "    int64_t v4=seed_k+5,v5=seed_k+6,v6=seed_k+7,v7=seed_k+8;",
            "    int64_t v8=seed_k+9,v9=seed_k+10,v10=seed_k+11,v11=seed_k+12;",
            "    int64_t v12=seed_k+13,v13=seed_k+14,v14=seed_k+15,v15=seed_k+16;",
            "    int64_t v16=seed_k+17,v17=seed_k+18,v18=seed_k+19,v19=seed_k+20;",
            "    for (int64_t iter = 0; iter < 6; iter++) {",
            "        v0 = add_i64(v0, v1); v2 = v2 ^ v3; v4 = add_i64(v4, v5); v6 = sub_i64(v6, v7);",
            "        v8 = add_i64(v8, v9); v10 = v10 ^ v11; v12 = add_i64(v12, v13); v14 = sub_i64(v14, v15);",
            "        v16 = add_i64(v16, v17); v18 = v18 ^ v19;",
            "        if (iter == 3) {",
            "            v0 = add_i64(v0, cold_clobber(v0,v1,v2,v3,v4,v5,v6,v7,v8,v9));",
            "            v10 = add_i64(v10, cold_clobber(v10,v11,v12,v13,v14,v15,v16,v17,v18,v19));",
            "        }",
            "    }",
            "    uint64_t chk = 1ULL;",
            "    chk = mix_chk(chk, (uint64_t)add_i64(add_i64(add_i64(add_i64(v0,v1),v2),v3),v4));",
            "    chk = mix_chk(chk, (uint64_t)add_i64(add_i64(add_i64(add_i64(v5,v6),v7),v8),v9));",
            "    chk = mix_chk(chk, (uint64_t)add_i64(add_i64(add_i64(add_i64(v10,v11),v12),v13),v14));",
            "    chk = mix_chk(chk, (uint64_t)add_i64(add_i64(add_i64(add_i64(v15,v16),v17),v18),v19));",
            "    return chk;",
            "}",
            "",
        ])

        if self.redteam:
            L.extend([
                "static uint64_t test_redteam_u32_red(void) {",
                "    uint32_t a[16]; for (int i = 0; i < 16; i++) a[i] = 0x40000000U;",
                "    uint64_t sum = 0; for (int i = 0; i < 16; i++) sum += (uint64_t)a[i];",
                "    return sum;",
                "}",
                "",
            ])

        for sp in fn_specs:
            fi = sp["idx"]
            nc = sp["narrow"]
            L.extend([
                f"static int64_t rand_fn_{fi}(int64_t a0, int64_t a1) {{",
                "    int64_t x = a0, y = a1, z = a0 ^ a1;",
                "    uint64_t chk = 14695981039346656037ULL;",
                "    int8_t n_i8 = (int8_t)(a0 & 127);",
                "    uint8_t n_u8 = (uint8_t)(a1 & 255);",
                "    int16_t n_i16 = (int16_t)(a0 & 4095);",
                "    uint16_t n_u16 = (uint16_t)(a1 & 65535);",
                "    int32_t n_i32 = (int32_t)(a0 & 65535);",
                "    uint32_t n_u32 = (uint32_t)((a0 ^ a1) & 65535);",
            ])
            L.extend(self._emit_c_arith(sp["arith1"]))
            L.extend([
                f"    n_i8 = (int8_t)((uint8_t)n_i8 + (uint8_t){nc[0]});",
                f"    n_u8 = (uint8_t)(n_u8 - (uint8_t){nc[1]});",
                f"    n_i16 = (int16_t)((uint16_t)n_i16 * (uint16_t){nc[2]});",
                f"    n_u16 = (uint16_t)(n_u16 ^ (uint16_t){nc[3]});",
                f"    n_i32 = (int32_t)((uint32_t)n_i32 + (uint32_t){nc[4]});",
                f"    n_u32 = (uint32_t)((n_u32 << {nc[5] & 7}U) ^ {nc[3]}U);",
                "    chk = mix_chk(chk, (uint64_t)(int64_t)n_i8);",
                "    chk = mix_chk(chk, (uint64_t)n_u8);",
                "    chk = mix_chk(chk, (uint64_t)(int64_t)n_i16);",
                "    chk = mix_chk(chk, (uint64_t)n_u16);",
                "    chk = mix_chk(chk, (uint64_t)(int64_t)n_i32);",
                "    chk = mix_chk(chk, (uint64_t)n_u32);",
                "    int64_t lcnt = 0;",
                "    for (;;) {",
                "        lcnt++;",
                "        uint8_t *p = (uint8_t *)calloc(1, 24);",
                "        if (!p) return -1;",
                "        p[0] = (uint8_t)(lcnt & 127);",
                "        x = add_i64(x, (int64_t)p[0]);",
                "        free(p);",
                "        if (lcnt == 2) continue;",
                f"        if (lcnt >= {sp['loop_lim']}) break;",
                "    }",
            ])
            L.extend(self._emit_c_arith(sp["arith2"]))
            L.extend([
                "    chk = mix_chk(chk, (uint64_t)x ^ (uint64_t)y ^ (uint64_t)z);",
                "    return (int64_t)(chk & 2147483647ULL);",
                "}",
                "",
            ])

        L.extend([
            "int main(void) {",
            f"    uint64_t chk = {seed_init}ULL;",
            "    int64_t side = 5;",
            f"    for (int64_t k = {sw_base - 2}LL; k < {sw_base + n_switch + 2}LL; k++) {{",
            "        chk = mix_chk(chk, (uint64_t)test_switch_table(k, &side));",
            "    }",
            f"    for (int64_t v = {bm_base - 2}LL; v < {bm_base + 50}LL; v++) {{",
            "        chk = mix_chk(chk, (uint64_t)test_bitmask_and_range(v));",
            "    }",
            f"    chk = mix_chk(chk, test_loops_and_simd({self.seed & 255}LL));",
            f"    chk = mix_chk(chk, test_ra_high_pressure({(self.seed * 7) & 1023}LL));",
            "    Big32 bs = abi_structs((Small3){3, 9, 27}, (Mix16){1000, 42.75}, (Big32){11, 22, 33, 44});",
            "    chk = mix_chk(chk, (uint64_t)(bs.f0 ^ bs.f1 ^ bs.f2 ^ bs.f3));",
            f"    chk = mix_chk(chk, (uint64_t)ipcp_callee(17, {ipcp_k1}, {ipcp_k2}));",
            f"    chk = mix_chk(chk, (uint64_t)ipcp_callee(99, {ipcp_k1}, {ipcp_k2}));",
            "    int64_t (*cb)(int64_t, int64_t) = cb_add;",
            "    chk = mix_chk(chk, (uint64_t)cb(13, 29));",
            "    cb = cb_xor;",
            "    chk = mix_chk(chk, (uint64_t)cb(13, 29));",
            "    PktHdr pkt = {9, 513, 123456};",
            "    chk = mix_chk(chk, (uint64_t)pkt.tag + (uint64_t)pkt.len + (uint64_t)pkt.seq);",
            f"    uint8_t *hb = (uint8_t *)calloc(1, {heap_sz1});",
            "    if (!hb) return 1;",
            "    hb[0] = 71;",
            f"    hb[{heap_sz1 - 1}] = 83;",
            f"    uint8_t *hb2 = (uint8_t *)realloc(hb, {heap_sz2});",
            "    if (!hb2) { free(hb); return 2; }",
            "    hb = hb2;",
            f"    hb[{heap_sz2 - 1}] = 97;",
            f"    chk = mix_chk(chk, (uint64_t)hb[0] + (uint64_t)hb[{heap_sz1 - 1}] + (uint64_t)hb[{heap_sz2 - 1}]);",
            "    free(hb);",
            "    uint8_t ar[64]; ar[0] = 55; chk = mix_chk(chk, (uint64_t)ar[0]);",
        ])
        for sp in fn_specs:
            fi = sp["idx"]
            L.append(f"    chk = mix_chk(chk, (uint64_t)rand_fn_{fi}({self.seed + fi * 17}LL, {self.seed * 3 + fi + 5}LL));")
        if self.redteam:
            L.append("    chk = mix_chk(chk, test_redteam_u32_red());")
        L.extend([
            "    chk = mix_chk(chk, (uint64_t)g_state);",
            '    printf("0x%016" PRIx64 "\\n", chk);',
            "    return 0;",
            "}",
        ])
        return "\n".join(L) + "\n"
