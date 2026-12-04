// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// FicshScript Compiler (ficshc) - Frontend Part 2: Expressions, Stmts & Lowering

struct ExprVal {
    vreg: i64,      // value vreg, or addr vreg if is_lval != 0 and slot_idx < 0
    tid: i64,       // TypeId
    is_lval: i64,   // 1 if lvalue
    slot_idx: i64,  // >= 0 if direct scalar local slot (not yet addr-taken)
    is_const: i64,  // 1 if immutable (`let`, rodata `const`, or deref through `*const T`)
}

// Per-function lowering state
var g_cur_fn_idx: i64 = 0
var g_cur_slot_base: i64 = 0
var g_cur_slot_cnt: i64 = 0

// Growable lexical scope, defer, loop, and reachability scratch buffers
var g_scope_slot_mark: *i64 = 0
var g_scope_defer_mark: *i64 = 0
var g_scope_cap: i64 = 0
var g_scope_depth: i64 = 0

var g_defer_tok_pos: *i64 = 0
var g_defer_cap: i64 = 0
var g_defer_cnt: i64 = 0

// Loop break/continue target stacks
var g_loop_cont_lbl: *i64 = 0
var g_loop_brk_lbl: *i64 = 0
var g_loop_defer_mark: *i64 = 0
var g_loop_cap: i64 = 0
var g_loop_depth: i64 = 0

var g_fe_lbl_reach: *u8 = 0
var g_fe_lbl_cap: i64 = 0

fn frontend_expr_init() {
    g_scope_cap = 128
    g_scope_slot_mark  = mmap_alloc_buf(g_scope_cap, sizeof(i64)) as *i64
    g_scope_defer_mark = mmap_alloc_buf(g_scope_cap, sizeof(i64)) as *i64
    g_scope_depth = 0

    g_defer_cap = 256
    g_defer_tok_pos = mmap_alloc_buf(g_defer_cap, sizeof(i64)) as *i64
    g_defer_cnt = 0

    g_loop_cap = 128
    g_loop_cont_lbl   = mmap_alloc_buf(g_loop_cap, sizeof(i64)) as *i64
    g_loop_brk_lbl    = mmap_alloc_buf(g_loop_cap, sizeof(i64)) as *i64
    g_loop_defer_mark = mmap_alloc_buf(g_loop_cap, sizeof(i64)) as *i64
    g_loop_depth = 0

    g_fe_lbl_cap = 1024
    g_fe_lbl_reach = mmap_alloc_buf(g_fe_lbl_cap, sizeof(u8))
}

fn defer_push(pos: i64) {
    if g_defer_cnt >= g_defer_cap {
        g_defer_tok_pos = mmap_grow_buf(g_defer_tok_pos as *u8, g_defer_cap, sizeof(i64), g_defer_cnt + 1, &g_defer_cap) as *i64
    }
    g_defer_tok_pos[g_defer_cnt] = pos
    g_defer_cnt += 1
}

fn loop_push(cont_lbl: i64, brk_lbl: i64, dmark: i64) {
    if g_loop_depth >= g_loop_cap {
        let old_cap = g_loop_cap
        var ncap = old_cap
        g_loop_cont_lbl   = mmap_grow_buf(g_loop_cont_lbl as *u8, old_cap, sizeof(i64), g_loop_depth + 1, &ncap) as *i64
        g_loop_brk_lbl    = mmap_grow_buf(g_loop_brk_lbl as *u8, old_cap, sizeof(i64), g_loop_depth + 1, &ncap) as *i64
        g_loop_defer_mark = mmap_grow_buf(g_loop_defer_mark as *u8, old_cap, sizeof(i64), g_loop_depth + 1, &g_loop_cap) as *i64
    }
    g_loop_cont_lbl[g_loop_depth] = cont_lbl
    g_loop_brk_lbl[g_loop_depth] = brk_lbl
    g_loop_defer_mark[g_loop_depth] = dmark
    g_loop_depth += 1
}

fn fn_add_slot(nhash: u64, tid: i64, is_param: i64, param_idx: i64) -> i64 {
    let idx = g_cur_slot_cnt
    let gidx = g_cur_slot_base + idx
    all_slots_ensure_cap(gidx + 1)
    g_cur_slot_cnt += 1
    g_all_slot_cnt = g_cur_slot_base + g_cur_slot_cnt
    g_all_slots[gidx].name_hash = nhash
    g_all_slots[gidx].type_id = tid
    g_all_slots[gidx].stack_off = 0
    g_all_slots[gidx].addr_taken = type_is_aggregate(tid) as i64
    g_all_slots[gidx].home_vreg = -1
    g_all_slots[gidx].is_param = is_param
    g_all_slots[gidx].param_idx = param_idx
    g_all_slots[gidx].is_const = 0
    return idx
}

fn fn_find_slot(nhash: u64) -> i64 {
    if nhash == 0 { return -1 }
    var i = g_cur_slot_cnt - 1
    while i >= 0 {
        if g_all_slots[g_cur_slot_base + i].name_hash == nhash {
            return i
        }
        i -= 1
    }
    return -1
}

fn scope_push() {
    if g_scope_depth >= g_scope_cap {
        let old_cap = g_scope_cap
        var ncap = old_cap
        g_scope_slot_mark  = mmap_grow_buf(g_scope_slot_mark as *u8, old_cap, sizeof(i64), g_scope_depth + 1, &ncap) as *i64
        g_scope_defer_mark = mmap_grow_buf(g_scope_defer_mark as *u8, old_cap, sizeof(i64), g_scope_depth + 1, &g_scope_cap) as *i64
    }
    g_scope_slot_mark[g_scope_depth] = g_cur_slot_cnt
    g_scope_defer_mark[g_scope_depth] = g_defer_cnt
    g_scope_depth += 1
}

fn run_defers_down_to(target_cnt: i64) {
    var i = g_defer_cnt - 1
    while i >= target_cnt {
        let saved_pos = g_tok_pos
        let saved_defer = g_defer_cnt
        g_tok_pos = g_defer_tok_pos[i]
        // Lower the deferred statement (temporarily prevent re-running same defers)
        g_defer_cnt = i
        lower_stmt()
        g_defer_cnt = saved_defer
        g_tok_pos = saved_pos
        i -= 1
    }
}

fn scope_pop() {
    g_scope_depth -= 1
    let dmark = g_scope_defer_mark[g_scope_depth]
    run_defers_down_to(dmark)
    g_defer_cnt = dmark
    // Hide popped names while keeping every slot index alive for IR & regalloc
    var i = g_scope_slot_mark[g_scope_depth]
    while i < g_cur_slot_cnt {
        g_all_slots[g_cur_slot_base + i].name_hash = 0 as u64
        i += 1
    }
}

// Convert ExprVal -> materialized address vreg (marks local addr_taken if needed)
fn expr_materialize_addr(e: *ExprVal) -> i64 {
    if e.is_lval == 0 {
        tok_die("expression is not addressable / assignable")
    }
    if e.slot_idx >= 0 {
        g_all_slots[g_cur_slot_base + e.slot_idx].addr_taken = 1
        let av = ir_new_vreg(type_make_ptr(e.tid, 0))
        ir_emit(IROp.LeaLocal, av, -1, -1, e.slot_idx, type_make_ptr(e.tid, 0))
        e.vreg = av
        e.slot_idx = -1
        return av
    }
    return e.vreg
}

// Ensure ExprVal holds an rvalue (for scalars: loads from slot or pointer; aggregates keep addr)
fn expr_to_rval(e: *ExprVal) -> i64 {
    if e.is_lval == 0 {
        e.is_const = 0
        return e.vreg
    }
    e.is_lval = 0
    e.is_const = 0
    if type_is_aggregate(e.tid) {
        if e.slot_idx >= 0 {
            let av = ir_new_vreg(type_make_ptr(e.tid, 0))
            g_all_slots[g_cur_slot_base + e.slot_idx].addr_taken = 1
            ir_emit(IROp.LeaLocal, av, -1, -1, e.slot_idx, type_make_ptr(e.tid, 0))
            e.vreg = av
            e.slot_idx = -1
        }
        return e.vreg
    }
    if e.slot_idx >= 0 {
        let v = ir_new_vreg(e.tid)
        ir_emit(IROp.SlotLoad, v, -1, -1, e.slot_idx, e.tid)
        e.vreg = v
        e.slot_idx = -1
        return v
    }
    let v = ir_new_vreg(e.tid)
    ir_emit(IROp.Load, v, e.vreg, -1, 0, e.tid)
    e.vreg = v
    return v
}

fn emit_cast_if_needed(v: i64, from_tid: i64, to_tid: i64) -> i64 {
    if from_tid == to_tid {
        return v
    }
    let dst = ir_new_vreg(to_tid)
    ir_emit(IROp.Cast, dst, v, -1, from_tid, to_tid)
    return dst
}

fn emit_const_i(val: i64, tid: i64) -> i64 {
    let v = ir_new_vreg(tid)
    ir_emit(IROp.ConstI, v, -1, -1, val, tid)
    return v
}

// Expression Lowering (Full Precedence)
fn lower_rval(out: *ExprVal) {
    lower_expr(out)
    expr_to_rval(out)
}

fn lower_expr(out: *ExprVal) {
    lower_or(out)
}

fn lower_or(out: *ExprVal) {
    lower_and(out)
    if tok_kind() != TokKind.Or {
        return
    }
    expr_to_rval(out)
    let res = ir_new_vreg(TID_BOOL)
    while tok_kind() == TokKind.Or {
        tok_adv()
        let lbl_true = ir_new_label()
        let lbl_end = ir_new_label()
        ir_emit(IROp.BrNZ, -1, out.vreg, -1, lbl_true, TID_BOOL)
        var rhs: ExprVal
        lower_and(&rhs)
        expr_to_rval(&rhs)
        let nb = emit_cast_if_needed(rhs.vreg, rhs.tid, TID_BOOL)
        ir_emit(IROp.Mov, res, nb, -1, 0, TID_BOOL)
        ir_emit(IROp.Jmp, -1, -1, -1, lbl_end, TID_VOID)
        ir_emit(IROp.Label, lbl_true, -1, -1, 0, TID_VOID)
        let one = emit_const_i(1, TID_BOOL)
        ir_emit(IROp.Mov, res, one, -1, 0, TID_BOOL)
        ir_emit(IROp.Label, lbl_end, -1, -1, 0, TID_VOID)
        out.vreg = res
        out.tid = TID_BOOL
        out.is_lval = 0
        out.slot_idx = -1
    }
}

fn lower_and(out: *ExprVal) {
    lower_bitor(out)
    if tok_kind() != TokKind.And {
        return
    }
    expr_to_rval(out)
    let res = ir_new_vreg(TID_BOOL)
    while tok_kind() == TokKind.And {
        tok_adv()
        let lbl_false = ir_new_label()
        let lbl_end = ir_new_label()
        ir_emit(IROp.BrZ, -1, out.vreg, -1, lbl_false, TID_BOOL)
        var rhs: ExprVal
        lower_bitor(&rhs)
        expr_to_rval(&rhs)
        let nb = emit_cast_if_needed(rhs.vreg, rhs.tid, TID_BOOL)
        ir_emit(IROp.Mov, res, nb, -1, 0, TID_BOOL)
        ir_emit(IROp.Jmp, -1, -1, -1, lbl_end, TID_VOID)
        ir_emit(IROp.Label, lbl_false, -1, -1, 0, TID_VOID)
        let zero = emit_const_i(0, TID_BOOL)
        ir_emit(IROp.Mov, res, zero, -1, 0, TID_BOOL)
        ir_emit(IROp.Label, lbl_end, -1, -1, 0, TID_VOID)
        out.vreg = res
        out.tid = TID_BOOL
        out.is_lval = 0
        out.slot_idx = -1
    }
}

fn lower_bitor(out: *ExprVal) {
    lower_bitxor(out)
    while tok_kind() == TokKind.Pipe {
        expr_to_rval(out)
        tok_adv()
        var rhs: ExprVal
        lower_bitxor(&rhs)
        expr_to_rval(&rhs)
        let dst = ir_new_vreg(out.tid)
        if type_is_simd(out.tid) {
            ir_emit(IROp.VOr, dst, out.vreg, rhs.vreg, 0, out.tid)
        } else {
            ir_emit(IROp.Or, dst, out.vreg, rhs.vreg, 0, out.tid)
        }
        out.vreg = dst
    }
}

fn lower_bitxor(out: *ExprVal) {
    lower_bitand(out)
    while tok_kind() == TokKind.Caret {
        expr_to_rval(out)
        tok_adv()
        var rhs: ExprVal
        lower_bitand(&rhs)
        expr_to_rval(&rhs)
        let dst = ir_new_vreg(out.tid)
        if type_is_simd(out.tid) {
            ir_emit(IROp.VXor, dst, out.vreg, rhs.vreg, 0, out.tid)
        } else {
            ir_emit(IROp.Xor, dst, out.vreg, rhs.vreg, 0, out.tid)
        }
        out.vreg = dst
    }
}

fn lower_bitand(out: *ExprVal) {
    lower_eq(out)
    while tok_kind() == TokKind.Amp {
        expr_to_rval(out)
        tok_adv()
        var rhs: ExprVal
        lower_eq(&rhs)
        expr_to_rval(&rhs)
        let dst = ir_new_vreg(out.tid)
        if type_is_simd(out.tid) {
            ir_emit(IROp.VAnd, dst, out.vreg, rhs.vreg, 0, out.tid)
        } else {
            ir_emit(IROp.And, dst, out.vreg, rhs.vreg, 0, out.tid)
        }
        out.vreg = dst
    }
}

// Promote float operands to common precision (f32 vs f64)
fn promote_floats(a: *ExprVal, b: *ExprVal) -> i64 {
    if a.tid == TID_F64 || b.tid == TID_F64 {
        if a.tid != TID_F64 { a.vreg = emit_cast_if_needed(a.vreg, a.tid, TID_F64); a.tid = TID_F64 }
        if b.tid != TID_F64 { b.vreg = emit_cast_if_needed(b.vreg, b.tid, TID_F64); b.tid = TID_F64 }
        return TID_F64
    }
    if a.tid != TID_F32 { a.vreg = emit_cast_if_needed(a.vreg, a.tid, TID_F32); a.tid = TID_F32 }
    if b.tid != TID_F32 { b.vreg = emit_cast_if_needed(b.vreg, b.tid, TID_F32); b.tid = TID_F32 }
    return TID_F32
}

fn lower_eq(out: *ExprVal) {
    lower_rel(out)
    while tok_kind() == TokKind.Eq || tok_kind() == TokKind.Ne {
        let k = tok_kind()
        expr_to_rval(out)
        tok_adv()
        var rhs: ExprVal
        lower_rel(&rhs)
        expr_to_rval(&rhs)
        let dst = ir_new_vreg(TID_BOOL)
        if type_is_float(out.tid) || type_is_float(rhs.tid) {
            let ft = promote_floats(out, &rhs)
            if k == TokKind.Eq { ir_emit(IROp.FEq, dst, out.vreg, rhs.vreg, 0, ft) }
            else               { ir_emit(IROp.FNe, dst, out.vreg, rhs.vreg, 0, ft) }
        } else {
            if k == TokKind.Eq { ir_emit(IROp.Eq, dst, out.vreg, rhs.vreg, 0, TID_BOOL) }
            else               { ir_emit(IROp.Ne, dst, out.vreg, rhs.vreg, 0, TID_BOOL) }
        }
        out.vreg = dst
        out.tid = TID_BOOL
    }
}

fn lower_rel(out: *ExprVal) {
    lower_shift(out)
    while tok_kind() == TokKind.Lt || tok_kind() == TokKind.Le ||
          tok_kind() == TokKind.Gt || tok_kind() == TokKind.Ge {
        let k = tok_kind()
        expr_to_rval(out)
        tok_adv()
        var rhs: ExprVal
        lower_shift(&rhs)
        expr_to_rval(&rhs)
        let dst = ir_new_vreg(TID_BOOL)
        if type_is_float(out.tid) || type_is_float(rhs.tid) {
            let ft = promote_floats(out, &rhs)
            if k == TokKind.Lt      { ir_emit(IROp.FLt, dst, out.vreg, rhs.vreg, 0, ft) }
            else if k == TokKind.Le { ir_emit(IROp.FLe, dst, out.vreg, rhs.vreg, 0, ft) }
            else if k == TokKind.Gt { ir_emit(IROp.FGt, dst, out.vreg, rhs.vreg, 0, ft) }
            else                    { ir_emit(IROp.FGe, dst, out.vreg, rhs.vreg, 0, ft) }
        } else {
            let u = type_is_unsigned(out.tid) || type_is_unsigned(rhs.tid)
            if u {
                if k == TokKind.Lt      { ir_emit(IROp.ULt, dst, out.vreg, rhs.vreg, 0, TID_BOOL) }
                else if k == TokKind.Le { ir_emit(IROp.ULe, dst, out.vreg, rhs.vreg, 0, TID_BOOL) }
                else if k == TokKind.Gt { ir_emit(IROp.UGt, dst, out.vreg, rhs.vreg, 0, TID_BOOL) }
                else                    { ir_emit(IROp.UGe, dst, out.vreg, rhs.vreg, 0, TID_BOOL) }
            } else {
                if k == TokKind.Lt      { ir_emit(IROp.SLt, dst, out.vreg, rhs.vreg, 0, TID_BOOL) }
                else if k == TokKind.Le { ir_emit(IROp.SLe, dst, out.vreg, rhs.vreg, 0, TID_BOOL) }
                else if k == TokKind.Gt { ir_emit(IROp.SGt, dst, out.vreg, rhs.vreg, 0, TID_BOOL) }
                else                    { ir_emit(IROp.SGe, dst, out.vreg, rhs.vreg, 0, TID_BOOL) }
            }
        }
        out.vreg = dst
        out.tid = TID_BOOL
    }
}

fn lower_shift(out: *ExprVal) {
    lower_add(out)
    while tok_kind() == TokKind.Shl || tok_kind() == TokKind.Shr {
        let k = tok_kind()
        expr_to_rval(out)
        tok_adv()
        var rhs: ExprVal
        lower_add(&rhs)
        expr_to_rval(&rhs)
        let dst = ir_new_vreg(out.tid)
        if k == TokKind.Shl {
            ir_emit(IROp.Shl, dst, out.vreg, rhs.vreg, 0, out.tid)
        } else if type_is_unsigned(out.tid) {
            ir_emit(IROp.Shr, dst, out.vreg, rhs.vreg, 0, out.tid)
        } else {
            ir_emit(IROp.Sar, dst, out.vreg, rhs.vreg, 0, out.tid)
        }
        out.vreg = dst
    }
}

fn lower_add(out: *ExprVal) {
    lower_mul(out)
    while tok_kind() == TokKind.Plus || tok_kind() == TokKind.Minus {
        let k = tok_kind()
        expr_to_rval(out)
        tok_adv()
        var rhs: ExprVal
        lower_mul(&rhs)
        expr_to_rval(&rhs)

        if type_is_simd(out.tid) {
            let dst = ir_new_vreg(out.tid)
            if k == TokKind.Plus { ir_emit(IROp.VAdd, dst, out.vreg, rhs.vreg, 0, out.tid) }
            else                 { ir_emit(IROp.VSub, dst, out.vreg, rhs.vreg, 0, out.tid) }
            out.vreg = dst
            continue
        }
        if type_is_float(out.tid) || type_is_float(rhs.tid) {
            let ft = promote_floats(out, &rhs)
            let dst = ir_new_vreg(ft)
            if k == TokKind.Plus { ir_emit(IROp.FAdd, dst, out.vreg, rhs.vreg, 0, ft) }
            else                 { ir_emit(IROp.FSub, dst, out.vreg, rhs.vreg, 0, ft) }
            out.vreg = dst
            out.tid = ft
            continue
        }
        // Pointer arithmetic (ptr +/- int, ptr - ptr)
        if type_is_ptr(out.tid) || type_is_array(out.tid) {
            let elem_tid = g_types[out.tid].inner
            let esz = type_sizeof(elem_tid)
            if k == TokKind.Minus && (type_is_ptr(rhs.tid) || type_is_array(rhs.tid)) {
                let diff = ir_new_vreg(TID_I64)
                ir_emit(IROp.Sub, diff, out.vreg, rhs.vreg, 0, TID_I64)
                if esz > 1 {
                    let csz = emit_const_i(esz, TID_I64)
                    let q = ir_new_vreg(TID_I64)
                    ir_emit(IROp.SDiv, q, diff, csz, 0, TID_I64)
                    out.vreg = q
                } else {
                    out.vreg = diff
                }
                out.tid = TID_I64
                continue
            }
            var off_v = rhs.vreg
            if esz > 1 {
                let csz = emit_const_i(esz, TID_I64)
                off_v = ir_new_vreg(TID_I64)
                ir_emit(IROp.Mul, off_v, rhs.vreg, csz, 0, TID_I64)
            }
            var pflags: i64 = 0
            if type_is_ptr(out.tid) {
                pflags = g_types[out.tid].flags & 1
            } else if out.is_const != 0 {
                pflags = 1
            }
            let res_tid = type_make_ptr(elem_tid, pflags)
            let dst = ir_new_vreg(res_tid)
            if k == TokKind.Plus { ir_emit(IROp.Add, dst, out.vreg, off_v, 0, res_tid) }
            else                 { ir_emit(IROp.Sub, dst, out.vreg, off_v, 0, res_tid) }
            out.vreg = dst
            out.tid = res_tid
            out.is_const = 0
            continue
        }
        let dst = ir_new_vreg(out.tid)
        if k == TokKind.Plus { ir_emit(IROp.Add, dst, out.vreg, rhs.vreg, 0, out.tid) }
        else                 { ir_emit(IROp.Sub, dst, out.vreg, rhs.vreg, 0, out.tid) }
        out.vreg = dst
    }
}

fn lower_mul(out: *ExprVal) {
    lower_cast(out)
    while tok_kind() == TokKind.Star || tok_kind() == TokKind.Slash || tok_kind() == TokKind.Percent {
        if tok_kind() == TokKind.Star && g_tok_pos > 0 && g_toks[g_tok_pos].line != g_toks[g_tok_pos - 1].line {
            break
        }
        let k = tok_kind()
        expr_to_rval(out)
        tok_adv()
        var rhs: ExprVal
        lower_cast(&rhs)
        expr_to_rval(&rhs)

        if type_is_simd(out.tid) {
            let dst = ir_new_vreg(out.tid)
            if k == TokKind.Star { ir_emit(IROp.VMul, dst, out.vreg, rhs.vreg, 0, out.tid) }
            else                 { ir_emit(IROp.VDiv, dst, out.vreg, rhs.vreg, 0, out.tid) }
            out.vreg = dst
            continue
        }
        if type_is_float(out.tid) || type_is_float(rhs.tid) {
            let ft = promote_floats(out, &rhs)
            let dst = ir_new_vreg(ft)
            if k == TokKind.Star { ir_emit(IROp.FMul, dst, out.vreg, rhs.vreg, 0, ft) }
            else                 { ir_emit(IROp.FDiv, dst, out.vreg, rhs.vreg, 0, ft) }
            out.vreg = dst
            out.tid = ft
            continue
        }
        let dst = ir_new_vreg(out.tid)
        let u = type_is_unsigned(out.tid)
        if k == TokKind.Star {
            ir_emit(IROp.Mul, dst, out.vreg, rhs.vreg, 0, out.tid)
        } else if k == TokKind.Slash {
            if u { ir_emit(IROp.UDiv, dst, out.vreg, rhs.vreg, 0, out.tid) }
            else { ir_emit(IROp.SDiv, dst, out.vreg, rhs.vreg, 0, out.tid) }
        } else {
            if u { ir_emit(IROp.URem, dst, out.vreg, rhs.vreg, 0, out.tid) }
            else { ir_emit(IROp.SRem, dst, out.vreg, rhs.vreg, 0, out.tid) }
        }
        out.vreg = dst
    }
}

fn lower_cast(out: *ExprVal) {
    lower_unary(out)
    while tok_kind() == TokKind.KwAs {
        expr_to_rval(out)
        tok_adv()
        let dst_tid = parse_type()
        out.vreg = emit_cast_if_needed(out.vreg, out.tid, dst_tid)
        out.tid = dst_tid
        out.is_lval = 0
        out.slot_idx = -1
    }
}

fn lower_unary(out: *ExprVal) {
    let k = tok_kind()
    if k == TokKind.Minus {
        tok_adv()
        lower_unary(out)
        expr_to_rval(out)
        let dst = ir_new_vreg(out.tid)
        if type_is_float(out.tid) {
            ir_emit(IROp.FNeg, dst, out.vreg, -1, 0, out.tid)
        } else {
            ir_emit(IROp.Neg, dst, out.vreg, -1, 0, out.tid)
        }
        out.vreg = dst
        return
    }
    if k == TokKind.Bang {
        tok_adv()
        lower_unary(out)
        expr_to_rval(out)
        let dst = ir_new_vreg(TID_BOOL)
        ir_emit(IROp.LNot, dst, out.vreg, -1, 0, TID_BOOL)
        out.vreg = dst
        out.tid = TID_BOOL
        return
    }
    if k == TokKind.Tilde {
        tok_adv()
        lower_unary(out)
        expr_to_rval(out)
        let dst = ir_new_vreg(out.tid)
        ir_emit(IROp.BitNot, dst, out.vreg, -1, 0, out.tid)
        out.vreg = dst
        return
    }
    if k == TokKind.Amp {
        tok_adv()
        lower_unary(out)
        let av = expr_materialize_addr(out)
        let pflags = out.is_const
        out.vreg = av
        if type_is_array(out.tid) {
            out.tid = type_make_ptr(g_types[out.tid].inner, pflags)
        } else {
            out.tid = type_make_ptr(out.tid, pflags)
        }
        out.is_lval = 0
        out.slot_idx = -1
        out.is_const = 0
        return
    }
    if k == TokKind.Star {
        tok_adv()
        lower_unary(out)
        expr_to_rval(out)
        if !type_is_ptr(out.tid) {
            tok_die("cannot dereference non-pointer type")
        }
        let was_const = g_types[out.tid].flags & 1
        out.tid = g_types[out.tid].inner
        out.is_lval = 1
        out.slot_idx = -1
        out.is_const = was_const
        return
    }
    lower_postfix(out)
}

fn lower_postfix(out: *ExprVal) {
    lower_primary(out)
    while true {
        let k = tok_kind()
        // .field (struct, *struct auto-deref, or slice .ptr / .len)
        if k == TokKind.Dot {
            tok_adv()
            let ft = cur_tok()
            let fhash = fnv1a(ft.ptr, ft.len)
            tok_adv()

            // Slice .ptr and .len
            if type_is_slice(out.tid) {
                let was_lval = out.is_lval
                var base: i64 = 0
                if was_lval != 0 {
                    base = expr_materialize_addr(out)
                } else {
                    base = out.vreg
                }
                if str_eq_cstr(ft.ptr, ft.len, "ptr") {
                    let pt = type_make_ptr(g_types[out.tid].inner, 0)
                    if was_lval != 0 {
                        out.vreg = base
                        out.tid = pt
                        out.is_lval = 1
                        out.slot_idx = -1
                    } else {
                        let pv = ir_new_vreg(pt)
                        ir_emit(IROp.Load, pv, base, -1, 0, pt)
                        out.vreg = pv
                        out.tid = pt
                        out.is_lval = 0
                        out.slot_idx = -1
                        out.is_const = 0
                    }
                    continue
                }
                if str_eq_cstr(ft.ptr, ft.len, "len") {
                    let c8 = emit_const_i(8, TID_I64)
                    let lp = ir_new_vreg(type_make_ptr(TID_I64, 0))
                    ir_emit(IROp.Add, lp, base, c8, 0, type_make_ptr(TID_I64, 0))
                    if was_lval != 0 {
                        out.vreg = lp
                        out.tid = TID_I64
                        out.is_lval = 1
                        out.slot_idx = -1
                    } else {
                        let lv = ir_new_vreg(TID_I64)
                        ir_emit(IROp.Load, lv, lp, -1, 0, TID_I64)
                        out.vreg = lv
                        out.tid = TID_I64
                        out.is_lval = 0
                        out.slot_idx = -1
                        out.is_const = 0
                    }
                    continue
                }
                tok_die("slice only has .ptr and .len fields")
            }

            // Auto-deref *Struct or field access on addressable/rvalue Struct/Union
            var base_addr: i64 = 0
            var field_const: i64 = out.is_const
            var res_lval: i64 = 1
            if type_is_ptr(out.tid) {
                field_const = g_types[out.tid].flags & 1
                base_addr = expr_to_rval(out)
                out.tid = g_types[out.tid].inner
            } else if out.is_lval != 0 {
                base_addr = expr_materialize_addr(out)
            } else if type_is_struct_like(out.tid) {
                // Struct/union rvalue (e.g. call return or struct literal): out.vreg holds temp stack addr
                base_addr = out.vreg
                res_lval = 0
                field_const = 0
            } else {
                base_addr = expr_materialize_addr(out)
            }
            if !type_is_struct_like(out.tid) {
                tok_die("field access on non-struct type")
            }
            let sid = g_types[out.tid].count
            let fi = field_find(sid, fhash)
            if fi < 0 {
                tok_die("unknown struct field")
            }
            let foff = g_fields[fi].offset
            let ftid = g_fields[fi].type_id
            var faddr = base_addr
            if foff != 0 {
                let coff = emit_const_i(foff, TID_I64)
                faddr = ir_new_vreg(type_make_ptr(ftid, field_const))
                ir_emit(IROp.Add, faddr, base_addr, coff, 0, type_make_ptr(ftid, field_const))
            }
            if res_lval != 0 {
                out.vreg = faddr
                out.tid = ftid
                out.is_lval = 1
                out.slot_idx = -1
                out.is_const = field_const
            } else if type_is_aggregate(ftid) {
                out.vreg = faddr
                out.tid = ftid
                out.is_lval = 0
                out.slot_idx = -1
                out.is_const = 0
            } else {
                let fv = ir_new_vreg(ftid)
                ir_emit(IROp.Load, fv, faddr, -1, 0, ftid)
                out.vreg = fv
                out.tid = ftid
                out.is_lval = 0
                out.slot_idx = -1
                out.is_const = 0
            }
            continue
        }

        // [idx] or [start..end] slice
        if k == TokKind.LBrack {
            tok_adv()
            // SIMD lane extract: vec[const_lane]
            if type_is_simd(out.tid) {
                expr_to_rval(out)
                let lane = eval_const_expr()
                tok_expect(TokKind.RBrack, "expected ']' in SIMD lane index")
                var etid: i64 = TID_F32
                if out.tid == TID_F64X2 { etid = TID_F64 }
                else if out.tid == TID_I32X4 || out.tid == TID_I32X8 { etid = TID_I32 }
                else if out.tid == TID_U32X4 { etid = TID_U32 }
                else if out.tid == TID_U8X16 { etid = TID_U8 }
                let dst = ir_new_vreg(etid)
                ir_emit(IROp.VExtract, dst, out.vreg, -1, lane, out.tid)
                out.vreg = dst
                out.tid = etid
                out.is_lval = 0
                out.slot_idx = -1
                continue
            }

            // Compute base pointer, optional slice/array len (for bounds checks) & element type
            var base_ptr: i64 = 0
            var elem_tid: i64 = TID_U8
            var sl_len_v: i64 = -1
            var elem_const: i64 = 0
            var idx_res_lval: i64 = 1
            let idx_line = cur_tok().line
            let emit_bounds = (g_mem_mode >= 1 && g_funcs[g_cur_fn_idx].no_bounds == 0 && g_funcs[g_cur_fn_idx].is_runtime_fn == 0)
            if type_is_slice(out.tid) {
                var saddr: i64 = 0
                if out.is_lval != 0 { saddr = expr_materialize_addr(out) } else { saddr = out.vreg }
                elem_tid = g_types[out.tid].inner
                base_ptr = ir_new_vreg(type_make_ptr(elem_tid, 0))
                ir_emit(IROp.Load, base_ptr, saddr, -1, 0, type_make_ptr(elem_tid, 0))
                if emit_bounds {
                    let c8 = emit_const_i(8, TID_I64)
                    let la = ir_new_vreg(type_make_ptr(TID_I64, 0))
                    ir_emit(IROp.Add, la, saddr, c8, 0, type_make_ptr(TID_I64, 0))
                    sl_len_v = ir_new_vreg(TID_I64)
                    ir_emit(IROp.Load, sl_len_v, la, -1, 0, TID_I64)
                }
            } else if type_is_array(out.tid) {
                elem_const = out.is_const
                if out.is_lval != 0 {
                    base_ptr = expr_materialize_addr(out)
                } else {
                    base_ptr = out.vreg
                    idx_res_lval = 0
                    elem_const = 0
                }
                elem_tid = g_types[out.tid].inner
                if emit_bounds {
                    sl_len_v = emit_const_i(g_types[out.tid].count, TID_I64)
                }
            } else if type_is_ptr(out.tid) {
                elem_const = g_types[out.tid].flags & 1
                base_ptr = expr_to_rval(out)
                elem_tid = g_types[out.tid].inner
            } else {
                tok_die("indexing non-pointer/array/slice type")
            }

            var idx_e: ExprVal
            lower_rval(&idx_e)

            // Slice creation: base[start..end]
            if tok_kind() == TokKind.DotDot {
                tok_adv()
                var end_e: ExprVal
                lower_rval(&end_e)
                tok_expect(TokKind.RBrack, "expected ']' closing slice range")

                // Bounds check subslice against source slice length when g_mem_mode >= 1
                if sl_len_v >= 0 && g_mem_mode >= 1 {
                    let c1 = emit_const_i(1, TID_I64)
                    let len_p1 = ir_new_vreg(TID_I64)
                    ir_emit(IROp.Add, len_p1, sl_len_v, c1, 0, TID_I64)
                    ir_emit(IROp.BoundsTrap, -1, end_e.vreg, len_p1, idx_line, TID_VOID)
                    let end_p1 = ir_new_vreg(TID_I64)
                    ir_emit(IROp.Add, end_p1, end_e.vreg, c1, 0, TID_I64)
                    ir_emit(IROp.BoundsTrap, -1, idx_e.vreg, end_p1, idx_line, TID_VOID)
                    g_stat_bounds_emitted += 2
                }

                let esz = type_sizeof(elem_tid)
                var soff = idx_e.vreg
                if esz > 1 {
                    let csz = emit_const_i(esz, TID_I64)
                    soff = ir_new_vreg(TID_I64)
                    ir_emit(IROp.Mul, soff, idx_e.vreg, csz, 0, TID_I64)
                }
                let ptr_tid = type_make_ptr(elem_tid, 0)
                let sptr = ir_new_vreg(ptr_tid)
                ir_emit(IROp.Add, sptr, base_ptr, soff, 0, ptr_tid)
                let slen = ir_new_vreg(TID_I64)
                ir_emit(IROp.Sub, slen, end_e.vreg, idx_e.vreg, 0, TID_I64)

                // Materialize temporary slice on stack
                let stid = type_make_slice(elem_tid)
                let tmp_slot = fn_add_slot(0 as u64, stid, 0, 0)
                let saddr = ir_new_vreg(type_make_ptr(stid, 0))
                ir_emit(IROp.LeaLocal, saddr, -1, -1, tmp_slot, type_make_ptr(stid, 0))
                ir_emit(IROp.Store, -1, saddr, sptr, 0, ptr_tid)
                let c8 = emit_const_i(8, TID_I64)
                let laddr = ir_new_vreg(type_make_ptr(TID_I64, 0))
                ir_emit(IROp.Add, laddr, saddr, c8, 0, type_make_ptr(TID_I64, 0))
                ir_emit(IROp.Store, -1, laddr, slen, 0, TID_I64)

                out.vreg = saddr
                out.tid = stid
                out.is_lval = 0
                out.slot_idx = -1
                continue
            }

            tok_expect(TokKind.RBrack, "expected ']'")
            // Slice element bounds check when g_mem_mode >= 1
            if sl_len_v >= 0 && g_mem_mode >= 1 {
                ir_emit(IROp.BoundsTrap, -1, idx_e.vreg, sl_len_v, idx_line, TID_VOID)
                g_stat_bounds_emitted += 1
            }
            let esz = type_sizeof(elem_tid)
            var off = idx_e.vreg
            if esz > 1 {
                let csz = emit_const_i(esz, TID_I64)
                off = ir_new_vreg(TID_I64)
                ir_emit(IROp.Mul, off, idx_e.vreg, csz, 0, TID_I64)
            }
            let eptr = ir_new_vreg(type_make_ptr(elem_tid, elem_const))
            ir_emit(IROp.Add, eptr, base_ptr, off, 0, type_make_ptr(elem_tid, elem_const))
            if idx_res_lval != 0 {
                out.vreg = eptr
                out.tid = elem_tid
                out.is_lval = 1
                out.slot_idx = -1
                out.is_const = elem_const
            } else if type_is_aggregate(elem_tid) {
                out.vreg = eptr
                out.tid = elem_tid
                out.is_lval = 0
                out.slot_idx = -1
                out.is_const = 0
            } else {
                let ev = ir_new_vreg(elem_tid)
                ir_emit(IROp.Load, ev, eptr, -1, 0, elem_tid)
                out.vreg = ev
                out.tid = elem_tid
                out.is_lval = 0
                out.slot_idx = -1
                out.is_const = 0
            }
            continue
        }

        // Indirect function-pointer call: expr(args...)
        if k == TokKind.LParen && g_types[out.tid].kind != TypeKind.FnPtr {
            if g_tok_pos > 0 && g_toks[g_tok_pos].line == g_toks[g_tok_pos - 1].line {
                tok_die("cannot call expression of non-function type")
            }
            break
        }
        if k == TokKind.LParen && g_types[out.tid].kind == TypeKind.FnPtr {
            let fn_v = expr_to_rval(out)
            let ret_tid = g_types[out.tid].inner
            let pstart = g_types[out.tid].param_start
            let pcnt = g_types[out.tid].count
            tok_adv() // '('
            let arg_base = g_call_arg_top
            var acnt: i64 = 0
            while tok_kind() != TokKind.RParen && tok_kind() != TokKind.Eof {
                if acnt > 0 { tok_expect(TokKind.Comma, "expected ',' in call") }
                var ae: ExprVal
                lower_rval(&ae)
                var av = ae.vreg
                var at = ae.tid
                if acnt < pcnt {
                    let want = g_fnptr_params[pstart + acnt]
                    if !type_assign_compat(want, at) {
                        tok_die("argument type mismatch in indirect call")
                    }
                    if type_is_float(want) && at != want {
                        av = emit_cast_if_needed(av, at, want)
                        at = want
                    } else if type_is_aggregate(want) {
                        let tmp_s = fn_add_slot(0 as u64, want, 0, 0)
                        g_all_slots[g_cur_slot_base + tmp_s].addr_taken = 1
                        let ta = ir_new_vreg(type_make_ptr(want, 0))
                        ir_emit(IROp.LeaLocal, ta, -1, -1, tmp_s, type_make_ptr(want, 0))
                        ir_emit(IROp.Memcpy, -1, ta, av, type_sizeof(want), TID_VOID)
                        av = ta
                        at = want
                    }
                }
                call_arg_push(av, at)
                acnt += 1
            }
            tok_expect(TokKind.RParen, "expected ')' in indirect call")
            if acnt != pcnt {
                g_call_arg_top = arg_base
                tok_die("wrong number of arguments in indirect call")
            }
            var sret_v: i64 = -1
            var dst: i64 = -1
            if type_is_aggregate(ret_tid) {
                let rslot = fn_add_slot(0 as u64, ret_tid, 0, 0)
                g_all_slots[g_cur_slot_base + rslot].addr_taken = 1
                sret_v = ir_new_vreg(type_make_ptr(ret_tid, 0))
                ir_emit(IROp.LeaLocal, sret_v, -1, -1, rslot, type_make_ptr(ret_tid, 0))
            } else if ret_tid != TID_VOID {
                dst = ir_new_vreg(ret_tid)
            }
            var ai: i64 = 0
            while ai < acnt {
                ir_emit(IROp.Arg, -1, g_call_arg_v[arg_base + ai], -1, ai, g_call_arg_t[arg_base + ai])
                ai += 1
            }
            g_call_arg_top = arg_base
            let ci = ir_emit(IROp.CallInd, dst, fn_v, -1, cfi_sig_hash_fnptr(out.tid), ret_tid)
            g_ir[ci].aux = acnt
            g_ir[ci].sret = sret_v
            if out.tid >= 0 && out.tid < g_type_cnt && g_types[out.tid].flags != 0 {
                g_ir[ci].proof = (g_types[out.tid].flags & 255) << 24
            }
            if type_is_aggregate(ret_tid) { out.vreg = sret_v } else { out.vreg = dst }
            out.tid = ret_tid
            out.is_lval = 0
            out.slot_idx = -1
            continue
        }

        break
    }
}

// Helper for SIMD type methods: f32x4.splat / load / store / sqrt / hadd / ctor
fn lower_simd_expr(simd_tid: i64, out: *ExprVal) {
    var elem_tid: i64 = TID_F32
    var lanes: i64 = 4
    if simd_tid == TID_F64X2 { elem_tid = TID_F64; lanes = 2 }
    else if simd_tid == TID_I32X4 { elem_tid = TID_I32; lanes = 4 }
    else if simd_tid == TID_U32X4 { elem_tid = TID_U32; lanes = 4 }
    else if simd_tid == TID_U8X16 { elem_tid = TID_U8; lanes = 16 }
    else if simd_tid == TID_F32X8 { elem_tid = TID_F32; lanes = 8 }
    else if simd_tid == TID_I32X8 { elem_tid = TID_I32; lanes = 8 }

    if tok_kind() == TokKind.Dot {
        tok_adv()
        let mt = cur_tok()
        let mp = mt.ptr
        let ml = mt.len
        tok_adv()
        tok_expect(TokKind.LParen, "expected '(' after SIMD method")

        if str_eq_cstr(mp, ml, "splat") {
            var e: ExprVal
            lower_rval(&e)
            tok_expect(TokKind.RParen, "expected ')'")
            let sv = emit_cast_if_needed(e.vreg, e.tid, elem_tid)
            let dst = ir_new_vreg(simd_tid)
            ir_emit(IROp.VSplat, dst, sv, -1, 0, simd_tid)
            out.vreg = dst; out.tid = simd_tid; out.is_lval = 0; out.slot_idx = -1
            return
        }
        if str_eq_cstr(mp, ml, "load") {
            var e: ExprVal
            lower_rval(&e)
            tok_expect(TokKind.RParen, "expected ')'")
            let dst = ir_new_vreg(simd_tid)
            ir_emit(IROp.Load, dst, e.vreg, -1, 0, simd_tid)
            out.vreg = dst; out.tid = simd_tid; out.is_lval = 0; out.slot_idx = -1
            return
        }
        if str_eq_cstr(mp, ml, "store") {
            var pe: ExprVal
            lower_rval(&pe)
            tok_expect(TokKind.Comma, "expected ',' in SIMD store")
            var ve: ExprVal
            lower_rval(&ve)
            tok_expect(TokKind.RParen, "expected ')'")
            ir_emit(IROp.Store, -1, pe.vreg, ve.vreg, 0, simd_tid)
            out.vreg = -1; out.tid = TID_VOID; out.is_lval = 0; out.slot_idx = -1
            return
        }
        if str_eq_cstr(mp, ml, "sqrt") {
            var ve: ExprVal
            lower_rval(&ve)
            tok_expect(TokKind.RParen, "expected ')'")
            let dst = ir_new_vreg(simd_tid)
            ir_emit(IROp.VSqrt, dst, ve.vreg, -1, 0, simd_tid)
            out.vreg = dst; out.tid = simd_tid; out.is_lval = 0; out.slot_idx = -1
            return
        }
        if str_eq_cstr(mp, ml, "hadd") {
            var ve: ExprVal
            lower_rval(&ve)
            tok_expect(TokKind.RParen, "expected ')'")
            let dst = ir_new_vreg(elem_tid)
            ir_emit(IROp.VHAdd, dst, ve.vreg, -1, 0, simd_tid)
            out.vreg = dst; out.tid = elem_tid; out.is_lval = 0; out.slot_idx = -1
            return
        }
        if str_eq_cstr(mp, ml, "fma") {
            if !target_has_fma() {
                tok_die("SIMD .fma() requires FMA support (--cpu=x86-64-v3 or --cpu=native on an FMA host)")
            }
            if simd_tid != TID_F32X4 && simd_tid != TID_F64X2 && simd_tid != TID_F32X8 {
                tok_die(".fma() is only valid on f32x4, f64x2, and f32x8")
            }
            var va: ExprVal; lower_rval(&va)
            tok_expect(TokKind.Comma, "expected ',' in fma(a, b, c)")
            var vb: ExprVal; lower_rval(&vb)
            tok_expect(TokKind.Comma, "expected ',' in fma(a, b, c)")
            var vc: ExprVal; lower_rval(&vc)
            tok_expect(TokKind.RParen, "expected ')'")
            let dst = ir_new_vreg(simd_tid)
            let idx = ir_emit(IROp.VFma, dst, va.vreg, vb.vreg, 0, simd_tid)
            g_ir[idx].aux = vc.vreg
            out.vreg = dst; out.tid = simd_tid; out.is_lval = 0; out.slot_idx = -1
            return
        }
        tok_die("unknown SIMD method")
    }

    // Constructor: f32x4(a, b, c, d) or f64x2(a, b) or i32x4(a, b, c, d)
    tok_expect(TokKind.LParen, "expected '(' or '.' after SIMD type")
    let tmp_slot = fn_add_slot(0 as u64, simd_tid, 0, 0)
    g_all_slots[g_cur_slot_base + tmp_slot].addr_taken = 1
    let base = ir_new_vreg(type_make_ptr(simd_tid, 0))
    ir_emit(IROp.LeaLocal, base, -1, -1, tmp_slot, type_make_ptr(simd_tid, 0))
    let esz = type_sizeof(elem_tid)
    var i: i64 = 0
    while i < lanes {
        if i > 0 { tok_expect(TokKind.Comma, "expected ',' in SIMD constructor") }
        var e: ExprVal
        lower_rval(&e)
        let ev = emit_cast_if_needed(e.vreg, e.tid, elem_tid)
        var ptr = base
        if i > 0 {
            let off = emit_const_i(i * esz, TID_I64)
            ptr = ir_new_vreg(type_make_ptr(elem_tid, 0))
            ir_emit(IROp.Add, ptr, base, off, 0, type_make_ptr(elem_tid, 0))
        }
        ir_emit(IROp.Store, -1, ptr, ev, 0, elem_tid)
        i += 1
    }
    tok_expect(TokKind.RParen, "expected ')' closing SIMD constructor")
    let dst = ir_new_vreg(simd_tid)
    ir_emit(IROp.Load, dst, base, -1, 0, simd_tid)
    out.vreg = dst; out.tid = simd_tid; out.is_lval = 0; out.slot_idx = -1
}

// Helper: lower struct literal `{ f1: v1, ... }` for concrete struct `sid`
fn lower_struct_lit(sid: i64, out: *ExprVal) {
    let stid = g_structs[sid].type_id
    let tmp_slot = fn_add_slot(0 as u64, stid, 0, 0)
    g_all_slots[g_cur_slot_base + tmp_slot].addr_taken = 1
    let saddr = ir_new_vreg(type_make_ptr(stid, 0))
    ir_emit(IROp.LeaLocal, saddr, -1, -1, tmp_slot, type_make_ptr(stid, 0))
    ir_emit(IROp.Memzero, -1, saddr, -1, g_structs[sid].size, TID_VOID)
    tok_expect(TokKind.LBrace, "expected '{' in struct literal")
    while tok_kind() != TokKind.RBrace && tok_kind() != TokKind.Eof {
        if tok_kind() == TokKind.Comma { tok_adv(); continue }
        let ft = cur_tok()
        let fh = fnv1a(ft.ptr, ft.len)
        tok_adv()
        tok_expect(TokKind.Colon, "expected ':' in struct literal")
        let fi = field_find(sid, fh)
        if fi < 0 { tok_die("unknown field in struct literal") }
        var ve: ExprVal
        lower_rval(&ve)
        let foff = g_fields[fi].offset
        let ftid = g_fields[fi].type_id
        if !type_assign_compat(ftid, ve.tid) {
            tok_die("field type mismatch in struct literal")
        }
        var faddr = saddr
        if foff != 0 {
            let coff = emit_const_i(foff, TID_I64)
            faddr = ir_new_vreg(type_make_ptr(ftid, 0))
            ir_emit(IROp.Add, faddr, saddr, coff, 0, type_make_ptr(ftid, 0))
        }
        if type_is_aggregate(ftid) {
            ir_emit(IROp.Memcpy, -1, faddr, ve.vreg, type_sizeof(ftid), TID_VOID)
        } else {
            var vv = ve.vreg
            if type_is_float(ftid) && ve.tid != ftid {
                vv = emit_cast_if_needed(vv, ve.tid, ftid)
            }
            ir_emit(IROp.Store, -1, faddr, vv, 0, ftid)
        }
    }
    tok_expect(TokKind.RBrace, "expected '}' closing struct literal")
    out.vreg = saddr; out.tid = stid; out.is_lval = 0; out.slot_idx = -1
}

// Helper: lower direct or extern call (with strict type/arity check, variadic promotion, & by-value agg ABI)
fn lower_direct_call(fi: i64, ei: i64, out: *ExprVal) {
    tok_expect(TokKind.LParen, "expected '(' in call")
    var pstart: i64 = 0
    var pcnt: i64 = 0
    var ret_tid: i64 = TID_VOID
    var is_var: i64 = 0
    if fi >= 0 {
        pstart = g_funcs[fi].param_start
        pcnt = g_funcs[fi].param_cnt
        ret_tid = g_funcs[fi].ret_tid
    } else {
        pstart = g_ext_fns[ei].param_start
        pcnt = g_ext_fns[ei].param_cnt
        ret_tid = g_ext_fns[ei].ret_tid
        is_var = g_ext_fns[ei].is_variadic
    }
    let arg_base = g_call_arg_top
    var acnt: i64 = 0
    while tok_kind() != TokKind.RParen && tok_kind() != TokKind.Eof {
        if acnt > 0 { tok_expect(TokKind.Comma, "expected ',' in call args") }
        var ae: ExprVal
        lower_rval(&ae)
        var av = ae.vreg
        var at = ae.tid
        if acnt < pcnt {
            let want = g_fn_params[pstart + acnt].type_id
            if !type_assign_compat(want, at) {
                tok_die("argument type mismatch in function call")
            }
            if type_is_float(want) && at != want {
                av = emit_cast_if_needed(av, at, want)
                at = want
            } else if type_is_aggregate(want) {
                // Value-isolate aggregate argument in a temporary stack slot
                let tmp_s = fn_add_slot(0 as u64, want, 0, 0)
                g_all_slots[g_cur_slot_base + tmp_s].addr_taken = 1
                let ta = ir_new_vreg(type_make_ptr(want, 0))
                ir_emit(IROp.LeaLocal, ta, -1, -1, tmp_s, type_make_ptr(want, 0))
                ir_emit(IROp.Memcpy, -1, ta, av, type_sizeof(want), TID_VOID)
                av = ta
                at = want
            }
        } else if is_var != 0 {
            // C variadic ABI: promote f32 -> f64 automatically
            if at == TID_F32 {
                av = emit_cast_if_needed(av, TID_F32, TID_F64)
                at = TID_F64
            }
        }
        call_arg_push(av, at)
        acnt += 1
    }
    tok_expect(TokKind.RParen, "expected ')' after call args")
    if is_var != 0 {
        if acnt < pcnt { g_call_arg_top = arg_base; tok_die("too few arguments to variadic function") }
    } else {
        if acnt != pcnt { g_call_arg_top = arg_base; tok_die("wrong number of arguments in function call") }
    }

    var sret_v: i64 = -1
    var dst: i64 = -1
    if type_is_aggregate(ret_tid) {
        let rslot = fn_add_slot(0 as u64, ret_tid, 0, 0)
        g_all_slots[g_cur_slot_base + rslot].addr_taken = 1
        sret_v = ir_new_vreg(type_make_ptr(ret_tid, 0))
        ir_emit(IROp.LeaLocal, sret_v, -1, -1, rslot, type_make_ptr(ret_tid, 0))
    } else if ret_tid != TID_VOID {
        dst = ir_new_vreg(ret_tid)
    }

    var ai: i64 = 0
    while ai < acnt {
        ir_emit(IROp.Arg, -1, g_call_arg_v[arg_base + ai], -1, ai, g_call_arg_t[arg_base + ai])
        ai += 1
    }
    g_call_arg_top = arg_base

    if fi >= 0 {
        let ci = ir_emit(IROp.Call, dst, -1, -1, fi, ret_tid)
        g_ir[ci].aux = acnt
        g_ir[ci].sret = sret_v
    } else {
        let ci = ir_emit(IROp.CallExtern, dst, -1, -1, ei, ret_tid)
        g_ir[ci].aux = acnt
        g_ir[ci].sret = sret_v
    }
    if type_is_aggregate(ret_tid) { out.vreg = sret_v } else { out.vreg = dst }
    out.tid = ret_tid
    out.is_lval = 0
    out.slot_idx = -1
}

// --- First-Class Polymorphic Atomic Intrinsics (8/16/32/64-bit int/bool & *T pointers) ---
fn atomic_validate_ptr_tid(ptr_tid: i64, allow_ptr_elem: bool) -> i64 {
    if !type_is_ptr(ptr_tid) {
        tok_die("atomic intrinsic requires a pointer argument (*T)")
    }
    let elem = g_types[ptr_tid].inner
    let k = g_types[elem].kind
    if k == TypeKind.I8 || k == TypeKind.U8 || k == TypeKind.Bool ||
       k == TypeKind.I16 || k == TypeKind.U16 ||
       k == TypeKind.I32 || k == TypeKind.U32 ||
       k == TypeKind.I64 || k == TypeKind.U64 {
        return elem
    }
    if allow_ptr_elem && k == TypeKind.Ptr {
        return elem
    }
    if allow_ptr_elem {
        tok_die("atomic operation requires naturally aligned 8/16/32/64-bit integer, bool, or pointer element")
    }
    tok_die("atomic arithmetic/bitwise fetch operation requires 8/16/32/64-bit integer element")
    return TID_I64
}

fn atomic_check_ord_load(ord: i64) {
    if ord != ATOMIC_RELAXED && ord != ATOMIC_ACQUIRE && ord != ATOMIC_SEQ_CST {
        tok_die("invalid memory ordering for atomic_load (valid: RELAXED, ACQUIRE, SEQ_CST)")
    }
}

fn atomic_check_ord_store(ord: i64) {
    if ord != ATOMIC_RELAXED && ord != ATOMIC_RELEASE && ord != ATOMIC_SEQ_CST {
        tok_die("invalid memory ordering for atomic_store (valid: RELAXED, RELEASE, SEQ_CST)")
    }
}

fn atomic_check_ord_rmw(ord: i64) {
    if ord < ATOMIC_RELAXED || ord > ATOMIC_SEQ_CST {
        tok_die("invalid memory ordering for atomic RMW (valid: RELAXED..SEQ_CST)")
    }
}

fn atomic_check_ord_cas(succ: i64, fail: i64) {
    if succ < ATOMIC_RELAXED || succ > ATOMIC_SEQ_CST {
        tok_die("invalid success memory ordering for atomic_cas")
    }
    if fail != ATOMIC_RELAXED && fail != ATOMIC_ACQUIRE && fail != ATOMIC_SEQ_CST {
        tok_die("invalid failure memory ordering for atomic_cas (valid: RELAXED, ACQUIRE, SEQ_CST)")
    }
    if fail > succ || (succ == ATOMIC_RELEASE && fail != ATOMIC_RELAXED) ||
       (succ == ATOMIC_ACQ_REL && fail == ATOMIC_SEQ_CST) {
        tok_die("atomic_cas failure ordering cannot be stronger than success ordering")
    }
}

fn atomic_check_ord_fence(ord: i64) {
    if ord != ATOMIC_ACQUIRE && ord != ATOMIC_RELEASE && ord != ATOMIC_ACQ_REL && ord != ATOMIC_SEQ_CST {
        tok_die("invalid memory ordering for atomic_fence (valid: ACQUIRE, RELEASE, ACQ_REL, SEQ_CST)")
    }
}

fn try_lower_atomic_builtin(p: *u8, l: i64, out: *ExprVal) -> bool {
    if tok_kind() != TokKind.LParen { return false }

    // Compiler hook: rt_enable_mt() -> invokes __ficsh_rt_enable_mt() when verifier is active & MT-enabled
    if str_eq_cstr(p, l, "rt_enable_mt") {
        tok_adv()
        tok_expect(TokKind.RParen, "expected ')' after rt_enable_mt")
        if g_mem_mode >= 1 && g_single_threaded == 0 {
            let rfi = func_find(fnv1a_cstr("__ficsh_rt_enable_mt"))
            if rfi >= 0 {
                let ci = ir_emit(IROp.Call, -1, -1, -1, rfi, TID_VOID)
                g_ir[ci].aux = 0
            }
        }
        out.vreg = -1; out.tid = TID_VOID
        return true
    }

    // Compiler hook: rt_reg_slab(base, end) -> registers heap slab [base, end) in strict+ verifier
    if str_eq_cstr(p, l, "rt_reg_slab") {
        tok_adv()
        var e0: ExprVal
        lower_rval(&e0)
        tok_expect(TokKind.Comma, "expected ',' in rt_reg_slab")
        var e1: ExprVal
        lower_rval(&e1)
        tok_expect(TokKind.RParen, "expected ')' after rt_reg_slab")
        if g_mem_mode >= 2 {
            let rfi = func_find(fnv1a_cstr("__ficsh_rt_reg_slab"))
            if rfi >= 0 {
                ir_emit(IROp.Arg, -1, e0.vreg, -1, 0, TID_PTR_U8)
                ir_emit(IROp.Arg, -1, e1.vreg, -1, 1, TID_PTR_U8)
                let ci = ir_emit(IROp.Call, -1, -1, -1, rfi, TID_VOID)
                g_ir[ci].aux = 2
            }
        }
        out.vreg = -1; out.tid = TID_VOID
        return true
    }

    // Compiler hook: rt_forget_range(adr, len) -> strict+ verifier drops every record in [adr, adr+len) (adr: i64)
    // before that memory goes back to the OS, so an untracked mapping reusing the range is not reported as freed
    if str_eq_cstr(p, l, "rt_forget_range") {
        tok_adv()
        var e0: ExprVal
        lower_rval(&e0)
        tok_expect(TokKind.Comma, "expected ',' in rt_forget_range")
        var e1: ExprVal
        lower_rval(&e1)
        tok_expect(TokKind.RParen, "expected ')' after rt_forget_range")
        if g_mem_mode >= 2 {
            let rfi = func_find(fnv1a_cstr("__ficsh_rt_forget_range"))
            if rfi >= 0 {
                ir_emit(IROp.Arg, -1, e0.vreg, -1, 0, TID_I64)
                ir_emit(IROp.Arg, -1, e1.vreg, -1, 1, TID_I64)
                let ci = ir_emit(IROp.Call, -1, -1, -1, rfi, TID_VOID)
                g_ir[ci].aux = 2
            }
        }
        out.vreg = -1; out.tid = TID_VOID
        return true
    }

    // Compiler hook: rt_trap(kind) -> triggers runtime trap diagnostic & exit 134 when verifier is active
    if str_eq_cstr(p, l, "rt_trap") {
        let tline = cur_tok().line
        tok_adv()
        var e0: ExprVal
        lower_rval(&e0)
        tok_expect(TokKind.RParen, "expected ')' after rt_trap")
        if g_mem_mode >= 1 {
            let rfi = func_find(fnv1a_cstr("__ficsh_rt_trap"))
            if rfi >= 0 {
                let lv = ir_new_vreg(TID_I64)
                ir_emit(IROp.ConstI, lv, -1, -1, tline, TID_I64)
                ir_emit(IROp.Arg, -1, e0.vreg, -1, 0, TID_I64)
                ir_emit(IROp.Arg, -1, lv, -1, 1, TID_I64)
                let ci = ir_emit(IROp.Call, -1, -1, -1, rfi, TID_VOID)
                g_ir[ci].aux = 2
            }
        }
        out.vreg = -1; out.tid = TID_VOID
        return true
    }

    // Compiler hook: rt_mark_init(ptr, len) -> marks [ptr, ptr+len) initialized in strict+ runtime shadow
    if str_eq_cstr(p, l, "rt_mark_init") {
        tok_adv()
        var e0: ExprVal
        lower_rval(&e0)
        tok_expect(TokKind.Comma, "expected ',' in rt_mark_init")
        var e1: ExprVal
        lower_rval(&e1)
        tok_expect(TokKind.RParen, "expected ')' after rt_mark_init")
        if g_mem_mode >= 2 {
            let rfi = func_find(fnv1a_cstr("__ficsh_rt_mark_init"))
            if rfi >= 0 {
                ir_emit(IROp.Arg, -1, e0.vreg, -1, 0, TID_PTR_U8)
                ir_emit(IROp.Arg, -1, e1.vreg, -1, 1, TID_I64)
                let ci = ir_emit(IROp.Call, -1, -1, -1, rfi, TID_VOID)
                g_ir[ci].aux = 2
            }
        }
        out.vreg = -1; out.tid = TID_VOID
        return true
    }

    // Compiler hook: rt_copy_init(dst, src, len) -> copies init shadow bits on heap_realloc in strict+
    if str_eq_cstr(p, l, "rt_copy_init") {
        tok_adv()
        var e0: ExprVal
        lower_rval(&e0)
        tok_expect(TokKind.Comma, "expected ',' in rt_copy_init")
        var e1: ExprVal
        lower_rval(&e1)
        tok_expect(TokKind.Comma, "expected ',' in rt_copy_init")
        var e2: ExprVal
        lower_rval(&e2)
        tok_expect(TokKind.RParen, "expected ')' after rt_copy_init")
        if g_mem_mode >= 2 {
            let rfi = func_find(fnv1a_cstr("__ficsh_rt_copy_init"))
            if rfi >= 0 {
                ir_emit(IROp.Arg, -1, e0.vreg, -1, 0, TID_PTR_U8)
                ir_emit(IROp.Arg, -1, e1.vreg, -1, 1, TID_PTR_U8)
                ir_emit(IROp.Arg, -1, e2.vreg, -1, 2, TID_I64)
                let ci = ir_emit(IROp.Call, -1, -1, -1, rfi, TID_VOID)
                g_ir[ci].aux = 3
            }
        }
        out.vreg = -1; out.tid = TID_VOID
        return true
    }

    // Compiler hook: rt_tsan_thread(op, a, b) -> i64 (thread lifecycle HB hooks in --memory=tsan/full)
    if str_eq_cstr(p, l, "rt_tsan_thread") {
        tok_adv()
        var e0: ExprVal
        lower_rval(&e0)
        tok_expect(TokKind.Comma, "expected ',' in rt_tsan_thread")
        var e1: ExprVal
        lower_rval(&e1)
        tok_expect(TokKind.Comma, "expected ',' in rt_tsan_thread")
        var e2: ExprVal
        lower_rval(&e2)
        tok_expect(TokKind.RParen, "expected ')' after rt_tsan_thread")
        let rv = ir_new_vreg(TID_I64)
        if g_mem_mode >= 4 {
            let rfi = func_find(fnv1a_cstr("__ficsh_rt_tsan_thread"))
            if rfi >= 0 {
                ir_emit(IROp.Arg, -1, e0.vreg, -1, 0, TID_I64)
                ir_emit(IROp.Arg, -1, e1.vreg, -1, 1, TID_U64)
                ir_emit(IROp.Arg, -1, e2.vreg, -1, 2, TID_U64)
                let ci = ir_emit(IROp.Call, rv, -1, -1, rfi, TID_I64)
                g_ir[ci].aux = 3
                out.vreg = rv; out.tid = TID_I64
                return true
            }
        }
        ir_emit(IROp.ConstI, rv, -1, -1, 0, TID_I64)
        out.vreg = rv; out.tid = TID_I64
        return true
    }

    // atomic_fence() / atomic_fence_ord(ord)
    if str_eq_cstr(p, l, "atomic_fence") || str_eq_cstr(p, l, "atomic_fence_ord") {
        let has_ord = str_eq_cstr(p, l, "atomic_fence_ord")
        tok_adv()
        var ord: i64 = ATOMIC_SEQ_CST
        if has_ord {
            ord = eval_const_expr()
            atomic_check_ord_fence(ord)
        }
        tok_expect(TokKind.RParen, "expected ')' after atomic_fence")
        ir_emit(IROp.AtomicFence, -1, -1, -1, ord, TID_VOID)
        out.vreg = -1; out.tid = TID_VOID
        return true
    }

    // atomic_load(ptr) / atomic_load_ord(ptr, ord)
    if str_eq_cstr(p, l, "atomic_load") || str_eq_cstr(p, l, "atomic_load_ord") {
        let has_ord = str_eq_cstr(p, l, "atomic_load_ord")
        tok_adv()
        var ep: ExprVal; lower_rval(&ep)
        let elem = atomic_validate_ptr_tid(ep.tid, true)
        var ord: i64 = ATOMIC_SEQ_CST
        if has_ord {
            tok_expect(TokKind.Comma, "expected ',' before memory ordering")
            ord = eval_const_expr()
            atomic_check_ord_load(ord)
        }
        tok_expect(TokKind.RParen, "expected ')' after atomic_load")
        let dst = ir_new_vreg(elem)
        ir_emit(IROp.AtomicLoad, dst, ep.vreg, -1, ord, elem)
        out.vreg = dst; out.tid = elem
        return true
    }

    // atomic_store(ptr, val) / atomic_store_ord(ptr, val, ord)
    if str_eq_cstr(p, l, "atomic_store") || str_eq_cstr(p, l, "atomic_store_ord") {
        let has_ord = str_eq_cstr(p, l, "atomic_store_ord")
        tok_adv()
        var ep: ExprVal; lower_rval(&ep)
        let elem = atomic_validate_ptr_tid(ep.tid, true)
        tok_expect(TokKind.Comma, "expected ',' in atomic_store(ptr, val)")
        var ev: ExprVal; lower_rval(&ev)
        if !type_assign_compat(elem, ev.tid) { tok_die("type mismatch in atomic_store value") }
        let vv = emit_cast_if_needed(ev.vreg, ev.tid, elem)
        var ord: i64 = ATOMIC_SEQ_CST
        if has_ord {
            tok_expect(TokKind.Comma, "expected ',' before memory ordering")
            ord = eval_const_expr()
            atomic_check_ord_store(ord)
        }
        tok_expect(TokKind.RParen, "expected ')' after atomic_store")
        ir_emit(IROp.AtomicStore, -1, ep.vreg, vv, ord, elem)
        out.vreg = -1; out.tid = TID_VOID
        return true
    }

    // atomic_cas(ptr, expected_ptr, desired) / atomic_cas_ord(ptr, expected_ptr, desired, succ, fail) -> bool
    if str_eq_cstr(p, l, "atomic_cas") || str_eq_cstr(p, l, "atomic_cas_ord") {
        let has_ord = str_eq_cstr(p, l, "atomic_cas_ord")
        tok_adv()
        var ep: ExprVal; lower_rval(&ep)
        let elem = atomic_validate_ptr_tid(ep.tid, true)
        tok_expect(TokKind.Comma, "expected ',' in atomic_cas(ptr, expected_ptr, desired)")
        var eexp: ExprVal; lower_rval(&eexp)
        if !type_is_ptr(eexp.tid) || !type_assign_compat(elem, g_types[eexp.tid].inner) {
            tok_die("atomic_cas expected_ptr must be *T matching target *T")
        }
        tok_expect(TokKind.Comma, "expected ',' before desired in atomic_cas")
        var edes: ExprVal; lower_rval(&edes)
        if !type_assign_compat(elem, edes.tid) { tok_die("type mismatch in atomic_cas desired value") }
        let dv = emit_cast_if_needed(edes.vreg, edes.tid, elem)
        var succ: i64 = ATOMIC_SEQ_CST
        var fail: i64 = ATOMIC_SEQ_CST
        if has_ord {
            tok_expect(TokKind.Comma, "expected ',' before success ordering")
            succ = eval_const_expr()
            tok_expect(TokKind.Comma, "expected ',' before failure ordering")
            fail = eval_const_expr()
            atomic_check_ord_cas(succ, fail)
        }
        tok_expect(TokKind.RParen, "expected ')' after atomic_cas")
        let exp_v = ir_new_vreg(elem)
        ir_emit(IROp.Load, exp_v, eexp.vreg, -1, 0, elem)
        let old_v = ir_new_vreg(elem)
        let ci = ir_emit(IROp.AtomicCas, old_v, ep.vreg, exp_v, succ | (fail << 4), elem)
        g_ir[ci].aux = dv
        let ok_v = ir_new_vreg(TID_BOOL)
        ir_emit(IROp.Eq, ok_v, old_v, exp_v, 0, TID_BOOL)
        let l_done = ir_new_label()
        ir_emit(IROp.BrNZ, -1, ok_v, -1, l_done, TID_BOOL)
        ir_emit(IROp.Store, -1, eexp.vreg, old_v, 0, elem)
        ir_emit(IROp.Label, l_done, -1, -1, 0, TID_VOID)
        out.vreg = ok_v; out.tid = TID_BOOL
        return true
    }

    // atomic_cas_val(ptr, expected, desired) / atomic_cas_val_ord(..., succ, fail) -> T (old observed value)
    if str_eq_cstr(p, l, "atomic_cas_val") || str_eq_cstr(p, l, "atomic_cas_val_ord") {
        let has_ord = str_eq_cstr(p, l, "atomic_cas_val_ord")
        tok_adv()
        var ep: ExprVal; lower_rval(&ep)
        let elem = atomic_validate_ptr_tid(ep.tid, true)
        tok_expect(TokKind.Comma, "expected ',' in atomic_cas_val(ptr, expected, desired)")
        var eexp: ExprVal; lower_rval(&eexp)
        if !type_assign_compat(elem, eexp.tid) { tok_die("type mismatch in atomic_cas_val expected value") }
        let exp_v = emit_cast_if_needed(eexp.vreg, eexp.tid, elem)
        tok_expect(TokKind.Comma, "expected ',' before desired in atomic_cas_val")
        var edes: ExprVal; lower_rval(&edes)
        if !type_assign_compat(elem, edes.tid) { tok_die("type mismatch in atomic_cas_val desired value") }
        let dv = emit_cast_if_needed(edes.vreg, edes.tid, elem)
        var succ: i64 = ATOMIC_SEQ_CST
        var fail: i64 = ATOMIC_SEQ_CST
        if has_ord {
            tok_expect(TokKind.Comma, "expected ',' before success ordering")
            succ = eval_const_expr()
            tok_expect(TokKind.Comma, "expected ',' before failure ordering")
            fail = eval_const_expr()
            atomic_check_ord_cas(succ, fail)
        }
        tok_expect(TokKind.RParen, "expected ')' after atomic_cas_val")
        let old_v = ir_new_vreg(elem)
        let ci = ir_emit(IROp.AtomicCas, old_v, ep.vreg, exp_v, succ | (fail << 4), elem)
        g_ir[ci].aux = dv
        out.vreg = old_v; out.tid = elem
        return true
    }

    // Binary atomic RMW: atomic_xchg, atomic_fetch_add/sub/and/or/xor (+ _ord variants)
    var rop: i64 = -1
    var has_ord: bool = false
    var allow_ptr: bool = false
    if str_eq_cstr(p, l, "atomic_xchg")           { rop = IROp.AtomicXchg; allow_ptr = true }
    else if str_eq_cstr(p, l, "atomic_xchg_ord")  { rop = IROp.AtomicXchg; allow_ptr = true; has_ord = true }
    else if str_eq_cstr(p, l, "atomic_fetch_add") { rop = IROp.AtomicFetchAdd }
    else if str_eq_cstr(p, l, "atomic_fetch_add_ord") { rop = IROp.AtomicFetchAdd; has_ord = true }
    else if str_eq_cstr(p, l, "atomic_fetch_sub") { rop = IROp.AtomicFetchSub }
    else if str_eq_cstr(p, l, "atomic_fetch_sub_ord") { rop = IROp.AtomicFetchSub; has_ord = true }
    else if str_eq_cstr(p, l, "atomic_fetch_and") { rop = IROp.AtomicFetchAnd }
    else if str_eq_cstr(p, l, "atomic_fetch_and_ord") { rop = IROp.AtomicFetchAnd; has_ord = true }
    else if str_eq_cstr(p, l, "atomic_fetch_or")  { rop = IROp.AtomicFetchOr }
    else if str_eq_cstr(p, l, "atomic_fetch_or_ord")  { rop = IROp.AtomicFetchOr; has_ord = true }
    else if str_eq_cstr(p, l, "atomic_fetch_xor") { rop = IROp.AtomicFetchXor }
    else if str_eq_cstr(p, l, "atomic_fetch_xor_ord") { rop = IROp.AtomicFetchXor; has_ord = true }
    if rop < 0 { return false }

    tok_adv()
    var ep: ExprVal; lower_rval(&ep)
    let elem = atomic_validate_ptr_tid(ep.tid, allow_ptr)
    tok_expect(TokKind.Comma, "expected ',' in atomic RMW")
    var ev: ExprVal; lower_rval(&ev)
    if !type_assign_compat(elem, ev.tid) { tok_die("type mismatch in atomic RMW operand") }
    let vv = emit_cast_if_needed(ev.vreg, ev.tid, elem)
    var ord: i64 = ATOMIC_SEQ_CST
    if has_ord {
        tok_expect(TokKind.Comma, "expected ',' before memory ordering")
        ord = eval_const_expr()
        atomic_check_ord_rmw(ord)
    }
    tok_expect(TokKind.RParen, "expected ')' after atomic RMW")
    let dst = ir_new_vreg(elem)
    ir_emit(rop, dst, ep.vreg, vv, ord, elem)
    out.vreg = dst; out.tid = elem
    return true
}

fn lower_primary(out: *ExprVal) {
    out.vreg = -1
    out.tid = TID_I64
    out.is_lval = 0
    out.slot_idx = -1
    out.is_const = 0

    let k = tok_kind()
    if k == TokKind.Int {
        let v = cur_tok().val
        tok_adv()
        out.vreg = emit_const_i(v, TID_I64)
        out.tid = TID_I64
        return
    }
    if k == TokKind.Float {
        let bits = cur_tok().val
        let is_f32 = cur_tok().sub
        tok_adv()
        if is_f32 != 0 {
            let b32 = f64_bits_to_f32_bits(bits as u64) as i64
            let dst = ir_new_vreg(TID_F32)
            ir_emit(IROp.ConstF, dst, -1, -1, b32, TID_F32)
            out.vreg = dst
            out.tid = TID_F32
        } else {
            let dst = ir_new_vreg(TID_F64)
            ir_emit(IROp.ConstF, dst, -1, -1, bits, TID_F64)
            out.vreg = dst
            out.tid = TID_F64
        }
        return
    }
    if k == TokKind.KwTrue {
        tok_adv()
        out.vreg = emit_const_i(1, TID_BOOL)
        out.tid = TID_BOOL
        return
    }
    if k == TokKind.KwFalse {
        tok_adv()
        out.vreg = emit_const_i(0, TID_BOOL)
        out.tid = TID_BOOL
        return
    }
    if k == TokKind.KwNull {
        tok_adv()
        out.vreg = emit_const_i(0, TID_PTR_VOID)
        out.tid = TID_PTR_VOID
        return
    }
    if k == TokKind.Str {
        let t = cur_tok()
        let ro_off = rodata_add_str(t.ptr, t.len)
        tok_adv()
        let dst = ir_new_vreg(TID_PTR_U8)
        ir_emit(IROp.LeaRodata, dst, -1, -1, ro_off, TID_PTR_U8)
        out.vreg = dst
        out.tid = TID_PTR_U8
        return
    }
    if k == TokKind.LParen {
        tok_adv()
        lower_expr(out)
        tok_expect(TokKind.RParen, "expected ')'")
        return
    }
    if k == TokKind.KwSizeof {
        tok_adv()
        tok_expect(TokKind.LParen, "expected '(' after sizeof")
        let tid = parse_type()
        tok_expect(TokKind.RParen, "expected ')'")
        out.vreg = emit_const_i(type_sizeof(tid), TID_I64)
        out.tid = TID_I64
        return
    }
    if k == TokKind.KwAlignof {
        tok_adv()
        tok_expect(TokKind.LParen, "expected '(' after alignof")
        let tid = parse_type()
        tok_expect(TokKind.RParen, "expected ')'")
        out.vreg = emit_const_i(type_alignof(tid), TID_I64)
        out.tid = TID_I64
        return
    }
    if k == TokKind.KwOffsetof {
        tok_adv()
        tok_expect(TokKind.LParen, "expected '(' after offsetof")
        let stid = parse_type()
        tok_expect(TokKind.Comma, "expected ',' in offsetof")
        let ft = cur_tok()
        let fhash = fnv1a(ft.ptr, ft.len)
        tok_adv()
        tok_expect(TokKind.RParen, "expected ')'")
        let sid = g_types[stid].count
        let fi = field_find(sid, fhash)
        if fi < 0 { tok_die("unknown field in offsetof") }
        out.vreg = emit_const_i(g_fields[fi].offset, TID_I64)
        out.tid = TID_I64
        return
    }
    if k == TokKind.KwSyscall {
        tok_adv()
        tok_expect(TokKind.LParen, "expected '(' after syscall")
        var avs: [8]i64
        var acnt: i64 = 0
        while tok_kind() != TokKind.RParen && tok_kind() != TokKind.Eof {
            if acnt > 0 { tok_expect(TokKind.Comma, "expected ',' in syscall") }
            if acnt >= 7 { tok_die("too many arguments in syscall (maximum 7)") }
            var ae: ExprVal
            lower_rval(&ae)
            avs[acnt] = ae.vreg
            acnt += 1
        }
        tok_expect(TokKind.RParen, "expected ')' after syscall")
        var i: i64 = 0
        while i < acnt {
            ir_emit(IROp.Arg, -1, avs[i], -1, i, TID_I64)
            i += 1
        }
        let dst = ir_new_vreg(TID_I64)
        let idx = ir_emit(IROp.Syscall, dst, -1, -1, 0, TID_I64)
        g_ir[idx].aux = acnt
        out.vreg = dst
        out.tid = TID_I64
        return
    }
    if k == TokKind.KwCpuid {
        if g_target_arch != ARCH_X86_64 {
            tok_die("__cpuid() is only available on x86_64 targets")
        }
        tok_adv()
        tok_expect(TokKind.LParen, "expected '(' after __cpuid")
        var e_leaf: ExprVal; lower_rval(&e_leaf)
        tok_expect(TokKind.Comma, "expected ',' in __cpuid(leaf, subleaf, out)")
        var e_sub: ExprVal; lower_rval(&e_sub)
        tok_expect(TokKind.Comma, "expected ',' in __cpuid(leaf, subleaf, out)")
        var e_out: ExprVal; lower_rval(&e_out)
        tok_expect(TokKind.RParen, "expected ')' after __cpuid")
        let dst = ir_new_vreg(TID_I64)
        let idx = ir_emit(IROp.Asm, dst, e_leaf.vreg, e_sub.vreg, AsmOp.CpuidEx, TID_I64)
        g_ir[idx].aux = e_out.vreg
        out.vreg = dst
        out.tid = TID_I64
        return
    }
    if k == TokKind.KwXgetbv {
        if g_target_arch != ARCH_X86_64 {
            tok_die("__xgetbv() is only available on x86_64 targets")
        }
        tok_adv()
        tok_expect(TokKind.LParen, "expected '(' after __xgetbv")
        var e_xcr: ExprVal; lower_rval(&e_xcr)
        tok_expect(TokKind.RParen, "expected ')' after __xgetbv")
        let dst = ir_new_vreg(TID_U64)
        ir_emit(IROp.Asm, dst, e_xcr.vreg, -1, AsmOp.Xgetbv, TID_U64)
        out.vreg = dst
        out.tid = TID_U64
        return
    }

    if k == TokKind.Ident {
        let t = cur_tok()
        let p = t.ptr
        let l = t.len
        let h = fnv1a(p, l)
        tok_adv()

        // SIMD type methods/constructors
        if str_eq_cstr(p, l, "f32x4") { lower_simd_expr(TID_F32X4, out); return }
        if str_eq_cstr(p, l, "f64x2") { lower_simd_expr(TID_F64X2, out); return }
        if str_eq_cstr(p, l, "i32x4") { lower_simd_expr(TID_I32X4, out); return }
        if str_eq_cstr(p, l, "u32x4") { lower_simd_expr(TID_U32X4, out); return }
        if str_eq_cstr(p, l, "u8x16") { lower_simd_expr(TID_U8X16, out); return }
        if str_eq_cstr(p, l, "f32x8") {
            if !target_has_vec256() {
                tok_die("256-bit SIMD 'f32x8' requires x86-64 AVX2 (--cpu=x86-64-v3 or --cpu=native on an AVX2 host)")
            }
            lower_simd_expr(TID_F32X8, out)
            return
        }
        if str_eq_cstr(p, l, "i32x8") {
            if !target_has_vec256() {
                tok_die("256-bit SIMD 'i32x8' requires x86-64 AVX2 (--cpu=x86-64-v3 or --cpu=native on an AVX2 host)")
            }
            lower_simd_expr(TID_I32X8, out)
            return
        }

        // Hardware sqrt builtin for f32 / f64
        if str_eq_cstr(p, l, "sqrt") && tok_kind() == TokKind.LParen {
            tok_adv()
            var ae: ExprVal
            lower_rval(&ae)
            tok_expect(TokKind.RParen, "expected ')' after sqrt")
            var ft = ae.tid
            if !type_is_float(ft) {
                ae.vreg = emit_cast_if_needed(ae.vreg, ft, TID_F64)
                ft = TID_F64
            }
            let dst = ir_new_vreg(ft)
            ir_emit(IROp.FSqrt, dst, ae.vreg, -1, 0, ft)
            out.vreg = dst; out.tid = ft
            return
        }
        // Hardware FMA builtin for f32 / f64 (gated on target_has_fma()!)
        if str_eq_cstr(p, l, "fma") && tok_kind() == TokKind.LParen {
            if !target_has_fma() {
                tok_die("fma() requires FMA support (--cpu=x86-64-v3 or --cpu=native on an FMA host)")
            }
            tok_adv()
            var ea: ExprVal; lower_rval(&ea)
            tok_expect(TokKind.Comma, "expected ',' in fma(a, b, c)")
            var eb: ExprVal; lower_rval(&eb)
            tok_expect(TokKind.Comma, "expected ',' in fma(a, b, c)")
            var ec: ExprVal; lower_rval(&ec)
            tok_expect(TokKind.RParen, "expected ')' after fma")
            var ft = TID_F32
            if ea.tid == TID_F64 || eb.tid == TID_F64 || ec.tid == TID_F64 { ft = TID_F64 }
            let va = emit_cast_if_needed(ea.vreg, ea.tid, ft)
            let vb = emit_cast_if_needed(eb.vreg, eb.tid, ft)
            let vc = emit_cast_if_needed(ec.vreg, ec.tid, ft)
            let dst = ir_new_vreg(ft)
            let idx = ir_emit(IROp.VFma, dst, va, vb, 0, ft)
            g_ir[idx].aux = vc
            out.vreg = dst; out.tid = ft
            return
        }

        // First-class polymorphic atomic & concurrency intrinsics
        if try_lower_atomic_builtin(p, l, out) { return }

        let cmh = cur_mod_hash()

        // Generic struct literal `Vec[i64] { ... }` OR generic fn call `swap[i64](...)`
        if tok_kind() == TokKind.LBrack {
            let gsi = gen_tmpl_find_cur(0, cmh, h)
            let gfi = gen_tmpl_find_cur(1, cmh, h)
            if gsi >= 0 || gfi >= 0 {
                tok_adv() // '['
                var atids: [4]i64
                var acnt: i64 = 0
                while tok_kind() != TokKind.RBrack && tok_kind() != TokKind.Eof {
                    if acnt > 0 { tok_expect(TokKind.Comma, "expected ',' in generic args") }
                    atids[acnt] = parse_type()
                    acnt += 1
                }
                tok_expect(TokKind.RBrack, "expected ']' closing generic args")
                if gsi >= 0 && tok_kind() == TokKind.LBrace {
                    let stid = instantiate_gen_struct(gsi, &atids[0], acnt)
                    lower_struct_lit(g_types[stid].count, out)
                    return
                }
                if gfi >= 0 && tok_kind() == TokKind.LParen {
                    let cfi = instantiate_gen_fn(gfi, &atids[0], acnt)
                    lower_direct_call(cfi, -1, out)
                    return
                }
                tok_die("expected '{' or '(' after generic type arguments")
            }
        }

        // Struct literal: StructName { f1: v1, f2: v2 }
        if tok_kind() == TokKind.LBrace {
            let sid = struct_find_cur(cmh, h)
            if sid >= 0 {
                lower_struct_lit(sid, out)
                return
            }
        }

        // Direct function call or extern call
        if tok_kind() == TokKind.LParen {
            let fi = func_find_cur(cmh, h)
            let ei = extern_fn_find_cur(cmh, h)
            if fi >= 0 || ei >= 0 {
                lower_direct_call(fi, ei, out)
                return
            }
            // Fall through: might be a local/global function pointer variable
        }

        // Qualified module access (`mod.fn(...)`, `mod.Struct { ... }`, `mod.Gen[T]`, `mod.Enum.Var`, `mod.CONST`, `mod.global`) OR Enum.Variant
        if tok_kind() == TokKind.Dot {
            if enum_type_exists_cur(cmh, h) {
                tok_adv()
                let vt = cur_tok()
                let vh = fnv1a(vt.ptr, vt.len)
                tok_adv()
                var ev: i64 = 0
                if !enum_var_find_cur(cmh, h, vh, &ev) {
                    tok_die("unknown enum variant")
                }
                out.vreg = emit_const_i(ev, TID_I64)
                out.tid = TID_I64
                return
            }
            // Only treat as module prefix if NOT shadowed by a local or global variable
            if fn_find_slot(h) < 0 && global_find_cur(cmh, h) < 0 {
                let mh = mod_alias_find(h)
                if mh != 0 {
                    tok_adv() // '.'
                    let mt = cur_tok()
                    let mnh = fnv1a(mt.ptr, mt.len)
                    tok_adv()
                    if tok_kind() == TokKind.Dot && enum_type_exists_mod(mh, mnh) {
                        tok_adv() // '.'
                        let evt = cur_tok()
                        let evh = fnv1a(evt.ptr, evt.len)
                        tok_adv()
                        var ev2: i64 = 0
                        if !enum_var_find_mod(mh, mnh, evh, &ev2) {
                            tok_die("unknown enum variant in imported module")
                        }
                        out.vreg = emit_const_i(ev2, TID_I64)
                        out.tid = TID_I64
                        return
                    }
                    if tok_kind() == TokKind.LBrack {
                        let gsi2 = gen_tmpl_find_mod(0, mh, mnh)
                        let gfi2 = gen_tmpl_find_mod(1, mh, mnh)
                        if gsi2 >= 0 || gfi2 >= 0 {
                            tok_adv() // '['
                            var atids2: [4]i64
                            var acnt2: i64 = 0
                            while tok_kind() != TokKind.RBrack && tok_kind() != TokKind.Eof {
                                if acnt2 > 0 { tok_expect(TokKind.Comma, "expected ',' in generic args") }
                                atids2[acnt2] = parse_type()
                                acnt2 += 1
                            }
                            tok_expect(TokKind.RBrack, "expected ']' closing generic args")
                            if gsi2 >= 0 && tok_kind() == TokKind.LBrace {
                                let stid2 = instantiate_gen_struct(gsi2, &atids2[0], acnt2)
                                lower_struct_lit(g_types[stid2].count, out)
                                return
                            }
                            if gfi2 >= 0 && tok_kind() == TokKind.LParen {
                                let cfi2 = instantiate_gen_fn(gfi2, &atids2[0], acnt2)
                                lower_direct_call(cfi2, -1, out)
                                return
                            }
                            tok_die("expected '{' or '(' after qualified generic type arguments")
                        }
                    }
                    if tok_kind() == TokKind.LBrace {
                        let sid2 = struct_find_mod(mh, mnh)
                        if sid2 >= 0 {
                            lower_struct_lit(sid2, out)
                            return
                        }
                    }
                    if tok_kind() == TokKind.LParen {
                        let fi = func_find_mod(mh, mnh)
                        let ei = extern_fn_find_mod(mh, mnh)
                        if fi >= 0 || ei >= 0 {
                            lower_direct_call(fi, ei, out)
                            return
                        }
                        tok_die("undefined function in imported module")
                    }
                    let gi2 = global_find_mod(mh, mnh)
                    if gi2 >= 0 {
                        let gtid = g_globals[gi2].type_id
                        let av = ir_new_vreg(type_make_ptr(gtid, 0))
                        ir_emit(IROp.LeaGlobal, av, -1, -1, gi2, type_make_ptr(gtid, 0))
                        out.vreg = av; out.tid = gtid; out.is_lval = 1; out.slot_idx = -1
                        return
                    }
                    let ci2 = const_find_mod(mh, mnh)
                    if ci2 >= 0 {
                        if g_consts[ci2].is_rodata != 0 {
                            let ctid = g_consts[ci2].type_id
                            let dst = ir_new_vreg(type_make_ptr(ctid, 1))
                            ir_emit(IROp.LeaRodata, dst, -1, -1, g_consts[ci2].val, type_make_ptr(ctid, 1))
                            out.vreg = dst; out.tid = ctid; out.is_lval = 1; out.slot_idx = -1; out.is_const = 1
                        } else if g_consts[ci2].is_float != 0 {
                            let ft = g_consts[ci2].type_id
                            let dst = ir_new_vreg(ft)
                            var bits = g_consts[ci2].val
                            if ft == TID_F32 { bits = f64_bits_to_f32_bits(bits as u64) as i64 }
                            ir_emit(IROp.ConstF, dst, -1, -1, bits, ft)
                            out.vreg = dst; out.tid = ft
                        } else {
                            out.vreg = emit_const_i(g_consts[ci2].val, g_consts[ci2].type_id)
                            out.tid = g_consts[ci2].type_id
                        }
                        return
                    }
                    let fni2 = func_find_mod(mh, mnh)
                    if fni2 >= 0 {
                        let ps2 = g_fnptr_param_cnt
                        var pi2: i64 = 0
                        while pi2 < g_funcs[fni2].param_cnt {
                            fnptr_param_push(g_fn_params[g_funcs[fni2].param_start + pi2].type_id)
                            pi2 += 1
                        }
                        let ftid2 = type_make_fnptr(g_funcs[fni2].ret_tid, ps2, g_funcs[fni2].param_cnt)
                        let dst2 = ir_new_vreg(ftid2)
                        ir_emit(IROp.LeaFn, dst2, -1, -1, fni2, ftid2)
                        out.vreg = dst2; out.tid = ftid2
                        return
                    }
                    tok_die("undefined symbol in imported module")
                }
            }
        }

        // 1. Local variable
        let si = fn_find_slot(h)
        if si >= 0 {
            let stid = g_all_slots[g_cur_slot_base + si].type_id
            let sconst = g_all_slots[g_cur_slot_base + si].is_const
            if type_is_aggregate(stid) {
                g_all_slots[g_cur_slot_base + si].addr_taken = 1
                let av = ir_new_vreg(type_make_ptr(stid, sconst))
                ir_emit(IROp.LeaLocal, av, -1, -1, si, type_make_ptr(stid, sconst))
                out.vreg = av
                out.tid = stid
                out.is_lval = 1
                out.slot_idx = -1
                out.is_const = sconst
            } else {
                out.vreg = -1
                out.tid = stid
                out.is_lval = 1
                out.slot_idx = si
                out.is_const = sconst
            }
            return
        }

        // 2. Global variable
        let gi = global_find_cur(cmh, h)
        if gi >= 0 {
            let gtid = g_globals[gi].type_id
            let av = ir_new_vreg(type_make_ptr(gtid, 0))
            ir_emit(IROp.LeaGlobal, av, -1, -1, gi, type_make_ptr(gtid, 0))
            out.vreg = av
            out.tid = gtid
            out.is_lval = 1
            out.slot_idx = -1
            return
        }

        // 3. Compile-time const (scalar or global rodata array/struct)
        let ci = const_find_cur(cmh, h)
        if ci >= 0 {
            if g_consts[ci].is_rodata != 0 {
                let ctid = g_consts[ci].type_id
                let dst = ir_new_vreg(type_make_ptr(ctid, 1))
                ir_emit(IROp.LeaRodata, dst, -1, -1, g_consts[ci].val, type_make_ptr(ctid, 1))
                out.vreg = dst; out.tid = ctid; out.is_lval = 1; out.slot_idx = -1; out.is_const = 1
            } else if g_consts[ci].is_float != 0 {
                let ft = g_consts[ci].type_id
                let dst = ir_new_vreg(ft)
                var bits = g_consts[ci].val
                if ft == TID_F32 { bits = f64_bits_to_f32_bits(bits as u64) as i64 }
                ir_emit(IROp.ConstF, dst, -1, -1, bits, ft)
                out.vreg = dst
                out.tid = ft
            } else {
                out.vreg = emit_const_i(g_consts[ci].val, g_consts[ci].type_id)
                out.tid = g_consts[ci].type_id
            }
            return
        }

        // 4. Function address (function pointer value)
        let fni = func_find_cur(cmh, h)
        if fni >= 0 {
            let ps = g_fnptr_param_cnt
            var pi: i64 = 0
            while pi < g_funcs[fni].param_cnt {
                fnptr_param_push(g_fn_params[g_funcs[fni].param_start + pi].type_id)
                pi += 1
            }
            let ftid = type_make_fnptr(g_funcs[fni].ret_tid, ps, g_funcs[fni].param_cnt)
            let dst = ir_new_vreg(ftid)
            ir_emit(IROp.LeaFn, dst, -1, -1, fni, ftid)
            out.vreg = dst
            out.tid = ftid
            return
        }

        tok_die("undefined identifier")
    }

    tok_die("expected expression")
}

// Inline ASM Block Lowering
// Supports:
//   asm { "rdtsc" : "=a"(out_var) }
//   asm { "pause" } / "mfence" / "lfence" / "sfence" / "nop" / "int3"
//   asm { "bswap64" : "=r"(out) : "r"(in_expr) }
//   asm { "popcnt" : "=r"(out) : "r"(in_expr) }
//   asm { "cpuid" : "=a"(out) : "a"(leaf) }
//   asm { "db" 0x90, 0x90 }
fn lower_asm_stmt() {
    tok_adv() // 'asm'
    tok_expect(TokKind.LBrace, "expected '{' after asm")
    if tok_kind() != TokKind.Str {
        tok_die("expected instruction string inside asm { ... }")
    }
    let op_t = cur_tok()
    let op_p = op_t.ptr
    let op_l = op_t.len
    tok_adv()

    // Raw machine byte emission (x86-64 only): asm { "db" 0x90, 0x90 }
    if str_eq_cstr(op_p, op_l, "db") {
        if g_target_arch != ARCH_X86_64 {
            tok_die("inline asm 'db' is only valid on x86_64 (use 'dw' for 32-bit AArch64 words)")
        }
        while tok_kind() != TokKind.RBrace && tok_kind() != TokKind.Eof {
            if tok_kind() == TokKind.Comma { tok_adv(); continue }
            let b = eval_const_expr()
            ir_emit_aux(IROp.Asm, -1, -1, -1, AsmOp.RawByte, b & 0xFF)
        }
        tok_expect(TokKind.RBrace, "expected '}' closing asm block")
        return
    }
    // Raw 32-bit machine word emission (AArch64): asm { "dw" 0xD503201F }
    if str_eq_cstr(op_p, op_l, "dw") {
        if g_target_arch != ARCH_AARCH64 {
            tok_die("inline asm 'dw' is only valid on aarch64 targets")
        }
        while tok_kind() != TokKind.RBrace && tok_kind() != TokKind.Eof {
            if tok_kind() == TokKind.Comma { tok_adv(); continue }
            let w = eval_const_expr()
            ir_emit_aux(IROp.Asm, -1, -1, -1, AsmOp.RawWord32, w & 0xFFFFFFFF)
        }
        tok_expect(TokKind.RBrace, "expected '}' closing asm block")
        return
    }

    var aop: i64 = AsmOp.Nop
    if str_eq_cstr(op_p, op_l, "nop")         { aop = AsmOp.Nop }
    else if str_eq_cstr(op_p, op_l, "rdtsc")  { aop = AsmOp.Rdtsc }
    else if str_eq_cstr(op_p, op_l, "pause")  { aop = AsmOp.Pause }
    else if str_eq_cstr(op_p, op_l, "mfence") { aop = AsmOp.Mfence }
    else if str_eq_cstr(op_p, op_l, "lfence") { aop = AsmOp.Lfence }
    else if str_eq_cstr(op_p, op_l, "sfence") { aop = AsmOp.Sfence }
    else if str_eq_cstr(op_p, op_l, "int3")   { aop = AsmOp.Int3 }
    else if str_eq_cstr(op_p, op_l, "cpuid")  {
        if g_target_arch != ARCH_X86_64 { tok_die("inline asm 'cpuid' is only available on x86_64") }
        aop = AsmOp.Cpuid
    }
    else if str_eq_cstr(op_p, op_l, "bswap64"){ aop = AsmOp.Bswap64 }
    else if str_eq_cstr(op_p, op_l, "bswap32"){ aop = AsmOp.Bswap32 }
    else if str_eq_cstr(op_p, op_l, "bsr")    {
        if g_target_arch != ARCH_X86_64 { tok_die("inline asm 'bsr' is x86_64-only (use 'lzcnt' on aarch64)") }
        aop = AsmOp.Bsr
    }
    else if str_eq_cstr(op_p, op_l, "bsf")    {
        if g_target_arch != ARCH_X86_64 { tok_die("inline asm 'bsf' is x86_64-only (use 'tzcnt' on aarch64)") }
        aop = AsmOp.Bsf
    }
    else if str_eq_cstr(op_p, op_l, "popcnt") {
        if g_target_arch == ARCH_X86_64 && !cpu_has(CPU_FEAT_POPCNT) {
            tok_die("inline asm 'popcnt' requires POPCNT (--cpu=x86-64-v2 or higher; not in --cpu=baseline)")
        }
        aop = AsmOp.Popcnt
    }
    else if str_eq_cstr(op_p, op_l, "lzcnt")  {
        if g_target_arch == ARCH_X86_64 && !cpu_has(CPU_FEAT_LZCNT) {
            tok_die("inline asm 'lzcnt' requires LZCNT (--cpu=x86-64-v3 or higher; use 'bsr' on --cpu=baseline)")
        }
        aop = AsmOp.Lzcnt
    }
    else if str_eq_cstr(op_p, op_l, "tzcnt")  {
        if g_target_arch == ARCH_X86_64 && !cpu_has(CPU_FEAT_BMI1) {
            tok_die("inline asm 'tzcnt' requires BMI1 (--cpu=x86-64-v3 or higher; use 'bsf' on --cpu=baseline)")
        }
        aop = AsmOp.Tzcnt
    }
    else { tok_die("unsupported inline asm mnemonic") }

    var has_out: i64 = 0
    var out_e: ExprVal
    var in1_v: i64 = -1

    // Optional outputs: `: "=r"(dst)`
    if tok_kind() == TokKind.Colon {
        tok_adv()
        if tok_kind() == TokKind.Str {
            tok_adv() // constraint string
            tok_expect(TokKind.LParen, "expected '(' after asm constraint")
            lower_expr(&out_e)
            tok_expect(TokKind.RParen, "expected ')' after asm output")
            has_out = 1
        }
    }
    // Optional inputs: `: "r"(src)`
    if tok_kind() == TokKind.Colon {
        tok_adv()
        if tok_kind() == TokKind.Str {
            tok_adv()
            tok_expect(TokKind.LParen, "expected '(' after asm input constraint")
            var ie: ExprVal
            lower_rval(&ie)
            in1_v = ie.vreg
            tok_expect(TokKind.RParen, "expected ')' after asm input")
        }
    }
    tok_expect(TokKind.RBrace, "expected '}' closing asm block")

    var dst_v: i64 = -1
    if has_out != 0 {
        dst_v = ir_new_vreg(TID_U64)
    }
    ir_emit(IROp.Asm, dst_v, in1_v, -1, aop, TID_U64)
    if has_out != 0 {
        if out_e.slot_idx >= 0 {
            ir_emit(IROp.SlotStore, -1, dst_v, -1, out_e.slot_idx, out_e.tid)
        } else {
            let av = expr_materialize_addr(&out_e)
            ir_emit(IROp.Store, -1, av, dst_v, 0, out_e.tid)
        }
    }
}

// Statement Lowering
fn lower_block() {
    tok_expect(TokKind.LBrace, "expected '{'")
    scope_push()
    while tok_kind() != TokKind.RBrace && tok_kind() != TokKind.Eof {
        skip_semis()
        if tok_kind() == TokKind.RBrace { break }
        lower_stmt()
    }
    scope_pop()
    tok_expect(TokKind.RBrace, "expected '}'")
}

// Skip any remaining `else [comptime] if ... { ... } ... [else { ... }]` branches
fn skip_comptime_else_chain() {
    while tok_kind() == TokKind.KwElse {
        tok_adv() // 'else'
        if tok_kind() == TokKind.KwComptime || tok_kind() == TokKind.KwIf {
            if tok_kind() == TokKind.KwComptime { tok_adv() }
            tok_expect(TokKind.KwIf, "expected 'if' after 'else comptime'")
            eval_cfg_cond()
            skip_balanced_braces()
        } else {
            skip_balanced_braces()
            break
        }
    }
}

// Lower arbitrarily long `comptime if cond1 { ... } else [comptime] if cond2 { ... } else { ... }` chains
fn lower_comptime_if() {
    let cond_ok = eval_cfg_cond()
    if cond_ok {
        lower_block()
        skip_comptime_else_chain()
    } else {
        skip_balanced_braces()
        if tok_kind() == TokKind.KwElse {
            tok_adv() // 'else'
            if tok_kind() == TokKind.KwComptime || tok_kind() == TokKind.KwIf {
                if tok_kind() == TokKind.KwComptime { tok_adv() }
                tok_expect(TokKind.KwIf, "expected 'if' after 'else comptime'")
                lower_comptime_if()
            } else {
                lower_block()
            }
        }
    }
}

fn lower_stmt() {
    skip_semis()
    let k = tok_kind()

    if k == TokKind.LBrace {
        lower_block()
        return
    }

    if k == TokKind.KwDefer {
        tok_adv()
        defer_push(g_tok_pos)
        // Skip the deferred statement for now (will be lowered in LIFO at scope/return exit)
        if tok_kind() == TokKind.LBrace {
            skip_balanced_braces()
        } else {
            let dline = cur_tok().line
            while tok_kind() != TokKind.Eof && tok_kind() != TokKind.Semi &&
                  tok_kind() != TokKind.RBrace && cur_tok().line == dline {
                tok_adv()
            }
            if tok_kind() == TokKind.Semi { tok_adv() }
        }
        return
    }

    if k == TokKind.KwAsm {
        lower_asm_stmt()
        return
    }

    // comptime if cond1 { ... } [else [comptime] if cond2 { ... }]* [else { ... }]
    if k == TokKind.KwComptime {
        tok_adv()
        tok_expect(TokKind.KwIf, "expected 'if' after 'comptime'")
        lower_comptime_if()
        return
    }

    // match expr { pat1, pat2 => body, _ => body }
    if k == TokKind.KwMatch {
        tok_adv()
        var scrut: ExprVal
        lower_rval(&scrut)
        tok_expect(TokKind.LBrace, "expected '{' after match expression")
        let lbl_end = ir_new_label()
        while tok_kind() != TokKind.RBrace && tok_kind() != TokKind.Eof {
            skip_semis()
            if tok_kind() == TokKind.Comma { tok_adv(); continue }
            if tok_kind() == TokKind.RBrace { break }

            // Check wildcard `_` arm
            if tok_kind() == TokKind.Ident && str_eq_cstr(cur_tok().ptr, cur_tok().len, "_") {
                tok_adv()
                tok_expect(TokKind.FatArrow, "expected '=>' after match pattern")
                if tok_kind() == TokKind.LBrace { lower_block() } else { lower_stmt() }
                ir_emit(IROp.Jmp, -1, -1, -1, lbl_end, TID_VOID)
                continue
            }

            // Collect 1..N comma-separated constant patterns for this arm
            var pats: [64]i64
            var pcnt: i64 = 0
            while tok_kind() != TokKind.FatArrow && tok_kind() != TokKind.Eof {
                if pcnt > 0 { tok_expect(TokKind.Comma, "expected ',' or '=>' in match arm") }
                let pv = eval_const_expr()
                if pcnt < 64 {
                    pats[pcnt] = pv
                    pcnt += 1
                } else {
                    tok_die("too many patterns in single match arm")
                }
            }
            tok_expect(TokKind.FatArrow, "expected '=>' after match pattern")
            let lbl_next = ir_new_label()
            if pcnt == 1 {
                let cv = emit_const_i(pats[0], scrut.tid)
                let eq = ir_new_vreg(TID_BOOL)
                ir_emit(IROp.Eq, eq, scrut.vreg, cv, 0, TID_BOOL)
                ir_emit(IROp.BrZ, -1, eq, -1, lbl_next, TID_BOOL)
            } else {
                let lbl_arm = ir_new_label()
                var pi: i64 = 0
                while pi < pcnt {
                    let cv = emit_const_i(pats[pi], scrut.tid)
                    let eq = ir_new_vreg(TID_BOOL)
                    ir_emit(IROp.Eq, eq, scrut.vreg, cv, 0, TID_BOOL)
                    if pi + 1 < pcnt {
                        ir_emit(IROp.BrNZ, -1, eq, -1, lbl_arm, TID_BOOL)
                    } else {
                        ir_emit(IROp.BrZ, -1, eq, -1, lbl_next, TID_BOOL)
                    }
                    pi += 1
                }
                ir_emit(IROp.Label, lbl_arm, -1, -1, 0, TID_VOID)
            }
            if tok_kind() == TokKind.LBrace { lower_block() } else { lower_stmt() }
            ir_emit(IROp.Jmp, -1, -1, -1, lbl_end, TID_VOID)
            ir_emit(IROp.Label, lbl_next, -1, -1, 0, TID_VOID)
        }
        tok_expect(TokKind.RBrace, "expected '}' closing match")
        ir_emit(IROp.Label, lbl_end, -1, -1, 0, TID_VOID)
        return
    }

    if k == TokKind.KwLet || k == TokKind.KwVar {
        let is_let: i64 = (k == TokKind.KwLet) as i64
        tok_adv()
        let nt = cur_tok()
        let nh = fnv1a(nt.ptr, nt.len)
        tok_adv()
        var tid: i64 = -1
        if tok_kind() == TokKind.Colon {
            tok_adv()
            tid = parse_type()
        }
        if tok_kind() == TokKind.Assign {
            tok_adv()
            var rhs: ExprVal
            lower_rval(&rhs)
            if tid < 0 {
                tid = rhs.tid
            } else if !type_assign_compat(tid, rhs.tid) {
                tok_die("type mismatch in variable initializer")
            }
            let si = fn_add_slot(nh, tid, 0, 0)
            g_all_slots[g_cur_slot_base + si].is_const = is_let
            if type_is_aggregate(tid) {
                let av = ir_new_vreg(type_make_ptr(tid, 0))
                ir_emit(IROp.LeaLocal, av, -1, -1, si, type_make_ptr(tid, 0))
                ir_emit(IROp.Memcpy, -1, av, rhs.vreg, type_sizeof(tid), TID_VOID)
            } else {
                var vv = rhs.vreg
                if type_is_float(tid) && rhs.tid != tid {
                    vv = emit_cast_if_needed(vv, rhs.tid, tid)
                }
                ir_emit(IROp.SlotStore, -1, vv, -1, si, tid)
            }
        } else {
            if tid < 0 { tok_die("var declaration requires type or initializer") }
            let si = fn_add_slot(nh, tid, 0, 0)
            g_all_slots[g_cur_slot_base + si].is_const = is_let
            if type_is_aggregate(tid) {
                let av = ir_new_vreg(type_make_ptr(tid, 0))
                ir_emit(IROp.LeaLocal, av, -1, -1, si, type_make_ptr(tid, 0))
                ir_emit(IROp.Memzero, -1, av, -1, type_sizeof(tid), TID_VOID)
            } else if type_is_float(tid) {
                let zv = ir_new_vreg(tid)
                ir_emit(IROp.ConstF, zv, -1, -1, 0, tid)
                ir_emit(IROp.SlotStore, -1, zv, -1, si, tid)
            } else if type_is_simd(tid) {
                let zs = emit_const_i(0, TID_I32)
                let zv = ir_new_vreg(tid)
                ir_emit(IROp.VSplat, zv, zs, -1, 0, tid)
                ir_emit(IROp.SlotStore, -1, zv, -1, si, tid)
            } else {
                let zv = emit_const_i(0, tid)
                ir_emit(IROp.SlotStore, -1, zv, -1, si, tid)
            }
        }
        return
    }

    if k == TokKind.KwIf {
        tok_adv()
        var cond: ExprVal
        lower_rval(&cond)
        let lbl_false = ir_new_label()
        ir_emit(IROp.BrZ, -1, cond.vreg, -1, lbl_false, TID_BOOL)
        lower_block()
        if tok_kind() == TokKind.KwElse {
            tok_adv()
            let lbl_end = ir_new_label()
            ir_emit(IROp.Jmp, -1, -1, -1, lbl_end, TID_VOID)
            ir_emit(IROp.Label, lbl_false, -1, -1, 0, TID_VOID)
            if tok_kind() == TokKind.KwIf {
                lower_stmt()
            } else {
                lower_block()
            }
            ir_emit(IROp.Label, lbl_end, -1, -1, 0, TID_VOID)
        } else {
            ir_emit(IROp.Label, lbl_false, -1, -1, 0, TID_VOID)
        }
        return
    }

    if k == TokKind.KwWhile {
        tok_adv()
        let lbl_head = ir_new_label()
        let lbl_end = ir_new_label()
        loop_push(lbl_head, lbl_end, g_defer_cnt)

        ir_emit(IROp.Label, lbl_head, -1, -1, 0, TID_VOID)
        var cond: ExprVal
        lower_rval(&cond)
        ir_emit(IROp.BrZ, -1, cond.vreg, -1, lbl_end, TID_BOOL)
        lower_block()
        ir_emit(IROp.Jmp, -1, -1, -1, lbl_head, TID_VOID)
        ir_emit(IROp.Label, lbl_end, -1, -1, 0, TID_VOID)

        g_loop_depth -= 1
        return
    }

    // for i in start..end { ... }
    if k == TokKind.KwFor {
        tok_adv()
        let it = cur_tok()
        let ih = fnv1a(it.ptr, it.len)
        tok_adv()
        tok_expect(TokKind.KwIn, "expected 'in' in for loop")
        var start_e: ExprVal
        lower_rval(&start_e)
        tok_expect(TokKind.DotDot, "expected '..' in for range")
        var end_e: ExprVal
        lower_rval(&end_e)

        scope_push()
        let si = fn_add_slot(ih, TID_I64, 0, 0)
        ir_emit(IROp.SlotStore, -1, start_e.vreg, -1, si, TID_I64)
        let end_slot = fn_add_slot(0 as u64, TID_I64, 0, 0)
        ir_emit(IROp.SlotStore, -1, end_e.vreg, -1, end_slot, TID_I64)

        let lbl_head = ir_new_label()
        let lbl_step = ir_new_label()
        let lbl_end  = ir_new_label()
        loop_push(lbl_step, lbl_end, g_defer_cnt)

        ir_emit(IROp.Label, lbl_head, -1, -1, 0, TID_VOID)
        let iv = ir_new_vreg(TID_I64)
        ir_emit(IROp.SlotLoad, iv, -1, -1, si, TID_I64)
        let ev = ir_new_vreg(TID_I64)
        ir_emit(IROp.SlotLoad, ev, -1, -1, end_slot, TID_I64)
        let cmp = ir_new_vreg(TID_BOOL)
        ir_emit(IROp.SLt, cmp, iv, ev, 0, TID_BOOL)
        ir_emit(IROp.BrZ, -1, cmp, -1, lbl_end, TID_BOOL)

        lower_block()

        ir_emit(IROp.Label, lbl_step, -1, -1, 0, TID_VOID)
        let iv2 = ir_new_vreg(TID_I64)
        ir_emit(IROp.SlotLoad, iv2, -1, -1, si, TID_I64)
        let one = emit_const_i(1, TID_I64)
        let next_v = ir_new_vreg(TID_I64)
        ir_emit(IROp.Add, next_v, iv2, one, 0, TID_I64)
        ir_emit(IROp.SlotStore, -1, next_v, -1, si, TID_I64)
        ir_emit(IROp.Jmp, -1, -1, -1, lbl_head, TID_VOID)
        ir_emit(IROp.Label, lbl_end, -1, -1, 0, TID_VOID)

        g_loop_depth -= 1
        scope_pop()
        return
    }

    if k == TokKind.KwBreak {
        tok_adv()
        if g_loop_depth <= 0 { tok_die("break outside loop") }
        run_defers_down_to(g_loop_defer_mark[g_loop_depth - 1])
        ir_emit(IROp.Jmp, -1, -1, -1, g_loop_brk_lbl[g_loop_depth - 1], TID_VOID)
        return
    }

    if k == TokKind.KwContinue {
        tok_adv()
        if g_loop_depth <= 0 { tok_die("continue outside loop") }
        run_defers_down_to(g_loop_defer_mark[g_loop_depth - 1])
        ir_emit(IROp.Jmp, -1, -1, -1, g_loop_cont_lbl[g_loop_depth - 1], TID_VOID)
        return
    }

    if k == TokKind.KwReturn {
        tok_adv()
        let ret_tid = g_funcs[g_cur_fn_idx].ret_tid
        if ret_tid == TID_VOID || tok_kind() == TokKind.RBrace || tok_kind() == TokKind.Semi {
            run_defers_down_to(0)
            ir_emit(IROp.Ret, -1, -1, -1, 0, TID_VOID)
        } else {
            var rv: ExprVal
            lower_rval(&rv)
            if !type_assign_compat(ret_tid, rv.tid) {
                tok_die("return expression type does not match function return type")
            }
            var v = rv.vreg
            if (type_is_float(ret_tid) || (type_is_int(ret_tid) && ret_tid != TID_BOOL && type_sizeof(ret_tid) < 8)) && rv.tid != ret_tid {
                v = emit_cast_if_needed(v, rv.tid, ret_tid)
            }
            run_defers_down_to(0)
            ir_emit(IROp.Ret, -1, v, -1, 0, ret_tid)
        }
        return
    }

    // Expression statement or assignment
    var lhs: ExprVal
    lower_expr(&lhs)
    let ak = tok_kind()
    if ak == TokKind.Assign || (ak >= TokKind.PlusEq && ak <= TokKind.ShrEq) {
        if lhs.is_lval == 0 { tok_die("assignment target is not assignable") }
        if lhs.is_const != 0 { tok_die("cannot assign to immutable 'let' binding or '*const' target") }
        tok_adv()
        var rhs: ExprVal
        lower_rval(&rhs)

        if ak == TokKind.Assign {
            if !type_assign_compat(lhs.tid, rhs.tid) {
                tok_die("type mismatch in assignment")
            }
            if type_is_aggregate(lhs.tid) {
                let dst_a = expr_materialize_addr(&lhs)
                ir_emit(IROp.Memcpy, -1, dst_a, rhs.vreg, type_sizeof(lhs.tid), TID_VOID)
            } else {
                var vv = rhs.vreg
                if type_is_float(lhs.tid) && rhs.tid != lhs.tid {
                    vv = emit_cast_if_needed(vv, rhs.tid, lhs.tid)
                }
                if lhs.slot_idx >= 0 {
                    ir_emit(IROp.SlotStore, -1, vv, -1, lhs.slot_idx, lhs.tid)
                } else {
                    ir_emit(IROp.Store, -1, lhs.vreg, vv, 0, lhs.tid)
                }
            }
            return
        }

        // Compound assignment: load old lhs, apply op, store back
        var old_v: i64 = 0
        if lhs.slot_idx >= 0 {
            old_v = ir_new_vreg(lhs.tid)
            ir_emit(IROp.SlotLoad, old_v, -1, -1, lhs.slot_idx, lhs.tid)
        } else {
            old_v = ir_new_vreg(lhs.tid)
            ir_emit(IROp.Load, old_v, lhs.vreg, -1, 0, lhs.tid)
        }

        var rv = rhs.vreg
        if type_is_float(lhs.tid) && rhs.tid != lhs.tid {
            rv = emit_cast_if_needed(rv, rhs.tid, lhs.tid)
        }
        // Pointer scaling for += / -=
        if type_is_ptr(lhs.tid) && (ak == TokKind.PlusEq || ak == TokKind.MinusEq) {
            let esz = type_sizeof(g_types[lhs.tid].inner)
            if esz > 1 {
                let csz = emit_const_i(esz, TID_I64)
                let scaled = ir_new_vreg(TID_I64)
                ir_emit(IROp.Mul, scaled, rv, csz, 0, TID_I64)
                rv = scaled
            }
        }

        let res = ir_new_vreg(lhs.tid)
        if type_is_simd(lhs.tid) {
            if ak == TokKind.PlusEq       { ir_emit(IROp.VAdd, res, old_v, rv, 0, lhs.tid) }
            else if ak == TokKind.MinusEq { ir_emit(IROp.VSub, res, old_v, rv, 0, lhs.tid) }
            else if ak == TokKind.StarEq  { ir_emit(IROp.VMul, res, old_v, rv, 0, lhs.tid) }
            else if ak == TokKind.SlashEq { ir_emit(IROp.VDiv, res, old_v, rv, 0, lhs.tid) }
            else if ak == TokKind.OrEq    { ir_emit(IROp.VOr,  res, old_v, rv, 0, lhs.tid) }
            else if ak == TokKind.AndEq   { ir_emit(IROp.VAnd, res, old_v, rv, 0, lhs.tid) }
            else                          { ir_emit(IROp.VXor, res, old_v, rv, 0, lhs.tid) }
        } else if type_is_float(lhs.tid) {
            if ak == TokKind.PlusEq       { ir_emit(IROp.FAdd, res, old_v, rv, 0, lhs.tid) }
            else if ak == TokKind.MinusEq { ir_emit(IROp.FSub, res, old_v, rv, 0, lhs.tid) }
            else if ak == TokKind.StarEq  { ir_emit(IROp.FMul, res, old_v, rv, 0, lhs.tid) }
            else                          { ir_emit(IROp.FDiv, res, old_v, rv, 0, lhs.tid) }
        } else {
            let u = type_is_unsigned(lhs.tid)
            if ak == TokKind.PlusEq          { ir_emit(IROp.Add, res, old_v, rv, 0, lhs.tid) }
            else if ak == TokKind.MinusEq    { ir_emit(IROp.Sub, res, old_v, rv, 0, lhs.tid) }
            else if ak == TokKind.StarEq     { ir_emit(IROp.Mul, res, old_v, rv, 0, lhs.tid) }
            else if ak == TokKind.SlashEq    { if u { ir_emit(IROp.UDiv, res, old_v, rv, 0, lhs.tid) } else { ir_emit(IROp.SDiv, res, old_v, rv, 0, lhs.tid) } }
            else if ak == TokKind.PercentEq  { if u { ir_emit(IROp.URem, res, old_v, rv, 0, lhs.tid) } else { ir_emit(IROp.SRem, res, old_v, rv, 0, lhs.tid) } }
            else if ak == TokKind.OrEq       { ir_emit(IROp.Or,  res, old_v, rv, 0, lhs.tid) }
            else if ak == TokKind.AndEq      { ir_emit(IROp.And, res, old_v, rv, 0, lhs.tid) }
            else if ak == TokKind.CaretEq    { ir_emit(IROp.Xor, res, old_v, rv, 0, lhs.tid) }
            else if ak == TokKind.ShlEq      { ir_emit(IROp.Shl, res, old_v, rv, 0, lhs.tid) }
            else                             { if u { ir_emit(IROp.Shr, res, old_v, rv, 0, lhs.tid) } else { ir_emit(IROp.Sar, res, old_v, rv, 0, lhs.tid) } }
        }

        if lhs.slot_idx >= 0 {
            ir_emit(IROp.SlotStore, -1, res, -1, lhs.slot_idx, lhs.tid)
        } else {
            ir_emit(IROp.Store, -1, lhs.vreg, res, 0, lhs.tid)
        }
    }
}

// Helper: lower the body of function `fi` (assumes cur_tok() is '{')
fn lower_fn_body(fi: i64) {
    g_cur_fn_idx = fi
    g_cur_vreg_cnt = 0
    g_cur_label_cnt = 0
    g_cur_slot_base = g_all_slot_cnt
    g_cur_slot_cnt = 0
    g_scope_depth = 0
    g_defer_cnt = 0
    g_loop_depth = 0

    let ir_start = g_ir_cnt

    // Register parameter slots (indices 0 .. param_cnt - 1)
    let pstart = g_funcs[fi].param_start
    let pcnt = g_funcs[fi].param_cnt
    var pi: i64 = 0
    while pi < pcnt {
        fn_add_slot(g_fn_params[pstart + pi].name_hash, g_fn_params[pstart + pi].type_id, 1, pi)
        pi += 1
    }

    lower_block()

    // Ensure trailing Ret (strict CFG reachability check on non-void functions)
    if g_ir_cnt == ir_start || g_ir[g_ir_cnt - 1].op != IROp.Ret {
        if g_funcs[fi].ret_tid == TID_VOID {
            ir_emit(IROp.Ret, -1, -1, -1, 0, TID_VOID)
        } else {
            if g_ir_cnt == ir_start {
                tok_die("non-void function is missing a return statement")
            }
            if g_cur_label_cnt > g_fe_lbl_cap {
                g_fe_lbl_reach = mmap_grow_buf(g_fe_lbl_reach, g_fe_lbl_cap, sizeof(u8), g_cur_label_cnt, &g_fe_lbl_cap)
            }
            var li: i64 = 0
            while li < g_cur_label_cnt {
                g_fe_lbl_reach[li] = 0 as u8
                li += 1
            }
            var changed: i64 = 1
            var end_reach: i64 = 0
            while changed != 0 {
                changed = 0
                var reach: i64 = 1
                var k = ir_start
                while k < g_ir_cnt {
                    let op = g_ir[k].op
                    if op == IROp.Label {
                        let lid = g_ir[k].dst
                        if lid >= 0 && lid < g_cur_label_cnt && g_fe_lbl_reach[lid] != 0 { reach = 1 }
                    } else if reach != 0 {
                        if op == IROp.Ret {
                            reach = 0
                        } else if op == IROp.Jmp {
                            let lid = g_ir[k].imm
                            if lid >= 0 && lid < g_cur_label_cnt && g_fe_lbl_reach[lid] == 0 {
                                g_fe_lbl_reach[lid] = 1 as u8
                                changed = 1
                            }
                            reach = 0
                        } else if op == IROp.BrZ || op == IROp.BrNZ {
                            let lid = g_ir[k].imm
                            if lid >= 0 && lid < g_cur_label_cnt && g_fe_lbl_reach[lid] == 0 {
                                g_fe_lbl_reach[lid] = 1 as u8
                                changed = 1
                            }
                        }
                    }
                    k += 1
                }
                end_reach = reach
            }
            if end_reach != 0 {
                tok_die("not all control paths return a value in non-void function")
            }
            ir_emit(IROp.Ret, -1, -1, -1, 0, TID_VOID)
        }
    }

    g_funcs[fi].ir_start = ir_start
    g_funcs[fi].ir_count = g_ir_cnt - ir_start
    g_funcs[fi].vreg_count = g_cur_vreg_cnt
    g_funcs[fi].label_count = g_cur_label_cnt
    g_funcs[fi].slot_start = g_cur_slot_base
    g_funcs[fi].slot_count = g_all_slot_cnt - g_cur_slot_base
}

// --- Pass 3: Lower All Top-Level & Monomorphized Generic Functions into IR ---
fn lower_program() {
    g_tok_pos = 0
    while tok_kind() != TokKind.Eof {
        parse_attrs()
        let k = tok_kind()
        if k == TokKind.Eof { break }
        if g_attr.cfg_ok == 0 {
            skip_top_decl()
            continue
        }
        if k == TokKind.KwExtern {
            tok_adv() // 'extern'
            tok_adv() // "lib"
            tok_adv() // 'fn'
            tok_adv() // name
            skip_balanced_parens()
            if tok_kind() == TokKind.Arrow {
                tok_adv()
                parse_type()
            }
            continue
        }
        if k != TokKind.KwFn {
            if k == TokKind.LBrace {
                skip_balanced_braces()
            } else {
                tok_adv()
            }
            continue
        }

        let mh = cur_mod_hash()
        tok_adv() // 'fn'
        let nt = cur_tok()
        let nh = fnv1a(nt.ptr, nt.len)
        tok_adv()

        // Skip generic fn templates (lowered when monomorphized below)
        if tok_kind() == TokKind.LBrack {
            skip_balanced_brackets()
            skip_balanced_parens()
            if tok_kind() == TokKind.Arrow {
                tok_adv()
                while tok_kind() != TokKind.LBrace && tok_kind() != TokKind.Eof { tok_adv() }
            }
            skip_balanced_braces()
            continue
        }

        var fi = func_find_mod(mh, nh)
        if fi < 0 { fi = func_find(nh) }

        skip_balanced_parens()
        if tok_kind() == TokKind.Arrow {
            tok_adv()
            parse_type()
        }
        lower_fn_body(fi)
        ir_reclaim_old()
    }

    // Drain generic function instantiation queue (supports generics calling generics)
    var progress: bool = true
    while progress {
        progress = false
        var gi: i64 = 0
        while gi < g_gen_inst_cnt {
            if g_gen_insts[gi].kind == 1 && g_gen_insts[gi].lowered == 0 {
                g_gen_insts[gi].lowered = 1
                progress = true
                let fi = g_gen_insts[gi].result_id
                let tmpl_idx = g_gen_insts[gi].tmpl_idx

                let saved_tbind = g_tbind_cnt
                var ai: i64 = 0
                while ai < g_gen_insts[gi].arg_cnt {
                    tbind_push(g_gen_tmpls[tmpl_idx].tparam_hash[ai], g_gen_insts[gi].arg_tids[ai])
                    ai += 1
                }

                g_tok_pos = g_gen_tmpls[tmpl_idx].tok_pos
                skip_balanced_brackets()
                skip_balanced_parens()
                if tok_kind() == TokKind.Arrow {
                    tok_adv()
                    parse_type()
                }
                lower_fn_body(fi)
                ir_reclaim_old()
                g_tbind_cnt = saved_tbind
            }
            gi += 1
        }
    }
}
