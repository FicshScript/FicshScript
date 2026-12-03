// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// FicshScript Compiler (ficshc) - Dual-ABI x86-64 Backend & Linear-Scan RegAlloc
// Supports BOTH:
//   - System V AMD64 ABI (Linux x86-64)
//   - Microsoft x64 ABI  (Windows x86-64, with 32B shadow space + __chkstk)

fn effective_abi(abi: i64) -> i64 {
    if abi == AbiKind.SysV  { return AbiKind.SysV }
    if abi == AbiKind.Win64 { return AbiKind.Win64 }
    if g_target_os == OS_WINDOWS { return AbiKind.Win64 }
    return AbiKind.SysV
}

// --- Linear-Scan Register Allocation for Function fi (via shared ra_core.fs TargetRADesc) ---
fn ra_allocate_fn(fi: i64) {
    let sstart = g_funcs[fi].slot_start
    let is_win = (effective_abi(g_funcs[fi].abi) == AbiKind.Win64)

    var desc: TargetRADesc
    mem_zero((&desc) as *u8, sizeof(TargetRADesc))
    desc.is_arm64 = 0
    if is_win { desc.is_win = 1 }
    if agg_uses_sret(g_funcs[fi].ret_tid, is_win) { desc.uses_sret = 1 }
    desc.imm_fold_mode = 0
    desc.frame_positive_offs = 0

    // GPR callee-saved pool: RBX(3), R12..R15 [+ RSI, RDI on Win64]
    desc.gpr_cs[0] = REG_RBX
    desc.gpr_cs[1] = REG_R12
    desc.gpr_cs[2] = REG_R13
    desc.gpr_cs[3] = REG_R14
    desc.gpr_cs[4] = REG_R15
    desc.gpr_cs_cnt = 5
    if is_win {
        desc.gpr_cs[5] = REG_RSI
        desc.gpr_cs[6] = REG_RDI
        desc.gpr_cs_cnt = 7
    }

    // Safe caller-saved pool for non-call-crossing parameter home_vregs
    var has_agg_param: bool = false
    var init_ic: i64 = 0
    if desc.uses_sret != 0 { init_ic = 1 }
    var pscan: i64 = 0
    while pscan < g_funcs[fi].param_cnt {
        let ptid = g_all_slots[sstart + pscan].type_id
        if type_is_aggregate(ptid) { has_agg_param = true }
        else if is_win { init_ic += 1 }
        else if !type_is_xmm(ptid) { init_ic += 1 }
        pscan += 1
    }
    if !has_agg_param {
        if (!is_win && init_ic <= 4) || (is_win && init_ic <= 2) {
            desc.param_tmp[desc.param_tmp_cnt] = REG_R8; desc.param_tmp_cnt += 1
        }
        if (!is_win && init_ic <= 5) || (is_win && init_ic <= 3) {
            desc.param_tmp[desc.param_tmp_cnt] = REG_R9; desc.param_tmp_cnt += 1
        }
        desc.param_tmp[desc.param_tmp_cnt] = REG_R10; desc.param_tmp_cnt += 1
    }

    // GPR caller-saved pool: R8, R9, R10 [+ RSI, RDI on SysV]
    desc.gpr_tmp[0] = REG_R8
    desc.gpr_tmp[1] = REG_R9
    desc.gpr_tmp[2] = REG_R10
    desc.gpr_tmp_cnt = 3
    if !is_win {
        desc.gpr_tmp[3] = REG_RSI
        desc.gpr_tmp[4] = REG_RDI
        desc.gpr_tmp_cnt = 5
    }

    // XMM/YMM pools
    if is_win {
        desc.callee_fp_saves_v128 = 1 // Win64 saves low 128b of XMM6..15 (never 256b YMM)
        desc.callee_fp_saves_v256 = 0
        var xr: i64 = 6
        while xr <= 15 {
            desc.fp_cs[desc.fp_cs_cnt] = xr
            desc.fp_cs_cnt += 1
            xr += 1
        }
        xr = 3
        while xr <= 5 {
            desc.fp_tmp[desc.fp_tmp_cnt] = xr
            desc.fp_tmp_cnt += 1
            xr += 1
        }
    } else {
        desc.callee_fp_saves_v128 = 0
        desc.callee_fp_saves_v256 = 0
        var xr: i64 = 3
        while xr <= 15 {
            desc.fp_tmp[desc.fp_tmp_cnt] = xr
            desc.fp_tmp_cnt += 1
            xr += 1
        }
        xr = 8
        while xr <= 15 {
            desc.fp_param_tmp[desc.fp_param_tmp_cnt] = xr
            desc.fp_param_tmp_cnt += 1
            xr += 1
        }
    }

    ra_allocate_fn_desc(fi, &desc)
}

// --- Load / Store Virtual Registers to Scratch Hardware Registers ---
fn load_gpr(v: i64, scratch: i64) -> i64 {
    let hr = g_ra_reg[v]
    if hr >= 0 {
        return hr
    }
    enc_load64(scratch, REG_RBP, g_ra_spill[v])
    return scratch
}

fn load_gpr_into(v: i64, dst_reg: i64) {
    let hr = g_ra_reg[v]
    if hr >= 0 {
        enc_mov_rr(dst_reg, hr)
    } else {
        enc_load64(dst_reg, REG_RBP, g_ra_spill[v])
    }
}

fn store_gpr_from(v: i64, src_reg: i64) {
    if v < 0 { return }
    let hr = g_ra_reg[v]
    if hr >= 0 {
        enc_mov_rr(hr, src_reg)
    } else {
        enc_store64(REG_RBP, g_ra_spill[v], src_reg)
    }
}

fn enc_normalize_narrow_rr(dst: i64, src: i64, tid: i64) -> bool {
    let dk = g_types[tid].kind
    if dk == TypeKind.U8 || dk == TypeKind.Bool { enc_zext8(dst, src); return true }
    if dk == TypeKind.I8  { enc_sext8(dst, src); return true }
    if dk == TypeKind.U16 { enc_zext16(dst, src); return true }
    if dk == TypeKind.I16 { enc_sext16(dst, src); return true }
    if dk == TypeKind.U32 { enc_mov32_rr(dst, src); return true }
    if dk == TypeKind.I32 { enc_sext32(dst, src); return true }
    return false
}

fn normalize_narrow_gpr(reg: i64, tid: i64) {
    enc_normalize_narrow_rr(reg, reg, tid)
}

fn store_gpr_from_normalized(v: i64, src_reg: i64, tid: i64) {
    if v < 0 { return }
    let hr = g_ra_reg[v]
    if hr >= 0 {
        if !enc_normalize_narrow_rr(hr, src_reg, tid) {
            enc_mov_rr(hr, src_reg)
        }
    } else {
        if enc_normalize_narrow_rr(REG_RAX, src_reg, tid) {
            enc_store64(REG_RBP, g_ra_spill[v], REG_RAX)
        } else {
            enc_store64(REG_RBP, g_ra_spill[v], src_reg)
        }
    }
}

fn load_param_stack_gpr(dst_reg: i64, base: i64, off: i64, ptid: i64) {
    let dk = g_types[ptid].kind
    if dk == TypeKind.I8                         { enc_load8_s(dst_reg, base, off) }
    else if dk == TypeKind.U8 || dk == TypeKind.Bool { enc_load8_u(dst_reg, base, off) }
    else if dk == TypeKind.I16                   { enc_load16_s(dst_reg, base, off) }
    else if dk == TypeKind.U16                   { enc_load16_u(dst_reg, base, off) }
    else if dk == TypeKind.I32                   { enc_load32_s(dst_reg, base, off) }
    else if dk == TypeKind.U32                   { enc_load32_u(dst_reg, base, off) }
    else                                         { enc_load64(dst_reg, base, off) }
}

fn load_xmm(v: i64, scratch: i64) -> i64 {
    let hr = g_ra_reg[v]
    if hr >= 0 {
        return hr
    }
    if type_is_avx2(g_ra_tid[v]) {
        enc_load_v256(scratch, REG_RBP, g_ra_spill[v])
    } else {
        enc_load_v128(scratch, REG_RBP, g_ra_spill[v])
    }
    return scratch
}

fn load_xmm_into(v: i64, dst_xmm: i64) {
    let hr = g_ra_reg[v]
    if hr >= 0 {
        if type_is_avx2(g_ra_tid[v]) { enc_vmovaps256_rr(dst_xmm, hr) }
        else                         { enc_movaps_rr(dst_xmm, hr) }
    } else {
        if type_is_avx2(g_ra_tid[v]) { enc_load_v256(dst_xmm, REG_RBP, g_ra_spill[v]) }
        else                         { enc_load_v128(dst_xmm, REG_RBP, g_ra_spill[v]) }
    }
}

fn store_xmm_from(v: i64, src_xmm: i64) {
    if v < 0 { return }
    let hr = g_ra_reg[v]
    if hr >= 0 {
        if type_is_avx2(g_ra_tid[v]) { enc_vmovaps256_rr(hr, src_xmm) }
        else                         { enc_movaps_rr(hr, src_xmm) }
    } else {
        if type_is_avx2(g_ra_tid[v]) { enc_store_v256(REG_RBP, g_ra_spill[v], src_xmm) }
        else                         { enc_store_v128(REG_RBP, g_ra_spill[v], src_xmm) }
    }
}

// Emit typed load from [addr_reg + disp] directly into dst vreg's register
fn emit_typed_load(dst_v: i64, addr_reg: i64, disp: i64, tid: i64) {
    let k = g_types[tid].kind
    if k == TypeKind.F32 || k == TypeKind.F64 || type_is_simd(tid) {
        var out_x: i64 = 0
        if dst_v >= 0 && g_ra_reg[dst_v] >= 0 { out_x = g_ra_reg[dst_v] }
        if k == TypeKind.F32      { enc_load_f32(out_x, addr_reg, disp) }
        else if k == TypeKind.F64 { enc_load_f64(out_x, addr_reg, disp) }
        else if type_is_avx2(tid) { enc_load_v256(out_x, addr_reg, disp) }
        else                      { enc_load_v128(out_x, addr_reg, disp) }
        if dst_v >= 0 && g_ra_reg[dst_v] < 0 { store_xmm_from(dst_v, out_x) }
        return
    }
    var out_r = REG_RAX
    if dst_v >= 0 && g_ra_reg[dst_v] >= 0 { out_r = g_ra_reg[dst_v] }
    if k == TypeKind.I8       { enc_load8_s(out_r, addr_reg, disp) }
    else if k == TypeKind.U8 || k == TypeKind.Bool { enc_load8_u(out_r, addr_reg, disp) }
    else if k == TypeKind.I16 { enc_load16_s(out_r, addr_reg, disp) }
    else if k == TypeKind.U16 { enc_load16_u(out_r, addr_reg, disp) }
    else if k == TypeKind.I32 { enc_load32_s(out_r, addr_reg, disp) }
    else if k == TypeKind.U32 { enc_load32_u(out_r, addr_reg, disp) }
    else                      { enc_load64(out_r, addr_reg, disp) }
    if dst_v >= 0 && g_ra_reg[dst_v] < 0 {
        store_gpr_from(dst_v, out_r)
    }
}

// Emit typed store of val_v into [addr_reg + disp]
fn emit_typed_store(addr_reg: i64, disp: i64, val_v: i64, tid: i64) {
    let k = g_types[tid].kind
    if k == TypeKind.F32 {
        let xr = load_xmm(val_v, 0)
        enc_store_f32(addr_reg, disp, xr)
        return
    }
    if k == TypeKind.F64 {
        let xr = load_xmm(val_v, 0)
        enc_store_f64(addr_reg, disp, xr)
        return
    }
    if type_is_avx2(tid) {
        let yr = load_xmm(val_v, 0)
        enc_store_v256(addr_reg, disp, yr)
        return
    }
    if type_is_simd(tid) {
        let xr = load_xmm(val_v, 0)
        enc_store_v128(addr_reg, disp, xr)
        return
    }
    let vr = load_gpr(val_v, REG_RCX)
    if k == TypeKind.I8 || k == TypeKind.U8 || k == TypeKind.Bool {
        enc_store8(addr_reg, disp, vr)
    } else if k == TypeKind.I16 || k == TypeKind.U16 {
        enc_store16(addr_reg, disp, vr)
    } else if k == TypeKind.I32 || k == TypeKind.U32 {
        enc_store32(addr_reg, disp, vr)
    } else {
        enc_store64(addr_reg, disp, vr)
    }
}

// Emit SIB indexed typed load from [base + idx*scale + disp] directly into dst_v
fn emit_typed_load_sib(dst_v: i64, base_r: i64, idx_r: i64, scale: i64, disp: i64, tid: i64) {
    let k = g_types[tid].kind
    if k == TypeKind.F32 || k == TypeKind.F64 || type_is_simd(tid) {
        var out_x: i64 = 0
        if dst_v >= 0 && g_ra_reg[dst_v] >= 0 { out_x = g_ra_reg[dst_v] }
        if k == TypeKind.F32      { enc_load_f32_sib(out_x, base_r, idx_r, scale, disp) }
        else if k == TypeKind.F64 { enc_load_f64_sib(out_x, base_r, idx_r, scale, disp) }
        else if type_is_avx2(tid) { enc_load_v256_sib(out_x, base_r, idx_r, scale, disp) }
        else                      { enc_load_v128_sib(out_x, base_r, idx_r, scale, disp) }
        if dst_v >= 0 && g_ra_reg[dst_v] < 0 { store_xmm_from(dst_v, out_x) }
        return
    }
    var out_r = REG_RAX
    if dst_v >= 0 && g_ra_reg[dst_v] >= 0 { out_r = g_ra_reg[dst_v] }
    if k == TypeKind.I8       { enc_load8_s_sib(out_r, base_r, idx_r, scale, disp) }
    else if k == TypeKind.U8 || k == TypeKind.Bool { enc_load8_u_sib(out_r, base_r, idx_r, scale, disp) }
    else if k == TypeKind.I16 { enc_load16_s_sib(out_r, base_r, idx_r, scale, disp) }
    else if k == TypeKind.U16 { enc_load16_u_sib(out_r, base_r, idx_r, scale, disp) }
    else if k == TypeKind.I32 { enc_load32_s_sib(out_r, base_r, idx_r, scale, disp) }
    else if k == TypeKind.U32 { enc_load32_u_sib(out_r, base_r, idx_r, scale, disp) }
    else                      { enc_load64_sib(out_r, base_r, idx_r, scale, disp) }
    if dst_v >= 0 && g_ra_reg[dst_v] < 0 { store_gpr_from(dst_v, out_r) }
}

// Emit SIB indexed typed store of val_v into [base + idx*scale + disp]
fn emit_typed_store_sib(base_r: i64, idx_r: i64, scale: i64, disp: i64, val_v: i64, tid: i64) {
    let k = g_types[tid].kind
    if k == TypeKind.F32 {
        let xr = load_xmm(val_v, 0)
        enc_store_f32_sib(base_r, idx_r, scale, disp, xr)
        return
    }
    if k == TypeKind.F64 {
        let xr = load_xmm(val_v, 0)
        enc_store_f64_sib(base_r, idx_r, scale, disp, xr)
        return
    }
    if type_is_avx2(tid) {
        let yr = load_xmm(val_v, 0)
        enc_store_v256_sib(base_r, idx_r, scale, disp, yr)
        return
    }
    if type_is_simd(tid) {
        let xr = load_xmm(val_v, 0)
        enc_store_v128_sib(base_r, idx_r, scale, disp, xr)
        return
    }
    let vr = load_gpr(val_v, REG_RCX)
    if k == TypeKind.I8 || k == TypeKind.U8 || k == TypeKind.Bool {
        enc_store8_sib(base_r, idx_r, scale, disp, vr)
    } else if k == TypeKind.I16 || k == TypeKind.U16 {
        enc_store16_sib(base_r, idx_r, scale, disp, vr)
    } else if k == TypeKind.I32 || k == TypeKind.U32 {
        enc_store32_sib(base_r, idx_r, scale, disp, vr)
    } else {
        enc_store64_sib(base_r, idx_r, scale, disp, vr)
    }
}

// --- Low-Level ABI Aggregate Copy & Partial-Qword Helpers ---
// Copy `sz` bytes from [R11] to [R10]. Clobbers ONLY RAX (plus R10/R11 if sz > 64); preserves all ABI param regs
fn emit_memcpy_r10_r11(sz: i64) {
    if sz <= 0 { return }
    if sz <= 64 {
        var off: i64 = 0
        while off + 8 <= sz {
            enc_load64(REG_RAX, REG_R11, off)
            enc_store64(REG_R10, off, REG_RAX)
            off += 8
        }
        if off + 4 <= sz {
            enc_load32_u(REG_RAX, REG_R11, off)
            enc_store32(REG_R10, off, REG_RAX)
            off += 4
        }
        if off + 2 <= sz {
            enc_load16_u(REG_RAX, REG_R11, off)
            enc_store16(REG_R10, off, REG_RAX)
            off += 2
        }
        if off < sz {
            enc_load8_u(REG_RAX, REG_R11, off)
            enc_store8(REG_R10, off, REG_RAX)
        }
        return
    }
    let nq = sz / 8
    let rem = sz % 8
    enc_push(REG_RCX)
    enc_mov_ri64(REG_RCX, nq)
    let ltop = g_code.len
    enc_load64(REG_RAX, REG_R11, 0)
    enc_store64(REG_R10, 0, REG_RAX)
    enc_alu_ri(0, REG_R11, 8)
    enc_alu_ri(0, REG_R10, 8)
    enc_alu_ri(5, REG_RCX, 1)
    let jnz = enc_jcc_rel32(5)
    buf_patch32(&g_code, jnz, ltop - (jnz + 4))
    enc_pop(REG_RCX)
    var off: i64 = 0
    if off + 4 <= rem {
        enc_load32_u(REG_RAX, REG_R11, off)
        enc_store32(REG_R10, off, REG_RAX)
        off += 4
    }
    if off + 2 <= rem {
        enc_load16_u(REG_RAX, REG_R11, off)
        enc_store16(REG_R10, off, REG_RAX)
        off += 2
    }
    if off < rem {
        enc_load8_u(REG_RAX, REG_R11, off)
        enc_store8(REG_R10, off, REG_RAX)
    }
}

// Load `rem` (1..8) little-endian bytes from [base + off] into dst_gpr (uses R10 only for odd sizes 3,5,6,7)
fn emit_load_le_bytes(dst_gpr: i64, base: i64, off: i64, rem: i64) {
    if rem == 8 { enc_load64(dst_gpr, base, off); return }
    if rem == 4 { enc_load32_u(dst_gpr, base, off); return }
    if rem == 2 { enc_load16_u(dst_gpr, base, off); return }
    if rem == 1 { enc_load8_u(dst_gpr, base, off); return }
    enc_mov_ri64(dst_gpr, 0)
    var k = rem - 1
    while k >= 0 {
        if k < rem - 1 { enc_shift_imm(4, dst_gpr, 8) }
        enc_load8_u(REG_R10, base, off + k)
        enc_alu_rr(0x09, dst_gpr, REG_R10)
        k -= 1
    }
}

// Store `rem` (1..8) little-endian bytes from src_gpr into [base + off] (uses R11 only for odd sizes 3,5,6,7)
fn emit_store_le_bytes(base: i64, off: i64, src_gpr: i64, rem: i64) {
    if rem == 8 { enc_store64(base, off, src_gpr); return }
    if rem == 4 { enc_store32(base, off, src_gpr); return }
    if rem == 2 { enc_store16(base, off, src_gpr); return }
    if rem == 1 { enc_store8(base, off, src_gpr); return }
    enc_mov_rr(REG_R11, src_gpr)
    var cur_off = off
    var left = rem
    if left >= 4 {
        enc_store32(base, cur_off, REG_R11)
        enc_shift_imm(5, REG_R11, 32)
        cur_off += 4
        left -= 4
    }
    if left >= 2 {
        enc_store16(base, cur_off, REG_R11)
        enc_shift_imm(5, REG_R11, 16)
        cur_off += 2
        left -= 2
    }
    if left == 1 {
        enc_store8(base, cur_off, REG_R11)
    }
}

fn emit_jmp_to_lbl(lbl: i64) {
    let tgt = g_lbl_code_off[lbl]
    if tgt >= 0 {
        let rel = tgt - (g_code.len + 2)
        if rel >= -128 && rel <= 127 {
            enc_jmp_rel8(rel)
            return
        }
    }
    let p = enc_jmp_rel32()
    ra_push_jmp_patch(p, lbl)
}

fn emit_jcc_to_lbl(cc: i64, lbl: i64) {
    let tgt = g_lbl_code_off[lbl]
    if tgt >= 0 {
        let rel = tgt - (g_code.len + 2)
        if rel >= -128 && rel <= 127 {
            enc_jcc_rel8(cc, rel)
            return
        }
    }
    let p = enc_jcc_rel32(cc)
    ra_push_jmp_patch(p, lbl)
}

// Emit a complete function call (SysV or Win64, incl. by-value aggregates) or Linux syscall
fn emit_call_or_syscall(call_inst: *IRInst, arg_v: *i64, arg_t: *i64, acnt: i64) {
    let op = call_inst.op

    // Fast direct-register call path: skips [rsp + g_call_stage_off] round-trips for scalar GPR + XMM calls
    if (op == IROp.Call || op == IROp.CallExtern) && !type_is_aggregate(call_inst.tid) && call_inst.sret < 0 {
        var abi_h: i64 = AbiKind.Default
        var is_var: i64 = 0
        if op == IROp.Call       { abi_h = g_funcs[call_inst.imm].abi }
        else if op == IROp.CallExtern { abi_h = g_ext_fns[call_inst.imm].abi; is_var = g_ext_fns[call_inst.imm].is_variadic }
        let fast_win = (effective_abi(abi_h) == AbiKind.Win64)
        var dregs: [6]i64
        if fast_win {
            dregs[0] = REG_RCX; dregs[1] = REG_RDX; dregs[2] = REG_R8; dregs[3] = REG_R9
        } else {
            dregs[0] = REG_RDI; dregs[1] = REG_RSI; dregs[2] = REG_RDX
            dregs[3] = REG_RCX; dregs[4] = REG_R8;  dregs[5] = REG_R9
        }
        var can_direct: bool = true
        var g_dst: [6]i64
        var g_cnt: i64 = 0
        var f_dst: [8]i64
        var f_cnt: i64 = 0
        var fi: i64 = 0
        while fi < acnt {
            let at = arg_t[fi]
            if type_is_aggregate(at) || type_is_avx2(at) { can_direct = false; break }
            if fast_win {
                if fi >= 4 { can_direct = false; break }
                if type_is_xmm(at) {
                    if is_var != 0 { can_direct = false; break }
                    let sr = g_ra_reg[arg_v[fi]]
                    var fj: i64 = 0
                    while fj < f_cnt {
                        if sr >= 0 && sr == f_dst[fj] { can_direct = false; break }
                        fj += 1
                    }
                    if !can_direct { break }
                    f_dst[f_cnt] = fi
                    f_cnt += 1
                } else {
                    let sr = g_ra_reg[arg_v[fi]]
                    var gj: i64 = 0
                    while gj < g_cnt {
                        if sr >= 0 && sr == g_dst[gj] { can_direct = false; break }
                        gj += 1
                    }
                    if !can_direct { break }
                    g_dst[g_cnt] = dregs[fi]
                    g_cnt += 1
                }
            } else {
                if type_is_xmm(at) {
                    if f_cnt >= 8 { can_direct = false; break }
                    let sr = g_ra_reg[arg_v[fi]]
                    var fj: i64 = 0
                    while fj < f_cnt {
                        if sr >= 0 && sr == f_dst[fj] { can_direct = false; break }
                        fj += 1
                    }
                    if !can_direct { break }
                    f_dst[f_cnt] = f_cnt
                    f_cnt += 1
                } else {
                    if g_cnt >= 6 { can_direct = false; break }
                    let sr = g_ra_reg[arg_v[fi]]
                    var gj: i64 = 0
                    while gj < g_cnt {
                        if sr >= 0 && sr == g_dst[gj] { can_direct = false; break }
                        gj += 1
                    }
                    if !can_direct { break }
                    g_dst[g_cnt] = dregs[g_cnt]
                    g_cnt += 1
                }
            }
            fi += 1
        }
        if can_direct {
            var gi: i64 = 0
            var xi: i64 = 0
            fi = 0
            while fi < acnt {
                if type_is_xmm(arg_t[fi]) {
                    var dx = xi
                    if fast_win { dx = fi }
                    load_xmm_into(arg_v[fi], dx)
                    xi += 1
                } else {
                    var dg = dregs[gi]
                    if fast_win { dg = dregs[fi] }
                    load_gpr_into(arg_v[fi], dg)
                    gi += 1
                }
                fi += 1
            }
            if !fast_win && is_var != 0 {
                enc_mov_ri64(REG_RAX, xi)
            }
            if g_fn_uses_avx2 != 0 && !type_is_avx2(call_inst.tid) {
                enc_vzeroupper()
            }
            if op == IROp.Call {
                let p = enc_call_rel32()
                add_reloc(RelocKind.FnCall, p, call_inst.imm)
            } else {
                let p = enc_call_rip_ind()
                add_reloc(RelocKind.ImportSlot, p, g_ext_fns[call_inst.imm].got_slot_idx)
            }
            if call_inst.dst >= 0 && call_inst.tid != TID_VOID {
                if type_is_xmm(call_inst.tid) {
                    store_xmm_from(call_inst.dst, 0)
                } else if op == IROp.CallExtern {
                    store_gpr_from_normalized(call_inst.dst, REG_RAX, call_inst.tid)
                } else {
                    store_gpr_from(call_inst.dst, REG_RAX)
                }
            }
            return
        }
    }

    // 1. Stage ALL arguments (plus sret & indirect fn ptr) into [rsp + g_call_stage_off + ...]
    var i: i64 = 0
    while i < acnt {
        let off = g_call_stage_off + i * 16
        if type_is_xmm(arg_t[i]) {
            let xr = load_xmm(arg_v[i], 0)
            enc_store_v128(REG_RSP, off, xr)
        } else {
            let gr = load_gpr(arg_v[i], REG_RAX)
            enc_store64(REG_RSP, off, gr)
        }
        i += 1
    }
    let sret_stage_off = g_call_stage_off + acnt * 16
    if call_inst.sret >= 0 {
        let sr = load_gpr(call_inst.sret, REG_RAX)
        enc_store64(REG_RSP, sret_stage_off, sr)
    }
    let fn_stage_off = g_call_stage_off + (acnt + 1) * 16
    if op == IROp.CallInd {
        let fr = load_gpr(call_inst.a, REG_RAX)
        enc_store64(REG_RSP, fn_stage_off, fr)
    }

    // Linux x86-64 syscall: rax=a0, rdi=a1, rsi=a2, rdx=a3, r10=a4, r8=a5, r9=a6
    if op == IROp.Syscall {
        if acnt >= 1 { enc_load64(REG_RAX, REG_RSP, g_call_stage_off + 0) }
        if acnt >= 2 { enc_load64(REG_RDI, REG_RSP, g_call_stage_off + 16) }
        if acnt >= 3 { enc_load64(REG_RSI, REG_RSP, g_call_stage_off + 32) }
        if acnt >= 4 { enc_load64(REG_RDX, REG_RSP, g_call_stage_off + 48) }
        if acnt >= 5 { enc_load64(REG_R10, REG_RSP, g_call_stage_off + 64) }
        if acnt >= 6 { enc_load64(REG_R8,  REG_RSP, g_call_stage_off + 80) }
        if acnt >= 7 { enc_load64(REG_R9,  REG_RSP, g_call_stage_off + 96) }
        enc_syscall()
        store_gpr_from(call_inst.dst, REG_RAX)
        return
    }

    // Determine effective call ABI
    var abi_hint: i64 = AbiKind.Default
    if op == IROp.Call       { abi_hint = g_funcs[call_inst.imm].abi }
    else if op == IROp.CallExtern { abi_hint = g_ext_fns[call_inst.imm].abi }
    let abi = effective_abi(abi_hint)
    let is_win = (abi == AbiKind.Win64)
    let use_sret = agg_uses_sret(call_inst.tid, is_win)

    if is_win {
        // Microsoft x64 ABI: positional slots 0..3 -> RCX/RDX/R8/R9 (or XMM0..3); >=4 -> [rsp + 32 + (slot-4)*8]
        var wregs: [4]i64
        wregs[0] = REG_RCX
        wregs[1] = REG_RDX
        wregs[2] = REG_R8
        wregs[3] = REG_R9
        var sret_shift: i64 = 0
        if use_sret { sret_shift = 1 }

        // Pass A: stack arguments (slot >= 4)
        i = 0
        while i < acnt {
            let slot = i + sret_shift
            if slot >= 4 {
                let soff = g_call_stage_off + i * 16
                let dst_off = 32 + (slot - 4) * 8
                let at = arg_t[i]
                if type_is_aggregate(at) && !win64_agg_by_ptr(at) {
                    enc_load64(REG_R11, REG_RSP, soff)
                    emit_load_le_bytes(REG_RAX, REG_R11, 0, type_sizeof(at))
                    enc_store64(REG_RSP, dst_off, REG_RAX)
                } else {
                    enc_load64(REG_RAX, REG_RSP, soff)
                    enc_store64(REG_RSP, dst_off, REG_RAX)
                }
            }
            i += 1
        }
        // Pass B: register arguments (slot 0..3)
        i = 0
        while i < acnt {
            let slot = i + sret_shift
            if slot < 4 {
                let soff = g_call_stage_off + i * 16
                let at = arg_t[i]
                if type_is_aggregate(at) {
                    if win64_agg_by_ptr(at) {
                        enc_load64(wregs[slot], REG_RSP, soff)
                    } else {
                        enc_load64(REG_R11, REG_RSP, soff)
                        emit_load_le_bytes(wregs[slot], REG_R11, 0, type_sizeof(at))
                    }
                } else if type_is_xmm(at) {
                    enc_load_v128(slot, REG_RSP, soff)
                    // Also mirror into GPR for variadic C functions (Win64 ABI rule)
                    enc_load64(wregs[slot], REG_RSP, soff)
                } else {
                    enc_load64(wregs[slot], REG_RSP, soff)
                }
            }
            i += 1
        }
        if use_sret {
            enc_load64(REG_RCX, REG_RSP, sret_stage_off)
        }
    } else {
        // System V AMD64 ABI: separate int (RDI,RSI,RDX,RCX,R8,R9) and float (XMM0..7) counters
        var sregs: [6]i64
        sregs[0] = REG_RDI
        sregs[1] = REG_RSI
        sregs[2] = REG_RDX
        sregs[3] = REG_RCX
        sregs[4] = REG_R8
        sregs[5] = REG_R9

        // Pass A: copy stack-passed arguments FIRST (before loading register args)
        var ic: i64 = 0
        if use_sret { ic = 1 }
        var fc: i64 = 0
        var sc: i64 = 0
        i = 0
        while i < acnt {
            let soff = g_call_stage_off + i * 16
            let at = arg_t[i]
            if type_is_aggregate(at) {
                let sz = type_sizeof(at)
                var in_regs: bool = false
                var need_i: i64 = 0
                var need_f: i64 = 0
                if sz <= 16 {
                    if sysv_eightbyte_is_sse(at, 0) { need_f += 1 } else { need_i += 1 }
                    if sz > 8 {
                        if sysv_eightbyte_is_sse(at, 1) { need_f += 1 } else { need_i += 1 }
                    }
                    if ic + need_i <= 6 && fc + need_f <= 8 {
                        in_regs = true
                    }
                }
                if in_regs {
                    ic += need_i
                    fc += need_f
                } else {
                    enc_load64(REG_R11, REG_RSP, soff)
                    enc_lea_disp(REG_R10, REG_RSP, sc * 8)
                    emit_memcpy_r10_r11(sz)
                    sc += align_up(sz, 8) / 8
                }
            } else if type_is_xmm(at) {
                if fc < 8 {
                    fc += 1
                } else {
                    enc_load64(REG_RAX, REG_RSP, soff)
                    enc_store64(REG_RSP, sc * 8, REG_RAX)
                    sc += 1
                }
            } else {
                if ic < 6 {
                    ic += 1
                } else {
                    enc_load64(REG_RAX, REG_RSP, soff)
                    enc_store64(REG_RSP, sc * 8, REG_RAX)
                    sc += 1
                }
            }
            i += 1
        }

        // Pass B: load register-passed arguments
        ic = 0
        if use_sret { ic = 1 }
        fc = 0
        sc = 0
        i = 0
        while i < acnt {
            let soff = g_call_stage_off + i * 16
            let at = arg_t[i]
            if type_is_aggregate(at) {
                let sz = type_sizeof(at)
                var in_regs: bool = false
                var need_i: i64 = 0
                var need_f: i64 = 0
                var sse0: bool = false
                var sse1: bool = false
                if sz <= 16 {
                    sse0 = sysv_eightbyte_is_sse(at, 0)
                    if sse0 { need_f += 1 } else { need_i += 1 }
                    if sz > 8 {
                        sse1 = sysv_eightbyte_is_sse(at, 1)
                        if sse1 { need_f += 1 } else { need_i += 1 }
                    }
                    if ic + need_i <= 6 && fc + need_f <= 8 {
                        in_regs = true
                    }
                }
                if in_regs {
                    enc_load64(REG_R11, REG_RSP, soff)
                    var rem0 = sz
                    if rem0 > 8 { rem0 = 8 }
                    if sse0 {
                        if rem0 <= 4 { enc_load_f32(fc, REG_R11, 0) }
                        else         { enc_load_f64(fc, REG_R11, 0) }
                        fc += 1
                    } else {
                        emit_load_le_bytes(sregs[ic], REG_R11, 0, rem0)
                        ic += 1
                    }
                    if sz > 8 {
                        let rem1 = sz - 8
                        if sse1 {
                            if rem1 <= 4 { enc_load_f32(fc, REG_R11, 8) }
                            else         { enc_load_f64(fc, REG_R11, 8) }
                            fc += 1
                        } else {
                            emit_load_le_bytes(sregs[ic], REG_R11, 8, rem1)
                            ic += 1
                        }
                    }
                } else {
                    sc += align_up(sz, 8) / 8
                }
            } else if type_is_xmm(at) {
                if fc < 8 {
                    enc_load_v128(fc, REG_RSP, soff)
                    fc += 1
                } else {
                    sc += 1
                }
            } else {
                if ic < 6 {
                    enc_load64(sregs[ic], REG_RSP, soff)
                    ic += 1
                } else {
                    sc += 1
                }
            }
            i += 1
        }

        if use_sret {
            enc_load64(REG_RDI, REG_RSP, sret_stage_off)
        }
        // System V ABI: AL = number of XMM args (for variadic C functions like printf)
        enc_mov_ri64(REG_RAX, fc)
    }

    // Load indirect call target right before `call r11`
    if op == IROp.CallInd {
        enc_load64(REG_R11, REG_RSP, fn_stage_off)
    }

    // Emit the actual call instruction
    if op == IROp.Call {
        let p = enc_call_rel32()
        add_reloc(RelocKind.FnCall, p, call_inst.imm)
    } else if op == IROp.CallExtern {
        // Unified call [rip + disp32] for BOTH Linux ELF64 .got AND Windows PE32+ IAT
        let p = enc_call_rip_ind()
        add_reloc(RelocKind.ImportSlot, p, g_ext_fns[call_inst.imm].got_slot_idx)
    } else {
        enc_call_reg(REG_R11)
    }

    // Store return value (aggregate in regs or scalar)
    if type_is_aggregate(call_inst.tid) {
        if !use_sret && call_inst.sret >= 0 {
            let sz = type_sizeof(call_inst.tid)
            enc_load64(REG_R10, REG_RSP, sret_stage_off)
            if is_win {
                emit_store_le_bytes(REG_R10, 0, REG_RAX, sz)
            } else {
                var ric: i64 = 0
                var rfc: i64 = 0
                var rem0 = sz
                if rem0 > 8 { rem0 = 8 }
                if sysv_eightbyte_is_sse(call_inst.tid, 0) {
                    if rem0 <= 4 { enc_store_f32(REG_R10, 0, rfc) }
                    else         { enc_store_f64(REG_R10, 0, rfc) }
                    rfc += 1
                } else {
                    emit_store_le_bytes(REG_R10, 0, REG_RAX, rem0)
                    ric += 1
                }
                if sz > 8 {
                    let rem1 = sz - 8
                    if sysv_eightbyte_is_sse(call_inst.tid, 1) {
                        if rem1 <= 4 { enc_store_f32(REG_R10, 8, rfc) }
                        else         { enc_store_f64(REG_R10, 8, rfc) }
                    } else {
                        var rg = REG_RAX
                        if ric > 0 { rg = REG_RDX }
                        emit_store_le_bytes(REG_R10, 8, rg, rem1)
                    }
                }
            }
        }
    } else if call_inst.dst >= 0 && call_inst.tid != TID_VOID {
        if type_is_xmm(call_inst.tid) {
            store_xmm_from(call_inst.dst, 0)
        } else if op == IROp.CallExtern || op == IROp.CallInd {
            store_gpr_from_normalized(call_inst.dst, REG_RAX, call_inst.tid)
        } else {
            store_gpr_from(call_inst.dst, REG_RAX)
        }
    }
}

// --- Compile One Function fi to x86-64 Machine Code ---
fn codegen_fn(fi: i64) {
    ra_allocate_fn(fi)
    g_cold_cnt = 0
    g_mc_cold_cnt = 0

    // 16-byte align function entry (omit padding at -Oz for minimal binary size)
    if g_mem_mode >= 2 && g_emit_shared == 0 && g_funcs[fi].addr_taken != 0 {
        // Emit 4-byte CFI signature magic word immediately before 16-byte aligned entry ([fn - 4])
        buf_align(&g_code, 16)
        var pn: i64 = 0
        while pn < 12 { buf_u8(&g_code, 0x90); pn += 1 }
        buf_u32(&g_code, cfi_sig_hash_fn(fi))
    } else if g_opt_size < 2 {
        buf_align(&g_code, 16)
    }
    g_funcs[fi].code_off = g_code.len

    let abi = effective_abi(g_funcs[fi].abi)
    let is_win = (abi == AbiKind.Win64)
    let sstart = g_funcs[fi].slot_start
    let pcnt   = g_funcs[fi].param_cnt
    let fn_use_sret = agg_uses_sret(g_funcs[fi].ret_tid, is_win)
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count

    // Check if SysV leaf function can be completely frameless (0 prologue / 1-byte `ret` epilogue)
    var is_frameless_leaf: bool = false
    if !is_win && g_has_calls == 0 && g_used_callee_gpr == 0 && g_used_callee_xmm == 0 &&
       g_frame_stack_bytes == 0 && !fn_use_sret {
        var fl_ok: bool = true
        var pic: i64 = 0
        var pfc: i64 = 0
        var psi: i64 = 0
        while psi < g_funcs[fi].slot_count {
            let sl = &g_all_slots[sstart + psi]
            if sl.home_vreg < 0 { fl_ok = false; break }
            if psi < pcnt {
                if type_is_aggregate(sl.type_id) { fl_ok = false; break }
                if type_is_xmm(sl.type_id) { pfc += 1 } else { pic += 1 }
            }
            psi += 1
        }
        if pic > 6 || pfc > 8 { fl_ok = false }
        if fl_ok {
            var si2: i64 = 0
            while si2 < cnt {
                let sop = g_ir[start + si2].op
                if sop == IROp.BoundsTrap || sop == IROp.NullTrap || sop == IROp.MemCheck || sop == IROp.ProvCheck ||
                   (sop >= IROp.AddOvfTrap && sop <= IROp.ShlOvfTrap) ||
                   (sop >= IROp.MemCheckRange && sop <= IROp.RaceCheck) ||
                   sop == IROp.SlotLoad || sop == IROp.SlotStore || sop == IROp.LeaLocal {
                    fl_ok = false; break
                }
                si2 += 1
            }
        }
        is_frameless_leaf = fl_ok
    }

    // --- Prologue ---
    var r: i64 = 0
    var saved_gpr_cnt: i64 = 0
    var xmm_save_off: i64 = 0
    if !is_frameless_leaf {
        enc_push(REG_RBP)
        enc_mov_rr(REG_RBP, REG_RSP)

        // Push used callee-saved GPRs
        r = 0
        while r < 16 {
            if (g_used_callee_gpr & (1 << r)) != 0 {
                enc_push(r)
            }
            r += 1
        }

        // Allocate stack frame (with Win64 __chkstk probe when > 4096 bytes)
        if g_frame_stack_bytes > 0 {
            if is_win && g_frame_stack_bytes > 4096 {
                // Inline Win64 stack page probing loop (touches every 4096B guard page)
                enc_mov_ri64(REG_R11, g_frame_stack_bytes)
                let loop_top = g_code.len
                enc_alu_ri(5, REG_RSP, 4096)         // sub rsp, 4096
                enc_mov_ri64(REG_RAX, 0)
                enc_store64(REG_RSP, 0, REG_RAX)     // probe page
                enc_alu_ri(5, REG_R11, 4096)         // sub r11, 4096
                enc_alu_ri(7, REG_R11, 4096)         // cmp r11, 4096
                let j_probe = enc_jcc_rel32(7)       // ja loop_top
                buf_patch32(&g_code, j_probe, loop_top - (j_probe + 4))
                enc_alu_rr(0x29, REG_RSP, REG_R11)   // sub rsp, r11
            } else {
                enc_alu_ri(5, REG_RSP, g_frame_stack_bytes)
            }
        }

        // Save used Win64 callee-saved XMM6..XMM15 right below saved GPRs
        r = 0
        while r < 16 {
            if (g_used_callee_gpr & (1 << r)) != 0 { saved_gpr_cnt += 1 }
            r += 1
        }
        xmm_save_off = -align_up(saved_gpr_cnt * 8 + 16, 16)
        r = 6
        while r <= 15 {
            if (g_used_callee_xmm & (1 << r)) != 0 {
                enc_store_v128(REG_RBP, xmm_save_off, r)
                xmm_save_off -= 16
            }
            r += 1
        }
    }

    // --- Copy Incoming Parameters (incl. hidden sret & by-value aggregates) ---
    if is_win {
        var wregs: [4]i64
        wregs[0] = REG_RCX
        wregs[1] = REG_RDX
        wregs[2] = REG_R8
        wregs[3] = REG_R9
        var sret_shift: i64 = 0
        if fn_use_sret {
            enc_store64(REG_RBP, g_sret_slot_off, REG_RCX)
            sret_shift = 1
        }
        var pi: i64 = 0
        while pi < pcnt {
            let sl = &g_all_slots[sstart + pi]
            let ptid = sl.type_id
            let slot = pi + sret_shift
            if type_is_aggregate(ptid) {
                let sz = type_sizeof(ptid)
                if win64_agg_by_ptr(ptid) {
                    if slot < 4 {
                        enc_mov_rr(REG_R11, wregs[slot])
                    } else {
                        enc_load64(REG_R11, REG_RBP, 48 + (slot - 4) * 8)
                    }
                    enc_lea_disp(REG_R10, REG_RBP, sl.stack_off)
                    emit_memcpy_r10_r11(sz)
                } else {
                    if slot < 4 {
                        emit_store_le_bytes(REG_RBP, sl.stack_off, wregs[slot], sz)
                    } else {
                        enc_load64(REG_RAX, REG_RBP, 48 + (slot - 4) * 8)
                        emit_store_le_bytes(REG_RBP, sl.stack_off, REG_RAX, sz)
                    }
                }
            } else if slot < 4 {
                if type_is_xmm(ptid) {
                    if sl.home_vreg >= 0 { store_xmm_from(sl.home_vreg, slot) }
                    else if ptid == TID_F32 { enc_store_f32(REG_RBP, sl.stack_off, slot) }
                    else if ptid == TID_F64 { enc_store_f64(REG_RBP, sl.stack_off, slot) }
                    else if type_is_avx2(ptid) { enc_store_v256(REG_RBP, sl.stack_off, slot) }
                    else { enc_store_v128(REG_RBP, sl.stack_off, slot) }
                } else {
                    if sl.home_vreg >= 0 { store_gpr_from_normalized(sl.home_vreg, wregs[slot], ptid) }
                    else { enc_store64(REG_RBP, sl.stack_off, wregs[slot]) }
                }
            } else {
                // Caller stack args start at [rbp + 16 + 32 + (slot - 4)*8] = [rbp + 48 + (slot - 4)*8]
                let caller_off = 48 + (slot - 4) * 8
                if type_is_xmm(ptid) {
                    enc_load_f64(0, REG_RBP, caller_off)
                    if sl.home_vreg >= 0 { store_xmm_from(sl.home_vreg, 0) }
                    else { enc_store_f64(REG_RBP, sl.stack_off, 0) }
                } else {
                    if sl.home_vreg >= 0 && g_ra_reg[sl.home_vreg] >= 0 {
                        load_param_stack_gpr(g_ra_reg[sl.home_vreg], REG_RBP, caller_off, ptid)
                    } else {
                        load_param_stack_gpr(REG_RAX, REG_RBP, caller_off, ptid)
                        if sl.home_vreg >= 0 { store_gpr_from(sl.home_vreg, REG_RAX) }
                        else { enc_store64(REG_RBP, sl.stack_off, REG_RAX) }
                    }
                }
            }
            pi += 1
        }
    } else {
        var sregs: [6]i64
        sregs[0] = REG_RDI
        sregs[1] = REG_RSI
        sregs[2] = REG_RDX
        sregs[3] = REG_RCX
        sregs[4] = REG_R8
        sregs[5] = REG_R9
        var ic: i64 = 0
        var fc: i64 = 0
        var sc: i64 = 0
        if fn_use_sret {
            enc_store64(REG_RBP, g_sret_slot_off, REG_RDI)
            ic = 1
        }
        var pi: i64 = 0
        while pi < pcnt {
            let sl = &g_all_slots[sstart + pi]
            let ptid = sl.type_id
            if type_is_aggregate(ptid) {
                let sz = type_sizeof(ptid)
                var in_regs: bool = false
                var need_i: i64 = 0
                var need_f: i64 = 0
                var sse0: bool = false
                var sse1: bool = false
                if sz <= 16 {
                    sse0 = sysv_eightbyte_is_sse(ptid, 0)
                    if sse0 { need_f += 1 } else { need_i += 1 }
                    if sz > 8 {
                        sse1 = sysv_eightbyte_is_sse(ptid, 1)
                        if sse1 { need_f += 1 } else { need_i += 1 }
                    }
                    if ic + need_i <= 6 && fc + need_f <= 8 {
                        in_regs = true
                    }
                }
                if in_regs {
                    var rem0 = sz
                    if rem0 > 8 { rem0 = 8 }
                    if sse0 {
                        if rem0 <= 4 { enc_store_f32(REG_RBP, sl.stack_off, fc) }
                        else         { enc_store_f64(REG_RBP, sl.stack_off, fc) }
                        fc += 1
                    } else {
                        emit_store_le_bytes(REG_RBP, sl.stack_off, sregs[ic], rem0)
                        ic += 1
                    }
                    if sz > 8 {
                        let rem1 = sz - 8
                        if sse1 {
                            if rem1 <= 4 { enc_store_f32(REG_RBP, sl.stack_off + 8, fc) }
                            else         { enc_store_f64(REG_RBP, sl.stack_off + 8, fc) }
                            fc += 1
                        } else {
                            emit_store_le_bytes(REG_RBP, sl.stack_off + 8, sregs[ic], rem1)
                            ic += 1
                        }
                    }
                } else {
                    enc_lea_disp(REG_R11, REG_RBP, 16 + sc * 8)
                    enc_lea_disp(REG_R10, REG_RBP, sl.stack_off)
                    emit_memcpy_r10_r11(sz)
                    sc += align_up(sz, 8) / 8
                }
            } else if type_is_xmm(ptid) {
                if fc < 8 {
                    if sl.home_vreg >= 0 { store_xmm_from(sl.home_vreg, fc) }
                    else if ptid == TID_F32 { enc_store_f32(REG_RBP, sl.stack_off, fc) }
                    else if ptid == TID_F64 { enc_store_f64(REG_RBP, sl.stack_off, fc) }
                    else if type_is_avx2(ptid) { enc_store_v256(REG_RBP, sl.stack_off, fc) }
                    else { enc_store_v128(REG_RBP, sl.stack_off, fc) }
                    fc += 1
                } else {
                    enc_load_f64(0, REG_RBP, 16 + sc * 8)
                    if sl.home_vreg >= 0 { store_xmm_from(sl.home_vreg, 0) }
                    else { enc_store_f64(REG_RBP, sl.stack_off, 0) }
                    sc += 1
                }
            } else {
                if ic < 6 {
                    if sl.home_vreg >= 0 { store_gpr_from_normalized(sl.home_vreg, sregs[ic], ptid) }
                    else { enc_store64(REG_RBP, sl.stack_off, sregs[ic]) }
                    ic += 1
                } else {
                    if sl.home_vreg >= 0 && g_ra_reg[sl.home_vreg] >= 0 {
                        load_param_stack_gpr(g_ra_reg[sl.home_vreg], REG_RBP, 16 + sc * 8, ptid)
                    } else {
                        load_param_stack_gpr(REG_RAX, REG_RBP, 16 + sc * 8, ptid)
                        if sl.home_vreg >= 0 { store_gpr_from(sl.home_vreg, REG_RAX) }
                        else { enc_store64(REG_RBP, sl.stack_off, REG_RAX) }
                    }
                    sc += 1
                }
            }
            pi += 1
        }
    }

    // --- Lower Every IR Instruction ---
    g_jmp_patch_cnt = 0
    g_ret_patch_cnt = 0
    var acnt: i64 = 0

    var i: i64 = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        let op = inst.op

        if op == IROp.Nop {
            i += 1
            continue
        }
        if op == IROp.Label {
            if g_opt_level >= 2 && g_opt_size == 0 && inst.dst >= 0 && inst.dst < g_funcs[fi].label_count {
                if g_lbl_is_loop[inst.dst] != 0 {
                    // Align loop headers to 32 bytes with multi-byte baseline NOPs (Zen4/Intel µop-cache fetch)
                    let rem = g_code.len & 31
                    if rem != 0 {
                        enc_nop_pad(32 - rem)
                    }
                }
            }
            g_lbl_code_off[inst.dst] = g_code.len
            i += 1
            continue
        }
        if op == IROp.ConstI {
            if inst.dst >= 0 && g_ra_fold_imm[inst.dst] != 0 {
                i += 1
                continue
            }
            var dr = REG_RAX
            if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
            enc_mov_ri64(dr, inst.imm)
            if g_ra_reg[inst.dst] < 0 { store_gpr_from(inst.dst, dr) }
            i += 1
            continue
        }
        if op == IROp.ConstF {
            var dx: i64 = 0
            if inst.dst >= 0 && g_ra_reg[inst.dst] >= 0 { dx = g_ra_reg[inst.dst] }
            if inst.imm == 0 {
                enc_sse_rr(0, 0x57, dx, dx) // xorps dx, dx (3B, zero-latency idiom)
            } else if inst.tid == TID_F32 {
                enc_mov_ri64(REG_RAX, inst.imm & 0xFFFFFFFF)
                enc_movd_xmm_gpr(dx, REG_RAX)
            } else {
                enc_mov_ri64(REG_RAX, inst.imm)
                enc_movq_xmm_gpr(dx, REG_RAX)
            }
            if inst.dst >= 0 && g_ra_reg[inst.dst] < 0 { store_xmm_from(inst.dst, dx) }
            i += 1
            continue
        }
        if op == IROp.Mov {
            if type_is_xmm(inst.tid) || g_ra_is_xmm[inst.dst] != 0 {
                let sr = load_xmm(inst.a, 0)
                store_xmm_from(inst.dst, sr)
            } else {
                let sr = load_gpr(inst.a, REG_RAX)
                store_gpr_from(inst.dst, sr)
            }
            i += 1
            continue
        }
        if op == IROp.SlotLoad {
            let sl = &g_all_slots[sstart + inst.imm]
            emit_typed_load(inst.dst, REG_RBP, sl.stack_off, inst.tid)
            i += 1
            continue
        }
        if op == IROp.SlotStore {
            let sl = &g_all_slots[sstart + inst.imm]
            emit_typed_store(REG_RBP, sl.stack_off, inst.a, inst.tid)
            i += 1
            continue
        }
        if op == IROp.LeaLocal {
            let sl = &g_all_slots[sstart + inst.imm]
            var dr = REG_RAX
            if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
            enc_lea_disp(dr, REG_RBP, sl.stack_off)
            if g_ra_reg[inst.dst] < 0 { store_gpr_from(inst.dst, dr) }
            i += 1
            continue
        }
        if op == IROp.LeaGlobal {
            // Fuse single-use `t = LeaGlobal(g); dst = Load(t, 0, tid64_gpr)` -> direct `mov dr, [rip + disp32]`
            if inst.dst >= 0 && g_ra_def_cnt[inst.dst] == 1 && g_ra_use_cnt[inst.dst] == 1 {
                var j = i + 1
                while j < cnt && g_ir[start + j].op == IROp.Nop { j += 1 }
                if j < cnt {
                    let nxt = &g_ir[start + j]
                    if nxt.op == IROp.Load && nxt.a == inst.dst && nxt.imm == 0 &&
                       !type_is_xmm(nxt.tid) && !type_is_aggregate(nxt.tid) && type_sizeof(nxt.tid) == 8 {
                        let gl = &g_globals[inst.imm]
                        var dr = REG_RAX
                        if nxt.dst >= 0 && g_ra_reg[nxt.dst] >= 0 { dr = g_ra_reg[nxt.dst] }
                        let p = enc_mov_r64_rip(dr)
                        if gl.has_init != 0 { add_reloc(RelocKind.GlobalData, p, gl.data_off) }
                        else                { add_reloc(RelocKind.GlobalBss, p, gl.bss_off) }
                        if nxt.dst >= 0 && g_ra_reg[nxt.dst] < 0 { store_gpr_from(nxt.dst, dr) }
                        i = j + 1
                        continue
                    }
                }
            }
            let gl = &g_globals[inst.imm]
            var dr = REG_RAX
            if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
            let p = enc_lea_rip(dr)
            if gl.has_init != 0 {
                add_reloc(RelocKind.GlobalData, p, gl.data_off)
            } else {
                add_reloc(RelocKind.GlobalBss, p, gl.bss_off)
            }
            if g_ra_reg[inst.dst] < 0 { store_gpr_from(inst.dst, dr) }
            i += 1
            continue
        }
        if op == IROp.LeaRodata {
            var dr = REG_RAX
            if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
            let p = enc_lea_rip(dr)
            add_reloc(RelocKind.Rodata, p, inst.imm)
            if g_ra_reg[inst.dst] < 0 { store_gpr_from(inst.dst, dr) }
            i += 1
            continue
        }
        if op == IROp.LeaFn {
            var dr = REG_RAX
            if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
            let p = enc_lea_rip(dr)
            add_reloc(RelocKind.FnAddr, p, inst.imm)
            if g_ra_reg[inst.dst] < 0 { store_gpr_from(inst.dst, dr) }
            i += 1
            continue
        }
        if op == IROp.Load {
            let ar = load_gpr(inst.a, REG_RAX)
            emit_typed_load(inst.dst, ar, inst.imm, inst.tid)
            i += 1
            continue
        }
        if op == IROp.Store {
            let ar = load_gpr(inst.a, REG_RAX)
            emit_typed_store(ar, inst.imm, inst.b, inst.tid)
            i += 1
            continue
        }
        if op == IROp.LoadIdx {
            let base_r = load_gpr(inst.a, REG_RAX)
            let idx_r  = load_gpr(inst.b, REG_RDX)
            emit_typed_load_sib(inst.dst, base_r, idx_r, inst.aux, inst.imm, inst.tid)
            i += 1
            continue
        }
        if op == IROp.StoreIdx {
            let base_r = load_gpr(inst.a, REG_RAX)
            let idx_r  = load_gpr(inst.b, REG_RDX)
            emit_typed_store_sib(base_r, idx_r, inst.aux, inst.imm, inst.sret, inst.tid)
            i += 1
            continue
        }
        if op == IROp.Memcpy {
            let sz = inst.imm
            if sz <= 0 { i += 1; continue }
            if sz <= 64 {
                let dst_r = load_gpr(inst.a, REG_RAX)
                let src_r = load_gpr(inst.b, REG_RDX)
                var off: i64 = 0
                while off + 16 <= sz {
                    enc_load_v128(0, src_r, off)
                    enc_store_v128(dst_r, off, 0)
                    off += 16
                }
                while off + 8 <= sz {
                    enc_load64(REG_RCX, src_r, off)
                    enc_store64(dst_r, off, REG_RCX)
                    off += 8
                }
                if off + 4 <= sz { enc_load32_u(REG_RCX, src_r, off); enc_store32(dst_r, off, REG_RCX); off += 4 }
                if off + 2 <= sz { enc_load16_u(REG_RCX, src_r, off); enc_store16(dst_r, off, REG_RCX); off += 2 }
                if off < sz      { enc_load8_u(REG_RCX, src_r, off);  enc_store8(dst_r, off, REG_RCX) }
                i += 1
                continue
            }
            // Save RDI/RSI (callee-saved on Win64) around rep movsb for large copies
            enc_push(REG_RDI)
            enc_push(REG_RSI)
            load_gpr_into(inst.a, REG_RAX)
            load_gpr_into(inst.b, REG_RDX)
            enc_mov_rr(REG_RDI, REG_RAX)
            enc_mov_rr(REG_RSI, REG_RDX)
            enc_mov_ri64(REG_RCX, sz)
            buf_u8(&g_code, 0xF3); buf_u8(&g_code, 0xA4) // rep movsb
            enc_pop(REG_RSI)
            enc_pop(REG_RDI)
            i += 1
            continue
        }
        if op == IROp.Memzero {
            let sz = inst.imm
            if sz <= 0 { i += 1; continue }
            if sz <= 64 {
                let dst_r = load_gpr(inst.a, REG_RAX)
                if sz >= 16 { enc_sse_rr(0, 0x57, 0, 0) } // xorps xmm0, xmm0
                var off: i64 = 0
                while off + 16 <= sz {
                    enc_store_v128(dst_r, off, 0)
                    off += 16
                }
                if off < sz { enc_mov_ri64(REG_RCX, 0) }
                while off + 8 <= sz { enc_store64(dst_r, off, REG_RCX); off += 8 }
                if off + 4 <= sz    { enc_store32(dst_r, off, REG_RCX); off += 4 }
                if off + 2 <= sz    { enc_store16(dst_r, off, REG_RCX); off += 2 }
                if off < sz         { enc_store8(dst_r, off, REG_RCX) }
                i += 1
                continue
            }
            enc_push(REG_RDI)
            load_gpr_into(inst.a, REG_RDI)
            enc_mov_ri64(REG_RAX, 0)
            enc_mov_ri64(REG_RCX, sz)
            buf_u8(&g_code, 0xF3); buf_u8(&g_code, 0xAA) // rep stosb
            enc_pop(REG_RDI)
            i += 1
            continue
        }

        // --- Integer Binary (Immediate-Folded + 3-Op LEA + True 32-bit u32 + 2-Address Coalesced) ---
        if op == IROp.Add || op == IROp.Sub || op == IROp.And || op == IROp.Or || op == IROp.Xor {
            let dr = g_ra_reg[inst.dst]
            let ar = g_ra_reg[inst.a]
            let is_u32 = (inst.tid == TID_U32)
            let need_norm = (op == IROp.Add || op == IROp.Sub) && !is_u32
            var opc: i64 = 0x01
            var ext: i64 = 0
            if op == IROp.Sub      { opc = 0x29; ext = 5 }
            else if op == IROp.And { opc = 0x21; ext = 4 }
            else if op == IROp.Or  { opc = 0x09; ext = 1 }
            else if op == IROp.Xor { opc = 0x31; ext = 6 }

            if inst.b >= 0 && g_ra_is_imm32[inst.b] != 0 {
                let imm = g_ra_cval[inst.b]
                if op == IROp.And && (imm == 0xFF || imm == 0xFFFF) {
                    let ar2 = load_gpr(inst.a, REG_RAX)
                    var out_r = REG_RAX
                    if dr >= 0 { out_r = dr }
                    if imm == 0xFF { enc_zext8(out_r, ar2) } else { enc_zext16(out_r, ar2) }
                    if dr < 0 { store_gpr_from(inst.dst, out_r) }
                } else if op == IROp.Add && dr >= 0 && ar >= 0 && dr != ar && !is_u32 {
                    enc_lea_disp(dr, ar, imm)
                    if need_norm { normalize_narrow_gpr(dr, inst.tid) }
                } else if op == IROp.Sub && dr >= 0 && ar >= 0 && dr != ar && imm > -2147483648 && !is_u32 {
                    enc_lea_disp(dr, ar, -imm)
                    if need_norm { normalize_narrow_gpr(dr, inst.tid) }
                } else if dr >= 0 {
                    if ar != dr { load_gpr_into(inst.a, dr) }
                    if is_u32 { enc_alu32_ri(ext, dr, imm) } else { enc_alu_ri(ext, dr, imm) }
                    if need_norm { normalize_narrow_gpr(dr, inst.tid) }
                } else {
                    load_gpr_into(inst.a, REG_RAX)
                    if is_u32 { enc_alu32_ri(ext, REG_RAX, imm) } else { enc_alu_ri(ext, REG_RAX, imm) }
                    if need_norm { normalize_narrow_gpr(REG_RAX, inst.tid) }
                    store_gpr_from(inst.dst, REG_RAX)
                }
            } else {
                let br_raw = g_ra_reg[inst.b]
                if op == IROp.Add && dr >= 0 && ar >= 0 && br_raw >= 0 && dr != ar && dr != br_raw {
                    if is_u32 { enc_lea32_sib(dr, ar, br_raw, 1, 0) }
                    else      { enc_lea_sib(dr, ar, br_raw, 1, 0); if need_norm { normalize_narrow_gpr(dr, inst.tid) } }
                } else if dr >= 0 && dr == ar {
                    let br = load_gpr(inst.b, REG_RCX)
                    if is_u32 { enc_alu32_rr(opc, dr, br) } else { enc_alu_rr(opc, dr, br) }
                    if need_norm { normalize_narrow_gpr(dr, inst.tid) }
                } else if dr >= 0 && dr == br_raw && op != IROp.Sub {
                    let ar2 = load_gpr(inst.a, REG_RCX)
                    if is_u32 { enc_alu32_rr(opc, dr, ar2) } else { enc_alu_rr(opc, dr, ar2) }
                    if need_norm { normalize_narrow_gpr(dr, inst.tid) }
                } else if dr >= 0 && dr != br_raw {
                    load_gpr_into(inst.a, dr)
                    let br = load_gpr(inst.b, REG_RCX)
                    if is_u32 { enc_alu32_rr(opc, dr, br) } else { enc_alu_rr(opc, dr, br) }
                    if need_norm { normalize_narrow_gpr(dr, inst.tid) }
                } else {
                    load_gpr_into(inst.a, REG_RAX)
                    let br = load_gpr(inst.b, REG_RCX)
                    if is_u32 { enc_alu32_rr(opc, REG_RAX, br) } else { enc_alu_rr(opc, REG_RAX, br) }
                    if need_norm { normalize_narrow_gpr(REG_RAX, inst.tid) }
                    store_gpr_from(inst.dst, REG_RAX)
                }
            }
            i += 1
            continue
        }
        if op == IROp.Mul {
            let dr = g_ra_reg[inst.dst]
            let is_u32 = (inst.tid == TID_U32)
            if inst.b >= 0 && g_ra_is_imm32[inst.b] != 0 {
                let imm = g_ra_cval[inst.b]
                let ar2 = load_gpr(inst.a, REG_RAX)
                var out_r = REG_RAX
                if dr >= 0 { out_r = dr }
                if imm == 3 || imm == 5 || imm == 9 {
                    if is_u32 { enc_lea32_sib(out_r, ar2, ar2, imm - 1, 0) }
                    else      { enc_lea_sib(out_r, ar2, ar2, imm - 1, 0); normalize_narrow_gpr(out_r, inst.tid) }
                } else if is_u32 {
                    enc_imul32_rri(out_r, ar2, imm)
                } else {
                    enc_imul_rri(out_r, ar2, imm)
                    normalize_narrow_gpr(out_r, inst.tid)
                }
                if dr < 0 { store_gpr_from(inst.dst, out_r) }
            } else {
                let ar = g_ra_reg[inst.a]
                let br_raw = g_ra_reg[inst.b]
                if dr >= 0 && dr == ar {
                    let br = load_gpr(inst.b, REG_RCX)
                    if is_u32 { enc_imul32_rr(dr, br) } else { enc_imul_rr(dr, br); normalize_narrow_gpr(dr, inst.tid) }
                } else if dr >= 0 && dr == br_raw {
                    let ar2 = load_gpr(inst.a, REG_RCX)
                    if is_u32 { enc_imul32_rr(dr, ar2) } else { enc_imul_rr(dr, ar2); normalize_narrow_gpr(dr, inst.tid) }
                } else if dr >= 0 && dr != br_raw {
                    load_gpr_into(inst.a, dr)
                    let br = load_gpr(inst.b, REG_RCX)
                    if is_u32 { enc_imul32_rr(dr, br) } else { enc_imul_rr(dr, br); normalize_narrow_gpr(dr, inst.tid) }
                } else {
                    load_gpr_into(inst.a, REG_RAX)
                    let br = load_gpr(inst.b, REG_RCX)
                    if is_u32 { enc_imul32_rr(REG_RAX, br) } else { enc_imul_rr(REG_RAX, br); normalize_narrow_gpr(REG_RAX, inst.tid) }
                    store_gpr_from(inst.dst, REG_RAX)
                }
            }
            i += 1
            continue
        }
        if op == IROp.SDiv || op == IROp.SRem || op == IROp.UDiv || op == IROp.URem {
            load_gpr_into(inst.a, REG_RAX)
            load_gpr_into(inst.b, REG_RCX)
            let is32 = (type_sizeof(inst.tid) <= 4)
            let is_u32 = (inst.tid == TID_U32)
            if op == IROp.SDiv || op == IROp.SRem {
                if is32 { enc_cdq(); enc_idiv32(REG_RCX) }
                else    { enc_cqo(); enc_idiv(REG_RCX) }
            } else {
                enc_mov_ri64(REG_RDX, 0)
                if is32 { enc_udiv32(REG_RCX) }
                else    { enc_udiv(REG_RCX) }
            }
            if op == IROp.SRem || op == IROp.URem {
                if !is_u32 { normalize_narrow_gpr(REG_RDX, inst.tid) }
                store_gpr_from(inst.dst, REG_RDX)
            } else {
                if !is_u32 { normalize_narrow_gpr(REG_RAX, inst.tid) }
                store_gpr_from(inst.dst, REG_RAX)
            }
            i += 1
            continue
        }
        if op == IROp.UMulHi || op == IROp.SMulHi {
            load_gpr_into(inst.a, REG_RAX)
            let br = load_gpr(inst.b, REG_RCX)
            if op == IROp.UMulHi { enc_umul128(br) }
            else                 { enc_smul128(br) }
            store_gpr_from(inst.dst, REG_RDX)
            i += 1
            continue
        }
        if op == IROp.Shl || op == IROp.Sar || op == IROp.Shr {
            var sext: i64 = 7
            if op == IROp.Shl      { sext = 4 }
            else if op == IROp.Shr { sext = 5 }
            let dr = g_ra_reg[inst.dst]
            let ar = g_ra_reg[inst.a]
            let is_u32 = (inst.tid == TID_U32)
            if inst.b >= 0 && g_ra_is_imm32[inst.b] != 0 &&
               g_ra_cval[inst.b] >= 0 && g_ra_cval[inst.b] <= 63 {
                let amt = g_ra_cval[inst.b]
                if op == IROp.Shl && amt == 1 && dr >= 0 && ar >= 0 && dr != ar {
                    if is_u32 { enc_lea32_sib(dr, ar, ar, 1, 0) }
                    else      { enc_lea_sib(dr, ar, ar, 1, 0); normalize_narrow_gpr(dr, inst.tid) }
                } else {
                    var out_r = REG_RAX
                    if dr >= 0 { out_r = dr }
                    if ar != out_r { load_gpr_into(inst.a, out_r) }
                    if is_u32 && (op == IROp.Shl || op == IROp.Shr) {
                        enc_shift32_imm(sext, out_r, amt)
                    } else {
                        enc_shift_imm(sext, out_r, amt)
                        if op == IROp.Shl { normalize_narrow_gpr(out_r, inst.tid) }
                    }
                    if dr < 0 { store_gpr_from(inst.dst, out_r) }
                }
            } else {
                load_gpr_into(inst.a, REG_RAX)
                load_gpr_into(inst.b, REG_RCX)
                if is_u32 && (op == IROp.Shl || op == IROp.Shr) {
                    enc_shift32_cl(sext, REG_RAX)
                } else {
                    enc_shift_cl(sext, REG_RAX)
                    if op == IROp.Shl { normalize_narrow_gpr(REG_RAX, inst.tid) }
                }
                store_gpr_from(inst.dst, REG_RAX)
            }
            i += 1
            continue
        }
        if op == IROp.Neg {
            let dr = g_ra_reg[inst.dst]
            let is_u32 = (inst.tid == TID_U32)
            var out_r = REG_RAX
            if dr >= 0 { out_r = dr }
            if g_ra_reg[inst.a] != out_r { load_gpr_into(inst.a, out_r) }
            if is_u32 { enc_neg32(out_r) }
            else      { enc_neg(out_r); normalize_narrow_gpr(out_r, inst.tid) }
            if dr < 0 { store_gpr_from(inst.dst, out_r) }
            i += 1
            continue
        }
        if op == IROp.BitNot {
            let dr = g_ra_reg[inst.dst]
            let is_u32 = (inst.tid == TID_U32)
            var out_r = REG_RAX
            if dr >= 0 { out_r = dr }
            if g_ra_reg[inst.a] != out_r { load_gpr_into(inst.a, out_r) }
            if is_u32 { enc_not32(out_r) }
            else      { enc_not(out_r); normalize_narrow_gpr(out_r, inst.tid) }
            if dr < 0 { store_gpr_from(inst.dst, out_r) }
            i += 1
            continue
        }
        if op == IROp.LNot {
            let ar = load_gpr(inst.a, REG_RAX)
            enc_alu_rr(0x85, ar, ar) // test ar, ar
            var out_r = REG_RAX
            if g_ra_reg[inst.dst] >= 0 { out_r = g_ra_reg[inst.dst] }
            enc_setcc_zext(4, out_r) // sete
            if g_ra_reg[inst.dst] < 0 { store_gpr_from(inst.dst, out_r) }
            i += 1
            continue
        }

        // --- Integer Compare (Immediate-Folded + Compare-and-Branch / Select-cmovcc Fused) ---
        if op >= IROp.Eq && op <= IROp.UGe {
            let ar = load_gpr(inst.a, REG_RAX)
            if inst.b >= 0 && g_ra_is_imm32[inst.b] != 0 {
                if g_ra_cval[inst.b] == 0 {
                    enc_alu_rr(0x85, ar, ar) // test ar, ar (3B, identical flags to cmp $0, ar)
                } else {
                    enc_alu_ri(7, ar, g_ra_cval[inst.b]) // cmp ar, imm32
                }
            } else {
                let br = load_gpr(inst.b, REG_RCX)
                enc_alu_rr(0x39, ar, br) // cmp ar, br
            }
            var cc: i64 = 4
            if op == IROp.Eq       { cc = 4 }  // e
            else if op == IROp.Ne  { cc = 5 }  // ne
            else if op == IROp.SLt { cc = 12 } // l
            else if op == IROp.SLe { cc = 14 } // le
            else if op == IROp.SGt { cc = 15 } // g
            else if op == IROp.SGe { cc = 13 } // ge
            else if op == IROp.ULt { cc = 2 }  // b
            else if op == IROp.ULe { cc = 6 }  // be
            else if op == IROp.UGt { cc = 7 }  // a
            else                   { cc = 3 }  // ae

            if inst.dst >= 0 && g_ra_fused_cmp[inst.dst] != 0 {
                var j = i + 1
                while j < cnt && g_ir[start + j].op == IROp.Nop { j += 1 }
                let nxt = &g_ir[start + j]
                if nxt.op == IROp.Select {
                    // Fused Cmp + Select -> branchless cmovcc! (mov/load preserve EFLAGS)
                    let tb = load_gpr(nxt.b, REG_RAX)
                    let fb = load_gpr(nxt.aux, REG_RCX)
                    let dr = g_ra_reg[nxt.dst]
                    if dr >= 0 {
                        if dr == tb {
                            enc_cmovcc(cc ^ 1, dr, fb)
                        } else if dr == fb {
                            enc_cmovcc(cc, dr, tb)
                        } else {
                            enc_mov_rr(dr, fb)
                            enc_cmovcc(cc, dr, tb)
                        }
                    } else {
                        enc_mov_rr(REG_RDX, fb)
                        enc_cmovcc(cc, REG_RDX, tb)
                        store_gpr_from(nxt.dst, REG_RDX)
                    }
                    i = j + 1
                    continue
                }
                var jcc_cc = cc
                if nxt.op == IROp.BrZ { jcc_cc = cc ^ 1 }
                emit_jcc_to_lbl(jcc_cc, nxt.imm)
                i = j + 1
                continue
            }
            var out_r = REG_RAX
            if inst.dst >= 0 && g_ra_reg[inst.dst] >= 0 { out_r = g_ra_reg[inst.dst] }
            enc_setcc_zext(cc, out_r)
            if inst.dst >= 0 && g_ra_reg[inst.dst] < 0 { store_gpr_from(inst.dst, out_r) }
            i += 1
            continue
        }

        // --- Scalar Float (f32 / f64 via SSE2, In-Place 2-Address Coalesced) ---
        if op >= IROp.FAdd && op <= IROp.FSqrt {
            var fp: i64 = 0xF2 // sd
            if inst.tid == TID_F32 { fp = 0xF3 } // ss
            let dx = g_ra_reg[inst.dst]
            if op == IROp.FNeg {
                var out_x: i64 = 0
                if dx >= 0 { out_x = dx }
                if g_ra_reg[inst.a] != out_x { load_xmm_into(inst.a, out_x) }
                if inst.tid == TID_F32 {
                    enc_mov_ri64(REG_RAX, 0x80000000)
                    enc_movd_xmm_gpr(1, REG_RAX)
                    enc_sse_rr(0, 0x57, out_x, 1) // xorps
                } else {
                    enc_mov_ri64(REG_RAX, 1)
                    enc_shift_imm(4, REG_RAX, 63)
                    enc_movq_xmm_gpr(1, REG_RAX)
                    enc_sse_rr(0x66, 0x57, out_x, 1) // xorpd
                }
                if dx < 0 { store_xmm_from(inst.dst, out_x) }
            } else if op == IROp.FSqrt {
                let xa = load_xmm(inst.a, 0)
                var out_x: i64 = 0
                if dx >= 0 { out_x = dx }
                enc_sse_rr(fp, 0x51, out_x, xa)
                if dx < 0 { store_xmm_from(inst.dst, out_x) }
            } else {
                var fopc: i64 = 0x5E // div
                if op == IROp.FAdd      { fopc = 0x58 }
                else if op == IROp.FSub { fopc = 0x5C }
                else if op == IROp.FMul { fopc = 0x59 }
                let ax = g_ra_reg[inst.a]
                let bx = g_ra_reg[inst.b]
                if dx >= 0 && dx == ax {
                    let xb = load_xmm(inst.b, 1)
                    enc_sse_rr(fp, fopc, dx, xb)
                } else if dx >= 0 && dx == bx && (op == IROp.FAdd || op == IROp.FMul) {
                    let xa = load_xmm(inst.a, 1)
                    enc_sse_rr(fp, fopc, dx, xa)
                } else if dx >= 0 && dx != bx {
                    load_xmm_into(inst.a, dx)
                    let xb = load_xmm(inst.b, 1)
                    enc_sse_rr(fp, fopc, dx, xb)
                } else {
                    load_xmm_into(inst.a, 0)
                    let xb = load_xmm(inst.b, 1)
                    enc_sse_rr(fp, fopc, 0, xb)
                    store_xmm_from(inst.dst, 0)
                }
            }
            i += 1
            continue
        }
        if op >= IROp.FEq && op <= IROp.FGe {
            // NaN-safe IEEE-754 float comparisons:
            // Swap operands for FLt/FLe so JA/JAE (CF=0) naturally return FALSE on NaN with zero extra insns!
            let xa = load_xmm(inst.a, 0)
            let xb = load_xmm(inst.b, 1)
            let swap_ord = (op == IROp.FLt || op == IROp.FLe)
            var lhs_x = xa
            var rhs_x = xb
            if swap_ord { lhs_x = xb; rhs_x = xa }
            if inst.tid == TID_F32 { enc_sse_rr(0, 0x2E, lhs_x, rhs_x) }    // ucomiss
            else                   { enc_sse_rr(0x66, 0x2E, lhs_x, rhs_x) } // ucomisd

            if op == IROp.FEq || op == IROp.FNe {
                if inst.dst >= 0 && g_ra_fused_cmp[inst.dst] != 0 {
                    var j = i + 1
                    while j < cnt && g_ir[start + j].op == IROp.Nop { j += 1 }
                    let nxt = &g_ir[start + j]
                    // true iff (FEq: ZF=1 && PF=0) or (FNe: ZF=0 || PF=1)
                    let want_eq = (op == IROp.FEq && nxt.op == IROp.BrNZ) || (op == IROp.FNe && nxt.op == IROp.BrZ)
                    if want_eq {
                        // jump to nxt.imm iff (ZF=1 && PF=0) -> jp +rel8_skip; je nxt.imm
                        let j_skip_off = g_code.len
                        enc_jcc_rel8(10, 0) // jp (PF=1) skip
                        emit_jcc_to_lbl(4, nxt.imm) // je nxt.imm
                        let skip_rel = g_code.len - (j_skip_off + 2)
                        g_code.data[j_skip_off + 1] = (skip_rel & 0xFF) as u8
                    } else {
                        // jump to nxt.imm iff (ZF=0 || PF=1) -> jp nxt.imm; jne nxt.imm
                        emit_jcc_to_lbl(10, nxt.imm) // jp nxt.imm
                        emit_jcc_to_lbl(5, nxt.imm)  // jne nxt.imm
                    }
                    i = j + 1
                    continue
                }
                var out_r = REG_RAX
                if inst.dst >= 0 && g_ra_reg[inst.dst] >= 0 { out_r = g_ra_reg[inst.dst] }
                if op == IROp.FEq {
                    enc_setcc_zext(4, out_r)     // sete + movzx
                    enc_setcc_r8(11, REG_RCX)    // setnp cl
                    enc_zext8(REG_RCX, REG_RCX)
                    enc_alu32_rr(0x21, out_r, REG_RCX)
                } else {
                    enc_setcc_zext(5, out_r)     // setne + movzx
                    enc_setcc_r8(10, REG_RCX)    // setp cl
                    enc_zext8(REG_RCX, REG_RCX)
                    enc_alu32_rr(0x09, out_r, REG_RCX)
                }
                if inst.dst >= 0 && g_ra_reg[inst.dst] < 0 { store_gpr_from(inst.dst, out_r) }
                i += 1
                continue
            }

            var cc: i64 = 7 // ja (CF=0 && ZF=0 -> strictly ordered >)
            if op == IROp.FLe || op == IROp.FGe { cc = 3 } // jae (CF=0 -> ordered >=)

            if inst.dst >= 0 && g_ra_fused_cmp[inst.dst] != 0 {
                var j = i + 1
                while j < cnt && g_ir[start + j].op == IROp.Nop { j += 1 }
                var jcc_cc = cc
                if g_ir[start + j].op == IROp.BrZ { jcc_cc = cc ^ 1 }
                emit_jcc_to_lbl(jcc_cc, g_ir[start + j].imm)
                i = j + 1
                continue
            }
            var out_r = REG_RAX
            if inst.dst >= 0 && g_ra_reg[inst.dst] >= 0 { out_r = g_ra_reg[inst.dst] }
            enc_setcc_zext(cc, out_r)
            if inst.dst >= 0 && g_ra_reg[inst.dst] < 0 { store_gpr_from(inst.dst, out_r) }
            i += 1
            continue
        }

        // --- First-Class 128-bit & Opt-In 256-bit AVX2 SIMD ---
        if op == IROp.VSplat {
            var out_x: i64 = 0
            if inst.dst >= 0 && g_ra_reg[inst.dst] >= 0 { out_x = g_ra_reg[inst.dst] }
            if inst.tid == TID_F32X8 {
                let xa = load_xmm(inst.a, 0)
                enc_vex256_rrr(0x21, 0x18, out_x, 0, xa) // vbroadcastss ymm, xmm
            } else if inst.tid == TID_I32X8 {
                let ar = load_gpr(inst.a, REG_RAX)
                enc_movd_xmm_gpr(out_x, ar)
                enc_vex256_rrr(0x21, 0x58, out_x, 0, out_x) // vpbroadcastd ymm, xmm
            } else if inst.tid == TID_F32X4 {
                if g_ra_reg[inst.a] != out_x { load_xmm_into(inst.a, out_x) }
                enc_shufps(out_x, out_x, 0x00)
            } else if inst.tid == TID_F64X2 {
                if g_ra_reg[inst.a] != out_x { load_xmm_into(inst.a, out_x) }
                enc_unpcklpd(out_x, out_x)
            } else if inst.tid == TID_I64X2 {
                if inst.a >= 0 && g_ra_is_imm32[inst.a] != 0 && g_ra_cval[inst.a] == 0 {
                    enc_sse_rr(0x66, 0xEF, out_x, out_x) // pxor out_x, out_x (baseline SSE2)
                } else {
                    let ar = load_gpr(inst.a, REG_RAX)
                    enc_movq_xmm_gpr(out_x, ar)
                    enc_sse_rr(0x66, 0x6C, out_x, out_x) // punpcklqdq out_x, out_x (baseline SSE2)
                }
            } else if inst.tid == TID_I32X4 || inst.tid == TID_U32X4 {
                let ar = load_gpr(inst.a, REG_RAX)
                enc_movd_xmm_gpr(out_x, ar)
                enc_pshufd(out_x, out_x, 0x00)
            } else {
                load_gpr_into(inst.a, REG_RAX)
                enc_zext8(REG_RAX, REG_RAX)
                enc_imul_rri(REG_RAX, REG_RAX, 0x01010101)
                enc_movd_xmm_gpr(out_x, REG_RAX)
                enc_pshufd(out_x, out_x, 0x00)
            }
            if inst.dst >= 0 && g_ra_reg[inst.dst] < 0 { store_xmm_from(inst.dst, out_x) }
            i += 1
            continue
        }
        if op >= IROp.VAdd && op <= IROp.VXor {
            let dx = g_ra_reg[inst.dst]
            // Opt-In 256-bit AVX2 3-address VEX path (f32x8 / i32x8, x86-64-v3 / native AVX2 ONLY)
            if type_is_avx2(inst.tid) {
                var out_y: i64 = 0
                if dx >= 0 { out_y = dx }
                let ya = load_xmm(inst.a, 0)
                if op == IROp.VSqrt {
                    enc_vex256_rrr(0x10, 0x51, out_y, 0, ya) // vsqrtps
                } else {
                    let yb = load_xmm(inst.b, 1)
                    if op == IROp.VAnd      { enc_vex256_rrr(0x10, 0x54, out_y, ya, yb) }
                    else if op == IROp.VOr  { enc_vex256_rrr(0x10, 0x56, out_y, ya, yb) }
                    else if op == IROp.VXor { enc_vex256_rrr(0x10, 0x57, out_y, ya, yb) }
                    else if inst.tid == TID_F32X8 {
                        if op == IROp.VAdd      { enc_vex256_rrr(0x10, 0x58, out_y, ya, yb) } // vaddps
                        else if op == IROp.VSub { enc_vex256_rrr(0x10, 0x5C, out_y, ya, yb) } // vsubps
                        else if op == IROp.VMul { enc_vex256_rrr(0x10, 0x59, out_y, ya, yb) } // vmulps
                        else                    { enc_vex256_rrr(0x10, 0x5E, out_y, ya, yb) } // vdivps
                    } else {
                        if op == IROp.VAdd      { enc_vex256_rrr(0x11, 0xFE, out_y, ya, yb) } // vpaddd
                        else if op == IROp.VSub { enc_vex256_rrr(0x11, 0xFA, out_y, ya, yb) } // vpsubd
                        else                    { enc_vex256_rrr(0x21, 0x40, out_y, ya, yb) } // vpmulld
                    }
                }
                if dx < 0 { store_xmm_from(inst.dst, out_y) }
                i += 1
                continue
            }
            if op == IROp.VSqrt {
                let xa = load_xmm(inst.a, 0)
                var out_x: i64 = 0
                if dx >= 0 { out_x = dx }
                if inst.tid == TID_F64X2 { enc_sse_rr(0x66, 0x51, out_x, xa) }
                else                     { enc_sse_rr(0, 0x51, out_x, xa) }
                if dx < 0 { store_xmm_from(inst.dst, out_x) }
                i += 1
                continue
            }
            // Baseline SSE2 fallback for i32x4/u32x4 multiply (no SSE4.1)
            if op == IROp.VMul && (inst.tid == TID_I32X4 || inst.tid == TID_U32X4) && !cpu_has(CPU_FEAT_SSE4_1) {
                load_xmm_into(inst.a, 0)
                load_xmm_into(inst.b, 1)
                enc_movaps_rr(2, 0)
                enc_pmuludq(0, 1)
                enc_pshufd(2, 2, 0xF5)
                enc_pshufd(1, 1, 0xF5)
                enc_pmuludq(2, 1)
                enc_shufps(0, 2, 0x88)
                enc_pshufd(0, 0, 0xD8)
                store_xmm_from(inst.dst, 0)
                i += 1
                continue
            }
            // Determine SSE2/SSE4.1 prefix & opcode, then emit in-place 2-address
            let ax = g_ra_reg[inst.a]
            let bx = g_ra_reg[inst.b]
            let is_comm = (op == IROp.VAdd || op == IROp.VMul || op == IROp.VAnd || op == IROp.VOr || op == IROp.VXor)
            var out_x: i64 = 0
            var rhs_x: i64 = 1
            if dx >= 0 && dx == ax {
                out_x = dx
                rhs_x = load_xmm(inst.b, 1)
            } else if dx >= 0 && dx == bx && is_comm {
                out_x = dx
                rhs_x = load_xmm(inst.a, 1)
            } else if dx >= 0 && dx != bx {
                out_x = dx
                load_xmm_into(inst.a, out_x)
                rhs_x = load_xmm(inst.b, 1)
            } else {
                out_x = 0
                load_xmm_into(inst.a, 0)
                rhs_x = load_xmm(inst.b, 1)
            }
            if op == IROp.VAnd      { enc_sse_rr(0, 0x54, out_x, rhs_x) }
            else if op == IROp.VOr  { enc_sse_rr(0, 0x56, out_x, rhs_x) }
            else if op == IROp.VXor { enc_sse_rr(0, 0x57, out_x, rhs_x) }
            else if inst.tid == TID_F32X4 {
                if op == IROp.VAdd      { enc_sse_rr(0, 0x58, out_x, rhs_x) }
                else if op == IROp.VSub { enc_sse_rr(0, 0x5C, out_x, rhs_x) }
                else if op == IROp.VMul { enc_sse_rr(0, 0x59, out_x, rhs_x) }
                else                    { enc_sse_rr(0, 0x5E, out_x, rhs_x) }
            } else if inst.tid == TID_F64X2 {
                if op == IROp.VAdd      { enc_sse_rr(0x66, 0x58, out_x, rhs_x) }
                else if op == IROp.VSub { enc_sse_rr(0x66, 0x5C, out_x, rhs_x) }
                else if op == IROp.VMul { enc_sse_rr(0x66, 0x59, out_x, rhs_x) }
                else                    { enc_sse_rr(0x66, 0x5E, out_x, rhs_x) }
            } else if inst.tid == TID_I64X2 {
                if op == IROp.VAdd      { enc_sse_rr(0x66, 0xD4, out_x, rhs_x) } // paddq (baseline SSE2)
                else                    { enc_sse_rr(0x66, 0xFB, out_x, rhs_x) } // psubq (baseline SSE2)
            } else if inst.tid == TID_I32X4 || inst.tid == TID_U32X4 {
                if op == IROp.VAdd      { enc_sse_rr(0x66, 0xFE, out_x, rhs_x) }
                else if op == IROp.VSub { enc_sse_rr(0x66, 0xFA, out_x, rhs_x) }
                else                    { enc_pmulld(out_x, rhs_x) }
            } else {
                if op == IROp.VAdd      { enc_sse_rr(0x66, 0xFC, out_x, rhs_x) }
                else                    { enc_sse_rr(0x66, 0xF8, out_x, rhs_x) }
            }
            if dx < 0 || out_x != dx { store_xmm_from(inst.dst, out_x) }
            i += 1
            continue
        }
        if op == IROp.VExtract {
            load_xmm_into(inst.a, 0)
            let lane = inst.imm
            if inst.tid == TID_F32X8 {
                if lane >= 4 { enc_vextractf128(0, 0, 1) }
                if (lane & 3) > 0 { enc_pshufd(0, 0, lane & 3) }
                store_xmm_from(inst.dst, 0)
            } else if inst.tid == TID_I32X8 {
                if lane >= 4 { enc_vextractf128(0, 0, 1) }
                if (lane & 3) > 0 { enc_pshufd(0, 0, lane & 3) }
                enc_movd_gpr_xmm(REG_RAX, 0)
                enc_sext32(REG_RAX, REG_RAX)
                store_gpr_from(inst.dst, REG_RAX)
            } else if inst.tid == TID_F32X4 {
                if lane > 0 { enc_pshufd(0, 0, lane & 3) }
                store_xmm_from(inst.dst, 0)
            } else if inst.tid == TID_F64X2 {
                if lane == 1 { enc_movhlps(0, 0) }
                store_xmm_from(inst.dst, 0)
            } else if inst.tid == TID_I64X2 {
                if lane == 1 { enc_movhlps(0, 0) }
                enc_movq_gpr_xmm(REG_RAX, 0)
                store_gpr_from(inst.dst, REG_RAX)
            } else if inst.tid == TID_I32X4 || inst.tid == TID_U32X4 {
                if lane > 0 { enc_pshufd(0, 0, lane & 3) }
                enc_movd_gpr_xmm(REG_RAX, 0)
                if inst.tid == TID_I32X4 { enc_sext32(REG_RAX, REG_RAX) }
                store_gpr_from(inst.dst, REG_RAX)
            } else {
                // u8x16: extract byte from low or high 64-bit half
                enc_movq_gpr_xmm(REG_RAX, 0)
                if lane >= 8 {
                    enc_movhlps(0, 0)
                    enc_movq_gpr_xmm(REG_RAX, 0)
                    enc_shift_imm(5, REG_RAX, (lane - 8) * 8)
                } else if lane > 0 {
                    enc_shift_imm(5, REG_RAX, lane * 8)
                }
                enc_zext8(REG_RAX, REG_RAX)
                store_gpr_from(inst.dst, REG_RAX)
            }
            i += 1
            continue
        }
        if op == IROp.VHAdd {
            load_xmm_into(inst.a, 0)
            if inst.tid == TID_F32X8 {
                enc_vextractf128(1, 0, 1)      // xmm1 = high 4 f32 lanes
                enc_sse_rr(0, 0x58, 0, 1)      // addps xmm0, xmm1
                enc_movhlps(1, 0)
                enc_sse_rr(0, 0x58, 0, 1)      // addps xmm0, xmm1
                enc_pshufd(1, 0, 0x01)
                enc_sse_rr(0xF3, 0x58, 0, 1)   // addss xmm0, xmm1
                store_xmm_from(inst.dst, 0)
            } else if inst.tid == TID_I32X8 {
                enc_vextractf128(1, 0, 1)      // xmm1 = high 4 i32 lanes
                enc_sse_rr(0x66, 0xFE, 0, 1)   // paddd xmm0, xmm1
                enc_pshufd(1, 0, 0x4E)
                enc_sse_rr(0x66, 0xFE, 0, 1)
                enc_pshufd(1, 0, 0x01)
                enc_sse_rr(0x66, 0xFE, 0, 1)
                enc_movd_gpr_xmm(REG_RAX, 0)
                enc_sext32(REG_RAX, REG_RAX)
                store_gpr_from(inst.dst, REG_RAX)
            } else if inst.tid == TID_F32X4 {
                // xmm1 = [x2, x3, x2, x3]; xmm0 += xmm1; xmm1 = shuf(xmm0, 1); xmm0 += xmm1
                enc_movhlps(1, 0)
                enc_sse_rr(0, 0x58, 0, 1)  // addps xmm0, xmm1
                enc_pshufd(1, 0, 0x01)
                enc_sse_rr(0xF3, 0x58, 0, 1) // addss xmm0, xmm1
                store_xmm_from(inst.dst, 0)
            } else if inst.tid == TID_I64X2 {
                enc_pshufd(1, 0, 0x4E)         // xmm1 = [hi64, lo64] (baseline SSE2)
                enc_sse_rr(0x66, 0xD4, 0, 1)   // paddq xmm0, xmm1
                enc_movq_gpr_xmm(REG_RAX, 0)
                store_gpr_from(inst.dst, REG_RAX)
            } else if inst.tid == TID_F64X2 {
                enc_movhlps(1, 0)
                enc_sse_rr(0xF2, 0x58, 0, 1) // addsd xmm0, xmm1
                store_xmm_from(inst.dst, 0)
            } else {
                // i32x4 / u32x4 horizontal sum
                enc_pshufd(1, 0, 0x4E)       // swap high/low 64-bit halves
                enc_sse_rr(0x66, 0xFE, 0, 1) // paddd
                enc_pshufd(1, 0, 0x01)
                enc_sse_rr(0x66, 0xFE, 0, 1) // paddd
                enc_movd_gpr_xmm(REG_RAX, 0)
                if inst.tid == TID_I32X4 { enc_sext32(REG_RAX, REG_RAX) }
                store_gpr_from(inst.dst, REG_RAX)
            }
            i += 1
            continue
        }
        if op == IROp.VFma {
            // FMA3 (x86-64-v3+): dst = a * b + aux -> direct in-place vfmadd231 / vfmadd213
            let dr = g_ra_reg[inst.dst]
            let ar = g_ra_reg[inst.a]
            let br = g_ra_reg[inst.b]
            let cr = g_ra_reg[inst.aux]
            var fma_op: i64 = 0
            var fd: i64 = 0
            var fv: i64 = 1
            var fm: i64 = 2
            if dr >= 0 && ar >= 0 && br >= 0 && cr >= 0 {
                if dr == cr && dr != ar && dr != br {
                    fma_op = 0xB8 // vfmadd231: dr = ar * br + dr (zero moves)
                    fd = dr; fv = ar; fm = br
                } else if dr == ar && dr != br && dr != cr {
                    fma_op = 0xA8 // vfmadd213: dr = dr * br + cr (zero moves)
                    fd = dr; fv = br; fm = cr
                } else if dr == br && dr != ar && dr != cr {
                    fma_op = 0xA8 // vfmadd213: dr = dr * ar + cr (zero moves)
                    fd = dr; fv = ar; fm = cr
                } else if dr != ar && dr != br && dr != cr {
                    if inst.tid == TID_F32X8 { enc_vmovaps256_rr(dr, ar) }
                    else                     { enc_movaps_rr(dr, ar) }
                    fma_op = 0xA8 // vfmadd213: dr = dr * br + cr
                    fd = dr; fv = br; fm = cr
                }
            }
            if fma_op != 0 {
                if inst.tid == TID_F32X8      { enc_vex256_rrr(0x21, fma_op, fd, fv, fm) }
                else if inst.tid == TID_F32   { enc_vex_fma213(fma_op + 1, 0, fd, fv, fm) }
                else if inst.tid == TID_F64   { enc_vex_fma213(fma_op + 1, 1, fd, fv, fm) }
                else if inst.tid == TID_F32X4 { enc_vex_fma213(fma_op, 0, fd, fv, fm) }
                else                          { enc_vex_fma213(fma_op, 1, fd, fv, fm) }
            } else {
                load_xmm_into(inst.a, 0)
                load_xmm_into(inst.b, 1)
                load_xmm_into(inst.aux, 2)
                if inst.tid == TID_F32X8      { enc_vex256_rrr(0x21, 0xA8, 0, 1, 2) }
                else if inst.tid == TID_F32   { enc_vex_fma213(0xA9, 0, 0, 1, 2) }
                else if inst.tid == TID_F64   { enc_vex_fma213(0xA9, 1, 0, 1, 2) }
                else if inst.tid == TID_F32X4 { enc_vex_fma213(0xA8, 0, 0, 1, 2) }
                else                          { enc_vex_fma213(0xA8, 1, 0, 1, 2) }
                store_xmm_from(inst.dst, 0)
            }
            i += 1
            continue
        }

        // --- Type Conversions (CAST - direct in-register emission, zero %rax bounce) ---
        if op == IROp.Cast {
            let src_tid = inst.imm
            let dst_tid = inst.tid
            let sf = type_is_float(src_tid)
            let df = type_is_float(dst_tid)
            if sf && df {
                let dr = g_ra_reg[inst.dst]
                let sr = load_xmm(inst.a, 0)
                var out_x: i64 = 0
                if dr >= 0 { out_x = dr }
                if src_tid == TID_F32 && dst_tid == TID_F64 { enc_cvtss2sd(out_x, sr) }
                else if src_tid == TID_F64 && dst_tid == TID_F32 { enc_cvtsd2ss(out_x, sr) }
                else if out_x != sr { enc_movaps_rr(out_x, sr) }
                if dr < 0 { store_xmm_from(inst.dst, out_x) }
            } else if !sf && df {
                let dr = g_ra_reg[inst.dst]
                let sr = load_gpr(inst.a, REG_RAX)
                var out_x: i64 = 0
                if dr >= 0 { out_x = dr }
                if dst_tid == TID_F32 { enc_cvtsi2ss(out_x, sr) }
                else                  { enc_cvtsi2sd(out_x, sr) }
                if dr < 0 { store_xmm_from(inst.dst, out_x) }
            } else if sf && !df {
                let dr = g_ra_reg[inst.dst]
                let sr = load_xmm(inst.a, 0)
                var out_r: i64 = REG_RAX
                if dr >= 0 { out_r = dr }
                if src_tid == TID_F32 { enc_cvttss2si(out_r, sr) }
                else                  { enc_cvttsd2si(out_r, sr) }
                if dr < 0 { store_gpr_from(inst.dst, out_r) }
            } else {
                let dr = g_ra_reg[inst.dst]
                let sr = load_gpr(inst.a, REG_RAX)
                var out_r: i64 = REG_RAX
                if dr >= 0 { out_r = dr }
                let dk = g_types[dst_tid].kind
                if dk == TypeKind.U8        { enc_zext8(out_r, sr) }
                else if dk == TypeKind.I8   { enc_sext8(out_r, sr) }
                else if dk == TypeKind.U16  { enc_zext16(out_r, sr) }
                else if dk == TypeKind.I16  { enc_sext16(out_r, sr) }
                else if dk == TypeKind.U32  { enc_mov32_rr(out_r, sr) }
                else if dk == TypeKind.I32  { enc_sext32(out_r, sr) }
                else if dk == TypeKind.Bool {
                    enc_alu_rr(0x85, sr, sr)
                    enc_setcc_zext(5, out_r)
                } else if out_r != sr {
                    enc_mov_rr(out_r, sr)
                }
                if dr < 0 { store_gpr_from(inst.dst, out_r) }
            }
            i += 1
            continue
        }

        // --- Branchless Conditional Select (non-fused fallback: test + cmovne) ---
        if op == IROp.Select {
            let cr = load_gpr(inst.a, REG_R11)
            enc_alu_rr(0x85, cr, cr) // test cr, cr
            let tb = load_gpr(inst.b, REG_RAX)
            let fb = load_gpr(inst.aux, REG_RCX)
            let dr = g_ra_reg[inst.dst]
            if dr >= 0 {
                if dr == tb {
                    enc_cmovcc(4, dr, fb) // cmove
                } else if dr == fb {
                    enc_cmovcc(5, dr, tb) // cmovne
                } else {
                    enc_mov_rr(dr, fb)
                    enc_cmovcc(5, dr, tb)
                }
            } else {
                enc_mov_rr(REG_RDX, fb)
                enc_cmovcc(5, REG_RDX, tb)
                store_gpr_from(inst.dst, REG_RDX)
            }
            i += 1
            continue
        }

        // --- Control Flow ---
        if op == IROp.Jmp {
            emit_jmp_to_lbl(inst.imm)
            i += 1
            continue
        }
        if op == IROp.BrZ || op == IROp.BrNZ {
            let cr = load_gpr(inst.a, REG_RAX)
            enc_alu_rr(0x85, cr, cr) // test cr, cr
            if op == IROp.BrZ { emit_jcc_to_lbl(4, inst.imm) } // jz
            else              { emit_jcc_to_lbl(5, inst.imm) } // jnz
            i += 1
            continue
        }

        // --- Calls & Syscall ---
        if op == IROp.Arg {
            pass_arg_reserve(acnt + 1)
            g_pass_arg_a[acnt] = inst.a
            g_pass_arg_b[acnt] = inst.tid
            acnt += 1
            i += 1
            continue
        }
        if op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall {
            emit_call_or_syscall(inst, g_pass_arg_a, g_pass_arg_b, acnt)
            acnt = 0
            i += 1
            continue
        }

        // --- Inline Hardware ASM ---
        if op == IROp.Asm {
            let aop = inst.imm
            if aop == AsmOp.RawByte {
                buf_u8(&g_code, inst.aux)
            } else if aop == AsmOp.Nop {
                enc_nop()
            } else if aop == AsmOp.Pause {
                buf_u8(&g_code, 0xF3); buf_u8(&g_code, 0x90)
            } else if aop == AsmOp.Mfence {
                buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xAE); buf_u8(&g_code, 0xF0)
            } else if aop == AsmOp.Lfence {
                buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xAE); buf_u8(&g_code, 0xE8)
            } else if aop == AsmOp.Sfence {
                buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xAE); buf_u8(&g_code, 0xF8)
            } else if aop == AsmOp.Int3 {
                enc_int3()
            } else if aop == AsmOp.Rdtsc {
                // rdtsc (0F 31); shl rdx, 32; or rax, rdx
                buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0x31)
                enc_shift_imm(4, REG_RDX, 32)
                enc_alu_rr(0x09, REG_RAX, REG_RDX)
                store_gpr_from(inst.dst, REG_RAX)
            } else if aop == AsmOp.Cpuid {
                enc_push(REG_RBX)
                if inst.a >= 0 { load_gpr_into(inst.a, REG_RAX) } else { enc_mov_ri64(REG_RAX, 0) }
                enc_mov_ri64(REG_RCX, 0)
                buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xA2) // cpuid
                enc_pop(REG_RBX)
                store_gpr_from(inst.dst, REG_RAX)
            } else if aop == AsmOp.Bswap64 {
                load_gpr_into(inst.a, REG_RAX)
                buf_u8(&g_code, 0x48); buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xC8) // bswap rax
                store_gpr_from(inst.dst, REG_RAX)
            } else if aop == AsmOp.Bswap32 {
                load_gpr_into(inst.a, REG_RAX)
                buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xC8) // bswap eax
                store_gpr_from(inst.dst, REG_RAX)
            } else if aop == AsmOp.Popcnt {
                load_gpr_into(inst.a, REG_RCX)
                // F3 48 0F B8 C1 = popcnt rax, rcx (x86-64-v2+)
                buf_u8(&g_code, 0xF3); buf_u8(&g_code, 0x48); buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xB8); buf_u8(&g_code, 0xC1)
                store_gpr_from(inst.dst, REG_RAX)
            } else if aop == AsmOp.Lzcnt {
                load_gpr_into(inst.a, REG_RCX)
                // F3 48 0F BD C1 = lzcnt rax, rcx (x86-64-v3+)
                buf_u8(&g_code, 0xF3); buf_u8(&g_code, 0x48); buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xBD); buf_u8(&g_code, 0xC1)
                store_gpr_from(inst.dst, REG_RAX)
            } else if aop == AsmOp.Tzcnt {
                load_gpr_into(inst.a, REG_RCX)
                // F3 48 0F BC C1 = tzcnt rax, rcx (BMI1, x86-64-v3+)
                buf_u8(&g_code, 0xF3); buf_u8(&g_code, 0x48); buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xBC); buf_u8(&g_code, 0xC1)
                store_gpr_from(inst.dst, REG_RAX)
            } else if aop == AsmOp.Bsr {
                load_gpr_into(inst.a, REG_RCX)
                // 48 0F BD C1 = bsr rax, rcx (baseline x86-64)
                buf_u8(&g_code, 0x48); buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xBD); buf_u8(&g_code, 0xC1)
                store_gpr_from(inst.dst, REG_RAX)
            } else if aop == AsmOp.Bsf {
                load_gpr_into(inst.a, REG_RCX)
                // 48 0F BC C1 = bsf rax, rcx (baseline x86-64)
                buf_u8(&g_code, 0x48); buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xBC); buf_u8(&g_code, 0xC1)
                store_gpr_from(inst.dst, REG_RAX)
            } else if aop == AsmOp.CpuidEx {
                // __cpuid(a=leaf, b=subleaf, aux=out_u32_4_ptr) - baseline x86-64
                load_gpr_into(inst.aux, REG_R11)
                load_gpr_into(inst.a, REG_RAX)
                load_gpr_into(inst.b, REG_RCX)
                enc_push(REG_RBX)
                buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0xA2) // cpuid
                enc_store32(REG_R11, 0,  REG_RAX)
                enc_store32(REG_R11, 4,  REG_RBX)
                enc_store32(REG_R11, 8,  REG_RCX)
                enc_store32(REG_R11, 12, REG_RDX)
                enc_pop(REG_RBX)
                store_gpr_from(inst.dst, REG_RAX)
            } else if aop == AsmOp.Xgetbv {
                // __xgetbv(a=xcr) -> u64 (OSXSAVE-guarded by caller)
                load_gpr_into(inst.a, REG_RCX)
                buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0x01); buf_u8(&g_code, 0xD0) // xgetbv
                enc_shift_imm(4, REG_RDX, 32)
                enc_alu_rr(0x09, REG_RAX, REG_RDX)
                store_gpr_from(inst.dst, REG_RAX)
            }
            i += 1
            continue
        }

        // --- Runtime Memory Verification Traps & Checks (fast / strict / provenance) ---
        if op == IROp.BoundsTrap {
            // Hot path: 2 instructions (cmp + jae cold_stub), 0 cold bytes in hot loop
            let ir_r = load_gpr(inst.a, REG_RAX)
            if inst.b >= 0 && g_ra_is_imm32[inst.b] != 0 {
                enc_alu_ri(7, ir_r, g_ra_cval[inst.b]) // cmp ir_r, imm32
            } else {
                let lr_r = load_gpr(inst.b, REG_RCX)
                enc_alu_rr(0x39, ir_r, lr_r)           // cmp ir_r, lr_r
            }
            let j_trap = enc_jcc_rel32(3)              // jae .cold_trap (unsigned >=)
            ra_push_cold_trap(j_trap, 1, inst.imm)
            i += 1
            continue
        }
        if op == IROp.NullTrap {
            // Hot path: 2 instructions (test + jz cold_stub), 0 cold bytes in hot loop
            let pr = load_gpr(inst.a, REG_RAX)
            enc_alu_rr(0x85, pr, pr)          // test pr, pr
            let j_trap = enc_jcc_rel32(4)     // jz .cold_trap
            ra_push_cold_trap(j_trap, 2, inst.imm)
            i += 1
            continue
        }
        if op == IROp.MemCheck {
            // Inline 16-entry L1 MRU fast path (0 calls on hit) + out-of-line preserve-all cold stub (0 RA clobbers!)
            if g_rt_fn_check_access >= 0 && g_rt_gl_mru_base >= 0 {
                var asz = inst.imm
                if asz <= 0 { asz = 1 }
                load_gpr_into(inst.a, REG_RAX)
                enc_mov_rr(REG_RDX, REG_RAX)
                enc_shift_imm(5, REG_RDX, 12)
                enc_imul_rri(REG_RDX, REG_RDX, 69905)  // 0x11111 mixes 4KB/64KB/1MB/16MB/256MB strides
                enc_shift_imm(5, REG_RDX, 15)
                enc_alu_ri(4, REG_RDX, 30)             // slot * 2 (0, 2, .., 30)
                let p_mb = enc_lea_rip(REG_RCX)
                add_reloc(RelocKind.GlobalBss, p_mb, g_globals[g_rt_gl_mru_base].bss_off)
                enc_sub_r64_sib(REG_RAX, REG_RCX, REG_RDX, 8, 0) // p - mru_base[slot]
                enc_load64_sib(REG_RCX, REG_RCX, REG_RDX, 8, 8)
                if asz <= 2147483647 {
                    enc_alu_ri(5, REG_RCX, asz)        // sub rcx, asz (CF=1 if mru_size < asz)
                } else {
                    enc_mov_ri64(REG_RDX, asz)
                    enc_alu_rr(0x29, REG_RCX, REG_RDX)
                }
                let j_lo = enc_jcc_rel32(2)            // jb .cold_mc
                enc_alu_rr(0x39, REG_RAX, REG_RCX)     // cmp rax, rcx
                let j_hi = enc_jcc_rel32(7)            // ja .cold_mc
                var cold_asz = asz
                if ((inst.aux >> 30) & 1) != 0 { cold_asz = -asz }
                ra_push_mc_cold(j_lo, j_hi, -1, g_code.len, 0, inst.a, -1, cold_asz, inst.aux & 536870911)
            }
            i += 1
            continue
        }
        if op == IROp.ProvCheck {
            // Inline 16-entry L1 MRU provenance fast path (0 calls on hit) + out-of-line preserve-all cold stub
            if g_rt_fn_check_prov >= 0 && g_rt_gl_mru_base >= 0 {
                var asz = inst.imm
                if asz < 0 { asz = 1 }
                load_gpr_into(inst.a, REG_RAX)         // bp
                enc_mov_rr(REG_RDX, REG_RAX)
                enc_shift_imm(5, REG_RDX, 12)
                enc_imul_rri(REG_RDX, REG_RDX, 69905)
                enc_shift_imm(5, REG_RDX, 15)
                enc_alu_ri(4, REG_RDX, 30)             // slot(bp) * 2
                let p_mb = enc_lea_rip(REG_RCX)
                add_reloc(RelocKind.GlobalBss, p_mb, g_globals[g_rt_gl_mru_base].bss_off)
                enc_load64_sib(REG_R11, REG_RCX, REG_RDX, 8, 0)
                enc_load64_sib(REG_RCX, REG_RCX, REG_RDX, 8, 8)
                enc_alu_rr(0x29, REG_RAX, REG_R11)     // bp - mru_base[slot]
                enc_alu_rr(0x39, REG_RAX, REG_RCX)     // cmp (bp - base), size
                let j_bp = enc_jcc_rel32(3)            // jae .cold_mc (also catches size == 0)
                load_gpr_into(inst.b, REG_RDX)         // dp
                enc_alu_rr(0x29, REG_RDX, REG_R11)     // dp - mru_base[slot]
                if asz <= 2147483647 {
                    enc_alu_ri(5, REG_RCX, asz)
                } else {
                    enc_mov_ri64(REG_RAX, asz)
                    enc_alu_rr(0x29, REG_RCX, REG_RAX)
                }
                let j_sz = enc_jcc_rel32(2)            // jb .cold_mc
                enc_alu_rr(0x39, REG_RDX, REG_RCX)     // cmp (dp - base), size - asz
                let j_dp = enc_jcc_rel32(7)            // ja .cold_mc
                var cold_asz = asz
                if ((inst.aux >> 30) & 1) != 0 { cold_asz = -asz }
                ra_push_mc_cold(j_bp, j_sz, j_dp, g_code.len, 1, inst.a, inst.b, cold_asz, inst.aux & 536870911)
            }
            i += 1
            continue
        }
        if op == IROp.AddOvfTrap || op == IROp.SubOvfTrap || op == IROp.MulOvfTrap || op == IROp.ShlOvfTrap {
            load_gpr_into(inst.a, REG_RAX)
            load_gpr_into(inst.b, REG_RCX)
            if op == IROp.AddOvfTrap {
                enc_alu_rr(0x01, REG_RAX, REG_RCX)
                var cc: i64 = 0
                if inst.aux != 0 { cc = 2 }
                let j_ovf = enc_jcc_rel32(cc)
                ra_push_cold_trap(j_ovf, 8, inst.imm)
            } else if op == IROp.SubOvfTrap {
                enc_alu_rr(0x29, REG_RAX, REG_RCX)
                var cc: i64 = 0
                if inst.aux != 0 { cc = 2 }
                let j_ovf = enc_jcc_rel32(cc)
                ra_push_cold_trap(j_ovf, 8, inst.imm)
            } else if op == IROp.MulOvfTrap {
                if inst.aux != 0 {
                    enc_mul_r(REG_RCX)
                    let j_ovf = enc_jcc_rel32(2)
                    ra_push_cold_trap(j_ovf, 8, inst.imm)
                } else {
                    enc_imul_rr(REG_RAX, REG_RCX)
                    let j_ovf = enc_jcc_rel32(0)
                    ra_push_cold_trap(j_ovf, 8, inst.imm)
                }
            } else {
                enc_mov_rr(REG_RDX, REG_RAX)
                enc_alu_ri(7, REG_RCX, 63)
                let j_sh = enc_jcc_rel32(7)
                ra_push_cold_trap(j_sh, 8, inst.imm)
                enc_shift_cl(4, REG_RAX)
                enc_mov_rr(REG_R11, REG_RAX)
                if inst.aux != 0 { enc_shift_cl(5, REG_R11) }
                else             { enc_shift_cl(7, REG_R11) }
                enc_alu_rr(0x39, REG_R11, REG_RDX)
                let j_ovf = enc_jcc_rel32(5)
                ra_push_cold_trap(j_ovf, 8, inst.imm)
            }
            store_gpr_from(inst.dst, REG_RAX)
            i += 1
            continue
        }
        if op == IROp.CfiCheck {
            if g_emit_shared == 0 && g_cfi_first_fn >= 0 && g_cfi_last_fn >= 0 {
                load_gpr_into(inst.a, REG_RAX)
                enc_alu_rr(0x85, REG_RAX, REG_RAX)
                let j_null = enc_jcc_rel32(4)
                ra_push_cold_trap(j_null, 2, inst.aux)
                let p_lo = enc_lea_rip(REG_RDX)
                add_reloc(RelocKind.FnAddr, p_lo, g_cfi_first_fn)
                enc_alu_rr(0x39, REG_RAX, REG_RDX)
                let j_lo = enc_jcc_rel32(2)
                ra_push_cold_trap(j_lo, 15, inst.aux)
                let p_hi = enc_lea_rip(REG_RDX)
                add_reloc(RelocKind.FnAddr, p_hi, g_cfi_last_fn)
                enc_alu_rr(0x39, REG_RAX, REG_RDX)
                let j_hi = enc_jcc_rel32(7)
                ra_push_cold_trap(j_hi, 15, inst.aux)
                enc_load32_u(REG_RCX, REG_RAX, -4)
                enc_alu32_ri(7, REG_RCX, inst.imm)
                let j_sig = enc_jcc_rel32(5)
                ra_push_cold_trap(j_sig, 15, inst.aux)
            }
            i += 1
            continue
        }
        if op == IROp.MemCheckRange {
            if g_rt_fn_check_range >= 0 {
                let jp = enc_jmp_rel32()
                ra_push_mc_cold(jp, -1, -1, g_code.len, 2, inst.a, inst.b, inst.imm, inst.aux)
            }
            i += 1
            continue
        }
        if op == IROp.ProvExpose {
            if g_rt_fn_prov_expose >= 0 {
                let jp = enc_jmp_rel32()
                ra_push_mc_cold(jp, -1, -1, g_code.len, 3, inst.a, -1, 0, inst.aux)
            }
            i += 1
            continue
        }
        if op == IROp.ProvFromInt {
            if g_rt_fn_prov_from_int >= 0 {
                let jp = enc_jmp_rel32()
                ra_push_mc_cold(jp, -1, -1, g_code.len, 4, inst.a, -1, 0, inst.aux)
            }
            i += 1
            continue
        }
        if op == IROp.StackObjPush {
            if g_rt_fn_stack_push >= 0 {
                let jp = enc_jmp_rel32()
                ra_push_mc_cold(jp, -1, -1, g_code.len, 5, inst.a, -1, inst.imm, inst.aux)
            }
            i += 1
            continue
        }
        if op == IROp.StackObjPop {
            if g_rt_fn_stack_pop >= 0 {
                let jp = enc_jmp_rel32()
                ra_push_mc_cold(jp, -1, -1, g_code.len, 6, inst.a, inst.b, 0, inst.aux)
            }
            i += 1
            continue
        }
        if op == IROp.RaceCheck {
            if g_rt_fn_race_check >= 0 {
                let jp = enc_jmp_rel32()
                ra_push_mc_cold(jp, -1, -1, g_code.len, 7, inst.a, -1, inst.imm, inst.aux)
            }
            i += 1
            continue
        }

        // --- Return ---
        if op == IROp.Ret {
            if inst.a >= 0 && inst.tid != TID_VOID {
                if type_is_aggregate(inst.tid) {
                    let sz = type_sizeof(inst.tid)
                    load_gpr_into(inst.a, REG_R11)
                    if fn_use_sret {
                        enc_load64(REG_R10, REG_RBP, g_sret_slot_off)
                        emit_memcpy_r10_r11(sz)
                        enc_load64(REG_RAX, REG_RBP, g_sret_slot_off)
                    } else if is_win {
                        emit_load_le_bytes(REG_RAX, REG_R11, 0, sz)
                    } else {
                        var ric: i64 = 0
                        var rfc: i64 = 0
                        var rem0 = sz
                        if rem0 > 8 { rem0 = 8 }
                        if sysv_eightbyte_is_sse(inst.tid, 0) {
                            if rem0 <= 4 { enc_load_f32(rfc, REG_R11, 0) }
                            else         { enc_load_f64(rfc, REG_R11, 0) }
                            rfc += 1
                        } else {
                            emit_load_le_bytes(REG_RAX, REG_R11, 0, rem0)
                            ric += 1
                        }
                        if sz > 8 {
                            let rem1 = sz - 8
                            if sysv_eightbyte_is_sse(inst.tid, 1) {
                                if rem1 <= 4 { enc_load_f32(rfc, REG_R11, 8) }
                                else         { enc_load_f64(rfc, REG_R11, 8) }
                            } else {
                                var rg = REG_RAX
                                if ric > 0 { rg = REG_RDX }
                                emit_load_le_bytes(rg, REG_R11, 8, rem1)
                            }
                        }
                    }
                } else if type_is_xmm(inst.tid) {
                    load_xmm_into(inst.a, 0)
                } else {
                    let hr = g_ra_reg[inst.a]
                    if hr >= 0 {
                        if inst.tid != TID_BOOL && enc_normalize_narrow_rr(REG_RAX, hr, inst.tid) {
                            // normalized directly into RAX
                        } else {
                            enc_mov_rr(REG_RAX, hr)
                        }
                    } else {
                        load_gpr_into(inst.a, REG_RAX)
                        if inst.tid != TID_BOOL {
                            normalize_narrow_gpr(REG_RAX, inst.tid)
                        }
                    }
                }
            }
            if i != cnt - 1 {
                if is_frameless_leaf && g_fn_uses_avx2 == 0 {
                    enc_ret()
                } else {
                    let p = enc_jmp_rel32()
                    ra_push_ret_patch(p)
                }
            }
            i += 1
            continue
        }

        // --- Architecture-Independent Atomic Operations (2008+ Baseline x86-64 TSO Lowering) ---
        if op == IROp.AtomicFence {
            // On x86-64 TSO: acquire/release/acq_rel are compiler barriers (0 bytes); seq_cst -> mfence
            if inst.imm == ATOMIC_SEQ_CST {
                enc_mfence()
            }
            i += 1
            continue
        }
        if op == IROp.AtomicLoad {
            // On x86-64 TSO: aligned 8/16/32/64-bit loads satisfy relaxed, acquire, and seq_cst
            let pr = load_gpr(inst.a, REG_R11)
            emit_typed_load(inst.dst, pr, 0, inst.tid)
            i += 1
            continue
        }
        if op == IROp.AtomicStore {
            let pr = load_gpr(inst.a, REG_R11)
            let sz = type_sizeof(inst.tid)
            if inst.imm == ATOMIC_SEQ_CST {
                // seq_cst store -> xchg [ptr], rax (implicit LOCK; faster & smaller than mov + mfence)
                load_gpr_into(inst.b, REG_RAX)
                enc_xchg_mr(sz, pr, REG_RAX)
            } else {
                // relaxed / release store -> plain aligned mov on x86-64 TSO
                emit_typed_store(pr, 0, inst.b, inst.tid)
            }
            i += 1
            continue
        }
        if op >= IROp.AtomicXchg && op <= IROp.AtomicFetchXor {
            let pr = load_gpr(inst.a, REG_R11)
            let sz = type_sizeof(inst.tid)
            let dk = g_types[inst.tid].kind
            if op == IROp.AtomicXchg {
                load_gpr_into(inst.b, REG_RAX)
                enc_xchg_mr(sz, pr, REG_RAX)
            } else if op == IROp.AtomicCas {
                load_gpr_into(inst.b, REG_RAX)
                load_gpr_into(inst.aux, REG_RCX)
                enc_lock_cmpxchg_mr(sz, pr, REG_RCX)
            } else if op == IROp.AtomicFetchAdd || op == IROp.AtomicFetchSub {
                load_gpr_into(inst.b, REG_RAX)
                if op == IROp.AtomicFetchSub { enc_neg(REG_RAX) }
                enc_lock_xadd_mr(sz, pr, REG_RAX)
            } else {
                // AtomicFetchAnd / AtomicFetchOr / AtomicFetchXor via lock cmpxchg CAS loop
                load_gpr_into(inst.b, REG_RDX)
                if sz == 1      { enc_load8_u(REG_RAX, pr, 0) }
                else if sz == 2 { enc_load16_u(REG_RAX, pr, 0) }
                else if sz == 4 { enc_load32_u(REG_RAX, pr, 0) }
                else            { enc_load64(REG_RAX, pr, 0) }
                let loop_top = g_code.len
                enc_mov_rr(REG_RCX, REG_RAX)
                if op == IROp.AtomicFetchAnd     { enc_alu_rr(0x21, REG_RCX, REG_RDX) } // and
                else if op == IROp.AtomicFetchOr { enc_alu_rr(0x09, REG_RCX, REG_RDX) } // or
                else                             { enc_alu_rr(0x31, REG_RCX, REG_RDX) } // xor
                enc_lock_cmpxchg_mr(sz, pr, REG_RCX)
                let j_retry = enc_jcc_rel32(5) // jne loop_top
                buf_patch32(&g_code, j_retry, loop_top - (j_retry + 4))
            }
            // Normalize narrow 8/16/32-bit return value in RAX to exact signed/unsigned width
            if dk == TypeKind.I8                         { enc_sext8(REG_RAX, REG_RAX) }
            else if dk == TypeKind.U8 || dk == TypeKind.Bool { enc_zext8(REG_RAX, REG_RAX) }
            else if dk == TypeKind.I16                   { enc_sext16(REG_RAX, REG_RAX) }
            else if dk == TypeKind.U16                   { enc_zext16(REG_RAX, REG_RAX) }
            else if dk == TypeKind.I32                   { enc_sext32(REG_RAX, REG_RAX) }
            else if dk == TypeKind.U32                   { enc_mov32_rr(REG_RAX, REG_RAX) }
            if inst.dst >= 0 { store_gpr_from(inst.dst, REG_RAX) }
            i += 1
            continue
        }

        i += 1
    }

    // --- Epilogue ---
    let epilogue_off = g_code.len
    var rp: i64 = 0
    while rp < g_ret_patch_cnt {
        let po = g_ret_patch_off[rp]
        buf_patch32(&g_code, po, epilogue_off - (po + 4))
        rp += 1
    }

    // Patch all internal label jumps
    var jp: i64 = 0
    while jp < g_jmp_patch_cnt {
        let po = g_jmp_patch_off[jp]
        let tgt = g_lbl_code_off[g_jmp_patch_lbl[jp]]
        buf_patch32(&g_code, po, tgt - (po + 4))
        jp += 1
    }

    // Restore Win64 callee-saved XMM6..XMM15
    if !is_frameless_leaf {
        xmm_save_off = -align_up(saved_gpr_cnt * 8 + 16, 16)
        r = 6
        while r <= 15 {
            if (g_used_callee_xmm & (1 << r)) != 0 {
                enc_load_v128(r, REG_RBP, xmm_save_off)
                xmm_save_off -= 16
            }
            r += 1
        }
    }

    // Clean upper YMM halves on exit if function used AVX2 (unless returning a YMM vector)
    if g_fn_uses_avx2 != 0 && !type_is_avx2(g_funcs[fi].ret_tid) {
        enc_vzeroupper()
    }

    if is_frameless_leaf {
        enc_ret()
    } else {
        // Restore rsp to right below pushed callee GPRs (skip when frame_stack_bytes == 0!)
        if g_frame_stack_bytes > 0 {
            enc_lea_disp(REG_RSP, REG_RBP, -(saved_gpr_cnt * 8))
        }
        r = 15
        while r >= 0 {
            if (g_used_callee_gpr & (1 << r)) != 0 {
                enc_pop(r)
            }
            r -= 1
        }
        enc_pop(REG_RBP)
        enc_ret()
    }

    // --- Cold Out-of-Line Trap Stubs (deduplicated per (kind, line)!) ---
    var ci: i64 = 0
    while ci < g_cold_cnt {
        g_cold_off[ci] = -1
        ci += 1
    }
    ci = 0
    while ci < g_cold_cnt {
        let kind = g_cold_kind[ci]
        let line = g_cold_line[ci]
        // Reuse an identical (kind, line) cold stub already emitted in this function
        var stub_off: i64 = -1
        var cj: i64 = 0
        while cj < ci {
            if g_cold_kind[cj] == kind && g_cold_line[cj] == line && g_cold_off[cj] >= 0 {
                stub_off = g_cold_off[cj]
                break
            }
            cj += 1
        }
        if stub_off < 0 {
            stub_off = g_code.len
            if is_win {
                enc_alu_ri(4, REG_RSP, -16)
                enc_alu_ri(5, REG_RSP, 32)
                enc_mov_ri64(REG_RCX, kind)
                enc_mov_ri64(REG_RDX, line)
            } else {
                enc_mov_ri64(REG_RDI, kind)
                enc_mov_ri64(REG_RSI, line)
                enc_mov_ri64(REG_RAX, 0)
            }
            if g_rt_fn_trap >= 0 {
                let pt = enc_call_rel32()
                add_reloc(RelocKind.FnCall, pt, g_rt_fn_trap)
            } else {
                buf_u8(&g_code, 0x0F); buf_u8(&g_code, 0x0B)
            }
        }
        g_cold_off[ci] = stub_off
        let po = g_cold_patch[ci]
        buf_patch32(&g_code, po, stub_off - (po + 4))
        ci += 1
    }

    // --- Cold Preserve-All MemCheck / ProvCheck Slow Stubs (never touched on MRU hit!) ---
    var mi: i64 = 0
    while mi < g_mc_cold_cnt {
        let mstub = g_code.len
        buf_patch32(&g_code, g_mc_cold_p0[mi], mstub - (g_mc_cold_p0[mi] + 4))
        if g_mc_cold_p1[mi] >= 0 { buf_patch32(&g_code, g_mc_cold_p1[mi], mstub - (g_mc_cold_p1[mi] + 4)) }
        if g_mc_cold_p2[mi] >= 0 { buf_patch32(&g_code, g_mc_cold_p2[mi], mstub - (g_mc_cold_p2[mi] + 4)) }

        // Save all 9 caller-saved GPRs (72B) + align RSP to 16B (+32B Win64 shadow space)
        enc_push(REG_RAX); enc_push(REG_RCX); enc_push(REG_RDX)
        enc_push(REG_RSI); enc_push(REG_RDI); enc_push(REG_R8)
        enc_push(REG_R9);  enc_push(REG_R10); enc_push(REG_R11)
        if is_win { enc_alu_ri(5, REG_RSP, 40) }
        else      { enc_alu_ri(5, REG_RSP, 8) }

        let mck = g_mc_cold_prov[mi]
        if mck == 1 {
            // Load va -> R11 and vb -> RAX BEFORE touching arg regs (neither R11 nor RAX is RA-allocated!)
            load_gpr_into(g_mc_cold_va[mi], REG_R11)
            load_gpr_into(g_mc_cold_vb[mi], REG_RAX)
            if is_win {
                enc_mov_rr(REG_RCX, REG_R11)
                enc_mov_rr(REG_RDX, REG_RAX)
                enc_mov_ri64(REG_R8, g_mc_cold_sz[mi])
                enc_mov_ri64(REG_R9, g_mc_cold_line[mi])
            } else {
                enc_mov_rr(REG_RDI, REG_R11)
                enc_mov_rr(REG_RSI, REG_RAX)
                enc_mov_ri64(REG_RDX, g_mc_cold_sz[mi])
                enc_mov_ri64(REG_RCX, g_mc_cold_line[mi])
                enc_mov_ri64(REG_RAX, 0)
            }
            let pc = enc_call_rel32()
            add_reloc(RelocKind.FnCall, pc, g_rt_fn_check_prov)
        } else if mck == 2 {
            // MemCheckRange(ptr, len, flags, line)
            load_gpr_into(g_mc_cold_va[mi], REG_R11)
            if g_mc_cold_vb[mi] >= 0 {
                load_gpr_into(g_mc_cold_vb[mi], REG_RAX)
            } else {
                enc_mov_ri64(REG_RAX, g_mc_cold_sz[mi] >> 4)
            }
            let rflags = g_mc_cold_sz[mi] & 15
            if is_win {
                enc_mov_rr(REG_RCX, REG_R11)
                enc_mov_rr(REG_RDX, REG_RAX)
                enc_mov_ri64(REG_R8, rflags)
                enc_mov_ri64(REG_R9, g_mc_cold_line[mi])
            } else {
                enc_mov_rr(REG_RDI, REG_R11)
                enc_mov_rr(REG_RSI, REG_RAX)
                enc_mov_ri64(REG_RDX, rflags)
                enc_mov_ri64(REG_RCX, g_mc_cold_line[mi])
                enc_mov_ri64(REG_RAX, 0)
            }
            let pc = enc_call_rel32()
            add_reloc(RelocKind.FnCall, pc, g_rt_fn_check_range)
        } else if mck == 3 || mck == 4 {
            // ProvExpose / ProvFromInt(ptr, line)
            load_gpr_into(g_mc_cold_va[mi], REG_R11)
            if is_win {
                enc_mov_rr(REG_RCX, REG_R11)
                enc_mov_ri64(REG_RDX, g_mc_cold_line[mi])
            } else {
                enc_mov_rr(REG_RDI, REG_R11)
                enc_mov_ri64(REG_RSI, g_mc_cold_line[mi])
                enc_mov_ri64(REG_RAX, 0)
            }
            let pc = enc_call_rel32()
            if mck == 3 { add_reloc(RelocKind.FnCall, pc, g_rt_fn_prov_expose) }
            else        { add_reloc(RelocKind.FnCall, pc, g_rt_fn_prov_from_int) }
        } else if mck == 5 || mck == 7 {
            // StackObjPush(addr, sz, line) / RaceCheck(ptr, flags_sz, line)
            load_gpr_into(g_mc_cold_va[mi], REG_R11)
            if is_win {
                enc_mov_rr(REG_RCX, REG_R11)
                enc_mov_ri64(REG_RDX, g_mc_cold_sz[mi])
                enc_mov_ri64(REG_R8, g_mc_cold_line[mi])
            } else {
                enc_mov_rr(REG_RDI, REG_R11)
                enc_mov_ri64(REG_RSI, g_mc_cold_sz[mi])
                enc_mov_ri64(REG_RDX, g_mc_cold_line[mi])
                enc_mov_ri64(REG_RAX, 0)
            }
            let pc = enc_call_rel32()
            if mck == 5 { add_reloc(RelocKind.FnCall, pc, g_rt_fn_stack_push) }
            else        { add_reloc(RelocKind.FnCall, pc, g_rt_fn_race_check) }
        } else if mck == 6 {
            // StackObjPop(lo, hi, line): load va -> R11 and vb -> RAX before touching arg regs
            load_gpr_into(g_mc_cold_va[mi], REG_R11)
            load_gpr_into(g_mc_cold_vb[mi], REG_RAX)
            if is_win {
                enc_mov_rr(REG_RCX, REG_R11)
                enc_mov_rr(REG_RDX, REG_RAX)
                enc_mov_ri64(REG_R8, g_mc_cold_line[mi])
            } else {
                enc_mov_rr(REG_RDI, REG_R11)
                enc_mov_rr(REG_RSI, REG_RAX)
                enc_mov_ri64(REG_RDX, g_mc_cold_line[mi])
                enc_mov_ri64(REG_RAX, 0)
            }
            let pc = enc_call_rel32()
            add_reloc(RelocKind.FnCall, pc, g_rt_fn_stack_pop)
        } else {
            load_gpr_into(g_mc_cold_va[mi], REG_R11)
            if is_win {
                enc_mov_rr(REG_RCX, REG_R11)
                enc_mov_ri64(REG_RDX, g_mc_cold_sz[mi])
                enc_mov_ri64(REG_R8, g_mc_cold_line[mi])
            } else {
                enc_mov_rr(REG_RDI, REG_R11)
                enc_mov_ri64(REG_RSI, g_mc_cold_sz[mi])
                enc_mov_ri64(REG_RDX, g_mc_cold_line[mi])
                enc_mov_ri64(REG_RAX, 0)
            }
            let pc = enc_call_rel32()
            add_reloc(RelocKind.FnCall, pc, g_rt_fn_check_access)
        }

        if is_win { enc_alu_ri(0, REG_RSP, 40) }
        else      { enc_alu_ri(0, REG_RSP, 8) }
        enc_pop(REG_R11); enc_pop(REG_R10); enc_pop(REG_R9)
        enc_pop(REG_R8);  enc_pop(REG_RDI); enc_pop(REG_RSI)
        enc_pop(REG_RDX); enc_pop(REG_RCX); enc_pop(REG_RAX)
        let jb = enc_jmp_rel32()
        buf_patch32(&g_code, jb, g_mc_cold_res[mi] - (jb + 4))
        mi += 1
    }
    g_funcs[fi].code_size = g_code.len - g_funcs[fi].code_off
}

// --- Emit Entry Point (_start) & Codegen All Functions ---
fn codegen_program_x64() {
    if g_emit_shared == 0 && g_main_fn_idx < 0 {
        die_msg("no main() function defined")
    }

    // On Windows PE32+, automatically import kernel32.dll!ExitProcess for clean exit
    g_win_exit_ext_idx = -1
    if g_emit_shared == 0 && g_target_os == OS_WINDOWS {
        g_win_exit_ext_idx = extern_fn_add(
            fnv1a_cstr("__ficsh_win_ExitProcess"),
            "ExitProcess",
            "kernel32.dll",
            TID_VOID,
            AbiKind.Win64
        )
    }

    // Resolve optional Win64 CRT argc/argv helper (works in both --memory=off and --memory>=fast)
    if g_emit_shared == 0 && g_target_os == OS_WINDOWS {
        g_rt_fn_win_init_args = func_find(fnv1a_cstr("__ficsh_crt_win_init_args"))
    }

    // Emit _start at g_code offset 0 (omitted for --shared libraries)
    if g_emit_shared == 0 {
        if g_target_os == OS_WINDOWS {
            // Windows x64 entry: parse GetCommandLineA when main takes (argc, argv), else pass (0, null)
            if g_funcs[g_main_fn_idx].param_cnt > 0 && g_rt_fn_win_init_args >= 0 {
                enc_alu_ri(5, REG_RSP, 56)           // 32B shadow + 8B argv_out + 16B aligned
                enc_lea_disp(REG_RCX, REG_RSP, 32)   // &argv_out
                let p_args = enc_call_rel32()
                add_reloc(RelocKind.FnCall, p_args, g_rt_fn_win_init_args)
                enc_mov_rr(REG_RCX, REG_RAX)         // argc
                enc_load64(REG_RDX, REG_RSP, 32)     // argv
            } else {
                enc_alu_ri(5, REG_RSP, 40)
                enc_mov_ri64(REG_RCX, 0)
                enc_mov_ri64(REG_RDX, 0)
            }
            let p_main = enc_call_rel32()
            add_reloc(RelocKind.FnCall, p_main, g_main_fn_idx)
            if g_mem_mode >= 1 && g_rt_program_has_allocs != 0 && g_rt_fn_on_exit >= 0 {
                enc_mov_rr(REG_RCX, REG_RAX)
                let p_rt_ex = enc_call_rel32()
                add_reloc(RelocKind.FnCall, p_rt_ex, g_rt_fn_on_exit)
            }
            enc_mov32_rr(REG_RCX, REG_RAX)
            let p_exit = enc_call_rip_ind()
            add_reloc(RelocKind.ImportSlot, p_exit, g_ext_fns[g_win_exit_ext_idx].got_slot_idx)
            enc_int3()
        } else if g_target_os == OS_MACOS {
            // macOS x86-64 LC_MAIN entry: dyld calls _start(argc in rdi, argv in rsi) as a C fn
            // RSP is 8 mod 16 on entry -> push rbp aligns stack to 16 bytes for calls.
            enc_push(REG_RBP)
            enc_mov_rr(REG_RBP, REG_RSP)
            let p_main = enc_call_rel32()
            add_reloc(RelocKind.FnCall, p_main, g_main_fn_idx)
            if g_mem_mode >= 1 && g_rt_program_has_allocs != 0 && g_rt_fn_on_exit >= 0 {
                enc_mov_rr(REG_RDI, REG_RAX)
                enc_mov_ri64(REG_RAX, 0)
                let p_rt_ex = enc_call_rel32()
                add_reloc(RelocKind.FnCall, p_rt_ex, g_rt_fn_on_exit)
            }
            enc_pop(REG_RBP)
            enc_ret()
        } else {
            // Linux x86-64 entry: mov rdi,[rsp]; lea rsi,[rsp+8]; and rsp,-16; call main; [call on_exit]; mov rdi,rax; mov eax,231; syscall
            enc_load64(REG_RDI, REG_RSP, 0)
            enc_lea_disp(REG_RSI, REG_RSP, 8)
            enc_alu_ri(4, REG_RSP, -16) // and rsp, -16
            let p_main = enc_call_rel32()
            add_reloc(RelocKind.FnCall, p_main, g_main_fn_idx)
            if g_mem_mode >= 1 && g_rt_program_has_allocs != 0 && g_rt_fn_on_exit >= 0 {
                enc_mov_rr(REG_RDI, REG_RAX)
                enc_mov_ri64(REG_RAX, 0)
                let p_rt_ex = enc_call_rel32()
                add_reloc(RelocKind.FnCall, p_rt_ex, g_rt_fn_on_exit)
            }
            enc_mov_rr(REG_RDI, REG_RAX)
            enc_mov_ri64(REG_RAX, 231)  // SYS_exit_group (clean for both static & dynamic/threaded)
            enc_syscall()
        }
    }

    g_cfi_first_fn = -1
    g_cfi_last_fn = -1
    var cfi_s: i64 = 0
    while cfi_s < g_func_cnt {
        if g_funcs[cfi_s].defined != 0 {
            if g_cfi_first_fn < 0 { g_cfi_first_fn = cfi_s }
            g_cfi_last_fn = cfi_s
        }
        cfi_s += 1
    }
    var fi: i64 = 0
    while fi < g_func_cnt {
        if g_funcs[fi].defined != 0 {
            codegen_fn(fi)
        }
        fi += 1
    }
}

fn eprint_hex_byte(b: u8) {
    let hex = "0123456789abcdef"
    var out: [2]u8
    out[0] = hex[((b as i64) >> 4) & 15]
    out[1] = hex[(b as i64) & 15]
    write_all(2, &out[0], 2)
}

fn asm_dump_program() {
    eprint_cstr("=== MACHINE CODE SUMMARY (--dump-asm) ===\n")
    eprint_cstr("Total .text bytes: "); eprint_i64(g_code.len); eprint_cstr("\n")
    var fi: i64 = 0
    while fi < g_func_cnt {
        if g_funcs[fi].defined != 0 && g_funcs[fi].is_runtime_fn == 0 {
            eprint_cstr("fn ")
            if g_funcs[fi].name_ptr != null && g_funcs[fi].name_len > 0 {
                eprint_str(g_funcs[fi].name_ptr, g_funcs[fi].name_len)
            } else {
                eprint_cstr("<anon>")
            }
            eprint_cstr("  off="); eprint_i64(g_funcs[fi].code_off)
            eprint_cstr("  size="); eprint_i64(g_funcs[fi].code_size)
            eprint_cstr(" B:\n  ")
            var k: i64 = 0
            while k < g_funcs[fi].code_size {
                if k > 0 && (k & 15) == 0 { eprint_cstr("\n  ") }
                eprint_hex_byte(g_code.data[g_funcs[fi].code_off + k])
                eprint_cstr(" ")
                k += 1
            }
            eprint_cstr("\n")
        }
        fi += 1
    }
}
