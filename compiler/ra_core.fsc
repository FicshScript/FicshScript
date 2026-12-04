// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// FicshScript Compiler (ficshc) - Target-Parameterized Linear-Scan RegAlloc
// Shared by x86-64 (SysV + Win64) and AArch64 (AAPCS64 + DarwinARM64) via
// TargetRADesc: separate register pools, callee-saved FP/SIMD width rules
// (e.g. AArch64 v8..v15 scalar-only, Win64 XMM6..15 128-bit-only), immediate
// folding rules, and negative-rbp vs bottom-anchored positive-x29 frames

struct TargetRADesc {
    is_arm64: i64,             // 0 = x86-64, 1 = AArch64
    is_win: i64,               // 1 = Win64 ABI (prefer callee-saved FP regs first)
    uses_sret: i64,            // 1 if function returns aggregate via hidden sret pointer
    gpr_cs: [16]i64,           // callee-saved GPR pool
    gpr_cs_cnt: i64,
    gpr_tmp: [16]i64,          // caller-saved GPR pool (non-param-hv)
    gpr_tmp_cnt: i64,
    param_tmp: [16]i64,        // safe caller-saved GPR pool for non-cross-call param home_vregs
    param_tmp_cnt: i64,
    fp_cs: [16]i64,            // callee-saved FP/SIMD pool (Win64 XMM6..15; ARM64 V8..V15)
    fp_cs_cnt: i64,
    fp_tmp: [32]i64,           // caller-saved FP/SIMD pool (non-param-hv)
    fp_tmp_cnt: i64,
    fp_param_tmp: [32]i64,     // safe caller-saved FP/SIMD pool for param home_vregs
    fp_param_tmp_cnt: i64,
    callee_fp_saves_v128: i64, // 1 on Win64 (128b saved), 0 on AArch64 (only low 64b d8..d15 saved)
    callee_fp_saves_v256: i64, // 0 everywhere (YMM upper 128b never callee-saved)
    imm_fold_mode: i64,        // 0 = x86-64 imm32, 1 = AArch64 imm12 (0..4095)
    frame_positive_offs: i64,  // 0 = x86-64 negative rbp offsets, 1 = AArch64 positive x29 offsets
}

// Per-function Register Allocator tables (growable; no fixed vreg/label/patch caps)
var g_ra_start: *i64 = 0
var g_ra_end: *i64 = 0
var g_ra_cross: *i64 = 0
var g_ra_is_xmm: *i64 = 0
var g_ra_tid: *i64 = 0
var g_ra_reg: *i64 = 0         // hardware reg (0..31), or -1 if spilled
var g_ra_spill: *i64 = 0       // negative rbp offset (x64) or positive x29 offset (arm64) if spilled
var g_ra_is_param_hv: *i64 = 0 // 1 if vreg is a parameter home_vreg
var g_ra_def_cnt: *i64 = 0
var g_cfi_first_fn: i64 = -1   // lowest-address defined fn in .text (for exact CFI bounds)
var g_cfi_last_fn: i64 = -1    // highest-address defined fn in .text (for exact CFI bounds)
var g_ra_use_cnt: *i64 = 0
var g_ra_nonimm_cnt: *i64 = 0
var g_ra_is_imm32: *i64 = 0
var g_ra_cval: *i64 = 0
var g_ra_fold_imm: *i64 = 0    // 1 if ConstI is 100% immediate-folded (elide mov)
var g_ra_fused_cmp: *i64 = 0   // 1 if Cmp is fused with following BrZ/BrNZ/Select (elide setcc)
var g_ra_order: *i64 = 0       // live vregs sorted by g_ra_start ascending (true linear scan)
var g_ra_weight: *i64 = 0      // loop-depth-weighted spill priority per vreg
var g_ra_pref_v: *i64 = 0      // preferred coalescing source vreg (or -1)
var g_ra_vreg_cap: i64 = 0

var g_lbl_ir_pos: *i64 = 0
var g_lbl_code_off: *i64 = 0
var g_lbl_is_loop: *i64 = 0
var g_ra_lbl_cap: i64 = 0

var g_jmp_patch_off: *i64 = 0
var g_jmp_patch_lbl: *i64 = 0
var g_jmp_patch_cap: i64 = 0
var g_jmp_patch_cnt: i64 = 0

var g_ra_be_tgt: *i64 = 0
var g_ra_be_end: *i64 = 0
var g_ra_be_cap: i64 = 0

var g_ra_call_pos: *i64 = 0
var g_ra_call_cap: i64 = 0

var g_cold_patch: *i64 = 0
var g_cold_kind: *i64 = 0
var g_cold_line: *i64 = 0
var g_cold_off: *i64 = 0
var g_cold_cap: i64 = 0
var g_cold_cnt: i64 = 0

// Out-of-line preserve-all cold stubs for MemCheck / ProvCheck slow paths
var g_mc_cold_p0: *i64 = 0
var g_mc_cold_p1: *i64 = 0
var g_mc_cold_p2: *i64 = 0
var g_mc_cold_res: *i64 = 0
var g_mc_cold_prov: *i64 = 0
var g_mc_cold_va: *i64 = 0
var g_mc_cold_vb: *i64 = 0
var g_mc_cold_sz: *i64 = 0
var g_mc_cold_line: *i64 = 0
var g_mc_cold_cap: i64 = 0
var g_mc_cold_cnt: i64 = 0

var g_ret_patch_off: *i64 = 0
var g_ret_patch_cap: i64 = 0
var g_ret_patch_cnt: i64 = 0

var g_used_callee_gpr: i64 = 0   // bitmask of used callee-saved GPRs
var g_used_callee_xmm: i64 = 0   // bitmask of used callee-saved FP/SIMD regs
var g_frame_stack_bytes: i64 = 0 // x64: total local + spill + out bytes below saved regs
var g_call_stage_off: i64 = 0    // positive sp offset for call arg staging
var g_sret_slot_off: i64 = 0     // rbp (x64, <0) or x29 (arm64, >0) offset for hidden sret ptr (0 if none)
var g_has_calls: i64 = 0
var g_fn_uses_avx2: i64 = 0      // 1 if current function uses 256-bit YMM AVX2 vectors

// AArch64 bottom-anchored positive-offset frame geometry
var g_arm_fp_off: i64 = 0        // x29 = sp + g_arm_fp_off (= out_args_sz)
var g_arm_saved_area: i64 = 0    // bytes of saved x19..x28 + d8..d15 at [x29+16 ..)
var g_arm_frame_sz: i64 = 0      // total 16B-aligned frame size (sub sp, sp, #g_arm_frame_sz)

// Windows kernel32!ExitProcess extern index (auto-added when OS_WINDOWS)
var g_win_exit_ext_idx: i64 = -1

fn backend_init() {
    g_ra_vreg_cap   = 8192
    g_ra_lbl_cap    = 4096
    g_jmp_patch_cap = 4096
    g_ra_be_cap     = 4096
    g_ra_call_cap   = 4096
    g_cold_cap      = 1024
    g_mc_cold_cap   = 1024
    g_ret_patch_cap = 256

    g_ra_start       = mmap_alloc_buf(g_ra_vreg_cap, sizeof(i64)) as *i64
    g_ra_end         = mmap_alloc_buf(g_ra_vreg_cap, sizeof(i64)) as *i64
    g_ra_cross       = mmap_alloc_buf(g_ra_vreg_cap, sizeof(i64)) as *i64
    g_ra_is_xmm      = mmap_alloc_buf(g_ra_vreg_cap, sizeof(i64)) as *i64
    g_ra_tid         = mmap_alloc_buf(g_ra_vreg_cap, sizeof(i64)) as *i64
    g_ra_reg         = mmap_alloc_buf(g_ra_vreg_cap, sizeof(i64)) as *i64
    g_ra_spill       = mmap_alloc_buf(g_ra_vreg_cap, sizeof(i64)) as *i64
    g_ra_is_param_hv = mmap_alloc_buf(g_ra_vreg_cap, sizeof(i64)) as *i64
    g_ra_def_cnt     = mmap_alloc_buf(g_ra_vreg_cap, sizeof(i64)) as *i64
    g_ra_use_cnt     = mmap_alloc_buf(g_ra_vreg_cap, sizeof(i64)) as *i64
    g_ra_nonimm_cnt  = mmap_alloc_buf(g_ra_vreg_cap, sizeof(i64)) as *i64
    g_ra_is_imm32    = mmap_alloc_buf(g_ra_vreg_cap, sizeof(i64)) as *i64
    g_ra_cval        = mmap_alloc_buf(g_ra_vreg_cap, sizeof(i64)) as *i64
    g_ra_fold_imm    = mmap_alloc_buf(g_ra_vreg_cap, sizeof(i64)) as *i64
    g_ra_fused_cmp   = mmap_alloc_buf(g_ra_vreg_cap, sizeof(i64)) as *i64
    g_ra_order       = mmap_alloc_buf(g_ra_vreg_cap, sizeof(i64)) as *i64
    g_ra_weight      = mmap_alloc_buf(g_ra_vreg_cap, sizeof(i64)) as *i64
    g_ra_pref_v      = mmap_alloc_buf(g_ra_vreg_cap, sizeof(i64)) as *i64

    g_lbl_ir_pos     = mmap_alloc_buf(g_ra_lbl_cap, sizeof(i64)) as *i64
    g_lbl_code_off   = mmap_alloc_buf(g_ra_lbl_cap, sizeof(i64)) as *i64
    g_lbl_is_loop    = mmap_alloc_buf(g_ra_lbl_cap, sizeof(i64)) as *i64
    g_jmp_patch_off  = mmap_alloc_buf(g_jmp_patch_cap, sizeof(i64)) as *i64
    g_jmp_patch_lbl  = mmap_alloc_buf(g_jmp_patch_cap, sizeof(i64)) as *i64
    g_ra_be_tgt      = mmap_alloc_buf(g_ra_be_cap, sizeof(i64)) as *i64
    g_ra_be_end      = mmap_alloc_buf(g_ra_be_cap, sizeof(i64)) as *i64
    g_ra_call_pos    = mmap_alloc_buf(g_ra_call_cap, sizeof(i64)) as *i64
    g_cold_patch     = mmap_alloc_buf(g_cold_cap, sizeof(i64)) as *i64
    g_cold_kind      = mmap_alloc_buf(g_cold_cap, sizeof(i64)) as *i64
    g_cold_line      = mmap_alloc_buf(g_cold_cap, sizeof(i64)) as *i64
    g_cold_off       = mmap_alloc_buf(g_cold_cap, sizeof(i64)) as *i64
    g_mc_cold_p0     = mmap_alloc_buf(g_mc_cold_cap, sizeof(i64)) as *i64
    g_mc_cold_p1     = mmap_alloc_buf(g_mc_cold_cap, sizeof(i64)) as *i64
    g_mc_cold_p2     = mmap_alloc_buf(g_mc_cold_cap, sizeof(i64)) as *i64
    g_mc_cold_res    = mmap_alloc_buf(g_mc_cold_cap, sizeof(i64)) as *i64
    g_mc_cold_prov   = mmap_alloc_buf(g_mc_cold_cap, sizeof(i64)) as *i64
    g_mc_cold_va     = mmap_alloc_buf(g_mc_cold_cap, sizeof(i64)) as *i64
    g_mc_cold_vb     = mmap_alloc_buf(g_mc_cold_cap, sizeof(i64)) as *i64
    g_mc_cold_sz     = mmap_alloc_buf(g_mc_cold_cap, sizeof(i64)) as *i64
    g_mc_cold_line   = mmap_alloc_buf(g_mc_cold_cap, sizeof(i64)) as *i64
    g_ret_patch_off  = mmap_alloc_buf(g_ret_patch_cap, sizeof(i64)) as *i64
}

fn ra_ensure_vreg_cap(need: i64) {
    if need <= g_ra_vreg_cap { return }
    let old = g_ra_vreg_cap
    var nc = old
    g_ra_start       = mmap_grow_buf(g_ra_start as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ra_end         = mmap_grow_buf(g_ra_end as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ra_cross       = mmap_grow_buf(g_ra_cross as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ra_is_xmm      = mmap_grow_buf(g_ra_is_xmm as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ra_tid         = mmap_grow_buf(g_ra_tid as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ra_reg         = mmap_grow_buf(g_ra_reg as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ra_spill       = mmap_grow_buf(g_ra_spill as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ra_is_param_hv = mmap_grow_buf(g_ra_is_param_hv as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ra_def_cnt     = mmap_grow_buf(g_ra_def_cnt as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ra_use_cnt     = mmap_grow_buf(g_ra_use_cnt as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ra_nonimm_cnt  = mmap_grow_buf(g_ra_nonimm_cnt as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ra_is_imm32    = mmap_grow_buf(g_ra_is_imm32 as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ra_cval        = mmap_grow_buf(g_ra_cval as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ra_fold_imm    = mmap_grow_buf(g_ra_fold_imm as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ra_fused_cmp   = mmap_grow_buf(g_ra_fused_cmp as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ra_order       = mmap_grow_buf(g_ra_order as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ra_weight      = mmap_grow_buf(g_ra_weight as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ra_pref_v      = mmap_grow_buf(g_ra_pref_v as *u8, old, sizeof(i64), need, &g_ra_vreg_cap) as *i64
}

fn ra_ensure_lbl_cap(need: i64) {
    if need <= g_ra_lbl_cap { return }
    let old = g_ra_lbl_cap
    var nc = old
    g_lbl_ir_pos   = mmap_grow_buf(g_lbl_ir_pos as *u8, old, sizeof(i64), need, &nc) as *i64
    g_lbl_code_off = mmap_grow_buf(g_lbl_code_off as *u8, old, sizeof(i64), need, &nc) as *i64
    g_lbl_is_loop  = mmap_grow_buf(g_lbl_is_loop as *u8, old, sizeof(i64), need, &g_ra_lbl_cap) as *i64
}

fn ra_push_jmp_patch(off: i64, lbl: i64) {
    if g_jmp_patch_cnt >= g_jmp_patch_cap {
        let old = g_jmp_patch_cap
        var nc = old
        g_jmp_patch_off = mmap_grow_buf(g_jmp_patch_off as *u8, old, sizeof(i64), g_jmp_patch_cnt + 1, &nc) as *i64
        g_jmp_patch_lbl = mmap_grow_buf(g_jmp_patch_lbl as *u8, old, sizeof(i64), g_jmp_patch_cnt + 1, &g_jmp_patch_cap) as *i64
    }
    g_jmp_patch_off[g_jmp_patch_cnt] = off
    g_jmp_patch_lbl[g_jmp_patch_cnt] = lbl
    g_jmp_patch_cnt += 1
}

fn ra_push_cold_trap(patch: i64, kind: i64, line: i64) {
    if g_cold_cnt >= g_cold_cap {
        let old = g_cold_cap
        var nc = old
        g_cold_patch = mmap_grow_buf(g_cold_patch as *u8, old, sizeof(i64), g_cold_cnt + 1, &nc) as *i64
        g_cold_kind  = mmap_grow_buf(g_cold_kind as *u8, old, sizeof(i64), g_cold_cnt + 1, &nc) as *i64
        g_cold_line  = mmap_grow_buf(g_cold_line as *u8, old, sizeof(i64), g_cold_cnt + 1, &nc) as *i64
        g_cold_off   = mmap_grow_buf(g_cold_off as *u8, old, sizeof(i64), g_cold_cnt + 1, &g_cold_cap) as *i64
    }
    g_cold_patch[g_cold_cnt] = patch
    g_cold_kind[g_cold_cnt]  = kind
    g_cold_line[g_cold_cnt]  = line
    g_cold_cnt += 1
}

fn ra_push_mc_cold(p0: i64, p1: i64, p2: i64, res: i64, is_prov: i64, va: i64, vb: i64, sz: i64, line: i64) {
    if g_mc_cold_cnt >= g_mc_cold_cap {
        let old = g_mc_cold_cap
        var nc = old
        g_mc_cold_p0   = mmap_grow_buf(g_mc_cold_p0 as *u8, old, sizeof(i64), g_mc_cold_cnt + 1, &nc) as *i64
        g_mc_cold_p1   = mmap_grow_buf(g_mc_cold_p1 as *u8, old, sizeof(i64), g_mc_cold_cnt + 1, &nc) as *i64
        g_mc_cold_p2   = mmap_grow_buf(g_mc_cold_p2 as *u8, old, sizeof(i64), g_mc_cold_cnt + 1, &nc) as *i64
        g_mc_cold_res  = mmap_grow_buf(g_mc_cold_res as *u8, old, sizeof(i64), g_mc_cold_cnt + 1, &nc) as *i64
        g_mc_cold_prov = mmap_grow_buf(g_mc_cold_prov as *u8, old, sizeof(i64), g_mc_cold_cnt + 1, &nc) as *i64
        g_mc_cold_va   = mmap_grow_buf(g_mc_cold_va as *u8, old, sizeof(i64), g_mc_cold_cnt + 1, &nc) as *i64
        g_mc_cold_vb   = mmap_grow_buf(g_mc_cold_vb as *u8, old, sizeof(i64), g_mc_cold_cnt + 1, &nc) as *i64
        g_mc_cold_sz   = mmap_grow_buf(g_mc_cold_sz as *u8, old, sizeof(i64), g_mc_cold_cnt + 1, &nc) as *i64
        g_mc_cold_line = mmap_grow_buf(g_mc_cold_line as *u8, old, sizeof(i64), g_mc_cold_cnt + 1, &g_mc_cold_cap) as *i64
    }
    let idx = g_mc_cold_cnt
    g_mc_cold_p0[idx]   = p0
    g_mc_cold_p1[idx]   = p1
    g_mc_cold_p2[idx]   = p2
    g_mc_cold_res[idx]  = res
    g_mc_cold_prov[idx] = is_prov
    g_mc_cold_va[idx]   = va
    g_mc_cold_vb[idx]   = vb
    g_mc_cold_sz[idx]   = sz
    g_mc_cold_line[idx] = line
    g_mc_cold_cnt += 1
}

fn ra_push_ret_patch(off: i64) {
    if g_ret_patch_cnt >= g_ret_patch_cap {
        g_ret_patch_off = mmap_grow_buf(g_ret_patch_off as *u8, g_ret_patch_cap, sizeof(i64), g_ret_patch_cnt + 1, &g_ret_patch_cap) as *i64
    }
    g_ret_patch_off[g_ret_patch_cnt] = off
    g_ret_patch_cnt += 1
}

fn note_vreg_use(v: i64, pos: i64) {
    if v < 0 { return }
    if pos < g_ra_start[v] { g_ra_start[v] = pos }
    if pos > g_ra_end[v]   { g_ra_end[v] = pos }
}

fn note_vreg_def(v: i64, pos: i64, tid: i64) {
    if v < 0 { return }
    if pos < g_ra_start[v] { g_ra_start[v] = pos }
    if pos > g_ra_end[v]   { g_ra_end[v] = pos }
    g_ra_tid[v] = tid
    if type_is_xmm(tid) { g_ra_is_xmm[v] = 1 }
}

fn ra_pool_contains(pool: *i64, cnt: i64, reg: i64) -> bool {
    var k: i64 = 0
    while k < cnt {
        if pool[k] == reg { return true }
        k += 1
    }
    return false
}

fn ra_allocate_fn_desc(fi: i64, desc: *TargetRADesc) {
    let vc     = g_funcs[fi].vreg_count
    let lcnt   = g_funcs[fi].label_count
    let start  = g_funcs[fi].ir_start
    let cnt    = g_funcs[fi].ir_count
    let sstart = g_funcs[fi].slot_start
    let scnt   = g_funcs[fi].slot_count
    let is_win = desc.is_win != 0
    let pos_fr = desc.frame_positive_offs != 0

    ra_ensure_vreg_cap(vc)
    ra_ensure_lbl_cap(lcnt)

    var v: i64 = 0
    while v < vc {
        g_ra_start[v] = 1000000000
        g_ra_end[v] = -1
        g_ra_cross[v] = 0
        g_ra_is_xmm[v] = 0
        g_ra_tid[v] = TID_I64
        g_ra_reg[v] = -1
        g_ra_spill[v] = 0
        if pos_fr { g_ra_spill[v] = -1 }
        g_ra_is_param_hv[v] = 0
        g_ra_def_cnt[v] = 0
        g_ra_use_cnt[v] = 0
        g_ra_nonimm_cnt[v] = 0
        g_ra_is_imm32[v] = 0
        g_ra_cval[v] = 0
        g_ra_fold_imm[v] = 0
        g_ra_fused_cmp[v] = 0
        g_ra_weight[v] = 0
        g_ra_pref_v[v] = -1
        v += 1
    }
    var l: i64 = 0
    while l < lcnt {
        g_lbl_ir_pos[l] = -1
        g_lbl_code_off[l] = -1
        g_lbl_is_loop[l] = 0
        l += 1
    }

    // Parameter home_vregs start live at entry (-1)
    var si: i64 = 0
    while si < scnt {
        let sl = &g_all_slots[sstart + si]
        if sl.home_vreg >= 0 {
            g_ra_tid[sl.home_vreg] = sl.type_id
            if type_is_xmm(sl.type_id) { g_ra_is_xmm[sl.home_vreg] = 1 }
            if sl.is_param != 0 {
                g_ra_start[sl.home_vreg] = -1
                g_ra_end[sl.home_vreg] = 0
                g_ra_is_param_hv[sl.home_vreg] = 1
                g_ra_def_cnt[sl.home_vreg] += 1
            }
        }
        si += 1
    }

    // Pass 0: Identify single-def foldable constants & fused Cmp+Branch/Select pairs
    var i: i64 = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        let op = inst.op
        if op == IROp.Nop { i += 1; continue }
        if inst_has_vreg_dst(op) && inst.dst >= 0 {
            g_ra_def_cnt[inst.dst] += 1
            if op == IROp.ConstI {
                if desc.imm_fold_mode == 1 {
                    if inst.imm >= 0 && inst.imm <= 4095 {
                        g_ra_is_imm32[inst.dst] = 1
                        g_ra_cval[inst.dst] = inst.imm
                    }
                } else {
                    if inst.imm >= -2147483648 && inst.imm <= 2147483647 {
                        g_ra_is_imm32[inst.dst] = 1
                        g_ra_cval[inst.dst] = inst.imm
                    }
                }
            }
        }
        if inst.a >= 0 { g_ra_use_cnt[inst.a] += 1 }
        if inst.b >= 0 { g_ra_use_cnt[inst.b] += 1 }
        if inst.sret >= 0 { g_ra_use_cnt[inst.sret] += 1 }
        if inst_uses_aux_vreg(inst) && inst.aux >= 0 { g_ra_use_cnt[inst.aux] += 1 }
        i += 1
    }
    v = 0
    while v < vc {
        if g_ra_def_cnt[v] != 1 { g_ra_is_imm32[v] = 0 }
        v += 1
    }
    i = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        let op = inst.op
        if op == IROp.Nop { i += 1; continue }
        if ((op >= IROp.Eq && op <= IROp.UGe) || (op >= IROp.FEq && op <= IROp.FGe)) &&
           inst.dst >= 0 && g_ra_def_cnt[inst.dst] == 1 && g_ra_use_cnt[inst.dst] == 1 {
            var j = i + 1
            while j < cnt && g_ir[start + j].op == IROp.Nop { j += 1 }
            if j < cnt {
                let nop_j = g_ir[start + j].op
                if (nop_j == IROp.BrZ || nop_j == IROp.BrNZ) && g_ir[start + j].a == inst.dst {
                    g_ra_fused_cmp[inst.dst] = 1
                } else if (op >= IROp.Eq && op <= IROp.UGe) && nop_j == IROp.Select &&
                          g_ir[start + j].a == inst.dst && g_ir[start + j].b != inst.dst &&
                          g_ir[start + j].aux != inst.dst {
                    g_ra_fused_cmp[inst.dst] = 1
                }
            }
        }
        if inst.a >= 0 { g_ra_nonimm_cnt[inst.a] += 1 }
        if inst.sret >= 0 { g_ra_nonimm_cnt[inst.sret] += 1 }
        if inst_uses_aux_vreg(inst) && inst.aux >= 0 { g_ra_nonimm_cnt[inst.aux] += 1 }
        if inst.b >= 0 {
            var b_foldable: bool = false
            if g_ra_is_imm32[inst.b] != 0 {
                if desc.imm_fold_mode == 1 {
                    if op == IROp.Add || op == IROp.Sub || op == IROp.BoundsTrap || (op >= IROp.Eq && op <= IROp.UGe) {
                        b_foldable = true
                    } else if (op == IROp.Shl || op == IROp.Shr || op == IROp.Sar) &&
                              g_ra_cval[inst.b] >= 0 && g_ra_cval[inst.b] <= 63 {
                        b_foldable = true
                    }
                } else {
                    if op == IROp.Add || op == IROp.Sub || op == IROp.And || op == IROp.Or ||
                       op == IROp.Xor || op == IROp.Mul || op == IROp.BoundsTrap || (op >= IROp.Eq && op <= IROp.UGe) {
                        b_foldable = true
                    } else if (op == IROp.Shl || op == IROp.Shr || op == IROp.Sar) &&
                              g_ra_cval[inst.b] >= 0 && g_ra_cval[inst.b] <= 63 {
                        b_foldable = true
                    }
                }
            }
            if !b_foldable { g_ra_nonimm_cnt[inst.b] += 1 }
        }
        i += 1
    }
    v = 0
    while v < vc {
        if g_ra_is_imm32[v] != 0 && g_ra_nonimm_cnt[v] == 0 {
            g_ra_fold_imm[v] = 1
        }
        v += 1
    }

    // Pass 1: Record label positions, outgoing stack arg size, calls & basic live intervals
    g_has_calls = 0
    g_fn_uses_avx2 = 0
    var call_cnt: i64 = 0
    var cur_out_bytes: i64 = 0
    var max_out_bytes: i64 = 0
    var max_arg_cnt: i64 = 0
    var pend_arg_cnt: i64 = 0
    var has_stack_out_call: bool = false
    var pend_has_agg: bool = false
    i = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        let op = inst.op
        if op == IROp.Nop { i += 1; continue }
        if op == IROp.Label {
            g_lbl_ir_pos[inst.dst] = i
            i += 1
            continue
        }
        if op == IROp.ConstI && inst.dst >= 0 && g_ra_fold_imm[inst.dst] != 0 {
            i += 1
            continue
        }
        if op == IROp.Arg {
            var asz = align_up(type_sizeof(inst.tid), 8)
            if asz < 8 { asz = 8 }
            cur_out_bytes += asz
            if type_is_aggregate(inst.tid) { pend_has_agg = true }
            pass_arg_reserve(pend_arg_cnt + 1)
            g_pass_arg_a[pend_arg_cnt] = inst.a
            pend_arg_cnt += 1
        }
        if op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall {
            g_has_calls = 1
            if call_cnt >= g_ra_call_cap {
                g_ra_call_pos = mmap_grow_buf(g_ra_call_pos as *u8, g_ra_call_cap, sizeof(i64), call_cnt + 1, &g_ra_call_cap) as *i64
            }
            g_ra_call_pos[call_cnt] = i
            call_cnt += 1
            if cur_out_bytes > max_out_bytes { max_out_bytes = cur_out_bytes }
            if pend_arg_cnt > max_arg_cnt { max_arg_cnt = pend_arg_cnt }
            if pend_has_agg || inst.sret >= 0 || type_is_aggregate(inst.tid) ||
               op == IROp.CallInd || op == IROp.Syscall ||
               (is_win && pend_arg_cnt > 4) || (!is_win && pend_arg_cnt > 6) {
                has_stack_out_call = true
            }
            cur_out_bytes = 0
            pend_has_agg = false
            var pa: i64 = 0
            while pa < pend_arg_cnt {
                note_vreg_use(g_pass_arg_a[pa], i)
                pa += 1
            }
            pend_arg_cnt = 0
        }
        if !((op == IROp.BrZ || op == IROp.BrNZ || op == IROp.Select) && inst.a >= 0 && g_ra_fused_cmp[inst.a] != 0) {
            note_vreg_use(inst.a, i)
        }
        var b_folded_here: bool = false
        if inst.b >= 0 && g_ra_is_imm32[inst.b] != 0 {
            if desc.imm_fold_mode == 1 {
                if op == IROp.Add || op == IROp.Sub || op == IROp.BoundsTrap || (op >= IROp.Eq && op <= IROp.UGe) {
                    b_folded_here = true
                } else if (op == IROp.Shl || op == IROp.Shr || op == IROp.Sar) &&
                          g_ra_cval[inst.b] >= 0 && g_ra_cval[inst.b] <= 63 {
                    b_folded_here = true
                }
            } else {
                if op == IROp.Add || op == IROp.Sub || op == IROp.And || op == IROp.Or ||
                   op == IROp.Xor || op == IROp.Mul || op == IROp.BoundsTrap || (op >= IROp.Eq && op <= IROp.UGe) {
                    b_folded_here = true
                } else if (op == IROp.Shl || op == IROp.Shr || op == IROp.Sar) &&
                          g_ra_cval[inst.b] >= 0 && g_ra_cval[inst.b] <= 63 {
                    b_folded_here = true
                }
            }
        }
        if !b_folded_here {
            note_vreg_use(inst.b, i)
        }
        note_vreg_use(inst.sret, i)
        if inst_uses_aux_vreg(inst) {
            note_vreg_use(inst.aux, i)
        }
        if inst_has_vreg_dst(op) && inst.dst >= 0 && g_ra_fused_cmp[inst.dst] == 0 {
            var dt = inst.tid
            if type_is_avx2(inst.tid) { g_fn_uses_avx2 = 1 }
            if op == IROp.FEq || op == IROp.FNe || op == IROp.FLt ||
               op == IROp.FLe || op == IROp.FGt || op == IROp.FGe {
                dt = TID_BOOL
            } else if op == IROp.VExtract || op == IROp.VHAdd {
                if inst.tid == TID_F64X2 { dt = TID_F64 }
                else if inst.tid == TID_I64X2 { dt = TID_I64 }
                else if inst.tid == TID_I32X4 || inst.tid == TID_I32X8 { dt = TID_I32 }
                else if inst.tid == TID_U32X4 { dt = TID_U32 }
                else if inst.tid == TID_U8X16 { dt = TID_U8 }
                else { dt = TID_F32 }
            }
            note_vreg_def(inst.dst, i, dt)
        }
        i += 1
    }

    // Pass 2: Pre-collect backward jumps and extend live intervals across loops
    var be_cnt: i64 = 0
    i = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        if inst.op == IROp.Jmp || inst.op == IROp.BrZ || inst.op == IROp.BrNZ {
            let target = g_lbl_ir_pos[inst.imm]
            if target >= 0 && target < i {
                if be_cnt >= g_ra_be_cap {
                    let old = g_ra_be_cap
                    var nc = old
                    g_ra_be_tgt = mmap_grow_buf(g_ra_be_tgt as *u8, old, sizeof(i64), be_cnt + 1, &nc) as *i64
                    g_ra_be_end = mmap_grow_buf(g_ra_be_end as *u8, old, sizeof(i64), be_cnt + 1, &g_ra_be_cap) as *i64
                }
                g_ra_be_tgt[be_cnt] = target
                g_ra_be_end[be_cnt] = i
                g_lbl_is_loop[inst.imm] = 1
                be_cnt += 1
            }
        }
        i += 1
    }
    var lp: i64 = 0
    while lp < 2 && be_cnt > 0 {
        var bi: i64 = 0
        while bi < be_cnt {
            let target = g_ra_be_tgt[bi]
            let bend   = g_ra_be_end[bi]
            v = 0
            while v < vc {
                if g_ra_start[v] <= target && g_ra_end[v] >= target && g_ra_end[v] < bend {
                    g_ra_end[v] = bend
                }
                v += 1
            }
            bi += 1
        }
        lp += 1
    }

    // Pass 2b: Loop-nesting-depth spill weights & 2-address coalescing preference hints
    i = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        let op = inst.op
        if op == IROp.Nop { i += 1; continue }
        var depth: i64 = 0
        var bi: i64 = 0
        while bi < be_cnt {
            if i >= g_ra_be_tgt[bi] && i <= g_ra_be_end[bi] { depth += 1 }
            bi += 1
        }
        if depth > 4 { depth = 4 }
        let w: i64 = 1 << (depth * 3)
        if inst_has_vreg_dst(op) && inst.dst >= 0 {
            g_ra_weight[inst.dst] += w
            if g_ra_def_cnt[inst.dst] == 1 {
                if op == IROp.Mov || op == IROp.Cast || op == IROp.Add || op == IROp.Sub ||
                   op == IROp.Mul || op == IROp.And || op == IROp.Or || op == IROp.Xor ||
                   op == IROp.Shl || op == IROp.Shr || op == IROp.Sar ||
                   op == IROp.FAdd || op == IROp.FSub || op == IROp.FMul ||
                   op == IROp.VAdd || op == IROp.VSub || op == IROp.VMul {
                    if inst.a >= 0 { g_ra_pref_v[inst.dst] = inst.a }
                } else if (op == IROp.VFma || op == IROp.Select) && inst.aux >= 0 {
                    g_ra_pref_v[inst.dst] = inst.aux
                }
            }
        }
        if inst.a >= 0 { g_ra_weight[inst.a] += w }
        if inst.b >= 0 { g_ra_weight[inst.b] += w }
        if inst.sret >= 0 { g_ra_weight[inst.sret] += w }
        if inst_uses_aux_vreg(inst) && inst.aux >= 0 { g_ra_weight[inst.aux] += w }
        i += 1
    }

    // Pass 3: Mark intervals crossing any call/syscall
    if call_cnt > 0 {
        v = 0
        while v < vc {
            let s = g_ra_start[v]
            let e = g_ra_end[v]
            if e > s {
                var ci: i64 = 0
                while ci < call_cnt {
                    let cp = g_ra_call_pos[ci]
                    if s < cp && cp < e {
                        g_ra_cross[v] = 1
                        break
                    }
                    ci += 1
                }
            }
            v += 1
        }
    }

    // Pass 4: Hardware register allocation driven by TargetRADesc (with spill-slot reuse & FP eviction)
    var gpr_busy_until: [32]i64
    var gpr_owner: [32]i64
    var xmm_busy_until: [32]i64
    var xmm_owner: [32]i64
    var sp_off: [64]i64
    var sp_sz:  [64]i64
    var sp_end: [64]i64
    var sp_cnt: i64 = 0
    var r: i64 = 0
    while r < 32 {
        gpr_busy_until[r] = -10
        gpr_owner[r] = -1
        xmm_busy_until[r] = -10
        xmm_owner[r] = -1
        r += 1
    }

    g_used_callee_gpr = 0
    g_used_callee_xmm = 0

    var local_bytes: i64 = 0
    g_sret_slot_off = 0
    if pos_fr { g_sret_slot_off = -1 }
    if desc.uses_sret != 0 {
        if pos_fr {
            let pos = align_up(local_bytes, 8)
            g_sret_slot_off = pos
            local_bytes = pos + 8
        } else {
            local_bytes = align_up(local_bytes + 8, 8)
            g_sret_slot_off = -local_bytes
        }
    }

    // Assign local stack slots for non-promoted locals & aggregates
    si = 0
    while si < scnt {
        let sl = &g_all_slots[sstart + si]
        if sl.home_vreg < 0 {
            var sz = type_sizeof(sl.type_id)
            var al = type_alignof(sl.type_id)
            if sz < 8 { sz = 8 }
            if al < 8 { al = 8 }
            if pos_fr {
                let pos = align_up(local_bytes, al)
                sl.stack_off = pos
                local_bytes = pos + sz
            } else {
                local_bytes = align_up(local_bytes + sz, al)
                sl.stack_off = -local_bytes
            }
        }
        si += 1
    }

    // Shell-sort live vregs by g_ra_start ascending
    var live_cnt: i64 = 0
    v = 0
    while v < vc {
        if g_ra_end[v] >= g_ra_start[v] {
            g_ra_order[live_cnt] = v
            live_cnt += 1
        }
        v += 1
    }
    var gap: i64 = live_cnt >> 1
    while gap > 0 {
        var gi: i64 = gap
        while gi < live_cnt {
            let cur_v = g_ra_order[gi]
            let cur_s = g_ra_start[cur_v]
            var gj = gi
            while gj >= gap {
                let prev_v = g_ra_order[gj - gap]
                if g_ra_start[prev_v] > cur_s {
                    g_ra_order[gj] = prev_v
                    gj -= gap
                } else {
                    break
                }
            }
            g_ra_order[gj] = cur_v
            gi += 1
        }
        gap = gap >> 1
    }

    var oi: i64 = 0
    while oi < live_cnt {
        v = g_ra_order[oi]
        let s = g_ra_start[v]
        let e = g_ra_end[v]
        let cross = g_ra_cross[v]

        if g_ra_is_xmm[v] != 0 {
            let vtid = g_ra_tid[v]
            let is_v256 = type_is_avx2(vtid)
            let is_v128 = type_is_simd(vtid) && !is_v256
            if is_v256 { g_fn_uses_avx2 = 1 }
            // Callee-saved FP legality: checks BOTH v256 and v128 save-width rules
            let can_fp_cs = (desc.fp_cs_cnt > 0) &&
                            (!is_v256 || desc.callee_fp_saves_v256 != 0) &&
                            (!is_v128 || desc.callee_fp_saves_v128 != 0)
            var chosen: i64 = -1

            // Coalescing hint for FP/SIMD
            let pv = g_ra_pref_v[v]
            if pv >= 0 && g_ra_is_xmm[pv] != 0 && g_ra_reg[pv] >= 0 && xmm_busy_until[g_ra_reg[pv]] <= s {
                let pr = g_ra_reg[pv]
                var ok_fp: bool = false
                if cross == 0 {
                    if g_ra_is_param_hv[v] != 0 {
                        if ra_pool_contains(&desc.fp_param_tmp[0], desc.fp_param_tmp_cnt, pr) { ok_fp = true }
                    } else {
                        if ra_pool_contains(&desc.fp_tmp[0], desc.fp_tmp_cnt, pr) { ok_fp = true }
                    }
                }
                if !ok_fp && can_fp_cs && ra_pool_contains(&desc.fp_cs[0], desc.fp_cs_cnt, pr) {
                    ok_fp = true
                    g_used_callee_xmm = g_used_callee_xmm | (1 << pr)
                }
                if ok_fp {
                    chosen = pr
                    g_stat_coalesced += 1
                }
            }

            if chosen < 0 && is_win {
                // Win64: prefer caller-saved XMM3..5 for non-call-crossing temps (zero save/restore),
                // then callee-saved XMM6..15 (when legal).
                if cross == 0 && g_ra_is_param_hv[v] == 0 {
                    var k: i64 = 0
                    while k < desc.fp_tmp_cnt {
                        let xr = desc.fp_tmp[k]
                        if xmm_busy_until[xr] <= s { chosen = xr; break }
                        k += 1
                    }
                }
                if chosen < 0 && can_fp_cs {
                    var k: i64 = 0
                    while k < desc.fp_cs_cnt {
                        let xr = desc.fp_cs[k]
                        if xmm_busy_until[xr] <= s {
                            chosen = xr
                            g_used_callee_xmm = g_used_callee_xmm | (1 << xr)
                            break
                        }
                        k += 1
                    }
                }
            } else if chosen < 0 {
                // SysV / AArch64: prefer caller-saved pool for non-call-crossing (zero save/restore),
                // then callee-saved pool (AArch64 d8..d15 for scalar floats only).
                if cross == 0 {
                    if g_ra_is_param_hv[v] != 0 {
                        var k: i64 = 0
                        while k < desc.fp_param_tmp_cnt {
                            let xr = desc.fp_param_tmp[k]
                            if xmm_busy_until[xr] <= s { chosen = xr; break }
                            k += 1
                        }
                    } else {
                        var k: i64 = 0
                        while k < desc.fp_tmp_cnt {
                            let xr = desc.fp_tmp[k]
                            if xmm_busy_until[xr] <= s { chosen = xr; break }
                            k += 1
                        }
                    }
                }
                if chosen < 0 && can_fp_cs {
                    var k: i64 = 0
                    while k < desc.fp_cs_cnt {
                        let xr = desc.fp_cs[k]
                        if xmm_busy_until[xr] <= s {
                            chosen = xr
                            g_used_callee_xmm = g_used_callee_xmm | (1 << xr)
                            break
                        }
                        k += 1
                    }
                }
            }

            // Loop-depth-weighted FP/SIMD register eviction
            if chosen < 0 && g_ra_is_param_hv[v] == 0 {
                var best_xr: i64 = -1
                var best_w: i64 = g_ra_weight[v]
                var best_end: i64 = e
                var my_span: i64 = (e - s) + 1
                if cross == 0 {
                    var k: i64 = 0
                    while k < desc.fp_tmp_cnt {
                        let xr = desc.fp_tmp[k]
                        let ov = xmm_owner[xr]
                        if ov >= 0 && g_ra_is_param_hv[ov] == 0 {
                            let ow = g_ra_weight[ov]
                            if ow < best_w || (ow == best_w && g_ra_end[ov] > best_end && (g_ra_use_cnt[ov] + g_ra_def_cnt[ov]) <= 3 && (g_ra_end[ov] - g_ra_start[ov]) > my_span * 4) {
                                best_w = ow; best_end = g_ra_end[ov]; best_xr = xr
                            }
                        }
                        k += 1
                    }
                }
                if can_fp_cs {
                    var k: i64 = 0
                    while k < desc.fp_cs_cnt {
                        let xr = desc.fp_cs[k]
                        let ov = xmm_owner[xr]
                        if ov >= 0 && g_ra_is_param_hv[ov] == 0 {
                            let ow = g_ra_weight[ov]
                            if ow < best_w || (ow == best_w && g_ra_end[ov] > best_end && (g_ra_use_cnt[ov] + g_ra_def_cnt[ov]) <= 3 && (g_ra_end[ov] - g_ra_start[ov]) > my_span * 4) {
                                best_w = ow; best_end = g_ra_end[ov]; best_xr = xr
                            }
                        }
                        k += 1
                    }
                }
                if best_xr >= 0 {
                    let ov = xmm_owner[best_xr]
                    g_ra_reg[ov] = -1
                    var ossz: i64 = 16
                    var osal: i64 = 16
                    if type_is_avx2(g_ra_tid[ov]) { ossz = 32; osal = 32 }
                    var reused_o: bool = false
                    var sk: i64 = 0
                    while sk < sp_cnt {
                        if sp_sz[sk] == ossz && sp_end[sk] <= g_ra_start[ov] {
                            g_ra_spill[ov] = sp_off[sk]
                            sp_end[sk] = g_ra_end[ov]
                            reused_o = true
                            break
                        }
                        sk += 1
                    }
                    if !reused_o {
                        if pos_fr {
                            let pos = align_up(local_bytes, osal)
                            g_ra_spill[ov] = pos
                            local_bytes = pos + ossz
                        } else {
                            local_bytes = align_up(local_bytes + ossz, osal)
                            g_ra_spill[ov] = -local_bytes
                        }
                        if sp_cnt < 64 {
                            sp_off[sp_cnt] = g_ra_spill[ov]; sp_sz[sp_cnt] = ossz; sp_end[sp_cnt] = g_ra_end[ov]; sp_cnt += 1
                        }
                    }
                    chosen = best_xr
                }
            }

            if chosen >= 0 {
                g_ra_reg[v] = chosen
                xmm_busy_until[chosen] = e
                xmm_owner[chosen] = v
            } else {
                var ssz: i64 = 16
                var sal: i64 = 16
                if is_v256 { ssz = 32; sal = 32 }
                var reused: bool = false
                var sk: i64 = 0
                while sk < sp_cnt {
                    if sp_sz[sk] == ssz && sp_end[sk] <= s {
                        g_ra_spill[v] = sp_off[sk]
                        sp_end[sk] = e
                        reused = true
                        break
                    }
                    sk += 1
                }
                if !reused {
                    if pos_fr {
                        let pos = align_up(local_bytes, sal)
                        g_ra_spill[v] = pos
                        local_bytes = pos + ssz
                    } else {
                        local_bytes = align_up(local_bytes + ssz, sal)
                        g_ra_spill[v] = -local_bytes
                    }
                    if sp_cnt < 64 {
                        sp_off[sp_cnt] = g_ra_spill[v]; sp_sz[sp_cnt] = ssz; sp_end[sp_cnt] = e; sp_cnt += 1
                    }
                }
                g_ra_reg[v] = -1
            }
        } else {
            // GPR allocation
            var chosen: i64 = -1
            let pv = g_ra_pref_v[v]
            if pv >= 0 && g_ra_is_xmm[pv] == 0 && g_ra_reg[pv] >= 0 && gpr_busy_until[g_ra_reg[pv]] <= s {
                let pr = g_ra_reg[pv]
                var ok_pref: bool = false
                if cross == 0 && g_ra_is_param_hv[v] == 0 {
                    if ra_pool_contains(&desc.gpr_tmp[0], desc.gpr_tmp_cnt, pr) { ok_pref = true }
                }
                if !ok_pref && ra_pool_contains(&desc.gpr_cs[0], desc.gpr_cs_cnt, pr) {
                    ok_pref = true
                    g_used_callee_gpr = g_used_callee_gpr | (1 << pr)
                }
                if ok_pref {
                    chosen = pr
                    g_stat_coalesced += 1
                }
            }
            if chosen < 0 && cross == 0 && g_ra_is_param_hv[v] != 0 && desc.param_tmp_cnt > 0 {
                var k: i64 = 0
                while k < desc.param_tmp_cnt {
                    let hr = desc.param_tmp[k]
                    if gpr_busy_until[hr] <= s { chosen = hr; break }
                    k += 1
                }
            }
            if chosen < 0 && cross == 0 && g_ra_is_param_hv[v] == 0 {
                var k: i64 = 0
                while k < desc.gpr_tmp_cnt {
                    let hr = desc.gpr_tmp[k]
                    if gpr_busy_until[hr] <= s { chosen = hr; break }
                    k += 1
                }
            }
            if chosen < 0 {
                var k: i64 = 0
                while k < desc.gpr_cs_cnt {
                    let hr = desc.gpr_cs[k]
                    if gpr_busy_until[hr] <= s {
                        chosen = hr
                        g_used_callee_gpr = g_used_callee_gpr | (1 << hr)
                        break
                    }
                    k += 1
                }
            }
            // Loop-depth-weighted + Poletto-Sarkar eviction
            if chosen < 0 && g_ra_is_param_hv[v] == 0 {
                var best_hr: i64 = -1
                var best_w: i64 = g_ra_weight[v]
                var best_end: i64 = e
                var my_span: i64 = (e - s) + 1
                var k: i64 = 0
                while k < desc.gpr_tmp_cnt {
                    let hr = desc.gpr_tmp[k]
                    let ov = gpr_owner[hr]
                    if ov >= 0 && g_ra_is_param_hv[ov] == 0 && cross == 0 {
                        let ow = g_ra_weight[ov]
                        if ow < best_w || (ow == best_w && g_ra_end[ov] > best_end && (g_ra_use_cnt[ov] + g_ra_def_cnt[ov]) <= 3 && (g_ra_end[ov] - g_ra_start[ov]) > my_span * 4) {
                            best_w = ow
                            best_end = g_ra_end[ov]
                            best_hr = hr
                        }
                    }
                    k += 1
                }
                k = 0
                while k < desc.gpr_cs_cnt {
                    let hr = desc.gpr_cs[k]
                    let ov = gpr_owner[hr]
                    if ov >= 0 && g_ra_is_param_hv[ov] == 0 {
                        let ow = g_ra_weight[ov]
                        if ow < best_w || (ow == best_w && g_ra_end[ov] > best_end && (g_ra_use_cnt[ov] + g_ra_def_cnt[ov]) <= 3 && (g_ra_end[ov] - g_ra_start[ov]) > my_span * 4) {
                            best_w = ow
                            best_end = g_ra_end[ov]
                            best_hr = hr
                        }
                    }
                    k += 1
                }
                if best_hr >= 0 {
                    let ov = gpr_owner[best_hr]
                    g_ra_reg[ov] = -1
                    var reused_o: bool = false
                    var sk: i64 = 0
                    while sk < sp_cnt {
                        if sp_sz[sk] == 8 && sp_end[sk] <= g_ra_start[ov] {
                            g_ra_spill[ov] = sp_off[sk]
                            sp_end[sk] = g_ra_end[ov]
                            reused_o = true
                            break
                        }
                        sk += 1
                    }
                    if !reused_o {
                        if pos_fr {
                            let pos = align_up(local_bytes, 8)
                            g_ra_spill[ov] = pos
                            local_bytes = pos + 8
                        } else {
                            local_bytes = align_up(local_bytes + 8, 8)
                            g_ra_spill[ov] = -local_bytes
                        }
                        if sp_cnt < 64 {
                            sp_off[sp_cnt] = g_ra_spill[ov]; sp_sz[sp_cnt] = 8; sp_end[sp_cnt] = g_ra_end[ov]; sp_cnt += 1
                        }
                    }
                    chosen = best_hr
                }
            }
            if chosen >= 0 {
                g_ra_reg[v] = chosen
                gpr_busy_until[chosen] = e
                gpr_owner[chosen] = v
            } else {
                g_ra_reg[v] = -1
                var reused: bool = false
                var sk: i64 = 0
                while sk < sp_cnt {
                    if sp_sz[sk] == 8 && sp_end[sk] <= s {
                        g_ra_spill[v] = sp_off[sk]
                        sp_end[sk] = e
                        reused = true
                        break
                    }
                    sk += 1
                }
                if !reused {
                    if pos_fr {
                        let pos = align_up(local_bytes, 8)
                        g_ra_spill[v] = pos
                        local_bytes = pos + 8
                    } else {
                        local_bytes = align_up(local_bytes + 8, 8)
                        g_ra_spill[v] = -local_bytes
                    }
                    if sp_cnt < 64 {
                        sp_off[sp_cnt] = g_ra_spill[v]; sp_sz[sp_cnt] = 8; sp_end[sp_cnt] = e; sp_cnt += 1
                    }
                }
            }
        }
        oi += 1
    }

    // Record exact RA stats (post-eviction) for non-runtime user functions
    if g_funcs[fi].is_runtime_fn == 0 {
        oi = 0
        while oi < live_cnt {
            let lv = g_ra_order[oi]
            if g_ra_is_xmm[lv] != 0 {
                if g_ra_reg[lv] >= 0 { g_stat_xmm_assigned += 1 } else { g_stat_xmm_spills += 1 }
            } else {
                if g_ra_reg[lv] >= 0 { g_stat_gpr_assigned += 1 } else { g_stat_gpr_spills += 1 }
            }
            oi += 1
        }
    }

    // Finalize target-specific frame layout
    if pos_fr {
        // AArch64 bottom-anchored positive-offset frame:
        //   [sp + 0 .. out_args_sz)                       : outgoing stack args + call staging
        //   [sp + out_args_sz .. +16)  <-- x29 points here: saved (x29, x30)
        //   [x29 + 16 .. +saved_area)                     : saved x19..x28 & d8..d15
        //   [x29 + 16 + saved_area .. +local_bytes)       : locals + sret + spills (positive scaled ldr/str)
        var saved_gpr_cnt: i64 = 0
        var k: i64 = 0
        while k < desc.gpr_cs_cnt {
            if (g_used_callee_gpr & (1 << desc.gpr_cs[k])) != 0 { saved_gpr_cnt += 1 }
            k += 1
        }
        var saved_fp_cnt: i64 = 0
        k = 0
        while k < desc.fp_cs_cnt {
            if (g_used_callee_xmm & (1 << desc.fp_cs[k])) != 0 { saved_fp_cnt += 1 }
            k += 1
        }
        let saved_gpr_bytes = align_up(saved_gpr_cnt * 8, 16)
        let saved_fp_bytes  = align_up(saved_fp_cnt * 8, 16)
        let saved_area      = saved_gpr_bytes + saved_fp_bytes
        let base_off        = 16 + saved_area

        if g_sret_slot_off >= 0 {
            g_sret_slot_off += base_off
        } else {
            g_sret_slot_off = 0
        }
        si = 0
        while si < scnt {
            if g_all_slots[sstart + si].home_vreg < 0 {
                g_all_slots[sstart + si].stack_off += base_off
            }
            si += 1
        }
        v = 0
        while v < vc {
            if g_ra_reg[v] < 0 && g_ra_spill[v] >= 0 {
                g_ra_spill[v] += base_off
            }
            v += 1
        }

        var out_args_sz: i64 = 0
        if g_has_calls != 0 {
            var out_area = align_up(max_out_bytes + 64, 16)
            if out_area < 64 { out_area = 64 }
            var stage_bytes = align_up((max_arg_cnt + 2) * 16, 16)
            if stage_bytes < 64 { stage_bytes = 64 }
            g_call_stage_off = out_area
            out_args_sz = out_area + stage_bytes
        } else {
            g_call_stage_off = 0
        }
        g_arm_fp_off     = out_args_sz
        g_arm_saved_area = saved_area
        g_arm_frame_sz   = align_up(out_args_sz + base_off + local_bytes, 16)
        g_frame_stack_bytes = g_arm_frame_sz
    } else {
        // x86-64 negative-rbp frame layout (exact regression-neutral match)
        var saved_gpr_cnt: i64 = 0
        r = 0
        while r < 16 {
            if (g_used_callee_gpr & (1 << r)) != 0 { saved_gpr_cnt += 1 }
            r += 1
        }
        var saved_xmm_cnt: i64 = 0
        r = 6
        while r <= 15 {
            if (g_used_callee_xmm & (1 << r)) != 0 { saved_xmm_cnt += 1 }
            r += 1
        }
        let saved_area = align_up(saved_gpr_cnt * 8 + saved_xmm_cnt * 16, 16)

        if g_sret_slot_off < 0 {
            g_sret_slot_off -= saved_area
        }
        si = 0
        while si < scnt {
            if g_all_slots[sstart + si].home_vreg < 0 {
                g_all_slots[sstart + si].stack_off -= saved_area
            }
            si += 1
        }
        v = 0
        while v < vc {
            if g_ra_reg[v] < 0 && g_ra_spill[v] < 0 {
                g_ra_spill[v] -= saved_area
            }
            v += 1
        }

        var sub_bytes = align_up((saved_area - saved_gpr_cnt * 8) + local_bytes, 16)
        if g_has_calls != 0 {
            var out_area: i64 = 0
            if has_stack_out_call {
                out_area = align_up(32 + max_out_bytes + 64, 16)
                if out_area < 160 { out_area = 160 }
            } else if is_win {
                out_area = 32
            }
            var stage_bytes: i64 = 0
            if has_stack_out_call || max_arg_cnt >= 2 {
                stage_bytes = align_up((max_arg_cnt + 2) * 16, 16)
                if stage_bytes < 32 { stage_bytes = 32 }
            }
            sub_bytes += out_area + stage_bytes
            g_call_stage_off = out_area
        } else {
            g_call_stage_off = 0
        }
        if (sub_bytes > 0 || g_has_calls != 0) && ((saved_gpr_cnt * 8 + sub_bytes) & 15) != 0 {
            sub_bytes += 8
        }
        g_frame_stack_bytes = sub_bytes
    }
}
