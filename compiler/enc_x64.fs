// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// FicshScript Compiler (ficshc) - Direct x86-64 Machine Code Encoder
// Emits raw x86-64 instructions directly into g_code: Buf.
// Covers: GPR 64/32/16/8-bit, SSE2 scalar f32/f64, 128-bit SSE2 SIMD,
//         RIP-relative addressing, and hardware inline asm instructions.

// Hardware GPR register indices
const REG_RAX = 0
const REG_RCX = 1
const REG_RDX = 2
const REG_RBX = 3
const REG_RSP = 4
const REG_RBP = 5
const REG_RSI = 6
const REG_RDI = 7
const REG_R8  = 8
const REG_R9  = 9
const REG_R10 = 10
const REG_R11 = 11
const REG_R12 = 12
const REG_R13 = 13
const REG_R14 = 14
const REG_R15 = 15

fn enc_rex(w: i64, r: i64, x: i64, b: i64) {
    let rex = 0x40 | ((w & 1) << 3) | ((r & 1) << 2) | ((x & 1) << 1) | (b & 1)
    if rex != 0x40 {
        buf_u8(&g_code, rex)
    }
}

fn enc_rex_always(w: i64, r: i64, x: i64, b: i64) {
    let rex = 0x40 | ((w & 1) << 3) | ((r & 1) << 2) | ((x & 1) << 1) | (b & 1)
    buf_u8(&g_code, rex)
}

fn enc_modrm(mod_bits: i64, reg: i64, rm: i64) {
    buf_u8(&g_code, ((mod_bits & 3) << 6) | ((reg & 7) << 3) | (rm & 7))
}

// Emit ModRM + optional SIB/disp for [base + disp] (reg = opcode ext or reg operand)
fn enc_mem_disp(reg: i64, base: i64, disp: i64) {
    let b3 = base & 7
    let need_sib = (b3 == 4) // RSP or R12
    if disp == 0 && b3 != 5 { // RBP/R13 need disp8=0
        enc_modrm(0, reg, b3)
        if need_sib { buf_u8(&g_code, 0x24) }
    } else if disp >= -128 && disp <= 127 {
        enc_modrm(1, reg, b3)
        if need_sib { buf_u8(&g_code, 0x24) }
        buf_u8(&g_code, disp & 0xFF)
    } else {
        enc_modrm(2, reg, b3)
        if need_sib { buf_u8(&g_code, 0x24) }
        buf_u32(&g_code, disp)
    }
}

// Emit ModRM + SIB + optional disp for [base + idx*scale + disp] (scale = 1, 2, 4, or 8)
fn enc_mem_sib(reg: i64, base: i64, idx: i64, scale: i64, disp: i64) {
    var ss: i64 = 0
    if scale == 2      { ss = 1 }
    else if scale == 4 { ss = 2 }
    else if scale == 8 { ss = 3 }
    let b3 = base & 7
    let i3 = idx & 7
    let sib = (ss << 6) | (i3 << 3) | b3
    if disp == 0 && b3 != 5 {
        enc_modrm(0, reg, 4)
        buf_u8(&g_code, sib)
    } else if disp >= -128 && disp <= 127 {
        enc_modrm(1, reg, 4)
        buf_u8(&g_code, sib)
        buf_u8(&g_code, disp & 0xFF)
    } else {
        enc_modrm(2, reg, 4)
        buf_u8(&g_code, sib)
        buf_u32(&g_code, disp)
    }
}

// --- Stack & Control Flow ---
fn enc_push(r: i64) {
    if r >= 8 { buf_u8(&g_code, 0x41) }
    buf_u8(&g_code, 0x50 + (r & 7))
}

fn enc_pop(r: i64) {
    if r >= 8 { buf_u8(&g_code, 0x41) }
    buf_u8(&g_code, 0x58 + (r & 7))
}

fn enc_ret()     { buf_u8(&g_code, 0xC3) }
fn enc_nop()     { buf_u8(&g_code, 0x90) }
fn enc_nop_pad(n_in: i64) {
    // 100% 2008+ baseline x86-64 multi-byte NOP sequences (max 3x 0x66 prefix + 0x90)
    var n = n_in
    while n >= 4 {
        buf_u8(&g_code, 0x66); buf_u8(&g_code, 0x66); buf_u8(&g_code, 0x66); buf_u8(&g_code, 0x90)
        n -= 4
    }
    if n == 3 {
        buf_u8(&g_code, 0x66); buf_u8(&g_code, 0x66); buf_u8(&g_code, 0x90)
    } else if n == 2 {
        buf_u8(&g_code, 0x66); buf_u8(&g_code, 0x90)
    } else if n == 1 {
        buf_u8(&g_code, 0x90)
    }
}
fn enc_syscall() { buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0x05) }
fn enc_int3()    { buf_u8(&g_code, 0xCC) }

// Short 2-byte relative jumps (rel8 in -128..127)
fn enc_jmp_rel8(rel: i64) {
    buf_u8(&g_code, 0xEB)
    buf_u8(&g_code, rel & 0xFF)
}

fn enc_jcc_rel8(cc: i64, rel: i64) {
    buf_u8(&g_code, 0x70 + (cc & 0xF))
    buf_u8(&g_code, rel & 0xFF)
}

// Returns code_off of the 4-byte rel32 patch site
fn enc_jmp_rel32() -> i64 {
    buf_u8(&g_code, 0xE9)
    let off = g_code.len
    buf_u32(&g_code, 0)
    return off
}

fn enc_jcc_rel32(cc: i64) -> i64 {
    buf_u8(&g_code, 0x0F)
    buf_u8(&g_code, 0x80 + (cc & 0xF))
    let off = g_code.len
    buf_u32(&g_code, 0)
    return off
}

fn enc_call_rel32() -> i64 {
    buf_u8(&g_code, 0xE8)
    let off = g_code.len
    buf_u32(&g_code, 0)
    return off
}

fn enc_call_reg(r: i64) {
    if r >= 8 { buf_u8(&g_code, 0x41) }
    buf_u8(&g_code, 0xFF)
    enc_modrm(3, 2, r)
}

// call [rip + disp32] (FF 15 <rel32>) - used for BOTH Linux .got AND Windows IAT
fn enc_call_rip_ind() -> i64 {
    buf_u8(&g_code, 0xFF)
    buf_u8(&g_code, 0x15)
    let off = g_code.len
    buf_u32(&g_code, 0)
    return off
}

// lea dst, [rip + disp32] -> returns patch site of disp32
fn enc_lea_rip(dst: i64) -> i64 {
    enc_rex_always(1, dst >> 3, 0, 0)
    buf_u8(&g_code, 0x8D)
    enc_modrm(0, dst, 5)
    let off = g_code.len
    buf_u32(&g_code, 0)
    return off
}

// mov dst, [rip + disp32] -> returns patch site of disp32
fn enc_mov_r64_rip(dst: i64) -> i64 {
    enc_rex_always(1, dst >> 3, 0, 0)
    buf_u8(&g_code, 0x8B)
    enc_modrm(0, dst, 5)
    let off = g_code.len
    buf_u32(&g_code, 0)
    return off
}

// sub dst, [rip + disp32] -> returns patch site of disp32
fn enc_sub_r64_rip(dst: i64) -> i64 {
    enc_rex_always(1, dst >> 3, 0, 0)
    buf_u8(&g_code, 0x2B)
    enc_modrm(0, dst, 5)
    let off = g_code.len
    buf_u32(&g_code, 0)
    return off
}

// cmp reg, [rip + disp32] -> returns patch site of disp32
fn enc_cmp_r64_rip(reg: i64) -> i64 {
    enc_rex_always(1, reg >> 3, 0, 0)
    buf_u8(&g_code, 0x3B)
    enc_modrm(0, reg, 5)
    let off = g_code.len
    buf_u32(&g_code, 0)
    return off
}

// --- GPR Moves & Immediates ---
fn enc_mov_rr(dst: i64, src: i64) {
    if dst == src { return }
    enc_rex_always(1, src >> 3, 0, dst >> 3)
    buf_u8(&g_code, 0x89)
    enc_modrm(3, src, dst)
}

fn enc_mov32_rr(dst: i64, src: i64) {
    enc_rex(0, src >> 3, 0, dst >> 3)
    buf_u8(&g_code, 0x89)
    enc_modrm(3, src, dst)
}

fn enc_mov_ri64(dst: i64, imm: i64) {
    if imm == 0 {
        // xor dst32, dst32 (zero-extends to 64-bit)
        enc_rex(0, dst >> 3, 0, dst >> 3)
        buf_u8(&g_code, 0x31)
        enc_modrm(3, dst, dst)
        return
    }
    if imm > 0 && imm <= 4294967295 {
        // mov dst32, imm32 (5-6 bytes, zero-extends to 64-bit)
        if dst >= 8 { buf_u8(&g_code, 0x41) }
        buf_u8(&g_code, 0xB8 + (dst & 7))
        buf_u32(&g_code, imm)
        return
    }
    if imm >= -2147483648 && imm <= 2147483647 {
        // mov dst64, sign-ext imm32 (7 bytes)
        enc_rex_always(1, 0, 0, dst >> 3)
        buf_u8(&g_code, 0xC7)
        enc_modrm(3, 0, dst)
        buf_u32(&g_code, imm)
        return
    }
    // movabs dst64, imm64 (10 bytes)
    enc_rex_always(1, 0, 0, dst >> 3)
    buf_u8(&g_code, 0xB8 + (dst & 7))
    buf_u64(&g_code, imm)
}

fn enc_lea_disp(dst: i64, base: i64, disp: i64) {
    enc_rex_always(1, dst >> 3, 0, base >> 3)
    buf_u8(&g_code, 0x8D)
    enc_mem_disp(dst, base, disp)
}

// 3-operand LEA: dst = base + idx*scale + disp (scale = 1, 2, 4, or 8; 100% baseline x86-64)
fn enc_lea_sib(dst: i64, base: i64, idx: i64, scale: i64, disp: i64) {
    enc_rex_always(1, dst >> 3, idx >> 3, base >> 3)
    buf_u8(&g_code, 0x8D)
    enc_mem_sib(dst, base, idx, scale, disp)
}

fn enc_lea32_sib(dst: i64, base: i64, idx: i64, scale: i64, disp: i64) {
    enc_rex(0, dst >> 3, idx >> 3, base >> 3)
    buf_u8(&g_code, 0x8D)
    enc_mem_sib(dst, base, idx, scale, disp)
}

// --- GPR Loads & Stores: [base + disp] ---
fn enc_load64(dst: i64, base: i64, disp: i64) {
    enc_rex_always(1, dst >> 3, 0, base >> 3)
    buf_u8(&g_code, 0x8B)
    enc_mem_disp(dst, base, disp)
}

fn enc_load32_u(dst: i64, base: i64, disp: i64) {
    enc_rex(0, dst >> 3, 0, base >> 3)
    buf_u8(&g_code, 0x8B)
    enc_mem_disp(dst, base, disp)
}

fn enc_load32_s(dst: i64, base: i64, disp: i64) {
    enc_rex_always(1, dst >> 3, 0, base >> 3)
    buf_u8(&g_code, 0x63)
    enc_mem_disp(dst, base, disp)
}

fn enc_load16_u(dst: i64, base: i64, disp: i64) {
    enc_rex(0, dst >> 3, 0, base >> 3)
    buf_u8(&g_code, 0x0F)
    buf_u8(&g_code, 0xB7)
    enc_mem_disp(dst, base, disp)
}

fn enc_load16_s(dst: i64, base: i64, disp: i64) {
    enc_rex_always(1, dst >> 3, 0, base >> 3)
    buf_u8(&g_code, 0x0F)
    buf_u8(&g_code, 0xBF)
    enc_mem_disp(dst, base, disp)
}

fn enc_load8_u(dst: i64, base: i64, disp: i64) {
    enc_rex(0, dst >> 3, 0, base >> 3)
    buf_u8(&g_code, 0x0F)
    buf_u8(&g_code, 0xB6)
    enc_mem_disp(dst, base, disp)
}

fn enc_load8_s(dst: i64, base: i64, disp: i64) {
    enc_rex_always(1, dst >> 3, 0, base >> 3)
    buf_u8(&g_code, 0x0F)
    buf_u8(&g_code, 0xBE)
    enc_mem_disp(dst, base, disp)
}

fn enc_store64(base: i64, disp: i64, src: i64) {
    enc_rex_always(1, src >> 3, 0, base >> 3)
    buf_u8(&g_code, 0x89)
    enc_mem_disp(src, base, disp)
}

fn enc_store32(base: i64, disp: i64, src: i64) {
    enc_rex(0, src >> 3, 0, base >> 3)
    buf_u8(&g_code, 0x89)
    enc_mem_disp(src, base, disp)
}

fn enc_store16(base: i64, disp: i64, src: i64) {
    buf_u8(&g_code, 0x66)
    enc_rex(0, src >> 3, 0, base >> 3)
    buf_u8(&g_code, 0x89)
    enc_mem_disp(src, base, disp)
}

fn enc_store8(base: i64, disp: i64, src: i64) {
    // Force REX if src is SPL/BPL/SIL/DIL (4..7) or high reg (8..15)
    if src >= 4 || base >= 8 {
        enc_rex_always(0, src >> 3, 0, base >> 3)
    }
    buf_u8(&g_code, 0x88)
    enc_mem_disp(src, base, disp)
}

// --- SIB Indexed GPR Loads & Stores: [base + idx*scale + disp] ---
fn enc_load64_sib(dst: i64, base: i64, idx: i64, scale: i64, disp: i64) {
    enc_rex_always(1, dst >> 3, idx >> 3, base >> 3)
    buf_u8(&g_code, 0x8B)
    enc_mem_sib(dst, base, idx, scale, disp)
}
fn enc_sub_r64_sib(dst: i64, base: i64, idx: i64, scale: i64, disp: i64) {
    enc_rex_always(1, dst >> 3, idx >> 3, base >> 3)
    buf_u8(&g_code, 0x2B)
    enc_mem_sib(dst, base, idx, scale, disp)
}
fn enc_load32_u_sib(dst: i64, base: i64, idx: i64, scale: i64, disp: i64) {
    enc_rex(0, dst >> 3, idx >> 3, base >> 3)
    buf_u8(&g_code, 0x8B)
    enc_mem_sib(dst, base, idx, scale, disp)
}
fn enc_load32_s_sib(dst: i64, base: i64, idx: i64, scale: i64, disp: i64) {
    enc_rex_always(1, dst >> 3, idx >> 3, base >> 3)
    buf_u8(&g_code, 0x63)
    enc_mem_sib(dst, base, idx, scale, disp)
}
fn enc_load16_u_sib(dst: i64, base: i64, idx: i64, scale: i64, disp: i64) {
    enc_rex(0, dst >> 3, idx >> 3, base >> 3)
    buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xB7)
    enc_mem_sib(dst, base, idx, scale, disp)
}
fn enc_load16_s_sib(dst: i64, base: i64, idx: i64, scale: i64, disp: i64) {
    enc_rex_always(1, dst >> 3, idx >> 3, base >> 3)
    buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xBF)
    enc_mem_sib(dst, base, idx, scale, disp)
}
fn enc_load8_u_sib(dst: i64, base: i64, idx: i64, scale: i64, disp: i64) {
    enc_rex(0, dst >> 3, idx >> 3, base >> 3)
    buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xB6)
    enc_mem_sib(dst, base, idx, scale, disp)
}
fn enc_load8_s_sib(dst: i64, base: i64, idx: i64, scale: i64, disp: i64) {
    enc_rex_always(1, dst >> 3, idx >> 3, base >> 3)
    buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xBE)
    enc_mem_sib(dst, base, idx, scale, disp)
}
fn enc_store64_sib(base: i64, idx: i64, scale: i64, disp: i64, src: i64) {
    enc_rex_always(1, src >> 3, idx >> 3, base >> 3)
    buf_u8(&g_code, 0x89)
    enc_mem_sib(src, base, idx, scale, disp)
}
fn enc_store32_sib(base: i64, idx: i64, scale: i64, disp: i64, src: i64) {
    enc_rex(0, src >> 3, idx >> 3, base >> 3)
    buf_u8(&g_code, 0x89)
    enc_mem_sib(src, base, idx, scale, disp)
}
fn enc_store16_sib(base: i64, idx: i64, scale: i64, disp: i64, src: i64) {
    buf_u8(&g_code, 0x66)
    enc_rex(0, src >> 3, idx >> 3, base >> 3)
    buf_u8(&g_code, 0x89)
    enc_mem_sib(src, base, idx, scale, disp)
}
fn enc_store8_sib(base: i64, idx: i64, scale: i64, disp: i64, src: i64) {
    if src >= 4 || base >= 8 || idx >= 8 {
        enc_rex_always(0, src >> 3, idx >> 3, base >> 3)
    }
    buf_u8(&g_code, 0x88)
    enc_mem_sib(src, base, idx, scale, disp)
}

// --- GPR ALU Operations ---
// Generic 32-bit reg-reg ALU (zero-extends to 64-bit, omits REX.W)
fn enc_alu32_rr(opcode: i64, dst: i64, src: i64) {
    enc_rex(0, src >> 3, 0, dst >> 3)
    buf_u8(&g_code, opcode)
    enc_modrm(3, src, dst)
}

// Generic 32-bit reg-imm ALU (zero-extends to 64-bit, omits REX.W)
fn enc_alu32_ri(ext: i64, dst: i64, imm: i64) {
    enc_rex(0, 0, 0, dst >> 3)
    if imm >= -128 && imm <= 127 {
        buf_u8(&g_code, 0x83)
        enc_modrm(3, ext, dst)
        buf_u8(&g_code, imm & 0xFF)
    } else {
        buf_u8(&g_code, 0x81)
        enc_modrm(3, ext, dst)
        buf_u32(&g_code, imm)
    }
}

fn enc_imul32_rr(dst: i64, src: i64) {
    enc_rex(0, dst >> 3, 0, src >> 3)
    buf_u8(&g_code, 0x0F)
    buf_u8(&g_code, 0xAF)
    enc_modrm(3, dst, src)
}

fn enc_imul32_rri(dst: i64, src: i64, imm: i64) {
    enc_rex(0, dst >> 3, 0, src >> 3)
    if imm >= -128 && imm <= 127 {
        buf_u8(&g_code, 0x6B)
        enc_modrm(3, dst, src)
        buf_u8(&g_code, imm & 0xFF)
    } else {
        buf_u8(&g_code, 0x69)
        enc_modrm(3, dst, src)
        buf_u32(&g_code, imm)
    }
}

fn enc_cdq() { buf_u8(&g_code, 0x99) }

fn enc_idiv32(src: i64) {
    enc_rex(0, 0, 0, src >> 3)
    buf_u8(&g_code, 0xF7)
    enc_modrm(3, 7, src)
}

fn enc_udiv32(src: i64) {
    enc_rex(0, 0, 0, src >> 3)
    buf_u8(&g_code, 0xF7)
    enc_modrm(3, 6, src)
}

fn enc_neg32(r: i64) {
    enc_rex(0, 0, 0, r >> 3)
    buf_u8(&g_code, 0xF7)
    enc_modrm(3, 3, r)
}

fn enc_not32(r: i64) {
    enc_rex(0, 0, 0, r >> 3)
    buf_u8(&g_code, 0xF7)
    enc_modrm(3, 2, r)
}

fn enc_shift32_cl(ext: i64, dst: i64) {
    enc_rex(0, 0, 0, dst >> 3)
    buf_u8(&g_code, 0xD3)
    enc_modrm(3, ext, dst)
}

fn enc_shift32_imm(ext: i64, dst: i64, amt: i64) {
    enc_rex(0, 0, 0, dst >> 3)
    buf_u8(&g_code, 0xC1)
    enc_modrm(3, ext, dst)
    buf_u8(&g_code, amt & 31)
}

// Generic 64-bit reg-reg ALU: op = 0x01(add), 0x29(sub), 0x21(and), 0x09(or), 0x31(xor), 0x39(cmp), 0x85(test)
fn enc_alu_rr(opcode: i64, dst: i64, src: i64) {
    enc_rex_always(1, src >> 3, 0, dst >> 3)
    buf_u8(&g_code, opcode)
    enc_modrm(3, src, dst)
}

// Generic 64-bit reg-imm ALU: ext = 0(add), 4(and), 1(or), 6(xor), 5(sub), 7(cmp)
fn enc_alu_ri(ext: i64, dst: i64, imm: i64) {
    enc_rex_always(1, 0, 0, dst >> 3)
    if imm >= -128 && imm <= 127 {
        buf_u8(&g_code, 0x83)
        enc_modrm(3, ext, dst)
        buf_u8(&g_code, imm & 0xFF)
    } else {
        buf_u8(&g_code, 0x81)
        enc_modrm(3, ext, dst)
        buf_u32(&g_code, imm)
    }
}

fn enc_imul_rr(dst: i64, src: i64) {
    enc_rex_always(1, dst >> 3, 0, src >> 3)
    buf_u8(&g_code, 0x0F)
    buf_u8(&g_code, 0xAF)
    enc_modrm(3, dst, src)
}

// Unsigned 64x64 -> 128-bit mul (rdx:rax = rax * src; sets CF=OF=1 iff rdx != 0)
fn enc_mul_r(src: i64) {
    enc_rex_always(1, 0, 0, src >> 3)
    buf_u8(&g_code, 0xF7)
    enc_modrm(3, 4, src)
}

fn enc_imul_rri(dst: i64, src: i64, imm: i64) {
    enc_rex_always(1, dst >> 3, 0, src >> 3)
    if imm >= -128 && imm <= 127 {
        buf_u8(&g_code, 0x6B)
        enc_modrm(3, dst, src)
        buf_u8(&g_code, imm & 0xFF)
    } else {
        buf_u8(&g_code, 0x69)
        enc_modrm(3, dst, src)
        buf_u32(&g_code, imm)
    }
}

fn enc_cqo() { buf_u8(&g_code, 0x48); buf_u8(&g_code, 0x99) }

fn enc_idiv(src: i64) {
    enc_rex_always(1, 0, 0, src >> 3)
    buf_u8(&g_code, 0xF7)
    enc_modrm(3, 7, src)
}

fn enc_udiv(src: i64) {
    enc_rex_always(1, 0, 0, src >> 3)
    buf_u8(&g_code, 0xF7)
    enc_modrm(3, 6, src)
}

fn enc_umul128(src: i64) {
    enc_rex_always(1, 0, 0, src >> 3)
    buf_u8(&g_code, 0xF7)
    enc_modrm(3, 4, src)
}

fn enc_smul128(src: i64) {
    enc_rex_always(1, 0, 0, src >> 3)
    buf_u8(&g_code, 0xF7)
    enc_modrm(3, 5, src)
}

fn enc_neg(r: i64) {
    enc_rex_always(1, 0, 0, r >> 3)
    buf_u8(&g_code, 0xF7)
    enc_modrm(3, 3, r)
}

fn enc_not(r: i64) {
    enc_rex_always(1, 0, 0, r >> 3)
    buf_u8(&g_code, 0xF7)
    enc_modrm(3, 2, r)
}

// Shift dst by CL: ext = 4(shl), 5(shr), 7(sar)
fn enc_shift_cl(ext: i64, dst: i64) {
    enc_rex_always(1, 0, 0, dst >> 3)
    buf_u8(&g_code, 0xD3)
    enc_modrm(3, ext, dst)
}

fn enc_shift_imm(ext: i64, dst: i64, amt: i64) {
    enc_rex_always(1, 0, 0, dst >> 3)
    buf_u8(&g_code, 0xC1)
    enc_modrm(3, ext, dst)
    buf_u8(&g_code, amt & 63)
}

// cmovcc r64, r64 (100% baseline x86-64: REX.W 0F 40+cc /r)
fn enc_cmovcc(cc: i64, dst: i64, src: i64) {
    enc_rex_always(1, dst >> 3, 0, src >> 3)
    buf_u8(&g_code, 0x0F)
    buf_u8(&g_code, 0x40 + (cc & 0xF))
    enc_modrm(3, dst, src)
}

// setcc r8 (byte only, no zero-ext)
fn enc_setcc_r8(cc: i64, dst: i64) {
    if dst >= 4 { enc_rex_always(0, 0, 0, dst >> 3) }
    buf_u8(&g_code, 0x0F)
    buf_u8(&g_code, 0x90 + (cc & 0xF))
    enc_modrm(3, 0, dst)
}

// setcc r8 + movzx r32, r8
fn enc_setcc_zext(cc: i64, dst: i64) {
    if dst >= 4 { enc_rex_always(0, 0, 0, dst >> 3) }
    buf_u8(&g_code, 0x0F)
    buf_u8(&g_code, 0x90 + (cc & 0xF))
    enc_modrm(3, 0, dst)
    // movzx dst32, dst8
    if dst >= 4 { enc_rex_always(0, dst >> 3, 0, dst >> 3) }
    buf_u8(&g_code, 0x0F)
    buf_u8(&g_code, 0xB6)
    enc_modrm(3, dst, dst)
}

// Narrowing sign/zero extend reg -> reg
fn enc_zext8(dst: i64, src: i64) {
    if dst >= 8 || src >= 4 { enc_rex_always(0, dst >> 3, 0, src >> 3) }
    buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xB6); enc_modrm(3, dst, src)
}
fn enc_sext8(dst: i64, src: i64) {
    enc_rex_always(1, dst >> 3, 0, src >> 3)
    buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xBE); enc_modrm(3, dst, src)
}
fn enc_zext16(dst: i64, src: i64) {
    enc_rex(0, dst >> 3, 0, src >> 3)
    buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xB7); enc_modrm(3, dst, src)
}
fn enc_sext16(dst: i64, src: i64) {
    enc_rex_always(1, dst >> 3, 0, src >> 3)
    buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xBF); enc_modrm(3, dst, src)
}
fn enc_sext32(dst: i64, src: i64) {
    enc_rex_always(1, dst >> 3, 0, src >> 3)
    buf_u8(&g_code, 0x63); enc_modrm(3, dst, src)
}

// --- SSE2 Scalar Float (f32 / f64) & 128-bit SIMD Encodings ---
// Prefix helper for SSE: 0xF3 (ss), 0xF2 (sd), 0x66 (pd/i128), 0 (ps)
fn enc_sse_rr(prefix: i64, op: i64, dst: i64, src: i64) {
    if prefix != 0 { buf_u8(&g_code, prefix) }
    enc_rex(0, dst >> 3, 0, src >> 3)
    buf_u8(&g_code, 0x0F)
    buf_u8(&g_code, op)
    enc_modrm(3, dst, src)
}

fn enc_sse_mem(prefix: i64, op: i64, xmm: i64, base: i64, disp: i64) {
    if prefix != 0 { buf_u8(&g_code, prefix) }
    enc_rex(0, xmm >> 3, 0, base >> 3)
    buf_u8(&g_code, 0x0F)
    buf_u8(&g_code, op)
    enc_mem_disp(xmm, base, disp)
}

fn enc_movaps_rr(dst: i64, src: i64) {
    if dst == src { return }
    enc_sse_rr(0, 0x28, dst, src)
}

// Load/Store f32 (movss), f64 (movsd), 128-bit SIMD (movups - safe unaligned & fast on modern x64)
fn enc_load_f32(xmm: i64, base: i64, disp: i64)  { enc_sse_mem(0xF3, 0x10, xmm, base, disp) }
fn enc_store_f32(base: i64, disp: i64, xmm: i64) { enc_sse_mem(0xF3, 0x11, xmm, base, disp) }
fn enc_load_f64(xmm: i64, base: i64, disp: i64)  { enc_sse_mem(0xF2, 0x10, xmm, base, disp) }
fn enc_store_f64(base: i64, disp: i64, xmm: i64) { enc_sse_mem(0xF2, 0x11, xmm, base, disp) }
fn enc_load_v128(xmm: i64, base: i64, disp: i64) { enc_sse_mem(0, 0x10, xmm, base, disp) }
fn enc_store_v128(base: i64, disp: i64, xmm: i64){ enc_sse_mem(0, 0x11, xmm, base, disp) }

fn enc_sse_sib(prefix_op: i64, xmm: i64, base: i64, idx: i64, scale: i64, disp: i64) {
    let prefix = (prefix_op >> 8) & 0xFF
    let op = prefix_op & 0xFF
    if prefix != 0 { buf_u8(&g_code, prefix) }
    enc_rex(0, xmm >> 3, idx >> 3, base >> 3)
    buf_u8(&g_code, 0x0F)
    buf_u8(&g_code, op)
    enc_mem_sib(xmm, base, idx, scale, disp)
}
fn enc_load_f32_sib(xmm: i64, base: i64, idx: i64, scale: i64, disp: i64)  { enc_sse_sib(0xF310, xmm, base, idx, scale, disp) }
fn enc_store_f32_sib(base: i64, idx: i64, scale: i64, disp: i64, xmm: i64) { enc_sse_sib(0xF311, xmm, base, idx, scale, disp) }
fn enc_load_f64_sib(xmm: i64, base: i64, idx: i64, scale: i64, disp: i64)  { enc_sse_sib(0xF210, xmm, base, idx, scale, disp) }
fn enc_store_f64_sib(base: i64, idx: i64, scale: i64, disp: i64, xmm: i64) { enc_sse_sib(0xF211, xmm, base, idx, scale, disp) }
fn enc_load_v128_sib(xmm: i64, base: i64, idx: i64, scale: i64, disp: i64) { enc_sse_sib(0x0010, xmm, base, idx, scale, disp) }
fn enc_store_v128_sib(base: i64, idx: i64, scale: i64, disp: i64, xmm: i64){ enc_sse_sib(0x0011, xmm, base, idx, scale, disp) }

// movd/movq between GPR and XMM
fn enc_movd_xmm_gpr(xmm: i64, gpr: i64) {
    buf_u8(&g_code, 0x66)
    enc_rex(0, xmm >> 3, 0, gpr >> 3)
    buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0x6E)
    enc_modrm(3, xmm, gpr)
}

fn enc_movd_gpr_xmm(gpr: i64, xmm: i64) {
    buf_u8(&g_code, 0x66)
    enc_rex(0, xmm >> 3, 0, gpr >> 3)
    buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0x7E)
    enc_modrm(3, xmm, gpr)
}

fn enc_movq_xmm_gpr(xmm: i64, gpr: i64) {
    buf_u8(&g_code, 0x66)
    enc_rex_always(1, xmm >> 3, 0, gpr >> 3)
    buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0x6E)
    enc_modrm(3, xmm, gpr)
}

fn enc_movq_gpr_xmm(gpr: i64, xmm: i64) {
    buf_u8(&g_code, 0x66)
    enc_rex_always(1, xmm >> 3, 0, gpr >> 3)
    buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0x7E)
    enc_modrm(3, xmm, gpr)
}

// Conversions: int64 <-> f32/f64, f32 <-> f64
fn enc_cvtsi2ss(xmm: i64, gpr: i64) {
    buf_u8(&g_code, 0xF3)
    enc_rex_always(1, xmm >> 3, 0, gpr >> 3)
    buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0x2A); enc_modrm(3, xmm, gpr)
}
fn enc_cvtsi2sd(xmm: i64, gpr: i64) {
    buf_u8(&g_code, 0xF2)
    enc_rex_always(1, xmm >> 3, 0, gpr >> 3)
    buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0x2A); enc_modrm(3, xmm, gpr)
}
fn enc_cvttss2si(gpr: i64, xmm: i64) {
    buf_u8(&g_code, 0xF3)
    enc_rex_always(1, gpr >> 3, 0, xmm >> 3)
    buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0x2C); enc_modrm(3, gpr, xmm)
}
fn enc_cvttsd2si(gpr: i64, xmm: i64) {
    buf_u8(&g_code, 0xF2)
    enc_rex_always(1, gpr >> 3, 0, xmm >> 3)
    buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0x2C); enc_modrm(3, gpr, xmm)
}
fn enc_cvtss2sd(dst: i64, src: i64) { enc_sse_rr(0xF3, 0x5A, dst, src) }
fn enc_cvtsd2ss(dst: i64, src: i64) { enc_sse_rr(0xF2, 0x5A, dst, src) }

// shufps dst, src, imm8 (0F C6 /r ib)
fn enc_shufps(dst: i64, src: i64, imm8: i64) {
    enc_sse_rr(0, 0xC6, dst, src)
    buf_u8(&g_code, imm8 & 0xFF)
}

// pshufd dst, src, imm8 (66 0F 70 /r ib)
fn enc_pshufd(dst: i64, src: i64, imm8: i64) {
    enc_sse_rr(0x66, 0x70, dst, src)
    buf_u8(&g_code, imm8 & 0xFF)
}

// pmuludq dst, src (SSE2 baseline: 66 0F F4 /r)
fn enc_pmuludq(dst: i64, src: i64) { enc_sse_rr(0x66, 0xF4, dst, src) }

// pmulld dst, src (SSE4.1 x86-64-v2+: 66 0F 38 40 /r)
fn enc_pmulld(dst: i64, src: i64) {
    buf_u8(&g_code, 0x66)
    enc_rex(0, dst >> 3, 0, src >> 3)
    buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0x38); buf_u8(&g_code, 0x40)
    enc_modrm(3, dst, src)
}

// VEX 3-byte FMA3 (x86-64-v3+): vfmadd213{ps,pd,ss,sd} dst, src1, src2 -> dst = dst*src1 + src2
// op = 0xA8 (ps/pd) or 0xA9 (ss/sd); w = 0 (32-bit float) or 1 (64-bit double)
fn enc_vex_fma213(op: i64, w: i64, dst: i64, src1: i64, src2: i64) {
    // 3-byte VEX: C4 [R X B m-mmmm] [W vvvv L pp] opcode ModRM
    // m-mmmm = 0x02 (0F 38), pp = 0x01 (66), L = 0 (128-bit XMM)
    let r_inv = 1 - ((dst >> 3) & 1)
    let b_inv = 1 - ((src2 >> 3) & 1)
    let b1 = (r_inv << 7) | (1 << 6) | (b_inv << 5) | 0x02
    let vvvv = (~src1) & 0xF
    let b2 = ((w & 1) << 7) | (vvvv << 3) | 0x01
    buf_u8(&g_code, 0xC4)
    buf_u8(&g_code, b1)
    buf_u8(&g_code, b2)
    buf_u8(&g_code, op)
    enc_modrm(3, dst, src2)
}

// movhlps dst, src (0F 12 /r) - moves high 64 bits of src to low 64 bits of dst
fn enc_movhlps(dst: i64, src: i64) { enc_sse_rr(0, 0x12, dst, src) }

// unpcklpd dst, src (66 0F 14 /r) - splats low f64 of src into both lanes of dst
fn enc_unpcklpd(dst: i64, src: i64) { enc_sse_rr(0x66, 0x14, dst, src) }

// --- Opt-In 256-bit AVX2 / FMA3 YMM Encoders (x86-64-v3 / native AVX2 ONLY) ---
// 3-byte VEX 256-bit reg-reg-reg: m_pp = (mmmmm << 4) | pp; dst = reg, src1 = vvvv, src2 = rm
fn enc_vex256_rrr(m_pp: i64, op: i64, dst: i64, src1: i64, src2: i64) {
    let m = (m_pp >> 4) & 0x1F
    let pp = m_pp & 3
    let r_inv = 1 - ((dst >> 3) & 1)
    let b_inv = 1 - ((src2 >> 3) & 1)
    let b1 = (r_inv << 7) | (1 << 6) | (b_inv << 5) | m
    let vvvv = (~src1) & 0xF
    let b2 = (vvvv << 3) | 0x04 | pp // L = 1 (256-bit), W = 0
    buf_u8(&g_code, 0xC4)
    buf_u8(&g_code, b1)
    buf_u8(&g_code, b2)
    buf_u8(&g_code, op)
    enc_modrm(3, dst, src2)
}

fn enc_vmovaps256_rr(dst: i64, src: i64) {
    if dst == src { return }
    enc_vex256_rrr(0x10, 0x28, dst, 0, src)
}

fn enc_load_v256(ymm: i64, base: i64, disp: i64) {
    let r_inv = 1 - ((ymm >> 3) & 1)
    let b_inv = 1 - ((base >> 3) & 1)
    buf_u8(&g_code, 0xC4)
    buf_u8(&g_code, (r_inv << 7) | (1 << 6) | (b_inv << 5) | 1)
    buf_u8(&g_code, 0x7C) // vvvv=1111 (0), L=1, pp=0
    buf_u8(&g_code, 0x10)
    enc_mem_disp(ymm, base, disp)
}

fn enc_store_v256(base: i64, disp: i64, ymm: i64) {
    let r_inv = 1 - ((ymm >> 3) & 1)
    let b_inv = 1 - ((base >> 3) & 1)
    buf_u8(&g_code, 0xC4)
    buf_u8(&g_code, (r_inv << 7) | (1 << 6) | (b_inv << 5) | 1)
    buf_u8(&g_code, 0x7C)
    buf_u8(&g_code, 0x11)
    enc_mem_disp(ymm, base, disp)
}

fn enc_load_v256_sib(ymm: i64, base: i64, idx: i64, scale: i64, disp: i64) {
    let r_inv = 1 - ((ymm >> 3) & 1)
    let x_inv = 1 - ((idx >> 3) & 1)
    let b_inv = 1 - ((base >> 3) & 1)
    buf_u8(&g_code, 0xC4)
    buf_u8(&g_code, (r_inv << 7) | (x_inv << 6) | (b_inv << 5) | 1)
    buf_u8(&g_code, 0x7C)
    buf_u8(&g_code, 0x10)
    enc_mem_sib(ymm, base, idx, scale, disp)
}

fn enc_store_v256_sib(base: i64, idx: i64, scale: i64, disp: i64, ymm: i64) {
    let r_inv = 1 - ((ymm >> 3) & 1)
    let x_inv = 1 - ((idx >> 3) & 1)
    let b_inv = 1 - ((base >> 3) & 1)
    buf_u8(&g_code, 0xC4)
    buf_u8(&g_code, (r_inv << 7) | (x_inv << 6) | (b_inv << 5) | 1)
    buf_u8(&g_code, 0x7C)
    buf_u8(&g_code, 0x11)
    enc_mem_sib(ymm, base, idx, scale, disp)
}

// vextractf128 xmm_dst, ymm_src, imm8 (0F 3A 19 /r ib, reg=src, rm=dst)
fn enc_vextractf128(dst_xmm: i64, src_ymm: i64, imm8: i64) {
    enc_vex256_rrr(0x31, 0x19, src_ymm, 0, dst_xmm)
    buf_u8(&g_code, imm8 & 1)
}

// vzeroupper (C5 F8 77) - clean YMM upper half before SSE transitions/calls/ret
fn enc_vzeroupper() {
    buf_u8(&g_code, 0xC5); buf_u8(&g_code, 0xF8); buf_u8(&g_code, 0x77)
}

// --- 2008+ Baseline x86-64 Atomic Encoders (8 / 16 / 32 / 64-bit) ---
// xchg [base], reg (implicit hardware LOCK on memory operands)
fn enc_xchg_mr(sz: i64, base: i64, reg: i64) {
    if sz == 1 {
        if reg >= 4 || base >= 8 { enc_rex_always(0, reg >> 3, 0, base >> 3) }
        buf_u8(&g_code, 0x86)
        enc_mem_disp(reg, base, 0)
    } else if sz == 2 {
        buf_u8(&g_code, 0x66)
        enc_rex(0, reg >> 3, 0, base >> 3)
        buf_u8(&g_code, 0x87)
        enc_mem_disp(reg, base, 0)
    } else if sz == 4 {
        enc_rex(0, reg >> 3, 0, base >> 3)
        buf_u8(&g_code, 0x87)
        enc_mem_disp(reg, base, 0)
    } else {
        enc_rex_always(1, reg >> 3, 0, base >> 3)
        buf_u8(&g_code, 0x87)
        enc_mem_disp(reg, base, 0)
    }
}

// lock xadd [base], reg (atomically adds reg to [base] and places old [base] into reg)
fn enc_lock_xadd_mr(sz: i64, base: i64, reg: i64) {
    buf_u8(&g_code, 0xF0) // LOCK
    if sz == 1 {
        if reg >= 4 || base >= 8 { enc_rex_always(0, reg >> 3, 0, base >> 3) }
        buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xC0)
        enc_mem_disp(reg, base, 0)
    } else if sz == 2 {
        buf_u8(&g_code, 0x66)
        enc_rex(0, reg >> 3, 0, base >> 3)
        buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xC1)
        enc_mem_disp(reg, base, 0)
    } else if sz == 4 {
        enc_rex(0, reg >> 3, 0, base >> 3)
        buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xC1)
        enc_mem_disp(reg, base, 0)
    } else {
        enc_rex_always(1, reg >> 3, 0, base >> 3)
        buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xC1)
        enc_mem_disp(reg, base, 0)
    }
}

// lock cmpxchg [base], reg (compares [base] with AL/AX/EAX/RAX; if eq stores reg, else loads [base] -> RAX)
fn enc_lock_cmpxchg_mr(sz: i64, base: i64, reg: i64) {
    buf_u8(&g_code, 0xF0) // LOCK
    if sz == 1 {
        if reg >= 4 || base >= 8 { enc_rex_always(0, reg >> 3, 0, base >> 3) }
        buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xB0)
        enc_mem_disp(reg, base, 0)
    } else if sz == 2 {
        buf_u8(&g_code, 0x66)
        enc_rex(0, reg >> 3, 0, base >> 3)
        buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xB1)
        enc_mem_disp(reg, base, 0)
    } else if sz == 4 {
        enc_rex(0, reg >> 3, 0, base >> 3)
        buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xB1)
        enc_mem_disp(reg, base, 0)
    } else {
        enc_rex_always(1, reg >> 3, 0, base >> 3)
        buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xB1)
        enc_mem_disp(reg, base, 0)
    }
}

// mfence (0F AE F0, baseline SSE2)
fn enc_mfence() {
    buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xAE); buf_u8(&g_code, 0xF0)
}
