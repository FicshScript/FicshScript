// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// FicshScript Compiler (ficshc) - Native AArch64 Backend (ARMv8-A)
// Supports:
//   - AAPCS64     (aarch64-linux, aarch64-android)
//   - DarwinARM64 (aarch64-macos: variadic-on-stack, packed fixed stack args)
//   - Hard x18 reservation (NEVER in RA pools, scratch, or emitted code)
//   - Bottom-anchored positive-offset frames (32KB single-insn scaled access)
//   - Cortex-A53 errata 843419 & 835769 safe under --cpu=baseline
//   - ARMv8.0-A LL/SC & --cpu=lse ARMv8.1-A atomics (with narrow CAS sign-ext)
//   - Full 128-bit NEON SIMD (exact x86-64 f32x4 VHAdd order, v8..v15 scalar only)

fn a64_effective_abi(abi: i64) -> i64 {
    if abi == AbiKind.AAPCS64     { return AbiKind.AAPCS64 }
    if abi == AbiKind.DarwinARM64 { return AbiKind.DarwinARM64 }
    if g_target_os == OS_MACOS    { return AbiKind.DarwinARM64 }
    return AbiKind.AAPCS64
}

// Recursively classify Homogeneous Floating-point / Short-Vector Aggregates (HFA/HVA).
// Returns total leaf count (1..4) and writes element size (4, 8, or 16) to out_esz, or 0 if not HFA/HVA.
fn a64_hfa_walk(tid: i64, out_esz: *i64) -> i64 {
    let k = g_types[tid].kind
    if k == TypeKind.F32 {
        if out_esz[0] == 0 { out_esz[0] = 4 }
        if out_esz[0] != 4 { return -1 }
        return 1
    }
    if k == TypeKind.F64 {
        if out_esz[0] == 0 { out_esz[0] = 8 }
        if out_esz[0] != 8 { return -1 }
        return 1
    }
    if type_is_simd(tid) && !type_is_avx2(tid) {
        if out_esz[0] == 0 { out_esz[0] = 16 }
        if out_esz[0] != 16 { return -1 }
        return 1
    }
    if k == TypeKind.Array {
        let cnt = g_types[tid].count
        if cnt <= 0 || cnt > 4 { return -1 }
        let sub = a64_hfa_walk(g_types[tid].inner, out_esz)
        if sub <= 0 { return -1 }
        let total = sub * cnt
        if total > 4 { return -1 }
        return total
    }
    if k == TypeKind.Struct {
        let sid = g_types[tid].count
        let fstart = g_structs[sid].field_start
        let fcnt   = g_structs[sid].field_count
        if fcnt <= 0 { return -1 }
        var total: i64 = 0
        var fi: i64 = 0
        while fi < fcnt {
            let sub = a64_hfa_walk(g_fields[fstart + fi].type_id, out_esz)
            if sub <= 0 { return -1 }
            total += sub
            if total > 4 { return -1 }
            fi += 1
        }
        return total
    }
    return -1
}

fn a64_hfa_info(tid: i64, out_esz: *i64) -> i64 {
    out_esz[0] = 0
    if !type_is_aggregate(tid) { return 0 }
    let cnt = a64_hfa_walk(tid, out_esz)
    if cnt <= 0 || cnt > 4 { return 0 }
    if type_sizeof(tid) != cnt * out_esz[0] { return 0 }
    return cnt
}

fn a64_uses_sret(tid: i64) -> bool {
    if !type_is_aggregate(tid) { return false }
    var esz: i64 = 0
    if a64_hfa_info(tid, &esz) > 0 { return false }
    return type_sizeof(tid) > 16
}

// --- Register Allocator Setup for AArch64 via shared ra_core.fs TargetRADesc ---
fn a64_ra_allocate_fn(fi: i64) {
    var desc: TargetRADesc
    mem_zero((&desc) as *u8, sizeof(TargetRADesc))
    desc.is_arm64 = 1
    desc.is_win = 0
    if a64_uses_sret(g_funcs[fi].ret_tid) { desc.uses_sret = 1 }
    desc.imm_fold_mode = 1        // 12-bit unsigned immediates (0..4095) + shift immediates
    desc.frame_positive_offs = 1  // Bottom-anchored positive x29-relative offsets (32KB reach)

    // Callee-saved GPRs: x19..x28 (10 registers; x18 strictly EXCLUDED)
    var r: i64 = 19
    while r <= 28 {
        desc.gpr_cs[desc.gpr_cs_cnt] = r
        desc.gpr_cs_cnt += 1
        r += 1
    }

    // Caller-saved GPRs: x9..x15 + x5..x7 (10 registers; x5..x7 excluded from param_tmp so prologue param copies stay clobber-free; x18 strictly EXCLUDED)
    r = 9
    while r <= 15 {
        desc.gpr_tmp[desc.gpr_tmp_cnt] = r
        desc.gpr_tmp_cnt += 1
        desc.param_tmp[desc.param_tmp_cnt] = r
        desc.param_tmp_cnt += 1
        r += 1
    }
    r = 5
    while r <= 7 {
        desc.gpr_tmp[desc.gpr_tmp_cnt] = r
        desc.gpr_tmp_cnt += 1
        r += 1
    }

    // Callee-saved FP: v8..v15 (d8..d15 ONLY -> callee_fp_saves_v128 = 0)
    desc.callee_fp_saves_v128 = 0
    desc.callee_fp_saves_v256 = 0
    r = 8
    while r <= 15 {
        desc.fp_cs[desc.fp_cs_cnt] = r
        desc.fp_cs_cnt += 1
        r += 1
    }

    // Caller-saved FP/NEON: v16..v31 (16 registers; disjoint from v0..v7 params & v0..v3 scratch)
    r = 16
    while r <= 31 {
        desc.fp_tmp[desc.fp_tmp_cnt] = r
        desc.fp_tmp_cnt += 1
        desc.fp_param_tmp[desc.fp_param_tmp_cnt] = r
        desc.fp_param_tmp_cnt += 1
        r += 1
    }

    ra_allocate_fn_desc(fi, &desc)
}

// --- Vreg Load / Store Helpers (Positive x29 Offsets) ---
fn a64_load_gpr(v: i64, scratch: i64) -> i64 {
    let hr = g_ra_reg[v]
    if hr >= 0 { return hr }
    a64_ldr64(scratch, A64_FP, g_ra_spill[v])
    return scratch
}

fn a64_load_gpr_into(v: i64, dst_reg: i64) {
    let hr = g_ra_reg[v]
    if hr >= 0 {
        a64_mov_rr(dst_reg, hr)
    } else {
        a64_ldr64(dst_reg, A64_FP, g_ra_spill[v])
    }
}

fn a64_store_gpr_from(v: i64, src_reg: i64) {
    if v < 0 { return }
    let hr = g_ra_reg[v]
    if hr >= 0 {
        a64_mov_rr(hr, src_reg)
    } else {
        a64_str64(src_reg, A64_FP, g_ra_spill[v])
    }
}

fn a64_load_fp(v: i64, scratch: i64) -> i64 {
    let hr = g_ra_reg[v]
    if hr >= 0 { return hr }
    let tid = g_ra_tid[v]
    if tid == TID_F32      { a64_ldr_f32(scratch, A64_FP, g_ra_spill[v]) }
    else if tid == TID_F64 { a64_ldr_f64(scratch, A64_FP, g_ra_spill[v]) }
    else                   { a64_ldr_v128(scratch, A64_FP, g_ra_spill[v]) }
    return scratch
}

fn a64_load_fp_into(v: i64, dst_v: i64) {
    let hr = g_ra_reg[v]
    let tid = g_ra_tid[v]
    if hr >= 0 {
        if tid == TID_F32      { a64_fmov_ff(0, dst_v, hr) }
        else if tid == TID_F64 { a64_fmov_ff(1, dst_v, hr) }
        else                   { a64_vmov16b(dst_v, hr) }
    } else {
        if tid == TID_F32      { a64_ldr_f32(dst_v, A64_FP, g_ra_spill[v]) }
        else if tid == TID_F64 { a64_ldr_f64(dst_v, A64_FP, g_ra_spill[v]) }
        else                   { a64_ldr_v128(dst_v, A64_FP, g_ra_spill[v]) }
    }
}

fn a64_store_fp_from(v: i64, src_v: i64) {
    if v < 0 { return }
    let hr = g_ra_reg[v]
    let tid = g_ra_tid[v]
    if hr >= 0 {
        if tid == TID_F32      { a64_fmov_ff(0, hr, src_v) }
        else if tid == TID_F64 { a64_fmov_ff(1, hr, src_v) }
        else                   { a64_vmov16b(hr, src_v) }
    } else {
        if tid == TID_F32      { a64_str_f32(src_v, A64_FP, g_ra_spill[v]) }
        else if tid == TID_F64 { a64_str_f64(src_v, A64_FP, g_ra_spill[v]) }
        else                   { a64_str_v128(src_v, A64_FP, g_ra_spill[v]) }
    }
}

// Normalize narrow 8/16/32-bit integer register according to exact signed/unsigned type
fn a64_normalize_narrow(dst: i64, src: i64, tid: i64) {
    let k = g_types[tid].kind
    if k == TypeKind.I8                         { a64_sxtb(dst, src) }
    else if k == TypeKind.U8 || k == TypeKind.Bool { a64_uxtb(dst, src) }
    else if k == TypeKind.I16                   { a64_sxth(dst, src) }
    else if k == TypeKind.U16                   { a64_uxth(dst, src) }
    else if k == TypeKind.I32                   { a64_sxtw(dst, src) }
    else if k == TypeKind.U32                   { a64_mov32_rr(dst, src) }
    else if dst != src                          { a64_mov_rr(dst, src) }
}

fn a64_emit_typed_load(dst_v: i64, base: i64, disp: i64, tid: i64) {
    if type_is_xmm(tid) {
        var dv: i64 = 0
        if g_ra_reg[dst_v] >= 0 { dv = g_ra_reg[dst_v] }
        if tid == TID_F32      { a64_ldr_f32(dv, base, disp) }
        else if tid == TID_F64 { a64_ldr_f64(dv, base, disp) }
        else                   { a64_ldr_v128(dv, base, disp) }
        if g_ra_reg[dst_v] < 0 { a64_store_fp_from(dst_v, dv) }
        return
    }
    var dr: i64 = A64_X0
    if g_ra_reg[dst_v] >= 0 { dr = g_ra_reg[dst_v] }
    let k = g_types[tid].kind
    if k == TypeKind.I8                         { a64_ldrsb(dr, base, disp) }
    else if k == TypeKind.U8 || k == TypeKind.Bool { a64_ldrb(dr, base, disp) }
    else if k == TypeKind.I16                   { a64_ldrsh(dr, base, disp) }
    else if k == TypeKind.U16                   { a64_ldrh(dr, base, disp) }
    else if k == TypeKind.I32                   { a64_ldrsw(dr, base, disp) }
    else if k == TypeKind.U32                   { a64_ldr32(dr, base, disp) }
    else                                        { a64_ldr64(dr, base, disp) }
    if g_ra_reg[dst_v] < 0 { a64_store_gpr_from(dst_v, dr) }
}

fn a64_emit_typed_store(base: i64, disp: i64, val_v: i64, tid: i64) {
    if type_is_xmm(tid) {
        let vr = a64_load_fp(val_v, 0)
        if tid == TID_F32      { a64_str_f32(vr, base, disp) }
        else if tid == TID_F64 { a64_str_f64(vr, base, disp) }
        else                   { a64_str_v128(vr, base, disp) }
        return
    }
    let vr = a64_load_gpr(val_v, A64_X1)
    let sz = type_sizeof(tid)
    if sz == 1      { a64_strb(vr, base, disp) }
    else if sz == 2 { a64_strh(vr, base, disp) }
    else if sz == 4 { a64_str32(vr, base, disp) }
    else            { a64_str64(vr, base, disp) }
}

// Inline byte-exact memcpy from src (x1) to dst (x0), clobbers x0, x1, x2, x3
fn a64_emit_memcpy_x0_x1(sz: i64) {
    if sz <= 0 { return }
    if sz <= 64 {
        var off: i64 = 0
        while off + 16 <= sz {
            a64_ldp64(A64_X2, A64_X3, A64_X1, off)
            a64_stp64(A64_X2, A64_X3, A64_X0, off)
            off += 16
        }
        while off + 8 <= sz {
            a64_ldr64(A64_X2, A64_X1, off)
            a64_str64(A64_X2, A64_X0, off)
            off += 8
        }
        if off + 4 <= sz {
            a64_ldr32(A64_X2, A64_X1, off)
            a64_str32(A64_X2, A64_X0, off)
            off += 4
        }
        if off + 2 <= sz {
            a64_ldrh(A64_X2, A64_X1, off)
            a64_strh(A64_X2, A64_X0, off)
            off += 2
        }
        if off < sz {
            a64_ldrb(A64_X2, A64_X1, off)
            a64_strb(A64_X2, A64_X0, off)
        }
        return
    }
    // Word loop (8B chunks) + byte tail
    let words = sz >> 3
    let rem   = sz & 7
    a64_mov_ri64(A64_X3, words)
    let loop8 = g_code.len
    a64_ldr64(A64_X2, A64_X1, 0)
    a64_str64(A64_X2, A64_X0, 0)
    a64_add_imm(A64_X0, A64_X0, 8)
    a64_add_imm(A64_X1, A64_X1, 8)
    a64_sub_imm(A64_X3, A64_X3, 1)
    let jb = a64_cbnz_patch(A64_X3)
    a64_patch_branch(jb, loop8)
    var roff: i64 = 0
    while roff < rem {
        a64_ldrb(A64_X2, A64_X1, roff)
        a64_strb(A64_X2, A64_X0, roff)
        roff += 1
    }
}

// Inline byte-exact memzero at dst (x0), clobbers x0, x3
fn a64_emit_memzero_x0(sz: i64) {
    if sz <= 0 { return }
    if sz <= 64 {
        var off: i64 = 0
        while off + 16 <= sz {
            a64_stp64(A64_XZR, A64_XZR, A64_X0, off)
            off += 16
        }
        while off + 8 <= sz {
            a64_str64(A64_XZR, A64_X0, off)
            off += 8
        }
        if off + 4 <= sz { a64_str32(A64_XZR, A64_X0, off); off += 4 }
        if off + 2 <= sz { a64_strh(A64_XZR, A64_X0, off); off += 2 }
        if off < sz      { a64_strb(A64_XZR, A64_X0, off) }
        return
    }
    let words = sz >> 3
    let rem   = sz & 7
    a64_mov_ri64(A64_X3, words)
    let loop8 = g_code.len
    a64_str64(A64_XZR, A64_X0, 0)
    a64_add_imm(A64_X0, A64_X0, 8)
    a64_sub_imm(A64_X3, A64_X3, 1)
    let jb = a64_cbnz_patch(A64_X3)
    a64_patch_branch(jb, loop8)
    var roff: i64 = 0
    while roff < rem {
        a64_strb(A64_XZR, A64_X0, roff)
        roff += 1
    }
}

// Load `nbytes` (1..8) little-endian bytes from [base + disp] into dst_reg (clobbers A64_S0/A64_S1)
fn a64_load_le_bytes(dst_reg: i64, base: i64, disp: i64, nbytes: i64) {
    if nbytes == 8 { a64_ldr64(dst_reg, base, disp); return }
    if nbytes == 4 { a64_ldr32(dst_reg, base, disp); return }
    if nbytes == 2 { a64_ldrh(dst_reg, base, disp); return }
    if nbytes == 1 { a64_ldrb(dst_reg, base, disp); return }
    // General 3/5/6/7-byte little-endian pack (never over-reads past struct end)
    a64_movz(dst_reg, 0, 0)
    var k = nbytes - 1
    while k >= 0 {
        a64_lsl_imm(dst_reg, dst_reg, 8)
        a64_ldrb(A64_S0, base, disp + k)
        a64_orr_rr(dst_reg, dst_reg, A64_S0)
        k -= 1
    }
}

// Store `nbytes` (1..8) little-endian bytes from src_reg to [base + disp] (clobbers A64_S0/A64_S1)
fn a64_store_le_bytes(base: i64, disp: i64, src_reg: i64, nbytes: i64) {
    if nbytes == 8 { a64_str64(src_reg, base, disp); return }
    if nbytes == 4 { a64_str32(src_reg, base, disp); return }
    if nbytes == 2 { a64_strh(src_reg, base, disp); return }
    if nbytes == 1 { a64_strb(src_reg, base, disp); return }
    a64_mov_rr(A64_S0, src_reg)
    var k: i64 = 0
    while k < nbytes {
        a64_strb(A64_S0, base, disp + k)
        a64_lsr_imm(A64_S0, A64_S0, 8)
        k += 1
    }
}

fn a64_cmp_cc_int(op: i64) -> i64 {
    if op == IROp.Eq  { return A64_CC_EQ }
    if op == IROp.Ne  { return A64_CC_NE }
    if op == IROp.SLt { return A64_CC_LT }
    if op == IROp.SLe { return A64_CC_LE }
    if op == IROp.SGt { return A64_CC_GT }
    if op == IROp.SGe { return A64_CC_GE }
    if op == IROp.ULt { return A64_CC_CC }
    if op == IROp.ULe { return A64_CC_LS }
    if op == IROp.UGt { return A64_CC_HI }
    return A64_CC_CS // UGe
}

fn a64_cmp_cc_fp(op: i64) -> i64 {
    if op == IROp.FEq { return A64_CC_EQ }
    if op == IROp.FNe { return A64_CC_NE }
    if op == IROp.FLt { return A64_CC_MI } // NaN-safe
    if op == IROp.FLe { return A64_CC_LS } // NaN-safe
    if op == IROp.FGt { return A64_CC_GT } // NaN-safe
    return A64_CC_GE                       // FGe, NaN-safe
}

// --- Outgoing Call & Syscall Lowering (AAPCS64 + DarwinARM64) ---
fn a64_emit_call_or_syscall(call_inst: *IRInst, arg_v: *i64, arg_t: *i64, acnt: i64) {
    let op = call_inst.op

    // Fast direct-register call path: skips [sp + g_call_stage_off] round-trips for scalar GPR + FP/SIMD calls
    if (op == IROp.Call || op == IROp.CallExtern) && !type_is_aggregate(call_inst.tid) && call_inst.sret < 0 {
        var is_var_f: bool = false
        if op == IROp.CallExtern && g_ext_fns[call_inst.imm].is_variadic != 0 { is_var_f = true }
        if !is_var_f {
            var can_direct: bool = true
            var g_cnt: i64 = 0
            var f_cnt: i64 = 0
            var fi: i64 = 0
            while fi < acnt {
                let at = arg_t[fi]
                if type_is_aggregate(at) { can_direct = false; break }
                if type_is_xmm(at) {
                    if f_cnt >= 8 { can_direct = false; break }
                    let sr = g_ra_reg[arg_v[fi]]
                    if sr >= 0 && sr < f_cnt { can_direct = false; break }
                    f_cnt += 1
                } else {
                    if g_cnt >= 8 { can_direct = false; break }
                    let sr = g_ra_reg[arg_v[fi]]
                    if sr >= 0 && sr < g_cnt { can_direct = false; break }
                    g_cnt += 1
                }
                fi += 1
            }
            if can_direct {
                var gi: i64 = 0
                var xi: i64 = 0
                fi = 0
                while fi < acnt {
                    if type_is_xmm(arg_t[fi]) {
                        a64_load_fp_into(arg_v[fi], xi)
                        xi += 1
                    } else {
                        a64_load_gpr_into(arg_v[fi], gi)
                        gi += 1
                    }
                    fi += 1
                }
                if op == IROp.Call {
                    let p = a64_bl_patch()
                    add_reloc_fmt(RelocKind.FnCall, RelocFmt.Arm64Bl26, p, call_inst.imm)
                } else {
                    let p = a64_adrp_ldr64(A64_S0)
                    add_reloc_fmt(RelocKind.ImportSlot, RelocFmt.Arm64AdrpLdr64, p, g_ext_fns[call_inst.imm].got_slot_idx)
                    a64_blr(A64_S0)
                }
                if call_inst.dst >= 0 && call_inst.tid != TID_VOID {
                    if type_is_xmm(call_inst.tid) {
                        a64_store_fp_from(call_inst.dst, 0)
                    } else if op == IROp.CallExtern {
                        a64_normalize_narrow(A64_X0, A64_X0, call_inst.tid)
                        a64_store_gpr_from(call_inst.dst, A64_X0)
                    } else {
                        a64_store_gpr_from(call_inst.dst, A64_X0)
                    }
                }
                return
            }
        }
    }

    // Stage all argument values into conflict-free [sp + g_call_stage_off + k*16]
    var i: i64 = 0
    while i < acnt {
        let soff = g_call_stage_off + i * 16
        let at = arg_t[i]
        if type_is_xmm(at) {
            let vr = a64_load_fp(arg_v[i], 0)
            if at == TID_F32      { a64_str_f32(vr, A64_SP, soff) }
            else if at == TID_F64 { a64_str_f64(vr, A64_SP, soff) }
            else                  { a64_str_v128(vr, A64_SP, soff) }
        } else {
            let gr = a64_load_gpr(arg_v[i], A64_X0)
            a64_str64(gr, A64_SP, soff)
        }
        i += 1
    }
    let sret_stage_off = g_call_stage_off + acnt * 16
    if call_inst.sret >= 0 {
        let sr = a64_load_gpr(call_inst.sret, A64_X0)
        a64_str64(sr, A64_SP, sret_stage_off)
    }
    let fn_stage_off = g_call_stage_off + (acnt + 1) * 16
    if op == IROp.CallInd {
        let fr = a64_load_gpr(call_inst.a, A64_X0)
        a64_str64(fr, A64_SP, fn_stage_off)
    }

    // Direct Linux/Android AArch64 Syscall: x8 = sysno, x0..x5 = args 0..5, svc #0
    if op == IROp.Syscall {
        if acnt > 0 { a64_ldr64(A64_X8, A64_SP, g_call_stage_off) }
        var k: i64 = 1
        while k < acnt && k <= 6 {
            a64_ldr64(k - 1, A64_SP, g_call_stage_off + k * 16)
            k += 1
        }
        a64_svc0()
        if call_inst.dst >= 0 { a64_store_gpr_from(call_inst.dst, A64_X0) }
        return
    }

    var abi_hint: i64 = AbiKind.Default
    var is_variadic: bool = false
    var fixed_cnt: i64 = acnt
    if op == IROp.Call {
        abi_hint = g_funcs[call_inst.imm].abi
        fixed_cnt = g_funcs[call_inst.imm].param_cnt
    } else if op == IROp.CallExtern {
        abi_hint = g_ext_fns[call_inst.imm].abi
        is_variadic = (g_ext_fns[call_inst.imm].is_variadic != 0)
        fixed_cnt = g_ext_fns[call_inst.imm].param_cnt
    }
    let is_darwin = (a64_effective_abi(abi_hint) == AbiKind.DarwinARM64)
    let use_sret  = a64_uses_sret(call_inst.tid)

    // Pass A: Place stack-passed arguments FIRST (before loading x0..x7 / v0..v7)
    var ngrn: i64 = 0
    var nsrn: i64 = 0
    var nsaa: i64 = 0
    i = 0
    while i < acnt {
        let soff = g_call_stage_off + i * 16
        let at = arg_t[i]
        let is_vararg = is_darwin && is_variadic && (i >= fixed_cnt)

        if type_is_aggregate(at) {
            let sz = type_sizeof(at)
            var esz: i64 = 0
            let hcnt = a64_hfa_info(at, &esz)
            if hcnt > 0 {
                if !is_vararg && nsrn + hcnt <= 8 {
                    nsrn += hcnt
                } else {
                    if !is_vararg { nsrn = 8 }
                    var al = esz
                    if !is_darwin && al < 8 { al = 8 }
                    if is_vararg && al < 8  { al = 8 }
                    nsaa = align_up(nsaa, al)
                    a64_ldr64(A64_X1, A64_SP, soff)
                    a64_add_any(A64_X0, A64_SP, nsaa)
                    a64_emit_memcpy_x0_x1(sz)
                    if is_darwin && !is_vararg { nsaa += sz } else { nsaa += align_up(sz, 8) }
                }
            } else if sz <= 16 {
                let nregs = (sz + 7) / 8
                var al_g = ngrn
                if type_alignof(at) >= 16 && (al_g & 1) != 0 && !is_darwin { al_g += 1 }
                if !is_vararg && al_g + nregs <= 8 {
                    ngrn = al_g + nregs
                } else {
                    if !is_vararg { ngrn = 8 }
                    var al = type_alignof(at)
                    if !is_darwin && al < 8 { al = 8 }
                    if is_vararg && al < 8  { al = 8 }
                    nsaa = align_up(nsaa, al)
                    a64_ldr64(A64_X1, A64_SP, soff)
                    a64_add_any(A64_X0, A64_SP, nsaa)
                    a64_emit_memcpy_x0_x1(sz)
                    if is_darwin && !is_vararg { nsaa += sz } else { nsaa += align_up(sz, 8) }
                }
            } else {
                // >16B non-HFA composite passed by pointer
                if !is_vararg && ngrn < 8 {
                    ngrn += 1
                } else {
                    if !is_vararg { ngrn = 8 }
                    nsaa = align_up(nsaa, 8)
                    a64_ldr64(A64_X0, A64_SP, soff)
                    a64_str64(A64_X0, A64_SP, nsaa)
                    nsaa += 8
                }
            }
        } else if type_is_xmm(at) {
            if !is_vararg && nsrn < 8 {
                nsrn += 1
            } else {
                if !is_vararg { nsrn = 8 }
                let sz = type_sizeof(at)
                var al = sz
                if !is_darwin && al < 8 { al = 8 }
                if is_vararg && al < 8  { al = 8 }
                nsaa = align_up(nsaa, al)
                if at == TID_F32 && !is_vararg {
                    a64_ldr_f32(0, A64_SP, soff)
                    a64_str_f32(0, A64_SP, nsaa)
                } else if at == TID_F32 && is_vararg {
                    // C default argument promotion: variadic float promoted to double on stack
                    a64_ldr_f32(0, A64_SP, soff)
                    a64_fcvt_d_s(0, 0)
                    a64_str_f64(0, A64_SP, nsaa)
                } else if at == TID_F64 {
                    a64_ldr_f64(0, A64_SP, soff)
                    a64_str_f64(0, A64_SP, nsaa)
                } else {
                    a64_ldr_v128(0, A64_SP, soff)
                    a64_str_v128(0, A64_SP, nsaa)
                }
                if is_darwin && !is_vararg { nsaa += sz } else if sz > 8 { nsaa += 16 } else { nsaa += 8 }
            }
        } else {
            if !is_vararg && ngrn < 8 {
                ngrn += 1
            } else {
                if !is_vararg { ngrn = 8 }
                let sz = type_sizeof(at)
                var al = sz
                if !is_darwin || is_vararg { al = 8 }
                nsaa = align_up(nsaa, al)
                a64_ldr64(A64_X0, A64_SP, soff)
                if is_darwin && !is_vararg && sz == 1      { a64_strb(A64_X0, A64_SP, nsaa); nsaa += 1 }
                else if is_darwin && !is_vararg && sz == 2 { a64_strh(A64_X0, A64_SP, nsaa); nsaa += 2 }
                else if is_darwin && !is_vararg && sz == 4 { a64_str32(A64_X0, A64_SP, nsaa); nsaa += 4 }
                else                                       { a64_str64(A64_X0, A64_SP, nsaa); nsaa += 8 }
            }
        }
        i += 1
    }

    // Pass B: Load register-passed arguments into x0..x7 & v0..v7
    ngrn = 0
    nsrn = 0
    i = 0
    while i < acnt {
        let soff = g_call_stage_off + i * 16
        let at = arg_t[i]
        let is_vararg = is_darwin && is_variadic && (i >= fixed_cnt)
        if is_vararg { i += 1; continue }

        if type_is_aggregate(at) {
            let sz = type_sizeof(at)
            var esz: i64 = 0
            let hcnt = a64_hfa_info(at, &esz)
            if hcnt > 0 {
                if nsrn + hcnt <= 8 {
                    a64_ldr64(A64_S0, A64_SP, soff)
                    var hi: i64 = 0
                    while hi < hcnt {
                        if esz == 4      { a64_ldr_f32(nsrn + hi, A64_S0, hi * 4) }
                        else if esz == 8 { a64_ldr_f64(nsrn + hi, A64_S0, hi * 8) }
                        else             { a64_ldr_v128(nsrn + hi, A64_S0, hi * 16) }
                        hi += 1
                    }
                    nsrn += hcnt
                } else {
                    nsrn = 8
                }
            } else if sz <= 16 {
                let nregs = (sz + 7) / 8
                var al_g = ngrn
                if type_alignof(at) >= 16 && (al_g & 1) != 0 && !is_darwin { al_g += 1 }
                if al_g + nregs <= 8 {
                    a64_ldr64(A64_X8, A64_SP, soff)
                    var rem0 = sz
                    if rem0 > 8 { rem0 = 8 }
                    a64_load_le_bytes(al_g, A64_X8, 0, rem0)
                    if sz > 8 {
                        a64_load_le_bytes(al_g + 1, A64_X8, 8, sz - 8)
                    }
                    ngrn = al_g + nregs
                } else {
                    ngrn = 8
                }
            } else {
                if ngrn < 8 {
                    a64_ldr64(ngrn, A64_SP, soff)
                    ngrn += 1
                } else {
                    ngrn = 8
                }
            }
        } else if type_is_xmm(at) {
            if nsrn < 8 {
                if at == TID_F32      { a64_ldr_f32(nsrn, A64_SP, soff) }
                else if at == TID_F64 { a64_ldr_f64(nsrn, A64_SP, soff) }
                else                  { a64_ldr_v128(nsrn, A64_SP, soff) }
                nsrn += 1
            }
        } else {
            if ngrn < 8 {
                a64_ldr64(ngrn, A64_SP, soff)
                ngrn += 1
            }
        }
        i += 1
    }

    // Hidden sret pointer goes in x8 (AAPCS64 & DarwinARM64)
    if use_sret {
        a64_ldr64(A64_X8, A64_SP, sret_stage_off)
    }

    // Emit Call / Inline GOT CallExtern / Indirect CallInd
    if op == IROp.Call {
        let p = a64_bl_patch()
        add_reloc_fmt(RelocKind.FnCall, RelocFmt.Arm64Bl26, p, call_inst.imm)
    } else if op == IROp.CallExtern {
        let p = a64_adrp_ldr64(A64_S0)
        add_reloc_fmt(RelocKind.ImportSlot, RelocFmt.Arm64AdrpLdr64, p, g_ext_fns[call_inst.imm].got_slot_idx)
        a64_blr(A64_S0)
    } else {
        a64_ldr64(A64_S0, A64_SP, fn_stage_off)
        a64_blr(A64_S0)
    }

    // Collect return value
    if type_is_aggregate(call_inst.tid) {
        if !use_sret && call_inst.sret >= 0 {
            let sz = type_sizeof(call_inst.tid)
            a64_ldr64(A64_X8, A64_SP, sret_stage_off)
            var esz: i64 = 0
            let hcnt = a64_hfa_info(call_inst.tid, &esz)
            if hcnt > 0 {
                var hi: i64 = 0
                while hi < hcnt {
                    if esz == 4      { a64_str_f32(hi, A64_X8, hi * 4) }
                    else if esz == 8 { a64_str_f64(hi, A64_X8, hi * 8) }
                    else             { a64_str_v128(hi, A64_X8, hi * 16) }
                    hi += 1
                }
            } else {
                var rem0 = sz
                if rem0 > 8 { rem0 = 8 }
                a64_store_le_bytes(A64_X8, 0, A64_X0, rem0)
                if sz > 8 {
                    a64_store_le_bytes(A64_X8, 8, A64_X1, sz - 8)
                }
            }
        }
    } else if call_inst.dst >= 0 && call_inst.tid != TID_VOID {
        if type_is_xmm(call_inst.tid) {
            a64_store_fp_from(call_inst.dst, 0)
        } else {
            a64_normalize_narrow(A64_X0, A64_X0, call_inst.tid)
            a64_store_gpr_from(call_inst.dst, A64_X0)
        }
    }
}

// --- Per-Function AArch64 Codegen ---
fn a64_codegen_fn(fi: i64) {
    a64_ra_allocate_fn(fi)
    g_mc_cold_cnt = 0

    // Align function entry to 16 bytes with A64 NOPs (+ 4-byte CFI signature prefix for addr_taken fns)
    while (g_code.len & 15) != 0 {
        a64_nop()
    }
    if g_mem_mode >= 2 && g_emit_shared == 0 && g_funcs[fi].addr_taken != 0 {
        a64_nop(); a64_nop(); a64_nop()
        a64_emit(cfi_sig_hash_fn(fi))
    }
    g_funcs[fi].code_off = g_code.len

    let is_darwin = (a64_effective_abi(g_funcs[fi].abi) == AbiKind.DarwinARM64)
    let fn_use_sret = a64_uses_sret(g_funcs[fi].ret_tid)
    let sstart = g_funcs[fi].slot_start
    let pcnt   = g_funcs[fi].param_cnt
    let start  = g_funcs[fi].ir_start
    let cnt    = g_funcs[fi].ir_count

    // Check if AArch64 leaf function can be completely frameless (0 prologue, bare `ret`)
    var is_frameless_leaf: bool = false
    if g_has_calls == 0 && g_used_callee_gpr == 0 && g_used_callee_xmm == 0 &&
       g_arm_frame_sz == 16 && !fn_use_sret {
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
        if pic > 8 || pfc > 8 { fl_ok = false }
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

    // --- Prologue: Bottom-Anchored Positive-Offset Frame (omitted for frameless leaf!) ---
    var cs_gprs: [12]i64
    var cs_gpr_cnt: i64 = 0
    var cs_fps: [10]i64
    var cs_fp_cnt: i64 = 0
    var fp_save_start: i64 = 16
    var r: i64 = 19
    var k: i64 = 0
    if !is_frameless_leaf {
        a64_add_any(A64_SP, A64_SP, -g_arm_frame_sz)
        if g_arm_fp_off <= 504 {
            a64_stp64(A64_FP, A64_LR, A64_SP, g_arm_fp_off)
            a64_add_any(A64_FP, A64_SP, g_arm_fp_off)
        } else {
            a64_add_any(A64_S0, A64_SP, g_arm_fp_off)
            a64_stp64(A64_FP, A64_LR, A64_S0, 0)
            a64_mov_rr(A64_FP, A64_S0)
        }

        // Save used callee-saved GPRs x19..x28 in pairs at [x29 + 16 ..]
        r = 19
        while r <= 28 {
            if (g_used_callee_gpr & (1 << r)) != 0 {
                cs_gprs[cs_gpr_cnt] = r
                cs_gpr_cnt += 1
            }
            r += 1
        }
        var save_off: i64 = 16
        k = 0
        while k + 1 < cs_gpr_cnt {
            a64_stp64(cs_gprs[k], cs_gprs[k + 1], A64_FP, save_off)
            save_off += 16
            k += 2
        }
        if k < cs_gpr_cnt {
            a64_str64(cs_gprs[k], A64_FP, save_off)
            save_off += 16
        }

        // Save used callee-saved FP d8..d15 in pairs right after GPRs
        r = 8
        while r <= 15 {
            if (g_used_callee_xmm & (1 << r)) != 0 {
                cs_fps[cs_fp_cnt] = r
                cs_fp_cnt += 1
            }
            r += 1
        }
        fp_save_start = save_off
        k = 0
        while k + 1 < cs_fp_cnt {
            a64_stp_f64(cs_fps[k], cs_fps[k + 1], A64_FP, save_off)
            save_off += 16
            k += 2
        }
        if k < cs_fp_cnt {
            a64_str_f64(cs_fps[k], A64_FP, save_off)
            save_off += 16
        }

        // Save hidden sret pointer (x8) if returning >16B non-HFA aggregate
        if fn_use_sret {
            a64_str64(A64_X8, A64_FP, g_sret_slot_off)
        }
    }

    // Receive incoming ABI parameters (caller's SP = x29 + (g_arm_frame_sz - g_arm_fp_off))
    let caller_sp_off = g_arm_frame_sz - g_arm_fp_off
    var ngrn: i64 = 0
    var nsrn: i64 = 0
    var nsaa: i64 = 0
    var pi: i64 = 0
    while pi < pcnt {
        let sl = &g_all_slots[sstart + pi]
        let ptid = sl.type_id
        if type_is_aggregate(ptid) {
            let sz = type_sizeof(ptid)
            var esz: i64 = 0
            let hcnt = a64_hfa_info(ptid, &esz)
            if hcnt > 0 {
                if nsrn + hcnt <= 8 {
                    var hi: i64 = 0
                    while hi < hcnt {
                        if esz == 4      { a64_str_f32(nsrn + hi, A64_FP, sl.stack_off + hi * 4) }
                        else if esz == 8 { a64_str_f64(nsrn + hi, A64_FP, sl.stack_off + hi * 8) }
                        else             { a64_str_v128(nsrn + hi, A64_FP, sl.stack_off + hi * 16) }
                        hi += 1
                    }
                    nsrn += hcnt
                } else {
                    nsrn = 8
                    var al = esz
                    if !is_darwin && al < 8 { al = 8 }
                    nsaa = align_up(nsaa, al)
                    a64_add_any(A64_X1, A64_FP, caller_sp_off + nsaa)
                    a64_add_any(A64_X0, A64_FP, sl.stack_off)
                    a64_emit_memcpy_x0_x1(sz)
                    if is_darwin { nsaa += sz } else { nsaa += align_up(sz, 8) }
                }
            } else if sz <= 16 {
                let nregs = (sz + 7) / 8
                var al_g = ngrn
                if type_alignof(ptid) >= 16 && (al_g & 1) != 0 && !is_darwin { al_g += 1 }
                if al_g + nregs <= 8 {
                    var rem0 = sz
                    if rem0 > 8 { rem0 = 8 }
                    a64_store_le_bytes(A64_FP, sl.stack_off, al_g, rem0)
                    if sz > 8 {
                        a64_store_le_bytes(A64_FP, sl.stack_off + 8, al_g + 1, sz - 8)
                    }
                    ngrn = al_g + nregs
                } else {
                    ngrn = 8
                    var al = type_alignof(ptid)
                    if !is_darwin && al < 8 { al = 8 }
                    nsaa = align_up(nsaa, al)
                    a64_add_any(A64_X1, A64_FP, caller_sp_off + nsaa)
                    a64_add_any(A64_X0, A64_FP, sl.stack_off)
                    a64_emit_memcpy_x0_x1(sz)
                    if is_darwin { nsaa += sz } else { nsaa += align_up(sz, 8) }
                }
            } else {
                // >16B non-HFA composite received by pointer; copy into callee's local slot
                // Save x0..x7 above ngrn? Note: memcpy only clobbers x0..x3, so handle carefully:
                // Actually copy via x16/x17 loop so x0..x7 remaining params are NEVER clobbered
                var src_ptr_reg: i64 = A64_S0
                if ngrn < 8 {
                    a64_mov_rr(A64_S0, ngrn)
                    ngrn += 1
                } else {
                    ngrn = 8
                    nsaa = align_up(nsaa, 8)
                    a64_ldr64(A64_S0, A64_FP, caller_sp_off + nsaa)
                    nsaa += 8
                }
                // Copy sz bytes from [x16] to [x29 + sl.stack_off] using x16, x17, x8, x0 (x0 is already free since ngrn >= 1)
                a64_add_any(A64_X8, A64_FP, sl.stack_off)
                if sz <= 64 {
                    var coff: i64 = 0
                    while coff + 8 <= sz {
                        a64_ldr64(A64_S1, src_ptr_reg, coff)
                        a64_str64(A64_S1, A64_X8, coff)
                        coff += 8
                    }
                    while coff < sz {
                        a64_ldrb(A64_S1, src_ptr_reg, coff)
                        a64_strb(A64_S1, A64_X8, coff)
                        coff += 1
                    }
                } else {
                    a64_mov_ri64(A64_X0, sz >> 3)
                    let lp_cp = g_code.len
                    a64_ldr64(A64_S1, A64_S0, 0)
                    a64_str64(A64_S1, A64_X8, 0)
                    a64_add_imm(A64_S0, A64_S0, 8)
                    a64_add_imm(A64_X8, A64_X8, 8)
                    a64_sub_imm(A64_X0, A64_X0, 1)
                    let jb = a64_cbnz_patch(A64_X0)
                    a64_patch_branch(jb, lp_cp)
                    var rem_c: i64 = 0
                    while rem_c < (sz & 7) {
                        a64_ldrb(A64_S1, A64_S0, rem_c)
                        a64_strb(A64_S1, A64_X8, rem_c)
                        rem_c += 1
                    }
                }
            }
        } else if type_is_xmm(ptid) {
            if nsrn < 8 {
                if sl.home_vreg >= 0 { a64_store_fp_from(sl.home_vreg, nsrn) }
                else if ptid == TID_F32 { a64_str_f32(nsrn, A64_FP, sl.stack_off) }
                else if ptid == TID_F64 { a64_str_f64(nsrn, A64_FP, sl.stack_off) }
                else                    { a64_str_v128(nsrn, A64_FP, sl.stack_off) }
                nsrn += 1
            } else {
                let sz = type_sizeof(ptid)
                var al = sz
                if !is_darwin && al < 8 { al = 8 }
                nsaa = align_up(nsaa, al)
                if ptid == TID_F32      { a64_ldr_f32(0, A64_FP, caller_sp_off + nsaa) }
                else if ptid == TID_F64 { a64_ldr_f64(0, A64_FP, caller_sp_off + nsaa) }
                else                    { a64_ldr_v128(0, A64_FP, caller_sp_off + nsaa) }
                if sl.home_vreg >= 0 { a64_store_fp_from(sl.home_vreg, 0) }
                else if ptid == TID_F32 { a64_str_f32(0, A64_FP, sl.stack_off) }
                else if ptid == TID_F64 { a64_str_f64(0, A64_FP, sl.stack_off) }
                else                    { a64_str_v128(0, A64_FP, sl.stack_off) }
                if is_darwin { nsaa += sz } else if sz > 8 { nsaa += 16 } else { nsaa += 8 }
            }
        } else {
            if ngrn < 8 {
                if sl.home_vreg >= 0 {
                    let dr = g_ra_reg[sl.home_vreg]
                    if dr >= 0 {
                        a64_normalize_narrow(dr, ngrn, ptid)
                    } else {
                        a64_normalize_narrow(A64_S0, ngrn, ptid)
                        a64_str64(A64_S0, A64_FP, g_ra_spill[sl.home_vreg])
                    }
                } else {
                    let sz = type_sizeof(ptid)
                    if sz == 1      { a64_strb(ngrn, A64_FP, sl.stack_off) }
                    else if sz == 2 { a64_strh(ngrn, A64_FP, sl.stack_off) }
                    else if sz == 4 { a64_str32(ngrn, A64_FP, sl.stack_off) }
                    else            { a64_str64(ngrn, A64_FP, sl.stack_off) }
                }
                ngrn += 1
            } else {
                let sz = type_sizeof(ptid)
                var al = sz
                if !is_darwin { al = 8 }
                nsaa = align_up(nsaa, al)
                let pk = g_types[ptid].kind
                var tr: i64 = A64_S0
                if sl.home_vreg >= 0 && g_ra_reg[sl.home_vreg] >= 0 { tr = g_ra_reg[sl.home_vreg] }
                if pk == TypeKind.I8                         { a64_ldrsb(tr, A64_FP, caller_sp_off + nsaa) }
                else if pk == TypeKind.U8 || pk == TypeKind.Bool { a64_ldrb(tr, A64_FP, caller_sp_off + nsaa) }
                else if pk == TypeKind.I16                   { a64_ldrsh(tr, A64_FP, caller_sp_off + nsaa) }
                else if pk == TypeKind.U16                   { a64_ldrh(tr, A64_FP, caller_sp_off + nsaa) }
                else if pk == TypeKind.I32                   { a64_ldrsw(tr, A64_FP, caller_sp_off + nsaa) }
                else if pk == TypeKind.U32                   { a64_ldr32(tr, A64_FP, caller_sp_off + nsaa) }
                else                                         { a64_ldr64(tr, A64_FP, caller_sp_off + nsaa) }
                if sl.home_vreg >= 0 {
                    if g_ra_reg[sl.home_vreg] < 0 { a64_str64(tr, A64_FP, g_ra_spill[sl.home_vreg]) }
                } else {
                    if sz == 1      { a64_strb(tr, A64_FP, sl.stack_off) }
                    else if sz == 2 { a64_strh(tr, A64_FP, sl.stack_off) }
                    else if sz == 4 { a64_str32(tr, A64_FP, sl.stack_off) }
                    else            { a64_str64(tr, A64_FP, sl.stack_off) }
                }
                if is_darwin { nsaa += sz } else { nsaa += 8 }
            }
        }
        pi += 1
    }

    // --- Lower Every IR Instruction ---
    g_jmp_patch_cnt = 0
    g_cold_cnt = 0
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
            g_lbl_code_off[inst.dst] = g_code.len
            i += 1
            continue
        }
        if op == IROp.ConstI {
            if inst.dst >= 0 && g_ra_fold_imm[inst.dst] != 0 {
                i += 1
                continue
            }
            var dr: i64 = A64_X0
            if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
            a64_mov_ri64(dr, inst.imm)
            if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            i += 1
            continue
        }
        if op == IROp.ConstF {
            var dv: i64 = 0
            if g_ra_reg[inst.dst] >= 0 { dv = g_ra_reg[inst.dst] }
            if inst.tid == TID_F32 {
                a64_mov_ri64(A64_X0, inst.imm & 0xFFFFFFFF)
                a64_fmov_s_w(dv, A64_X0)
            } else {
                a64_mov_ri64(A64_X0, inst.imm)
                a64_fmov_d_x(dv, A64_X0)
            }
            if g_ra_reg[inst.dst] < 0 { a64_store_fp_from(inst.dst, dv) }
            i += 1
            continue
        }
        if op == IROp.Mov {
            if type_is_xmm(inst.tid) || g_ra_is_xmm[inst.dst] != 0 {
                let sr = a64_load_fp(inst.a, 0)
                a64_store_fp_from(inst.dst, sr)
            } else {
                let sr = a64_load_gpr(inst.a, A64_X0)
                a64_store_gpr_from(inst.dst, sr)
            }
            i += 1
            continue
        }
        if op == IROp.SlotLoad {
            let sl = &g_all_slots[sstart + inst.imm]
            a64_emit_typed_load(inst.dst, A64_FP, sl.stack_off, inst.tid)
            i += 1
            continue
        }
        if op == IROp.SlotStore {
            let sl = &g_all_slots[sstart + inst.imm]
            a64_emit_typed_store(A64_FP, sl.stack_off, inst.a, inst.tid)
            i += 1
            continue
        }
        if op == IROp.LeaLocal {
            let sl = &g_all_slots[sstart + inst.imm]
            var dr: i64 = A64_X0
            if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
            a64_add_any(dr, A64_FP, sl.stack_off)
            if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            i += 1
            continue
        }
        if op == IROp.LeaGlobal {
            let gl = &g_globals[inst.imm]
            // Fuse single-use `t = LeaGlobal(g); dst = Load(t, 0, tid64_gpr)` -> 2-insn `adrp + ldr [x, #off]`!
            if inst.dst >= 0 && g_ra_def_cnt[inst.dst] == 1 && g_ra_use_cnt[inst.dst] == 1 {
                var gl_off = gl.bss_off
                if gl.has_init != 0 { gl_off = gl.data_off }
                if (gl_off & 7) == 0 {
                    var j = i + 1
                    while j < cnt && g_ir[start + j].op == IROp.Nop { j += 1 }
                    if j < cnt {
                        let nxt = &g_ir[start + j]
                        if nxt.op == IROp.Load && nxt.a == inst.dst && nxt.imm == 0 &&
                           !type_is_xmm(nxt.tid) && !type_is_aggregate(nxt.tid) && type_sizeof(nxt.tid) == 8 {
                            var dr: i64 = A64_X0
                            if nxt.dst >= 0 && g_ra_reg[nxt.dst] >= 0 { dr = g_ra_reg[nxt.dst] }
                            let p = a64_adrp_ldr64(dr)
                            if gl.has_init != 0 { add_reloc_fmt(RelocKind.GlobalData, RelocFmt.Arm64AdrpLdr64, p, gl.data_off) }
                            else                { add_reloc_fmt(RelocKind.GlobalBss, RelocFmt.Arm64AdrpLdr64, p, gl.bss_off) }
                            if nxt.dst >= 0 && g_ra_reg[nxt.dst] < 0 { a64_store_gpr_from(nxt.dst, dr) }
                            i = j + 1
                            continue
                        }
                    }
                }
            }
            var dr: i64 = A64_X0
            if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
            let p = a64_adrp_add(dr)
            if gl.has_init != 0 {
                add_reloc_fmt(RelocKind.GlobalData, RelocFmt.Arm64AdrpAdd, p, gl.data_off)
            } else {
                add_reloc_fmt(RelocKind.GlobalBss, RelocFmt.Arm64AdrpAdd, p, gl.bss_off)
            }
            if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            i += 1
            continue
        }
        if op == IROp.LeaRodata {
            var dr: i64 = A64_X0
            if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
            let p = a64_adrp_add(dr)
            add_reloc_fmt(RelocKind.Rodata, RelocFmt.Arm64AdrpAdd, p, inst.imm)
            if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            i += 1
            continue
        }
        if op == IROp.LeaFn {
            var dr: i64 = A64_X0
            if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
            let p = a64_adrp_add(dr)
            add_reloc_fmt(RelocKind.FnAddr, RelocFmt.Arm64AdrpAdd, p, inst.imm)
            if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            i += 1
            continue
        }
        if op == IROp.Load {
            let ar = a64_load_gpr(inst.a, A64_X0)
            a64_emit_typed_load(inst.dst, ar, inst.imm, inst.tid)
            i += 1
            continue
        }
        if op == IROp.Store {
            let ar = a64_load_gpr(inst.a, A64_X0)
            a64_emit_typed_store(ar, inst.imm, inst.b, inst.tid)
            i += 1
            continue
        }
        if op == IROp.LoadIdx {
            let base_r = a64_load_gpr(inst.a, A64_X0)
            let idx_r  = a64_load_gpr(inst.b, A64_X1)
            let sc = inst.aux
            let lsz = type_sizeof(inst.tid)
            // 1-instruction ARMv8.0-A scaled register-offset load when disp == 0 and scale matches 1 or elem size
            if inst.imm == 0 && (sc == 1 || sc == lsz) {
                let sbit: i64 = (sc == lsz && lsz > 1) as i64
                let lk = g_types[inst.tid].kind
                if lk == TypeKind.F32 || lk == TypeKind.F64 || type_is_simd(inst.tid) {
                    var dv: i64 = 0
                    if inst.dst >= 0 && g_ra_reg[inst.dst] >= 0 { dv = g_ra_reg[inst.dst] }
                    if lk == TypeKind.F32      { a64_ldr_f32_reg(dv, base_r, idx_r, sbit) }
                    else if lk == TypeKind.F64 { a64_ldr_f64_reg(dv, base_r, idx_r, sbit) }
                    else                       { a64_ldr_v128_reg(dv, base_r, idx_r, sbit) }
                    if inst.dst >= 0 && g_ra_reg[inst.dst] < 0 { a64_store_fp_from(inst.dst, dv) }
                } else {
                    var dr: i64 = A64_X0
                    if inst.dst >= 0 && g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
                    if lk == TypeKind.I8                         { a64_ldrsb_reg(dr, base_r, idx_r) }
                    else if lk == TypeKind.U8 || lk == TypeKind.Bool { a64_ldrb_reg(dr, base_r, idx_r) }
                    else if lk == TypeKind.I16                   { a64_ldrsh_reg(dr, base_r, idx_r, sbit) }
                    else if lk == TypeKind.U16                   { a64_ldrh_reg(dr, base_r, idx_r, sbit) }
                    else if lk == TypeKind.I32                   { a64_ldrsw_reg(dr, base_r, idx_r, sbit) }
                    else if lk == TypeKind.U32                   { a64_ldr32_reg(dr, base_r, idx_r, sbit) }
                    else                                         { a64_ldr64_reg(dr, base_r, idx_r, sbit) }
                    if inst.dst >= 0 && g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
                }
                i += 1
                continue
            }
            if sc == 1      { a64_add_rr(A64_S0, base_r, idx_r) }
            else if sc == 2 { a64_add_lsl(A64_S0, base_r, idx_r, 1) }
            else if sc == 4 { a64_add_lsl(A64_S0, base_r, idx_r, 2) }
            else if sc == 8 { a64_add_lsl(A64_S0, base_r, idx_r, 3) }
            else if sc == 16 { a64_add_lsl(A64_S0, base_r, idx_r, 4) }
            else {
                a64_mov_ri64(A64_S0, sc)
                a64_mul(A64_S0, idx_r, A64_S0)
                a64_add_rr(A64_S0, base_r, A64_S0)
            }
            a64_emit_typed_load(inst.dst, A64_S0, inst.imm, inst.tid)
            i += 1
            continue
        }
        if op == IROp.StoreIdx {
            let base_r = a64_load_gpr(inst.a, A64_X0)
            let idx_r  = a64_load_gpr(inst.b, A64_X2)
            let sc = inst.aux
            let ssz = type_sizeof(inst.tid)
            // 1-instruction ARMv8.0-A scaled register-offset store when disp == 0 and scale matches 1 or elem size
            if inst.imm == 0 && (sc == 1 || sc == ssz) {
                let sbit: i64 = (sc == ssz && ssz > 1) as i64
                let sk = g_types[inst.tid].kind
                if sk == TypeKind.F32 || sk == TypeKind.F64 || type_is_simd(inst.tid) {
                    let vv = a64_load_fp(inst.sret, 0)
                    if sk == TypeKind.F32      { a64_str_f32_reg(vv, base_r, idx_r, sbit) }
                    else if sk == TypeKind.F64 { a64_str_f64_reg(vv, base_r, idx_r, sbit) }
                    else                       { a64_str_v128_reg(vv, base_r, idx_r, sbit) }
                } else {
                    let vr = a64_load_gpr(inst.sret, A64_X1)
                    if ssz == 1      { a64_strb_reg(vr, base_r, idx_r) }
                    else if ssz == 2 { a64_strh_reg(vr, base_r, idx_r, sbit) }
                    else if ssz == 4 { a64_str32_reg(vr, base_r, idx_r, sbit) }
                    else             { a64_str64_reg(vr, base_r, idx_r, sbit) }
                }
                i += 1
                continue
            }
            if sc == 1      { a64_add_rr(A64_S0, base_r, idx_r) }
            else if sc == 2 { a64_add_lsl(A64_S0, base_r, idx_r, 1) }
            else if sc == 4 { a64_add_lsl(A64_S0, base_r, idx_r, 2) }
            else if sc == 8 { a64_add_lsl(A64_S0, base_r, idx_r, 3) }
            else if sc == 16 { a64_add_lsl(A64_S0, base_r, idx_r, 4) }
            else {
                a64_mov_ri64(A64_S0, sc)
                a64_mul(A64_S0, idx_r, A64_S0)
                a64_add_rr(A64_S0, base_r, A64_S0)
            }
            a64_emit_typed_store(A64_S0, inst.imm, inst.sret, inst.tid)
            i += 1
            continue
        }
        if op == IROp.Memcpy {
            a64_load_gpr_into(inst.a, A64_X0)
            a64_load_gpr_into(inst.b, A64_X1)
            a64_emit_memcpy_x0_x1(inst.imm)
            i += 1
            continue
        }
        if op == IROp.Memzero {
            a64_load_gpr_into(inst.a, A64_X0)
            a64_emit_memzero_x0(inst.imm)
            i += 1
            continue
        }

        // --- Integer Binary (True 3-Address + Imm12 Folding + True 32-bit W ALU for u32) ---
        if op == IROp.Add || op == IROp.Sub || op == IROp.And || op == IROp.Or || op == IROp.Xor {
            let ar = a64_load_gpr(inst.a, A64_X0)
            var dr: i64 = A64_X0
            if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
            let is_u32 = (inst.tid == TID_U32)
            if (op == IROp.Add || op == IROp.Sub) && inst.b >= 0 && g_ra_is_imm32[inst.b] != 0 {
                let imm = g_ra_cval[inst.b]
                if is_u32 {
                    if op == IROp.Add { a64_add32_imm(dr, ar, imm) }
                    else              { a64_sub32_imm(dr, ar, imm) }
                } else {
                    if op == IROp.Add { a64_add_imm(dr, ar, imm) }
                    else              { a64_sub_imm(dr, ar, imm) }
                }
            } else {
                let br = a64_load_gpr(inst.b, A64_X1)
                if is_u32 {
                    if op == IROp.Add      { a64_add32_rr(dr, ar, br) }
                    else if op == IROp.Sub { a64_sub32_rr(dr, ar, br) }
                    else if op == IROp.And { a64_and32_rr(dr, ar, br) }
                    else if op == IROp.Or  { a64_orr32_rr(dr, ar, br) }
                    else                   { a64_eor32_rr(dr, ar, br) }
                } else {
                    if op == IROp.Add      { a64_add_rr(dr, ar, br) }
                    else if op == IROp.Sub { a64_sub_rr(dr, ar, br) }
                    else if op == IROp.And { a64_and_rr(dr, ar, br) }
                    else if op == IROp.Or  { a64_orr_rr(dr, ar, br) }
                    else                   { a64_eor_rr(dr, ar, br) }
                }
            }
            if !is_u32 && (op == IROp.Add || op == IROp.Sub) {
                a64_normalize_narrow(dr, dr, inst.tid)
            }
            if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            i += 1
            continue
        }

        // --- Multiply, High Multiply, Divide & Remainder (Erratum 835769 Safe: no MSUB) ---
        if op == IROp.Mul || op == IROp.UMulHi || op == IROp.SMulHi {
            let ar = a64_load_gpr(inst.a, A64_X0)
            let br = a64_load_gpr(inst.b, A64_X1)
            var dr: i64 = A64_X0
            if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
            if op == IROp.Mul {
                if inst.tid == TID_U32 {
                    a64_mul32(dr, ar, br)
                } else {
                    a64_mul(dr, ar, br)
                    a64_normalize_narrow(dr, dr, inst.tid)
                }
            } else if op == IROp.UMulHi {
                a64_umulh(dr, ar, br)
            } else {
                a64_smulh(dr, ar, br)
            }
            if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            i += 1
            continue
        }
        if op == IROp.SDiv || op == IROp.UDiv || op == IROp.SRem || op == IROp.URem {
            let ar = a64_load_gpr(inst.a, A64_X0)
            let br = a64_load_gpr(inst.b, A64_X1)
            var dr: i64 = A64_X2
            if g_ra_reg[inst.dst] >= 0 && g_ra_reg[inst.dst] != ar && g_ra_reg[inst.dst] != br {
                dr = g_ra_reg[inst.dst]
            }
            let sz = type_sizeof(inst.tid)
            let is_u32 = (inst.tid == TID_U32)
            if op == IROp.SDiv {
                if sz <= 4 { a64_sdiv32(dr, ar, br); a64_normalize_narrow(dr, dr, inst.tid) }
                else       { a64_sdiv(dr, ar, br) }
            } else if op == IROp.UDiv {
                if sz <= 4 { a64_udiv32(dr, ar, br); if !is_u32 { a64_normalize_narrow(dr, dr, inst.tid) } }
                else       { a64_udiv(dr, ar, br) }
            } else if op == IROp.SRem {
                // Separate DIV + MUL + SUB (strictly avoids Cortex-A53 Erratum 835769 MSUB)
                if sz <= 4 {
                    a64_sdiv32(A64_S0, ar, br)
                    a64_mul32(A64_S0, A64_S0, br)
                    a64_sub_rr(dr, ar, A64_S0)
                    a64_normalize_narrow(dr, dr, inst.tid)
                } else {
                    a64_sdiv(A64_S0, ar, br)
                    a64_mul(A64_S0, A64_S0, br)
                    a64_sub_rr(dr, ar, A64_S0)
                }
            } else {
                if sz <= 4 {
                    a64_udiv32(A64_S0, ar, br)
                    a64_mul32(A64_S0, A64_S0, br)
                    if is_u32 { a64_sub32_rr(dr, ar, A64_S0) }
                    else      { a64_sub_rr(dr, ar, A64_S0); a64_normalize_narrow(dr, dr, inst.tid) }
                } else {
                    a64_udiv(A64_S0, ar, br)
                    a64_mul(A64_S0, A64_S0, br)
                    a64_sub_rr(dr, ar, A64_S0)
                }
            }
            if g_ra_reg[inst.dst] < 0 || dr != g_ra_reg[inst.dst] { a64_store_gpr_from(inst.dst, dr) }
            i += 1
            continue
        }

        // --- Shifts (64-bit & 32-bit, Immediate & Variable) ---
        if op == IROp.Shl || op == IROp.Shr || op == IROp.Sar {
            let ar = a64_load_gpr(inst.a, A64_X0)
            var dr: i64 = A64_X0
            if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
            let is32 = (type_sizeof(inst.tid) <= 4)
            let is_u32 = (inst.tid == TID_U32)
            if inst.b >= 0 && g_ra_is_imm32[inst.b] != 0 {
                let sh = g_ra_cval[inst.b]
                if is32 {
                    if op == IROp.Shl      { a64_lsl32_imm(dr, ar, sh) }
                    else if op == IROp.Shr { a64_lsr32_imm(dr, ar, sh) }
                    else                   { a64_asr32_imm(dr, ar, sh) }
                    if !is_u32 { a64_normalize_narrow(dr, dr, inst.tid) }
                } else {
                    if op == IROp.Shl      { a64_lsl_imm(dr, ar, sh) }
                    else if op == IROp.Shr { a64_lsr_imm(dr, ar, sh) }
                    else                   { a64_asr_imm(dr, ar, sh) }
                }
            } else {
                let br = a64_load_gpr(inst.b, A64_X1)
                if is32 {
                    if op == IROp.Shl      { a64_lslv32(dr, ar, br) }
                    else if op == IROp.Shr { a64_lsrv32(dr, ar, br) }
                    else                   { a64_asrv32(dr, ar, br) }
                    if !is_u32 { a64_normalize_narrow(dr, dr, inst.tid) }
                } else {
                    if op == IROp.Shl      { a64_lslv(dr, ar, br) }
                    else if op == IROp.Shr { a64_lsrv(dr, ar, br) }
                    else                   { a64_asrv(dr, ar, br) }
                }
            }
            if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            i += 1
            continue
        }

        // --- Integer Unary ---
        if op == IROp.Neg || op == IROp.BitNot || op == IROp.LNot {
            let ar = a64_load_gpr(inst.a, A64_X0)
            var dr: i64 = A64_X0
            if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
            let is_u32 = (inst.tid == TID_U32)
            if op == IROp.Neg {
                if is_u32 { a64_neg32(dr, ar) }
                else      { a64_neg(dr, ar); a64_normalize_narrow(dr, dr, inst.tid) }
            } else if op == IROp.BitNot {
                if is_u32 { a64_mvn32(dr, ar) }
                else      { a64_mvn(dr, ar); a64_normalize_narrow(dr, dr, inst.tid) }
            } else {
                a64_cmp_imm(ar, 0)
                a64_cset(dr, A64_CC_EQ)
            }
            if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            i += 1
            continue
        }

        // --- Integer Comparisons (with Fused CBZ/CBNZ, Cmp+Branch & Cmp+Select) ---
        if op >= IROp.Eq && op <= IROp.UGe {
            let ar = a64_load_gpr(inst.a, A64_X0)
            // 1-instruction CBZ / CBNZ fusion for `Eq/Ne(x, 0) + BrZ/BrNZ`!
            if (op == IROp.Eq || op == IROp.Ne) && inst.dst >= 0 && g_ra_fused_cmp[inst.dst] != 0 &&
               inst.b >= 0 && g_ra_is_imm32[inst.b] != 0 && g_ra_cval[inst.b] == 0 {
                var j = i + 1
                while j < cnt && g_ir[start + j].op == IROp.Nop { j += 1 }
                let nxt = &g_ir[start + j]
                if nxt.op == IROp.BrZ || nxt.op == IROp.BrNZ {
                    let want_zero = (op == IROp.Eq && nxt.op == IROp.BrNZ) || (op == IROp.Ne && nxt.op == IROp.BrZ)
                    var p: i64 = 0
                    if want_zero { p = a64_cbz_patch(ar) }
                    else         { p = a64_cbnz_patch(ar) }
                    ra_push_jmp_patch(p, nxt.imm)
                    i = j + 1
                    continue
                }
            }
            if inst.b >= 0 && g_ra_is_imm32[inst.b] != 0 {
                a64_cmp_imm(ar, g_ra_cval[inst.b])
            } else {
                let br = a64_load_gpr(inst.b, A64_X1)
                a64_cmp_rr(ar, br)
            }
            let cc = a64_cmp_cc_int(op)
            if inst.dst >= 0 && g_ra_fused_cmp[inst.dst] != 0 {
                var j = i + 1
                while j < cnt && g_ir[start + j].op == IROp.Nop { j += 1 }
                let nxt = &g_ir[start + j]
                if nxt.op == IROp.BrZ || nxt.op == IROp.BrNZ {
                    var bcc = cc
                    if nxt.op == IROp.BrZ { bcc = cc ^ 1 }
                    let p = a64_b_cond_patch(bcc)
                    ra_push_jmp_patch(p, nxt.imm)
                    i = j + 1
                    continue
                } else if nxt.op == IROp.Select {
                    let tb = a64_load_gpr(nxt.b, A64_X0)
                    let fb = a64_load_gpr(nxt.aux, A64_X1)
                    var dr: i64 = A64_X0
                    if g_ra_reg[nxt.dst] >= 0 { dr = g_ra_reg[nxt.dst] }
                    a64_csel(dr, tb, fb, cc)
                    if g_ra_reg[nxt.dst] < 0 { a64_store_gpr_from(nxt.dst, dr) }
                    i = j + 1
                    continue
                }
            }
            var dr: i64 = A64_X0
            if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
            a64_cset(dr, cc)
            if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            i += 1
            continue
        }

        // --- Scalar Floating-Point ---
        if op >= IROp.FAdd && op <= IROp.FSqrt {
            var ft: i64 = 0
            if inst.tid == TID_F64 { ft = 1 }
            let av = a64_load_fp(inst.a, 0)
            var dv: i64 = 0
            if g_ra_reg[inst.dst] >= 0 { dv = g_ra_reg[inst.dst] }
            if op == IROp.FNeg {
                a64_fneg(ft, dv, av)
            } else if op == IROp.FSqrt {
                a64_fsqrt(ft, dv, av)
            } else {
                let bv = a64_load_fp(inst.b, 1)
                if op == IROp.FAdd      { a64_fadd(ft, dv, av, bv) }
                else if op == IROp.FSub { a64_fsub(ft, dv, av, bv) }
                else if op == IROp.FMul { a64_fmul(ft, dv, av, bv) }
                else                    { a64_fdiv(ft, dv, av, bv) }
            }
            if g_ra_reg[inst.dst] < 0 { a64_store_fp_from(inst.dst, dv) }
            i += 1
            continue
        }

        // --- Scalar Float Comparisons (NaN-Safe + Fused FCMP+Branch) ---
        if op >= IROp.FEq && op <= IROp.FGe {
            var ft: i64 = 0
            if inst.tid == TID_F64 { ft = 1 }
            let av = a64_load_fp(inst.a, 0)
            let bv = a64_load_fp(inst.b, 1)
            a64_fcmp(ft, av, bv)
            let cc = a64_cmp_cc_fp(op)
            if inst.dst >= 0 && g_ra_fused_cmp[inst.dst] != 0 {
                var j = i + 1
                while j < cnt && g_ir[start + j].op == IROp.Nop { j += 1 }
                let nxt = &g_ir[start + j]
                if nxt.op == IROp.BrZ || nxt.op == IROp.BrNZ {
                    var bcc = cc
                    if nxt.op == IROp.BrZ { bcc = cc ^ 1 }
                    let p = a64_b_cond_patch(bcc)
                    ra_push_jmp_patch(p, nxt.imm)
                    i = j + 1
                    continue
                }
            }
            var dr: i64 = A64_X0
            if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
            a64_cset(dr, cc)
            if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            i += 1
            continue
        }

        // --- 128-bit NEON SIMD ---
        if op == IROp.VSplat {
            var dv: i64 = 0
            if g_ra_reg[inst.dst] >= 0 { dv = g_ra_reg[inst.dst] }
            if inst.tid == TID_F32X4 {
                let sv = a64_load_fp(inst.a, 1)
                a64_vdup_vec_el0(4, dv, sv) // dup vd.4s, vn.s[0]
            } else if inst.tid == TID_F64X2 {
                let sv = a64_load_fp(inst.a, 1)
                a64_vdup_vec_el0(8, dv, sv) // dup vd.2d, vn.d[0]
            } else if inst.tid == TID_I32X4 || inst.tid == TID_U32X4 {
                let sr = a64_load_gpr(inst.a, A64_X0)
                a64_vdup_gpr(4, dv, sr)     // dup vd.4s, wn
            } else if inst.tid == TID_U8X16 {
                let sr = a64_load_gpr(inst.a, A64_X0)
                a64_vdup_gpr(1, dv, sr)     // dup vd.16b, wn
            } else {
                // i64x2
                let sr = a64_load_gpr(inst.a, A64_X0)
                a64_vdup_gpr(8, dv, sr)     // dup vd.2d, xn
            }
            if g_ra_reg[inst.dst] < 0 { a64_store_fp_from(inst.dst, dv) }
            i += 1
            continue
        }
        if op == IROp.VSqrt {
            let av = a64_load_fp(inst.a, 0)
            var dv: i64 = 0
            if g_ra_reg[inst.dst] >= 0 { dv = g_ra_reg[inst.dst] }
            if inst.tid == TID_F64X2 { a64_vfsqrt(1, dv, av) }
            else                     { a64_vfsqrt(0, dv, av) }
            if g_ra_reg[inst.dst] < 0 { a64_store_fp_from(inst.dst, dv) }
            i += 1
            continue
        }
        if op >= IROp.VAdd && op <= IROp.VXor {
            let av = a64_load_fp(inst.a, 0)
            let bv = a64_load_fp(inst.b, 1)
            var dv: i64 = 0
            if g_ra_reg[inst.dst] >= 0 { dv = g_ra_reg[inst.dst] }
            if op == IROp.VAnd      { a64_vand16b(dv, av, bv) }
            else if op == IROp.VOr  { a64_vorr16b(dv, av, bv) }
            else if op == IROp.VXor { a64_veor16b(dv, av, bv) }
            else if inst.tid == TID_F32X4 {
                if op == IROp.VAdd      { a64_vfadd(0, dv, av, bv) }
                else if op == IROp.VSub { a64_vfsub(0, dv, av, bv) }
                else if op == IROp.VMul { a64_vfmul(0, dv, av, bv) }
                else                    { a64_vfdiv(0, dv, av, bv) }
            } else if inst.tid == TID_F64X2 {
                if op == IROp.VAdd      { a64_vfadd(1, dv, av, bv) }
                else if op == IROp.VSub { a64_vfsub(1, dv, av, bv) }
                else if op == IROp.VMul { a64_vfmul(1, dv, av, bv) }
                else                    { a64_vfdiv(1, dv, av, bv) }
            } else if inst.tid == TID_I64X2 {
                if op == IROp.VAdd { a64_vadd_int(3, dv, av, bv) }
                else               { a64_vsub_int(3, dv, av, bv) }
            } else if inst.tid == TID_I32X4 || inst.tid == TID_U32X4 {
                if op == IROp.VAdd      { a64_vadd_int(2, dv, av, bv) }
                else if op == IROp.VSub { a64_vsub_int(2, dv, av, bv) }
                else                    { a64_vmul_int(2, dv, av, bv) }
            } else {
                // u8x16
                if op == IROp.VAdd      { a64_vadd_int(0, dv, av, bv) }
                else if op == IROp.VSub { a64_vsub_int(0, dv, av, bv) }
                else                    { a64_vmul_int(0, dv, av, bv) }
            }
            if g_ra_reg[inst.dst] < 0 { a64_store_fp_from(inst.dst, dv) }
            i += 1
            continue
        }
        if op == IROp.VExtract {
            let av = a64_load_fp(inst.a, 0)
            let lane = inst.imm
            if inst.tid == TID_F32X4 {
                var dv: i64 = 0
                if g_ra_reg[inst.dst] >= 0 { dv = g_ra_reg[inst.dst] }
                a64_vdup_scalar_s(dv, av, lane)
                if g_ra_reg[inst.dst] < 0 { a64_store_fp_from(inst.dst, dv) }
            } else if inst.tid == TID_F64X2 {
                var dv: i64 = 0
                if g_ra_reg[inst.dst] >= 0 { dv = g_ra_reg[inst.dst] }
                a64_vdup_scalar_d(dv, av, lane)
                if g_ra_reg[inst.dst] < 0 { a64_store_fp_from(inst.dst, dv) }
            } else {
                var dr: i64 = A64_X0
                if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
                if inst.tid == TID_I32X4      { a64_smov_s(dr, av, lane) }
                else if inst.tid == TID_U32X4 { a64_umov_s(dr, av, lane) } // 32-bit W form zero-extends to Xd
                else if inst.tid == TID_I64X2 { a64_umov_d(dr, av, lane) }
                else                          { a64_umov_b(dr, av, lane) } // u8x16
                if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            }
            i += 1
            continue
        }
        if op == IROp.VInsert {
            a64_load_fp_into(inst.a, 0)
            let lane = inst.imm
            if inst.tid == TID_F32X4 {
                let sv = a64_load_fp(inst.b, 1)
                a64_ins_el_s(0, lane, sv)
            } else if inst.tid == TID_F64X2 {
                let sv = a64_load_fp(inst.b, 1)
                a64_ins_el_d(0, lane, sv)
            } else if inst.tid == TID_I32X4 || inst.tid == TID_U32X4 {
                let sr = a64_load_gpr(inst.b, A64_X0)
                a64_ins_gpr_s(0, lane, sr)
            } else if inst.tid == TID_I64X2 {
                let sr = a64_load_gpr(inst.b, A64_X0)
                a64_ins_gpr_d(0, lane, sr)
            } else {
                let sr = a64_load_gpr(inst.b, A64_X0)
                a64_ins_gpr_b(0, lane, sr)
            }
            a64_store_fp_from(inst.dst, 0)
            i += 1
            continue
        }
        if op == IROp.VHAdd {
            let av = a64_load_fp(inst.a, 0)
            if inst.tid == TID_F32X4 {
                // Exact x86-64 rounding order: ((x0 + x2) + (x1 + x3))
                a64_vext16b(1, av, av, 8)   // v1 = [x2, x3, x0, x1]
                a64_vfadd_2s(0, av, 1)      // v0.2s = [x0+x2, x1+x3]
                a64_vfaddp_s(0, 0)          // s0 = (x0+x2) + (x1+x3)
                a64_store_fp_from(inst.dst, 0)
            } else if inst.tid == TID_F64X2 {
                a64_vfaddp_d(0, av)
                a64_store_fp_from(inst.dst, 0)
            } else if inst.tid == TID_I64X2 {
                a64_vaddp_2d(0, av)
                a64_fmov_x_d(A64_X0, 0)
                a64_store_gpr_from(inst.dst, A64_X0)
            } else if inst.tid == TID_I32X4 || inst.tid == TID_U32X4 {
                a64_vaddv_4s(0, av)
                if inst.tid == TID_I32X4 { a64_smov_s(A64_X0, 0, 0) }
                else                     { a64_umov_s(A64_X0, 0, 0) }
                a64_store_gpr_from(inst.dst, A64_X0)
            } else {
                // u8x16 wrapping byte sum
                a64_vaddv_16b(0, av)
                a64_umov_b(A64_X0, 0, 0)
                a64_store_gpr_from(inst.dst, A64_X0)
            }
            i += 1
            continue
        }
        if op == IROp.VFma {
            // Baseline ARMv8-A FMA: dst = a * b + aux
            let av = a64_load_fp(inst.a, 0)
            let bv = a64_load_fp(inst.b, 1)
            let cv = a64_load_fp(inst.aux, 2)
            var dv: i64 = 2
            if g_ra_reg[inst.dst] >= 0 { dv = g_ra_reg[inst.dst] }
            if inst.tid == TID_F32 {
                a64_fmadd(0, dv, av, bv, cv)
            } else if inst.tid == TID_F64 {
                a64_fmadd(1, dv, av, bv, cv)
            } else {
                // NEON FMLA accumulates into destination: vd += vn * vm
                var sz: i64 = 0
                if inst.tid == TID_F64X2 { sz = 1 }
                if dv == av || dv == bv {
                    a64_vmov16b(3, cv)
                    a64_vfmla(sz, 3, av, bv)
                    a64_vmov16b(dv, 3)
                } else {
                    a64_vmov16b(dv, cv)
                    a64_vfmla(sz, dv, av, bv)
                }
            }
            if g_ra_reg[inst.dst] < 0 { a64_store_fp_from(inst.dst, dv) }
            i += 1
            continue
        }

        // --- Type Conversions (Cast) ---
        if op == IROp.Cast {
            let src_tid = inst.imm
            let dst_tid = inst.tid
            let sf = type_is_float(src_tid)
            let df = type_is_float(dst_tid)
            if sf && df {
                let sv = a64_load_fp(inst.a, 0)
                var dv: i64 = 0
                if g_ra_reg[inst.dst] >= 0 { dv = g_ra_reg[inst.dst] }
                if src_tid == TID_F32 && dst_tid == TID_F64      { a64_fcvt_d_s(dv, sv) }
                else if src_tid == TID_F64 && dst_tid == TID_F32 { a64_fcvt_s_d(dv, sv) }
                else if dst_tid == TID_F32                       { a64_fmov_ff(0, dv, sv) }
                else                                             { a64_fmov_ff(1, dv, sv) }
                if g_ra_reg[inst.dst] < 0 { a64_store_fp_from(inst.dst, dv) }
            } else if !sf && df {
                let sr = a64_load_gpr(inst.a, A64_X0)
                var dv: i64 = 0
                if g_ra_reg[inst.dst] >= 0 { dv = g_ra_reg[inst.dst] }
                var ft: i64 = 0
                if dst_tid == TID_F64 { ft = 1 }
                if type_is_unsigned(src_tid) { a64_ucvtf(ft, dv, sr) }
                else                         { a64_scvtf(ft, dv, sr) }
                if g_ra_reg[inst.dst] < 0 { a64_store_fp_from(inst.dst, dv) }
            } else if sf && !df {
                let sv = a64_load_fp(inst.a, 0)
                var dr: i64 = A64_X0
                if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
                var ft: i64 = 0
                if src_tid == TID_F64 { ft = 1 }
                if type_is_unsigned(dst_tid) { a64_fcvtzu(ft, dr, sv) }
                else                         { a64_fcvtzs(ft, dr, sv) }
                a64_normalize_narrow(dr, dr, dst_tid)
                if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            } else {
                let sr = a64_load_gpr(inst.a, A64_X0)
                var dr: i64 = A64_X0
                if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
                if g_types[dst_tid].kind == TypeKind.Bool {
                    a64_cmp_imm(sr, 0)
                    a64_cset(dr, A64_CC_NE)
                } else {
                    a64_normalize_narrow(dr, sr, dst_tid)
                }
                if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            }
            i += 1
            continue
        }

        // --- Branchless Conditional Select ---
        if op == IROp.Select {
            let cr = a64_load_gpr(inst.a, A64_X2)
            let tb = a64_load_gpr(inst.b, A64_X0)
            let fb = a64_load_gpr(inst.aux, A64_X1)
            a64_cmp_imm(cr, 0)
            var dr: i64 = A64_X0
            if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
            a64_csel(dr, tb, fb, A64_CC_NE)
            if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            i += 1
            continue
        }

        // --- Control Flow ---
        if op == IROp.Jmp {
            let p = a64_b_patch()
            ra_push_jmp_patch(p, inst.imm)
            i += 1
            continue
        }
        if op == IROp.BrZ || op == IROp.BrNZ {
            let cr = a64_load_gpr(inst.a, A64_X0)
            var p: i64 = 0
            if op == IROp.BrZ { p = a64_cbz_patch(cr) }
            else              { p = a64_cbnz_patch(cr) }
            ra_push_jmp_patch(p, inst.imm)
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
            a64_emit_call_or_syscall(inst, g_pass_arg_a, g_pass_arg_b, acnt)
            acnt = 0
            i += 1
            continue
        }

        // --- Inline Hardware ASM (AArch64) ---
        if op == IROp.Asm {
            let aop = inst.imm
            if aop == AsmOp.RawWord32 {
                a64_emit(inst.aux)
            } else if aop == AsmOp.Nop {
                a64_nop()
            } else if aop == AsmOp.Pause {
                if g_cpu_apple_m1 != 0 { a64_isb() } else { a64_yield() }
            } else if aop == AsmOp.Mfence {
                a64_dmb_ish()
            } else if aop == AsmOp.Lfence {
                a64_dmb_ishld()
            } else if aop == AsmOp.Sfence {
                a64_dmb_ishst()
            } else if aop == AsmOp.Int3 {
                a64_brk0()
            } else if aop == AsmOp.Rdtsc {
                // Fixed-frequency virtual timer counter (CNTVCT_EL0)
                var dr: i64 = A64_X0
                if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
                a64_mrs_cntvct(dr)
                if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            } else if aop == AsmOp.Bswap64 {
                let sr = a64_load_gpr(inst.a, A64_X0)
                var dr: i64 = A64_X0
                if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
                a64_rev64(dr, sr)
                if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            } else if aop == AsmOp.Bswap32 {
                let sr = a64_load_gpr(inst.a, A64_X0)
                var dr: i64 = A64_X0
                if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
                a64_rev32(dr, sr)
                if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            } else if aop == AsmOp.Popcnt {
                // 4-instruction baseline NEON popcnt (always available on ARMv8.0-A)
                let sr = a64_load_gpr(inst.a, A64_X0)
                var dr: i64 = A64_X0
                if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
                a64_fmov_d_x(0, sr)
                a64_vcnt_8b(0, 0)
                a64_vaddv_8b(0, 0)
                a64_umov_b(dr, 0, 0)
                if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            } else if aop == AsmOp.Lzcnt {
                let sr = a64_load_gpr(inst.a, A64_X0)
                var dr: i64 = A64_X0
                if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
                a64_clz(dr, sr)
                if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            } else if aop == AsmOp.Tzcnt {
                let sr = a64_load_gpr(inst.a, A64_X0)
                var dr: i64 = A64_X0
                if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
                a64_rbit(A64_S0, sr)
                a64_clz(dr, A64_S0)
                if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            }
            i += 1
            continue
        }

        // --- Runtime Memory Verification Traps & Checks ---
        if op == IROp.BoundsTrap {
            let ir_r = a64_load_gpr(inst.a, A64_X0)
            if inst.b >= 0 && g_ra_is_imm32[inst.b] != 0 {
                a64_cmp_imm(ir_r, g_ra_cval[inst.b])
            } else {
                let lr_r = a64_load_gpr(inst.b, A64_X1)
                a64_cmp_rr(ir_r, lr_r)
            }
            let j_trap = a64_b_cond_patch(A64_CC_CS) // b.hs (unsigned >=)
            ra_push_cold_trap(j_trap, 1, inst.imm)
            i += 1
            continue
        }
        if op == IROp.NullTrap {
            let pr = a64_load_gpr(inst.a, A64_X0)
            let j_trap = a64_cbz_patch(pr)
            ra_push_cold_trap(j_trap, 2, inst.imm)
            i += 1
            continue
        }
        if op == IROp.MemCheck {
            // Inline 16-entry L1 MRU fast path (0 calls on hit) + out-of-line preserve-all cold stub
            if g_rt_fn_check_access >= 0 && g_rt_gl_mru_base >= 0 {
                var asz = inst.imm
                if asz <= 0 { asz = 1 }
                a64_load_gpr_into(inst.a, A64_X0)
                a64_lsr_imm(A64_X1, A64_X0, 12)
                a64_mov_ri64(A64_X2, 69905)
                a64_mul(A64_X1, A64_X1, A64_X2)
                a64_lsr_imm(A64_X1, A64_X1, 16)
                a64_mov_ri64(A64_X2, 15)
                a64_and_rr(A64_X1, A64_X1, A64_X2)
                a64_lsl_imm(A64_X1, A64_X1, 4)
                let p_mb = a64_adrp_add(A64_X2)
                add_reloc_fmt(RelocKind.GlobalBss, RelocFmt.Arm64AdrpAdd, p_mb, g_globals[g_rt_gl_mru_base].bss_off)
                a64_add_rr(A64_X2, A64_X2, A64_X1)
                a64_ldr64(A64_X1, A64_X2, 0)           // mru_base[slot]
                a64_ldr64(A64_X2, A64_X2, 8)           // mru_size[slot]
                a64_sub_rr(A64_X0, A64_X0, A64_X1)     // p - mru_base
                var cold_asz = asz
                if ((inst.aux >> 30) & 1) != 0 { cold_asz = -asz }
                let mc_line = inst.aux & 536870911
                if asz <= 4095 {
                    a64_cmp_imm(A64_X2, asz)
                    let j_lo = a64_b_cond_patch(A64_CC_CC) // b.lo .cold_mc
                    a64_sub_imm(A64_X2, A64_X2, asz)
                    a64_cmp_rr(A64_X0, A64_X2)
                    let j_hi = a64_b_cond_patch(A64_CC_HI) // b.hi .cold_mc
                    ra_push_mc_cold(j_lo, j_hi, -1, g_code.len, 0, inst.a, -1, cold_asz, mc_line)
                } else {
                    a64_mov_ri64(A64_X3, asz)
                    a64_cmp_rr(A64_X2, A64_X3)
                    let j_lo = a64_b_cond_patch(A64_CC_CC)
                    a64_sub_rr(A64_X2, A64_X2, A64_X3)
                    a64_cmp_rr(A64_X0, A64_X2)
                    let j_hi = a64_b_cond_patch(A64_CC_HI)
                    ra_push_mc_cold(j_lo, j_hi, -1, g_code.len, 0, inst.a, -1, cold_asz, mc_line)
                }
            }
            i += 1
            continue
        }
        if op == IROp.ProvCheck {
            // Inline 16-entry L1 MRU provenance fast path (0 calls on hit) + out-of-line preserve-all cold stub
            if g_rt_fn_check_prov >= 0 && g_rt_gl_mru_base >= 0 {
                var asz = inst.imm
                if asz < 0 { asz = 1 }
                a64_load_gpr_into(inst.a, A64_X0)      // bp
                a64_lsr_imm(A64_X1, A64_X0, 12)
                a64_mov_ri64(A64_X2, 69905)
                a64_mul(A64_X1, A64_X1, A64_X2)
                a64_lsr_imm(A64_X1, A64_X1, 16)
                a64_mov_ri64(A64_X2, 15)
                a64_and_rr(A64_X1, A64_X1, A64_X2)
                a64_lsl_imm(A64_X1, A64_X1, 4)
                let p_mb = a64_adrp_add(A64_X2)
                add_reloc_fmt(RelocKind.GlobalBss, RelocFmt.Arm64AdrpAdd, p_mb, g_globals[g_rt_gl_mru_base].bss_off)
                a64_add_rr(A64_X2, A64_X2, A64_X1)
                a64_ldr64(A64_X1, A64_X2, 0)           // mru_base[slot]
                a64_ldr64(A64_X2, A64_X2, 8)           // mru_size[slot]
                a64_sub_rr(A64_X0, A64_X0, A64_X1)
                a64_cmp_rr(A64_X0, A64_X2)
                let j_bp = a64_b_cond_patch(A64_CC_CS) // b.hs .cold_mc
                a64_load_gpr_into(inst.b, A64_X0)      // dp
                a64_sub_rr(A64_X0, A64_X0, A64_X1)
                var cold_asz = asz
                if ((inst.aux >> 30) & 1) != 0 { cold_asz = -asz }
                let pc_line = inst.aux & 536870911
                if asz <= 4095 {
                    a64_cmp_imm(A64_X2, asz)
                    let j_sz = a64_b_cond_patch(A64_CC_CC)
                    a64_sub_imm(A64_X2, A64_X2, asz)
                    a64_cmp_rr(A64_X0, A64_X2)
                    let j_dp = a64_b_cond_patch(A64_CC_HI)
                    ra_push_mc_cold(j_bp, j_sz, j_dp, g_code.len, 1, inst.a, inst.b, cold_asz, pc_line)
                } else {
                    a64_mov_ri64(A64_X3, asz)
                    a64_cmp_rr(A64_X2, A64_X3)
                    let j_sz = a64_b_cond_patch(A64_CC_CC)
                    a64_sub_rr(A64_X2, A64_X2, A64_X3)
                    a64_cmp_rr(A64_X0, A64_X2)
                    let j_dp = a64_b_cond_patch(A64_CC_HI)
                    ra_push_mc_cold(j_bp, j_sz, j_dp, g_code.len, 1, inst.a, inst.b, cold_asz, pc_line)
                }
            }
            i += 1
            continue
        }
        if op == IROp.AddOvfTrap || op == IROp.SubOvfTrap || op == IROp.MulOvfTrap || op == IROp.ShlOvfTrap {
            a64_load_gpr_into(inst.a, A64_X0)
            a64_load_gpr_into(inst.b, A64_X1)
            if op == IROp.AddOvfTrap {
                a64_adds_rr(A64_X2, A64_X0, A64_X1)
                var cc: i64 = A64_CC_VS
                if inst.aux != 0 { cc = A64_CC_CS }
                let j_ovf = a64_b_cond_patch(cc)
                ra_push_cold_trap(j_ovf, 8, inst.imm)
                a64_store_gpr_from(inst.dst, A64_X2)
            } else if op == IROp.SubOvfTrap {
                a64_subs_rr(A64_X2, A64_X0, A64_X1)
                var cc: i64 = A64_CC_VS
                if inst.aux != 0 { cc = A64_CC_CC }
                let j_ovf = a64_b_cond_patch(cc)
                ra_push_cold_trap(j_ovf, 8, inst.imm)
                a64_store_gpr_from(inst.dst, A64_X2)
            } else if op == IROp.MulOvfTrap {
                a64_mul(A64_X2, A64_X0, A64_X1)
                if inst.aux != 0 {
                    a64_umulh(A64_X3, A64_X0, A64_X1)
                    let j_ovf = a64_cbnz_patch(A64_X3)
                    ra_push_cold_trap(j_ovf, 8, inst.imm)
                } else {
                    a64_smulh(A64_X3, A64_X0, A64_X1)
                    a64_asr_imm(A64_X4, A64_X2, 63)
                    a64_cmp_rr(A64_X3, A64_X4)
                    let j_ovf = a64_b_cond_patch(A64_CC_NE)
                    ra_push_cold_trap(j_ovf, 8, inst.imm)
                }
                a64_store_gpr_from(inst.dst, A64_X2)
            } else {
                a64_cmp_imm(A64_X1, 63)
                let j_sh = a64_b_cond_patch(A64_CC_HI)
                ra_push_cold_trap(j_sh, 8, inst.imm)
                a64_lslv(A64_X2, A64_X0, A64_X1)
                if inst.aux != 0 { a64_lsrv(A64_X3, A64_X2, A64_X1) }
                else             { a64_asrv(A64_X3, A64_X2, A64_X1) }
                a64_cmp_rr(A64_X3, A64_X0)
                let j_ovf = a64_b_cond_patch(A64_CC_NE)
                ra_push_cold_trap(j_ovf, 8, inst.imm)
                a64_store_gpr_from(inst.dst, A64_X2)
            }
            i += 1
            continue
        }
        if op == IROp.CfiCheck {
            if g_emit_shared == 0 && g_cfi_first_fn >= 0 && g_cfi_last_fn >= 0 {
                a64_load_gpr_into(inst.a, A64_X0)
                let j_null = a64_cbz_patch(A64_X0)
                ra_push_cold_trap(j_null, 2, inst.aux)
                let p_lo = a64_adrp_add(A64_X1)
                add_reloc_fmt(RelocKind.FnAddr, RelocFmt.Arm64AdrpAdd, p_lo, g_cfi_first_fn)
                a64_cmp_rr(A64_X0, A64_X1)
                let j_lo = a64_b_cond_patch(A64_CC_CC)
                ra_push_cold_trap(j_lo, 15, inst.aux)
                let p_hi = a64_adrp_add(A64_X1)
                add_reloc_fmt(RelocKind.FnAddr, RelocFmt.Arm64AdrpAdd, p_hi, g_cfi_last_fn)
                a64_cmp_rr(A64_X0, A64_X1)
                let j_hi = a64_b_cond_patch(A64_CC_HI)
                ra_push_cold_trap(j_hi, 15, inst.aux)
                a64_sub_imm(A64_X1, A64_X0, 4)
                a64_ldr32(A64_X1, A64_X1, 0)
                a64_mov_ri64(A64_X2, inst.imm & 0xFFFFFFFF)
                a64_cmp_rr(A64_X1, A64_X2)
                let j_sig = a64_b_cond_patch(A64_CC_NE)
                ra_push_cold_trap(j_sig, 15, inst.aux)
            }
            i += 1
            continue
        }
        if op == IROp.MemCheckRange {
            if g_rt_fn_check_range >= 0 {
                let jp = a64_b_patch()
                ra_push_mc_cold(jp, -1, -1, g_code.len, 2, inst.a, inst.b, inst.imm, inst.aux)
            }
            i += 1
            continue
        }
        if op == IROp.ProvExpose {
            if g_rt_fn_prov_expose >= 0 {
                let jp = a64_b_patch()
                ra_push_mc_cold(jp, -1, -1, g_code.len, 3, inst.a, -1, 0, inst.aux)
            }
            i += 1
            continue
        }
        if op == IROp.ProvFromInt {
            if g_rt_fn_prov_from_int >= 0 {
                let jp = a64_b_patch()
                ra_push_mc_cold(jp, -1, -1, g_code.len, 4, inst.a, -1, 0, inst.aux)
            }
            i += 1
            continue
        }
        if op == IROp.StackObjPush {
            if g_rt_fn_stack_push >= 0 {
                let jp = a64_b_patch()
                ra_push_mc_cold(jp, -1, -1, g_code.len, 5, inst.a, -1, inst.imm, inst.aux)
            }
            i += 1
            continue
        }
        if op == IROp.StackObjPop {
            if g_rt_fn_stack_pop >= 0 {
                let jp = a64_b_patch()
                ra_push_mc_cold(jp, -1, -1, g_code.len, 6, inst.a, inst.b, 0, inst.aux)
            }
            i += 1
            continue
        }
        if op == IROp.RaceCheck {
            if g_rt_fn_race_check >= 0 {
                let jp = a64_b_patch()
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
                    if fn_use_sret {
                        a64_load_gpr_into(inst.a, A64_X1)
                        a64_ldr64(A64_X0, A64_FP, g_sret_slot_off)
                        a64_emit_memcpy_x0_x1(sz)
                    } else {
                        a64_load_gpr_into(inst.a, A64_X8)
                        var esz: i64 = 0
                        let hcnt = a64_hfa_info(inst.tid, &esz)
                        if hcnt > 0 {
                            var hi: i64 = 0
                            while hi < hcnt {
                                if esz == 4      { a64_ldr_f32(hi, A64_X8, hi * 4) }
                                else if esz == 8 { a64_ldr_f64(hi, A64_X8, hi * 8) }
                                else             { a64_ldr_v128(hi, A64_X8, hi * 16) }
                                hi += 1
                            }
                        } else {
                            var rem0 = sz
                            if rem0 > 8 { rem0 = 8 }
                            a64_load_le_bytes(A64_X0, A64_X8, 0, rem0)
                            if sz > 8 {
                                a64_load_le_bytes(A64_X1, A64_X8, 8, sz - 8)
                            }
                        }
                    }
                } else if type_is_xmm(inst.tid) {
                    a64_load_fp_into(inst.a, 0)
                } else {
                    let hr = g_ra_reg[inst.a]
                    if hr >= 0 {
                        if inst.tid != TID_BOOL { a64_normalize_narrow(A64_X0, hr, inst.tid) }
                        else                    { a64_mov_rr(A64_X0, hr) }
                    } else {
                        a64_load_gpr_into(inst.a, A64_X0)
                        if inst.tid != TID_BOOL { a64_normalize_narrow(A64_X0, A64_X0, inst.tid) }
                    }
                }
            }
            if i != cnt - 1 {
                let p = a64_b_patch()
                ra_push_ret_patch(p)
            }
            i += 1
            continue
        }

        // --- Architecture-Independent Atomics (ARMv8.0-A LL/SC & --cpu=lse ARMv8.1-A) ---
        if op == IROp.AtomicFence {
            if inst.imm == ATOMIC_ACQUIRE {
                a64_dmb_ishld()
            } else if inst.imm >= ATOMIC_RELEASE {
                // C11 release/acq_rel/seq_cst fence must order prior loads AND stores -> dmb ish
                a64_dmb_ish()
            }
            i += 1
            continue
        }
        if op == IROp.AtomicLoad {
            let pr = a64_load_gpr(inst.a, A64_X1)
            let sz = type_sizeof(inst.tid)
            var szc: i64 = 3
            if sz == 1      { szc = 0 }
            else if sz == 2 { szc = 1 }
            else if sz == 4 { szc = 2 }
            if inst.imm == ATOMIC_RELAXED {
                a64_emit_typed_load(inst.dst, pr, 0, inst.tid)
            } else {
                var dr: i64 = A64_X0
                if g_ra_reg[inst.dst] >= 0 { dr = g_ra_reg[inst.dst] }
                a64_ldar(szc, dr, pr)
                a64_normalize_narrow(dr, dr, inst.tid)
                if g_ra_reg[inst.dst] < 0 { a64_store_gpr_from(inst.dst, dr) }
            }
            i += 1
            continue
        }
        if op == IROp.AtomicStore {
            let pr = a64_load_gpr(inst.a, A64_X1)
            let vr = a64_load_gpr(inst.b, A64_X0)
            let sz = type_sizeof(inst.tid)
            var szc: i64 = 3
            if sz == 1      { szc = 0 }
            else if sz == 2 { szc = 1 }
            else if sz == 4 { szc = 2 }
            if inst.imm == ATOMIC_RELAXED {
                if sz == 1      { a64_strb(vr, pr, 0) }
                else if sz == 2 { a64_strh(vr, pr, 0) }
                else if sz == 4 { a64_str32(vr, pr, 0) }
                else            { a64_str64(vr, pr, 0) }
            } else {
                a64_stlr(szc, vr, pr)
            }
            i += 1
            continue
        }
        if op >= IROp.AtomicXchg && op <= IROp.AtomicFetchXor {
            let sz = type_sizeof(inst.tid)
            var szc: i64 = 3
            if sz == 1      { szc = 0 }
            else if sz == 2 { szc = 1 }
            else if sz == 4 { szc = 2 }
            let use_lse = (g_cpu_feats & ARM_FEAT_LSE) != 0

            // Load ptr into x3, rhs/expected into x1 (and desired into x2 for CAS) BEFORE entering LL/SC loop
            a64_load_gpr_into(inst.a, A64_X3)
            a64_load_gpr_into(inst.b, A64_X1)
            if op == IROp.AtomicCas {
                a64_load_gpr_into(inst.aux, A64_X2)
                // Zero-extend expected in x1 to exact narrow width (matches ldxr / LSE cas zero-extension)
                if sz == 1      { a64_uxtb(A64_X1, A64_X1) }
                else if sz == 2 { a64_uxth(A64_X1, A64_X1) }
                else if sz == 4 { a64_mov32_rr(A64_X1, A64_X1) }

                let succ = inst.imm & 15
                let fail = (inst.imm >> 4) & 15
                var acq: i64 = 0
                var rel: i64 = 0
                if succ == ATOMIC_ACQUIRE || succ == ATOMIC_ACQ_REL || succ == ATOMIC_SEQ_CST ||
                   fail == ATOMIC_ACQUIRE || fail == ATOMIC_SEQ_CST { acq = 1 }
                if succ == ATOMIC_RELEASE || succ == ATOMIC_ACQ_REL || succ == ATOMIC_SEQ_CST { rel = 1 }

                if use_lse {
                    a64_mov_rr(A64_X0, A64_X1)
                    a64_lse_cas(szc, acq, rel, A64_X0, A64_X2, A64_X3)
                } else {
                    // Baseline ARMv8.0-A LL/SC CAS loop (zero spills inside exclusive monitor)
                    let loop_top = g_code.len
                    a64_ldxr(szc, acq, A64_X0, A64_X3)
                    a64_cmp_rr(A64_X0, A64_X1)
                    let j_mis = a64_b_cond_patch(A64_CC_NE)
                    a64_stxr(szc, rel, A64_X4, A64_X2, A64_X3)
                    let j_retry = a64_cbnz_patch(A64_X4)
                    a64_patch_branch(j_retry, loop_top)
                    let j_done = a64_b_patch()
                    a64_patch_branch(j_mis, g_code.len)
                    a64_clrex()
                    a64_patch_branch(j_done, g_code.len)
                }
            } else {
                let ord = inst.imm
                var acq: i64 = 0
                var rel: i64 = 0
                if ord == ATOMIC_ACQUIRE || ord == ATOMIC_ACQ_REL || ord == ATOMIC_SEQ_CST { acq = 1 }
                if ord == ATOMIC_RELEASE || ord == ATOMIC_ACQ_REL || ord == ATOMIC_SEQ_CST { rel = 1 }

                if use_lse {
                    if op == IROp.AtomicXchg {
                        a64_lse_swp(szc, acq, rel, A64_X1, A64_X0, A64_X3)
                    } else if op == IROp.AtomicFetchAdd {
                        a64_lse_ldop(szc, 0, acq, rel, A64_X1, A64_X0, A64_X3) // LDADD
                    } else if op == IROp.AtomicFetchSub {
                        a64_neg(A64_X2, A64_X1)
                        a64_lse_ldop(szc, 0, acq, rel, A64_X2, A64_X0, A64_X3) // LDADD(-rhs)
                    } else if op == IROp.AtomicFetchAnd {
                        a64_mvn(A64_X2, A64_X1)
                        a64_lse_ldop(szc, 1, acq, rel, A64_X2, A64_X0, A64_X3) // LDCLR(~rhs)
                    } else if op == IROp.AtomicFetchOr {
                        a64_lse_ldop(szc, 3, acq, rel, A64_X1, A64_X0, A64_X3) // LDSET
                    } else {
                        a64_lse_ldop(szc, 2, acq, rel, A64_X1, A64_X0, A64_X3) // LDEOR
                    }
                } else {
                    let loop_top = g_code.len
                    a64_ldxr(szc, acq, A64_X0, A64_X3)
                    if op == IROp.AtomicXchg          { a64_mov_rr(A64_X2, A64_X1) }
                    else if op == IROp.AtomicFetchAdd { a64_add_rr(A64_X2, A64_X0, A64_X1) }
                    else if op == IROp.AtomicFetchSub { a64_sub_rr(A64_X2, A64_X0, A64_X1) }
                    else if op == IROp.AtomicFetchAnd { a64_and_rr(A64_X2, A64_X0, A64_X1) }
                    else if op == IROp.AtomicFetchOr  { a64_orr_rr(A64_X2, A64_X0, A64_X1) }
                    else                              { a64_eor_rr(A64_X2, A64_X0, A64_X1) }
                    a64_stxr(szc, rel, A64_X4, A64_X2, A64_X3)
                    let j_retry = a64_cbnz_patch(A64_X4)
                    a64_patch_branch(j_retry, loop_top)
                }
            }
            // Sign/zero-extend returned old_val in x0 to exact tid on BOTH LL/SC AND LSE
            a64_normalize_narrow(A64_X0, A64_X0, inst.tid)
            if inst.dst >= 0 { a64_store_gpr_from(inst.dst, A64_X0) }
            i += 1
            continue
        }

        i += 1
    }

    // --- Epilogue ---
    let epilogue_off = g_code.len
    var rp: i64 = 0
    while rp < g_ret_patch_cnt {
        a64_patch_branch(g_ret_patch_off[rp], epilogue_off)
        rp += 1
    }

    // Patch all internal label branches
    var jp: i64 = 0
    while jp < g_jmp_patch_cnt {
        let po = g_jmp_patch_off[jp]
        let tgt = g_lbl_code_off[g_jmp_patch_lbl[jp]]
        a64_patch_branch(po, tgt)
        jp += 1
    }

    if is_frameless_leaf {
        a64_ret()
    } else {
        // Restore callee-saved FP d8..d15
        var roff = fp_save_start
        k = 0
        while k + 1 < cs_fp_cnt {
            a64_ldp_f64(cs_fps[k], cs_fps[k + 1], A64_FP, roff)
            roff += 16
            k += 2
        }
        if k < cs_fp_cnt {
            a64_ldr_f64(cs_fps[k], A64_FP, roff)
        }

        // Restore callee-saved GPRs x19..x28
        roff = 16
        k = 0
        while k + 1 < cs_gpr_cnt {
            a64_ldp64(cs_gprs[k], cs_gprs[k + 1], A64_FP, roff)
            roff += 16
            k += 2
        }
        if k < cs_gpr_cnt {
            a64_ldr64(cs_gprs[k], A64_FP, roff)
        }

        // Restore (x29, x30) and deallocate bottom-anchored frame
        if g_arm_fp_off <= 504 {
            a64_ldp64(A64_FP, A64_LR, A64_SP, g_arm_fp_off)
        } else {
            a64_mov_rr(A64_S0, A64_FP)
            a64_ldp64(A64_FP, A64_LR, A64_S0, 0)
        }
        a64_add_any(A64_SP, A64_SP, g_arm_frame_sz)
        a64_ret()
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
            a64_mov_ri64(A64_X0, kind)
            a64_mov_ri64(A64_X1, line)
            if g_rt_fn_trap >= 0 {
                let pt = a64_bl_patch()
                add_reloc_fmt(RelocKind.FnCall, RelocFmt.Arm64Bl26, pt, g_rt_fn_trap)
            }
            a64_brk0()
        }
        g_cold_off[ci] = stub_off
        a64_patch_branch(g_cold_patch[ci], stub_off)
        ci += 1
    }

    // --- Cold Preserve-All MemCheck / ProvCheck Slow Stubs ---
    var mi: i64 = 0
    while mi < g_mc_cold_cnt {
        let mstub = g_code.len
        a64_patch_branch(g_mc_cold_p0[mi], mstub)
        if g_mc_cold_p1[mi] >= 0 { a64_patch_branch(g_mc_cold_p1[mi], mstub) }
        if g_mc_cold_p2[mi] >= 0 { a64_patch_branch(g_mc_cold_p2[mi], mstub) }

        // Save all allocatable caller-saved GPRs (x5..x15 + x30 = 12 regs = 96B)
        a64_sub_imm(A64_SP, A64_SP, 96)
        a64_stp64(A64_X5, A64_X6, A64_SP, 0)
        a64_stp64(A64_X7, 9, A64_SP, 16)
        a64_stp64(10, 11, A64_SP, 32)
        a64_stp64(12, 13, A64_SP, 48)
        a64_stp64(14, 15, A64_SP, 64)
        a64_stp64(A64_X8, A64_LR, A64_SP, 80)

        let mck = g_mc_cold_prov[mi]
        if mck == 1 {
            a64_load_gpr_into(g_mc_cold_va[mi], A64_X0)
            a64_load_gpr_into(g_mc_cold_vb[mi], A64_X1)
            a64_mov_ri64(A64_X2, g_mc_cold_sz[mi])
            a64_mov_ri64(A64_X3, g_mc_cold_line[mi])
            let pc = a64_bl_patch()
            add_reloc_fmt(RelocKind.FnCall, RelocFmt.Arm64Bl26, pc, g_rt_fn_check_prov)
        } else if mck == 2 {
            a64_load_gpr_into(g_mc_cold_va[mi], A64_X0)
            if g_mc_cold_vb[mi] >= 0 {
                a64_load_gpr_into(g_mc_cold_vb[mi], A64_X1)
            } else {
                a64_mov_ri64(A64_X1, g_mc_cold_sz[mi] >> 4)
            }
            a64_mov_ri64(A64_X2, g_mc_cold_sz[mi] & 15)
            a64_mov_ri64(A64_X3, g_mc_cold_line[mi])
            let pc = a64_bl_patch()
            add_reloc_fmt(RelocKind.FnCall, RelocFmt.Arm64Bl26, pc, g_rt_fn_check_range)
        } else if mck == 3 || mck == 4 {
            a64_load_gpr_into(g_mc_cold_va[mi], A64_X0)
            a64_mov_ri64(A64_X1, g_mc_cold_line[mi])
            let pc = a64_bl_patch()
            if mck == 3 { add_reloc_fmt(RelocKind.FnCall, RelocFmt.Arm64Bl26, pc, g_rt_fn_prov_expose) }
            else        { add_reloc_fmt(RelocKind.FnCall, RelocFmt.Arm64Bl26, pc, g_rt_fn_prov_from_int) }
        } else if mck == 5 || mck == 7 {
            a64_load_gpr_into(g_mc_cold_va[mi], A64_X0)
            a64_mov_ri64(A64_X1, g_mc_cold_sz[mi])
            a64_mov_ri64(A64_X2, g_mc_cold_line[mi])
            let pc = a64_bl_patch()
            if mck == 5 { add_reloc_fmt(RelocKind.FnCall, RelocFmt.Arm64Bl26, pc, g_rt_fn_stack_push) }
            else        { add_reloc_fmt(RelocKind.FnCall, RelocFmt.Arm64Bl26, pc, g_rt_fn_race_check) }
        } else if mck == 6 {
            // StackObjPop(lo, hi, line)
            a64_load_gpr_into(g_mc_cold_va[mi], A64_X0)
            a64_load_gpr_into(g_mc_cold_vb[mi], A64_X1)
            a64_mov_ri64(A64_X2, g_mc_cold_line[mi])
            let pc = a64_bl_patch()
            add_reloc_fmt(RelocKind.FnCall, RelocFmt.Arm64Bl26, pc, g_rt_fn_stack_pop)
        } else {
            a64_load_gpr_into(g_mc_cold_va[mi], A64_X0)
            a64_mov_ri64(A64_X1, g_mc_cold_sz[mi])
            a64_mov_ri64(A64_X2, g_mc_cold_line[mi])
            let pc = a64_bl_patch()
            add_reloc_fmt(RelocKind.FnCall, RelocFmt.Arm64Bl26, pc, g_rt_fn_check_access)
        }

        a64_ldp64(A64_X8, A64_LR, A64_SP, 80)
        a64_ldp64(14, 15, A64_SP, 64)
        a64_ldp64(12, 13, A64_SP, 48)
        a64_ldp64(10, 11, A64_SP, 32)
        a64_ldp64(A64_X7, 9, A64_SP, 16)
        a64_ldp64(A64_X5, A64_X6, A64_SP, 0)
        a64_add_imm(A64_SP, A64_SP, 96)
        let jb = a64_b_patch()
        a64_patch_branch(jb, g_mc_cold_res[mi])
        mi += 1
    }

    g_funcs[fi].code_size = g_code.len - g_funcs[fi].code_off
}

// --- AArch64 Program Codegen Entry Point ---
fn codegen_program_arm64() {
    if g_emit_shared == 0 && (g_main_fn_idx < 0 || g_funcs[g_main_fn_idx].defined == 0) {
        die_msg("missing 'fn main()' entry point")
    }
    if g_mem_mode >= 1 {
        mem_rt_resolve_symbols()
    }

    // Emit _start at g_code offset 0 (omitted for --shared .so / .dylib)
    if g_emit_shared == 0 {
        if g_target_os == OS_MACOS {
            // macOS ARM64 LC_MAIN entry: dyld invokes _start(argc in x0, argv in x1) as C fn
            a64_sub_imm(A64_SP, A64_SP, 16)
            a64_stp64(A64_FP, A64_LR, A64_SP, 0)
            a64_mov_sp(A64_FP, A64_SP)
            let p_main = a64_bl_patch()
            add_reloc_fmt(RelocKind.FnCall, RelocFmt.Arm64Bl26, p_main, g_main_fn_idx)
            if g_mem_mode >= 1 && g_rt_program_has_allocs != 0 && g_rt_fn_on_exit >= 0 {
                let p_rt_ex = a64_bl_patch()
                add_reloc_fmt(RelocKind.FnCall, RelocFmt.Arm64Bl26, p_rt_ex, g_rt_fn_on_exit)
            }
            a64_ldp64(A64_FP, A64_LR, A64_SP, 0)
            a64_add_imm(A64_SP, A64_SP, 16)
            a64_ret()
        } else {
            // Linux / Android AArch64 entry: [sp]=argc, sp+8=argv, bl main, [bl on_exit], svc exit_group(94)
            a64_ldr64(A64_X0, A64_SP, 0)
            a64_add_imm(A64_X1, A64_SP, 8)
            let p_main = a64_bl_patch()
            add_reloc_fmt(RelocKind.FnCall, RelocFmt.Arm64Bl26, p_main, g_main_fn_idx)
            if g_mem_mode >= 1 && g_rt_program_has_allocs != 0 && g_rt_fn_on_exit >= 0 {
                let p_rt_ex = a64_bl_patch()
                add_reloc_fmt(RelocKind.FnCall, RelocFmt.Arm64Bl26, p_rt_ex, g_rt_fn_on_exit)
            }
            a64_movz(A64_X8, 94, 0) // SYS_exit_group on AArch64
            a64_svc0()
            a64_brk0()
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
            a64_codegen_fn(fi)
        }
        fi += 1
    }
}
