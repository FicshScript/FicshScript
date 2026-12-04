// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// FicshScript Compiler (ficshc) - IR Optimization Pipeline
// Passes (controlled by g_opt_level):
//   1. opt_mem2reg_fn   : Promote non-addr-taken scalar locals to virtual regs
//   2. opt_const_fold_fn: Constant folding, algebraic identities, strength red
//   3. opt_copy_dce_fn  : Sound copy propagation + Dead Code Elimination
//   4. opt_inline_fn    : Inline @inline(always) & small straight-line leaf fns

var g_opt_def_cnt: *i64 = 0
var g_opt_use_cnt: *i64 = 0
var g_opt_def_idx: *i64 = 0
var g_opt_is_const: *i64 = 0
var g_opt_cval: *i64 = 0
var g_opt_copy_of: *i64 = 0
var g_cse_ver: *i64 = 0
var g_mc_static: *i64 = 0
var g_mc_entry_nn: *i64 = 0
var g_mc_cur_nn: *i64 = 0
var g_mc_base: *i64 = 0
var g_mc_off: *i64 = 0
var g_lp_def: *i64 = 0
var g_opt_vreg_cap: i64 = 0
var g_lp_hoist: *i64 = 0
var g_lp_hoist_cap: i64 = 0
var g_lp_done: *i64 = 0
var g_opt_lbl_cap: i64 = 0

fn ir_opt_init() {
    g_opt_vreg_cap = 8192
    g_lp_hoist_cap = 4096
    g_opt_lbl_cap  = 4096
    g_opt_def_cnt  = mmap_alloc_buf(g_opt_vreg_cap, sizeof(i64)) as *i64
    g_opt_use_cnt  = mmap_alloc_buf(g_opt_vreg_cap, sizeof(i64)) as *i64
    g_opt_def_idx  = mmap_alloc_buf(g_opt_vreg_cap, sizeof(i64)) as *i64
    g_opt_is_const = mmap_alloc_buf(g_opt_vreg_cap, sizeof(i64)) as *i64
    g_opt_cval     = mmap_alloc_buf(g_opt_vreg_cap, sizeof(i64)) as *i64
    g_opt_copy_of  = mmap_alloc_buf(g_opt_vreg_cap, sizeof(i64)) as *i64
    g_cse_ver      = mmap_alloc_buf(g_opt_vreg_cap, sizeof(i64)) as *i64
    g_mc_static    = mmap_alloc_buf(g_opt_vreg_cap, sizeof(i64)) as *i64
    g_mc_entry_nn  = mmap_alloc_buf(g_opt_vreg_cap, sizeof(i64)) as *i64
    g_mc_cur_nn    = mmap_alloc_buf(g_opt_vreg_cap, sizeof(i64)) as *i64
    g_mc_base      = mmap_alloc_buf(g_opt_vreg_cap, sizeof(i64)) as *i64
    g_mc_off       = mmap_alloc_buf(g_opt_vreg_cap, sizeof(i64)) as *i64
    g_lp_def       = mmap_alloc_buf(g_opt_vreg_cap, sizeof(i64)) as *i64
    g_lp_hoist     = mmap_alloc_buf(g_lp_hoist_cap, sizeof(i64)) as *i64
    g_lp_done      = mmap_alloc_buf(g_opt_lbl_cap, sizeof(i64)) as *i64
}

fn opt_ensure_vreg_cap(need: i64) {
    if need <= g_opt_vreg_cap { return }
    let old = g_opt_vreg_cap
    var nc = old
    g_opt_def_cnt  = mmap_grow_buf(g_opt_def_cnt as *u8, old, sizeof(i64), need, &nc) as *i64
    g_opt_use_cnt  = mmap_grow_buf(g_opt_use_cnt as *u8, old, sizeof(i64), need, &nc) as *i64
    g_opt_def_idx  = mmap_grow_buf(g_opt_def_idx as *u8, old, sizeof(i64), need, &nc) as *i64
    g_opt_is_const = mmap_grow_buf(g_opt_is_const as *u8, old, sizeof(i64), need, &nc) as *i64
    g_opt_cval     = mmap_grow_buf(g_opt_cval as *u8, old, sizeof(i64), need, &nc) as *i64
    g_opt_copy_of  = mmap_grow_buf(g_opt_copy_of as *u8, old, sizeof(i64), need, &nc) as *i64
    g_cse_ver      = mmap_grow_buf(g_cse_ver as *u8, old, sizeof(i64), need, &nc) as *i64
    g_mc_static    = mmap_grow_buf(g_mc_static as *u8, old, sizeof(i64), need, &nc) as *i64
    g_mc_entry_nn  = mmap_grow_buf(g_mc_entry_nn as *u8, old, sizeof(i64), need, &nc) as *i64
    g_mc_cur_nn    = mmap_grow_buf(g_mc_cur_nn as *u8, old, sizeof(i64), need, &nc) as *i64
    g_mc_base      = mmap_grow_buf(g_mc_base as *u8, old, sizeof(i64), need, &nc) as *i64
    g_mc_off       = mmap_grow_buf(g_mc_off as *u8, old, sizeof(i64), need, &nc) as *i64
    g_lp_def       = mmap_grow_buf(g_lp_def as *u8, old, sizeof(i64), need, &g_opt_vreg_cap) as *i64
}

fn opt_ensure_hoist_cap(need: i64) {
    if need <= g_lp_hoist_cap { return }
    g_lp_hoist = mmap_grow_buf(g_lp_hoist as *u8, g_lp_hoist_cap, sizeof(i64), need, &g_lp_hoist_cap) as *i64
}

fn opt_ensure_lbl_cap(need: i64) {
    if need <= g_opt_lbl_cap { return }
    g_lp_done = mmap_grow_buf(g_lp_done as *u8, g_opt_lbl_cap, sizeof(i64), need, &g_opt_lbl_cap) as *i64
}

fn inst_has_vreg_dst(op: i64) -> bool {
    return op != IROp.Nop && op != IROp.Label && op != IROp.SlotStore &&
           op != IROp.Store && op != IROp.StoreIdx &&
           op != IROp.Memcpy && op != IROp.Memzero &&
           op != IROp.Jmp && op != IROp.BrZ && op != IROp.BrNZ &&
           op != IROp.Arg && op != IROp.Ret &&
           op != IROp.BoundsTrap && op != IROp.NullTrap && op != IROp.MemCheck && op != IROp.ProvCheck &&
           op != IROp.AtomicStore && op != IROp.AtomicFence &&
           !(op >= IROp.MemCheckRange && op <= IROp.RaceCheck)
}

fn inst_dst_is_xmm(inst: *IRInst) -> bool {
    let op = inst.op
    if op == IROp.FEq || op == IROp.FNe || op == IROp.FLt ||
       op == IROp.FLe || op == IROp.FGt || op == IROp.FGe {
        return false
    }
    if op == IROp.VExtract || op == IROp.VHAdd {
        return inst.tid == TID_F32X4 || inst.tid == TID_F64X2 || inst.tid == TID_F32X8
    }
    return type_is_xmm(inst.tid)
}

fn inst_uses_aux_vreg(inst: *IRInst) -> bool {
    return inst.op == IROp.VFma || inst.op == IROp.Select || inst.op == IROp.AtomicCas ||
           (inst.op == IROp.Asm && inst.imm == AsmOp.CpuidEx)
}

fn inst_is_pure(op: i64) -> bool {
    if op == IROp.ConstI || op == IROp.ConstF || op == IROp.Mov ||
       op == IROp.LeaLocal || op == IROp.LeaGlobal || op == IROp.LeaRodata ||
       op == IROp.LeaFn || op == IROp.Cast || op == IROp.Select {
        return true
    }
    if (op >= IROp.Add && op <= IROp.UGe) &&
       op != IROp.SDiv && op != IROp.UDiv && op != IROp.SRem && op != IROp.URem {
        return true
    }
    if op >= IROp.FAdd && op <= IROp.VFma {
        return true
    }
    return false
}

// Check if positive n is exact power of 2; returns shift k (1..62) or -1
fn exact_pow2_shift(n: i64) -> i64 {
    if n <= 1 { return -1 }
    if (n & (n - 1)) != 0 { return -1 }
    var k: i64 = 0
    var x = n
    while x > 1 {
        x = x >> 1
        k += 1
    }
    return k
}

// --- Pass 1: Mem2Reg (promote non-addr-taken scalar local slots to vregs) ---
fn opt_mem2reg_fn(fi: i64) {
    let sstart = g_funcs[fi].slot_start
    let scnt   = g_funcs[fi].slot_count
    var vc     = g_funcs[fi].vreg_count

    var si: i64 = 0
    while si < scnt {
        let gidx = sstart + si
        let stid = g_all_slots[gidx].type_id
        if g_all_slots[gidx].addr_taken == 0 && !type_is_aggregate(stid) {
            g_all_slots[gidx].home_vreg = vc
            vc += 1
            g_stat_mem2reg += 1
        } else {
            g_all_slots[gidx].home_vreg = -1
        }
        si += 1
    }
    g_funcs[fi].vreg_count = vc
    opt_ensure_vreg_cap(vc)

    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    var i: i64 = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        if inst.op == IROp.SlotLoad {
            let hv = g_all_slots[sstart + inst.imm].home_vreg
            if hv >= 0 {
                inst.op = IROp.Mov
                inst.a = hv
                inst.b = -1
                inst.imm = 0
            }
        } else if inst.op == IROp.SlotStore {
            let hv = g_all_slots[sstart + inst.imm].home_vreg
            if hv >= 0 {
                inst.op = IROp.Mov
                inst.dst = hv
                inst.b = -1
                inst.imm = 0
            }
        }
        i += 1
    }
}

fn count_defs_and_uses(fi: i64) {
    let vc = g_funcs[fi].vreg_count
    opt_ensure_vreg_cap(vc)
    var v: i64 = 0
    while v < vc {
        g_opt_def_cnt[v] = 0
        g_opt_use_cnt[v] = 0
        g_opt_def_idx[v] = -1
        g_opt_is_const[v] = 0
        g_opt_cval[v] = 0
        g_opt_copy_of[v] = -1
        v += 1
    }
    // Parameter home_vregs are defined at function entry
    let sstart = g_funcs[fi].slot_start
    let scnt   = g_funcs[fi].slot_count
    var si: i64 = 0
    while si < scnt {
        let hv = g_all_slots[sstart + si].home_vreg
        if hv >= 0 && g_all_slots[sstart + si].is_param != 0 {
            g_opt_def_cnt[hv] += 1
        }
        si += 1
    }

    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    var i: i64 = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        if inst.op == IROp.Nop { i += 1; continue }
        if inst_has_vreg_dst(inst.op) && inst.dst >= 0 {
            g_opt_def_cnt[inst.dst] += 1
            g_opt_def_idx[inst.dst] = i
            if inst.op == IROp.ConstI {
                g_opt_is_const[inst.dst] = 1
                g_opt_cval[inst.dst] = inst.imm
            } else if inst.op == IROp.Mov && inst.a >= 0 {
                g_opt_copy_of[inst.dst] = inst.a
            }
        }
        if inst.a >= 0 { g_opt_use_cnt[inst.a] += 1 }
        if inst.b >= 0 { g_opt_use_cnt[inst.b] += 1 }
        if inst.sret >= 0 { g_opt_use_cnt[inst.sret] += 1 }
        if inst_uses_aux_vreg(inst) && inst.aux >= 0 { g_opt_use_cnt[inst.aux] += 1 }
        i += 1
    }
}

// --- Pass 2: Constant Folding, Algebraic Simplification & Strength Reduction ---
fn trunc_const_for_tid(val: i64, tid: i64) -> i64 {
    let dk = g_types[tid].kind
    if dk == TypeKind.U8  { return val & 0xFF }
    if dk == TypeKind.I8  { return (val << 56) >> 56 }
    if dk == TypeKind.U16 { return val & 0xFFFF }
    if dk == TypeKind.I16 { return (val << 48) >> 48 }
    if dk == TypeKind.U32 { return val & 0xFFFFFFFF }
    if dk == TypeKind.I32 { return (val << 32) >> 32 }
    return val
}

fn opt_const_fold_fn(fi: i64) -> i64 {
    count_defs_and_uses(fi)
    var changed: i64 = 0
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count

    var i: i64 = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        let op = inst.op
        if op == IROp.Nop { i += 1; continue }

        let a_const = (inst.a >= 0 && g_opt_def_cnt[inst.a] == 1 && g_opt_is_const[inst.a] != 0)
        var b_const = (inst.b >= 0 && g_opt_def_cnt[inst.b] == 1 && g_opt_is_const[inst.b] != 0)
        var av: i64 = 0
        var bv: i64 = 0
        if a_const { av = g_opt_cval[inst.a] }
        if b_const { bv = g_opt_cval[inst.b] }

        // Constant branch folding
        if op == IROp.BrZ && a_const {
            if av == 0 { inst.op = IROp.Jmp; inst.a = -1 }
            else       { inst.op = IROp.Nop; inst.a = -1 }
            changed += 1
            i += 1
            continue
        }
        if op == IROp.BrNZ && a_const {
            if av != 0 { inst.op = IROp.Jmp; inst.a = -1 }
            else       { inst.op = IROp.Nop; inst.a = -1 }
            changed += 1
            i += 1
            continue
        }

        // Cast constant folding and zero-cost integer widening elimination
        if op == IROp.Cast && inst.a >= 0 {
            let src_tid = inst.imm
            let dst_tid = inst.tid
            if !type_is_float(src_tid) && !type_is_float(dst_tid) &&
               !type_is_xmm(src_tid) && !type_is_xmm(dst_tid) {
                let sk = g_types[src_tid].kind
                let dk = g_types[dst_tid].kind
                if a_const {
                    var res: i64 = av
                    if dk == TypeKind.U8        { res = av & 0xFF }
                    else if dk == TypeKind.I8   { res = ((av & 0xFF) << 56) >> 56 }
                    else if dk == TypeKind.U16  { res = av & 0xFFFF }
                    else if dk == TypeKind.I16  { res = ((av & 0xFFFF) << 48) >> 48 }
                    else if dk == TypeKind.U32  { res = ((av as u64) & (0xFFFFFFFF as u64)) as i64 }
                    else if dk == TypeKind.I32  { res = (av << 32) >> 32 }
                    else if dk == TypeKind.Bool { if av != 0 { res = 1 } else { res = 0 } }
                    inst.op = IROp.ConstI
                    inst.a = -1
                    inst.b = -1
                    inst.imm = res
                    changed += 1
                    i += 1
                    continue
                }
                // Check if Cast is a provable no-op (same type, 64<->64 int/ptr, or unsigned load -> wider)
                var is_noop: bool = false
                if src_tid == dst_tid { is_noop = true }
                if (sk == TypeKind.I64 || sk == TypeKind.U64 || sk == TypeKind.Ptr) &&
                   (dk == TypeKind.I64 || dk == TypeKind.U64 || dk == TypeKind.Ptr) {
                    is_noop = true
                }
                if !is_noop && (sk == TypeKind.U8 || sk == TypeKind.Bool) &&
                   (dk == TypeKind.U16 || dk == TypeKind.I16 || dk == TypeKind.U32 || dk == TypeKind.I32 || dk == TypeKind.U64 || dk == TypeKind.I64) {
                    if g_opt_def_cnt[inst.a] == 1 {
                        let dop = g_ir[start + g_opt_def_idx[inst.a]].op
                        if dop == IROp.Load || dop == IROp.LoadIdx || dop == IROp.Cast || dop == IROp.And {
                            is_noop = true
                        }
                    }
                }
                if !is_noop && sk == TypeKind.U16 &&
                   (dk == TypeKind.U32 || dk == TypeKind.I32 || dk == TypeKind.U64 || dk == TypeKind.I64) {
                    if g_opt_def_cnt[inst.a] == 1 {
                        let dop = g_ir[start + g_opt_def_idx[inst.a]].op
                        if dop == IROp.Load || dop == IROp.LoadIdx || dop == IROp.Cast || dop == IROp.And {
                            is_noop = true
                        }
                    }
                }
                if !is_noop && sk == TypeKind.U32 && (dk == TypeKind.U64 || dk == TypeKind.I64) {
                    if g_opt_def_cnt[inst.a] == 1 {
                        let di = &g_ir[start + g_opt_def_idx[inst.a]]
                        if di.op == IROp.Load || di.op == IROp.LoadIdx || di.op == IROp.Cast || di.op == IROp.Shr {
                            is_noop = true
                        } else if di.op == IROp.And && di.b >= 0 && g_opt_is_const[di.b] != 0 &&
                                  g_opt_cval[di.b] >= 0 && g_opt_cval[di.b] <= 0x7FFFFFFF {
                            is_noop = true
                        }
                    }
                }
                if !is_noop && dk == TypeKind.Bool && g_opt_def_cnt[inst.a] == 1 {
                    let dop = g_ir[start + g_opt_def_idx[inst.a]].op
                    if (dop >= IROp.Eq && dop <= IROp.UGe) || (dop >= IROp.FEq && dop <= IROp.FGe) || dop == IROp.LNot {
                        is_noop = true
                    }
                }
                if is_noop {
                    inst.op = IROp.Mov
                    inst.imm = 0
                    changed += 1
                    i += 1
                    continue
                }
            }
        }

        // Unary constant folding
        if a_const && (op == IROp.Neg || op == IROp.BitNot || op == IROp.LNot) {
            var res: i64 = 0
            if op == IROp.Neg    { res = trunc_const_for_tid(-av, inst.tid) }
            else if op == IROp.BitNot { res = trunc_const_for_tid(~av, inst.tid) }
            else { if av == 0 { res = 1 } else { res = 0 } }
            inst.op = IROp.ConstI
            inst.a = -1
            inst.b = -1
            inst.imm = res
            changed += 1
            i += 1
            continue
        }

        // Binary constant folding
        if a_const && b_const && op >= IROp.Add && op <= IROp.UGe {
            var ok: bool = true
            var res: i64 = 0
            if op == IROp.Add       { res = trunc_const_for_tid(av + bv, inst.tid) }
            else if op == IROp.Sub  { res = trunc_const_for_tid(av - bv, inst.tid) }
            else if op == IROp.Mul  { res = trunc_const_for_tid(av * bv, inst.tid) }
            else if op == IROp.SDiv && bv != 0 { res = trunc_const_for_tid(av / bv, inst.tid) }
            else if op == IROp.SRem && bv != 0 { res = trunc_const_for_tid(av % bv, inst.tid) }
            else if op == IROp.And  { res = av & bv }
            else if op == IROp.Or   { res = av | bv }
            else if op == IROp.Xor  { res = av ^ bv }
            else if op == IROp.Shl  { res = trunc_const_for_tid(av << bv, inst.tid) }
            else if op == IROp.Sar  { res = av >> bv }
            else if op == IROp.Eq   { res = (av == bv) as i64 }
            else if op == IROp.Ne   { res = (av != bv) as i64 }
            else if op == IROp.SLt  { res = (av < bv) as i64 }
            else if op == IROp.SLe  { res = (av <= bv) as i64 }
            else if op == IROp.SGt  { res = (av > bv) as i64 }
            else if op == IROp.SGe  { res = (av >= bv) as i64 }
            else { ok = false }

            if ok {
                inst.op = IROp.ConstI
                inst.a = -1
                inst.b = -1
                inst.imm = res
                changed += 1
                i += 1
                continue
            }
        }

        // Canonicalize commutative ops with LHS constant -> RHS constant (enables immediate folding)
        if a_const && !b_const && (op == IROp.Add || op == IROp.Mul || op == IROp.And ||
                                   op == IROp.Or || op == IROp.Xor || op == IROp.Eq || op == IROp.Ne) {
            let tmp_v = inst.a
            inst.a = inst.b
            inst.b = tmp_v
            bv = av
            b_const = true
            changed += 1
        }

        // Self-operand identities: x - x -> 0, x ^ x -> 0, x & x -> x, x | x -> x
        if inst.a >= 0 && inst.a == inst.b {
            if op == IROp.Sub || op == IROp.Xor {
                inst.op = IROp.ConstI
                inst.a = -1
                inst.b = -1
                inst.imm = 0
                changed += 1
                i += 1
                continue
            }
            if op == IROp.And || op == IROp.Or {
                inst.op = IROp.Mov
                inst.b = -1
                changed += 1
                i += 1
                continue
            }
        }
        // `0 - x -> Neg(x)`
        if a_const && !b_const && op == IROp.Sub && av == 0 {
            inst.op = IROp.Neg
            inst.a = inst.b
            inst.b = -1
            changed += 1
            i += 1
            continue
        }

        // Algebraic simplifications & strength reduction (RHS constant)
        if b_const {
            if (op == IROp.Add || op == IROp.Sub || op == IROp.Or || op == IROp.Xor ||
                op == IROp.Shl || op == IROp.Sar || op == IROp.Shr) && bv == 0 {
                inst.op = IROp.Mov
                inst.b = -1
                changed += 1
            } else if (op == IROp.Mul || op == IROp.SDiv || op == IROp.UDiv) && bv == 1 {
                inst.op = IROp.Mov
                inst.b = -1
                changed += 1
            } else if op == IROp.And && bv == -1 {
                inst.op = IROp.Mov
                inst.b = -1
                changed += 1
            } else if op == IROp.Mul && bv == -1 {
                inst.op = IROp.Neg
                inst.b = -1
                changed += 1
            } else if ((op == IROp.Mul || op == IROp.And) && bv == 0) ||
                      ((op == IROp.SRem || op == IROp.URem) && bv == 1) {
                inst.op = IROp.ConstI
                inst.a = -1
                inst.b = -1
                inst.imm = 0
                changed += 1
            } else if op == IROp.Mul {
                let sh = exact_pow2_shift(bv)
                if sh > 0 && g_opt_def_cnt[inst.b] == 1 && g_opt_use_cnt[inst.b] == 1 {
                    let bi = g_opt_def_idx[inst.b]
                    if bi >= 0 && g_ir[start + bi].op == IROp.ConstI {
                        g_ir[start + bi].imm = sh
                        inst.op = IROp.Shl
                        changed += 1
                    }
                }
            } else if op == IROp.UDiv {
                let sh = exact_pow2_shift(bv)
                if sh > 0 && g_opt_def_cnt[inst.b] == 1 && g_opt_use_cnt[inst.b] == 1 {
                    let bi = g_opt_def_idx[inst.b]
                    if bi >= 0 && g_ir[start + bi].op == IROp.ConstI {
                        g_ir[start + bi].imm = sh
                        inst.op = IROp.Shr
                        changed += 1
                    }
                }
            } else if op == IROp.URem {
                let sh = exact_pow2_shift(bv)
                if sh > 0 && g_opt_def_cnt[inst.b] == 1 && g_opt_use_cnt[inst.b] == 1 {
                    let bi = g_opt_def_idx[inst.b]
                    if bi >= 0 && g_ir[start + bi].op == IROp.ConstI {
                        g_ir[start + bi].imm = bv - 1
                        inst.op = IROp.And
                        changed += 1
                    }
                }
            }
        }
        i += 1
    }
    return changed
}

// --- Pass 3: Sound Copy Propagation + Dead Code Elimination ---
fn opt_copy_dce_fn(fi: i64) -> i64 {
    count_defs_and_uses(fi)
    var changed: i64 = 0
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count

    // 1. Copy propagation (only when BOTH dst and src are single-def SSA vregs)
    var i: i64 = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        if inst.op == IROp.Nop { i += 1; continue }
        if inst.a >= 0 && g_opt_def_cnt[inst.a] == 1 && g_opt_copy_of[inst.a] >= 0 {
            let s = g_opt_copy_of[inst.a]
            if g_opt_def_cnt[s] == 1 && s != inst.a {
                inst.a = s
                changed += 1
            }
        }
        if inst.b >= 0 && g_opt_def_cnt[inst.b] == 1 && g_opt_copy_of[inst.b] >= 0 {
            let s = g_opt_copy_of[inst.b]
            if g_opt_def_cnt[s] == 1 && s != inst.b {
                inst.b = s
                changed += 1
            }
        }
        if inst.sret >= 0 && g_opt_def_cnt[inst.sret] == 1 && g_opt_copy_of[inst.sret] >= 0 {
            let s = g_opt_copy_of[inst.sret]
            if g_opt_def_cnt[s] == 1 && s != inst.sret {
                inst.sret = s
                changed += 1
            }
        }
        if inst_uses_aux_vreg(inst) && inst.aux >= 0 && g_opt_def_cnt[inst.aux] == 1 && g_opt_copy_of[inst.aux] >= 0 {
            let s = g_opt_copy_of[inst.aux]
            if g_opt_def_cnt[s] == 1 && s != inst.aux {
                inst.aux = s
                changed += 1
            }
        }
        // Eliminate self-move `Mov v, v`
        if inst.op == IROp.Mov && inst.dst == inst.a {
            inst.op = IROp.Nop
            inst.dst = -1
            inst.a = -1
            changed += 1
        }
        i += 1
    }

    // 1b. Adjacent-use Mov folding for multi-def (loop) variables:
    //     `t = Mov(x); op(..., t)` (no intervening inst, t single-def single-use, op != Arg) -> `op(..., x)`!
    count_defs_and_uses(fi)
    i = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        if inst.op == IROp.Mov && inst.dst >= 0 && inst.a >= 0 && inst.dst != inst.a &&
           g_opt_def_cnt[inst.dst] == 1 && g_opt_use_cnt[inst.dst] == 1 {
            var j = i + 1
            while j < cnt && g_ir[start + j].op == IROp.Nop { j += 1 }
            if j < cnt {
                let nxt = &g_ir[start + j]
                if nxt.op != IROp.Label && nxt.op != IROp.Arg {
                    let t = inst.dst
                    let s = inst.a
                    var replaced: bool = false
                    if nxt.a == t { nxt.a = s; replaced = true }
                    else if nxt.b == t { nxt.b = s; replaced = true }
                    else if nxt.sret == t { nxt.sret = s; replaced = true }
                    else if inst_uses_aux_vreg(nxt) && nxt.aux == t { nxt.aux = s; replaced = true }
                    if replaced {
                        inst.op = IROp.Nop
                        inst.dst = -1
                        inst.a = -1
                        changed += 1
                    }
                }
            }
        }
        i += 1
    }

    // 1c. Intra-block multi-def copy propagation: `t = Mov(x)` propagates `t -> x`
    //     within the same basic block until `x` or `t` is redefined or a Label is hit
    var bb_dst: [64]i64
    var bb_src: [64]i64
    var bb_cnt: i64 = 0
    i = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        let op = inst.op
        if op == IROp.Nop { i += 1; continue }
        if op == IROp.Label {
            bb_cnt = 0
            i += 1
            continue
        }
        // Rewrite uses before invalidating defs
        if bb_cnt > 0 {
            var k: i64 = 0
            while k < bb_cnt {
                let cd = bb_dst[k]
                let cs = bb_src[k]
                if inst.a == cd { inst.a = cs; changed += 1 }
                if inst.b == cd { inst.b = cs; changed += 1 }
                if inst.sret == cd { inst.sret = cs; changed += 1 }
                if inst_uses_aux_vreg(inst) && inst.aux == cd { inst.aux = cs; changed += 1 }
                k += 1
            }
        }
        // Invalidate any active mapping involving inst.dst
        if inst_has_vreg_dst(op) && inst.dst >= 0 {
            let dv = inst.dst
            var k: i64 = 0
            while k < bb_cnt {
                if bb_dst[k] == dv || bb_src[k] == dv {
                    bb_cnt -= 1
                    bb_dst[k] = bb_dst[bb_cnt]
                    bb_src[k] = bb_src[bb_cnt]
                } else {
                    k += 1
                }
            }
            if op == IROp.Mov && inst.a >= 0 && inst.dst != inst.a && bb_cnt < 64 {
                bb_dst[bb_cnt] = inst.dst
                bb_src[bb_cnt] = inst.a
                bb_cnt += 1
            }
        }
        i += 1
    }

    // 2. Copy-Sink (separate pass with fresh def/use counts so copy_of is NEVER stale):
    //    `t = op(...); x = Mov(t)` (when t is single-def, single-use) -> `x = op(...)`!
    count_defs_and_uses(fi)
    i = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        if inst.op != IROp.Nop && inst.op != IROp.Mov &&
           inst.op != IROp.Call && inst.op != IROp.CallExtern &&
           inst.op != IROp.CallInd && inst.op != IROp.Syscall &&
           inst_has_vreg_dst(inst.op) && inst.dst >= 0 &&
           g_opt_def_cnt[inst.dst] == 1 && g_opt_use_cnt[inst.dst] == 1 {
            var j = i + 1
            while j < cnt && g_ir[start + j].op == IROp.Nop { j += 1 }
            if j < cnt && g_ir[start + j].op == IROp.Mov && g_ir[start + j].a == inst.dst &&
               g_ir[start + j].dst >= 0 && g_ir[start + j].dst != inst.dst {
                if inst_dst_is_xmm(inst) == type_is_xmm(g_ir[start + j].tid) {
                    inst.dst = g_ir[start + j].dst
                    g_ir[start + j].op = IROp.Nop
                    g_ir[start + j].dst = -1
                    g_ir[start + j].a = -1
                    changed += 1
                }
            }
        }
        i += 1
    }

    // 3. Dead Code Elimination
    count_defs_and_uses(fi)
    i = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        if inst.op != IROp.Nop && inst_is_pure(inst.op) && inst.dst >= 0 {
            if g_opt_use_cnt[inst.dst] == 0 {
                inst.op = IROp.Nop
                inst.dst = -1
                inst.a = -1
                inst.b = -1
                changed += 1
                g_stat_dce += 1
            }
        }
        i += 1
    }
    return changed
}

// --- Pass 3b: Local Basic-Block CSE (Common Subexpression Elimination) ---
fn cse_is_candidate(op: i64) -> bool {
    if op == IROp.LeaLocal || op == IROp.LeaGlobal || op == IROp.LeaRodata {
        return true
    }
    if op == IROp.Add || op == IROp.Sub || op == IROp.Mul || op == IROp.And ||
       op == IROp.Or || op == IROp.Xor || op == IROp.Shl || op == IROp.Sar || op == IROp.Shr ||
       op == IROp.UMulHi || op == IROp.SMulHi {
        return true
    }
    if op == IROp.FAdd || op == IROp.FSub || op == IROp.FMul || op == IROp.FDiv ||
       op == IROp.VAdd || op == IROp.VSub || op == IROp.VMul || op == IROp.VDiv || op == IROp.VSplat {
        return true
    }
    return false
}

fn opt_cse_fn(fi: i64) -> i64 {
    let vc    = g_funcs[fi].vreg_count
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    var v: i64 = 0
    while v < vc { g_cse_ver[v] = 0; v += 1 }

    var c_op:  [256]i64
    var c_gen: [256]i64
    var c_a:   [256]i64
    var c_b:   [256]i64
    var c_imm: [256]i64
    var c_tid: [256]i64
    var c_dst: [256]i64
    var c_va:  [256]i64
    var c_vb:  [256]i64
    var c_vd:  [256]i64
    var s: i64 = 0
    while s < 256 { c_gen[s] = 0; s += 1 }
    var cur_gen: i64 = 1

    var changed: i64 = 0
    var i: i64 = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        let op = inst.op
        if op == IROp.Nop { i += 1; continue }

        // Reset CSE table at basic-block boundaries and calls in O(1) via epoch bump
        if op == IROp.Label || op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ ||
           op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall ||
           op == IROp.MemCheck || op == IROp.ProvCheck ||
           (op >= IROp.AddOvfTrap && op <= IROp.ShlOvfTrap) ||
           (op >= IROp.MemCheckRange && op <= IROp.RaceCheck) {
            cur_gen += 1
            if inst_has_vreg_dst(op) && inst.dst >= 0 {
                g_cse_ver[inst.dst] += 1
            }
            i += 1
            continue
        }

        if cse_is_candidate(op) && inst.dst >= 0 {
            let h = ((op * 73856093) ^ (inst.a * 19349663) ^ (inst.b * 83492791) ^ (inst.imm * 2654435761) ^ inst.tid) & 255
            var hit: bool = false
            if c_gen[h] == cur_gen && c_op[h] == op && c_a[h] == inst.a && c_b[h] == inst.b &&
               c_imm[h] == inst.imm && c_tid[h] == inst.tid && c_dst[h] != inst.dst {
                let cd = c_dst[h]
                let ok_d = (g_cse_ver[cd] == c_vd[h])
                let ok_a = (inst.a < 0 || g_cse_ver[inst.a] == c_va[h])
                let ok_b = (inst.b < 0 || g_cse_ver[inst.b] == c_vb[h])
                if ok_d && ok_a && ok_b {
                    inst.op = IROp.Mov
                    inst.a = cd
                    inst.b = -1
                    inst.imm = 0
                    g_cse_ver[inst.dst] += 1
                    changed += 1
                    hit = true
                }
            }
            if !hit {
                let va = 0
                var sva: i64 = va
                var svb: i64 = 0
                if inst.a >= 0 { sva = g_cse_ver[inst.a] }
                if inst.b >= 0 { svb = g_cse_ver[inst.b] }
                g_cse_ver[inst.dst] += 1
                // Only cache if dst != a && dst != b (otherwise operands were just overwritten)
                if inst.dst != inst.a && inst.dst != inst.b {
                    c_gen[h] = cur_gen
                    c_op[h]  = op
                    c_a[h]   = inst.a
                    c_b[h]   = inst.b
                    c_imm[h] = inst.imm
                    c_tid[h] = inst.tid
                    c_dst[h] = inst.dst
                    c_va[h]  = sva
                    c_vb[h]  = svb
                    c_vd[h]  = g_cse_ver[inst.dst]
                }
            }
            i += 1
            continue
        }

        if inst_has_vreg_dst(op) && inst.dst >= 0 {
            g_cse_ver[inst.dst] += 1
        }
        i += 1
    }
    return changed
}

// --- Pass 3b2: Intra-BB Redundant Load Elimination & Store-to-Load Forwarding ---
// Eliminates redundant reloads of identical addresses and forwards recently stored values
// within the same basic block, with exact disjoint-slot awareness for local LeaLocal addresses.
fn opt_load_fwd_fn(fi: i64) -> i64 {
    if g_opt_level < 2 { return 0 }
    let vc    = g_funcs[fi].vreg_count
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    if cnt <= 1 || vc <= 0 { return 0 }
    opt_ensure_vreg_cap(vc + 8)
    count_defs_and_uses(fi)

    var v: i64 = 0
    while v < vc { g_cse_ver[v] = 0; v += 1 }

    // Map single-def LeaLocal vregs -> slot_idx (stored in g_mc_base, -1 if not LeaLocal)
    v = 0
    while v < vc { g_mc_base[v] = -1; v += 1 }
    var i: i64 = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        if inst.op == IROp.LeaLocal && inst.dst >= 0 && g_opt_def_cnt[inst.dst] == 1 {
            g_mc_base[inst.dst] = inst.imm
        }
        i += 1
    }

    var e_kind: [32]i64  // 0 = Load/Store(base, disp), 1 = LoadIdx/StoreIdx(base, idx, scale, disp)
    var e_base: [32]i64
    var e_idx:  [32]i64
    var e_scl:  [32]i64
    var e_disp: [32]i64
    var e_tid:  [32]i64
    var e_val:  [32]i64
    var e_vb:   [32]i64
    var e_vi:   [32]i64
    var e_vv:   [32]i64
    var e_slot: [32]i64  // >= 0 if base is direct LeaLocal(slot)
    var e_sz:   [32]i64
    var ecnt: i64 = 0

    var changed: i64 = 0
    i = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        let op = inst.op
        if op == IROp.Nop { i += 1; continue }

        // Basic-block / side-effect barriers clear the memory table
        if op == IROp.Label || op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ || op == IROp.Ret ||
           op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall ||
           op == IROp.Asm || op == IROp.Memcpy || op == IROp.Memzero ||
           (op >= IROp.AtomicLoad && op <= IROp.AtomicFence) ||
           (op >= IROp.MemCheckRange && op <= IROp.RaceCheck) {
            ecnt = 0
            if inst_has_vreg_dst(op) && inst.dst >= 0 { g_cse_ver[inst.dst] += 1 }
            i += 1
            continue
        }

        if (op == IROp.Load || op == IROp.LoadIdx) && inst.dst >= 0 && inst.a >= 0 {
            let kind: i64 = (op == IROp.LoadIdx) as i64
            let b = inst.a
            var ix: i64 = -1
            var sc: i64 = 0
            if kind != 0 { ix = inst.b; sc = inst.aux }
            let dp = inst.imm
            let td = inst.tid
            let sz = type_sizeof(td)
            var hit_v: i64 = -1
            var k: i64 = 0
            while k < ecnt {
                if e_kind[k] == kind && e_base[k] == b && e_idx[k] == ix && e_scl[k] == sc &&
                   e_disp[k] == dp && e_tid[k] == td {
                    if g_cse_ver[b] == e_vb[k] && (ix < 0 || g_cse_ver[ix] == e_vi[k]) &&
                       g_cse_ver[e_val[k]] == e_vv[k] && e_val[k] != inst.dst {
                        hit_v = e_val[k]
                        break
                    }
                }
                k += 1
            }
            if hit_v >= 0 {
                inst.op = IROp.Mov
                inst.a = hit_v
                inst.b = -1
                inst.imm = 0
                inst.aux = 0
                g_cse_ver[inst.dst] += 1
                changed += 1
            } else {
                g_cse_ver[inst.dst] += 1
                if inst.dst != b && inst.dst != ix {
                    var pos = ecnt
                    if pos >= 32 { pos = 31 } else { ecnt += 1 }
                    e_kind[pos] = kind
                    e_base[pos] = b
                    e_idx[pos]  = ix
                    e_scl[pos]  = sc
                    e_disp[pos] = dp
                    e_tid[pos]  = td
                    e_val[pos]  = inst.dst
                    e_vb[pos]   = g_cse_ver[b]
                    if ix >= 0 { e_vi[pos] = g_cse_ver[ix] } else { e_vi[pos] = 0 }
                    e_vv[pos]   = g_cse_ver[inst.dst]
                    if kind == 0 { e_slot[pos] = g_mc_base[b] } else { e_slot[pos] = -1 }
                    e_sz[pos]   = sz
                }
            }
            i += 1
            continue
        }

        if (op == IROp.Store || op == IROp.StoreIdx) && inst.a >= 0 {
            let kind: i64 = (op == IROp.StoreIdx) as i64
            let b = inst.a
            var ix: i64 = -1
            var sc: i64 = 0
            var val_v = inst.b
            if kind != 0 { ix = inst.b; sc = inst.aux; val_v = inst.sret }
            let dp = inst.imm
            let td = inst.tid
            let sz = type_sizeof(td)
            var st_slot: i64 = -1
            if kind == 0 { st_slot = g_mc_base[b] }
            // Invalidate all potentially aliasing entries
            var k: i64 = 0
            while k < ecnt {
                var keep: bool = false
                if st_slot >= 0 && e_slot[k] >= 0 {
                    if st_slot != e_slot[k] {
                        keep = true
                    } else if dp + sz <= e_disp[k] || e_disp[k] + e_sz[k] <= dp {
                        keep = true
                    }
                }
                if !keep {
                    ecnt -= 1
                    e_kind[k] = e_kind[ecnt]; e_base[k] = e_base[ecnt]; e_idx[k] = e_idx[ecnt]
                    e_scl[k] = e_scl[ecnt]; e_disp[k] = e_disp[ecnt]; e_tid[k] = e_tid[ecnt]
                    e_val[k] = e_val[ecnt]; e_vb[k] = e_vb[ecnt]; e_vi[k] = e_vi[ecnt]
                    e_vv[k] = e_vv[ecnt]; e_slot[k] = e_slot[ecnt]; e_sz[k] = e_sz[ecnt]
                } else {
                    k += 1
                }
            }
            // Record the stored value for immediate store-to-load forwarding
            if val_v >= 0 && !type_is_aggregate(td) {
                var pos = ecnt
                if pos >= 32 { pos = 31 } else { ecnt += 1 }
                e_kind[pos] = kind
                e_base[pos] = b
                e_idx[pos]  = ix
                e_scl[pos]  = sc
                e_disp[pos] = dp
                e_tid[pos]  = td
                e_val[pos]  = val_v
                e_vb[pos]   = g_cse_ver[b]
                if ix >= 0 { e_vi[pos] = g_cse_ver[ix] } else { e_vi[pos] = 0 }
                e_vv[pos]   = g_cse_ver[val_v]
                e_slot[pos] = st_slot
                e_sz[pos]   = sz
            }
            i += 1
            continue
        }

        if inst_has_vreg_dst(op) && inst.dst >= 0 {
            g_cse_ver[inst.dst] += 1
        }
        i += 1
    }
    return changed
}

// --- Pass 3c: Addressing-Mode & SIB Memory Folding ([base + idx*scale + disp32]) ---
fn same_bb_no_clobber(start: i64, def_i: i64, use_i: i64, v1: i64, v2: i64) -> bool {
    if def_i < 0 || def_i >= use_i { return false }
    var k = def_i + 1
    while k < use_i {
        let op = g_ir[start + k].op
        if op == IROp.Label || op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ {
            return false
        }
        if inst_has_vreg_dst(op) {
            let d = g_ir[start + k].dst
            if d >= 0 && (d == v1 || d == v2) { return false }
        }
        k += 1
    }
    return true
}

fn opt_addr_fold_fn(fi: i64) -> i64 {
    count_defs_and_uses(fi)
    var changed: i64 = 0
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count

    var i: i64 = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        let op = inst.op
        // Fold `LoadIdx/StoreIdx(base, Add(iv, ConstI(c)), scale, disp)` -> `disp + c * scale`!
        if (op == IROp.LoadIdx || op == IROp.StoreIdx) && inst.b >= 0 && g_opt_def_cnt[inst.b] == 1 {
            let bi = g_opt_def_idx[inst.b]
            if bi >= 0 && bi < i {
                let binst = &g_ir[start + bi]
                if (binst.op == IROp.Add || binst.op == IROp.Sub) && binst.a >= 0 && binst.b >= 0 &&
                   g_opt_def_cnt[binst.b] == 1 && g_opt_is_const[binst.b] != 0 {
                    var c = g_opt_cval[binst.b]
                    if binst.op == IROp.Sub { c = -c }
                    let ndisp = inst.imm + c * inst.aux
                    if ndisp >= -2000000000 && ndisp <= 2000000000 &&
                       same_bb_no_clobber(start, bi, i, binst.a, -1) {
                        inst.b = binst.a
                        inst.imm = ndisp
                        changed += 1
                        i += 1
                        continue
                    }
                }
            }
        }
        if op != IROp.Load && op != IROp.Store {
            i += 1
            continue
        }
        let addr_v = inst.a
        if addr_v < 0 || g_opt_def_cnt[addr_v] != 1 {
            i += 1
            continue
        }
        let di = g_opt_def_idx[addr_v]
        if di < 0 || di >= i {
            i += 1
            continue
        }
        let ainst = &g_ir[start + di]
        if ainst.op == IROp.Add || ainst.op == IROp.Sub {
            let b_const = (ainst.b >= 0 && g_opt_def_cnt[ainst.b] == 1 && g_opt_is_const[ainst.b] != 0)
            if b_const && ainst.a >= 0 {
                var off = g_opt_cval[ainst.b]
                if ainst.op == IROp.Sub { off = -off }
                let ndisp = inst.imm + off
                if ndisp >= -2000000000 && ndisp <= 2000000000 &&
                   same_bb_no_clobber(start, di, i, ainst.a, -1) {
                    inst.a = ainst.a
                    inst.imm = ndisp
                    changed += 1
                    i += 1
                    continue
                }
            }
            // Fold `Add(base, off)` into SIB `LoadIdx` / `StoreIdx`!
            if ainst.op == IROp.Add && ainst.a >= 0 && ainst.b >= 0 && !b_const {
                var base_v = ainst.a
                var idx_v  = ainst.b
                var scale: i64 = 1
                var check_from = di

                // Check if idx_v is `Shl(raw_idx, 1|2|3)` or `Mul(raw_idx, 2|4|8)`
                if g_opt_def_cnt[idx_v] == 1 {
                    let si = g_opt_def_idx[idx_v]
                    if si >= 0 && si < di {
                        let sinst = &g_ir[start + si]
                        let sb_const = (sinst.b >= 0 && g_opt_def_cnt[sinst.b] == 1 && g_opt_is_const[sinst.b] != 0)
                        if sinst.op == IROp.Shl && sb_const && sinst.a >= 0 {
                            let sh = g_opt_cval[sinst.b]
                            if sh >= 1 && sh <= 3 {
                                idx_v = sinst.a
                                scale = 1 << sh
                                check_from = si
                            }
                        } else if sinst.op == IROp.Mul && sb_const && sinst.a >= 0 {
                            let mv = g_opt_cval[sinst.b]
                            if mv == 2 || mv == 4 || mv == 8 {
                                idx_v = sinst.a
                                scale = mv
                                check_from = si
                            }
                        }
                    }
                }
                if same_bb_no_clobber(start, check_from, i, base_v, idx_v) {
                    if op == IROp.Load {
                        inst.op = IROp.LoadIdx
                        inst.a = base_v
                        inst.b = idx_v
                        inst.aux = scale
                        changed += 1
                    } else {
                        let val_v = inst.b
                        inst.op = IROp.StoreIdx
                        inst.a = base_v
                        inst.b = idx_v
                        inst.sret = val_v
                        inst.aux = scale
                        changed += 1
                    }
                }
            }
        }
        i += 1
    }
    return changed
}

// --- Pass 4: Multi-Block Small Function Inlining ---
fn can_inline_callee(callee: i64) -> bool {
    if g_funcs[callee].defined == 0 { return false }
    if g_funcs[callee].is_runtime_fn != 0 && g_funcs[callee].inline_hint != InlineHint.Always { return false }
    if g_funcs[callee].inline_hint == InlineHint.Never { return false }
    if type_is_aggregate(g_funcs[callee].ret_tid) { return false }
    let cnt = g_funcs[callee].ir_count
    var max_cnt: i64 = 28
    if g_opt_size == 2 {
        // -Oz: only honor explicit @inline(always)
        if g_funcs[callee].inline_hint != InlineHint.Always { return false }
        max_cnt = 40
    } else if g_opt_size == 1 {
        // -Os: size-neutral tiny helpers only (or @inline(always))
        max_cnt = 10
        if g_funcs[callee].inline_hint == InlineHint.Always { max_cnt = 48 }
    } else if g_opt_level >= 3 {
        // -O3: cost-aware expanded inlining budget (avoids code bloat regressions)
        max_cnt = 40
        if g_funcs[callee].is_hot != 0 { max_cnt = 56 }
        if g_funcs[callee].inline_hint == InlineHint.Always { max_cnt = 80 }
    } else {
        // -O2: balanced default
        if g_funcs[callee].is_hot != 0 { max_cnt = 40 }
        if g_funcs[callee].inline_hint == InlineHint.Always { max_cnt = 64 }
    }
    if g_funcs[callee].is_cold != 0 && g_funcs[callee].inline_hint != InlineHint.Always { return false }
    if cnt <= 0 { return false }
    // Must have no addr-taken slots (so all locals are already in vregs)
    let sstart = g_funcs[callee].slot_start
    let scnt   = g_funcs[callee].slot_count
    var si: i64 = 0
    while si < scnt {
        if g_all_slots[sstart + si].home_vreg < 0 {
            return false
        }
        si += 1
    }
    // Count live (non-Nop) computational instructions; verification pseudo-ops do not distort inline budget
    let start = g_funcs[callee].ir_start
    var live_cnt: i64 = 0
    var total_cnt: i64 = 0
    var cold_calls: i64 = 0
    var i: i64 = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        let op = inst.op
        if op == IROp.Nop { i += 1; continue }
        total_cnt += 1
        if op != IROp.MemCheck && op != IROp.ProvCheck && op != IROp.RaceCheck {
            live_cnt += 1
        }
        if op == IROp.CallExtern || op == IROp.CallInd ||
           op == IROp.LeaLocal || op == IROp.SlotLoad || op == IROp.SlotStore ||
           op == IROp.StackObjPush || op == IROp.StackObjPop {
            return false
        }
        if op == IROp.Call {
            let sub = inst.imm
            if sub == callee || sub < 0 || sub >= g_func_cnt || inst.sret >= 0 ||
               g_funcs[sub].inline_hint != InlineHint.Never {
                return false
            }
            cold_calls += 1
            if cold_calls > 1 { return false }
        }
        i += 1
    }
    if live_cnt <= 0 || live_cnt > max_cnt || total_cnt > max_cnt + 24 { return false }
    if cold_calls > 0 && live_cnt > 28 && g_funcs[callee].inline_hint != InlineHint.Always { return false }
    return true
}

fn opt_inline_fn(fi: i64) -> bool {
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    var has_any: bool = false
    var i: i64 = 0
    while i < cnt {
        if g_ir[start + i].op == IROp.Call {
            let callee = g_ir[start + i].imm
            if callee != fi && can_inline_callee(callee) {
                has_any = true
                break
            }
        }
        i += 1
    }
    if !has_any {
        return false
    }

    let new_start = g_ir_cnt
    var vc = g_funcs[fi].vreg_count
    var lc = g_funcs[fi].label_count
    var pending_cnt: i64 = 0

    i = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        if inst.op == IROp.Arg {
            pass_arg_reserve(pending_cnt + 1)
            g_pass_arg_a[pending_cnt] = start + i
            pending_cnt += 1
            i += 1
            continue
        }
        if inst.op == IROp.Call && inst.imm != fi && can_inline_callee(inst.imm) {
            let callee = inst.imm
            let cvc = g_funcs[callee].vreg_count
            let clc = g_funcs[callee].label_count
            opt_ensure_vreg_cap(vc + cvc + 8)
            opt_ensure_lbl_cap(lc + clc + 4)
            if true {
                g_stat_inline += 1
                let vbase = vc
                vc += cvc
                let lbase = lc
                let exit_lbl = lbase + clc
                lc = exit_lbl + 1

                // Bind incoming Arg values into callee's parameter home_vregs
                let csstart = g_funcs[callee].slot_start
                let cpcnt   = g_funcs[callee].param_cnt
                var ai: i64 = 0
                while ai < pending_cnt && ai < cpcnt {
                    let arg_inst = &g_ir[g_pass_arg_a[ai]]
                    let phv = g_all_slots[csstart + ai].home_vreg
                    let ptid = g_all_slots[csstart + ai].type_id
                    if ptid != arg_inst.tid && type_is_int(ptid) && ptid != TID_BOOL && type_sizeof(ptid) < 8 {
                        ir_emit(IROp.Cast, vbase + phv, arg_inst.a, -1, arg_inst.tid, ptid)
                    } else {
                        ir_emit(IROp.Mov, vbase + phv, arg_inst.a, -1, 0, arg_inst.tid)
                    }
                    ai += 1
                }
                pending_cnt = 0

                // Emit remapped callee body (including remapped labels & early returns)
                let cstart = g_funcs[callee].ir_start
                let ccnt   = g_funcs[callee].ir_count
                var need_exit_lbl: bool = false
                var j: i64 = 0
                while j < ccnt {
                    let ci = &g_ir[cstart + j]
                    if ci.op == IROp.Nop { j += 1; continue }
                    if ci.op == IROp.Label {
                        ir_emit(IROp.Label, lbase + ci.dst, -1, -1, 0, TID_VOID)
                        j += 1
                        continue
                    }
                    if ci.op == IROp.Jmp || ci.op == IROp.BrZ || ci.op == IROp.BrNZ {
                        var na = ci.a
                        if na >= 0 { na += vbase }
                        ir_emit(ci.op, -1, na, -1, lbase + ci.imm, ci.tid)
                        j += 1
                        continue
                    }
                    if ci.op == IROp.Ret {
                        if ci.a >= 0 && inst.dst >= 0 {
                            ir_emit(IROp.Mov, inst.dst, vbase + ci.a, -1, 0, inst.tid)
                        }
                        if j != ccnt - 1 {
                            ir_emit(IROp.Jmp, -1, -1, -1, exit_lbl, TID_VOID)
                            need_exit_lbl = true
                        }
                        j += 1
                        continue
                    }
                    var nd = ci.dst
                    var na = ci.a
                    var nb = ci.b
                    var naux = ci.aux
                    var nsret = ci.sret
                    if inst_has_vreg_dst(ci.op) && nd >= 0 { nd += vbase }
                    if na >= 0 { na += vbase }
                    if nb >= 0 { nb += vbase }
                    if nsret >= 0 { nsret += vbase }
                    if inst_uses_aux_vreg(ci) && naux >= 0 { naux += vbase }
                    let ni = ir_emit(ci.op, nd, na, nb, ci.imm, ci.tid)
                    g_ir[ni].aux = naux
                    g_ir[ni].sret = nsret
                    g_ir[ni].line = ci.line
                    j += 1
                }
                if need_exit_lbl {
                    ir_emit(IROp.Label, exit_lbl, -1, -1, 0, TID_VOID)
                }
                i += 1
                continue
            }
        }
        // Flush any buffered Args for non-inlined calls/syscalls
        var pa: i64 = 0
        while pa < pending_cnt {
            let ainst = &g_ir[g_pass_arg_a[pa]]
            let ni = ir_emit(ainst.op, ainst.dst, ainst.a, ainst.b, ainst.imm, ainst.tid)
            g_ir[ni].aux = ainst.aux
            g_ir[ni].line = ainst.line
            pa += 1
        }
        pending_cnt = 0

        if inst.op != IROp.Nop {
            let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].aux = inst.aux
            g_ir[ni].sret = inst.sret
            g_ir[ni].line = inst.line
        }
        i += 1
    }

    g_funcs[fi].ir_start = new_start
    g_funcs[fi].ir_count = g_ir_cnt - new_start
    g_funcs[fi].vreg_count = vc
    g_funcs[fi].label_count = lc
    return true
}

// --- Memory Verification Optimization Passes ---
// 1) Eliminates dominated/redundant NullTraps & BoundsTraps and combines contiguous MemChecks.
// --- Lightweight CFG Cleanup: Jump-to-Next, Dead Labels, Unreachable Code,
//     LNot-Branch Inversion & Short-Circuit &&/|| Boolean Jump-Threading ---
fn opt_cfg_cleanup_fn(fi: i64) -> i64 {
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    let lcnt  = g_funcs[fi].label_count
    let vc    = g_funcs[fi].vreg_count
    if cnt <= 0 { return 0 }
    opt_ensure_lbl_cap(lcnt + 1)
    opt_ensure_vreg_cap(vc + 8)

    var changed: i64 = 0
    var pass: i64 = 0
    while pass < 4 {
        var pchg: i64 = 0
        count_defs_and_uses(fi)

        // 0. Branch on LNot inversion: `v = LNot(x); BrZ/BrNZ v, L` -> `BrNZ/BrZ x, L`
        var i: i64 = 0
        while i < cnt {
            let inst = &g_ir[start + i]
            if (inst.op == IROp.BrZ || inst.op == IROp.BrNZ) && inst.a >= 0 && g_opt_def_cnt[inst.a] == 1 {
                let di = g_opt_def_idx[inst.a]
                if di >= 0 && di < i && g_ir[start + di].op == IROp.LNot && g_ir[start + di].a >= 0 {
                    let src_x = g_ir[start + di].a
                    if same_bb_no_clobber(start, di, i, src_x, -1) {
                        inst.a = src_x
                        if inst.op == IROp.BrZ { inst.op = IROp.BrNZ }
                        else                   { inst.op = IROp.BrZ }
                        pchg += 1
                    }
                }
            }
            i += 1
        }

        // 1. Kill jump-to-next-label & unreachable tail after Jmp/Ret
        i = 0
        while i < cnt {
            let inst = &g_ir[start + i]
            let op = inst.op
            if op == IROp.Jmp {
                var j = i + 1
                while j < cnt && g_ir[start + j].op == IROp.Nop { j += 1 }
                if j < cnt && g_ir[start + j].op == IROp.Label && g_ir[start + j].dst == inst.imm {
                    inst.op = IROp.Nop
                    pchg += 1
                    i += 1
                    continue
                }
            }
            if op == IROp.Jmp || op == IROp.Ret {
                var j = i + 1
                while j < cnt && g_ir[start + j].op != IROp.Label {
                    if g_ir[start + j].op != IROp.Nop {
                        g_ir[start + j].op = IROp.Nop
                        g_ir[start + j].dst = -1
                        g_ir[start + j].a = -1
                        g_ir[start + j].b = -1
                        pchg += 1
                    }
                    j += 1
                }
                i = j
                continue
            }
            i += 1
        }

        // 2. Count label references
        var l: i64 = 0
        while l < lcnt { g_lp_done[l] = 0; l += 1 }
        i = 0
        while i < cnt {
            let inst = &g_ir[start + i]
            if inst.op == IROp.Jmp || inst.op == IROp.BrZ || inst.op == IROp.BrNZ {
                if inst.imm >= 0 && inst.imm < lcnt { g_lp_done[inst.imm] += 1 }
            }
            i += 1
        }

        // 2b. Boolean short-circuit jump-threading (collapses `&&` / `||` without boolean materialization):
        //     `Jmp L_end; Label L_short; [res = ConstI(0|1)]; Label L_end; BrZ/BrNZ res, L_tgt`
        i = 0
        while i < cnt {
            if g_ir[start + i].op == IROp.Jmp {
                let l_end = g_ir[start + i].imm
                if l_end >= 0 && l_end < lcnt && g_lp_done[l_end] == 1 {
                    var ls = i + 1
                    while ls < cnt && g_ir[start + ls].op == IROp.Nop { ls += 1 }
                    if ls < cnt && g_ir[start + ls].op == IROp.Label {
                        let l_short = g_ir[start + ls].dst
                        var sc = ls + 1
                        while sc < cnt && g_ir[start + sc].op == IROp.Nop { sc += 1 }
                        var sc2: i64 = -1
                        var res_v: i64 = -1
                        var kval: i64 = -1
                        if sc < cnt && g_ir[start + sc].op == IROp.ConstI &&
                           (g_ir[start + sc].imm == 0 || g_ir[start + sc].imm == 1) {
                            res_v = g_ir[start + sc].dst
                            kval = g_ir[start + sc].imm
                            // Also accept 2-inst `c = ConstI(k); res = Mov(c)`
                            var nx = sc + 1
                            while nx < cnt && g_ir[start + nx].op == IROp.Nop { nx += 1 }
                            if nx < cnt && g_ir[start + nx].op == IROp.Mov && g_ir[start + nx].a == res_v &&
                               g_opt_def_cnt[res_v] == 1 && g_opt_use_cnt[res_v] == 1 {
                                sc2 = nx
                                res_v = g_ir[start + nx].dst
                            }
                        }
                        if res_v >= 0 && g_opt_use_cnt[res_v] == 1 && l_short >= 0 && l_short < lcnt && l_short != l_end {
                            var le = sc + 1
                            if sc2 >= 0 { le = sc2 + 1 }
                            while le < cnt && g_ir[start + le].op == IROp.Nop { le += 1 }
                            if le < cnt && g_ir[start + le].op == IROp.Label && g_ir[start + le].dst == l_end {
                                var br = le + 1
                                while br < cnt && g_ir[start + br].op == IROp.Nop { br += 1 }
                                if br < cnt && (g_ir[start + br].op == IROp.BrZ || g_ir[start + br].op == IROp.BrNZ) &&
                                   g_ir[start + br].a == res_v {
                                    let br_op  = g_ir[start + br].op
                                    let l_tgt  = g_ir[start + br].imm
                                    let br_tid = g_ir[start + br].tid
                                    let br_ln  = g_ir[start + br].line
                                    if l_tgt != l_short && l_tgt != l_end {
                                        let takes_tgt = (br_op == IROp.BrZ && kval == 0) || (br_op == IROp.BrNZ && kval == 1)
                                        // Clear [i], [ls], [sc], [sc2]
                                        g_ir[start + i].op = IROp.Nop
                                        g_ir[start + ls].op = IROp.Nop; g_ir[start + ls].dst = -1
                                        g_ir[start + sc].op = IROp.Nop; g_ir[start + sc].dst = -1
                                        if sc2 >= 0 {
                                            g_ir[start + sc2].op = IROp.Nop
                                            g_ir[start + sc2].dst = -1; g_ir[start + sc2].a = -1
                                        }
                                        if takes_tgt {
                                            // Redirect every branch targeting L_short directly to L_tgt; keep [br]
                                            var k: i64 = 0
                                            while k < cnt {
                                                let kop = g_ir[start + k].op
                                                if (kop == IROp.Jmp || kop == IROp.BrZ || kop == IROp.BrNZ) &&
                                                   g_ir[start + k].imm == l_short {
                                                    g_ir[start + k].imm = l_tgt
                                                }
                                                k += 1
                                            }
                                            g_ir[start + le].op = IROp.Nop; g_ir[start + le].dst = -1
                                        } else {
                                            // Move [br] up into [le] and place `Label L_short` at [br] (fallthrough target!)
                                            g_ir[start + le].op = br_op
                                            g_ir[start + le].dst = -1
                                            g_ir[start + le].a = res_v
                                            g_ir[start + le].b = -1
                                            g_ir[start + le].imm = l_tgt
                                            g_ir[start + le].tid = br_tid
                                            g_ir[start + le].line = br_ln
                                            g_ir[start + br].op = IROp.Label
                                            g_ir[start + br].dst = l_short
                                            g_ir[start + br].a = -1
                                            g_ir[start + br].b = -1
                                            g_ir[start + br].imm = 0
                                            g_ir[start + br].tid = TID_VOID
                                        }
                                        pchg += 1
                                        i = br + 1
                                        continue
                                    }
                                }
                            }
                        }
                    }
                }
            }
            i += 1
        }

        // 3. Re-count label references and eliminate unreferenced `Label` instructions
        l = 0
        while l < lcnt { g_lp_done[l] = 0; l += 1 }
        i = 0
        while i < cnt {
            let inst = &g_ir[start + i]
            if inst.op == IROp.Jmp || inst.op == IROp.BrZ || inst.op == IROp.BrNZ {
                if inst.imm >= 0 && inst.imm < lcnt { g_lp_done[inst.imm] += 1 }
            }
            i += 1
        }
        i = 0
        while i < cnt {
            let inst = &g_ir[start + i]
            if inst.op == IROp.Label && inst.dst >= 0 && inst.dst < lcnt && g_lp_done[inst.dst] == 0 {
                inst.op = IROp.Nop
                inst.dst = -1
                pchg += 1
            }
            i += 1
        }
        changed += pchg
        if pchg == 0 { break }
        pass += 1
    }
    return changed
}

// 2) Hoists provably-invariant NullTraps, read-only local loads, and counted BoundsTraps
//    into 0-trip-guarded loop preheaders (preserving 100% exact trap semantics).
fn opt_mem_checks_fn(fi: i64) -> i64 {
    if g_mem_mode == 0 || g_funcs[fi].is_runtime_fn != 0 { return 0 }
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    let vc    = g_funcs[fi].vreg_count
    if cnt <= 0 || vc <= 0 { return 0 }

    count_defs_and_uses(fi)

    var v: i64 = 0
    while v < vc {
        g_mc_static[v] = 0
        g_mc_entry_nn[v] = 0
        g_mc_cur_nn[v] = 0
        g_mc_base[v] = -1
        g_mc_off[v] = 0
        v += 1
    }

    // Pass 1: Identify static non-null addresses (Lea*) & multi-level base+const offsets (for MemCheck combining)
    var i: i64 = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        let op = inst.op
        if op == IROp.LeaLocal || op == IROp.LeaGlobal || op == IROp.LeaRodata || op == IROp.LeaFn {
            if inst.dst >= 0 && g_opt_def_cnt[inst.dst] == 1 {
                g_mc_static[inst.dst] = 1
            }
        }
        if op == IROp.Add && inst.dst >= 0 && inst.a >= 0 && inst.b >= 0 && g_opt_def_cnt[inst.dst] == 1 {
            if g_opt_def_cnt[inst.b] == 1 && g_opt_is_const[inst.b] != 0 && g_opt_cval[inst.b] >= 0 && g_opt_cval[inst.b] <= 4096 {
                g_mc_base[inst.dst] = inst.a
                g_mc_off[inst.dst] = g_opt_cval[inst.b]
            }
        }
        i += 1
    }
    // Propagate static non-null & chained constant offsets to fixpoint
    var ppass: i64 = 0
    while ppass < 6 {
        var pchg: i64 = 0
        i = 0
        while i < cnt {
            let inst = &g_ir[start + i]
            let op = inst.op
            if (op == IROp.Mov || op == IROp.Cast || op == IROp.Add || op == IROp.Sub) &&
               inst.dst >= 0 && inst.a >= 0 && g_opt_def_cnt[inst.dst] == 1 {
                if g_mc_static[inst.a] != 0 && g_mc_static[inst.dst] == 0 {
                    g_mc_static[inst.dst] = 1
                    pchg = 1
                }
                if (op == IROp.Mov || op == IROp.Cast) && g_mc_base[inst.a] >= 0 && g_mc_base[inst.dst] < 0 {
                    g_mc_base[inst.dst] = g_mc_base[inst.a]
                    g_mc_off[inst.dst] = g_mc_off[inst.a]
                    pchg = 1
                } else if op == IROp.Add && g_mc_base[inst.dst] >= 0 {
                    let b0 = g_mc_base[inst.dst]
                    if g_mc_base[b0] >= 0 {
                        let noff = g_mc_off[b0] + g_mc_off[inst.dst]
                        if noff >= 0 && noff <= 4096 {
                            g_mc_base[inst.dst] = g_mc_base[b0]
                            g_mc_off[inst.dst] = noff
                            pchg = 1
                        }
                    }
                }
            }
            i += 1
        }
        if pchg == 0 { break }
        ppass += 1
    }

    // Pass 2: Entry-block dominating NullTraps (for single-def / unmodified param vregs)
    i = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        let op = inst.op
        if op == IROp.Label || op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ || op == IROp.Ret {
            break
        }
        if op == IROp.NullTrap && inst.a >= 0 && g_opt_def_cnt[inst.a] <= 1 {
            g_mc_entry_nn[inst.a] = 1
        }
        i += 1
    }

    // Pass 2b: Sound CFG Must-Dominance Non-Null Bitmask Dataflow (with branch-edge `p == null` / `p != null` refinement!)
    var nt_vreg: [64]i64
    var nt_cnt: i64 = 0
    var use_cfg_nn: bool = false
    var bb_start: [256]i64
    var bb_end:   [256]i64
    var bb_in:    [256]i64
    var bb_out:   [256]i64
    var bb_gen:   [256]i64
    var bb_kill:  [256]i64
    var bb_e0_gen: [256]i64
    var bb_e1_gen: [256]i64
    var bb_s0:    [256]i64
    var bb_s1:    [256]i64
    var bb_reach: [256]i64
    var lbl_bb:   [256]i64
    var bb_cnt: i64 = 0
    let lcnt = g_funcs[fi].label_count
    if cnt <= 2500 && lcnt >= 0 && lcnt <= 256 {
        i = 0
        while i < cnt {
            let inst = &g_ir[start + i]
            if inst.op == IROp.NullTrap && inst.a >= 0 && g_opt_def_cnt[inst.a] <= 1 && g_mc_static[inst.a] == 0 {
                var seen: bool = false
                var t: i64 = 0
                while t < nt_cnt { if nt_vreg[t] == inst.a { seen = true; break }; t += 1 }
                if !seen && nt_cnt < 60 {
                    nt_vreg[nt_cnt] = inst.a
                    nt_cnt += 1
                }
            }
            i += 1
        }
        if nt_cnt > 0 {
            var li: i64 = 0
            while li < lcnt { lbl_bb[li] = -1; li += 1 }
            // Split basic blocks at Label and right after Jmp/BrZ/BrNZ/Ret
            bb_cnt = 1
            bb_start[0] = 0
            bb_end[0] = cnt - 1
            i = 0
            while i < cnt {
                let inst = &g_ir[start + i]
                let op = inst.op
                if op == IROp.Label {
                    if i > bb_start[bb_cnt - 1] {
                        bb_end[bb_cnt - 1] = i - 1
                        if bb_cnt >= 256 { bb_cnt = 257; break }
                        bb_start[bb_cnt] = i
                        bb_end[bb_cnt] = cnt - 1
                        bb_cnt += 1
                    }
                    if inst.dst >= 0 && inst.dst < 256 { lbl_bb[inst.dst] = bb_cnt - 1 }
                } else if op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ || op == IROp.Ret {
                    bb_end[bb_cnt - 1] = i
                    if i + 1 < cnt {
                        if bb_cnt >= 256 { bb_cnt = 257; break }
                        bb_start[bb_cnt] = i + 1
                        bb_end[bb_cnt] = cnt - 1
                        bb_cnt += 1
                    }
                }
                i += 1
            }
            if bb_cnt <= 256 {
                var b: i64 = 0
                while b < bb_cnt {
                    var gen: i64 = 0
                    var kill: i64 = 0
                    var last_op: i64 = IROp.Nop
                    var last_imm: i64 = -1
                    var last_a: i64 = -1
                    var k = bb_start[b]
                    while k <= bb_end[b] {
                        let inst = &g_ir[start + k]
                        let op = inst.op
                        if op != IROp.Nop {
                            last_op = op
                            last_imm = inst.imm
                            last_a = inst.a
                            if op == IROp.NullTrap && inst.a >= 0 {
                                var t: i64 = 0
                                while t < nt_cnt {
                                    if nt_vreg[t] == inst.a {
                                        let bit: i64 = 1 << t
                                        gen = gen | bit
                                        kill = kill & (bit ^ (-1))
                                        break
                                    }
                                    t += 1
                                }
                            } else if inst_has_vreg_dst(op) && inst.dst >= 0 {
                                var t: i64 = 0
                                while t < nt_cnt {
                                    if nt_vreg[t] == inst.dst {
                                        let bit: i64 = 1 << t
                                        gen = gen & (bit ^ (-1))
                                        kill = kill | bit
                                        break
                                    }
                                    t += 1
                                }
                            }
                        }
                        k += 1
                    }
                    bb_gen[b] = gen
                    bb_kill[b] = kill
                    bb_e0_gen[b] = 0
                    bb_e1_gen[b] = 0
                    bb_s0[b] = -1
                    bb_s1[b] = -1
                    if last_op == IROp.Ret {
                        bb_s0[b] = -1
                    } else if last_op == IROp.Jmp {
                        if last_imm >= 0 && last_imm < 256 { bb_s0[b] = lbl_bb[last_imm] }
                    } else if last_op == IROp.BrZ || last_op == IROp.BrNZ {
                        if b + 1 < bb_cnt { bb_s0[b] = b + 1 }
                        if last_imm >= 0 && last_imm < 256 { bb_s1[b] = lbl_bb[last_imm] }
                        // Branch-edge null check refinement: `if p == null` / `if p != null` / `if p`
                        if last_a >= 0 {
                            var nn_ptr: i64 = -1
                            var nn_on_taken: bool = false
                            if g_opt_def_cnt[last_a] == 1 {
                                let ci = &g_ir[start + g_opt_def_idx[last_a]]
                                if (ci.op == IROp.Eq || ci.op == IROp.Ne) && ci.a >= 0 && ci.b >= 0 {
                                    if g_opt_def_cnt[ci.b] == 1 && g_opt_is_const[ci.b] != 0 && g_opt_cval[ci.b] == 0 {
                                        nn_ptr = ci.a
                                        let is_eq = (ci.op == IROp.Eq)
                                        if last_op == IROp.BrNZ { nn_on_taken = !is_eq }
                                        else                    { nn_on_taken = is_eq }
                                    } else if g_opt_def_cnt[ci.a] == 1 && g_opt_is_const[ci.a] != 0 && g_opt_cval[ci.a] == 0 {
                                        nn_ptr = ci.b
                                        let is_eq = (ci.op == IROp.Eq)
                                        if last_op == IROp.BrNZ { nn_on_taken = !is_eq }
                                        else                    { nn_on_taken = is_eq }
                                    }
                                }
                            }
                            if nn_ptr < 0 {
                                nn_ptr = last_a
                                nn_on_taken = (last_op == IROp.BrNZ)
                            }
                            if nn_ptr >= 0 {
                                var t: i64 = 0
                                while t < nt_cnt {
                                    if nt_vreg[t] == nn_ptr {
                                        let bit: i64 = 1 << t
                                        if nn_on_taken { bb_e1_gen[b] = bb_e1_gen[b] | bit }
                                        else           { bb_e0_gen[b] = bb_e0_gen[b] | bit }
                                        break
                                    }
                                    t += 1
                                }
                            }
                        }
                    } else {
                        if b + 1 < bb_cnt { bb_s0[b] = b + 1 }
                    }
                    b += 1
                }
                let all_mask: i64 = (1 << nt_cnt) - 1
                bb_in[0] = 0
                bb_out[0] = bb_gen[0]
                bb_reach[0] = 1
                b = 1
                while b < bb_cnt {
                    bb_in[b] = all_mask
                    bb_out[b] = all_mask
                    bb_reach[b] = 0
                    b += 1
                }
                var iter: i64 = 0
                while iter < 24 {
                    var df_chg: i64 = 0
                    b = 1
                    while b < bb_cnt {
                        var acc: i64 = all_mask
                        var any_p: i64 = 0
                        var p: i64 = 0
                        while p < bb_cnt {
                            if bb_reach[p] != 0 {
                                if bb_s0[p] == b {
                                    acc = acc & (bb_out[p] | bb_e0_gen[p])
                                    any_p = 1
                                }
                                if bb_s1[p] == b {
                                    acc = acc & (bb_out[p] | bb_e1_gen[p])
                                    any_p = 1
                                }
                            }
                            p += 1
                        }
                        if any_p != 0 {
                            let nout = (acc & (all_mask ^ bb_kill[b])) | bb_gen[b]
                            if bb_reach[b] == 0 || bb_in[b] != acc || bb_out[b] != nout {
                                bb_reach[b] = 1
                                bb_in[b] = acc
                                bb_out[b] = nout
                                df_chg = 1
                            }
                        }
                        b += 1
                    }
                    if df_chg == 0 { break }
                    iter += 1
                }
                b = 0
                while b < bb_cnt {
                    if bb_reach[b] == 0 { bb_in[b] = 0 }
                    b += 1
                }
                use_cfg_nn = true
            }
        }
    }

    // Pass 3: Intra-block & CFG-dominated elimination + same-object MemCheck/ProvCheck combining
    var changed: i64 = 0
    var in_entry: i64 = 1
    var cur_bb_idx: i64 = 0
    var bt_a: [16]i64
    var bt_b: [16]i64
    var bt_bc: [16]i64     // >= 0 if bound is known constant value
    var bt_cnt: i64 = 0
    var mc_idx: [16]i64
    var mc_base: [16]i64
    var mc_pbase: [16]i64  // -1 for MemCheck, prov base vreg for ProvCheck
    var mc_off: [16]i64
    var mc_sz: [16]i64
    var mc_wr: [16]i64
    var mc_cnt: i64 = 0
    var mr_ptr: [16]i64
    var mr_len: [16]i64
    var mr_flg: [16]i64
    var mr_cnt: i64 = 0

    v = 0
    while v < vc {
        g_mc_cur_nn[v] = g_mc_static[v]
        v += 1
    }

    i = 0
    while i < cnt {
        if use_cfg_nn {
            while cur_bb_idx + 1 < bb_cnt && i >= bb_start[cur_bb_idx + 1] {
                cur_bb_idx += 1
            }
            if i == bb_start[cur_bb_idx] && cur_bb_idx > 0 {
                bt_cnt = 0
                mc_cnt = 0
                mr_cnt = 0
                v = 0
                while v < vc {
                    g_mc_cur_nn[v] = g_mc_static[v] | g_mc_entry_nn[v]
                    v += 1
                }
                let m = bb_in[cur_bb_idx]
                var t: i64 = 0
                while t < nt_cnt {
                    if (m & (1 << t)) != 0 { g_mc_cur_nn[nt_vreg[t]] = 1 }
                    t += 1
                }
            }
        }
        let inst = &g_ir[start + i]
        let op = inst.op
        if op == IROp.Nop { i += 1; continue }

        if op == IROp.Label {
            in_entry = 0
            bt_cnt = 0
            mc_cnt = 0
            mr_cnt = 0
            if !use_cfg_nn {
                v = 0
                while v < vc {
                    g_mc_cur_nn[v] = g_mc_static[v] | g_mc_entry_nn[v]
                    v += 1
                }
            }
            i += 1
            continue
        }
        if op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ || op == IROp.Ret {
            in_entry = 0
            mc_cnt = 0
            mr_cnt = 0
            i += 1
            continue
        }
        if op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall ||
           (op >= IROp.AtomicLoad && op <= IROp.AtomicFence) ||
           (op > IROp.MemCheckRange && op <= IROp.RaceCheck) {
            mc_cnt = 0
            mr_cnt = 0
        }

        if op == IROp.MemCheckRange && g_mem_mode >= 2 && inst.a >= 0 && inst.b >= 0 {
            var dup_mr: bool = false
            var mk: i64 = 0
            while mk < mr_cnt {
                if mr_ptr[mk] == inst.a && mr_len[mk] == inst.b {
                    let pf = mr_flg[mk]
                    if pf == inst.imm || (pf == 2 && (inst.imm == 1 || inst.imm == 0)) ||
                       (pf == 1 && (inst.imm == 2 || inst.imm == 0)) {
                        dup_mr = true
                        break
                    }
                }
                mk += 1
            }
            if dup_mr {
                inst.op = IROp.Nop
                inst.a = -1
                inst.b = -1
                changed += 1
                g_stat_memchk_comb += 1
            } else if mr_cnt < 16 {
                mr_ptr[mr_cnt] = inst.a
                mr_len[mr_cnt] = inst.b
                mr_flg[mr_cnt] = inst.imm
                mr_cnt += 1
            }
            i += 1
            continue
        }

        if op == IROp.NullTrap && inst.a >= 0 {
            if g_mc_cur_nn[inst.a] != 0 {
                inst.op = IROp.Nop
                inst.a = -1
                changed += 1
                g_stat_null_elim += 1
            } else {
                g_mc_cur_nn[inst.a] = 1
            }
            i += 1
            continue
        }

        if op == IROp.BoundsTrap && inst.a >= 0 && inst.b >= 0 {
            var elim: bool = false
            var b_const: i64 = -1
            if g_opt_def_cnt[inst.b] == 1 && g_opt_is_const[inst.b] != 0 && g_opt_cval[inst.b] >= 0 {
                b_const = g_opt_cval[inst.b]
            }
            if b_const > 0 {
                // 1. Constant index in [0, b_const)
                if g_opt_def_cnt[inst.a] == 1 && g_opt_is_const[inst.a] != 0 {
                    if g_opt_cval[inst.a] >= 0 && g_opt_cval[inst.a] < b_const { elim = true }
                }
                // 2. Bitwise-mask / URem / u8/u16 cast index provably < b_const
                if !elim && g_opt_def_cnt[inst.a] == 1 {
                    let ai = &g_ir[start + g_opt_def_idx[inst.a]]
                    if ai.op == IROp.And && ai.b >= 0 && g_opt_def_cnt[ai.b] == 1 && g_opt_is_const[ai.b] != 0 {
                        let mv = g_opt_cval[ai.b]
                        if mv >= 0 && mv < b_const { elim = true }
                    } else if ai.op == IROp.URem && ai.b >= 0 && g_opt_def_cnt[ai.b] == 1 && g_opt_is_const[ai.b] != 0 {
                        let dv = g_opt_cval[ai.b]
                        if dv > 0 && dv <= b_const { elim = true }
                    } else if ai.op == IROp.Cast && ai.a >= 0 && g_opt_def_cnt[ai.a] == 1 {
                        let srct = g_ir[start + g_opt_def_idx[ai.a]].tid
                        if (srct == TID_U8 && b_const >= 256) || (srct == TID_U16 && b_const >= 65536) {
                            elim = true
                        }
                    }
                }
            }
            if !elim {
                var k: i64 = 0
                while k < bt_cnt {
                    if bt_a[k] == inst.a && (bt_b[k] == inst.b || (b_const >= 0 && bt_bc[k] >= 0 && bt_bc[k] <= b_const)) {
                        elim = true; break
                    }
                    k += 1
                }
            }
            if elim {
                inst.op = IROp.Nop
                inst.a = -1
                inst.b = -1
                changed += 1
                g_stat_bounds_elim += 1
            } else if bt_cnt < 16 {
                bt_a[bt_cnt] = inst.a
                bt_b[bt_cnt] = inst.b
                bt_bc[bt_cnt] = b_const
                bt_cnt += 1
            }
            i += 1
            continue
        }

        if (op == IROp.MemCheck || op == IROp.ProvCheck) && g_mem_mode >= 2 {
            let ptr_v = inst.a
            var chk_v = inst.a
            var prov_b: i64 = -1
            if op == IROp.ProvCheck {
                chk_v = inst.b
                prov_b = inst.a
            }
            // Strip completely if program has zero heap allocations OR pointer is provably stack/global static
            // (never strip stack-object ProvChecks marked with aux bit 29)!
            if ((inst.aux >> 29) & 1) == 0 && (g_rt_program_has_allocs == 0 || (chk_v >= 0 && g_mc_static[chk_v] != 0) || (ptr_v >= 0 && g_mc_static[ptr_v] != 0)) {
                inst.op = IROp.Nop
                inst.a = -1
                inst.b = -1
                changed += 1
                g_stat_memchk_comb += 1
                i += 1
                continue
            }
            if chk_v >= 0 {
                var base_v = chk_v
                var off_v: i64 = 0
                if g_mc_base[chk_v] >= 0 {
                    base_v = g_mc_base[chk_v]
                    off_v = g_mc_off[chk_v]
                }
                let sz_v = inst.imm
                let cur_wr = (inst.aux >> 30) & 1
                var combined: bool = false
                var k: i64 = 0
                while k < mc_cnt {
                    if mc_base[k] == base_v && mc_pbase[k] == prov_b {
                        let eo = mc_off[k]
                        let es = mc_sz[k]
                        if off_v >= eo && (off_v + sz_v) <= (eo + es) {
                            combined = true
                            break
                        }
                        if mc_wr[k] == cur_wr && off_v >= eo && off_v <= (eo + es) && (off_v + sz_v) <= (eo + 4096) {
                            // Contiguous same-mode span merge in same basic block (no gap -> preserves exact init bitmap)
                            let nsz = (off_v + sz_v) - eo
                            mc_sz[k] = nsz
                            g_ir[mc_idx[k]].imm = nsz
                            combined = true
                            break
                        }
                    }
                    k += 1
                }
                if combined {
                    inst.op = IROp.Nop
                    inst.a = -1
                    inst.b = -1
                    changed += 1
                    g_stat_memchk_comb += 1
                } else if mc_cnt < 16 {
                    mc_idx[mc_cnt] = start + i
                    mc_base[mc_cnt] = base_v
                    mc_pbase[mc_cnt] = prov_b
                    mc_off[mc_cnt] = off_v
                    mc_sz[mc_cnt] = sz_v
                    mc_wr[mc_cnt] = cur_wr
                    mc_cnt += 1
                }
            }
            i += 1
            continue
        }

        // Update tracked states on vreg defs
        if inst_has_vreg_dst(op) && inst.dst >= 0 {
            let dv = inst.dst
            if op == IROp.LeaLocal || op == IROp.LeaGlobal || op == IROp.LeaRodata || op == IROp.LeaFn || g_mc_static[dv] != 0 {
                g_mc_cur_nn[dv] = 1
            } else if (op == IROp.Mov || op == IROp.Cast) && inst.a >= 0 {
                g_mc_cur_nn[dv] = g_mc_cur_nn[inst.a]
            } else {
                g_mc_cur_nn[dv] = 0
            }
            var k: i64 = 0
            while k < bt_cnt {
                if bt_a[k] == dv || bt_b[k] == dv {
                    bt_cnt -= 1
                    bt_a[k] = bt_a[bt_cnt]
                    bt_b[k] = bt_b[bt_cnt]
                    bt_bc[k] = bt_bc[bt_cnt]
                } else {
                    k += 1
                }
            }
            k = 0
            while k < mc_cnt {
                if mc_base[k] == dv || mc_pbase[k] == dv {
                    mc_cnt -= 1
                    mc_idx[k] = mc_idx[mc_cnt]
                    mc_base[k] = mc_base[mc_cnt]
                    mc_pbase[k] = mc_pbase[mc_cnt]
                    mc_off[k] = mc_off[mc_cnt]
                    mc_sz[k] = mc_sz[mc_cnt]
                } else {
                    k += 1
                }
            }
        }
        i += 1
    }
    return changed
}

// --- Loop Inversion (Bottom-Tested 1-Branch Loop Rotation) ---
// Converts top-tested loops `L_head: cond; BrZ/BrNZ L_exit; body; Jmp L_head; L_exit:`
// into bottom-tested loops with a 0-trip-guarded preheader before `L_body`!
fn opt_loop_invert_once(fi: i64) -> i64 {
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    var vc    = g_funcs[fi].vreg_count
    var lc    = g_funcs[fi].label_count
    if cnt <= 4 || cnt > 2500 { return 0 }
    opt_ensure_vreg_cap(vc + 32)
    opt_ensure_lbl_cap(lc + 4)

    var best_h: i64 = -1
    var best_br: i64 = -1
    var best_be: i64 = -1
    var best_ex: i64 = -1
    var best_span: i64 = 9999999

    var h: i64 = 0
    while h < cnt {
        if g_ir[start + h].op != IROp.Label { h += 1; continue }
        let l_head = g_ir[start + h].dst

        // Header condition: <= 12 pure/load/trap non-label instructions ending in BrZ/BrNZ -> l_exit
        var br: i64 = -1
        var k: i64 = h + 1
        var steps: i64 = 0
        while k < cnt && steps < 12 {
            let op = g_ir[start + k].op
            if op == IROp.Nop { k += 1; continue }
            if op == IROp.BrZ || op == IROp.BrNZ { br = k; break }
            if !inst_is_pure(op) && op != IROp.Load && op != IROp.LoadIdx &&
               op != IROp.NullTrap && op != IROp.BoundsTrap { break }
            steps += 1
            k += 1
        }
        if br < 0 { h += 1; continue }
        let l_exit = g_ir[start + br].imm

        // Find matching Label l_exit after br
        var ex: i64 = -1
        k = br + 1
        while k < cnt {
            if g_ir[start + k].op == IROp.Label && g_ir[start + k].dst == l_exit { ex = k; break }
            k += 1
        }
        if ex <= br + 1 { h += 1; continue }

        // Last non-Nop before ex must be Jmp l_head
        var be: i64 = ex - 1
        while be > br && g_ir[start + be].op == IROp.Nop { be -= 1 }
        if be <= br || g_ir[start + be].op != IROp.Jmp || g_ir[start + be].imm != l_head {
            h += 1; continue
        }

        // Verify no vreg defined inside header [h+1..br-1] is read inside body [br+1..be-1] or after ex
        var hdr_clean: bool = true
        var hi_k = h + 1
        while hi_k < br && hdr_clean {
            let hinst = &g_ir[start + hi_k]
            if inst_has_vreg_dst(hinst.op) && hinst.dst >= 0 {
                let hv = hinst.dst
                var bi_k = br + 1
                while bi_k < cnt {
                    let binst = &g_ir[start + bi_k]
                    if binst.op != IROp.Nop {
                        if binst.a == hv || binst.b == hv || binst.sret == hv ||
                           (inst_uses_aux_vreg(binst) && binst.aux == hv) {
                            hdr_clean = false
                            break
                        }
                    }
                    bi_k += 1
                }
            }
            hi_k += 1
        }
        if !hdr_clean { h += 1; continue }

        // Single-entry check: no external jump targets any label inside (h..be]
        var clean: bool = true
        k = 0
        while k < cnt {
            if k < h || k > be {
                let op = g_ir[start + k].op
                if op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ {
                    let tgt = g_ir[start + k].imm
                    if tgt != l_head {
                        var m = h + 1
                        while m <= be {
                            if g_ir[start + m].op == IROp.Label && g_ir[start + m].dst == tgt {
                                clean = false
                                break
                            }
                            m += 1
                        }
                    }
                }
            }
            if !clean { break }
            k += 1
        }
        if clean && (be - h) < best_span {
            best_h = h
            best_br = br
            best_be = be
            best_ex = ex
            best_span = be - h
        }
        h += 1
    }

    if best_h < 0 { return 0 }

    let l_head = g_ir[start + best_h].dst
    let l_body = lc; lc += 1

    // Check if any internal instruction in [best_br+1 .. best_be-1] jumps to l_head (e.g. `continue`)
    var has_cont: bool = false
    var k: i64 = best_br + 1
    while k < best_be {
        let op = g_ir[start + k].op
        if (op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ) && g_ir[start + k].imm == l_head {
            has_cont = true
            break
        }
        k += 1
    }
    var l_cont: i64 = -1
    if has_cont { l_cont = lc; lc += 1 }

    let new_start = g_ir_cnt

    // 1) Prefix + Entry Guard [0 .. best_br]
    k = 0
    while k <= best_br {
        let inst = &g_ir[start + k]
        if inst.op != IROp.Nop {
            let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].aux = inst.aux
            g_ir[ni].sret = inst.sret
            g_ir[ni].line = inst.line
        }
        k += 1
    }

    // 2) Loop Body Label + Body [best_br+1 .. best_be-1]
    ir_emit(IROp.Label, l_body, -1, -1, 0, TID_VOID)
    k = best_br + 1
    while k < best_be {
        let inst = &g_ir[start + k]
        if inst.op != IROp.Nop {
            var nimm = inst.imm
            if has_cont && (inst.op == IROp.Jmp || inst.op == IROp.BrZ || inst.op == IROp.BrNZ) && nimm == l_head {
                nimm = l_cont
            }
            let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, nimm, inst.tid)
            g_ir[ni].aux = inst.aux
            g_ir[ni].sret = inst.sret
            g_ir[ni].line = inst.line
        }
        k += 1
    }

    // 3) Bottom Condition Check + Inverted Backedge Branch (1 branch/iteration)
    if has_cont { ir_emit(IROp.Label, l_cont, -1, -1, 0, TID_VOID) }
    var cmap_old: [16]i64
    var cmap_new: [16]i64
    var cmap_cnt: i64 = 0
    k = best_h + 1
    while k < best_br {
        let inst = &g_ir[start + k]
        if inst.op != IROp.Nop {
            var nd = inst.dst
            var na = inst.a
            var nb = inst.b
            var ns = inst.sret
            var naux = inst.aux
            var cm: i64 = 0
            while cm < cmap_cnt {
                if na == cmap_old[cm] { na = cmap_new[cm] }
                if nb == cmap_old[cm] { nb = cmap_new[cm] }
                if ns == cmap_old[cm] { ns = cmap_new[cm] }
                if inst_uses_aux_vreg(inst) && naux == cmap_old[cm] { naux = cmap_new[cm] }
                cm += 1
            }
            if inst_has_vreg_dst(inst.op) && nd >= 0 {
                let fresh = vc; vc += 1
                if cmap_cnt < 16 {
                    cmap_old[cmap_cnt] = nd
                    cmap_new[cmap_cnt] = fresh
                    cmap_cnt += 1
                }
                nd = fresh
            }
            let ni = ir_emit(inst.op, nd, na, nb, inst.imm, inst.tid)
            g_ir[ni].aux = naux
            g_ir[ni].sret = ns
            g_ir[ni].line = inst.line
        }
        k += 1
    }
    let br_inst = &g_ir[start + best_br]
    var b_cond = br_inst.a
    var cm: i64 = 0
    while cm < cmap_cnt {
        if b_cond == cmap_old[cm] { b_cond = cmap_new[cm] }
        cm += 1
    }
    var inv_op: i64 = IROp.BrNZ
    if br_inst.op == IROp.BrNZ { inv_op = IROp.BrZ }
    let bni = ir_emit(inv_op, -1, b_cond, -1, l_body, br_inst.tid)
    g_ir[bni].line = br_inst.line

    // 4) Tail [best_be+1 .. cnt-1]
    k = best_be + 1
    while k < cnt {
        let inst = &g_ir[start + k]
        if inst.op != IROp.Nop {
            let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].aux = inst.aux
            g_ir[ni].sret = inst.sret
            g_ir[ni].line = inst.line
        }
        k += 1
    }

    g_funcs[fi].ir_start = new_start
    g_funcs[fi].ir_count = g_ir_cnt - new_start
    g_funcs[fi].vreg_count = vc
    g_funcs[fi].label_count = lc
    return 1
}

fn opt_local_slot_unmodified_in_loop(fi: i64, slot: i64, h: i64, be: i64) -> bool {
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    // Verify slot's address never escapes into any call/store-value/arithmetic/copy AND is never written in [h..be]
    var k: i64 = 0
    while k < cnt {
        let inst = &g_ir[start + k]
        let op = inst.op
        if op == IROp.Nop { k += 1; continue }
        if op == IROp.LeaLocal && inst.imm == slot {
            let lv = inst.dst
            if lv < 0 || g_opt_def_cnt[lv] != 1 { return false }
            // Check every use of lv in [0..cnt-1]
            var u: i64 = 0
            while u < cnt {
                let ui = &g_ir[start + u]
                let uop = ui.op
                if uop == IROp.Nop { u += 1; continue }
                let used_a = (ui.a == lv)
                let used_b = (ui.b == lv)
                let used_s = (ui.sret == lv)
                let used_x = (inst_uses_aux_vreg(ui) && ui.aux == lv)
                if used_a || used_b || used_s || used_x {
                    if used_b || used_s || used_x { return false }
                    // Only safe as `a` operand of Load/NullTrap/MemCheck/ProvCheck (or Store/Memcpy/Memzero outside loop)
                    if uop == IROp.Load || uop == IROp.NullTrap || uop == IROp.MemCheck || uop == IROp.ProvCheck {
                        // ok
                    } else if uop == IROp.Store || uop == IROp.Memcpy || uop == IROp.Memzero {
                        if u >= h && u <= be { return false }
                    } else {
                        return false
                    }
                }
                u += 1
            }
        }
        k += 1
    }
    return true
}

fn opt_nonneg_const_init(inst: *IRInst) -> i64 {
    if inst.op == IROp.ConstI && inst.imm >= 0 { return inst.imm }
    if inst.op == IROp.Mov && inst.a >= 0 && g_opt_def_cnt[inst.a] == 1 &&
       g_opt_is_const[inst.a] != 0 && g_opt_cval[inst.a] >= 0 {
        return g_opt_cval[inst.a]
    }
    return -1
}

// Helper: extract (inner_v, const_scale) from v = inner_v * sc or inner_v << sh (else sc = 1)
fn opt_extract_scale(start: i64, v: i64, out_inner: *i64) -> i64 {
    *out_inner = v
    // A parameter counts as one def but has no defining instruction (def_idx == -1)
    if v < 0 || g_opt_def_cnt[v] != 1 || g_opt_def_idx[v] < 0 { return 1 }
    let d = &g_ir[start + g_opt_def_idx[v]]
    if d.op == IROp.Shl && d.a >= 0 && d.b >= 0 && g_opt_def_cnt[d.b] == 1 &&
       g_opt_is_const[d.b] != 0 && g_opt_cval[d.b] >= 0 && g_opt_cval[d.b] <= 6 {
        *out_inner = d.a
        return 1 << g_opt_cval[d.b]
    }
    if d.op == IROp.Mul && d.a >= 0 && d.b >= 0 && g_opt_def_cnt[d.b] == 1 &&
       g_opt_is_const[d.b] != 0 && g_opt_cval[d.b] > 0 && g_opt_cval[d.b] <= 64 {
        *out_inner = d.a
        return g_opt_cval[d.b]
    }
    return 1
}

// Helper: is address v affine in the loop's iv, v = E(0) + m * iv? Accepts any tree of single-def 64-bit
// Add / Sub / Shl-const / Mul-const (and Mov) nodes computed in the loop before the iv increment, over
// loop-invariant leaves and the iv itself, e.g. `p + ((off + iv - lag) << 2)`. Those are ring operations
// modulo 2^64, so the decomposition is exact whatever the values are. *out_m receives m.
// Expects g_lp_def for the loop (0 = invariant or already hoisted).
fn opt_aff_coef(start: i64, v: i64, iv_v: i64, iv_def_k: i64, depth: i64, out_m: *i64) -> bool {
    if v < 0 || depth > 8 { return false }
    if v == iv_v {
        *out_m = 1
        return true
    }
    if g_lp_def[v] == 0 {
        *out_m = 0
        return true
    }
    if g_opt_def_cnt[v] != 1 { return false }
    let dk = g_opt_def_idx[v]
    if dk < 0 || dk >= iv_def_k { return false }
    let d = &g_ir[start + dk]
    if d.op == IROp.Mov { return opt_aff_coef(start, d.a, iv_v, iv_def_k, depth + 1, out_m) }
    let is_ptr = type_is_ptr(d.tid)
    if !is_ptr && d.tid != TID_I64 && d.tid != TID_U64 { return false }
    var m1: i64 = 0
    var m2: i64 = 0
    if d.op == IROp.Add || d.op == IROp.Sub {
        if !opt_aff_coef(start, d.a, iv_v, iv_def_k, depth + 1, &m1) { return false }
        if !opt_aff_coef(start, d.b, iv_v, iv_def_k, depth + 1, &m2) { return false }
        if d.op == IROp.Sub { m2 = -m2 }
        m1 += m2
    } else if (d.op == IROp.Shl || d.op == IROp.Mul) && !is_ptr {
        if d.b < 0 || g_opt_def_cnt[d.b] != 1 || g_opt_is_const[d.b] == 0 { return false }
        var sc = g_opt_cval[d.b]
        if d.op == IROp.Shl {
            if sc < 0 || sc > 6 { return false }
            sc = 1 << sc
        } else if sc <= 0 || sc > 64 {
            return false
        }
        if !opt_aff_coef(start, d.a, iv_v, iv_def_k, depth + 1, &m1) { return false }
        m1 *= sc
    } else {
        return false
    }
    if m1 < -1048576 || m1 > 1048576 { return false }
    *out_m = m1
    return true
}

// Helper: emit E(0) for an address accepted by opt_aff_coef (its tree re-emitted with the iv replaced by
// zero_v, invariant leaves used as they are) and return the vreg holding it. *vcp is the next free vreg.
fn opt_aff_clone0(start: i64, v: i64, iv_v: i64, zero_v: i64, vcp: *i64) -> i64 {
    if v == iv_v { return zero_v }
    if g_lp_def[v] == 0 { return v }
    let dk = g_opt_def_idx[v]
    let op = g_ir[start + dk].op
    let a = g_ir[start + dk].a
    let b = g_ir[start + dk].b
    let imm = g_ir[start + dk].imm
    let tid = g_ir[start + dk].tid
    let aux = g_ir[start + dk].aux
    let line = g_ir[start + dk].line
    if op == IROp.Mov { return opt_aff_clone0(start, a, iv_v, zero_v, vcp) }
    let na = opt_aff_clone0(start, a, iv_v, zero_v, vcp)
    let nb = opt_aff_clone0(start, b, iv_v, zero_v, vcp)
    let nv = *vcp
    *vcp = nv + 1
    let ni = ir_emit(op, nv, na, nb, imm, tid)
    g_ir[ni].aux = aux
    g_ir[ni].line = line
    return nv
}

// Helper: match ptr_v == base_p + iv_v * len_v (with loop-invariant base_p and len_v); returns base_p or -1
fn opt_match_linear_range_base(start: i64, ptr_v: i64, len_v: i64, iv_v: i64) -> i64 {
    if ptr_v < 0 || len_v < 0 || iv_v < 0 { return -1 }
    if g_lp_def[ptr_v] == 0 || g_lp_def[len_v] != 0 || g_opt_def_cnt[ptr_v] != 1 { return -1 }
    let ad = &g_ir[start + g_opt_def_idx[ptr_v]]
    if ad.op != IROp.Add || ad.a < 0 || ad.b < 0 || g_lp_def[ad.a] != 0 { return -1 }
    let base_p = ad.a
    let off_v = ad.b
    if g_opt_def_cnt[off_v] != 1 { return -1 }
    let od = &g_ir[start + g_opt_def_idx[off_v]]
    if od.op == IROp.Mul && ((od.a == iv_v && od.b == len_v) || (od.b == iv_v && od.a == len_v)) {
        return base_p
    }
    var off_in: i64 = off_v
    var len_in: i64 = len_v
    let off_sc = opt_extract_scale(start, off_v, &off_in)
    let len_sc = opt_extract_scale(start, len_v, &len_in)
    if off_sc == len_sc && off_in >= 0 && g_opt_def_cnt[off_in] == 1 {
        let md = &g_ir[start + g_opt_def_idx[off_in]]
        if md.op == IROp.Mul && ((md.a == iv_v && md.b == len_in) || (md.b == iv_v && md.a == len_in)) {
            return base_p
        }
    }
    return -1
}

// --- Unified Guarded-Preheader LICM and Memory-Check Hoisting ---
// Operates on bottom-tested loops `Label L_body ... BrNZ/BrZ -> L_body` where L_body
// is exclusively entered via fallthrough from its 0-trip entry guard + its single backedge
fn opt_licm_and_checks_once(fi: i64) -> i64 {
    if g_funcs[fi].is_runtime_fn != 0 { return 0 }
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    var vc    = g_funcs[fi].vreg_count
    if cnt <= 4 || cnt > 2500 { return 0 }
    opt_ensure_vreg_cap(vc + 16)
    opt_ensure_hoist_cap(cnt)

    count_defs_and_uses(fi)

    // Find a bottom-tested single-entry loop [h .. be] with hoistable/eliminable insts
    var h: i64 = 0
    while h < cnt {
        if g_ir[start + h].op != IROp.Label { h += 1; continue }
        let l_body = g_ir[start + h].dst

        // Must fall through into L_body from a preceding 0-trip guard (not after Jmp/Ret)
        var prev_i = h - 1
        while prev_i >= 0 && g_ir[start + prev_i].op == IROp.Nop { prev_i -= 1 }
        if prev_i < 0 { h += 1; continue }
        let pop = g_ir[start + prev_i].op
        if pop == IROp.Jmp || pop == IROp.Ret { h += 1; continue }

        // Find unique backedge jumping to l_body (must be AFTER h, and NO other jump targets l_body)
        var be: i64 = -1
        var tgt_cnt: i64 = 0
        var k: i64 = 0
        while k < cnt {
            let op = g_ir[start + k].op
            if (op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ) && g_ir[start + k].imm == l_body {
                tgt_cnt += 1
                if k > h { be = k }
            }
            k += 1
        }
        if tgt_cnt != 1 || be <= h + 1 { h += 1; continue }

        // Single-entry verification: no external jump targets any label inside (h..be]
        var clean: bool = true
        k = 0
        while k < cnt {
            if k < h || k > be {
                let op = g_ir[start + k].op
                if op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ {
                    let tgt = g_ir[start + k].imm
                    var m = h + 1
                    while m <= be {
                        if g_ir[start + m].op == IROp.Label && g_ir[start + m].dst == tgt {
                            clean = false; break
                        }
                        m += 1
                    }
                }
            }
            if !clean { break }
            k += 1
        }
        if !clean { h += 1; continue }

        // Analyze loop definitions & side effects
        var v: i64 = 0
        while v < vc { g_lp_def[v] = 0; v += 1 }
        var is_pure_read: i64 = 1
        var is_single_bb: i64 = 1
        var no_mut_call: i64 = 1
        var has_strict_chk: i64 = 0
        var last_lbl_k: i64 = h
        k = h
        while k <= be {
            let inst = &g_ir[start + k]
            let op = inst.op
            if inst_has_vreg_dst(op) && inst.dst >= 0 { g_lp_def[inst.dst] = 1 }
            if k > h && k < be {
                if op == IROp.Label { last_lbl_k = k }
                if op == IROp.MemCheck || op == IROp.ProvCheck || op == IROp.MemCheckRange ||
                   (op == IROp.Call && g_rt_fn_try_range >= 0 && inst.imm == g_rt_fn_try_range) {
                    has_strict_chk = 1
                }
                if op == IROp.Store || op == IROp.StoreIdx || op == IROp.Memcpy || op == IROp.Memzero ||
                   (op == IROp.Call && inst.imm != g_rt_fn_try_range) ||
                   op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall || op == IROp.Asm ||
                   (op >= IROp.AddOvfTrap && op <= IROp.ShlOvfTrap) ||
                   (op >= IROp.AtomicLoad && op <= IROp.AtomicFence) ||
                   (op > IROp.MemCheckRange && op <= IROp.RaceCheck) {
                    is_pure_read = 0
                }
                if op == IROp.Ret || (op == IROp.Call && inst.imm != g_rt_fn_try_range) ||
                   op == IROp.CallExtern || op == IROp.CallInd ||
                   op == IROp.Syscall || op == IROp.Asm ||
                   (op >= IROp.AddOvfTrap && op <= IROp.ShlOvfTrap) ||
                   (op >= IROp.AtomicLoad && op <= IROp.AtomicFence) ||
                   (op > IROp.MemCheckRange && op <= IROp.RaceCheck) {
                    no_mut_call = 0
                }
                if op == IROp.Label || op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ || op == IROp.Ret ||
                   op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall || op == IROp.Asm ||
                   (op >= IROp.AddOvfTrap && op <= IROp.ShlOvfTrap) ||
                   (op >= IROp.AtomicLoad && op <= IROp.AtomicFence) ||
                   (op >= IROp.MemCheckRange && op <= IROp.RaceCheck) {
                    is_single_bb = 0
                }
            }
            k += 1
        }

        // Detect counted IV (`iv += 1` or pow2 `iv += step` for SLt / SLe) from bottom BrNZ(cmp(iv, bound), l_body)
        var iv_v: i64 = -1
        var bound_v: i64 = -1
        var iv_start_c: i64 = -1
        var iv_step: i64 = 0
        var iv_is_sle: bool = false
        var iv_def_k: i64 = -1
        if g_ir[start + be].op == IROp.BrNZ {
            let cond_v = g_ir[start + be].a
            if cond_v >= 0 && g_opt_def_cnt[cond_v] == 1 {
                let cdi = g_opt_def_idx[cond_v]
                if cdi > h && cdi < be && (g_ir[start + cdi].op == IROp.SLt || g_ir[start + cdi].op == IROp.SLe) {
                    let cand_sle = (g_ir[start + cdi].op == IROp.SLe)
                    let cand_iv = g_ir[start + cdi].a
                    let cand_bd = g_ir[start + cdi].b
                    if cand_iv >= 0 && cand_bd >= 0 && g_lp_def[cand_bd] == 0 {
                        var in_defs: i64 = 0
                        var c_step: i64 = 0
                        var cand_def_k: i64 = -1
                        var out_defs: i64 = 0
                        var out_ok: i64 = 1
                        var first_init: i64 = -1
                        var m: i64 = 0
                        while m < cnt {
                            let mi = &g_ir[start + m]
                            if inst_has_vreg_dst(mi.op) && mi.dst == cand_iv {
                                if m >= h && m <= be {
                                    in_defs += 1
                                    cand_def_k = m
                                    if mi.op == IROp.Add && mi.a == cand_iv && mi.b >= 0 &&
                                       g_opt_def_cnt[mi.b] == 1 && g_opt_is_const[mi.b] != 0 {
                                        let st = g_opt_cval[mi.b]
                                        if st == 1 || (st > 1 && st <= 64 && (st & (st - 1)) == 0) {
                                            c_step = st
                                        }
                                    }
                                } else if m < h {
                                    out_defs += 1
                                    let ci = opt_nonneg_const_init(mi)
                                    if ci < 0 { out_ok = 0 }
                                    else { first_init = ci }
                                }
                            }
                            m += 1
                        }
                        if in_defs == 1 && c_step > 0 && out_defs >= 1 && out_ok != 0 {
                            // Verify dominating constant init immediately before h (and == 0 if c_step > 1)
                            var dom_ci: i64 = -1
                            var dk = h - 1
                            while dk >= 0 {
                                let di = &g_ir[start + dk]
                                if inst_has_vreg_dst(di.op) && di.dst == cand_iv {
                                    dom_ci = opt_nonneg_const_init(di)
                                    break
                                }
                                if di.op == IROp.Jmp || di.op == IROp.Ret { break }
                                dk -= 1
                            }
                            if dom_ci >= 0 && (c_step == 1 || dom_ci == 0) {
                                iv_v = cand_iv
                                bound_v = cand_bd
                                iv_step = c_step
                                iv_is_sle = cand_sle
                                iv_start_c = dom_ci
                                iv_def_k = cand_def_k
                            }
                        }
                    }
                }
            }
        }

        // Verify multi-BB loops have NO early exits (break/continue/return) before allowing linear range hoisting
        var no_early_exit: i64 = 1
        if is_single_bb == 0 {
            if g_mem_mode < 2 || has_strict_chk == 0 || no_mut_call == 0 {
                no_early_exit = 0
            } else {
                var bm: i64 = h + 1
                while bm < be {
                    let bop = g_ir[start + bm].op
                    if bop == IROp.Jmp || bop == IROp.BrZ || bop == IROp.BrNZ {
                        let btgt = g_ir[start + bm].imm
                        var found_in: bool = false
                        var lp: i64 = h + 1
                        while lp < be {
                            if g_ir[start + lp].op == IROp.Label && g_ir[start + lp].dst == btgt {
                                found_in = true; break
                            }
                            lp += 1
                        }
                        if !found_in { no_early_exit = 0; break }
                    }
                    bm += 1
                }
                if no_early_exit != 0 && iv_v >= 0 && iv_def_k <= last_lbl_k {
                    no_early_exit = 0
                }
            }
        }

        // Scan loop entry prefix (optionally peeking past one loop-invariant inner 0-trip guard)
        k = 0
        while k < cnt { g_lp_hoist[k] = 0; k += 1 }
        var meaningful_hoist: i64 = 0
        var pure_elims: i64 = 0
        var saw_side_effect: i64 = 0
        var in_guard: i64 = 0
        var guard_op: i64 = 0
        var guard_a: i64 = -1
        var guard_a_const: i64 = -1
        var guard_b: i64 = -1
        var guard_matches_outer: bool = false
        var has_guarded_hoist: i64 = 0

        k = h + 1
        while k < be {
            let inst = &g_ir[start + k]
            let op = inst.op
            if op == IROp.Nop { k += 1; continue }
            if op == IROp.BrZ && in_guard == 0 && g_mem_mode >= 2 && has_strict_chk != 0 && no_mut_call != 0 && saw_side_effect == 0 && inst.a >= 0 {
                // Allow peeking into one inner loop-invariant 0-trip guard (`cmp(c_or_inv, bd_inv); brz L_inner_skip`)
                var skip_in: bool = false
                var slp: i64 = k + 1
                while slp < be {
                    if g_ir[start + slp].op == IROp.Label && g_ir[start + slp].dst == inst.imm {
                        skip_in = true; break
                    }
                    slp += 1
                }
                if skip_in {
                    var ck = k - 1
                    while ck > h && g_ir[start + ck].op == IROp.Nop { ck -= 1 }
                    if ck > h {
                        let ci = &g_ir[start + ck]
                        if (ci.op == IROp.SLt || ci.op == IROp.SLe) && ci.dst == inst.a &&
                           ci.a >= 0 && ci.b >= 0 && g_lp_def[ci.b] == 0 {
                            var a_ok: bool = false
                            var a_c: i64 = -1
                            if g_lp_def[ci.a] == 0 {
                                a_ok = true
                            } else {
                                // The inner iv is set right before its guard, by `ConstI c` or (once the constant
                                // has been hoisted or shared) by `Mov` of a constant vreg
                                var ik = ck - 1
                                while ik > h && g_ir[start + ik].op == IROp.Nop { ik -= 1 }
                                if ik > h && g_ir[start + ik].dst == ci.a {
                                    let ii = &g_ir[start + ik]
                                    if ii.op == IROp.ConstI {
                                        a_ok = true
                                        a_c = ii.imm
                                    } else if ii.op == IROp.Mov && ii.a >= 0 && g_opt_def_cnt[ii.a] == 1 &&
                                              g_opt_is_const[ii.a] != 0 {
                                        a_ok = true
                                        a_c = g_opt_cval[ii.a]
                                    }
                                }
                            }
                            if a_ok {
                                in_guard = 1
                                guard_op = ci.op
                                guard_a = ci.a
                                guard_a_const = a_c
                                guard_b = ci.b
                                guard_matches_outer = (iv_v >= 0 && a_c >= 0 && a_c == iv_start_c && guard_b == bound_v &&
                                    ((guard_op == IROp.SLt && !iv_is_sle) || (guard_op == IROp.SLe && iv_is_sle)))
                                k += 1
                                continue
                            }
                        }
                    }
                }
                break
            }
            if op == IROp.Arg && g_rt_fn_try_range >= 0 && is_pure_read != 0 {
                // Skip Arg belonging to an immediately following hoistable invariant Call(__ficsh_rt_try_range)
                var ak: i64 = k + 1
                var found_tr: bool = false
                while ak < be && ak <= k + 3 {
                    let aop = g_ir[start + ak].op
                    if aop == IROp.Call && g_ir[start + ak].imm == g_rt_fn_try_range { found_tr = true; break }
                    if aop != IROp.Arg && aop != IROp.Nop { break }
                    ak += 1
                }
                if found_tr { k += 1; continue }
            }
            if op == IROp.Call && g_rt_fn_try_range >= 0 && inst.imm == g_rt_fn_try_range &&
               is_pure_read != 0 && inst.aux == 3 && inst.dst >= 0 && g_opt_def_cnt[inst.dst] == 1 {
                // Hoist pure non-trapping __ficsh_rt_try_range(inv_ptr, inv_len, inv_flg) out of pure-read outer loops
                var a0: i64 = -1; var a1: i64 = -1; var a2: i64 = -1
                var bk: i64 = k - 1
                var ac: i64 = 0
                while bk > h && ac < 3 {
                    let bi = &g_ir[start + bk]
                    if bi.op == IROp.Nop { bk -= 1; continue }
                    if bi.op != IROp.Arg || bi.a < 0 || g_lp_def[bi.a] != 0 { break }
                    if bi.imm == 0 { a0 = bk }
                    else if bi.imm == 1 { a1 = bk }
                    else if bi.imm == 2 { a2 = bk }
                    ac += 1
                    bk -= 1
                }
                if a0 >= 0 && a1 >= 0 && a2 >= 0 {
                    g_lp_hoist[a0] = 1
                    g_lp_hoist[a1] = 1
                    g_lp_hoist[a2] = 1
                    g_lp_hoist[k] = 1
                    g_lp_def[inst.dst] = 0
                    meaningful_hoist += 1
                    k += 1
                    continue
                }
                break
            }
            if op == IROp.Label || op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ || op == IROp.Ret ||
               op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall || op == IROp.Asm {
                break
            }
            if op >= IROp.AtomicLoad && op <= IROp.AtomicFence {
                saw_side_effect = 1
                // Non-relaxed atomics, RMWs, and fences act as optimization boundaries for hoisting
                if op >= IROp.AtomicXchg || inst.imm != ATOMIC_RELAXED { break }
                k += 1
                continue
            }
            if op == IROp.Store || op == IROp.StoreIdx || op == IROp.Memcpy || op == IROp.Memzero {
                saw_side_effect = 1
            }

            var gflag: i64 = 0
            if in_guard != 0 && !guard_matches_outer { gflag = 65536 }

            // Kind 1: Pure loop-invariant LICM (or read-only invariant Load)
            // Exclude comparisons (Eq..UGe, FEq..FGe) so branch fusion stays intact
            var is_cmp: bool = (op >= IROp.Eq && op <= IROp.UGe) || (op >= IROp.FEq && op <= IROp.FGe)
            if inst.dst >= 0 && g_opt_def_cnt[inst.dst] == 1 && !is_cmp {
                var can_licm: bool = false
                if inst_is_pure(op) {
                    var ops_inv: bool = true
                    if inst.a >= 0 && g_lp_def[inst.a] != 0 { ops_inv = false }
                    if inst.b >= 0 && g_lp_def[inst.b] != 0 { ops_inv = false }
                    if inst_uses_aux_vreg(inst) && inst.aux >= 0 && g_lp_def[inst.aux] != 0 { ops_inv = false }
                    if ops_inv { can_licm = true }
                } else if op == IROp.Load && inst.a >= 0 && g_lp_def[inst.a] == 0 {
                    var is_local_addr: bool = false
                    var local_sl: i64 = -1
                    if g_opt_def_cnt[inst.a] == 1 {
                        let adi = &g_ir[start + g_opt_def_idx[inst.a]]
                        if adi.op == IROp.LeaLocal {
                            is_local_addr = true; local_sl = adi.imm
                        } else if adi.op == IROp.Add && adi.a >= 0 && g_opt_def_cnt[adi.a] == 1 &&
                                  g_ir[start + g_opt_def_idx[adi.a]].op == IROp.LeaLocal &&
                                  adi.b >= 0 && g_opt_def_cnt[adi.b] == 1 && g_opt_is_const[adi.b] != 0 {
                            is_local_addr = true; local_sl = g_ir[start + g_opt_def_idx[adi.a]].imm
                        }
                    }
                    if is_pure_read != 0 && (in_guard == 0 || is_local_addr) {
                        can_licm = true
                    } else if no_mut_call != 0 && is_local_addr && opt_local_slot_unmodified_in_loop(fi, local_sl, h, be) {
                        can_licm = true
                    }
                }
                if can_licm {
                    // Pure arithmetic and unmodified local-slot loads are always safe unguarded
                    g_lp_hoist[k] = 1
                    g_lp_def[inst.dst] = 0
                    if !(op == IROp.ConstI && inst.imm >= -2147483648 && inst.imm <= 2147483647) {
                        meaningful_hoist += 1
                    } else {
                        var sk: i64 = k + 1
                        while sk < be {
                            let si_u = &g_ir[start + sk]
                            if (si_u.op == IROp.Store && si_u.b == inst.dst) ||
                               (si_u.op == IROp.StoreIdx && si_u.sret == inst.dst) {
                                meaningful_hoist += 1
                                break
                            }
                            sk += 1
                        }
                    }
                    k += 1
                    continue
                }
            }

            // Kind 4: Provably non-trapping BoundsTrap elimination (safe even after stores; requires SLt)
            if g_mem_mode >= 1 && op == IROp.BoundsTrap && iv_v >= 0 && !iv_is_sle && no_early_exit != 0 && in_guard == 0 &&
               inst.a == iv_v && inst.b >= 0 && inst.b == bound_v && g_lp_def[inst.b] == 0 {
                g_lp_hoist[k] = 4
                pure_elims += 1
                k += 1
                continue
            }

            // Kind 2, 3, 5, 6, 7, 8: Memory checks hoisted into 0-trip preheader
            if g_mem_mode >= 1 {
                if saw_side_effect == 0 && op == IROp.NullTrap && inst.a >= 0 && g_lp_def[inst.a] == 0 {
                    g_lp_hoist[k] = 2 | gflag
                    if gflag != 0 { has_guarded_hoist = 1 }
                    meaningful_hoist += 1
                } else if saw_side_effect == 0 && op == IROp.BoundsTrap && inst.a >= 0 && inst.b >= 0 &&
                          g_lp_def[inst.a] == 0 && g_lp_def[inst.b] == 0 {
                    // Loop-invariant BoundsTrap (e.g. hoisted inner-loop range bound inside outer loop!)
                    g_lp_hoist[k] = 5 | gflag
                    if gflag != 0 { has_guarded_hoist = 1 }
                    meaningful_hoist += 1
                } else if saw_side_effect == 0 && op == IROp.BoundsTrap && iv_v >= 0 && iv_step == 1 && no_early_exit != 0 && in_guard == 0 &&
                          inst.a == iv_v && inst.b >= 0 && g_lp_def[inst.b] == 0 {
                    g_lp_hoist[k] = 3
                    meaningful_hoist += 1
                } else if g_mem_mode >= 2 && no_mut_call != 0 && (op == IROp.MemCheck || op == IROp.ProvCheck) {
                    // Call/atomic-free loop -> no heap frees/reallocs possible inside loop!
                    var chk_v = inst.a
                    var pb_ok: bool = true
                    if op == IROp.ProvCheck {
                        chk_v = inst.b
                        if inst.a < 0 || g_lp_def[inst.a] != 0 { pb_ok = false }
                    }
                    let is_stk = ((inst.aux >> 29) & 1) != 0
                    let is_wr = ((inst.aux >> 30) & 1) != 0
                    let is_init = (inst.proof & PRF_INIT) != 0
                    if pb_ok && chk_v >= 0 {
                        if g_lp_def[chk_v] == 0 {
                            // Kind 5: Loop-invariant MemCheck / ProvCheck
                            if is_stk || is_wr || is_init || saw_side_effect == 0 {
                                g_lp_hoist[k] = 5 | gflag
                                if gflag != 0 { has_guarded_hoist = 1 }
                                meaningful_hoist += 1
                            }
                        } else if no_early_exit != 0 && iv_v >= 0 && iv_start_c >= 0 && g_opt_def_cnt[chk_v] == 1 {
                            // Kind 6: Linear counted IV address `base_p + iv * stride` -> hoist whole-range check to preheader!
                            let ad = &g_ir[start + g_opt_def_idx[chk_v]]
                            if ad.op == IROp.Add && ad.a >= 0 && ad.b >= 0 && g_lp_def[ad.a] == 0 {
                                var stride: i64 = 0
                                if ad.b == iv_v {
                                    stride = 1
                                } else if g_opt_def_cnt[ad.b] == 1 {
                                    let od = &g_ir[start + g_opt_def_idx[ad.b]]
                                    if od.op == IROp.Mul && od.a == iv_v && od.b >= 0 &&
                                       g_opt_def_cnt[od.b] == 1 && g_opt_is_const[od.b] != 0 &&
                                       g_opt_cval[od.b] > 0 && g_opt_cval[od.b] <= 64 {
                                        stride = g_opt_cval[od.b]
                                    } else if od.op == IROp.Shl && od.a == iv_v && od.b >= 0 &&
                                              g_opt_def_cnt[od.b] == 1 && g_opt_is_const[od.b] != 0 &&
                                              g_opt_cval[od.b] >= 0 && g_opt_cval[od.b] <= 6 {
                                        stride = 1 << g_opt_cval[od.b]
                                    }
                                }
                                let contig = (stride * iv_step == inst.imm)
                                if stride > 0 && (is_stk || (!is_wr && is_init) || (is_wr && contig) || (!is_wr && saw_side_effect == 0 && contig)) {
                                    g_lp_hoist[k] = (100 + stride) | gflag
                                    if gflag != 0 { has_guarded_hoist = 1 }
                                    meaningful_hoist += 1
                                }
                            }
                            if g_lp_hoist[k] == 0 && g_mem_mode >= 2 {
                                // Kind 6, general form: any address affine in the iv, `E(0) + iv * stride`
                                // (`p[off + i]`, `p[base + i - lag]`, ...). Bit 17 tells the emitter to
                                // rebuild E(0) in the preheader instead of reading base_p off the Add.
                                var am: i64 = 0
                                if opt_aff_coef(start, chk_v, iv_v, iv_def_k, 0, &am) && am > 0 && am <= 64 {
                                    let acontig = (am * iv_step == inst.imm)
                                    if is_stk || (!is_wr && is_init) || (is_wr && acontig) || (!is_wr && saw_side_effect == 0 && acontig) {
                                        g_lp_hoist[k] = (100 + am) | gflag | 131072
                                        if gflag != 0 { has_guarded_hoist = 1 }
                                        meaningful_hoist += 1
                                    }
                                }
                            }
                        }
                    }
                } else if g_mem_mode >= 2 && no_mut_call != 0 && saw_side_effect == 0 && op == IROp.MemCheckRange &&
                          inst.a >= 0 && inst.b >= 0 && g_lp_def[inst.b] == 0 {
                    if g_lp_def[inst.a] == 0 {
                        // Kind 7: Loop-invariant MemCheckRange
                        g_lp_hoist[k] = 7 | gflag
                        if gflag != 0 { has_guarded_hoist = 1 }
                        meaningful_hoist += 1
                    } else if no_early_exit != 0 && iv_v >= 0 && iv_start_c == 0 && iv_step == 1 {
                        // Kind 8: Contiguous linear-in-IV MemCheckRange(base_p + iv * len_v, len_v)
                        let lbase = opt_match_linear_range_base(start, inst.a, inst.b, iv_v)
                        if lbase >= 0 {
                            g_lp_hoist[k] = 8 | gflag
                            if gflag != 0 { has_guarded_hoist = 1 }
                            meaningful_hoist += 1
                        }
                    }
                }
            }
            k += 1
        }

        // Kind 9: If a NullTrap(ptr_v) accompanies a Kind 8 linear MemCheckRange(ptr_v, ...), hoist it as NullTrap(base_p)
        if meaningful_hoist > 0 && g_mem_mode >= 2 && has_strict_chk != 0 {
            var nk: i64 = h + 1
            while nk < be {
                let ni_t = &g_ir[start + nk]
                if g_lp_hoist[nk] == 0 && ni_t.op == IROp.NullTrap && ni_t.a >= 0 && g_lp_def[ni_t.a] != 0 {
                    var mk2: i64 = nk + 1
                    while mk2 < be {
                        if (g_lp_hoist[mk2] & 65535) == 8 && g_ir[start + mk2].a == ni_t.a {
                            let mgf = g_lp_hoist[mk2] & 65536
                            g_lp_hoist[nk] = 9 | mgf
                            if mgf != 0 { has_guarded_hoist = 1 }
                            break
                        }
                        mk2 += 1
                    }
                }
                nk += 1
            }
        }

        if meaningful_hoist == 0 && pure_elims == 0 {
            h += 1
            continue
        }

        if meaningful_hoist == 0 {
            // Pure BoundsTrap elimination in-place
            k = h + 1
            while k < be {
                if g_lp_hoist[k] == 4 {
                    g_ir[start + k].op = IROp.Nop
                    g_ir[start + k].a = -1
                    g_ir[start + k].b = -1
                    g_stat_bounds_elim += 1
                }
                k += 1
            }
            return 1
        }

        // Rebuild IR placing all hoisted instructions immediately BEFORE `Label L_body`!
        let new_start = g_ir_cnt
        k = 0
        while k < h {
            let inst = &g_ir[start + k]
            if inst.op != IROp.Nop {
                let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
                g_ir[ni].aux = inst.aux
                g_ir[ni].sret = inst.sret
                g_ir[ni].line = inst.line
                g_ir[ni].proof = inst.proof
            }
            k += 1
        }
        // Emit hoisted instructions into the 0-trip-guarded preheader right before L_body
        // Pass 0: unguarded hoisted insts; Pass 1: guarded hoisted insts wrapped in `if cond_pre { ... }`
        var gpass: i64 = 0
        while gpass < 2 {
            var l_gskip: i64 = -1
            if gpass == 1 {
                if has_guarded_hoist == 0 { break }
                var ga_v = guard_a
                if guard_a_const >= 0 {
                    ga_v = vc; vc += 1
                    ir_emit(IROp.ConstI, ga_v, -1, -1, guard_a_const, TID_I64)
                }
                let gc_v = vc; vc += 1
                ir_emit(guard_op, gc_v, ga_v, guard_b, 0, TID_BOOL)
                l_gskip = g_funcs[fi].label_count
                g_funcs[fi].label_count += 1
                ir_emit(IROp.BrZ, -1, gc_v, -1, l_gskip, TID_BOOL)
            }
            k = h + 1
            while k < be {
                let raw_hk = g_lp_hoist[k]
                let is_g = (raw_hk >> 16) & 1
                if raw_hk == 0 || is_g != gpass { k += 1; continue }
                let hk = raw_hk & 65535
                if hk == 1 || hk == 2 || hk == 5 || hk == 7 {
                    let inst = &g_ir[start + k]
                    let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
                    g_ir[ni].aux = inst.aux
                    g_ir[ni].sret = inst.sret
                    g_ir[ni].line = inst.line
                    g_ir[ni].proof = inst.proof
                    if hk == 1      { g_stat_licm += 1 }
                    else if hk == 2 { g_stat_null_hoist += 1 }
                    else            { g_stat_memchk_comb += 1 }
                } else if hk == 8 {
                    // Contiguous linear-in-IV MemCheckRange(base_p + iv * len_v, len_v) -> MemCheckRange(base_p, trip * len_v)
                    let inst = &g_ir[start + k]
                    let base_p = g_ir[start + g_opt_def_idx[inst.a]].a
                    var trip_v = bound_v
                    if iv_is_sle {
                        let c1_v = vc; vc += 1
                        trip_v = vc; vc += 1
                        ir_emit(IROp.ConstI, c1_v, -1, -1, 1, TID_I64)
                        ir_emit(IROp.Add, trip_v, bound_v, c1_v, 0, TID_I64)
                    }
                    let ovf = ir_emit(IROp.MulOvfTrap, -1, trip_v, inst.b, inst.line, TID_VOID)
                    g_ir[ovf].aux = 0; g_ir[ovf].line = inst.line
                    let tot_v = vc; vc += 1
                    ir_emit(IROp.Mul, tot_v, trip_v, inst.b, 0, TID_I64)
                    let mr = ir_emit(IROp.MemCheckRange, -1, base_p, tot_v, inst.imm, TID_VOID)
                    g_ir[mr].aux = inst.aux; g_ir[mr].line = inst.line
                    g_stat_memchk_comb += 1
                } else if hk == 9 {
                    // Accompanied NullTrap(base_p + iv * len_v) -> NullTrap(base_p)
                    let inst = &g_ir[start + k]
                    let base_p = g_ir[start + g_opt_def_idx[inst.a]].a
                    let nt = ir_emit(IROp.NullTrap, -1, base_p, -1, inst.imm, TID_VOID)
                    g_ir[nt].line = inst.line
                    g_stat_null_hoist += 1
                } else if hk > 100 {
                    // Hoist contiguous counted loop MemCheck/ProvCheck into 0-trip preheader as [first_addr .. last_addr+elem_sz)
                    let stride = hk - 100
                    let inst = &g_ir[start + k]
                    var chk_v = inst.a
                    if inst.op == IROp.ProvCheck { chk_v = inst.b }
                    var base_p = g_ir[start + g_opt_def_idx[chk_v]].a
                    if (raw_hk & 131072) != 0 {
                        let z_v = vc; vc += 1
                        ir_emit(IROp.ConstI, z_v, -1, -1, 0, TID_I64)
                        base_p = opt_aff_clone0(start, chk_v, iv_v, z_v, &vc)
                    }
                    let elem_sz = inst.imm
                    let is_stk = ((inst.aux >> 29) & 1) != 0
                    let is_wr = ((inst.aux >> 30) & 1) != 0
                    let is_init = (inst.proof & PRF_INIT) != 0
                    if !is_stk && (is_wr || !is_init) && inst.op == IROp.MemCheck &&
                       iv_start_c == 0 && iv_step == 1 && !iv_is_sle && elem_sz == stride {
                        // Clean exact range [base_p, base_p + bound_v * stride) without redundant (bound-1)*stride+stride
                        var tot_v = bound_v
                        if stride > 1 {
                            if (stride & (stride - 1)) == 0 {
                                var sh: i64 = 0
                                var ts = stride
                                while ts > 1 { ts = ts >> 1; sh += 1 }
                                let csh_v = vc; vc += 1
                                tot_v = vc; vc += 1
                                ir_emit(IROp.ConstI, csh_v, -1, -1, sh, TID_I64)
                                ir_emit(IROp.Shl, tot_v, bound_v, csh_v, 0, TID_I64)
                            } else {
                                let cs_v = vc; vc += 1
                                tot_v = vc; vc += 1
                                ir_emit(IROp.ConstI, cs_v, -1, -1, stride, TID_I64)
                                ir_emit(IROp.Mul, tot_v, bound_v, cs_v, 0, TID_I64)
                            }
                        }
                        var rflg: i64 = 2
                        if is_wr { rflg = 1 }
                        let mr = ir_emit(IROp.MemCheckRange, -1, base_p, tot_v, rflg, TID_VOID)
                        g_ir[mr].aux = inst.aux & 536870911; g_ir[mr].line = inst.line
                    } else {
                        var first_addr = base_p
                        if iv_start_c > 0 {
                            let coff = vc; vc += 1
                            first_addr = vc; vc += 1
                            ir_emit(IROp.ConstI, coff, -1, -1, iv_start_c * stride, TID_I64)
                            ir_emit(IROp.Add, first_addr, base_p, coff, 0, TID_PTR_U8)
                        }
                        var last_idx = bound_v
                        if !iv_is_sle {
                            let c1_v = vc; vc += 1
                            last_idx = vc; vc += 1
                            ir_emit(IROp.ConstI, c1_v, -1, -1, 1, TID_I64)
                            ir_emit(IROp.Sub, last_idx, bound_v, c1_v, 0, TID_I64)
                        }
                        if iv_step > 1 {
                            let cm_v = vc; vc += 1
                            let al_idx = vc; vc += 1
                            ir_emit(IROp.ConstI, cm_v, -1, -1, -iv_step, TID_I64)
                            ir_emit(IROp.And, al_idx, last_idx, cm_v, 0, TID_I64)
                            last_idx = al_idx
                        }
                        var last_off = last_idx
                        if stride > 1 {
                            let cs_v = vc; vc += 1
                            last_off = vc; vc += 1
                            ir_emit(IROp.ConstI, cs_v, -1, -1, stride, TID_I64)
                            ir_emit(IROp.Mul, last_off, last_idx, cs_v, 0, TID_I64)
                        }
                        let last_addr = vc; vc += 1
                        ir_emit(IROp.Add, last_addr, base_p, last_off, 0, TID_PTR_U8)
                        if !is_stk && (is_wr || !is_init) {
                            let delta = elem_sz - iv_start_c * stride
                            var tot_v = last_off
                            if delta != 0 {
                                let cd_v = vc; vc += 1
                                tot_v = vc; vc += 1
                                ir_emit(IROp.ConstI, cd_v, -1, -1, delta, TID_I64)
                                ir_emit(IROp.Add, tot_v, last_off, cd_v, 0, TID_I64)
                            }
                            var rflg: i64 = 2
                            if is_wr { rflg = 1 }
                            let mr = ir_emit(IROp.MemCheckRange, -1, first_addr, tot_v, rflg, TID_VOID)
                            g_ir[mr].aux = inst.aux & 536870911; g_ir[mr].line = inst.line
                            if inst.op == IROp.ProvCheck {
                                let p1 = ir_emit(IROp.ProvCheck, -1, inst.a, first_addr, elem_sz, TID_VOID)
                                g_ir[p1].aux = inst.aux; g_ir[p1].sret = inst.sret; g_ir[p1].line = inst.line; g_ir[p1].proof = inst.proof
                                let p2 = ir_emit(IROp.ProvCheck, -1, inst.a, last_addr, elem_sz, TID_VOID)
                                g_ir[p2].aux = inst.aux; g_ir[p2].sret = inst.sret; g_ir[p2].line = inst.line; g_ir[p2].proof = inst.proof
                            }
                        } else if inst.op == IROp.ProvCheck {
                            let p1 = ir_emit(IROp.ProvCheck, -1, inst.a, first_addr, elem_sz, TID_VOID)
                            g_ir[p1].aux = inst.aux; g_ir[p1].sret = inst.sret; g_ir[p1].line = inst.line; g_ir[p1].proof = inst.proof
                            let p2 = ir_emit(IROp.ProvCheck, -1, inst.a, last_addr, elem_sz, TID_VOID)
                            g_ir[p2].aux = inst.aux; g_ir[p2].sret = inst.sret; g_ir[p2].line = inst.line; g_ir[p2].proof = inst.proof
                        } else {
                            let m1 = ir_emit(IROp.MemCheck, -1, first_addr, -1, elem_sz, TID_VOID)
                            g_ir[m1].aux = inst.aux; g_ir[m1].sret = inst.sret; g_ir[m1].line = inst.line; g_ir[m1].proof = inst.proof
                            let p2 = ir_emit(IROp.ProvCheck, -1, first_addr, last_addr, elem_sz, TID_VOID)
                            g_ir[p2].aux = inst.aux; g_ir[p2].sret = inst.sret; g_ir[p2].line = inst.line; g_ir[p2].proof = inst.proof
                        }
                    }
                    g_stat_memchk_comb += 1
                } else if hk == 3 {
                    let inst = &g_ir[start + k]
                    var last_v = bound_v
                    if !iv_is_sle {
                        let c1_v = vc; vc += 1
                        last_v = vc; vc += 1
                        ir_emit(IROp.ConstI, c1_v, -1, -1, 1, TID_I64)
                        ir_emit(IROp.Sub, last_v, bound_v, c1_v, 0, TID_I64)
                    }
                    let bt = ir_emit(IROp.BoundsTrap, -1, last_v, inst.b, inst.imm, TID_VOID)
                    g_ir[bt].line = inst.line
                    g_stat_bounds_hoist += 1
                } else if hk == 4 {
                    g_stat_bounds_elim += 1
                }
                k += 1
            }
            if l_gskip >= 0 {
                ir_emit(IROp.Label, l_gskip, -1, -1, 0, TID_VOID)
            }
            gpass += 1
        }
        // Emit L_body + loop body (skipping hoisted/eliminated insts) + tail
        k = h
        while k < cnt {
            if g_lp_hoist[k] == 0 {
                let inst = &g_ir[start + k]
                if inst.op != IROp.Nop {
                    let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
                    g_ir[ni].aux = inst.aux
                    g_ir[ni].sret = inst.sret
                    g_ir[ni].line = inst.line
                    g_ir[ni].proof = inst.proof
                }
            }
            k += 1
        }

        g_funcs[fi].ir_start = new_start
        g_funcs[fi].ir_count = g_ir_cnt - new_start
        g_funcs[fi].vreg_count = vc
        return 1
    }
    return 0
}

// --- Range-Covered MemCheck Elimination (--memory=strict and stricter) ---
// The hoister above turns the first access of a counted loop into one MemCheckRange(base, len) in the loop
// preheader, but leaves every access it cannot move: a read that follows a store, a second access to the same
// element, or anything under an `if` in the body. Each of those stays a per-iteration MemCheck although the
// preheader has already established the facts it tests.
//
// A MemCheckRange with flags 1 (write) or 2 (strict read) that passed proves that [base, base + len) lies
// inside one live object, and leaves every byte of it initialized (flag 1 marks them, flag 2 verified them).
// Only a free, realloc or region reset can undo that, and all of those are calls. So in a loop with no call,
// atomic or stack-registry operation, a MemCheck(base + off, sz) with 0 <= off and off + sz <= len cannot
// trap and has no effect, whether it is a read or a write, and is removed here.
//
// `off` is evaluated structurally as m * iv + k over 64-bit Add / Sub-const / Shl-const / Mul-const, with the
// counted loop's iv in [start, last]. A conditional branch on `iv < C` (or <=, >, >=) narrows that interval
// for the instructions it falls through to, up to the next label: this is what covers the `a[i + 1]` under
// `if i < 15` of a carry chain. `len` is either a constant, or `bound * S` for the loop's own bound when the
// 0-trip guard `start < bound` is in place (then m <= S and k + sz <= S suffice).
fn opt_rc_kills(inst: *IRInst) -> bool {
    let op = inst.op
    return op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall || op == IROp.Asm ||
           (op >= IROp.AtomicLoad && op <= IROp.AtomicFence) ||
           (op > IROp.MemCheckRange && op <= IROp.RaceCheck)
}

// Constant value of v (ConstI, or Shl / Mul / Add of constants), else false
fn opt_rc_const(start: i64, v: i64, depth: i64, out: *i64) -> bool {
    if v < 0 || depth > 4 || g_opt_def_cnt[v] != 1 { return false }
    if g_opt_is_const[v] != 0 {
        *out = g_opt_cval[v]
        return g_opt_cval[v] >= 0 && g_opt_cval[v] <= 1099511627776
    }
    let dk = g_opt_def_idx[v]
    if dk < 0 { return false }
    let d = &g_ir[start + dk]
    if d.op != IROp.Shl && d.op != IROp.Mul && d.op != IROp.Add { return false }
    var x: i64 = 0
    var y: i64 = 0
    if !opt_rc_const(start, d.a, depth + 1, &x) || !opt_rc_const(start, d.b, depth + 1, &y) { return false }
    var r: i64 = x + y
    if d.op == IROp.Shl {
        if y > 20 { return false }
        r = x << y
    } else if d.op == IROp.Mul {
        if x > 1048576 || y > 1048576 { return false }
        r = x * y
    }
    *out = r
    return r >= 0 && r <= 1099511627776
}

// Integer v as m * iv + k (m >= 0). user_k is the index of the instruction that reads v: the iv itself
// only counts when it is read inside the loop before its increment (h < user_k < iv_def_k).
fn opt_rc_int_lin(start: i64, v: i64, user_k: i64, iv_v: i64, h: i64, iv_def_k: i64, depth: i64, out_m: *i64, out_k: *i64) -> bool {
    if v < 0 || depth > 6 { return false }
    if v == iv_v {
        if user_k <= h || user_k >= iv_def_k { return false }
        *out_m = 1
        *out_k = 0
        return true
    }
    if g_opt_def_cnt[v] != 1 { return false }
    if g_opt_is_const[v] != 0 {
        let c = g_opt_cval[v]
        if c < -1073741824 || c > 1073741824 { return false }
        *out_m = 0
        *out_k = c
        return true
    }
    let dk = g_opt_def_idx[v]
    if dk < 0 { return false }
    let d = &g_ir[start + dk]
    if d.op == IROp.Mov { return opt_rc_int_lin(start, d.a, dk, iv_v, h, iv_def_k, depth + 1, out_m, out_k) }
    // Narrow arithmetic can wrap inside the interval: only 64-bit integer math is linear here
    if d.tid != TID_I64 && d.tid != TID_U64 { return false }
    var m1: i64 = 0
    var k1: i64 = 0
    if d.op == IROp.Add || d.op == IROp.Sub {
        var m2: i64 = 0
        var k2: i64 = 0
        if !opt_rc_int_lin(start, d.a, dk, iv_v, h, iv_def_k, depth + 1, &m1, &k1) { return false }
        if !opt_rc_int_lin(start, d.b, dk, iv_v, h, iv_def_k, depth + 1, &m2, &k2) { return false }
        if d.op == IROp.Sub {
            if m2 != 0 { return false }
            k2 = -k2
        }
        m1 += m2
        k1 += k2
    } else if d.op == IROp.Shl || d.op == IROp.Mul {
        if d.b < 0 || g_opt_def_cnt[d.b] != 1 || g_opt_is_const[d.b] == 0 { return false }
        var sc = g_opt_cval[d.b]
        if d.op == IROp.Shl {
            if sc < 0 || sc > 16 { return false }
            sc = 1 << sc
        } else if sc < 0 || sc > 65536 {
            return false
        }
        if !opt_rc_int_lin(start, d.a, dk, iv_v, h, iv_def_k, depth + 1, &m1, &k1) { return false }
        m1 *= sc
        k1 *= sc
    } else {
        return false
    }
    if m1 < 0 || m1 > 1073741824 || k1 < -1073741824 || k1 > 1073741824 { return false }
    *out_m = m1
    *out_k = k1
    return true
}

// Pointer v as base + m * iv + k
fn opt_rc_ptr_lin(start: i64, v: i64, base: i64, iv_v: i64, h: i64, iv_def_k: i64, depth: i64, out_m: *i64, out_k: *i64) -> bool {
    if v < 0 || depth > 6 { return false }
    if v == base {
        *out_m = 0
        *out_k = 0
        return true
    }
    if g_opt_def_cnt[v] != 1 { return false }
    let dk = g_opt_def_idx[v]
    if dk < 0 { return false }
    let d = &g_ir[start + dk]
    if d.op == IROp.Mov { return opt_rc_ptr_lin(start, d.a, base, iv_v, h, iv_def_k, depth + 1, out_m, out_k) }
    if d.op != IROp.Add || d.a < 0 || d.b < 0 || !type_is_ptr(d.tid) { return false }
    var m1: i64 = 0
    var k1: i64 = 0
    var m2: i64 = 0
    var k2: i64 = 0
    if opt_rc_ptr_lin(start, d.a, base, iv_v, h, iv_def_k, depth + 1, &m1, &k1) {
        if !opt_rc_int_lin(start, d.b, dk, iv_v, h, iv_def_k, depth + 1, &m2, &k2) { return false }
    } else if opt_rc_ptr_lin(start, d.b, base, iv_v, h, iv_def_k, depth + 1, &m1, &k1) {
        if !opt_rc_int_lin(start, d.a, dk, iv_v, h, iv_def_k, depth + 1, &m2, &k2) { return false }
    } else {
        return false
    }
    m1 += m2
    k1 += k2
    if m1 < 0 || m1 > 1073741824 || k1 < -1073741824 || k1 > 1073741824 { return false }
    *out_m = m1
    *out_k = k1
    return true
}

@inline(never)
fn opt_range_cover_fn(fi: i64) -> i64 {
    if g_mem_mode < 2 || g_funcs[fi].is_runtime_fn != 0 { return 0 }
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    let vc    = g_funcs[fi].vreg_count
    if cnt <= 4 || cnt > 2500 { return 0 }
    var has_mr: bool = false
    var has_mc: bool = false
    var k: i64 = 0
    while k < cnt {
        let op = g_ir[start + k].op
        if op == IROp.MemCheckRange { has_mr = true }
        else if op == IROp.MemCheck { has_mc = true }
        k += 1
    }
    if !has_mr || !has_mc { return 0 }
    opt_ensure_vreg_cap(vc + 16)
    count_defs_and_uses(fi)

    var changed: i64 = 0
    var h: i64 = 0
    while h < cnt {
        if g_ir[start + h].op != IROp.Label { h += 1; continue }
        let l_body = g_ir[start + h].dst

        // Same loop shape as opt_licm_and_checks_once: entered by fall-through, one backedge, single entry
        var prev_i = h - 1
        while prev_i >= 0 && g_ir[start + prev_i].op == IROp.Nop { prev_i -= 1 }
        if prev_i < 0 { h += 1; continue }
        let pop = g_ir[start + prev_i].op
        if pop == IROp.Jmp || pop == IROp.Ret { h += 1; continue }
        var be: i64 = -1
        var tgt_cnt: i64 = 0
        k = 0
        while k < cnt {
            let op = g_ir[start + k].op
            if (op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ) && g_ir[start + k].imm == l_body {
                tgt_cnt += 1
                if k > h { be = k }
            }
            k += 1
        }
        if tgt_cnt != 1 || be <= h + 1 { h += 1; continue }
        var clean: bool = true
        k = 0
        while k < cnt {
            if k < h || k > be {
                let op = g_ir[start + k].op
                if op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ {
                    let tgt = g_ir[start + k].imm
                    var m = h + 1
                    while m <= be {
                        if g_ir[start + m].op == IROp.Label && g_ir[start + m].dst == tgt { clean = false; break }
                        m += 1
                    }
                }
            }
            if !clean { break }
            k += 1
        }
        if !clean { h += 1; continue }

        // The body must hold a MemCheck and nothing that can free, reallocate or retire memory
        var v: i64 = 0
        while v < vc { g_lp_def[v] = 0; v += 1 }
        var body_ok: bool = true
        var n_mc: i64 = 0
        var last_lbl_k: i64 = h
        k = h
        while k <= be {
            let inst = &g_ir[start + k]
            if inst_has_vreg_dst(inst.op) && inst.dst >= 0 { g_lp_def[inst.dst] = 1 }
            if k > h && k < be {
                if inst.op == IROp.Label { last_lbl_k = k }
                if inst.op == IROp.MemCheck { n_mc += 1 }
                if opt_rc_kills(inst) { body_ok = false; break }
            }
            k += 1
        }
        if !body_ok || n_mc == 0 { h += 1; continue }

        // Covering range checks: the straight-line run that ends at the loop label dominates the whole body
        var r_base: [8]i64
        var r_len: [8]i64      // constant length, or -1
        var r_sym: [8]i64      // vreg n when the length is n * r_scale
        var r_scale: [8]i64
        var rn: i64 = 0
        var guard_k: i64 = -1
        k = h - 1
        while k >= 0 {
            let inst = &g_ir[start + k]
            let op = inst.op
            if op == IROp.Nop { k -= 1; continue }
            if op == IROp.MemCheckRange {
                let fl = inst.imm & 15
                if rn < 8 && inst.a >= 0 && g_lp_def[inst.a] == 0 && g_opt_def_cnt[inst.a] <= 1 && (fl == 1 || fl == 2) {
                    var lc: i64 = -1
                    var sym: i64 = -1
                    var scale: i64 = 0
                    if inst.b < 0 {
                        lc = inst.imm >> 4     // constant-length form: imm = (len << 4) | flags
                    } else if inst.imm == fl {
                        if !opt_rc_const(start, inst.b, 0, &lc) {
                            // n * S: opt_extract_scale returns S and writes n through its out pointer
                            lc = -1
                            scale = opt_extract_scale(start, inst.b, &sym)
                        }
                    }
                    if lc > 0 || (sym >= 0 && scale > 0) {
                        r_base[rn] = inst.a
                        r_len[rn] = lc
                        r_sym[rn] = sym
                        r_scale[rn] = scale
                        rn += 1
                    }
                }
                k -= 1
                continue
            }
            if op == IROp.BrZ { guard_k = k; break }
            if op == IROp.Label || op == IROp.Jmp || op == IROp.BrNZ || op == IROp.Ret || opt_rc_kills(inst) { break }
            k -= 1
        }
        if rn == 0 { h += 1; continue }

        // Counted iv: `iv += step` once per iteration, then BrNZ(iv < bound) or (iv <= bound) back to the label
        var iv_v: i64 = -1
        var bound_v: i64 = -1
        var iv_start_c: i64 = -1
        var iv_is_sle: bool = false
        var iv_def_k: i64 = -1
        var iv_init_k: i64 = -1
        if g_ir[start + be].op == IROp.BrNZ {
            let cond_v = g_ir[start + be].a
            if cond_v >= 0 && g_opt_def_cnt[cond_v] == 1 {
                let cdi = g_opt_def_idx[cond_v]
                if cdi > h && cdi < be && (g_ir[start + cdi].op == IROp.SLt || g_ir[start + cdi].op == IROp.SLe) {
                    let cand_iv = g_ir[start + cdi].a
                    let cand_bd = g_ir[start + cdi].b
                    if cand_iv >= 0 && cand_bd >= 0 && g_lp_def[cand_bd] == 0 {
                        var in_defs: i64 = 0
                        var c_step: i64 = 0
                        var cand_def_k: i64 = -1
                        var out_ok: bool = true
                        var m: i64 = 0
                        while m < cnt {
                            let mi = &g_ir[start + m]
                            if inst_has_vreg_dst(mi.op) && mi.dst == cand_iv {
                                if m >= h && m <= be {
                                    in_defs += 1
                                    cand_def_k = m
                                    if mi.op == IROp.Add && mi.a == cand_iv && mi.b >= 0 &&
                                       g_opt_def_cnt[mi.b] == 1 && g_opt_is_const[mi.b] != 0 &&
                                       g_opt_cval[mi.b] >= 1 && g_opt_cval[mi.b] <= 64 {
                                        c_step = g_opt_cval[mi.b]
                                    }
                                } else if m > be || opt_nonneg_const_init(mi) < 0 {
                                    out_ok = false
                                }
                            }
                            m += 1
                        }
                        // The compare must see the incremented value, and the increment must run every iteration.
                        // The constant init must reach the loop label in a straight line (no label in between),
                        // so that every entry into the loop starts from exactly that value.
                        if in_defs == 1 && c_step > 0 && out_ok && cand_def_k < cdi && cand_def_k > last_lbl_k {
                            var dk = h - 1
                            while dk >= 0 {
                                let di = &g_ir[start + dk]
                                if inst_has_vreg_dst(di.op) && di.dst == cand_iv {
                                    iv_start_c = opt_nonneg_const_init(di)
                                    iv_init_k = dk
                                    break
                                }
                                if di.op == IROp.Label || di.op == IROp.Jmp || di.op == IROp.Ret { break }
                                dk -= 1
                            }
                            if iv_start_c >= 0 && iv_start_c <= 1073741824 {
                                iv_v = cand_iv
                                bound_v = cand_bd
                                iv_is_sle = (g_ir[start + cdi].op == IROp.SLe)
                                iv_def_k = cand_def_k
                            }
                        }
                    }
                }
            }
        }

        // iv interval over the body: the first iteration runs with iv == start whatever the bound is, and
        // every later one passed the backedge test
        var iv_lo0: i64 = 0
        var iv_hi0: i64 = 0
        var hi_fin0: bool = false
        var sym_ok: bool = false
        if iv_v >= 0 {
            iv_lo0 = iv_start_c
            if g_opt_def_cnt[bound_v] == 1 && g_opt_is_const[bound_v] != 0 {
                var last = g_opt_cval[bound_v]
                if !iv_is_sle { last -= 1 }
                if last >= -1073741824 && last <= 1073741824 {
                    iv_hi0 = last
                    if iv_hi0 < iv_start_c { iv_hi0 = iv_start_c }
                    hi_fin0 = true
                }
            } else if !iv_is_sle && guard_k >= 0 && g_opt_def_cnt[bound_v] == 1 {
                // Symbolic bound n: needs the 0-trip guard `start < n` so that n >= 1 and iv <= n - 1 throughout.
                // The guard compares a constant equal to the start value, or the iv itself once it holds it.
                let gv = g_ir[start + guard_k].a
                if gv >= 0 && g_opt_def_cnt[gv] == 1 && g_opt_def_idx[gv] >= 0 {
                    let gdk = g_opt_def_idx[gv]
                    let gc = &g_ir[start + gdk]
                    if gc.op == IROp.SLt && gc.b == bound_v && gc.a >= 0 {
                        if gc.a == iv_v {
                            sym_ok = (gdk > iv_init_k && gdk < guard_k)
                        } else if g_opt_def_cnt[gc.a] == 1 && g_opt_is_const[gc.a] != 0 && g_opt_cval[gc.a] == iv_start_c {
                            sym_ok = true
                        }
                    }
                }
            }
        }

        var cur_lo = iv_lo0
        var cur_hi = iv_hi0
        var cur_fin = hi_fin0
        k = h + 1
        while k < be {
            let inst = &g_ir[start + k]
            let op = inst.op
            if op == IROp.Label {
                cur_lo = iv_lo0
                cur_hi = iv_hi0
                cur_fin = hi_fin0
            } else if (op == IROp.BrZ || op == IROp.BrNZ) && iv_v >= 0 && k < iv_def_k &&
                      inst.a >= 0 && g_opt_def_cnt[inst.a] == 1 && g_opt_def_idx[inst.a] > h && g_opt_def_idx[inst.a] < k {
                // Falling through BrZ means the condition held; falling through BrNZ means it did not
                let c = &g_ir[start + g_opt_def_idx[inst.a]]
                if c.op >= IROp.SLt && c.op <= IROp.SGe && c.a == iv_v && c.b >= 0 && g_opt_def_cnt[c.b] == 1 &&
                   g_opt_is_const[c.b] != 0 && g_opt_cval[c.b] >= -1073741824 && g_opt_cval[c.b] <= 1073741824 {
                    let cv = g_opt_cval[c.b]
                    let holds = (op == IROp.BrZ)
                    var new_hi: i64 = 4611686018427387904
                    var new_lo: i64 = -4611686018427387904
                    if c.op == IROp.SLt      { if holds { new_hi = cv - 1 } else { new_lo = cv } }
                    else if c.op == IROp.SLe { if holds { new_hi = cv } else { new_lo = cv + 1 } }
                    else if c.op == IROp.SGt { if holds { new_lo = cv + 1 } else { new_hi = cv } }
                    else                     { if holds { new_lo = cv } else { new_hi = cv - 1 } }
                    if new_lo > cur_lo { cur_lo = new_lo }
                    if new_hi < 4611686018427387904 && (!cur_fin || new_hi < cur_hi) { cur_hi = new_hi; cur_fin = true }
                }
            } else if op == IROp.MemCheck && inst.a >= 0 && inst.imm > 0 && ((inst.aux >> 29) & 1) == 0 {
                let sz = inst.imm
                var ri: i64 = 0
                while ri < rn {
                    var m: i64 = 0
                    var kk: i64 = 0
                    if opt_rc_ptr_lin(start, inst.a, r_base[ri], iv_v, h, iv_def_k, 0, &m, &kk) {
                        var covered: bool = false
                        if r_len[ri] > 0 {
                            if m == 0 {
                                covered = (kk >= 0 && kk + sz <= r_len[ri])
                            } else if cur_fin && cur_lo <= cur_hi {
                                covered = (m * cur_lo + kk >= 0 && m * cur_hi + kk + sz <= r_len[ri])
                            }
                        } else if sym_ok && r_sym[ri] == bound_v {
                            covered = (m <= r_scale[ri] && kk + sz <= r_scale[ri] && m * cur_lo + kk >= 0)
                        }
                        if covered {
                            inst.op = IROp.Nop
                            inst.a = -1
                            inst.b = -1
                            changed += 1
                            g_stat_memchk_comb += 1
                            break
                        }
                    }
                    ri += 1
                }
            }
            k += 1
        }
        h += 1
    }
    return changed
}

// --- Non-Trapping Speculative Loop Versioning for Masked/Bounded Table Reads ---
// For small single-BB call-free loops reading `base_p[(x & M) * stride]` (or u8-indexed),
// guards a check-free fast loop behind `__ficsh_rt_try_range(base_p, M * stride + elem_sz, 2)`
// while preserving the exact checked fallback loop (0 false traps, 0 missed traps, works on export fn).
@inline(never)
fn opt_spec_masked_check_once(fi: i64) -> i64 {
    if g_mem_mode < 2 || g_rt_fn_try_range < 0 || g_funcs[fi].is_runtime_fn != 0 { return 0 }
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    var vc    = g_funcs[fi].vreg_count
    let lcnt  = g_funcs[fi].label_count
    if cnt <= 4 || cnt > 2500 { return 0 }
    opt_ensure_vreg_cap(vc + 64)
    opt_ensure_hoist_cap(cnt)
    opt_ensure_lbl_cap(lcnt + 16)

    count_defs_and_uses(fi)

    var h: i64 = 0
    while h < cnt {
        if g_ir[start + h].op != IROp.Label { h += 1; continue }
        let l_body = g_ir[start + h].dst
        if l_body < 0 || l_body >= g_opt_lbl_cap || g_lp_done[l_body] != 0 { h += 1; continue }

        // Must fall through into l_body from a preceding 0-trip guard
        var prev_i = h - 1
        while prev_i >= 0 && g_ir[start + prev_i].op == IROp.Nop { prev_i -= 1 }
        if prev_i < 0 { h += 1; continue }
        let pop = g_ir[start + prev_i].op
        if pop == IROp.Jmp || pop == IROp.Ret { h += 1; continue }

        // Find unique backedge to l_body
        var be: i64 = -1
        var tgt_cnt: i64 = 0
        var k: i64 = 0
        while k < cnt {
            let op = g_ir[start + k].op
            if (op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ) && g_ir[start + k].imm == l_body {
                tgt_cnt += 1
                if k > h { be = k }
            }
            k += 1
        }
        if tgt_cnt != 1 || be <= h + 1 || be - h > 48 || g_ir[start + be].op != IROp.BrNZ { h += 1; continue }

        // Require single-BB call/atomic-free loop body
        var v: i64 = 0
        while v < vc { g_lp_def[v] = 0; v += 1 }
        var ok_body: bool = true
        k = h
        while k <= be {
            let inst = &g_ir[start + k]
            let op = inst.op
            if inst_has_vreg_dst(op) && inst.dst >= 0 { g_lp_def[inst.dst] = 1 }
            if k > h && k < be {
                if op == IROp.Label || op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ || op == IROp.Ret ||
                   op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall || op == IROp.Asm ||
                   (op >= IROp.AddOvfTrap && op <= IROp.ShlOvfTrap) ||
                   (op >= IROp.AtomicLoad && op <= IROp.AtomicFence) ||
                   (op >= IROp.MemCheckRange && op <= IROp.RaceCheck) {
                    ok_body = false
                    break
                }
            }
            k += 1
        }
        if !ok_body { h += 1; continue }

        // Find masked/bounded read MemCheck/ProvCheck instructions inside (h..be)
        k = h + 1
        while k < be { g_lp_hoist[k] = 0; k += 1 }
        var tbl_base: [4]i64
        var tbl_bytes: [4]i64
        var tbl_cnt: i64 = 0
        var matched_mc: i64 = 0

        k = h + 1
        while k < be {
            let inst = &g_ir[start + k]
            let op = inst.op
            if (op == IROp.MemCheck || op == IROp.ProvCheck) &&
               ((inst.aux >> 30) & 1) == 0 && ((inst.aux >> 29) & 1) == 0 && inst.imm > 0 {
                var chk_v = inst.a
                var pb_v: i64 = -1
                if op == IROp.ProvCheck {
                    chk_v = inst.b
                    pb_v = inst.a
                }
                if chk_v >= 0 && g_lp_def[chk_v] != 0 && g_opt_def_cnt[chk_v] == 1 {
                    let ad = &g_ir[start + g_opt_def_idx[chk_v]]
                    if ad.op == IROp.Add && ad.a >= 0 && ad.b >= 0 && g_lp_def[ad.a] == 0 &&
                       (pb_v < 0 || pb_v == ad.a) {
                        let base_p = ad.a
                        var idx_v = ad.b
                        let stride = opt_extract_scale(start, ad.b, &idx_v)
                        var max_idx: i64 = -1
                        if idx_v >= 0 && g_opt_def_cnt[idx_v] == 1 {
                            var iv_d = &g_ir[start + g_opt_def_idx[idx_v]]
                            if iv_d.op == IROp.Cast && iv_d.a >= 0 {
                                if iv_d.imm == TID_U8 {
                                    max_idx = 255
                                } else if g_opt_def_cnt[iv_d.a] == 1 {
                                    iv_d = &g_ir[start + g_opt_def_idx[iv_d.a]]
                                }
                            }
                            if max_idx < 0 && iv_d.op == IROp.And && iv_d.a >= 0 && iv_d.b >= 0 {
                                if g_opt_def_cnt[iv_d.b] == 1 && g_opt_is_const[iv_d.b] != 0 {
                                    let mv = g_opt_cval[iv_d.b]
                                    if mv > 0 && mv <= 65535 { max_idx = mv }
                                } else if g_opt_def_cnt[iv_d.a] == 1 && g_opt_is_const[iv_d.a] != 0 {
                                    let mv = g_opt_cval[iv_d.a]
                                    if mv > 0 && mv <= 65535 { max_idx = mv }
                                }
                            }
                        }
                        if max_idx > 0 {
                            let req_b = max_idx * stride + inst.imm
                            if req_b > 0 && req_b <= 262144 {
                                var found_t: i64 = -1
                                var ti: i64 = 0
                                while ti < tbl_cnt {
                                    if tbl_base[ti] == base_p { found_t = ti; break }
                                    ti += 1
                                }
                                if found_t >= 0 {
                                    if req_b > tbl_bytes[found_t] { tbl_bytes[found_t] = req_b }
                                    g_lp_hoist[k] = 1
                                    matched_mc += 1
                                } else if tbl_cnt < 4 {
                                    tbl_base[tbl_cnt] = base_p
                                    tbl_bytes[tbl_cnt] = req_b
                                    tbl_cnt += 1
                                    g_lp_hoist[k] = 1
                                    matched_mc += 1
                                }
                            }
                        }
                    }
                }
            }
            k += 1
        }

        if matched_mc == 0 || tbl_cnt == 0 { h += 1; continue }

        // Mark original loop header done so we never re-version it
        g_lp_done[l_body] = 1

        // Build vreg remap for purely loop-internal temps so DCE/addr-fold cleans dead address math in fast loop
        v = 0
        while v < vc { g_mc_off[v] = 0; g_mc_base[v] = v; v += 1 }
        k = 0
        while k < cnt {
            if k < h || k > be {
                let inst = &g_ir[start + k]
                if inst.op != IROp.Nop {
                    if inst_has_vreg_dst(inst.op) && inst.dst >= 0 { g_mc_off[inst.dst] = 1 }
                    if inst.a >= 0 { g_mc_off[inst.a] = 1 }
                    if inst.b >= 0 { g_mc_off[inst.b] = 1 }
                    if inst.sret >= 0 { g_mc_off[inst.sret] = 1 }
                    if inst_uses_aux_vreg(inst) && inst.aux >= 0 { g_mc_off[inst.aux] = 1 }
                }
            }
            k += 1
        }
        var old_vc = vc
        v = 0
        while v < old_vc {
            if g_lp_def[v] != 0 && g_mc_off[v] == 0 {
                g_mc_base[v] = vc
                vc += 1
            }
            v += 1
        }

        let l_fast = lcnt
        let l_done = lcnt + 1
        g_funcs[fi].label_count = lcnt + 2
        opt_ensure_lbl_cap(lcnt + 16)
        g_lp_done[l_fast] = 1

        let new_start = g_ir_cnt
        // 1. Prefix [0 .. h-1]
        k = 0
        while k < h {
            let inst = &g_ir[start + k]
            if inst.op != IROp.Nop {
                let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
                g_ir[ni].aux = inst.aux; g_ir[ni].sret = inst.sret; g_ir[ni].line = inst.line; g_ir[ni].proof = inst.proof
            }
            k += 1
        }
        // 2. Non-trapping preheader checks -> fall back to checked slow loop l_body if any fails
        var ti: i64 = 0
        while ti < tbl_cnt {
            let sz_v = vc; vc += 1
            let fl_v = vc; vc += 1
            let ok_v = vc; vc += 1
            ir_emit(IROp.ConstI, sz_v, -1, -1, tbl_bytes[ti], TID_I64)
            ir_emit(IROp.ConstI, fl_v, -1, -1, 2, TID_I64)
            ir_emit(IROp.Arg, -1, tbl_base[ti], -1, 0, TID_PTR_U8)
            ir_emit(IROp.Arg, -1, sz_v, -1, 1, TID_I64)
            ir_emit(IROp.Arg, -1, fl_v, -1, 2, TID_I64)
            let ci = ir_emit(IROp.Call, ok_v, -1, -1, g_rt_fn_try_range, TID_I64)
            g_ir[ci].aux = 3
            ir_emit(IROp.BrZ, -1, ok_v, -1, l_body, TID_I64)
            ti += 1
        }
        // 3. Fast check-free loop [l_fast]
        ir_emit(IROp.Label, l_fast, -1, -1, 0, TID_VOID)
        k = h + 1
        while k < be {
            if g_lp_hoist[k] == 0 {
                let inst = &g_ir[start + k]
                if inst.op != IROp.Nop {
                    var nd = inst.dst
                    if inst_has_vreg_dst(inst.op) && nd >= 0 { nd = g_mc_base[nd] }
                    var na = inst.a; if na >= 0 { na = g_mc_base[na] }
                    var nb = inst.b; if nb >= 0 { nb = g_mc_base[nb] }
                    let ni = ir_emit(inst.op, nd, na, nb, inst.imm, inst.tid)
                    var naux = inst.aux
                    if inst_uses_aux_vreg(inst) && naux >= 0 { naux = g_mc_base[naux] }
                    var nsret = inst.sret
                    if nsret >= 0 { nsret = g_mc_base[nsret] }
                    g_ir[ni].aux = naux; g_ir[ni].sret = nsret; g_ir[ni].line = inst.line; g_ir[ni].proof = inst.proof
                }
            }
            k += 1
        }
        let bei = &g_ir[start + be]
        var bea = bei.a; if bea >= 0 { bea = g_mc_base[bea] }
        let nbe = ir_emit(bei.op, -1, bea, -1, l_fast, bei.tid)
        g_ir[nbe].line = bei.line
        ir_emit(IROp.Jmp, -1, -1, -1, l_done, TID_VOID)
        // 4. Original slow checked loop [h .. be] + l_done + tail [be+1 .. cnt-1]
        k = h
        while k <= be {
            let inst = &g_ir[start + k]
            if inst.op != IROp.Nop {
                let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
                g_ir[ni].aux = inst.aux; g_ir[ni].sret = inst.sret; g_ir[ni].line = inst.line; g_ir[ni].proof = inst.proof
            }
            k += 1
        }
        ir_emit(IROp.Label, l_done, -1, -1, 0, TID_VOID)
        k = be + 1
        while k < cnt {
            let inst = &g_ir[start + k]
            if inst.op != IROp.Nop {
                let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
                g_ir[ni].aux = inst.aux; g_ir[ni].sret = inst.sret; g_ir[ni].line = inst.line; g_ir[ni].proof = inst.proof
            }
            k += 1
        }

        g_funcs[fi].ir_start = new_start
        g_funcs[fi].ir_count = g_ir_cnt - new_start
        g_funcs[fi].vreg_count = vc
        g_stat_memchk_comb += matched_mc
        return 1
    }
    return 0
}

// --- Architecture-Independent Constant Division and Modulo Lowering ---
// Exact 64-bit Granlund-Montgomery / Hacker's Delight magic multiplier computation
fn compute_magicu64(d: u64, out_shift: *i64, out_add: *i64) -> u64 {
    let two63: u64 = (1 as u64) << 63
    let mask: u64 = (0 as u64) - (1 as u64)
    let rem_2_64: u64 = ((mask % d) + (1 as u64)) % d
    let nc: u64 = mask - rem_2_64
    var p: i64 = 63
    var q1: u64 = two63 / nc
    var r1: u64 = two63 - q1 * nc
    var q2: u64 = (two63 - (1 as u64)) / d
    var r2: u64 = (two63 - (1 as u64)) - q2 * d
    var add: i64 = 0
    while true {
        p += 1
        if r1 >= nc - r1 {
            q1 = q1 + q1 + (1 as u64)
            r1 = r1 + r1 - nc
        } else {
            q1 = q1 + q1
            r1 = r1 + r1
        }
        if r2 + (1 as u64) >= d - r2 {
            if q2 >= two63 - (1 as u64) { add = 1 }
            q2 = q2 + q2 + (1 as u64)
            r2 = r2 + r2 + (1 as u64) - d
        } else {
            if q2 >= two63 { add = 1 }
            q2 = q2 + q2
            r2 = r2 + r2 + (1 as u64)
        }
        let delta: u64 = d - (1 as u64) - r2
        if p >= 128 { break }
        if !(p < 64 || q1 < delta || (q1 == delta && r1 == (0 as u64))) { break }
    }
    out_shift[0] = p - 64
    out_add[0] = add
    return q2 + (1 as u64)
}

fn compute_magics64(d: i64, out_shift: *i64) -> u64 {
    let two63: u64 = (1 as u64) << 63
    let ad: u64 = d as u64
    let anc: u64 = (two63 - (1 as u64)) - (two63 % ad)
    var p: i64 = 63
    var q1: u64 = two63 / anc
    var r1: u64 = two63 - q1 * anc
    var q2: u64 = two63 / ad
    var r2: u64 = two63 - q2 * ad
    while true {
        p += 1
        q1 = q1 + q1
        r1 = r1 + r1
        if r1 >= anc { q1 = q1 + (1 as u64); r1 = r1 - anc }
        q2 = q2 + q2
        r2 = r2 + r2
        if r2 >= ad { q2 = q2 + (1 as u64); r2 = r2 - ad }
        let delta: u64 = ad - r2
        if p >= 128 { break }
        if !(q1 < delta || (q1 == delta && r1 == (0 as u64))) { break }
    }
    out_shift[0] = p - 64
    return q2 + (1 as u64)
}

fn opt_div_lower_fn(fi: i64) -> i64 {
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    var vc    = g_funcs[fi].vreg_count
    if cnt <= 0 { return 0 }
    opt_ensure_vreg_cap(vc + 32)

    count_defs_and_uses(fi)

    // Quick check if any constant div/rem exists in fi (non-pow2 >= 3 OR pow2 >= 2)
    var has_div: bool = false
    var i: i64 = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        let op = inst.op
        if (op == IROp.SDiv || op == IROp.SRem || op == IROp.UDiv || op == IROp.URem) &&
           inst.a >= 0 && inst.b >= 0 && g_opt_def_cnt[inst.b] == 1 && g_opt_is_const[inst.b] != 0 {
            let d = g_opt_cval[inst.b]
            if d >= 2 {
                has_div = true
                break
            }
        }
        i += 1
    }
    if !has_div { return 0 }

    let new_start = g_ir_cnt
    var lowered: i64 = 0
    i = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        let op = inst.op
        if (op == IROp.SDiv || op == IROp.SRem || op == IROp.UDiv || op == IROp.URem) &&
           inst.dst >= 0 && inst.a >= 0 && inst.b >= 0 &&
           g_opt_def_cnt[inst.b] == 1 && g_opt_is_const[inst.b] != 0 {
            opt_ensure_vreg_cap(vc + 32)
            let d = g_opt_cval[inst.b]
            if (op == IROp.UDiv || op == IROp.URem) && d >= 2 && (d & (d - 1)) == 0 {
                if op == IROp.UDiv {
                    var k: i64 = 0
                    var tmp = d
                    while tmp > 1 { tmp = tmp >> 1; k += 1 }
                    let ck_v = vc; vc += 1
                    ir_emit(IROp.ConstI, ck_v, -1, -1, k, TID_I64)
                    ir_emit(IROp.Shr, inst.dst, inst.a, ck_v, 0, inst.tid)
                } else {
                    let cm_v = vc; vc += 1
                    ir_emit(IROp.ConstI, cm_v, -1, -1, d - 1, inst.tid)
                    ir_emit(IROp.And, inst.dst, inst.a, cm_v, 0, inst.tid)
                }
                lowered += 1
                g_stat_div_lower += 1
                i += 1
                continue
            }
            if (op == IROp.SDiv || op == IROp.SRem) && d >= 2 && (d & (d - 1)) == 0 {
                // Exact branchless signed power-of-2 division / remainder:
                //   k = log2(d); bias = (n >> 63) >>> (64 - k); q = (n + bias) >> k
                var k: i64 = 0
                var tmp = d
                while tmp > 1 { tmp = tmp >> 1; k += 1 }
                let n_v = inst.a
                let tid = inst.tid
                let c63_v = vc; vc += 1
                ir_emit(IROp.ConstI, c63_v, -1, -1, 63, TID_I64)
                var bias_v: i64 = -1
                if k == 1 {
                    bias_v = vc; vc += 1
                    ir_emit(IROp.Shr, bias_v, n_v, c63_v, 0, TID_I64)
                } else {
                    let sgn_v = vc; vc += 1
                    let csh_v = vc; vc += 1
                    bias_v = vc; vc += 1
                    ir_emit(IROp.Sar, sgn_v, n_v, c63_v, 0, TID_I64)
                    ir_emit(IROp.ConstI, csh_v, -1, -1, 64 - k, TID_I64)
                    ir_emit(IROp.Shr, bias_v, sgn_v, csh_v, 0, TID_I64)
                }
                let adj_v = vc; vc += 1
                let ck_v  = vc; vc += 1
                let q_v   = vc; vc += 1
                ir_emit(IROp.Add, adj_v, n_v, bias_v, 0, TID_I64)
                ir_emit(IROp.ConstI, ck_v, -1, -1, k, TID_I64)
                ir_emit(IROp.Sar, q_v, adj_v, ck_v, 0, tid)
                if op == IROp.SDiv {
                    ir_emit(IROp.Mov, inst.dst, q_v, -1, 0, tid)
                } else {
                    let prod_v = vc; vc += 1
                    ir_emit(IROp.Shl, prod_v, q_v, ck_v, 0, tid)
                    ir_emit(IROp.Sub, inst.dst, n_v, prod_v, 0, tid)
                }
                lowered += 1
                g_stat_div_lower += 1
                i += 1
                continue
            }
            if d >= 3 && (d & (d - 1)) != 0 {
                let n_v = inst.a
                let tid = inst.tid
                var q_v: i64 = -1
                if op == IROp.UDiv || op == IROp.URem {
                    var sh: i64 = 0
                    var add_f: i64 = 0
                    let mag = compute_magicu64(d as u64, &sh, &add_f)
                    let mv = vc; vc += 1
                    ir_emit(IROp.ConstI, mv, -1, -1, mag as i64, TID_U64)
                    let hi_v = vc; vc += 1
                    ir_emit(IROp.UMulHi, hi_v, n_v, mv, 0, TID_U64)
                    if add_f != 0 {
                        let diff_v = vc; vc += 1
                        let c1_v = vc; vc += 1
                        let half_v = vc; vc += 1
                        let sum_v = vc; vc += 1
                        ir_emit(IROp.Sub, diff_v, n_v, hi_v, 0, TID_U64)
                        ir_emit(IROp.ConstI, c1_v, -1, -1, 1, TID_U64)
                        ir_emit(IROp.Shr, half_v, diff_v, c1_v, 0, TID_U64)
                        ir_emit(IROp.Add, sum_v, half_v, hi_v, 0, TID_U64)
                        if sh > 1 {
                            let sh_v = vc; vc += 1
                            q_v = vc; vc += 1
                            ir_emit(IROp.ConstI, sh_v, -1, -1, sh - 1, TID_U64)
                            ir_emit(IROp.Shr, q_v, sum_v, sh_v, 0, tid)
                        } else {
                            q_v = sum_v
                        }
                    } else if sh > 0 {
                        let sh_v = vc; vc += 1
                        q_v = vc; vc += 1
                        ir_emit(IROp.ConstI, sh_v, -1, -1, sh, TID_U64)
                        ir_emit(IROp.Shr, q_v, hi_v, sh_v, 0, tid)
                    } else {
                        q_v = hi_v
                    }
                } else {
                    var sh: i64 = 0
                    let mag = compute_magics64(d, &sh)
                    let mv = vc; vc += 1
                    ir_emit(IROp.ConstI, mv, -1, -1, mag as i64, TID_I64)
                    let hi_v = vc; vc += 1
                    ir_emit(IROp.SMulHi, hi_v, n_v, mv, 0, TID_I64)
                    var t_v = hi_v
                    if (mag as i64) < 0 {
                        t_v = vc; vc += 1
                        ir_emit(IROp.Add, t_v, hi_v, n_v, 0, TID_I64)
                    }
                    var qs_v = t_v
                    if sh > 0 {
                        let sh_v = vc; vc += 1
                        qs_v = vc; vc += 1
                        ir_emit(IROp.ConstI, sh_v, -1, -1, sh, TID_I64)
                        ir_emit(IROp.Sar, qs_v, t_v, sh_v, 0, TID_I64)
                    }
                    let c63_v = vc; vc += 1
                    let sgn_v = vc; vc += 1
                    q_v = vc; vc += 1
                    ir_emit(IROp.ConstI, c63_v, -1, -1, 63, TID_I64)
                    ir_emit(IROp.Shr, sgn_v, n_v, c63_v, 0, TID_I64)
                    ir_emit(IROp.Add, q_v, qs_v, sgn_v, 0, tid)
                }

                if op == IROp.SDiv || op == IROp.UDiv {
                    ir_emit(IROp.Mov, inst.dst, q_v, -1, 0, tid)
                } else {
                    let dv_v = vc; vc += 1
                    let prod_v = vc; vc += 1
                    ir_emit(IROp.ConstI, dv_v, -1, -1, d, tid)
                    ir_emit(IROp.Mul, prod_v, q_v, dv_v, 0, tid)
                    ir_emit(IROp.Sub, inst.dst, n_v, prod_v, 0, tid)
                }
                lowered += 1
                g_stat_div_lower += 1
                i += 1
                continue
            }
        }
        if op != IROp.Nop {
            let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].aux = inst.aux
            g_ir[ni].sret = inst.sret
            g_ir[ni].line = inst.line
        }
        i += 1
    }

    g_funcs[fi].ir_start = new_start
    g_funcs[fi].ir_count = g_ir_cnt - new_start
    g_funcs[fi].vreg_count = vc
    return lowered
}

fn opt_vreg_is_noalias(fi: i64, v: i64) -> bool {
    if v < 0 { return false }
    let sstart = g_funcs[fi].slot_start
    let scnt   = g_funcs[fi].slot_count
    var si: i64 = 0
    while si < scnt {
        if g_all_slots[sstart + si].home_vreg == v {
            let tid = g_all_slots[sstart + si].type_id
            if tid >= 0 && g_types[tid].kind == TypeKind.Ptr && (g_types[tid].flags & 2) != 0 {
                return true
            }
        }
        si += 1
    }
    if g_opt_def_cnt[v] == 1 {
        let tid = g_ir[g_funcs[fi].ir_start + g_opt_def_idx[v]].tid
        if tid >= 0 && g_types[tid].kind == TypeKind.Ptr && (g_types[tid].flags & 2) != 0 {
            return true
        }
    }
    return false
}

// --- Lightweight Automatic Vectorization (Architecture-Independent IR) ---
// Recognizes simple unit-stride counted innermost loops on f32 / f64 / i32 with
// contiguous LoadIdx/StoreIdx, independent iterations, conservative dependency check,
// runtime pointer-aliasing overlap guards, SSE2 (baseline/v2) or AVX2 (v3/native)
// vector width, strict IEEE-754 semantics (FMA only on --fast-math), and scalar remainder
fn opt_autovec_once(fi: i64) -> i64 {
    if g_funcs[fi].is_runtime_fn != 0 { return 0 }
    if g_opt_level < 2 || g_opt_size != 0 { return 0 }

    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    var vc    = g_funcs[fi].vreg_count
    var lc    = g_funcs[fi].label_count
    if cnt <= 4 || cnt > 2500 { return 0 }
    opt_ensure_vreg_cap(vc + 128)
    opt_ensure_lbl_cap(lc + 24)

    count_defs_and_uses(fi)

    var h: i64 = 0
    while h < cnt {
        if g_ir[start + h].op != IROp.Label { h += 1; continue }
        let l_body = g_ir[start + h].dst
        if l_body < 0 || l_body >= g_opt_lbl_cap || g_lp_done[l_body] != 0 { h += 1; continue }

        // Must fall through into L_body from 0-trip entry guard
        var prev_i = h - 1
        while prev_i >= 0 && g_ir[start + prev_i].op == IROp.Nop { prev_i -= 1 }
        if prev_i < 0 { h += 1; continue }
        let pop = g_ir[start + prev_i].op
        if pop == IROp.Jmp || pop == IROp.Ret { h += 1; continue }

        // Unique backedge BrNZ(SLt(iv, bound), l_body)
        var be: i64 = -1
        var tgt_cnt: i64 = 0
        var k: i64 = 0
        while k < cnt {
            let op = g_ir[start + k].op
            if (op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ) && g_ir[start + k].imm == l_body {
                tgt_cnt += 1
                if k > h { be = k }
            }
            k += 1
        }
        if tgt_cnt != 1 || be <= h + 1 || g_ir[start + be].op != IROp.BrNZ { h += 1; continue }

        let cond_v = g_ir[start + be].a
        if cond_v < 0 || g_opt_def_cnt[cond_v] != 1 { h += 1; continue }
        let cdi = g_opt_def_idx[cond_v]
        if cdi <= h || cdi >= be { h += 1; continue }
        let cmp_op = g_ir[start + cdi].op
        if cmp_op != IROp.SLt && cmp_op != IROp.SLe { h += 1; continue }
        let iv_v    = g_ir[start + cdi].a
        let bound_v = g_ir[start + cdi].b
        if iv_v < 0 || bound_v < 0 { h += 1; continue }

        // Verify no non-Nop inst between cdi and be
        var ok: bool = true
        k = cdi + 1
        while k < be {
            if g_ir[start + k].op != IROp.Nop { ok = false; break }
            k += 1
        }
        if !ok { h += 1; continue }

        // Mark loop-defined vregs & verify unit-stride IV (+1) and clean vectorizable body
        var v: i64 = 0
        while v < vc { g_lp_def[v] = 0; v += 1 }
        var iv_upd_pos: i64 = -1
        var in_iv_defs: i64 = 0
        var elem_tid: i64 = -1
        var elem_sz: i64 = 0
        var dst_base: i64 = -1
        var store_cnt: i64 = 0
        var rd_bases: [8]i64
        var rd_cnt: i64 = 0
        var body_insts: i64 = 0

        k = h + 1
        while k < cdi {
            let inst = &g_ir[start + k]
            let op = inst.op
            if op == IROp.Nop { k += 1; continue }
            body_insts += 1
            if body_insts > 24 { ok = false; break }

            if inst_has_vreg_dst(op) && inst.dst >= 0 {
                g_lp_def[inst.dst] = 1
                if inst.dst == bound_v { ok = false; break }
                if inst.dst == iv_v {
                    in_iv_defs += 1
                    if op == IROp.Add && inst.a == iv_v && inst.b >= 0 &&
                       g_opt_def_cnt[inst.b] == 1 && g_opt_is_const[inst.b] != 0 && g_opt_cval[inst.b] == 1 {
                        iv_upd_pos = k
                        k += 1
                        continue
                    } else {
                        ok = false; break
                    }
                }
                // All non-IV loop defs must be single-def (independent iterations, no loop-carried deps)
                if g_opt_def_cnt[inst.dst] != 1 { ok = false; break }
            }

            if op == IROp.ConstI || op == IROp.ConstF {
                k += 1; continue
            }
            if op == IROp.StoreIdx {
                let st_tid = inst.tid
                if st_tid != TID_F32 && st_tid != TID_F64 && st_tid != TID_I32 && st_tid != TID_U8 { ok = false; break }
                if elem_tid < 0 { elem_tid = st_tid; elem_sz = type_sizeof(st_tid) }
                else if elem_tid != st_tid { ok = false; break }
                if inst.a < 0 || inst.b != iv_v || inst.aux != elem_sz || inst.imm != 0 || inst.sret < 0 {
                    ok = false; break
                }
                if store_cnt == 0 { dst_base = inst.a }
                else if dst_base != inst.a { ok = false; break }
                store_cnt += 1
                k += 1; continue
            }
            if op == IROp.LoadIdx {
                let ld_tid = inst.tid
                if ld_tid != TID_F32 && ld_tid != TID_F64 && ld_tid != TID_I32 && ld_tid != TID_U8 { ok = false; break }
                if elem_tid < 0 { elem_tid = ld_tid; elem_sz = type_sizeof(ld_tid) }
                else if elem_tid != ld_tid { ok = false; break }
                if inst.a < 0 || inst.b != iv_v || inst.aux != elem_sz || inst.imm != 0 {
                    ok = false; break
                }
                // Record distinct read base pointers
                var seen: bool = false
                var r: i64 = 0
                while r < rd_cnt { if rd_bases[r] == inst.a { seen = true; break }; r += 1 }
                if !seen {
                    if rd_cnt >= 8 { ok = false; break }
                    rd_bases[rd_cnt] = inst.a
                    rd_cnt += 1
                }
                k += 1; continue
            }
            // Supported element-wise vectorizable ops (strict IEEE-754 identical)
            if op == IROp.FAdd || op == IROp.FSub || op == IROp.FMul || op == IROp.FDiv || op == IROp.FSqrt {
                if inst.tid != TID_F32 && inst.tid != TID_F64 { ok = false; break }
                if elem_tid < 0 { elem_tid = inst.tid; elem_sz = type_sizeof(inst.tid) }
                else if elem_tid != inst.tid { ok = false; break }
                k += 1; continue
            }
            if op == IROp.Add || op == IROp.Sub || op == IROp.Mul || op == IROp.And || op == IROp.Or || op == IROp.Xor {
                if inst.tid != TID_I32 { ok = false; break }
                if elem_tid < 0 { elem_tid = TID_I32; elem_sz = 4 }
                else if elem_tid != TID_I32 { ok = false; break }
                k += 1; continue
            }
            if op == IROp.Mov {
                if elem_tid >= 0 && inst.tid != elem_tid { ok = false; break }
                k += 1; continue
            }
            ok = false
            break
        }

        if !ok || store_cnt == 0 || in_iv_defs != 1 || iv_upd_pos < 0 || elem_tid < 0 {
            h += 1; continue
        }
        // Verify dst_base and all rd_bases are loop-invariant
        if g_lp_def[dst_base] != 0 { h += 1; continue }
        var ri: i64 = 0
        while ri < rd_cnt {
            if g_lp_def[rd_bases[ri]] != 0 { ok = false; break }
            ri += 1
        }
        if !ok { h += 1; continue }

        // Verify iv outside defs prior to h are non-negative ConstI/Mov-const & single-def body vregs don't escape
        var out_defs: i64 = 0
        var iv_is_zero: bool = true
        k = 0
        while k < cnt {
            if k < h || k > be {
                let inst = &g_ir[start + k]
                if k < h && inst_has_vreg_dst(inst.op) && inst.dst == iv_v {
                    out_defs += 1
                    let ci = opt_nonneg_const_init(inst)
                    if ci < 0 { ok = false; break }
                    if ci != 0 { iv_is_zero = false }
                }
                // Single-def loop body vregs must not escape outside the loop
                if inst.op != IROp.Nop {
                    if inst.a >= 0 && g_lp_def[inst.a] != 0 && g_opt_def_cnt[inst.a] == 1 { ok = false; break }
                    if inst.b >= 0 && g_lp_def[inst.b] != 0 && g_opt_def_cnt[inst.b] == 1 { ok = false; break }
                    if inst.sret >= 0 && g_lp_def[inst.sret] != 0 && g_opt_def_cnt[inst.sret] == 1 { ok = false; break }
                }
            }
            k += 1
        }
        // Confirm iv_v has a dominating non-negative init strictly preceding h
        var has_dom_init: bool = false
        var dk = h - 1
        while dk >= 0 {
            let di = &g_ir[start + dk]
            if inst_has_vreg_dst(di.op) && di.dst == iv_v {
                let ci = opt_nonneg_const_init(di)
                if ci >= 0 {
                    has_dom_init = true
                    if ci != 0 { iv_is_zero = false }
                }
                break
            }
            if di.op == IROp.Jmp || di.op == IROp.Ret { break }
            dk -= 1
        }
        if !has_dom_init { ok = false }
        k = iv_upd_pos + 1
        while k < cdi {
            let inst = &g_ir[start + k]
            if inst.op != IROp.Nop && (inst.a == iv_v || inst.b == iv_v || inst.sret == iv_v) { ok = false; break }
            k += 1
        }
        if !ok || out_defs == 0 { h += 1; continue }
        opt_ensure_lbl_cap(lc + 16)

        // Select target SIMD vector type & lane width per active CPU profile
        var vec_tid: i64 = TID_F32X4
        var lanes: i64 = 4
        if elem_tid == TID_F32 {
            if target_has_vec256() { vec_tid = TID_F32X8; lanes = 8 }
            else                   { vec_tid = TID_F32X4; lanes = 4 }
        } else if elem_tid == TID_F64 {
            vec_tid = TID_F64X2; lanes = 2
        } else if elem_tid == TID_U8 {
            vec_tid = TID_U8X16; lanes = 16
        } else {
            if target_has_vec256() { vec_tid = TID_I32X8; lanes = 8 }
            else                   { vec_tid = TID_I32X4; lanes = 4 }
        }

        // Collect all loop-invariant scalar operands needing VSplat in the vector preheader
        var splat_src: [16]i64
        var splat_vec: [16]i64
        var splat_cnt: i64 = 0
        k = h + 1
        while k < cdi {
            let inst = &g_ir[start + k]
            let op = inst.op
            if op == IROp.Nop || k == iv_upd_pos || op == IROp.ConstI || op == IROp.ConstF || op == IROp.LoadIdx {
                k += 1; continue
            }
            var ops_to_chk: [2]i64
            var ocnt: i64 = 0
            if op == IROp.StoreIdx {
                ops_to_chk[0] = inst.sret; ocnt = 1
            } else {
                if inst.a >= 0 { ops_to_chk[ocnt] = inst.a; ocnt += 1 }
                if inst.b >= 0 { ops_to_chk[ocnt] = inst.b; ocnt += 1 }
            }
            var oi: i64 = 0
            while oi < ocnt {
                let sv = ops_to_chk[oi]
                if sv >= 0 && g_lp_def[sv] == 0 {
                    var found: bool = false
                    var si: i64 = 0
                    while si < splat_cnt { if splat_src[si] == sv { found = true; break }; si += 1 }
                    if !found {
                        if splat_cnt >= 16 { ok = false; break }
                        splat_src[splat_cnt] = sv
                        splat_vec[splat_cnt] = vc; vc += 1
                        splat_cnt += 1
                    }
                }
                oi += 1
            }
            if !ok { break }
            k += 1
        }
        if !ok { h += 1; continue }

        // --- Emit Auto-Vectorized Loop (with Runtime Alias Guards) + Scalar Remainder ---
        let l_vec     = lc; lc += 1
        let l_rem_chk = lc; lc += 1
        let l_after   = lc; lc += 1
        // Mark scalar remainder loop done (do NOT vectorize or unroll remainder),
        // while leaving l_vec eligible for bounded 2x/4x unrolling
        opt_ensure_lbl_cap(lc + 4)
        g_lp_done[l_body] = 1
        g_lp_done[l_vec] = 0
        g_lp_done[l_rem_chk] = 0
        g_lp_done[l_after] = 0

        let new_start = g_ir_cnt

        // 1) Prefix before h
        k = 0
        while k < h {
            let inst = &g_ir[start + k]
            if inst.op != IROp.Nop {
                let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
                g_ir[ni].aux = inst.aux
                g_ir[ni].sret = inst.sret
                g_ir[ni].line = inst.line
            }
            k += 1
        }

        // 2) Vector trip-count guard: t_vlim = bound - (lanes - 1); if !(iv < / <= t_vlim) goto l_rem_chk
        let c_del  = vc; vc += 1
        let t_vlim = vc; vc += 1
        let c_vg0  = vc; vc += 1
        ir_emit(IROp.ConstI, c_del, -1, -1, lanes - 1, TID_I64)
        ir_emit(IROp.Sub, t_vlim, bound_v, c_del, 0, TID_I64)
        ir_emit(cmp_op, c_vg0, iv_v, t_vlim, 0, TID_BOOL)
        ir_emit(IROp.BrZ, -1, c_vg0, -1, l_rem_chk, TID_BOOL)

        // 3) Streamlined 2-Branch Runtime Pointer-Aliasing Disjointness Guards (skipped when *noalias!)
        let dst_noalias = opt_vreg_is_noalias(fi, dst_base)
        var has_ext_rd: bool = false
        ri = 0
        while ri < rd_cnt {
            if rd_bases[ri] != dst_base && !dst_noalias && !opt_vreg_is_noalias(fi, rd_bases[ri]) {
                has_ext_rd = true; break
            }
            ri += 1
        }
        if has_ext_rd {
            var sh_amt: i64 = 2
            if elem_sz == 8 { sh_amt = 3 }
            else if elem_sz == 1 { sh_amt = 0 }
            var end_n = bound_v
            if cmp_op == IROp.SLe {
                let c1_e = vc; vc += 1
                end_n = vc; vc += 1
                ir_emit(IROp.ConstI, c1_e, -1, -1, 1, TID_I64)
                ir_emit(IROp.Add, end_n, bound_v, c1_e, 0, TID_I64)
            }
            var end_off = end_n
            var iv_off: i64 = iv_v
            if sh_amt > 0 {
                let c_sh = vc; vc += 1
                end_off = vc; vc += 1
                ir_emit(IROp.ConstI, c_sh, -1, -1, sh_amt, TID_I64)
                ir_emit(IROp.Shl, end_off, end_n, c_sh, 0, TID_I64)
                if !iv_is_zero {
                    iv_off = vc; vc += 1
                    ir_emit(IROp.Shl, iv_off, iv_v, c_sh, 0, TID_I64)
                }
            }
            let dst_end = vc; vc += 1
            var dst_cur = dst_base
            if !iv_is_zero {
                dst_cur = vc; vc += 1
                ir_emit(IROp.Add, dst_cur, dst_base, iv_off, 0, TID_U64)
            }
            ir_emit(IROp.Add, dst_end, dst_base, end_off, 0, TID_U64)

            ri = 0
            while ri < rd_cnt {
                let sb = rd_bases[ri]
                if sb != dst_base && !dst_noalias && !opt_vreg_is_noalias(fi, sb) {
                    let l_disj = lc; lc += 1
                    var src_cur = sb
                    if !iv_is_zero {
                        src_cur = vc; vc += 1
                        ir_emit(IROp.Add, src_cur, sb, iv_off, 0, TID_U64)
                    }
                    let c1 = vc; vc += 1
                    ir_emit(IROp.ULe, c1, dst_end, src_cur, 0, TID_BOOL)
                    ir_emit(IROp.BrNZ, -1, c1, -1, l_disj, TID_BOOL)
                    let src_end = vc; vc += 1
                    let c2      = vc; vc += 1
                    ir_emit(IROp.Add, src_end, sb, end_off, 0, TID_U64)
                    ir_emit(IROp.ULe, c2, src_end, dst_cur, 0, TID_BOOL)
                    ir_emit(IROp.BrZ, -1, c2, -1, l_rem_chk, TID_BOOL)
                    ir_emit(IROp.Label, l_disj, -1, -1, 0, TID_VOID)
                }
                ri += 1
            }
        }

        // 4) Preheader: VSplat all loop-invariant scalar operands ONCE before L_vec
        var si: i64 = 0
        while si < splat_cnt {
            ir_emit(IROp.VSplat, splat_vec[si], splat_src[si], -1, 0, vec_tid)
            si += 1
        }

        // 5) Vector Loop Body (L_vec)
        ir_emit(IROp.Label, l_vec, -1, -1, 0, TID_VOID)
        var vmap_old: [32]i64
        var vmap_new: [32]i64
        var vmap_cnt: i64 = 0
        // Seed vmap with splatted loop-invariant scalars
        si = 0
        while si < splat_cnt {
            if vmap_cnt < 32 {
                vmap_old[vmap_cnt] = splat_src[si]
                vmap_new[vmap_cnt] = splat_vec[si]
                vmap_cnt += 1
            }
            si += 1
        }
        // Check for optional FMA fusion (ONLY if --fast-math AND hardware FMA)
        var fma_skip_mul: i64 = -1
        var fma_add_pos: i64 = -1
        var fma_a: i64 = -1
        var fma_b: i64 = -1
        var fma_c: i64 = -1
        if g_fast_math != 0 && target_has_fma() && (elem_tid == TID_F32 || elem_tid == TID_F64) {
            k = h + 1
            while k < cdi {
                let inst = &g_ir[start + k]
                if inst.op == IROp.FAdd && inst.a >= 0 && inst.b >= 0 {
                    if g_lp_def[inst.b] != 0 && g_opt_def_cnt[inst.b] == 1 && g_opt_use_cnt[inst.b] == 1 {
                        let mi = g_opt_def_idx[inst.b]
                        if mi > h && mi < k && g_ir[start + mi].op == IROp.FMul {
                            fma_skip_mul = mi; fma_add_pos = k
                            fma_a = g_ir[start + mi].a; fma_b = g_ir[start + mi].b; fma_c = inst.a
                            break
                        }
                    } else if g_lp_def[inst.a] != 0 && g_opt_def_cnt[inst.a] == 1 && g_opt_use_cnt[inst.a] == 1 {
                        let mi = g_opt_def_idx[inst.a]
                        if mi > h && mi < k && g_ir[start + mi].op == IROp.FMul {
                            fma_skip_mul = mi; fma_add_pos = k
                            fma_a = g_ir[start + mi].a; fma_b = g_ir[start + mi].b; fma_c = inst.b
                            break
                        }
                    }
                }
                k += 1
            }
        }

        k = h + 1
        while k < cdi {
            let inst = &g_ir[start + k]
            let op = inst.op
            if op == IROp.Nop || k == iv_upd_pos || k == fma_skip_mul || op == IROp.ConstI || op == IROp.ConstF {
                k += 1; continue
            }
            if k == fma_add_pos {
                var fa = fma_a; var fb = fma_b; var fc = fma_c
                var m: i64 = 0
                while m < vmap_cnt {
                    if fa == vmap_old[m] { fa = vmap_new[m] }
                    if fb == vmap_old[m] { fb = vmap_new[m] }
                    if fc == vmap_old[m] { fc = vmap_new[m] }
                    m += 1
                }
                let nd = vc; vc += 1
                if vmap_cnt < 32 { vmap_old[vmap_cnt] = inst.dst; vmap_new[vmap_cnt] = nd; vmap_cnt += 1 }
                let ni = ir_emit(IROp.VFma, nd, fa, fb, 0, vec_tid)
                g_ir[ni].aux = fc
                g_ir[ni].line = inst.line
                k += 1; continue
            }
            if op == IROp.LoadIdx {
                let nd = vc; vc += 1
                if vmap_cnt < 32 { vmap_old[vmap_cnt] = inst.dst; vmap_new[vmap_cnt] = nd; vmap_cnt += 1 }
                let ni = ir_emit(IROp.LoadIdx, nd, inst.a, iv_v, elem_sz, vec_tid)
                g_ir[ni].aux = elem_sz
                g_ir[ni].imm = 0
                g_ir[ni].line = inst.line
                k += 1; continue
            }
            if op == IROp.StoreIdx {
                var sv = inst.sret
                var m: i64 = 0
                while m < vmap_cnt { if sv == vmap_old[m] { sv = vmap_new[m] }; m += 1 }
                let ni = ir_emit(IROp.StoreIdx, -1, inst.a, iv_v, 0, vec_tid)
                g_ir[ni].sret = sv
                g_ir[ni].aux = elem_sz
                g_ir[ni].line = inst.line
                k += 1; continue
            }
            // Vector arithmetic op
            var va = inst.a; var vb = inst.b
            var m: i64 = 0
            while m < vmap_cnt {
                if va == vmap_old[m] { va = vmap_new[m] }
                if vb == vmap_old[m] { vb = vmap_new[m] }
                m += 1
            }
            var vop = IROp.Mov
            if op == IROp.FAdd || op == IROp.Add      { vop = IROp.VAdd }
            else if op == IROp.FSub || op == IROp.Sub { vop = IROp.VSub }
            else if op == IROp.FMul || op == IROp.Mul { vop = IROp.VMul }
            else if op == IROp.FDiv                   { vop = IROp.VDiv }
            else if op == IROp.FSqrt                  { vop = IROp.VSqrt }
            else if op == IROp.And                    { vop = IROp.VAnd }
            else if op == IROp.Or                     { vop = IROp.VOr }
            else if op == IROp.Xor                    { vop = IROp.VXor }
            let nd = vc; vc += 1
            if vmap_cnt < 32 { vmap_old[vmap_cnt] = inst.dst; vmap_new[vmap_cnt] = nd; vmap_cnt += 1 }
            let ni = ir_emit(vop, nd, va, vb, 0, vec_tid)
            g_ir[ni].line = inst.line
            k += 1
        }
        let c_step = vc; vc += 1
        ir_emit(IROp.ConstI, c_step, -1, -1, lanes, TID_I64)
        ir_emit(IROp.Add, iv_v, iv_v, c_step, 0, TID_I64)
        let c_vc = vc; vc += 1
        ir_emit(cmp_op, c_vc, iv_v, t_vlim, 0, TID_BOOL)
        ir_emit(IROp.BrNZ, -1, c_vc, -1, l_vec, TID_BOOL)

        // 6) Scalar Remainder / Aliased Fallback Loop [h .. be] + l_after
        ir_emit(IROp.Label, l_rem_chk, -1, -1, 0, TID_VOID)
        let c_r0 = vc; vc += 1
        ir_emit(cmp_op, c_r0, iv_v, bound_v, 0, TID_BOOL)
        ir_emit(IROp.BrZ, -1, c_r0, -1, l_after, TID_BOOL)

        k = h
        while k <= be {
            let inst = &g_ir[start + k]
            if inst.op != IROp.Nop {
                let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
                g_ir[ni].aux = inst.aux
                g_ir[ni].sret = inst.sret
                g_ir[ni].line = inst.line
            }
            k += 1
        }
        ir_emit(IROp.Label, l_after, -1, -1, 0, TID_VOID)

        // 7) Tail after be
        k = be + 1
        while k < cnt {
            let inst = &g_ir[start + k]
            if inst.op != IROp.Nop {
                let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
                g_ir[ni].aux = inst.aux
                g_ir[ni].sret = inst.sret
                g_ir[ni].line = inst.line
            }
            k += 1
        }

        g_funcs[fi].ir_start = new_start
        g_funcs[fi].ir_count = g_ir_cnt - new_start
        g_funcs[fi].vreg_count = vc
        g_funcs[fi].label_count = lc
        g_stat_autovec += 1
        return 1
    }
    return 0
}

// --- Exact 2's-Complement Integer Sum-Reduction Auto-Vectorization ---
// Vectorizes read-only counted unit-stride loops `sum += base[iv]` on i64/u64/i32/u32
// using baseline SSE2 (i64x2 paddq / i32x4 paddd) or AVX2 (i32x8 vpaddd).
// 100% bit-exact under 2's-complement wrapping arithmetic (zero --fast-math needed).
fn opt_autovec_reduce_once(fi: i64) -> i64 {
    if g_funcs[fi].is_runtime_fn != 0 { return 0 }
    if g_opt_level < 2 || g_opt_size != 0 { return 0 }

    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    var vc    = g_funcs[fi].vreg_count
    var lc    = g_funcs[fi].label_count
    if cnt <= 4 || cnt > 2500 { return 0 }
    opt_ensure_vreg_cap(vc + 32)
    opt_ensure_lbl_cap(lc + 8)

    count_defs_and_uses(fi)

    var h: i64 = 0
    while h < cnt {
        if g_ir[start + h].op != IROp.Label { h += 1; continue }
        let l_body = g_ir[start + h].dst
        if l_body < 0 || l_body >= g_opt_lbl_cap || g_lp_done[l_body] != 0 { h += 1; continue }

        var prev_i = h - 1
        while prev_i >= 0 && g_ir[start + prev_i].op == IROp.Nop { prev_i -= 1 }
        if prev_i < 0 { h += 1; continue }
        let pop = g_ir[start + prev_i].op
        if pop == IROp.Jmp || pop == IROp.Ret { h += 1; continue }

        var be: i64 = -1
        var tgt_cnt: i64 = 0
        var k: i64 = 0
        while k < cnt {
            let op = g_ir[start + k].op
            if (op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ) && g_ir[start + k].imm == l_body {
                tgt_cnt += 1
                if k > h { be = k }
            }
            k += 1
        }
        if tgt_cnt != 1 || be <= h + 1 || g_ir[start + be].op != IROp.BrNZ { h += 1; continue }

        let cond_v = g_ir[start + be].a
        if cond_v < 0 || g_opt_def_cnt[cond_v] != 1 { h += 1; continue }
        let cdi = g_opt_def_idx[cond_v]
        if cdi <= h || cdi >= be { h += 1; continue }
        let cmp_op = g_ir[start + cdi].op
        if cmp_op != IROp.SLt && cmp_op != IROp.SLe { h += 1; continue }
        let iv_v    = g_ir[start + cdi].a
        let bound_v = g_ir[start + cdi].b
        if iv_v < 0 || bound_v < 0 { h += 1; continue }

        var ok: bool = true
        k = cdi + 1
        while k < be {
            if g_ir[start + k].op != IROp.Nop { ok = false; break }
            k += 1
        }
        if !ok { h += 1; continue }

        // Body must consist strictly of: 1 LoadIdx(base, iv), 1 Add(acc, ld) -> acc, 1 Add(iv, 1) -> iv (+ optional ConstI)
        var ld_pos: i64 = -1
        var add_pos: i64 = -1
        var iv_pos: i64 = -1
        var base_v: i64 = -1
        var ld_v: i64 = -1
        var acc_v: i64 = -1
        var elem_tid: i64 = -1
        var elem_sz: i64 = 0

        k = h + 1
        while k < cdi {
            let inst = &g_ir[start + k]
            let op = inst.op
            if op == IROp.Nop || op == IROp.ConstI { k += 1; continue }
            if op == IROp.LoadIdx && ld_pos < 0 && inst.dst >= 0 && inst.a >= 0 && inst.b == iv_v && inst.imm == 0 {
                let lt = inst.tid
                if (lt == TID_I64 || lt == TID_U64) && inst.aux == 8 {
                    ld_pos = k; base_v = inst.a; ld_v = inst.dst; elem_tid = lt; elem_sz = 8
                    k += 1; continue
                }
                if (lt == TID_I32 || lt == TID_U32) && inst.aux == 4 {
                    ld_pos = k; base_v = inst.a; ld_v = inst.dst; elem_tid = lt; elem_sz = 4
                    k += 1; continue
                }
                ok = false; break
            }
            if op == IROp.Add && inst.dst == iv_v && iv_pos < 0 && inst.a == iv_v && inst.b >= 0 &&
               g_opt_def_cnt[inst.b] == 1 && g_opt_is_const[inst.b] != 0 && g_opt_cval[inst.b] == 1 {
                iv_pos = k
                k += 1; continue
            }
            if op == IROp.Add && add_pos < 0 && ld_v >= 0 && inst.dst >= 0 &&
               inst.dst != iv_v && inst.dst != bound_v && inst.dst != base_v && inst.dst != ld_v &&
               ((inst.a == inst.dst && inst.b == ld_v) || (inst.b == inst.dst && inst.a == ld_v)) {
                add_pos = k
                acc_v = inst.dst
                k += 1; continue
            }
            ok = false
            break
        }
        if !ok || ld_pos < 0 || add_pos < 0 || iv_pos < 0 || acc_v < 0 || iv_pos < ld_pos {
            h += 1; continue
        }
        if g_opt_def_cnt[ld_v] != 1 || g_opt_use_cnt[ld_v] != 1 { h += 1; continue }

        // Verify iv is initialized to non-negative ConstI/Mov-const prior to h
        var out_defs: i64 = 0
        k = 0
        while k < h {
            let inst = &g_ir[start + k]
            if inst_has_vreg_dst(inst.op) && inst.dst == iv_v {
                out_defs += 1
                if opt_nonneg_const_init(inst) < 0 { ok = false; break }
            }
            k += 1
        }
        if !ok || out_defs == 0 { h += 1; continue }

        var vec_tid: i64 = TID_I64X2
        var lanes: i64 = 2
        if elem_sz == 4 {
            if target_has_vec256() && elem_tid == TID_I32 { vec_tid = TID_I32X8; lanes = 8 }
            else if elem_tid == TID_U32                      { vec_tid = TID_U32X4; lanes = 4 }
            else                                             { vec_tid = TID_I32X4; lanes = 4 }
        }

        let l_vec     = lc; lc += 1
        let l_rem_chk = lc; lc += 1
        let l_after   = lc; lc += 1
        opt_ensure_lbl_cap(lc + 4)
        g_lp_done[l_body] = 1
        g_lp_done[l_vec] = 0
        g_lp_done[l_rem_chk] = 0
        g_lp_done[l_after] = 0

        let new_start = g_ir_cnt

        // 1) Prefix before h
        k = 0
        while k < h {
            let inst = &g_ir[start + k]
            if inst.op != IROp.Nop {
                let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
                g_ir[ni].aux = inst.aux
                g_ir[ni].sret = inst.sret
                g_ir[ni].line = inst.line
            }
            k += 1
        }

        // 2) Vector guard + zeroed vector accumulator
        let c_del  = vc; vc += 1
        let t_vlim = vc; vc += 1
        let c_vg0  = vc; vc += 1
        let c_z    = vc; vc += 1
        let v_acc  = vc; vc += 1
        ir_emit(IROp.ConstI, c_del, -1, -1, lanes - 1, TID_I64)
        ir_emit(IROp.Sub, t_vlim, bound_v, c_del, 0, TID_I64)
        ir_emit(cmp_op, c_vg0, iv_v, t_vlim, 0, TID_BOOL)
        ir_emit(IROp.BrZ, -1, c_vg0, -1, l_rem_chk, TID_BOOL)
        ir_emit(IROp.ConstI, c_z, -1, -1, 0, TID_I64)
        ir_emit(IROp.VSplat, v_acc, c_z, -1, 0, vec_tid)

        // 3) Vector reduction loop (eligible for bounded 2x/4x unrolling)
        ir_emit(IROp.Label, l_vec, -1, -1, 0, TID_VOID)
        let v_ld = vc; vc += 1
        let ldi = ir_emit(IROp.LoadIdx, v_ld, base_v, iv_v, 0, vec_tid)
        g_ir[ldi].aux = elem_sz
        ir_emit(IROp.VAdd, v_acc, v_acc, v_ld, 0, vec_tid)
        let c_step = vc; vc += 1
        ir_emit(IROp.ConstI, c_step, -1, -1, lanes, TID_I64)
        ir_emit(IROp.Add, iv_v, iv_v, c_step, 0, TID_I64)
        let c_vc = vc; vc += 1
        ir_emit(cmp_op, c_vc, iv_v, t_vlim, 0, TID_BOOL)
        ir_emit(IROp.BrNZ, -1, c_vc, -1, l_vec, TID_BOOL)

        // 4) Horizontal reduce v_acc into scalar acc_v
        let h_sum = vc; vc += 1
        ir_emit(IROp.VHAdd, h_sum, v_acc, -1, 0, vec_tid)
        ir_emit(IROp.Add, acc_v, acc_v, h_sum, 0, elem_tid)

        // 5) Scalar remainder [h .. be] + l_after
        ir_emit(IROp.Label, l_rem_chk, -1, -1, 0, TID_VOID)
        let c_r0 = vc; vc += 1
        ir_emit(cmp_op, c_r0, iv_v, bound_v, 0, TID_BOOL)
        ir_emit(IROp.BrZ, -1, c_r0, -1, l_after, TID_BOOL)
        k = h
        while k <= be {
            let inst = &g_ir[start + k]
            if inst.op != IROp.Nop {
                let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
                g_ir[ni].aux = inst.aux
                g_ir[ni].sret = inst.sret
                g_ir[ni].line = inst.line
            }
            k += 1
        }
        ir_emit(IROp.Label, l_after, -1, -1, 0, TID_VOID)

        // 6) Tail
        k = be + 1
        while k < cnt {
            let inst = &g_ir[start + k]
            if inst.op != IROp.Nop {
                let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
                g_ir[ni].aux = inst.aux
                g_ir[ni].sret = inst.sret
                g_ir[ni].line = inst.line
            }
            k += 1
        }

        g_funcs[fi].ir_start = new_start
        g_funcs[fi].ir_count = g_ir_cnt - new_start
        g_funcs[fi].vreg_count = vc
        g_funcs[fi].label_count = lc
        g_stat_autovec += 1
        return 1
    }
    return 0
}

// --- Bounded, Cost-Aware Loop Unrolling (SLt and SLe) ---
fn opt_unroll_once(fi: i64) -> i64 {
    if g_funcs[fi].is_runtime_fn != 0 { return 0 }
    if g_opt_level < 2 || g_opt_size != 0 { return 0 }

    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    var vc    = g_funcs[fi].vreg_count
    var lc    = g_funcs[fi].label_count
    if cnt <= 4 || cnt > 2500 { return 0 }
    opt_ensure_vreg_cap(vc + 256)
    opt_ensure_lbl_cap(lc + 8)

    count_defs_and_uses(fi)

    var h: i64 = 0
    while h < cnt {
        if g_ir[start + h].op != IROp.Label { h += 1; continue }
        let l_body = g_ir[start + h].dst
        if l_body < 0 || l_body >= g_opt_lbl_cap || g_lp_done[l_body] != 0 { h += 1; continue }

        // Must fall through into L_body from 0-trip entry guard
        var prev_i = h - 1
        while prev_i >= 0 && g_ir[start + prev_i].op == IROp.Nop { prev_i -= 1 }
        if prev_i < 0 { h += 1; continue }
        let pop = g_ir[start + prev_i].op
        if pop == IROp.Jmp || pop == IROp.Ret { h += 1; continue }

        // Unique backedge BrNZ(SLt/SLe(iv, bound), l_body)
        var be: i64 = -1
        var tgt_cnt: i64 = 0
        var k: i64 = 0
        while k < cnt {
            let op = g_ir[start + k].op
            if (op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ) && g_ir[start + k].imm == l_body {
                tgt_cnt += 1
                if k > h { be = k }
            }
            k += 1
        }
        if tgt_cnt != 1 || be <= h + 1 || g_ir[start + be].op != IROp.BrNZ { h += 1; continue }

        let cond_v = g_ir[start + be].a
        if cond_v < 0 || g_opt_def_cnt[cond_v] != 1 { h += 1; continue }
        let cdi = g_opt_def_idx[cond_v]
        if cdi <= h || cdi >= be { h += 1; continue }
        let cmp_op = g_ir[start + cdi].op
        if cmp_op != IROp.SLt && cmp_op != IROp.SLe { h += 1; continue }
        let iv_v    = g_ir[start + cdi].a
        let bound_v = g_ir[start + cdi].b
        if iv_v < 0 || bound_v < 0 { h += 1; continue }

        // Verify single-block tight body with NO branches/calls/traps & collect cost model stats
        var body_cnt: i64 = 0
        var has_avx2: bool = false
        var has_sse: bool = false
        var ok_body: bool = true
        var iv_upd_pos: i64 = -1
        var step_val: i64 = 0
        var in_iv_defs: i64 = 0
        var v: i64 = 0
        while v < vc { g_lp_def[v] = 0; v += 1 }

        k = h + 1
        while k < be {
            let inst = &g_ir[start + k]
            let op = inst.op
            if op == IROp.Nop { k += 1; continue }
            if op == IROp.Label || op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ || op == IROp.Ret ||
               op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall ||
               op == IROp.Asm || op == IROp.Memcpy || op == IROp.Memzero ||
               op == IROp.NullTrap || op == IROp.BoundsTrap || op == IROp.MemCheck || op == IROp.ProvCheck ||
               (op >= IROp.AddOvfTrap && op <= IROp.ShlOvfTrap) ||
               (op >= IROp.AtomicLoad && op <= IROp.AtomicFence) ||
               (op >= IROp.MemCheckRange && op <= IROp.RaceCheck) {
                ok_body = false
                break
            }
            if type_is_avx2(inst.tid) { has_avx2 = true }
            else if type_is_simd(inst.tid) { has_sse = true }
            if inst_has_vreg_dst(op) && inst.dst >= 0 {
                g_lp_def[inst.dst] = 1
                if inst.dst == bound_v { ok_body = false; break }
                if inst.dst == iv_v {
                    in_iv_defs += 1
                    if op == IROp.Add && inst.a == iv_v && inst.b >= 0 &&
                       g_opt_def_cnt[inst.b] == 1 && g_opt_is_const[inst.b] != 0 &&
                       g_opt_cval[inst.b] > 0 && g_opt_cval[inst.b] <= 64 {
                        iv_upd_pos = k
                        step_val = g_opt_cval[inst.b]
                    }
                }
            }
            if k < cdi { body_cnt += 1 }
            k += 1
        }
        // Detect a single associative sum accumulator (int Add or int-SIMD VAdd) for multi-accumulator splitting
        var acc_pos: i64 = -1
        var acc_v: i64 = -1
        var acc_op: i64 = 0
        var acc_tid: i64 = 0
        k = h + 1
        while k < cdi {
            let inst = &g_ir[start + k]
            let op = inst.op
            if (op == IROp.VAdd && (inst.tid == TID_I64X2 || inst.tid == TID_I32X4 || inst.tid == TID_U32X4 || inst.tid == TID_I32X8)) ||
               (op == IROp.Add && type_is_int(inst.tid)) {
                let d = inst.dst
                if d >= 0 && d != iv_v && d != bound_v &&
                   ((inst.a == d && inst.b != d) || (inst.b == d && inst.a != d)) {
                    // Verify d is not referenced by any other instruction in [h+1 .. be]
                    var other_ref: bool = false
                    var rk = h + 1
                    while rk <= be {
                        if rk != k {
                            let ri = &g_ir[start + rk]
                            if ri.op != IROp.Nop {
                                if ri.dst == d || ri.a == d || ri.b == d || ri.sret == d ||
                                   (inst_uses_aux_vreg(ri) && ri.aux == d) {
                                    other_ref = true; break
                                }
                            }
                        }
                        rk += 1
                    }
                    if !other_ref {
                        acc_pos = k; acc_v = d; acc_op = op; acc_tid = inst.tid
                        break
                    }
                }
            }
            k += 1
        }

        // Principled cost-aware unroll factor: never over-unroll wide AVX2 or large bodies
        var ufactor: i64 = 0
        if g_opt_level >= 3 {
            if has_avx2 {
                if body_cnt <= 10 { ufactor = 2 }
            } else if has_sse {
                if body_cnt <= 8 { ufactor = 4 }
                else if body_cnt <= 14 { ufactor = 2 }
            } else {
                if body_cnt <= 10 { ufactor = 4 }
                else if body_cnt <= 18 { ufactor = 2 }
            }
        } else {
            if has_avx2 {
                if acc_pos >= 0 && body_cnt <= 5 { ufactor = 4 }
                else if body_cnt <= 8 { ufactor = 2 }
            } else if has_sse {
                if acc_pos >= 0 && body_cnt <= 5 { ufactor = 4 }
                else if body_cnt <= 12 { ufactor = 2 }
            } else {
                if body_cnt <= 14 { ufactor = 2 }
            }
        }
        if !ok_body || in_iv_defs != 1 || iv_upd_pos < 0 || body_cnt <= 1 || ufactor < 2 {
            h += 1; continue
        }
        // Check step * (ufactor - 1) <= 256 and iv is initialized to non-negative ConstI/Mov-const prior to h
        if step_val * (ufactor - 1) > 256 { h += 1; continue }
        var out_defs: i64 = 0
        var out_ok: bool = true
        k = 0
        while k < h {
            let inst = &g_ir[start + k]
            if inst_has_vreg_dst(inst.op) && inst.dst == iv_v {
                out_defs += 1
                if opt_nonneg_const_init(inst) < 0 { out_ok = false; break }
            }
            k += 1
        }
        // Also ensure no backedge jumps from > be to before the iv_v init without re-initializing iv_v
        if out_defs == 0 || !out_ok { h += 1; continue }
        // Confirm iv_v has a ConstI/Mov-const >= 0 def strictly preceding h inside the current block/header region
        var has_dom_init: bool = false
        var dk = h - 1
        var saw_other_def: bool = false
        while dk >= 0 {
            let di = &g_ir[start + dk]
            if inst_has_vreg_dst(di.op) && di.dst == iv_v {
                if opt_nonneg_const_init(di) >= 0 { has_dom_init = true }
                else { saw_other_def = true }
                break
            }
            // Allow crossing only the single entry-guard label right above h (never an unrelated merge)
            if di.op == IROp.Jmp || di.op == IROp.Ret { break }
            dk -= 1
        }
        if !has_dom_init || saw_other_def { h += 1; continue }

        // Check if any instruction between iv_upd_pos+1 and cdi-1 uses iv_v (if not, we can parallel-offset)
        var parallel_iv: bool = true
        k = iv_upd_pos + 1
        while k < cdi {
            let inst = &g_ir[start + k]
            if inst.op != IROp.Nop {
                if inst.a == iv_v || inst.b == iv_v || inst.sret == iv_v ||
                   (inst_uses_aux_vreg(inst) && inst.aux == iv_v) {
                    parallel_iv = false
                    break
                }
            }
            k += 1
        }
        // Also ensure no instruction in [cdi+1 .. be-1] is non-Nop
        k = cdi + 1
        while k < be {
            if g_ir[start + k].op != IROp.Nop { ok_body = false; break }
            k += 1
        }
        if !ok_body { h += 1; continue }

        // Ensure single-def loop-local vregs are NOT used outside [h .. be]
        k = 0
        while k < cnt {
            if k < h || k > be {
                let inst = &g_ir[start + k]
                if inst.op != IROp.Nop {
                    if inst.a >= 0 && g_lp_def[inst.a] != 0 && g_opt_def_cnt[inst.a] == 1 { ok_body = false; break }
                    if inst.b >= 0 && g_lp_def[inst.b] != 0 && g_opt_def_cnt[inst.b] == 1 { ok_body = false; break }
                    if inst.sret >= 0 && g_lp_def[inst.sret] != 0 && g_opt_def_cnt[inst.sret] == 1 { ok_body = false; break }
                }
            }
            k += 1
        }
        if !ok_body { h += 1; continue }

        // --- Emit Unrolled Main Loop + Scalar Remainder Loop ---
        let l_unroll  = lc; lc += 1
        let l_rem_chk = lc; lc += 1
        let l_after   = lc; lc += 1
        opt_ensure_lbl_cap(lc + 4)
        g_lp_done[l_body] = 1
        g_lp_done[l_unroll] = 1
        g_lp_done[l_rem_chk] = 0
        g_lp_done[l_after] = 0

        let new_start = g_ir_cnt

        // 1) Prefix before h
        k = 0
        while k < h {
            let inst = &g_ir[start + k]
            if inst.op != IROp.Nop {
                let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
                g_ir[ni].aux = inst.aux
                g_ir[ni].sret = inst.sret
                g_ir[ni].line = inst.line
            }
            k += 1
        }

        // 2) Unrolled loop entry guard: t_lim = bound - (U - 1) * step; if !(iv < / <= t_lim) goto l_rem_chk
        let c_del = vc; vc += 1
        let t_lim = vc; vc += 1
        let c_g0  = vc; vc += 1
        ir_emit(IROp.ConstI, c_del, -1, -1, (ufactor - 1) * step_val, TID_I64)
        ir_emit(IROp.Sub, t_lim, bound_v, c_del, 0, TID_I64)
        ir_emit(cmp_op, c_g0, iv_v, t_lim, 0, TID_BOOL)
        ir_emit(IROp.BrZ, -1, c_g0, -1, l_rem_chk, TID_BOOL)

        // Initialize split accumulators acc_vs[1 .. ufactor-1] = 0 when splitting associative reduction
        var acc_vs: [4]i64
        acc_vs[0] = acc_v
        if acc_pos >= 0 {
            var az_c: i64 = -1
            if type_is_simd(acc_tid) {
                az_c = vc; vc += 1
                ir_emit(IROp.ConstI, az_c, -1, -1, 0, TID_I64)
            }
            var au: i64 = 1
            while au < ufactor {
                let av = vc; vc += 1
                acc_vs[au] = av
                if type_is_simd(acc_tid) {
                    ir_emit(IROp.VSplat, av, az_c, -1, 0, acc_tid)
                } else {
                    ir_emit(IROp.ConstI, av, -1, -1, 0, acc_tid)
                }
                au += 1
            }
        }

        // 3) Unrolled loop body (U copies)
        ir_emit(IROp.Label, l_unroll, -1, -1, 0, TID_VOID)
        var u: i64 = 0
        while u < ufactor {
            var umap_old: [64]i64
            var umap_new: [64]i64
            var umap_cnt: i64 = 0

            // For parallel_iv && u > 0: create iv_u = iv + u * step
            var cur_iv_v = iv_v
            if parallel_iv && u > 0 {
                let c_off = vc; vc += 1
                cur_iv_v = vc; vc += 1
                ir_emit(IROp.ConstI, c_off, -1, -1, u * step_val, TID_I64)
                ir_emit(IROp.Add, cur_iv_v, iv_v, c_off, 0, TID_I64)
            }

            k = h + 1
            while k < cdi {
                let inst = &g_ir[start + k]
                if inst.op == IROp.Nop { k += 1; continue }
                if parallel_iv && k == iv_upd_pos { k += 1; continue }

                var na = inst.a
                var nb = inst.b
                var ns = inst.sret
                var naux = inst.aux
                var nd = inst.dst

                if parallel_iv && u > 0 {
                    if na == iv_v { na = cur_iv_v }
                    if nb == iv_v { nb = cur_iv_v }
                    if ns == iv_v { ns = cur_iv_v }
                    if inst_uses_aux_vreg(inst) && naux == iv_v { naux = cur_iv_v }
                }
                var m: i64 = 0
                while m < umap_cnt {
                    if na == umap_old[m] { na = umap_new[m] }
                    if nb == umap_old[m] { nb = umap_new[m] }
                    if ns == umap_old[m] { ns = umap_new[m] }
                    if inst_uses_aux_vreg(inst) && naux == umap_old[m] { naux = umap_new[m] }
                    m += 1
                }
                if acc_pos >= 0 && k == acc_pos && u > 0 {
                    let av = acc_vs[u]
                    if na == acc_v { na = av }
                    if nb == acc_v { nb = av }
                    nd = av
                } else if inst_has_vreg_dst(inst.op) && nd >= 0 && g_opt_def_cnt[nd] == 1 {
                    let fresh = vc; vc += 1
                    if umap_cnt < 64 {
                        umap_old[umap_cnt] = nd
                        umap_new[umap_cnt] = fresh
                        umap_cnt += 1
                    }
                    nd = fresh
                }
                let ni = ir_emit(inst.op, nd, na, nb, inst.imm, inst.tid)
                g_ir[ni].aux = naux
                g_ir[ni].sret = ns
                g_ir[ni].line = inst.line
                k += 1
            }
            u += 1
        }
        if parallel_iv {
            let c_us = vc; vc += 1
            ir_emit(IROp.ConstI, c_us, -1, -1, ufactor * step_val, TID_I64)
            ir_emit(IROp.Add, iv_v, iv_v, c_us, 0, TID_I64)
        }
        let c_u = vc; vc += 1
        ir_emit(cmp_op, c_u, iv_v, t_lim, 0, TID_BOOL)
        ir_emit(IROp.BrNZ, -1, c_u, -1, l_unroll, TID_BOOL)

        // Tree-reduce split accumulators back into acc_v
        if acc_pos >= 0 {
            if ufactor == 4 {
                ir_emit(acc_op, acc_v, acc_v, acc_vs[1], 0, acc_tid)
                ir_emit(acc_op, acc_vs[2], acc_vs[2], acc_vs[3], 0, acc_tid)
                ir_emit(acc_op, acc_v, acc_v, acc_vs[2], 0, acc_tid)
            } else {
                var au: i64 = 1
                while au < ufactor {
                    ir_emit(acc_op, acc_v, acc_v, acc_vs[au], 0, acc_tid)
                    au += 1
                }
            }
        }

        // 4) Scalar remainder guard + original loop body [h .. be] + l_after
        ir_emit(IROp.Label, l_rem_chk, -1, -1, 0, TID_VOID)
        let c_r0 = vc; vc += 1
        ir_emit(cmp_op, c_r0, iv_v, bound_v, 0, TID_BOOL)
        ir_emit(IROp.BrZ, -1, c_r0, -1, l_after, TID_BOOL)

        k = h
        while k <= be {
            let inst = &g_ir[start + k]
            if inst.op != IROp.Nop {
                let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
                g_ir[ni].aux = inst.aux
                g_ir[ni].sret = inst.sret
                g_ir[ni].line = inst.line
            }
            k += 1
        }
        ir_emit(IROp.Label, l_after, -1, -1, 0, TID_VOID)

        // 5) Tail after be
        k = be + 1
        while k < cnt {
            let inst = &g_ir[start + k]
            if inst.op != IROp.Nop {
                let ni = ir_emit(inst.op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
                g_ir[ni].aux = inst.aux
                g_ir[ni].sret = inst.sret
                g_ir[ni].line = inst.line
            }
            k += 1
        }

        g_funcs[fi].ir_start = new_start
        g_funcs[fi].ir_count = g_ir_cnt - new_start
        g_funcs[fi].vreg_count = vc
        g_funcs[fi].label_count = lc
        g_stat_unroll += 1
        return 1
    }
    return 0
}

// --- Branchless If-Conversion (If-Then / If-Then-Else -> IROp.Select) ---
fn ir_copy_inst(dst: *IRInst, src: *IRInst) {
    dst.op = src.op
    dst.dst = src.dst
    dst.a = src.a
    dst.b = src.b
    dst.imm = src.imm
    dst.aux = src.aux
    dst.sret = src.sret
    dst.tid = src.tid
    dst.line = src.line
}

fn ifconv_can_speculate(op: i64) -> bool {
    if op == IROp.ConstI || op == IROp.Mov || op == IROp.Cast || op == IROp.Neg || op == IROp.BitNot || op == IROp.LNot {
        return true
    }
    if op == IROp.Add || op == IROp.Sub || op == IROp.Mul || op == IROp.And ||
       op == IROp.Or || op == IROp.Xor || op == IROp.Shl || op == IROp.Sar || op == IROp.Shr ||
       op == IROp.UMulHi || op == IROp.SMulHi {
        return true
    }
    return false
}

fn opt_if_convert_fn(fi: i64) -> i64 {
    if g_funcs[fi].is_runtime_fn != 0 { return 0 }
    if g_opt_level < 2 || g_opt_size >= 2 { return 0 }
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    var vc    = g_funcs[fi].vreg_count
    if cnt <= 3 { return 0 }
    opt_ensure_vreg_cap(vc + 32)

    count_defs_and_uses(fi)

    // Pre-mark parameter home_vregs (defined implicitly at function entry)
    let sstart = g_funcs[fi].slot_start
    let scnt   = g_funcs[fi].slot_count
    var changed: i64 = 0
    var i: i64 = 0
    while i < cnt {
        opt_ensure_vreg_cap(vc + 8)
        let br = &g_ir[start + i]
        if br.op != IROp.BrZ && br.op != IROp.BrNZ { i += 1; continue }
        let cond_v = br.a
        let skip_lbl = br.imm
        if cond_v < 0 { i += 1; continue }

        // Scan up to 3 pure non-trapping GPR instructions after br to see if they end at Label skip_lbl or Jmp
        var k: i64 = i + 1
        var body_pos: [4]i64
        var body_cnt: i64 = 0
        var end_k: i64 = -1
        var is_ite: bool = false
        while k < cnt && body_cnt < 4 {
            let inst = &g_ir[start + k]
            let op = inst.op
            if op == IROp.Nop { k += 1; continue }
            if op == IROp.Label && inst.dst == skip_lbl {
                end_k = k
                break
            }
            if op == IROp.Jmp && body_cnt == 1 {
                end_k = k
                is_ite = true
                break
            }
            if !ifconv_can_speculate(op) || inst.dst < 0 || type_is_xmm(inst.tid) || type_is_aggregate(inst.tid) {
                break
            }
            if body_cnt < 3 {
                body_pos[body_cnt] = k
                body_cnt += 1
            } else {
                body_cnt = 4
                break
            }
            k += 1
        }

        // Pattern A: If-Then `BrZ/BrNZ cond, L_skip; [1..3 pure GPR insts]; Label L_skip`
        if !is_ite && end_k > i + 1 && body_cnt >= 1 && body_cnt <= 3 {
            let last_k = body_pos[body_cnt - 1]
            let last_inst = &g_ir[start + last_k]
            let target_v = last_inst.dst
            let target_tid = last_inst.tid
            if target_v >= 0 && target_v != cond_v {
                // Verify target_v has a prior definition (def_cnt >= 2 or param home_vreg)
                var has_prior: bool = (g_opt_def_cnt[target_v] >= 2)
                if !has_prior {
                    var si: i64 = 0
                    while si < scnt {
                        if g_all_slots[sstart + si].is_param != 0 && g_all_slots[sstart + si].home_vreg == target_v {
                            has_prior = true
                            break
                        }
                        si += 1
                    }
                }
                // Verify intermediate body insts only define fresh local temps (never target_v or cond_v)
                var ok: bool = has_prior
                var bi: i64 = 0
                while bi < body_cnt - 1 && ok {
                    let binst = &g_ir[start + body_pos[bi]]
                    let td = binst.dst
                    if td == target_v || td == cond_v || g_opt_def_cnt[td] != 1 { ok = false; break }
                    // Verify td is not used outside [i+1 .. last_k]
                    var u_in: i64 = 0
                    var uj: i64 = bi + 1
                    while uj < body_cnt {
                        let ui = &g_ir[start + body_pos[uj]]
                        if ui.a == td { u_in += 1 }
                        if ui.b == td { u_in += 1 }
                        if ui.sret == td { u_in += 1 }
                        if inst_uses_aux_vreg(ui) && ui.aux == td { u_in += 1 }
                        uj += 1
                    }
                    if u_in != g_opt_use_cnt[td] { ok = false; break }
                    bi += 1
                }
                if ok {
                    let cand_v = vc; vc += 1
                    let br_was_z = (br.op == IROp.BrZ)
                    let saved_line = br.line
                    last_inst.dst = cand_v
                    // Shift [i+1 .. last_k] up by 1 into [i .. last_k-1] so last_k holds Select
                    var s_idx: i64 = i
                    while s_idx < last_k {
                        ir_copy_inst(&g_ir[start + s_idx], &g_ir[start + s_idx + 1])
                        s_idx += 1
                    }
                    let sel = &g_ir[start + last_k]
                    sel.op = IROp.Select
                    sel.dst = target_v
                    sel.a = cond_v
                    if br_was_z { sel.b = cand_v; sel.aux = target_v }
                    else        { sel.b = target_v; sel.aux = cand_v }
                    sel.imm = 0
                    sel.sret = -1
                    sel.tid = target_tid
                    sel.line = saved_line

                    // If prev non-Nop before i is an integer Cmp defining cond_v (1 def, 1 use)
                    // and none of [i .. last_k-1] touch cond_v or write Cmp.a/Cmp.b, move Cmp to last_k-1 for fused cmovcc
                    var prev_k = i - 1
                    while prev_k >= 0 && g_ir[start + prev_k].op == IROp.Nop { prev_k -= 1 }
                    if prev_k >= 0 {
                        let cinst = &g_ir[start + prev_k]
                        if cinst.op >= IROp.Eq && cinst.op <= IROp.UGe &&
                           cinst.dst == cond_v && g_opt_def_cnt[cond_v] == 1 && g_opt_use_cnt[cond_v] == 1 {
                            var can_sink: bool = true
                            var sk = prev_k + 1
                            while sk < last_k {
                                let si_inst = &g_ir[start + sk]
                                if si_inst.op != IROp.Nop {
                                    if si_inst.a == cond_v || si_inst.b == cond_v ||
                                       si_inst.dst == cinst.a || si_inst.dst == cinst.b {
                                        can_sink = false; break
                                    }
                                }
                                sk += 1
                            }
                            if can_sink {
                                var saved_cmp: IRInst
                                ir_copy_inst(&saved_cmp, &g_ir[start + prev_k])
                                sk = prev_k
                                while sk < last_k - 1 {
                                    ir_copy_inst(&g_ir[start + sk], &g_ir[start + sk + 1])
                                    sk += 1
                                }
                                ir_copy_inst(&g_ir[start + last_k - 1], &saved_cmp)
                            }
                        }
                    }

                    changed += 1
                    i = end_k + 1
                    continue
                }
            }
        }

        // Pattern B: If-Then-Else `BrZ/BrNZ cond, L_else; [1 pure GPR inst]; Jmp L_end; Label L_else; [1 pure GPR inst]; Label L_end`
        if is_ite && body_cnt == 1 {
            let then_k = body_pos[0]
            let jmp_k  = end_k
            let end_lbl = g_ir[start + jmp_k].imm
            var l_else_k = jmp_k + 1
            while l_else_k < cnt && g_ir[start + l_else_k].op == IROp.Nop { l_else_k += 1 }
            if l_else_k < cnt && g_ir[start + l_else_k].op == IROp.Label && g_ir[start + l_else_k].dst == skip_lbl {
                var else_k = l_else_k + 1
                while else_k < cnt && g_ir[start + else_k].op == IROp.Nop { else_k += 1 }
                var l_end_k = else_k + 1
                while l_end_k < cnt && g_ir[start + l_end_k].op == IROp.Nop { l_end_k += 1 }
                if else_k < cnt && l_end_k < cnt &&
                   g_ir[start + l_end_k].op == IROp.Label && g_ir[start + l_end_k].dst == end_lbl {
                    let ti = &g_ir[start + then_k]
                    let ei = &g_ir[start + else_k]
                    if ifconv_can_speculate(ei.op) && ti.dst >= 0 && ti.dst == ei.dst &&
                       ti.dst != cond_v && !type_is_xmm(ei.tid) && !type_is_aggregate(ei.tid) {
                        // Verify L_else has ONLY 1 jump targeting it (namely br at i)
                        var else_refs: i64 = 0
                        var scan_k: i64 = 0
                        while scan_k < cnt {
                            let sop = g_ir[start + scan_k].op
                            if (sop == IROp.Jmp || sop == IROp.BrZ || sop == IROp.BrNZ) && g_ir[start + scan_k].imm == skip_lbl {
                                else_refs += 1
                            }
                            scan_k += 1
                        }
                        if else_refs == 1 {
                            let target_v = ti.dst
                            let target_tid = ti.tid
                            let br_was_z = (br.op == IROp.BrZ)
                            let saved_line = br.line
                            let cand_t = vc; vc += 1
                            let cand_f = vc; vc += 1
                            var saved_t: IRInst
                            var saved_e: IRInst
                            ir_copy_inst(&saved_t, &g_ir[start + then_k])
                            ir_copy_inst(&saved_e, &g_ir[start + else_k])
                            // Clear [i .. else_k] and lay out: cand_t, cand_f, Select
                            var ck = i
                            while ck <= else_k {
                                g_ir[start + ck].op = IROp.Nop
                                g_ir[start + ck].dst = -1
                                g_ir[start + ck].a = -1
                                g_ir[start + ck].b = -1
                                g_ir[start + ck].sret = -1
                                ck += 1
                            }
                            ir_copy_inst(&g_ir[start + i], &saved_t)
                            g_ir[start + i].dst = cand_t
                            ir_copy_inst(&g_ir[start + i + 1], &saved_e)
                            g_ir[start + i + 1].dst = cand_f
                            let sel_pos = i + 2
                            let sel = &g_ir[start + sel_pos]
                            sel.op = IROp.Select
                            sel.dst = target_v
                            sel.a = cond_v
                            if br_was_z { sel.b = cand_t; sel.aux = cand_f }
                            else        { sel.b = cand_f; sel.aux = cand_t }
                            sel.imm = 0
                            sel.sret = -1
                            sel.tid = target_tid
                            sel.line = saved_line

                            // Sink adjacent integer Cmp directly before Select for fused cmovcc
                            var prev_k = i - 1
                            while prev_k >= 0 && g_ir[start + prev_k].op == IROp.Nop { prev_k -= 1 }
                            if prev_k >= 0 {
                                let cinst = &g_ir[start + prev_k]
                                if cinst.op >= IROp.Eq && cinst.op <= IROp.UGe &&
                                   cinst.dst == cond_v && g_opt_def_cnt[cond_v] == 1 && g_opt_use_cnt[cond_v] == 1 {
                                    var can_sink: bool = true
                                    var sk = prev_k + 1
                                    while sk < sel_pos {
                                        let si_inst = &g_ir[start + sk]
                                        if si_inst.op != IROp.Nop {
                                            if si_inst.a == cond_v || si_inst.b == cond_v ||
                                               si_inst.dst == cinst.a || si_inst.dst == cinst.b {
                                                can_sink = false; break
                                            }
                                        }
                                        sk += 1
                                    }
                                    if can_sink {
                                        var saved_cmp: IRInst
                                        ir_copy_inst(&saved_cmp, &g_ir[start + prev_k])
                                        sk = prev_k
                                        while sk < sel_pos - 1 {
                                            ir_copy_inst(&g_ir[start + sk], &g_ir[start + sk + 1])
                                            sk += 1
                                        }
                                        ir_copy_inst(&g_ir[start + sel_pos - 1], &saved_cmp)
                                    }
                                }
                            }

                            changed += 1
                            i = l_end_k + 1
                            continue
                        }
                    }
                }
            }
        }
        i += 1
    }
    g_funcs[fi].vreg_count = vc
    return changed
}

// --- Intra-Block Dead-Source 2-Address Coalescing ---
// Collapses `t = Op1(x, y); ...; x = Op2(t, z)` (where old `x` is dead in [i+1..j])
// into `x = Op1(x, y); ...; x = Op2(x, z)`, eliminating redundant register moves & spills
fn opt_dead_src_coalesce_fn(fi: i64) -> i64 {
    if g_opt_level < 2 { return 0 }
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    if cnt <= 2 { return 0 }

    count_defs_and_uses(fi)

    var changed: i64 = 0
    var i: i64 = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        let op = inst.op
        if op == IROp.Add || op == IROp.Sub || op == IROp.Mul || op == IROp.And ||
           op == IROp.Or || op == IROp.Xor || op == IROp.Shl || op == IROp.Shr || op == IROp.Sar ||
           op == IROp.FAdd || op == IROp.FSub || op == IROp.FMul ||
           op == IROp.VAdd || op == IROp.VSub || op == IROp.VMul {
            let t = inst.dst
            if t >= 0 && g_opt_def_cnt[t] == 1 && g_opt_use_cnt[t] >= 1 && g_opt_use_cnt[t] <= 2 {
                // Find the unique consumer j of t in the same basic block
                var j: i64 = i + 1
                var found_j: i64 = -1
                var t_uses_found: i64 = 0
                while j < cnt && j - i <= 24 {
                    let ji = &g_ir[start + j]
                    let jop = ji.op
                    if jop == IROp.Nop { j += 1; continue }
                    if jop == IROp.Label || jop == IROp.Jmp || jop == IROp.BrZ || jop == IROp.BrNZ ||
                       jop == IROp.Ret || jop == IROp.Call || jop == IROp.CallExtern || jop == IROp.CallInd ||
                       jop == IROp.Syscall || jop == IROp.NullTrap || jop == IROp.BoundsTrap ||
                       jop == IROp.MemCheck || jop == IROp.ProvCheck ||
                       (jop >= IROp.AddOvfTrap && jop <= IROp.ShlOvfTrap) ||
                       (jop >= IROp.AtomicLoad && jop <= IROp.AtomicFence) ||
                       (jop >= IROp.MemCheckRange && jop <= IROp.RaceCheck) {
                        break
                    }
                    var u_here: i64 = 0
                    if ji.a == t { u_here += 1 }
                    if ji.b == t { u_here += 1 }
                    if ji.sret == t { u_here += 1 }
                    if inst_uses_aux_vreg(ji) && ji.aux == t { u_here += 1 }
                    if u_here > 0 {
                        t_uses_found += u_here
                        if t_uses_found == g_opt_use_cnt[t] && inst_has_vreg_dst(jop) && ji.dst >= 0 {
                            found_j = j
                        }
                        break
                    }
                    j += 1
                }
                if found_j > i {
                    let ji = &g_ir[start + found_j]
                    let x = ji.dst
                    let is_comm = (op == IROp.Add || op == IROp.Mul || op == IROp.And ||
                                   op == IROp.Or || op == IROp.Xor || op == IROp.FAdd ||
                                   op == IROp.FMul || op == IROp.VAdd || op == IROp.VMul)
                    if x >= 0 && x != t && (inst.a == x || (is_comm && inst.b == x)) &&
                       inst_dst_is_xmm(inst) == inst_dst_is_xmm(ji) &&
                       type_sizeof(inst.tid) == type_sizeof(ji.tid) {
                        // Verify x is NOT read or written in [i+1 .. found_j-1] AND NOT read by ji itself
                        var dead_x: bool = true
                        if ji.a == x || ji.b == x || ji.sret == x || (inst_uses_aux_vreg(ji) && ji.aux == x) {
                            dead_x = false
                        }
                        var m: i64 = i + 1
                        while m < found_j && dead_x {
                            let mi = &g_ir[start + m]
                            if mi.op != IROp.Nop {
                                if mi.a == x || mi.b == x || mi.sret == x ||
                                   (inst_uses_aux_vreg(mi) && mi.aux == x) ||
                                   (inst_has_vreg_dst(mi.op) && mi.dst == x) {
                                    dead_x = false
                                    break
                                }
                            }
                            m += 1
                        }
                        if dead_x {
                            inst.dst = x
                            if ji.a == t { ji.a = x }
                            if ji.b == t { ji.b = x }
                            if ji.sret == t { ji.sret = x }
                            if inst_uses_aux_vreg(ji) && ji.aux == t { ji.aux = x }
                            changed += 1
                        }
                    }
                }
            }
        }
        i += 1
    }
    return changed
}

fn optimize_program() {
    var fi: i64 = 0
    while fi < g_func_cnt {
        if g_funcs[fi].defined != 0 {
            if g_opt_level >= 1 {
                opt_mem2reg_fn(fi)
                var max_it: i64 = 2
                if g_opt_level >= 2 { max_it = 4 }
                var iter: i64 = 0
                while iter < max_it {
                    let c1 = opt_const_fold_fn(fi)
                    var c2: i64 = 0
                    if g_opt_level >= 2 {
                        c2 = opt_cse_fn(fi) + opt_load_fwd_fn(fi)
                    }
                    let c3 = opt_copy_dce_fn(fi)
                    g_stat_const_fold += c1
                    g_stat_cse += c2
                    g_stat_copy_prop += c3
                    if c1 + c2 + c3 == 0 { break }
                    iter += 1
                }
            }
        }
        fi += 1
    }
    // Second phase: cost-aware multi-block inlining + post-inline cleanup (-O2/-O3/-Os/-Oz)
    if g_opt_level >= 2 {
        fi = 0
        while fi < g_func_cnt {
            if g_funcs[fi].defined != 0 {
                if opt_inline_fn(fi) {
                    ir_reclaim_old()
                    var iter: i64 = 0
                    while iter < 3 {
                        let c1 = opt_const_fold_fn(fi)
                        let c2 = opt_cse_fn(fi) + opt_load_fwd_fn(fi)
                        let c3 = opt_copy_dce_fn(fi)
                        g_stat_const_fold += c1
                        g_stat_cse += c2
                        g_stat_copy_prop += c3
                        if c1 + c2 + c3 == 0 { break }
                        iter += 1
                    }
                }
            }
            fi += 1
        }
    }
    // Check elimination, loop inversion, constant div lowering, guarded LICM/check hoisting
    if g_opt_level >= 1 {
        fi = 0
        while fi < g_func_cnt {
            if g_funcs[fi].defined != 0 {
                opt_cfg_cleanup_fn(fi)
                if g_mem_mode >= 1 && g_funcs[fi].is_runtime_fn == 0 {
                    opt_mem_checks_fn(fi)
                }
                // Branchless if-conversion (If-Then / If-Then-Else -> Select / cmovcc)
                if g_opt_level >= 2 && g_opt_size < 2 {
                    if opt_if_convert_fn(fi) > 0 {
                        opt_copy_dce_fn(fi)
                        opt_cfg_cleanup_fn(fi)
                    }
                }
                // Skip code-expanding loop inversion & div lowering when optimizing for size (-Os / -Oz)
                if g_opt_level >= 2 && g_opt_size == 0 {
                    if opt_div_lower_fn(fi) > 0 {
                        ir_reclaim_old()
                        opt_const_fold_fn(fi)
                        opt_cse_fn(fi)
                        opt_copy_dce_fn(fi)
                    }
                    var li: i64 = 0
                    while li < 8 {
                        if opt_loop_invert_once(fi) == 0 { break }
                        ir_reclaim_old()
                        li += 1
                    }
                    opt_cfg_cleanup_fn(fi)
                    var max_hi: i64 = 8
                    if g_mem_mode >= 2 { max_hi = 12 }
                    var hi: i64 = 0
                    while hi < max_hi {
                        if opt_licm_and_checks_once(fi) == 0 { break }
                        ir_reclaim_old()
                        if g_mem_mode >= 2 && g_funcs[fi].is_runtime_fn == 0 {
                            opt_cse_fn(fi)
                            opt_mem_checks_fn(fi)
                        }
                        if opt_load_fwd_fn(fi) > 0 {
                            opt_copy_dce_fn(fi)
                        }
                        hi += 1
                    }
                    if (li > 0 || hi > 0) && g_mem_mode >= 1 && g_funcs[fi].is_runtime_fn == 0 {
                        opt_mem_checks_fn(fi)
                    }
                    if g_mem_mode >= 2 && g_rt_fn_try_range >= 0 && g_funcs[fi].is_runtime_fn == 0 {
                        let lmax_s = g_funcs[fi].label_count
                        opt_ensure_lbl_cap(lmax_s + 16)
                        var lds: i64 = 0
                        while lds < g_opt_lbl_cap { g_lp_done[lds] = 0; lds += 1 }
                        var si: i64 = 0
                        while si < 4 {
                            if opt_spec_masked_check_once(fi) == 0 { break }
                            ir_reclaim_old()
                            opt_copy_dce_fn(fi)
                            si += 1
                        }
                        if si > 0 {
                            var hi2: i64 = 0
                            while hi2 < 4 {
                                if opt_licm_and_checks_once(fi) == 0 { break }
                                ir_reclaim_old()
                                hi2 += 1
                            }
                        }
                    }
                    // Drop in-loop MemChecks already proven by a range check hoisted into the preheader
                    if g_mem_mode >= 2 && g_funcs[fi].is_runtime_fn == 0 {
                        if opt_range_cover_fn(fi) > 0 {
                            opt_copy_dce_fn(fi)
                        }
                    }
                }
            }
            fi += 1
        }
    }
    // Pre-vec SIB fold -> auto-vectorization -> bounded loop unrolling -> post SIB + DCE
    if g_opt_level >= 1 {
        fi = 0
        while fi < g_func_cnt {
            if g_funcs[fi].defined != 0 {
                var aiter: i64 = 0
                while aiter < 2 {
                    let ca = opt_addr_fold_fn(fi)
                    g_stat_addr_fold += ca
                    if ca == 0 { break }
                    var diter: i64 = 0
                    while diter < 4 {
                        let cd = opt_copy_dce_fn(fi)
                        g_stat_copy_prop += cd
                        if cd == 0 { break }
                        diter += 1
                    }
                    aiter += 1
                }
                if g_opt_level >= 2 && g_opt_size == 0 && g_funcs[fi].is_runtime_fn == 0 {
                    let lmax = g_funcs[fi].label_count
                    opt_ensure_lbl_cap(lmax + 16)
                    var ld: i64 = 0
                    while ld < g_opt_lbl_cap { g_lp_done[ld] = 0; ld += 1 }
                    var max_loops: i64 = 2
                    if g_opt_level >= 3 { max_loops = 4 }
                    var viter: i64 = 0
                    while viter < max_loops {
                        let av1 = opt_autovec_once(fi)
                        var av2: i64 = 0
                        if av1 == 0 { av2 = opt_autovec_reduce_once(fi) }
                        if av1 + av2 == 0 { break }
                        ir_reclaim_old()
                        viter += 1
                    }
                    var uiter: i64 = 0
                    var did_unroll: i64 = 0
                    while uiter < max_loops {
                        if opt_unroll_once(fi) == 0 { break }
                        ir_reclaim_old()
                        did_unroll += 1
                        uiter += 1
                    }
                    if did_unroll > 0 || viter > 0 {
                        var piter: i64 = 0
                        while piter < 2 {
                            let ca = opt_addr_fold_fn(fi)
                            g_stat_addr_fold += ca
                            let cd = opt_copy_dce_fn(fi)
                            g_stat_copy_prop += cd
                            if ca + cd == 0 { break }
                            piter += 1
                        }
                    }
                }
                // Final intra-block dead-source 2-address coalescing (eliminates mov bounces in hot loops)
                if g_opt_level >= 2 {
                    var citer: i64 = 0
                    while citer < 2 {
                        if opt_dead_src_coalesce_fn(fi) == 0 { break }
                        citer += 1
                    }
                }
            }
            fi += 1
        }
    }
}
