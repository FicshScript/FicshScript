// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// FicshScript Compiler (ficshc) - Native AArch64 (ARMv8-A) Machine Code Encoder
// Fixed-width 32-bit little-endian A64 instruction encoder covering:
//   - Integer ALU, shifts, extensions, multiply/divide (erratum 835769 safe)
//   - PC-relative ADRP+ADD / ADRP+LDR (Cortex-A53 erratum 843419 safe)
//   - Loads/Stores (scaled unsigned, unscaled 9-bit, paired STP/LDP, FP/NEON)
//   - Branches, calls, syscalls, barriers & system timer (CNTVCT_EL0)
//   - ARMv8.0-A LL/SC atomics (LDAR/STLR/LDAXR/STLXR) & ARMv8.1-A LSE atomics
//   - Scalar IEEE-754 FP (f32/f64) & 128-bit NEON SIMD

// AArch64 Register Constants (x18 is NEVER allocated or touched)
const A64_X0  = 0
const A64_X1  = 1
const A64_X2  = 2
const A64_X3  = 3
const A64_X4  = 4
const A64_X5  = 5
const A64_X6  = 6
const A64_X7  = 7
const A64_X8  = 8
const A64_S0  = 16  // IP0 scratch
const A64_S1  = 17  // IP1 scratch
const A64_FP  = 29  // Frame pointer (x29)
const A64_LR  = 30  // Link register (x30)
const A64_SP  = 31  // Stack pointer (in SP-valid encodings)
const A64_XZR = 31  // Zero register (in non-SP encodings)

// AArch64 Condition Codes (4-bit)
const A64_CC_EQ = 0   // ==
const A64_CC_NE = 1   // !=
const A64_CC_CS = 2   // u>= (HS)
const A64_CC_CC = 3   // u<  (LO)
const A64_CC_MI = 4   // FP <  (NaN-safe)
const A64_CC_PL = 5   // !(FP <)
const A64_CC_VS = 6   // signed overflow
const A64_CC_VC = 7   // no signed overflow
const A64_CC_HI = 8   // u>
const A64_CC_LS = 9   // u<= / FP <= (NaN-safe)
const A64_CC_GE = 10  // s>= / FP >= (NaN-safe)
const A64_CC_LT = 11  // s<
const A64_CC_GT = 12  // s>  / FP >  (NaN-safe)
const A64_CC_LE = 13  // s<=

@inline(always)
fn a64_emit(word: i64) {
    buf_u32(&g_code, word)
}

fn a64_nop()        { a64_emit(0xD503201F) }
fn a64_yield()      { a64_emit(0xD503203F) }
fn a64_isb()        { a64_emit(0xD5033FDF) }
fn a64_dmb_ish()    { a64_emit(0xD5033BBF) }
fn a64_dmb_ishld()  { a64_emit(0xD50339BF) }
fn a64_dmb_ishst()  { a64_emit(0xD5033ABF) }
fn a64_clrex()      { a64_emit(0xD5033F5F) }
fn a64_brk0()       { a64_emit(0xD4200000) }
fn a64_svc0()       { a64_emit(0xD4000001) }
fn a64_ret()        { a64_emit(0xD65F03C0) }
fn a64_mrs_cntvct(rd: i64) { a64_emit(0xD53BE040 | (rd & 31)) }

// --- Moves & 64-bit Immediates ---
fn a64_mov_rr(rd: i64, rm: i64) {
    if rd == rm { return }
    a64_emit(0xAA0003E0 | ((rm & 31) << 16) | (rd & 31))
}

fn a64_mov32_rr(rd: i64, rm: i64) {
    a64_emit(0x2A0003E0 | ((rm & 31) << 16) | (rd & 31))
}

fn a64_mov_sp(rd: i64, rn: i64) {
    if rd == rn { return }
    a64_emit(0x91000000 | ((rn & 31) << 5) | (rd & 31))
}

fn a64_movz(rd: i64, imm16: i64, hw: i64) {
    a64_emit(0xD2800000 | ((hw & 3) << 21) | ((imm16 & 0xFFFF) << 5) | (rd & 31))
}

fn a64_movn(rd: i64, imm16: i64, hw: i64) {
    a64_emit(0x92800000 | ((hw & 3) << 21) | ((imm16 & 0xFFFF) << 5) | (rd & 31))
}

fn a64_movk(rd: i64, imm16: i64, hw: i64) {
    a64_emit(0xF2800000 | ((hw & 3) << 21) | ((imm16 & 0xFFFF) << 5) | (rd & 31))
}

fn a64_mov_ri64(rd: i64, val: i64) {
    let u = val as u64
    let c0 = (u & (0xFFFF as u64)) as i64
    let c1 = ((u >> (16 as u64)) & (0xFFFF as u64)) as i64
    let c2 = ((u >> (32 as u64)) & (0xFFFF as u64)) as i64
    let c3 = ((u >> (48 as u64)) & (0xFFFF as u64)) as i64
    var nzero: i64 = 0
    var nffff: i64 = 0
    if c0 == 0 { nzero += 1 } else if c0 == 0xFFFF { nffff += 1 }
    if c1 == 0 { nzero += 1 } else if c1 == 0xFFFF { nffff += 1 }
    if c2 == 0 { nzero += 1 } else if c2 == 0xFFFF { nffff += 1 }
    if c3 == 0 { nzero += 1 } else if c3 == 0xFFFF { nffff += 1 }
    if nzero == 4 {
        a64_movz(rd, 0, 0)
        return
    }
    if nffff == 4 {
        a64_movn(rd, 0, 0)
        return
    }
    if nffff > nzero {
        var first: bool = true
        if c0 != 0xFFFF {
            if first { a64_movn(rd, (~c0) & 0xFFFF, 0); first = false } else { a64_movk(rd, c0, 0) }
        }
        if c1 != 0xFFFF {
            if first { a64_movn(rd, (~c1) & 0xFFFF, 1); first = false } else { a64_movk(rd, c1, 1) }
        }
        if c2 != 0xFFFF {
            if first { a64_movn(rd, (~c2) & 0xFFFF, 2); first = false } else { a64_movk(rd, c2, 2) }
        }
        if c3 != 0xFFFF {
            if first { a64_movn(rd, (~c3) & 0xFFFF, 3); first = false } else { a64_movk(rd, c3, 3) }
        }
    } else {
        var first: bool = true
        if c0 != 0 {
            if first { a64_movz(rd, c0, 0); first = false } else { a64_movk(rd, c0, 0) }
        }
        if c1 != 0 {
            if first { a64_movz(rd, c1, 1); first = false } else { a64_movk(rd, c1, 1) }
        }
        if c2 != 0 {
            if first { a64_movz(rd, c2, 2); first = false } else { a64_movk(rd, c2, 2) }
        }
        if c3 != 0 {
            if first { a64_movz(rd, c3, 3); first = false } else { a64_movk(rd, c3, 3) }
        }
    }
}

// --- PC-Relative Addressing (Cortex-A53 Erratum 843419 Safe) ---
// Returns code_off of the ADRP instruction for RelocFmt.Arm64AdrpAdd / Arm64AdrpLdr64.
fn a64_adrp_add(rd: i64) -> i64 {
    if (g_cpu_feats & ARM_FEAT_LSE) == 0 && g_target_os != OS_MACOS {
        while (g_code.len & 0xFFF) >= 0xFF8 {
            a64_nop()
        }
    }
    let off = g_code.len
    a64_emit(0x90000000 | (rd & 31))                                   // ADRP rd, #0
    a64_emit(0x91000000 | ((rd & 31) << 5) | (rd & 31))                // ADD rd, rd, #0
    return off
}

fn a64_adrp_ldr64(rd: i64) -> i64 {
    if (g_cpu_feats & ARM_FEAT_LSE) == 0 && g_target_os != OS_MACOS {
        while (g_code.len & 0xFFF) >= 0xFF8 {
            a64_nop()
        }
    }
    let off = g_code.len
    a64_emit(0x90000000 | (rd & 31))                                   // ADRP rd, #0
    a64_emit(0xF9400000 | ((rd & 31) << 5) | (rd & 31))                // LDR rd, [rd, #0]
    return off
}

// --- Integer ALU (64-bit & 32-bit) ---
fn a64_add_imm(rd: i64, rn: i64, imm12: i64) {
    a64_emit(0x91000000 | ((imm12 & 0xFFF) << 10) | ((rn & 31) << 5) | (rd & 31))
}

fn a64_add_imm_sh12(rd: i64, rn: i64, imm12: i64) {
    a64_emit(0x91400000 | ((imm12 & 0xFFF) << 10) | ((rn & 31) << 5) | (rd & 31))
}

fn a64_sub_imm(rd: i64, rn: i64, imm12: i64) {
    a64_emit(0xD1000000 | ((imm12 & 0xFFF) << 10) | ((rn & 31) << 5) | (rd & 31))
}

fn a64_sub_imm_sh12(rd: i64, rn: i64, imm12: i64) {
    a64_emit(0xD1400000 | ((imm12 & 0xFFF) << 10) | ((rn & 31) << 5) | (rd & 31))
}

// Add arbitrary signed offset to base (SP-safe) into rd (may clobber A64_S1 if large)
fn a64_add_any(rd: i64, rn: i64, off: i64) {
    if off == 0 {
        a64_mov_sp(rd, rn)
        return
    }
    if off > 0 && off <= 4095 {
        a64_add_imm(rd, rn, off)
        return
    }
    if off < 0 && (-off) <= 4095 {
        a64_sub_imm(rd, rn, -off)
        return
    }
    if off > 0 && (off & 0xFFF) == 0 && (off >> 12) <= 4095 {
        a64_add_imm_sh12(rd, rn, off >> 12)
        return
    }
    if off < 0 && ((-off) & 0xFFF) == 0 && ((-off) >> 12) <= 4095 {
        a64_sub_imm_sh12(rd, rn, (-off) >> 12)
        return
    }
    if off > 0 && off <= 0xFFFFFF {
        a64_add_imm_sh12(rd, rn, off >> 12)
        a64_add_imm(rd, rd, off & 0xFFF)
        return
    }
    if off < 0 && (-off) <= 0xFFFFFF {
        let neg = -off
        a64_sub_imm_sh12(rd, rn, neg >> 12)
        a64_sub_imm(rd, rd, neg & 0xFFF)
        return
    }
    a64_mov_ri64(A64_S1, off)
    a64_add_ext(rd, rn, A64_S1)
}

fn a64_add_rr(rd: i64, rn: i64, rm: i64) {
    a64_emit(0x8B000000 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31))
}

fn a64_add_lsl(rd: i64, rn: i64, rm: i64, sh: i64) {
    a64_emit(0x8B000000 | ((rm & 31) << 16) | ((sh & 63) << 10) | ((rn & 31) << 5) | (rd & 31))
}

// SP-safe extended register add/sub (UXTX)
fn a64_add_ext(rd: i64, rn: i64, rm: i64) {
    a64_emit(0x8B206000 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31))
}

fn a64_sub_ext(rd: i64, rn: i64, rm: i64) {
    a64_emit(0xCB206000 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31))
}

fn a64_sub_rr(rd: i64, rn: i64, rm: i64) {
    a64_emit(0xCB000000 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31))
}

fn a64_adds_rr(rd: i64, rn: i64, rm: i64) {
    a64_emit(0xAB000000 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31))
}

fn a64_subs_rr(rd: i64, rn: i64, rm: i64) {
    a64_emit(0xEB000000 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31))
}

fn a64_neg(rd: i64, rm: i64) {
    a64_sub_rr(rd, A64_XZR, rm)
}

fn a64_and_rr(rd: i64, rn: i64, rm: i64) {
    a64_emit(0x8A000000 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31))
}

fn a64_orr_rr(rd: i64, rn: i64, rm: i64) {
    a64_emit(0xAA000000 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31))
}

fn a64_eor_rr(rd: i64, rn: i64, rm: i64) {
    a64_emit(0xCA000000 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31))
}

fn a64_mvn(rd: i64, rm: i64) {
    a64_emit(0xAA2003E0 | ((rm & 31) << 16) | (rd & 31))
}

// 32-bit W-register ALU (automatically zero-extends result to 64 bits -> eliminates UXTW on u32)
fn a64_add32_imm(rd: i64, rn: i64, imm12: i64) { a64_emit(0x11000000 | ((imm12 & 0xFFF) << 10) | ((rn & 31) << 5) | (rd & 31)) }
fn a64_sub32_imm(rd: i64, rn: i64, imm12: i64) { a64_emit(0x51000000 | ((imm12 & 0xFFF) << 10) | ((rn & 31) << 5) | (rd & 31)) }
fn a64_add32_rr(rd: i64, rn: i64, rm: i64)     { a64_emit(0x0B000000 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31)) }
fn a64_sub32_rr(rd: i64, rn: i64, rm: i64)     { a64_emit(0x4B000000 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31)) }
fn a64_neg32(rd: i64, rm: i64)                 { a64_sub32_rr(rd, A64_XZR, rm) }
fn a64_and32_rr(rd: i64, rn: i64, rm: i64)     { a64_emit(0x0A000000 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31)) }
fn a64_orr32_rr(rd: i64, rn: i64, rm: i64)     { a64_emit(0x2A000000 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31)) }
fn a64_eor32_rr(rd: i64, rn: i64, rm: i64)     { a64_emit(0x4A000000 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31)) }
fn a64_mvn32(rd: i64, rm: i64)                 { a64_emit(0x2A2003E0 | ((rm & 31) << 16) | (rd & 31)) }

fn a64_cmp_rr(rn: i64, rm: i64) {
    a64_emit(0xEB00001F | ((rm & 31) << 16) | ((rn & 31) << 5))
}

fn a64_cmp32_rr(rn: i64, rm: i64) {
    a64_emit(0x6B00001F | ((rm & 31) << 16) | ((rn & 31) << 5))
}

fn a64_cmp_imm(rn: i64, imm12: i64) {
    a64_emit(0xF100001F | ((imm12 & 0xFFF) << 10) | ((rn & 31) << 5))
}

fn a64_cmp32_imm(rn: i64, imm12: i64) {
    a64_emit(0x7100001F | ((imm12 & 0xFFF) << 10) | ((rn & 31) << 5))
}

// Shifts (variable and constant)
fn a64_lslv(rd: i64, rn: i64, rm: i64)   { a64_emit(0x9AC02000 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31)) }
fn a64_lsrv(rd: i64, rn: i64, rm: i64)   { a64_emit(0x9AC02400 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31)) }
fn a64_asrv(rd: i64, rn: i64, rm: i64)   { a64_emit(0x9AC02800 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31)) }
fn a64_lslv32(rd: i64, rn: i64, rm: i64) { a64_emit(0x1AC02000 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31)) }
fn a64_lsrv32(rd: i64, rn: i64, rm: i64) { a64_emit(0x1AC02400 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31)) }
fn a64_asrv32(rd: i64, rn: i64, rm: i64) { a64_emit(0x1AC02800 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31)) }

fn a64_lsl_imm(rd: i64, rn: i64, sh: i64) {
    let s = sh & 63
    if s == 0 { a64_mov_rr(rd, rn); return }
    a64_emit(0xD3400000 | (((64 - s) & 63) << 16) | (((63 - s) & 63) << 10) | ((rn & 31) << 5) | (rd & 31))
}

fn a64_lsr_imm(rd: i64, rn: i64, sh: i64) {
    let s = sh & 63
    if s == 0 { a64_mov_rr(rd, rn); return }
    a64_emit(0xD340FC00 | (s << 16) | ((rn & 31) << 5) | (rd & 31))
}

fn a64_asr_imm(rd: i64, rn: i64, sh: i64) {
    let s = sh & 63
    if s == 0 { a64_mov_rr(rd, rn); return }
    a64_emit(0x9340FC00 | (s << 16) | ((rn & 31) << 5) | (rd & 31))
}

fn a64_lsl32_imm(rd: i64, rn: i64, sh: i64) {
    let s = sh & 31
    if s == 0 { a64_mov32_rr(rd, rn); return }
    a64_emit(0x53000000 | (((32 - s) & 31) << 16) | (((31 - s) & 31) << 10) | ((rn & 31) << 5) | (rd & 31))
}

fn a64_lsr32_imm(rd: i64, rn: i64, sh: i64) {
    let s = sh & 31
    if s == 0 { a64_mov32_rr(rd, rn); return }
    a64_emit(0x53007C00 | (s << 16) | ((rn & 31) << 5) | (rd & 31))
}

fn a64_asr32_imm(rd: i64, rn: i64, sh: i64) {
    let s = sh & 31
    if s == 0 { a64_mov32_rr(rd, rn); return }
    a64_emit(0x13007C00 | (s << 16) | ((rn & 31) << 5) | (rd & 31))
}

// Sign / Zero Extensions
fn a64_sxtb(rd: i64, rn: i64) { a64_emit(0x93401C00 | ((rn & 31) << 5) | (rd & 31)) }
fn a64_sxth(rd: i64, rn: i64) { a64_emit(0x93403C00 | ((rn & 31) << 5) | (rd & 31)) }
fn a64_sxtw(rd: i64, rn: i64) { a64_emit(0x93407C00 | ((rn & 31) << 5) | (rd & 31)) }
fn a64_uxtb(rd: i64, rn: i64) { a64_emit(0x53001C00 | ((rn & 31) << 5) | (rd & 31)) }
fn a64_uxth(rd: i64, rn: i64) { a64_emit(0x53003C00 | ((rn & 31) << 5) | (rd & 31)) }

// Multiply & Divide (Cortex-A53 Erratum 835769 safe: Ra is ALWAYS XZR = 31)
fn a64_mul(rd: i64, rn: i64, rm: i64)    { a64_emit(0x9B007C00 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31)) }
fn a64_mul32(rd: i64, rn: i64, rm: i64)  { a64_emit(0x1B007C00 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31)) }
fn a64_smulh(rd: i64, rn: i64, rm: i64)  { a64_emit(0x9B407C00 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31)) }
fn a64_umulh(rd: i64, rn: i64, rm: i64)  { a64_emit(0x9BC07C00 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31)) }
fn a64_sdiv(rd: i64, rn: i64, rm: i64)   { a64_emit(0x9AC00C00 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31)) }
fn a64_udiv(rd: i64, rn: i64, rm: i64)   { a64_emit(0x9AC00800 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31)) }
fn a64_sdiv32(rd: i64, rn: i64, rm: i64) { a64_emit(0x1AC00C00 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31)) }
fn a64_udiv32(rd: i64, rn: i64, rm: i64) { a64_emit(0x1AC00800 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rd & 31)) }

// Conditional Select & Set
fn a64_csel(rd: i64, rn: i64, rm: i64, cc: i64) {
    a64_emit(0x9A800000 | ((rm & 31) << 16) | ((cc & 15) << 12) | ((rn & 31) << 5) | (rd & 31))
}

fn a64_cset(rd: i64, cc: i64) {
    a64_emit(0x9A9F07E0 | (((cc ^ 1) & 15) << 12) | (rd & 31))
}

// Bit Operations
fn a64_clz(rd: i64, rn: i64)   { a64_emit(0xDAC01000 | ((rn & 31) << 5) | (rd & 31)) }
fn a64_rbit(rd: i64, rn: i64)  { a64_emit(0xDAC00000 | ((rn & 31) << 5) | (rd & 31)) }
fn a64_rev64(rd: i64, rn: i64) { a64_emit(0xDAC00C00 | ((rn & 31) << 5) | (rd & 31)) }
fn a64_rev32(rd: i64, rn: i64) { a64_emit(0x5AC00800 | ((rn & 31) << 5) | (rd & 31)) }

// --- Branches & Calls ---
fn a64_b_patch() -> i64 {
    let off = g_code.len
    a64_emit(0x14000000)
    return off
}

fn a64_bl_patch() -> i64 {
    let off = g_code.len
    a64_emit(0x94000000)
    return off
}

fn a64_b_cond_patch(cc: i64) -> i64 {
    let off = g_code.len
    a64_emit(0x54000000 | (cc & 15))
    return off
}

fn a64_cbz_patch(rn: i64) -> i64 {
    let off = g_code.len
    a64_emit(0xB4000000 | (rn & 31))
    return off
}

fn a64_cbnz_patch(rn: i64) -> i64 {
    let off = g_code.len
    a64_emit(0xB5000000 | (rn & 31))
    return off
}

fn a64_cbnz32_rel(rn: i64, word_delta: i64) {
    a64_emit(0x35000000 | ((word_delta & 0x7FFFF) << 5) | (rn & 31))
}

fn a64_b_cond_rel(cc: i64, word_delta: i64) {
    a64_emit(0x54000000 | ((word_delta & 0x7FFFF) << 5) | (cc & 15))
}

fn a64_br(rn: i64)  { a64_emit(0xD61F0000 | ((rn & 31) << 5)) }
fn a64_blr(rn: i64) { a64_emit(0xD63F0000 | ((rn & 31) << 5)) }

// Patch a previously emitted B / B.cond / CBZ / CBNZ at patch_off to jump to target_off
fn a64_patch_branch(patch_off: i64, target_off: i64) {
    let word_diff = (target_off - patch_off) >> 2
    let p = (g_code.data + patch_off) as *u32
    let w = p[0] as i64
    let top = (w >> 24) & 0xFF
    if top == 0x14 || top == 0x94 {
        // B / BL (26-bit signed word displacement)
        buf_patch32(&g_code, patch_off, (w & 0xFC000000) | (word_diff & 0x03FFFFFF))
    } else {
        // B.cond / CBZ / CBNZ (19-bit signed word displacement in bits [23:5])
        buf_patch32(&g_code, patch_off, (w & 0xFF00001F) | ((word_diff & 0x7FFFF) << 5))
    }
}

// --- Load / Store Pair (STP / LDP) ---
fn a64_stp64(rt1: i64, rt2: i64, rn: i64, off: i64) {
    a64_emit(0xA9000000 | (((off >> 3) & 0x7F) << 15) | ((rt2 & 31) << 10) | ((rn & 31) << 5) | (rt1 & 31))
}

fn a64_ldp64(rt1: i64, rt2: i64, rn: i64, off: i64) {
    a64_emit(0xA9400000 | (((off >> 3) & 0x7F) << 15) | ((rt2 & 31) << 10) | ((rn & 31) << 5) | (rt1 & 31))
}

fn a64_stp_f64(rt1: i64, rt2: i64, rn: i64, off: i64) {
    a64_emit(0x6D000000 | (((off >> 3) & 0x7F) << 15) | ((rt2 & 31) << 10) | ((rn & 31) << 5) | (rt1 & 31))
}

fn a64_ldp_f64(rt1: i64, rt2: i64, rn: i64, off: i64) {
    a64_emit(0x6D400000 | (((off >> 3) & 0x7F) << 15) | ((rt2 & 31) << 10) | ((rn & 31) << 5) | (rt1 & 31))
}

// --- Generic Arbitrary-Offset GPR & FP/NEON Loads & Stores ---
// Note: May clobber A64_S1 (x17) ONLY when disp is outside scaled unsigned / 9-bit signed range
fn a64_ldr_uoff(opc_base: i64, scale: i64, rt: i64, rn: i64, disp: i64) {
    let align_mask = (1 << scale) - 1
    if disp >= 0 && (disp & align_mask) == 0 && (disp >> scale) < 4096 {
        a64_emit(opc_base | ((disp >> scale) << 10) | ((rn & 31) << 5) | (rt & 31))
        return
    }
    if disp >= -256 && disp <= 255 {
        // Convert unsigned-offset opcode (bit 24 = 1) to unscaled LDUR/STUR (bit 24 = 0)
        let unscaled = opc_base & (~0x01000000)
        a64_emit(unscaled | ((disp & 0x1FF) << 12) | ((rn & 31) << 5) | (rt & 31))
        return
    }
    a64_add_any(A64_S1, rn, disp)
    a64_emit(opc_base | ((A64_S1 & 31) << 5) | (rt & 31))
}

fn a64_ldr64(rt: i64, rn: i64, disp: i64)  { a64_ldr_uoff(0xF9400000, 3, rt, rn, disp) }
fn a64_str64(rt: i64, rn: i64, disp: i64)  { a64_ldr_uoff(0xF9000000, 3, rt, rn, disp) }
fn a64_ldr32(rt: i64, rn: i64, disp: i64)  { a64_ldr_uoff(0xB9400000, 2, rt, rn, disp) }
fn a64_ldrsw(rt: i64, rn: i64, disp: i64)  { a64_ldr_uoff(0xB9800000, 2, rt, rn, disp) }
fn a64_str32(rt: i64, rn: i64, disp: i64)  { a64_ldr_uoff(0xB9000000, 2, rt, rn, disp) }
fn a64_ldrh(rt: i64, rn: i64, disp: i64)   { a64_ldr_uoff(0x79400000, 1, rt, rn, disp) }
fn a64_ldrsh(rt: i64, rn: i64, disp: i64)  { a64_ldr_uoff(0x79800000, 1, rt, rn, disp) }
fn a64_strh(rt: i64, rn: i64, disp: i64)   { a64_ldr_uoff(0x79000000, 1, rt, rn, disp) }
fn a64_ldrb(rt: i64, rn: i64, disp: i64)   { a64_ldr_uoff(0x39400000, 0, rt, rn, disp) }
fn a64_ldrsb(rt: i64, rn: i64, disp: i64)  { a64_ldr_uoff(0x39800000, 0, rt, rn, disp) }
fn a64_strb(rt: i64, rn: i64, disp: i64)   { a64_ldr_uoff(0x39000000, 0, rt, rn, disp) }

fn a64_ldr_f32(vt: i64, rn: i64, disp: i64)  { a64_ldr_uoff(0xBD400000, 2, vt, rn, disp) }
fn a64_str_f32(vt: i64, rn: i64, disp: i64)  { a64_ldr_uoff(0xBD000000, 2, vt, rn, disp) }
fn a64_ldr_f64(vt: i64, rn: i64, disp: i64)  { a64_ldr_uoff(0xFD400000, 3, vt, rn, disp) }
fn a64_str_f64(vt: i64, rn: i64, disp: i64)  { a64_ldr_uoff(0xFD000000, 3, vt, rn, disp) }
fn a64_ldr_v128(vt: i64, rn: i64, disp: i64) { a64_ldr_uoff(0x3DC00000, 4, vt, rn, disp) }
fn a64_str_v128(vt: i64, rn: i64, disp: i64) { a64_ldr_uoff(0x3D800000, 4, vt, rn, disp) }

// Scaled Register-Offset Loads & Stores: LDR/STR Rt, [Rn, Rm, LSL #(scaled ? log2(sz) : 0)] (ARMv8.0-A)
fn a64_ldr_reg(opc_base: i64, scaled: i64, rt: i64, rn: i64, rm: i64) {
    a64_emit(opc_base | ((rm & 31) << 16) | ((scaled & 1) << 12) | ((rn & 31) << 5) | (rt & 31))
}
fn a64_ldr64_reg(rt: i64, rn: i64, rm: i64, sc: i64)    { a64_ldr_reg(0xF8606800, sc, rt, rn, rm) }
fn a64_str64_reg(rt: i64, rn: i64, rm: i64, sc: i64)    { a64_ldr_reg(0xF8206800, sc, rt, rn, rm) }
fn a64_ldr32_reg(rt: i64, rn: i64, rm: i64, sc: i64)    { a64_ldr_reg(0xB8606800, sc, rt, rn, rm) }
fn a64_ldrsw_reg(rt: i64, rn: i64, rm: i64, sc: i64)    { a64_ldr_reg(0xB8A06800, sc, rt, rn, rm) }
fn a64_str32_reg(rt: i64, rn: i64, rm: i64, sc: i64)    { a64_ldr_reg(0xB8206800, sc, rt, rn, rm) }
fn a64_ldrh_reg(rt: i64, rn: i64, rm: i64, sc: i64)     { a64_ldr_reg(0x78606800, sc, rt, rn, rm) }
fn a64_ldrsh_reg(rt: i64, rn: i64, rm: i64, sc: i64)    { a64_ldr_reg(0x78A06800, sc, rt, rn, rm) }
fn a64_strh_reg(rt: i64, rn: i64, rm: i64, sc: i64)     { a64_ldr_reg(0x78206800, sc, rt, rn, rm) }
fn a64_ldrb_reg(rt: i64, rn: i64, rm: i64)              { a64_ldr_reg(0x38606800, 0, rt, rn, rm) }
fn a64_ldrsb_reg(rt: i64, rn: i64, rm: i64)             { a64_ldr_reg(0x38A06800, 0, rt, rn, rm) }
fn a64_strb_reg(rt: i64, rn: i64, rm: i64)              { a64_ldr_reg(0x38206800, 0, rt, rn, rm) }
fn a64_ldr_f32_reg(vt: i64, rn: i64, rm: i64, sc: i64)  { a64_ldr_reg(0xBC606800, sc, vt, rn, rm) }
fn a64_str_f32_reg(vt: i64, rn: i64, rm: i64, sc: i64)  { a64_ldr_reg(0xBC206800, sc, vt, rn, rm) }
fn a64_ldr_f64_reg(vt: i64, rn: i64, rm: i64, sc: i64)  { a64_ldr_reg(0xFC606800, sc, vt, rn, rm) }
fn a64_str_f64_reg(vt: i64, rn: i64, rm: i64, sc: i64)  { a64_ldr_reg(0xFC206800, sc, vt, rn, rm) }
fn a64_ldr_v128_reg(vt: i64, rn: i64, rm: i64, sc: i64) { a64_ldr_reg(0x3CE06800, sc, vt, rn, rm) }
fn a64_str_v128_reg(vt: i64, rn: i64, rm: i64, sc: i64) { a64_ldr_reg(0x3CA06800, sc, vt, rn, rm) }

// --- Atomics: ARMv8.0-A LL/SC & ARMv8.1-A LSE ---
// sz_code: 0=1B, 1=2B, 2=4B, 3=8B
fn a64_ldar(sz_code: i64, rt: i64, rn: i64) {
    a64_emit(((sz_code & 3) << 30) | 0x08DFFC00 | ((rn & 31) << 5) | (rt & 31))
}

fn a64_stlr(sz_code: i64, rt: i64, rn: i64) {
    a64_emit(((sz_code & 3) << 30) | 0x089FFC00 | ((rn & 31) << 5) | (rt & 31))
}

fn a64_ldxr(sz_code: i64, acq: i64, rt: i64, rn: i64) {
    a64_emit(((sz_code & 3) << 30) | 0x085F7C00 | ((acq & 1) << 15) | ((rn & 31) << 5) | (rt & 31))
}

fn a64_stxr(sz_code: i64, rel: i64, rs_status: i64, rt: i64, rn: i64) {
    a64_emit(((sz_code & 3) << 30) | 0x08007C00 | ((rs_status & 31) << 16) | ((rel & 1) << 15) | ((rn & 31) << 5) | (rt & 31))
}

fn a64_lse_cas(sz_code: i64, acq: i64, rel: i64, rs_exp: i64, rt_des: i64, rn: i64) {
    a64_emit(((sz_code & 3) << 30) | 0x08A07C00 | ((acq & 1) << 22) | ((rs_exp & 31) << 16) | ((rel & 1) << 15) | ((rn & 31) << 5) | (rt_des & 31))
}

fn a64_lse_swp(sz_code: i64, acq: i64, rel: i64, rs_val: i64, rt_old: i64, rn: i64) {
    a64_emit(((sz_code & 3) << 30) | 0x38208000 | ((acq & 1) << 23) | ((rel & 1) << 22) | ((rs_val & 31) << 16) | ((rn & 31) << 5) | (rt_old & 31))
}

// opc: 0=LDADD, 1=LDCLR, 2=LDEOR, 3=LDSET
fn a64_lse_ldop(sz_code: i64, opc: i64, acq: i64, rel: i64, rs_val: i64, rt_old: i64, rn: i64) {
    a64_emit(((sz_code & 3) << 30) | 0x38200000 | ((acq & 1) << 23) | ((rel & 1) << 22) | ((rs_val & 31) << 16) | ((opc & 3) << 12) | ((rn & 31) << 5) | (rt_old & 31))
}

// --- Scalar IEEE-754 Floating-Point (ftype: 0=f32, 1=f64) ---
fn a64_fmov_ff(ftype: i64, vd: i64, vn: i64) {
    if vd == vn { return }
    a64_emit(0x1E204000 | ((ftype & 1) << 22) | ((vn & 31) << 5) | (vd & 31))
}

fn a64_fmov_w_s(rd: i64, vn: i64) { a64_emit(0x1E260000 | ((vn & 31) << 5) | (rd & 31)) }
fn a64_fmov_s_w(vd: i64, rn: i64) { a64_emit(0x1E270000 | ((rn & 31) << 5) | (vd & 31)) }
fn a64_fmov_x_d(rd: i64, vn: i64) { a64_emit(0x9E660000 | ((vn & 31) << 5) | (rd & 31)) }
fn a64_fmov_d_x(vd: i64, rn: i64) { a64_emit(0x9E670000 | ((rn & 31) << 5) | (vd & 31)) }

fn a64_fadd(ftype: i64, vd: i64, vn: i64, vm: i64) { a64_emit(0x1E202800 | ((ftype & 1) << 22) | ((vm & 31) << 16) | ((vn & 31) << 5) | (vd & 31)) }
fn a64_fsub(ftype: i64, vd: i64, vn: i64, vm: i64) { a64_emit(0x1E203800 | ((ftype & 1) << 22) | ((vm & 31) << 16) | ((vn & 31) << 5) | (vd & 31)) }
fn a64_fmul(ftype: i64, vd: i64, vn: i64, vm: i64) { a64_emit(0x1E200800 | ((ftype & 1) << 22) | ((vm & 31) << 16) | ((vn & 31) << 5) | (vd & 31)) }
fn a64_fdiv(ftype: i64, vd: i64, vn: i64, vm: i64) { a64_emit(0x1E201800 | ((ftype & 1) << 22) | ((vm & 31) << 16) | ((vn & 31) << 5) | (vd & 31)) }
fn a64_fneg(ftype: i64, vd: i64, vn: i64)          { a64_emit(0x1E214000 | ((ftype & 1) << 22) | ((vn & 31) << 5) | (vd & 31)) }
fn a64_fsqrt(ftype: i64, vd: i64, vn: i64)         { a64_emit(0x1E21C000 | ((ftype & 1) << 22) | ((vn & 31) << 5) | (vd & 31)) }
fn a64_fmadd(ftype: i64, vd: i64, vn: i64, vm: i64, va: i64) {
    a64_emit(0x1F000000 | ((ftype & 1) << 22) | ((vm & 31) << 16) | ((va & 31) << 10) | ((vn & 31) << 5) | (vd & 31))
}
fn a64_fcmp(ftype: i64, vn: i64, vm: i64) { a64_emit(0x1E202000 | ((ftype & 1) << 22) | ((vm & 31) << 16) | ((vn & 31) << 5)) }
fn a64_fcsel(ftype: i64, vd: i64, vn: i64, vm: i64, cc: i64) {
    a64_emit(0x1E200C00 | ((ftype & 1) << 22) | ((vm & 31) << 16) | ((cc & 15) << 12) | ((vn & 31) << 5) | (vd & 31))
}

fn a64_fcvt_d_s(vd: i64, vn: i64)           { a64_emit(0x1E22C000 | ((vn & 31) << 5) | (vd & 31)) }
fn a64_fcvt_s_d(vd: i64, vn: i64)           { a64_emit(0x1E624000 | ((vn & 31) << 5) | (vd & 31)) }
fn a64_scvtf(ftype: i64, vd: i64, rn: i64)  { a64_emit(0x9E220000 | ((ftype & 1) << 22) | ((rn & 31) << 5) | (vd & 31)) }
fn a64_ucvtf(ftype: i64, vd: i64, rn: i64)  { a64_emit(0x9E230000 | ((ftype & 1) << 22) | ((rn & 31) << 5) | (vd & 31)) }
fn a64_fcvtzs(ftype: i64, rd: i64, vn: i64) { a64_emit(0x9E380000 | ((ftype & 1) << 22) | ((vn & 31) << 5) | (rd & 31)) }
fn a64_fcvtzu(ftype: i64, rd: i64, vn: i64) { a64_emit(0x9E390000 | ((ftype & 1) << 22) | ((vn & 31) << 5) | (rd & 31)) }

// --- 128-bit NEON SIMD ---
fn a64_vmov16b(vd: i64, vn: i64) {
    if vd == vn { return }
    a64_emit(0x4EA01C00 | ((vn & 31) << 16) | ((vn & 31) << 5) | (vd & 31))
}

fn a64_vand16b(vd: i64, vn: i64, vm: i64) { a64_emit(0x4E201C00 | ((vm & 31) << 16) | ((vn & 31) << 5) | (vd & 31)) }
fn a64_vorr16b(vd: i64, vn: i64, vm: i64) { a64_emit(0x4EA01C00 | ((vm & 31) << 16) | ((vn & 31) << 5) | (vd & 31)) }
fn a64_veor16b(vd: i64, vn: i64, vm: i64) { a64_emit(0x6E201C00 | ((vm & 31) << 16) | ((vn & 31) << 5) | (vd & 31)) }

// Integer vector ops (sz: 0=.16B, 1=.8H, 2=.4S, 3=.2D)
fn a64_vadd_int(sz: i64, vd: i64, vn: i64, vm: i64) { a64_emit(0x4E208400 | ((sz & 3) << 22) | ((vm & 31) << 16) | ((vn & 31) << 5) | (vd & 31)) }
fn a64_vsub_int(sz: i64, vd: i64, vn: i64, vm: i64) { a64_emit(0x6E208400 | ((sz & 3) << 22) | ((vm & 31) << 16) | ((vn & 31) << 5) | (vd & 31)) }
fn a64_vmul_int(sz: i64, vd: i64, vn: i64, vm: i64) { a64_emit(0x4E209C00 | ((sz & 3) << 22) | ((vm & 31) << 16) | ((vn & 31) << 5) | (vd & 31)) }

// Float vector ops (sz: 0=.4S, 1=.2D)
fn a64_vfadd(sz: i64, vd: i64, vn: i64, vm: i64) { a64_emit(0x4E20D400 | ((sz & 1) << 22) | ((vm & 31) << 16) | ((vn & 31) << 5) | (vd & 31)) }
fn a64_vfsub(sz: i64, vd: i64, vn: i64, vm: i64) { a64_emit(0x4EA0D400 | ((sz & 1) << 22) | ((vm & 31) << 16) | ((vn & 31) << 5) | (vd & 31)) }
fn a64_vfmul(sz: i64, vd: i64, vn: i64, vm: i64) { a64_emit(0x6E20DC00 | ((sz & 1) << 22) | ((vm & 31) << 16) | ((vn & 31) << 5) | (vd & 31)) }
fn a64_vfdiv(sz: i64, vd: i64, vn: i64, vm: i64) { a64_emit(0x6E20FC00 | ((sz & 1) << 22) | ((vm & 31) << 16) | ((vn & 31) << 5) | (vd & 31)) }
fn a64_vfsqrt(sz: i64, vd: i64, vn: i64)         { a64_emit(0x6EA1F800 | ((sz & 1) << 22) | ((vn & 31) << 5) | (vd & 31)) }
fn a64_vfmla(sz: i64, vd: i64, vn: i64, vm: i64) { a64_emit(0x4E20CC00 | ((sz & 1) << 22) | ((vm & 31) << 16) | ((vn & 31) << 5) | (vd & 31)) }

// 64-bit 2S FADD & pairwise/across reductions & EXT
fn a64_vfadd_2s(vd: i64, vn: i64, vm: i64)      { a64_emit(0x0E20D400 | ((vm & 31) << 16) | ((vn & 31) << 5) | (vd & 31)) }
fn a64_vfaddp_s(vd: i64, vn: i64)               { a64_emit(0x7E30D800 | ((vn & 31) << 5) | (vd & 31)) }
fn a64_vfaddp_d(vd: i64, vn: i64)               { a64_emit(0x7E70D800 | ((vn & 31) << 5) | (vd & 31)) }
fn a64_vext16b(vd: i64, vn: i64, vm: i64, imm4: i64) {
    a64_emit(0x6E000000 | ((vm & 31) << 16) | ((imm4 & 15) << 11) | ((vn & 31) << 5) | (vd & 31))
}

fn a64_vaddv_16b(vd: i64, vn: i64) { a64_emit(0x4E31B800 | ((vn & 31) << 5) | (vd & 31)) }
fn a64_vaddv_8b(vd: i64, vn: i64)  { a64_emit(0x0E31B800 | ((vn & 31) << 5) | (vd & 31)) }
fn a64_vaddv_4s(vd: i64, vn: i64)  { a64_emit(0x4EB1B800 | ((vn & 31) << 5) | (vd & 31)) }
fn a64_vaddp_2d(vd: i64, vn: i64)  { a64_emit(0x5EF1B800 | ((vn & 31) << 5) | (vd & 31)) }
fn a64_vcnt_8b(vd: i64, vn: i64)   { a64_emit(0x0E205800 | ((vn & 31) << 5) | (vd & 31)) }

// DUP / UMOV / SMOV / INS
fn a64_vdup_gpr(imm5: i64, vd: i64, rn: i64)       { a64_emit(0x4E000C00 | ((imm5 & 31) << 16) | ((rn & 31) << 5) | (vd & 31)) }
fn a64_vdup_vec_el0(imm5: i64, vd: i64, vn: i64)   { a64_emit(0x4E000400 | ((imm5 & 31) << 16) | ((vn & 31) << 5) | (vd & 31)) }
fn a64_vdup_scalar_s(vd: i64, vn: i64, lane: i64)  { a64_emit(0x5E000400 | ((((lane & 3) << 3) | 4) << 16) | ((vn & 31) << 5) | (vd & 31)) }
fn a64_vdup_scalar_d(vd: i64, vn: i64, lane: i64)  { a64_emit(0x5E000400 | ((((lane & 1) << 4) | 8) << 16) | ((vn & 31) << 5) | (vd & 31)) }

fn a64_umov_b(rd: i64, vn: i64, lane: i64) { a64_emit(0x0E003C00 | ((((lane & 15) << 1) | 1) << 16) | ((vn & 31) << 5) | (rd & 31)) }
fn a64_umov_s(rd: i64, vn: i64, lane: i64) { a64_emit(0x0E003C00 | ((((lane & 3) << 3) | 4) << 16) | ((vn & 31) << 5) | (rd & 31)) }
fn a64_umov_d(rd: i64, vn: i64, lane: i64) { a64_emit(0x4E003C00 | ((((lane & 1) << 4) | 8) << 16) | ((vn & 31) << 5) | (rd & 31)) }
fn a64_smov_s(rd: i64, vn: i64, lane: i64) { a64_emit(0x4E002C00 | ((((lane & 3) << 3) | 4) << 16) | ((vn & 31) << 5) | (rd & 31)) }

fn a64_ins_gpr_b(vd: i64, lane: i64, rn: i64) { a64_emit(0x4E001C00 | ((((lane & 15) << 1) | 1) << 16) | ((rn & 31) << 5) | (vd & 31)) }
fn a64_ins_gpr_s(vd: i64, lane: i64, rn: i64) { a64_emit(0x4E001C00 | ((((lane & 3) << 3) | 4) << 16) | ((rn & 31) << 5) | (vd & 31)) }
fn a64_ins_gpr_d(vd: i64, lane: i64, rn: i64) { a64_emit(0x4E001C00 | ((((lane & 1) << 4) | 8) << 16) | ((rn & 31) << 5) | (vd & 31)) }
fn a64_ins_el_s(vd: i64, lane: i64, vn: i64)  { a64_emit(0x6E000400 | ((((lane & 3) << 3) | 4) << 16) | ((vn & 31) << 5) | (vd & 31)) }
fn a64_ins_el_d(vd: i64, lane: i64, vn: i64)  { a64_emit(0x6E000400 | ((((lane & 1) << 4) | 8) << 16) | ((vn & 31) << 5) | (vd & 31)) }
