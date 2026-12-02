// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// FicshScript Compiler (ficshc) - Static CFG Memory & Allocation-Flow Auditor
// Non-Rust philosophy: unrestricted C-style raw pointers & arbitrary aliasing
//   - Interprocedural summary inference for unannotated alloc-returning & freeing/consuming wrappers
//   - Bitmask alias tracking + handle-state tracking across converged CFG fixed-point dataflow
//   - Hard ERROR on obvious compile-time bugs:
//       * unconditional memory leak & loop re-allocation overwrite leak
//       * definite double-free & freeing stack/global/static pointers
//       * definite use-after-free (loads, stores, atomics, memcpy/memzero, calls, returns)
//       * dangling stack escapes (returning &local, returning slice/struct containing &local,
//         storing &local into a global)
//       * definite null pointer dereference
//       * compile-time constant out-of-bounds array/slice index & negative alloc size
//   - WARNING on uncertain/branch-ambiguous paths:
//       * potential leak / double-free / use-after-free on some path
//       * storing &local into caller pointer parameter
//       * optional -Wmem-unchecked-alloc warning on dereferencing unchecked @alloc return
//   - Granular opt-out: @no_mem_audit, @allow(mem_leak|mem_uaf|mem_double_free|mem_escape|
//     mem_null|mem_oob|mem_unchecked_alloc|mem_warn|mem_all), --no-mem-audit,
//     --no-mem-warnings, -Wno-mem-*, and --mem-warnings-as-errors

const MA_NONE  = 0
const MA_ALIVE = 1
const MA_FREED = 2
const MA_OTHER = 4

// Pointer origin / location bitflags
const MA_LOC_STACK          = 1
const MA_LOC_STATIC         = 2
const MA_LOC_CONTAINS_STACK = 4
const MA_LOC_PARAM_PTR      = 8

// Nullability abstract lattice bitflags
const MA_NULL_NONE      = 0
const MA_NULL_YES       = 1
const MA_NULL_NO        = 2
const MA_NULL_UNCHECKED = 4

var g_audit_errors: i64 = 0
var g_audit_warnings: i64 = 0

// Growable interprocedural summary buffers (indexed by func idx)
var g_ma_sum_ret_alloc: *i64 = 0    // 1 = inferred must-return alloc
var g_ma_sum_param_role: *i64 = 0   // AllocRole.Free / Consume / None
var g_ma_sum_param_arg: *i64 = 0    // 0-based param idx
var g_ma_sum_param_may: *i64 = 0    // 0 = must, 1 = may
var g_ma_sum_cap: i64 = 0

// Growable per-function scratch buffers (no fixed per-fn alloc/block/slot/vreg caps)
var g_ma_blk_start: *i64 = 0
var g_ma_blk_end: *i64 = 0
var g_ma_succ0: *i64 = 0
var g_ma_succ1: *i64 = 0
var g_ma_reached: *i64 = 0
var g_ma_dirty: *i64 = 0
var g_ma_blk_cap: i64 = 0

var g_ma_lbl_blk: *i64 = 0
var g_ma_lbl_cap: i64 = 0

var g_ma_in_st: *i64 = 0      // [blk_cnt * aid_cnt]
var g_ma_in_st_cap: i64 = 0
var g_ma_in_said: *i64 = 0    // [blk_cnt * scnt]
var g_ma_in_smask: *u64 = 0   // [blk_cnt * scnt]
var g_ma_in_sst: *i64 = 0     // [blk_cnt * scnt]
var g_ma_in_sloc: *i64 = 0    // [blk_cnt * scnt]
var g_ma_in_snull: *i64 = 0   // [blk_cnt * scnt]
var g_ma_in_sl_cap: i64 = 0

var g_ma_inst_aid: *i64 = 0   // per IR inst in current fn -> aid or -1
var g_ma_inst_cap: i64 = 0

var g_ma_vreg_aid: *i64 = 0
var g_ma_vreg_mask: *u64 = 0
var g_ma_vreg_st: *i64 = 0
var g_ma_vreg_loc: *i64 = 0
var g_ma_vreg_null: *i64 = 0
var g_ma_vreg_sslot: *i64 = 0 // local slot index if LeaLocal or SlotLoad
var g_ma_vreg_is_lea: *i64 = 0 // 1 if vreg is address of sslot (LeaLocal), 0 if value from SlotLoad
var g_ma_vreg_ckn: *i64 = 0   // 1 if constant int value known
var g_ma_vreg_cval: *i64 = 0  // constant int value
var g_ma_cmp_v: *i64 = 0      // vreg compared against null (0), or -1
var g_ma_cmp_eq: *i64 = 0     // 1 if Eq(v, 0), 0 if Ne(v, 0)
var g_ma_is_zero: *i64 = 0    // 1 if vreg is ConstI(0)
var g_ma_vreg_cap: i64 = 0

var g_ma_aid_alloc_line: *i64 = 0
var g_ma_aid_free_line: *i64 = 0
var g_ma_aid_realloc_src: *i64 = 0
var g_ma_aid_realloc_smask: *u64 = 0
var g_ma_aid_realloc_prev: *i64 = 0
var g_ma_aid_realloc_slot: *i64 = 0
var g_ma_cur_st: *i64 = 0
var g_ma_alt_st: *i64 = 0
var g_ma_aid_cap: i64 = 0

var g_ma_cur_said: *i64 = 0
var g_ma_cur_smask: *u64 = 0
var g_ma_cur_sst: *i64 = 0
var g_ma_cur_sloc: *i64 = 0
var g_ma_cur_snull: *i64 = 0
var g_ma_cur_sckn: *i64 = 0
var g_ma_cur_scval: *i64 = 0
var g_ma_alt_sst: *i64 = 0
var g_ma_alt_snull: *i64 = 0
var g_ma_alt_snull2: *i64 = 0
var g_ma_tslots: *i64 = 0
var g_ma_slot_cap: i64 = 0

fn audit_init() {
    g_ma_sum_cap   = 512
    g_ma_blk_cap   = 256
    g_ma_lbl_cap   = 1024
    g_ma_in_st_cap = 16384
    g_ma_in_sl_cap = 65536
    g_ma_inst_cap  = 4096
    g_ma_vreg_cap  = 8192
    g_ma_aid_cap   = 64
    g_ma_slot_cap  = 256

    g_ma_sum_ret_alloc  = mmap_alloc_buf(g_ma_sum_cap, sizeof(i64)) as *i64
    g_ma_sum_param_role = mmap_alloc_buf(g_ma_sum_cap, sizeof(i64)) as *i64
    g_ma_sum_param_arg  = mmap_alloc_buf(g_ma_sum_cap, sizeof(i64)) as *i64
    g_ma_sum_param_may  = mmap_alloc_buf(g_ma_sum_cap, sizeof(i64)) as *i64

    g_ma_blk_start = mmap_alloc_buf(g_ma_blk_cap, sizeof(i64)) as *i64
    g_ma_blk_end   = mmap_alloc_buf(g_ma_blk_cap, sizeof(i64)) as *i64
    g_ma_succ0     = mmap_alloc_buf(g_ma_blk_cap, sizeof(i64)) as *i64
    g_ma_succ1     = mmap_alloc_buf(g_ma_blk_cap, sizeof(i64)) as *i64
    g_ma_reached   = mmap_alloc_buf(g_ma_blk_cap, sizeof(i64)) as *i64
    g_ma_dirty     = mmap_alloc_buf(g_ma_blk_cap, sizeof(i64)) as *i64
    g_ma_lbl_blk   = mmap_alloc_buf(g_ma_lbl_cap, sizeof(i64)) as *i64
    g_ma_in_st     = mmap_alloc_buf(g_ma_in_st_cap, sizeof(i64)) as *i64
    g_ma_in_said   = mmap_alloc_buf(g_ma_in_sl_cap, sizeof(i64)) as *i64
    g_ma_in_smask  = mmap_alloc_buf(g_ma_in_sl_cap, sizeof(u64)) as *u64
    g_ma_in_sst    = mmap_alloc_buf(g_ma_in_sl_cap, sizeof(i64)) as *i64
    g_ma_in_sloc   = mmap_alloc_buf(g_ma_in_sl_cap, sizeof(i64)) as *i64
    g_ma_in_snull  = mmap_alloc_buf(g_ma_in_sl_cap, sizeof(i64)) as *i64
    g_ma_inst_aid  = mmap_alloc_buf(g_ma_inst_cap, sizeof(i64)) as *i64

    g_ma_vreg_aid    = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_mask   = mmap_alloc_buf(g_ma_vreg_cap, sizeof(u64)) as *u64
    g_ma_vreg_st     = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_loc    = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_null   = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_sslot  = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_is_lea = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_ckn    = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_cval   = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_cmp_v       = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_cmp_eq      = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_is_zero     = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64

    g_ma_aid_alloc_line    = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_free_line     = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_realloc_src   = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_realloc_smask = mmap_alloc_buf(g_ma_aid_cap, sizeof(u64)) as *u64
    g_ma_aid_realloc_prev  = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_realloc_slot  = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_cur_st            = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_alt_st            = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64

    g_ma_cur_said   = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_cur_smask  = mmap_alloc_buf(g_ma_slot_cap, sizeof(u64)) as *u64
    g_ma_cur_sst    = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_cur_sloc   = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_cur_snull  = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_cur_sckn   = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_cur_scval  = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_alt_sst    = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_alt_snull  = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_alt_snull2 = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_tslots     = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
}

fn ma_ensure_sum_cap(need: i64) {
    if need <= g_ma_sum_cap { return }
    let old = g_ma_sum_cap
    var nc = old
    g_ma_sum_ret_alloc  = mmap_grow_buf(g_ma_sum_ret_alloc as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_sum_param_role = mmap_grow_buf(g_ma_sum_param_role as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_sum_param_arg  = mmap_grow_buf(g_ma_sum_param_arg as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_sum_param_may  = mmap_grow_buf(g_ma_sum_param_may as *u8, old, sizeof(i64), need, &g_ma_sum_cap) as *i64
}

fn ma_ensure_blk_cap(need: i64) {
    if need <= g_ma_blk_cap { return }
    let old = g_ma_blk_cap
    var nc = old
    g_ma_blk_start = mmap_grow_buf(g_ma_blk_start as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_blk_end   = mmap_grow_buf(g_ma_blk_end as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_succ0     = mmap_grow_buf(g_ma_succ0 as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_succ1     = mmap_grow_buf(g_ma_succ1 as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_reached   = mmap_grow_buf(g_ma_reached as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_dirty     = mmap_grow_buf(g_ma_dirty as *u8, old, sizeof(i64), need, &g_ma_blk_cap) as *i64
}

fn ma_ensure_lbl_cap(need: i64) {
    if need <= g_ma_lbl_cap { return }
    g_ma_lbl_blk = mmap_grow_buf(g_ma_lbl_blk as *u8, g_ma_lbl_cap, sizeof(i64), need, &g_ma_lbl_cap) as *i64
}

fn ma_ensure_inst_cap(need: i64) {
    if need <= g_ma_inst_cap { return }
    g_ma_inst_aid = mmap_grow_buf(g_ma_inst_aid as *u8, g_ma_inst_cap, sizeof(i64), need, &g_ma_inst_cap) as *i64
}

fn ma_ensure_vreg_cap(need: i64) {
    if need <= g_ma_vreg_cap { return }
    let old = g_ma_vreg_cap
    var nc = old
    g_ma_vreg_aid    = mmap_grow_buf(g_ma_vreg_aid as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_mask   = mmap_grow_buf(g_ma_vreg_mask as *u8, old, sizeof(u64), need, &nc) as *u64
    g_ma_vreg_st     = mmap_grow_buf(g_ma_vreg_st as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_loc    = mmap_grow_buf(g_ma_vreg_loc as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_null   = mmap_grow_buf(g_ma_vreg_null as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_sslot  = mmap_grow_buf(g_ma_vreg_sslot as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_is_lea = mmap_grow_buf(g_ma_vreg_is_lea as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_ckn    = mmap_grow_buf(g_ma_vreg_ckn as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_cval   = mmap_grow_buf(g_ma_vreg_cval as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cmp_v       = mmap_grow_buf(g_ma_cmp_v as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cmp_eq      = mmap_grow_buf(g_ma_cmp_eq as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_is_zero     = mmap_grow_buf(g_ma_is_zero as *u8, old, sizeof(i64), need, &g_ma_vreg_cap) as *i64
}

fn ma_ensure_aid_cap(need: i64) {
    if need <= g_ma_aid_cap { return }
    let old = g_ma_aid_cap
    var nc = old
    g_ma_aid_alloc_line    = mmap_grow_buf(g_ma_aid_alloc_line as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_free_line     = mmap_grow_buf(g_ma_aid_free_line as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_realloc_src   = mmap_grow_buf(g_ma_aid_realloc_src as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_realloc_smask = mmap_grow_buf(g_ma_aid_realloc_smask as *u8, old, sizeof(u64), need, &nc) as *u64
    g_ma_aid_realloc_prev  = mmap_grow_buf(g_ma_aid_realloc_prev as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_realloc_slot  = mmap_grow_buf(g_ma_aid_realloc_slot as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_st            = mmap_grow_buf(g_ma_cur_st as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_alt_st            = mmap_grow_buf(g_ma_alt_st as *u8, old, sizeof(i64), need, &g_ma_aid_cap) as *i64
}

fn ma_ensure_slot_cap(need: i64) {
    if need <= g_ma_slot_cap { return }
    let old = g_ma_slot_cap
    var nc = old
    g_ma_cur_said   = mmap_grow_buf(g_ma_cur_said as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_smask  = mmap_grow_buf(g_ma_cur_smask as *u8, old, sizeof(u64), need, &nc) as *u64
    g_ma_cur_sst    = mmap_grow_buf(g_ma_cur_sst as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_sloc   = mmap_grow_buf(g_ma_cur_sloc as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_snull  = mmap_grow_buf(g_ma_cur_snull as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_sckn   = mmap_grow_buf(g_ma_cur_sckn as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_scval  = mmap_grow_buf(g_ma_cur_scval as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_alt_sst    = mmap_grow_buf(g_ma_alt_sst as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_alt_snull  = mmap_grow_buf(g_ma_alt_snull as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_alt_snull2 = mmap_grow_buf(g_ma_alt_snull2 as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_tslots     = mmap_grow_buf(g_ma_tslots as *u8, old, sizeof(i64), need, &g_ma_slot_cap) as *i64
}

fn ma_ensure_in_st_cap(need: i64) {
    if need <= g_ma_in_st_cap { return }
    g_ma_in_st = mmap_grow_buf(g_ma_in_st as *u8, g_ma_in_st_cap, sizeof(i64), need, &g_ma_in_st_cap) as *i64
}

fn ma_ensure_in_sl_cap(need: i64) {
    if need <= g_ma_in_sl_cap { return }
    let old = g_ma_in_sl_cap
    var nc = old
    g_ma_in_said  = mmap_grow_buf(g_ma_in_said as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_in_smask = mmap_grow_buf(g_ma_in_smask as *u8, old, sizeof(u64), need, &nc) as *u64
    g_ma_in_sst   = mmap_grow_buf(g_ma_in_sst as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_in_sloc  = mmap_grow_buf(g_ma_in_sloc as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_in_snull = mmap_grow_buf(g_ma_in_snull as *u8, old, sizeof(i64), need, &g_ma_in_sl_cap) as *i64
}

fn ma_cat_name(cat: i64) -> *u8 {
    if cat == MA_CAT_LEAK      { return "mem_leak" }
    if cat == MA_CAT_UAF       { return "mem_uaf" }
    if cat == MA_CAT_DFREE     { return "mem_double_free" }
    if cat == MA_CAT_ESCAPE    { return "mem_escape" }
    if cat == MA_CAT_NULL      { return "mem_null" }
    if cat == MA_CAT_OOB       { return "mem_oob" }
    if cat == MA_CAT_UNCHECKED { return "mem_unchecked_alloc" }
    return "mem"
}

fn audit_diag(fi: i64, cat: i64, is_err: bool, line: i64, msg: *u8, ref_line: i64) {
    let sup = g_mem_suppress_mask | g_funcs[fi].mem_suppress
    if (sup & cat) != 0 { return }
    var hard = is_err
    if !hard {
        if g_mem_no_warnings != 0 || (sup & MA_SUPPRESS_WARN) != 0 { return }
        if g_mem_werror != 0 { hard = true }
    }
    if hard {
        eprint_cstr("ficshc mem-audit error [fn ")
        g_audit_errors += 1
    } else {
        eprint_cstr("ficshc mem-audit warning [fn ")
        g_audit_warnings += 1
    }
    if g_funcs[fi].name_ptr != null && g_funcs[fi].name_len > 0 {
        eprint_str(g_funcs[fi].name_ptr, g_funcs[fi].name_len)
    } else {
        eprint_cstr("<anon>")
    }
    eprint_cstr(":")
    eprint_i64(line)
    eprint_cstr("] [")
    eprint_cstr(ma_cat_name(cat))
    eprint_cstr("]: ")
    eprint_cstr(msg)
    if ref_line > 0 {
        eprint_cstr(" (allocation/free at line ")
        eprint_i64(ref_line)
        eprint_cstr(")")
    }
    eprint_cstr("\n")
}

// Resolve explicit AllocRole for a Call or CallExtern instruction (shared with mem_rt.fs!)
fn audit_call_role(inst: *IRInst, out_arg: *i64) -> i64 {
    out_arg[0] = 0
    if inst.op == IROp.Call {
        out_arg[0] = g_funcs[inst.imm].alloc_arg
        return g_funcs[inst.imm].alloc_role
    }
    if inst.op == IROp.CallExtern {
        let role = g_ext_fns[inst.imm].alloc_role
        if role != AllocRole.None {
            out_arg[0] = g_ext_fns[inst.imm].alloc_arg
            return role
        }
        // Built-in recognition for standard C heap allocators when declared via extern
        let nm = g_ext_fns[inst.imm].sym_name
        if nm != null {
            if cstr_eq(nm, "malloc") || cstr_eq(nm, "calloc") { return AllocRole.Alloc }
            if cstr_eq(nm, "free")    { out_arg[0] = 0; return AllocRole.Free }
            if cstr_eq(nm, "realloc") { out_arg[0] = 0; return AllocRole.Realloc }
        }
    }
    return AllocRole.None
}

// Resolve effective static AllocRole including interprocedural summaries (static auditor ONLY)
fn audit_eff_call_role(inst: *IRInst, out_arg: *i64, out_may: *i64) -> i64 {
    out_may[0] = 0
    let explicit = audit_call_role(inst, out_arg)
    if explicit != AllocRole.None { return explicit }
    if inst.op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt {
        let cfi = inst.imm
        if g_ma_sum_ret_alloc[cfi] != 0 {
            return AllocRole.Alloc
        }
        if g_ma_sum_param_role[cfi] != AllocRole.None {
            out_arg[0] = g_ma_sum_param_arg[cfi]
            out_may[0] = g_ma_sum_param_may[cfi]
            return g_ma_sum_param_role[cfi]
        }
    }
    return AllocRole.None
}

// Interprocedural 2-pass summary inference for unannotated wrappers
fn audit_infer_summaries() {
    ma_ensure_sum_cap(g_func_cnt)
    var fi: i64 = 0
    while fi < g_func_cnt {
        g_ma_sum_ret_alloc[fi] = 0
        g_ma_sum_param_role[fi] = AllocRole.None
        g_ma_sum_param_arg[fi] = 0
        g_ma_sum_param_may[fi] = 0
        fi += 1
    }

    var pass: i64 = 0
    while pass < 2 {
        fi = 0
        while fi < g_func_cnt {
            if g_funcs[fi].defined == 0 || g_funcs[fi].is_runtime_fn != 0 || g_funcs[fi].alloc_role != AllocRole.None {
                fi += 1
                continue
            }
            let start = g_funcs[fi].ir_start
            let cnt   = g_funcs[fi].ir_count
            if cnt <= 0 { fi += 1; continue }
            let vc     = g_funcs[fi].vreg_count
            let sstart = g_funcs[fi].slot_start
            let scnt   = g_funcs[fi].slot_count
            ma_ensure_vreg_cap(vc)
            ma_ensure_slot_cap(scnt)

            // Reuse scratch buffers: vreg_aid = 1 if fresh alloc, vreg_loc = param_idx or -1, vreg_is_lea = 1 if local addr
            var v: i64 = 0
            while v < vc {
                g_ma_vreg_aid[v] = 0
                g_ma_vreg_loc[v] = -1
                g_ma_vreg_is_lea[v] = 0
                g_ma_is_zero[v] = 0
                v += 1
            }
            var s: i64 = 0
            while s < scnt {
                g_ma_cur_said[s] = 0
                let sl = &g_all_slots[sstart + s]
                if sl.is_param != 0 && type_is_ptr(sl.type_id) {
                    g_ma_cur_sloc[s] = sl.param_idx
                } else {
                    g_ma_cur_sloc[s] = -1
                }
                s += 1
            }

            let ret_is_ptr = type_is_ptr(g_funcs[fi].ret_tid)
            var ret_alloc_cnt: i64 = 0
            var ret_other_cnt: i64 = 0
            var saw_branch: i64 = 0
            var freed_param: i64 = -1
            var freed_after_br: i64 = 0
            var consumed_param: i64 = -1
            var acnt: i64 = 0
            var k: i64 = 0
            while k < cnt {
                let inst = &g_ir[start + k]
                let op = inst.op
                if op == IROp.BrZ || op == IROp.BrNZ {
                    saw_branch = 1
                } else if op == IROp.ConstI {
                    if inst.dst >= 0 && inst.imm == 0 { g_ma_is_zero[inst.dst] = 1 }
                } else if op == IROp.LeaLocal {
                    if inst.dst >= 0 { g_ma_vreg_is_lea[inst.dst] = 1 }
                } else if op == IROp.SlotLoad {
                    if inst.dst >= 0 && inst.imm >= 0 && inst.imm < scnt {
                        g_ma_vreg_aid[inst.dst] = g_ma_cur_said[inst.imm]
                        g_ma_vreg_loc[inst.dst] = g_ma_cur_sloc[inst.imm]
                    }
                } else if op == IROp.SlotStore {
                    if inst.imm >= 0 && inst.imm < scnt && inst.a >= 0 {
                        g_ma_cur_said[inst.imm] = g_ma_vreg_aid[inst.a]
                        g_ma_cur_sloc[inst.imm] = g_ma_vreg_loc[inst.a]
                    }
                } else if op == IROp.Mov || op == IROp.Cast {
                    if inst.dst >= 0 && inst.a >= 0 {
                        g_ma_vreg_aid[inst.dst] = g_ma_vreg_aid[inst.a]
                        g_ma_vreg_loc[inst.dst] = g_ma_vreg_loc[inst.a]
                        g_ma_vreg_is_lea[inst.dst] = g_ma_vreg_is_lea[inst.a]
                    }
                } else if op == IROp.Add || op == IROp.Sub {
                    if inst.dst >= 0 && inst.a >= 0 {
                        g_ma_vreg_is_lea[inst.dst] = g_ma_vreg_is_lea[inst.a]
                    }
                } else if op == IROp.Store || op == IROp.StoreIdx {
                    var val_v = inst.b
                    if op == IROp.StoreIdx { val_v = inst.sret }
                    if val_v >= 0 && inst.a >= 0 && g_ma_vreg_is_lea[inst.a] == 0 {
                        let pi = g_ma_vreg_loc[val_v]
                        if pi >= 0 && consumed_param < 0 {
                            consumed_param = pi
                        }
                    }
                } else if op == IROp.Arg {
                    pass_arg_reserve(acnt + 1)
                    g_pass_arg_a[acnt] = inst.a
                    acnt += 1
                } else if op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall {
                    var rarg: i64 = 0
                    var rmay: i64 = 0
                    let role = audit_eff_call_role(inst, &rarg, &rmay)
                    if (role == AllocRole.Free || role == AllocRole.Consume) && rarg >= 0 && rarg < acnt {
                        let av = g_pass_arg_a[rarg]
                        if av >= 0 {
                            let pi = g_ma_vreg_loc[av]
                            if pi >= 0 {
                                if role == AllocRole.Free && freed_param < 0 {
                                    freed_param = pi
                                    if saw_branch != 0 || rmay != 0 { freed_after_br = 1 }
                                } else if role == AllocRole.Consume && consumed_param < 0 {
                                    consumed_param = pi
                                }
                            }
                        }
                    }
                    acnt = 0
                    if (role == AllocRole.Alloc || role == AllocRole.Realloc) && inst.dst >= 0 {
                        g_ma_vreg_aid[inst.dst] = 1
                    }
                } else if op == IROp.Ret {
                    if ret_is_ptr && inst.a >= 0 {
                        if g_ma_vreg_aid[inst.a] != 0 {
                            ret_alloc_cnt += 1
                        } else if g_ma_is_zero[inst.a] == 0 {
                            ret_other_cnt += 1
                        }
                    }
                }
                k += 1
            }

            if ret_is_ptr && ret_alloc_cnt > 0 && ret_other_cnt == 0 {
                g_ma_sum_ret_alloc[fi] = 1
            } else if freed_param >= 0 {
                g_ma_sum_param_role[fi] = AllocRole.Free
                g_ma_sum_param_arg[fi] = freed_param
                g_ma_sum_param_may[fi] = freed_after_br
            } else if consumed_param >= 0 {
                g_ma_sum_param_role[fi] = AllocRole.Consume
                g_ma_sum_param_arg[fi] = consumed_param
                g_ma_sum_param_may[fi] = 0
            }
            fi += 1
        }
        pass += 1
    }
}

fn ma_aid_bit(aid: i64) -> u64 {
    if aid >= 0 && aid < 64 { return (1 as u64) << (aid as u64) }
    return 0 as u64
}

// Compute effective state of a pointer vreg (prefers handle state from slot if known)
fn ma_vreg_eff_st(v: i64, aid_cnt: i64) -> i64 {
    let vst = g_ma_vreg_st[v]
    if vst != MA_NONE { return vst }
    let mask = g_ma_vreg_mask[v]
    if mask != (0 as u64) {
        var st: i64 = MA_NONE
        var a: i64 = 0
        var lim = aid_cnt
        if lim > 64 { lim = 64 }
        while a < lim {
            if (mask & ((1 as u64) << (a as u64))) != (0 as u64) {
                st = st | g_ma_cur_st[a]
            }
            a += 1
        }
        return st
    }
    let aid = g_ma_vreg_aid[v]
    if aid >= 0 && aid < aid_cnt { return g_ma_cur_st[aid] }
    return MA_NONE
}

fn ma_vreg_ref_free_line(v: i64, aid_cnt: i64) -> i64 {
    let aid = g_ma_vreg_aid[v]
    if aid >= 0 && aid < aid_cnt && g_ma_aid_free_line[aid] > 0 {
        return g_ma_aid_free_line[aid]
    }
    let mask = g_ma_vreg_mask[v]
    if mask != (0 as u64) {
        var a: i64 = 0
        var lim = aid_cnt
        if lim > 64 { lim = 64 }
        while a < lim {
            if (mask & ((1 as u64) << (a as u64))) != (0 as u64) && g_ma_aid_free_line[a] > 0 {
                return g_ma_aid_free_line[a]
            }
            a += 1
        }
    }
    return 0
}

// Propagate state from block predecessor into successor block `dst_blk`; returns 1 if changed
fn audit_merge_edge(dst_blk: i64, aid_cnt: i64, ts_cnt: i64,
                    cur_st: *i64, cur_said: *i64, cur_smask: *u64,
                    cur_sst: *i64, cur_sloc: *i64, cur_snull: *i64) -> i64 {
    if dst_blk < 0 { return 0 }
    var changed: i64 = 0
    let first = (g_ma_reached[dst_blk] == 0)
    if first {
        g_ma_reached[dst_blk] = 1
        changed = 1
    }
    let st_base = dst_blk * aid_cnt
    var a: i64 = 0
    while a < aid_cnt {
        let old_s = g_ma_in_st[st_base + a]
        var new_s = cur_st[a]
        if !first { new_s = old_s | cur_st[a] }
        if new_s != old_s {
            g_ma_in_st[st_base + a] = new_s
            changed = 1
        }
        a += 1
    }
    let sl_base = dst_blk * ts_cnt
    var ti: i64 = 0
    while ti < ts_cnt {
        let s = g_ma_tslots[ti]
        let idx = sl_base + ti
        let old_a = g_ma_in_said[idx]
        var new_a = cur_said[s]
        if !first {
            if old_a == new_a { new_a = old_a }
            else if old_a < 0 { new_a = cur_said[s] }
            else { new_a = old_a }
        }
        if new_a != old_a {
            g_ma_in_said[idx] = new_a
            changed = 1
        }
        let old_m = g_ma_in_smask[idx]
        var new_m = cur_smask[s]
        if !first { new_m = old_m | cur_smask[s] }
        if new_m != old_m {
            g_ma_in_smask[idx] = new_m
            changed = 1
        }
        let old_ss = g_ma_in_sst[idx]
        var new_ss = cur_sst[s]
        if !first { new_ss = old_ss | cur_sst[s] }
        if new_ss != old_ss {
            g_ma_in_sst[idx] = new_ss
            changed = 1
        }
        let old_l = g_ma_in_sloc[idx]
        var new_l = cur_sloc[s]
        if !first { new_l = old_l | cur_sloc[s] }
        if new_l != old_l {
            g_ma_in_sloc[idx] = new_l
            changed = 1
        }
        let old_n = g_ma_in_snull[idx]
        var new_n = cur_snull[s]
        if !first { new_n = old_n | cur_snull[s] }
        if new_n != old_n {
            g_ma_in_snull[idx] = new_n
            changed = 1
        }
        ti += 1
    }
    if changed != 0 { g_ma_dirty[dst_blk] = 1 }
    return changed
}

fn ma_check_ptr_deref(fi: i64, ptr_v: i64, aid_cnt: i64, line: i64, uaf_def_msg: *u8, uaf_pot_msg: *u8) {
    if ptr_v < 0 { return }
    let nst = g_ma_vreg_null[ptr_v]
    if nst == MA_NULL_YES {
        audit_diag(fi, MA_CAT_NULL, true, line, "definite null pointer dereference", 0)
    } else if g_mem_warn_unchecked != 0 && nst == MA_NULL_UNCHECKED {
        audit_diag(fi, MA_CAT_UNCHECKED, false, line, "dereferencing allocation without null check", 0)
    }
    if g_ma_vreg_aid[ptr_v] >= 0 || g_ma_vreg_mask[ptr_v] != (0 as u64) {
        let st = ma_vreg_eff_st(ptr_v, aid_cnt)
        if st == MA_FREED {
            audit_diag(fi, MA_CAT_UAF, true, line, uaf_def_msg, ma_vreg_ref_free_line(ptr_v, aid_cnt))
        } else if (st & MA_FREED) != 0 {
            audit_diag(fi, MA_CAT_UAF, false, line, uaf_pot_msg, ma_vreg_ref_free_line(ptr_v, aid_cnt))
        }
    }
}

fn audit_fn(fi: i64) {
    let fsup = g_mem_suppress_mask | g_funcs[fi].mem_suppress
    if (fsup & MA_CAT_ALL) == MA_CAT_ALL { return }

    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    if cnt <= 0 { return }
    let vc     = g_funcs[fi].vreg_count
    let lcnt   = g_funcs[fi].label_count
    let sstart = g_funcs[fi].slot_start
    let scnt   = g_funcs[fi].slot_count
    let ret_is_ptr = type_is_ptr(g_funcs[fi].ret_tid)
    let ret_is_agg = type_is_aggregate(g_funcs[fi].ret_tid)

    ma_ensure_inst_cap(cnt)

    // Quick pre-scan: assign deterministic alloc_ids & skip trivial functions with nothing to audit
    var aid_cnt: i64 = 0
    var has_interesting: bool = false
    var has_zero: bool = false
    var has_deref: bool = false

    var i: i64 = 0
    while i < cnt {
        g_ma_inst_aid[i] = -1
        let inst = &g_ir[start + i]
        let op = inst.op
        if op == IROp.Call || op == IROp.CallExtern {
            var arg_i: i64 = 0
            var may_f: i64 = 0
            let role = audit_eff_call_role(inst, &arg_i, &may_f)
            if role != AllocRole.None {
                has_interesting = true
                if role == AllocRole.Alloc || role == AllocRole.Realloc {
                    ma_ensure_aid_cap(aid_cnt + 1)
                    g_ma_inst_aid[i] = aid_cnt
                    g_ma_aid_alloc_line[aid_cnt] = inst.line
                    g_ma_aid_free_line[aid_cnt] = 0
                    g_ma_aid_realloc_src[aid_cnt] = -1
                    g_ma_aid_realloc_smask[aid_cnt] = 0 as u64
                    g_ma_aid_realloc_prev[aid_cnt] = MA_NONE
                    g_ma_aid_realloc_slot[aid_cnt] = -1
                    aid_cnt += 1
                }
            }
        } else if op == IROp.LeaLocal || op == IROp.BoundsTrap {
            has_interesting = true
        } else if op == IROp.ConstI && inst.imm == 0 {
            has_zero = true
        } else if op == IROp.Load || op == IROp.Store || op == IROp.LoadIdx || op == IROp.StoreIdx ||
                  (op >= IROp.AtomicLoad && op <= IROp.AtomicCas) {
            has_deref = true
        }
        i += 1
    }
    if has_zero && has_deref { has_interesting = true }
    if !has_interesting && !ret_is_ptr && !ret_is_agg {
        return
    }

    ma_ensure_lbl_cap(lcnt)
    ma_ensure_vreg_cap(vc)
    ma_ensure_slot_cap(scnt)

    // Build basic blocks
    var l: i64 = 0
    while l < lcnt { g_ma_lbl_blk[l] = -1; l += 1 }
    var blk_cnt: i64 = 0
    var in_blk: bool = false
    i = 0
    while i < cnt {
        let op = g_ir[start + i].op
        if op == IROp.Label {
            if in_blk {
                g_ma_blk_end[blk_cnt - 1] = i
                in_blk = false
            }
            ma_ensure_blk_cap(blk_cnt + 1)
            g_ma_blk_start[blk_cnt] = i
            g_ma_lbl_blk[g_ir[start + i].dst] = blk_cnt
            blk_cnt += 1
            in_blk = true
            i += 1
            continue
        }
        if !in_blk {
            ma_ensure_blk_cap(blk_cnt + 1)
            g_ma_blk_start[blk_cnt] = i
            blk_cnt += 1
            in_blk = true
        }
        if op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ || op == IROp.Ret {
            g_ma_blk_end[blk_cnt - 1] = i + 1
            in_blk = false
        }
        i += 1
    }
    if in_blk { g_ma_blk_end[blk_cnt - 1] = cnt }
    if blk_cnt == 0 { return }

    // Wire block successors
    var b: i64 = 0
    while b < blk_cnt {
        g_ma_succ0[b] = -1
        g_ma_succ1[b] = -1
        let last_i = g_ma_blk_end[b] - 1
        let last_op = g_ir[start + last_i].op
        if last_op == IROp.Ret {
            // no successors
        } else if last_op == IROp.Jmp {
            g_ma_succ0[b] = g_ma_lbl_blk[g_ir[start + last_i].imm]
        } else if last_op == IROp.BrZ || last_op == IROp.BrNZ {
            g_ma_succ0[b] = g_ma_lbl_blk[g_ir[start + last_i].imm]
            if b + 1 < blk_cnt { g_ma_succ1[b] = b + 1 }
        } else {
            if b + 1 < blk_cnt { g_ma_succ0[b] = b + 1 }
        }
        b += 1
    }

    // Compact tracked-slot list: only pointer & aggregate slots carry memory-audit state across CFG edges
    var ts_cnt: i64 = 0
    var s0: i64 = 0
    while s0 < scnt {
        let sl0 = &g_all_slots[sstart + s0]
        if type_is_ptr(sl0.type_id) || type_is_aggregate(sl0.type_id) {
            g_ma_tslots[ts_cnt] = s0
            ts_cnt += 1
        }
        g_ma_cur_said[s0] = -1
        g_ma_cur_smask[s0] = 0 as u64
        g_ma_cur_sst[s0] = MA_NONE
        g_ma_cur_sloc[s0] = 0
        g_ma_cur_snull[s0] = MA_NULL_NONE
        g_ma_cur_sckn[s0] = 0
        g_ma_cur_scval[s0] = 0
        s0 += 1
    }

    // Initialize block entry states
    if aid_cnt > 0 { ma_ensure_in_st_cap(blk_cnt * aid_cnt) }
    if ts_cnt > 0 { ma_ensure_in_sl_cap(blk_cnt * ts_cnt) }
    b = 0
    while b < blk_cnt {
        g_ma_reached[b] = 0
        g_ma_dirty[b] = 0
        var a: i64 = 0
        while a < aid_cnt { g_ma_in_st[b * aid_cnt + a] = MA_NONE; a += 1 }
        var ti: i64 = 0
        while ti < ts_cnt {
            let idx = b * ts_cnt + ti
            g_ma_in_said[idx] = -1
            g_ma_in_smask[idx] = 0 as u64
            g_ma_in_sst[idx] = MA_NONE
            g_ma_in_sloc[idx] = 0
            g_ma_in_snull[idx] = MA_NULL_NONE
            ti += 1
        }
        b += 1
    }
    g_ma_reached[0] = 1
    g_ma_dirty[0] = 1
    var a0: i64 = 0
    while a0 < aid_cnt { g_ma_in_st[a0] = MA_OTHER; a0 += 1 }
    var ti0: i64 = 0
    while ti0 < ts_cnt {
        let sl0 = &g_all_slots[sstart + g_ma_tslots[ti0]]
        if sl0.is_param != 0 && type_is_ptr(sl0.type_id) {
            g_ma_in_sloc[ti0] = MA_LOC_PARAM_PTR
            g_ma_in_snull[ti0] = MA_NULL_YES | MA_NULL_NO
        }
        ti0 += 1
    }

    // Converged fixed-point CFG dataflow + final diagnostic pass (phase 0 = solve, phase 1 = emit diagnostics)
    var max_solve_it = blk_cnt * 4 + 32
    if max_solve_it > 256 { max_solve_it = 256 }

    var phase: i64 = 0
    while phase < 2 {
        var max_it = max_solve_it
        if phase == 1 { max_it = 1 }
        var iter: i64 = 0
        while iter < max_it {
            var any_changed: i64 = 0
            // Reset per-vreg maps on initial solve sweep and diagnostic sweep
            if iter == 0 {
                var v: i64 = 0
                while v < vc {
                    g_ma_vreg_aid[v] = -1
                    g_ma_vreg_mask[v] = 0 as u64
                    g_ma_vreg_st[v] = MA_NONE
                    g_ma_vreg_loc[v] = 0
                    g_ma_vreg_null[v] = MA_NULL_NONE
                    g_ma_vreg_sslot[v] = -1
                    g_ma_vreg_is_lea[v] = 0
                    g_ma_vreg_ckn[v] = 0
                    g_ma_vreg_cval[v] = 0
                    g_ma_cmp_v[v] = -1
                    g_ma_cmp_eq[v] = 0
                    g_ma_is_zero[v] = 0
                    v += 1
                }
            }

            b = 0
            while b < blk_cnt {
                if g_ma_reached[b] == 0 { b += 1; continue }
                if phase == 0 {
                    if g_ma_dirty[b] == 0 { b += 1; continue }
                    g_ma_dirty[b] = 0
                }
                var a: i64 = 0
                while a < aid_cnt { g_ma_cur_st[a] = g_ma_in_st[b * aid_cnt + a]; a += 1 }
                var ti: i64 = 0
                while ti < ts_cnt {
                    let s = g_ma_tslots[ti]
                    let idx = b * ts_cnt + ti
                    g_ma_cur_said[s]  = g_ma_in_said[idx]
                    g_ma_cur_smask[s] = g_ma_in_smask[idx]
                    g_ma_cur_sst[s]   = g_ma_in_sst[idx]
                    g_ma_cur_sloc[s]  = g_ma_in_sloc[idx]
                    g_ma_cur_snull[s] = g_ma_in_snull[idx]
                    ti += 1
                }

                var acnt: i64 = 0
                var k = g_ma_blk_start[b]
                let kend = g_ma_blk_end[b]
                while k < kend {
                    let inst = &g_ir[start + k]
                    let op = inst.op

                    if op == IROp.ConstI {
                        if inst.dst >= 0 {
                            g_ma_vreg_aid[inst.dst] = -1
                            g_ma_vreg_mask[inst.dst] = 0 as u64
                            g_ma_vreg_st[inst.dst] = MA_NONE
                            g_ma_vreg_loc[inst.dst] = 0
                            g_ma_vreg_sslot[inst.dst] = -1
                            g_ma_vreg_is_lea[inst.dst] = 0
                            g_ma_vreg_ckn[inst.dst] = 1
                            g_ma_vreg_cval[inst.dst] = inst.imm
                            if inst.imm == 0 {
                                g_ma_is_zero[inst.dst] = 1
                                g_ma_vreg_null[inst.dst] = MA_NULL_YES
                            } else {
                                g_ma_vreg_null[inst.dst] = MA_NULL_NO
                            }
                        }
                    } else if op == IROp.LeaLocal {
                        if inst.dst >= 0 {
                            g_ma_vreg_loc[inst.dst] = MA_LOC_STACK
                            g_ma_vreg_aid[inst.dst] = -1
                            g_ma_vreg_mask[inst.dst] = 0 as u64
                            g_ma_vreg_st[inst.dst] = MA_NONE
                            g_ma_vreg_null[inst.dst] = MA_NULL_NO
                            g_ma_vreg_sslot[inst.dst] = inst.imm
                            g_ma_vreg_is_lea[inst.dst] = 1
                        }
                        // Taking &local_ptr (out-param): conservatively untrack to avoid false leak/null
                        if inst.imm >= 0 && inst.imm < scnt {
                            let stid = g_all_slots[sstart + inst.imm].type_id
                            if type_is_ptr(stid) {
                                let oa = g_ma_cur_said[inst.imm]
                                if oa >= 0 && oa < aid_cnt { g_ma_cur_st[oa] = MA_OTHER }
                                let om = g_ma_cur_smask[inst.imm]
                                if om != (0 as u64) {
                                    var ma: i64 = 0
                                    var mlim = aid_cnt
                                    if mlim > 64 { mlim = 64 }
                                    while ma < mlim {
                                        if (om & ((1 as u64) << (ma as u64))) != (0 as u64) {
                                            g_ma_cur_st[ma] = MA_OTHER
                                        }
                                        ma += 1
                                    }
                                }
                                g_ma_cur_said[inst.imm] = -1
                                g_ma_cur_smask[inst.imm] = 0 as u64
                                g_ma_cur_sst[inst.imm] = MA_OTHER
                                g_ma_cur_snull[inst.imm] = MA_NULL_YES | MA_NULL_NO
                            }
                        }
                    } else if op == IROp.LeaGlobal || op == IROp.LeaRodata || op == IROp.LeaFn {
                        if inst.dst >= 0 {
                            g_ma_vreg_loc[inst.dst] = MA_LOC_STATIC
                            g_ma_vreg_aid[inst.dst] = -1
                            g_ma_vreg_mask[inst.dst] = 0 as u64
                            g_ma_vreg_st[inst.dst] = MA_NONE
                            g_ma_vreg_null[inst.dst] = MA_NULL_NO
                            g_ma_vreg_sslot[inst.dst] = -1
                            g_ma_vreg_is_lea[inst.dst] = 0
                        }
                    } else if op == IROp.SlotLoad {
                        if inst.dst >= 0 && inst.imm >= 0 && inst.imm < scnt {
                            g_ma_vreg_aid[inst.dst] = g_ma_cur_said[inst.imm]
                            g_ma_vreg_mask[inst.dst] = g_ma_cur_smask[inst.imm]
                            g_ma_vreg_st[inst.dst] = g_ma_cur_sst[inst.imm]
                            g_ma_vreg_loc[inst.dst] = g_ma_cur_sloc[inst.imm]
                            g_ma_vreg_null[inst.dst] = g_ma_cur_snull[inst.imm]
                            g_ma_vreg_sslot[inst.dst] = inst.imm
                            g_ma_vreg_is_lea[inst.dst] = 0
                            // Only propagate known constant from immutable `let` slots
                            if g_all_slots[sstart + inst.imm].is_const != 0 && g_ma_cur_sckn[inst.imm] != 0 {
                                g_ma_vreg_ckn[inst.dst] = 1
                                g_ma_vreg_cval[inst.dst] = g_ma_cur_scval[inst.imm]
                            }
                        }
                    } else if op == IROp.SlotStore {
                        if inst.imm >= 0 && inst.imm < scnt && inst.a >= 0 {
                            g_ma_cur_said[inst.imm] = g_ma_vreg_aid[inst.a]
                            g_ma_cur_smask[inst.imm] = g_ma_vreg_mask[inst.a]
                            g_ma_cur_sst[inst.imm] = ma_vreg_eff_st(inst.a, aid_cnt)
                            g_ma_cur_sloc[inst.imm] = g_ma_vreg_loc[inst.a]
                            g_ma_cur_snull[inst.imm] = g_ma_vreg_null[inst.a]
                            if g_all_slots[sstart + inst.imm].is_const != 0 && g_ma_vreg_ckn[inst.a] != 0 {
                                g_ma_cur_sckn[inst.imm] = 1
                                g_ma_cur_scval[inst.imm] = g_ma_vreg_cval[inst.a]
                            } else {
                                g_ma_cur_sckn[inst.imm] = 0
                            }
                        }
                    } else if op == IROp.Mov || op == IROp.Cast {
                        if inst.dst >= 0 && inst.a >= 0 {
                            g_ma_vreg_aid[inst.dst] = g_ma_vreg_aid[inst.a]
                            g_ma_vreg_mask[inst.dst] = g_ma_vreg_mask[inst.a]
                            g_ma_vreg_st[inst.dst] = g_ma_vreg_st[inst.a]
                            g_ma_vreg_loc[inst.dst] = g_ma_vreg_loc[inst.a]
                            g_ma_vreg_null[inst.dst] = g_ma_vreg_null[inst.a]
                            g_ma_vreg_sslot[inst.dst] = g_ma_vreg_sslot[inst.a]
                            g_ma_vreg_is_lea[inst.dst] = g_ma_vreg_is_lea[inst.a]
                            g_ma_vreg_ckn[inst.dst] = g_ma_vreg_ckn[inst.a]
                            g_ma_vreg_cval[inst.dst] = g_ma_vreg_cval[inst.a]
                            g_ma_is_zero[inst.dst] = g_ma_is_zero[inst.a]
                        }
                    } else if op == IROp.Add || op == IROp.Sub {
                        if inst.dst >= 0 && inst.a >= 0 {
                            var src_p = inst.a
                            if op == IROp.Add && inst.b >= 0 &&
                               g_ma_vreg_aid[inst.a] < 0 && g_ma_vreg_mask[inst.a] == (0 as u64) && g_ma_vreg_loc[inst.a] == 0 &&
                               (g_ma_vreg_aid[inst.b] >= 0 || g_ma_vreg_mask[inst.b] != (0 as u64) || g_ma_vreg_loc[inst.b] != 0) {
                                src_p = inst.b
                            }
                            g_ma_vreg_aid[inst.dst] = g_ma_vreg_aid[src_p]
                            g_ma_vreg_mask[inst.dst] = g_ma_vreg_mask[src_p]
                            g_ma_vreg_st[inst.dst] = g_ma_vreg_st[src_p]
                            g_ma_vreg_loc[inst.dst] = g_ma_vreg_loc[src_p]
                            g_ma_vreg_sslot[inst.dst] = g_ma_vreg_sslot[src_p]
                            g_ma_vreg_is_lea[inst.dst] = g_ma_vreg_is_lea[src_p]
                            g_ma_vreg_null[inst.dst] = g_ma_vreg_null[src_p]
                            if inst.b >= 0 && g_ma_vreg_ckn[inst.a] != 0 && g_ma_vreg_ckn[inst.b] != 0 {
                                g_ma_vreg_ckn[inst.dst] = 1
                                if op == IROp.Add { g_ma_vreg_cval[inst.dst] = g_ma_vreg_cval[inst.a] + g_ma_vreg_cval[inst.b] }
                                else              { g_ma_vreg_cval[inst.dst] = g_ma_vreg_cval[inst.a] - g_ma_vreg_cval[inst.b] }
                            }
                        }
                    } else if op == IROp.Mul {
                        if inst.dst >= 0 && inst.a >= 0 && inst.b >= 0 && g_ma_vreg_ckn[inst.a] != 0 && g_ma_vreg_ckn[inst.b] != 0 {
                            g_ma_vreg_ckn[inst.dst] = 1
                            g_ma_vreg_cval[inst.dst] = g_ma_vreg_cval[inst.a] * g_ma_vreg_cval[inst.b]
                            if g_ma_vreg_cval[inst.dst] == 0 { g_ma_is_zero[inst.dst] = 1 }
                        }
                    } else if op == IROp.Neg {
                        if inst.dst >= 0 && inst.a >= 0 && g_ma_vreg_ckn[inst.a] != 0 {
                            g_ma_vreg_ckn[inst.dst] = 1
                            g_ma_vreg_cval[inst.dst] = -g_ma_vreg_cval[inst.a]
                        }
                    } else if op == IROp.Select {
                        if inst.dst >= 0 && inst.b >= 0 && inst.aux >= 0 {
                            g_ma_vreg_mask[inst.dst] = g_ma_vreg_mask[inst.b] | g_ma_vreg_mask[inst.aux]
                            g_ma_vreg_aid[inst.dst] = g_ma_vreg_aid[inst.b]
                            if g_ma_vreg_aid[inst.dst] < 0 { g_ma_vreg_aid[inst.dst] = g_ma_vreg_aid[inst.aux] }
                            g_ma_vreg_st[inst.dst] = ma_vreg_eff_st(inst.b, aid_cnt) | ma_vreg_eff_st(inst.aux, aid_cnt)
                            g_ma_vreg_loc[inst.dst] = g_ma_vreg_loc[inst.b] | g_ma_vreg_loc[inst.aux]
                            g_ma_vreg_null[inst.dst] = g_ma_vreg_null[inst.b] | g_ma_vreg_null[inst.aux]
                        }
                    } else if op == IROp.LNot {
                        if inst.dst >= 0 && inst.a >= 0 && g_ma_cmp_v[inst.a] >= 0 {
                            g_ma_cmp_v[inst.dst] = g_ma_cmp_v[inst.a]
                            g_ma_cmp_eq[inst.dst] = 1 - g_ma_cmp_eq[inst.a]
                        }
                    } else if op == IROp.Eq || op == IROp.Ne {
                        if inst.dst >= 0 && inst.a >= 0 && inst.b >= 0 {
                            if g_ma_is_zero[inst.b] != 0 {
                                g_ma_cmp_v[inst.dst] = inst.a
                                g_ma_cmp_eq[inst.dst] = (op == IROp.Eq) as i64
                            } else if g_ma_is_zero[inst.a] != 0 {
                                g_ma_cmp_v[inst.dst] = inst.b
                                g_ma_cmp_eq[inst.dst] = (op == IROp.Eq) as i64
                            }
                        }
                    } else if op == IROp.BoundsTrap {
                        if phase == 1 && inst.a >= 0 && inst.b >= 0 {
                            if g_ma_vreg_ckn[inst.a] != 0 && g_ma_vreg_ckn[inst.b] != 0 {
                                let iv = g_ma_vreg_cval[inst.a]
                                let lv = g_ma_vreg_cval[inst.b]
                                if lv >= 0 && (iv < 0 || iv >= lv) {
                                    audit_diag(fi, MA_CAT_OOB, true, inst.line, "compile-time index out of bounds", 0)
                                }
                            }
                        }
                    } else if op == IROp.Load || op == IROp.LoadIdx {
                        if phase == 1 && inst.a >= 0 {
                            ma_check_ptr_deref(fi, inst.a, aid_cnt, inst.line,
                                "definite use-after-free on pointer read",
                                "potential use-after-free on pointer read")
                        }
                    } else if op == IROp.Store || op == IROp.StoreIdx {
                        if phase == 1 && inst.a >= 0 {
                            ma_check_ptr_deref(fi, inst.a, aid_cnt, inst.line,
                                "definite use-after-free on pointer write",
                                "potential use-after-free on pointer write")
                        }
                        var val_v = inst.b
                        if op == IROp.StoreIdx { val_v = inst.sret }
                        if val_v >= 0 {
                            // Check if storing an already-freed pointer value
                            if phase == 1 && (g_ma_vreg_aid[val_v] >= 0 || g_ma_vreg_mask[val_v] != (0 as u64)) {
                                let vst = ma_vreg_eff_st(val_v, aid_cnt)
                                if vst == MA_FREED {
                                    audit_diag(fi, MA_CAT_UAF, true, inst.line, "storing already-freed pointer into memory", ma_vreg_ref_free_line(val_v, aid_cnt))
                                } else if (vst & MA_FREED) != 0 {
                                    audit_diag(fi, MA_CAT_UAF, false, inst.line, "potentially storing freed pointer into memory", ma_vreg_ref_free_line(val_v, aid_cnt))
                                }
                            }
                            // Track stack-address storage into local aggregates/slices, globals, or caller params
                            if (g_ma_vreg_loc[val_v] & (MA_LOC_STACK | MA_LOC_CONTAINS_STACK)) != 0 && inst.a >= 0 {
                                if g_ma_vreg_is_lea[inst.a] != 0 && g_ma_vreg_sslot[inst.a] >= 0 && g_ma_vreg_sslot[inst.a] < scnt {
                                    let dsl = g_ma_vreg_sslot[inst.a]
                                    g_ma_cur_sloc[dsl] = g_ma_cur_sloc[dsl] | MA_LOC_CONTAINS_STACK
                                } else if phase == 1 {
                                    if (g_ma_vreg_loc[inst.a] & MA_LOC_STATIC) != 0 {
                                        audit_diag(fi, MA_CAT_ESCAPE, true, inst.line, "storing address of local stack variable into global (dangling pointer)", 0)
                                    } else if (g_ma_vreg_loc[inst.a] & MA_LOC_PARAM_PTR) != 0 {
                                        audit_diag(fi, MA_CAT_ESCAPE, false, inst.line, "storing address of local stack variable into caller pointer parameter", 0)
                                    }
                                }
                            }
                            // Storing a tracked pointer into memory (struct field / array / global / out-param) transfers ownership
                            let vaid = g_ma_vreg_aid[val_v]
                            if vaid >= 0 && vaid < aid_cnt {
                                g_ma_cur_st[vaid] = MA_OTHER
                            }
                            let vm = g_ma_vreg_mask[val_v]
                            if vm != (0 as u64) {
                                var ma: i64 = 0
                                var mlim = aid_cnt
                                if mlim > 64 { mlim = 64 }
                                while ma < mlim {
                                    if (vm & ((1 as u64) << (ma as u64))) != (0 as u64) {
                                        g_ma_cur_st[ma] = MA_OTHER
                                    }
                                    ma += 1
                                }
                            }
                        }
                    } else if op >= IROp.AtomicLoad && op <= IROp.AtomicFetchXor {
                        if phase == 1 && inst.a >= 0 {
                            ma_check_ptr_deref(fi, inst.a, aid_cnt, inst.line,
                                "definite use-after-free in atomic memory operation",
                                "potential use-after-free in atomic memory operation")
                        }
                    } else if op == IROp.Memcpy || op == IROp.Memzero {
                        if phase == 1 && inst.a >= 0 {
                            ma_check_ptr_deref(fi, inst.a, aid_cnt, inst.line,
                                "definite use-after-free in memory copy/zero",
                                "potential use-after-free in memory copy/zero")
                        }
                        if op == IROp.Memcpy && inst.b >= 0 {
                            if phase == 1 {
                                ma_check_ptr_deref(fi, inst.b, aid_cnt, inst.line,
                                    "definite use-after-free in memory copy source",
                                    "potential use-after-free in memory copy source")
                            }
                            // Propagate LOC_CONTAINS_STACK across aggregate Memcpy (e.g. slice assignment / struct return)
                            var src_has_stk = (g_ma_vreg_loc[inst.b] & MA_LOC_CONTAINS_STACK) != 0
                            if g_ma_vreg_is_lea[inst.b] != 0 && g_ma_vreg_sslot[inst.b] >= 0 && g_ma_vreg_sslot[inst.b] < scnt {
                                if (g_ma_cur_sloc[g_ma_vreg_sslot[inst.b]] & MA_LOC_CONTAINS_STACK) != 0 {
                                    src_has_stk = true
                                }
                            }
                            if src_has_stk && inst.a >= 0 {
                                if g_ma_vreg_is_lea[inst.a] != 0 && g_ma_vreg_sslot[inst.a] >= 0 && g_ma_vreg_sslot[inst.a] < scnt {
                                    let dsl = g_ma_vreg_sslot[inst.a]
                                    g_ma_cur_sloc[dsl] = g_ma_cur_sloc[dsl] | MA_LOC_CONTAINS_STACK
                                } else if phase == 1 {
                                    if (g_ma_vreg_loc[inst.a] & MA_LOC_STATIC) != 0 {
                                        audit_diag(fi, MA_CAT_ESCAPE, true, inst.line, "copying slice/struct containing local stack address into global", 0)
                                    } else if (g_ma_vreg_loc[inst.a] & MA_LOC_PARAM_PTR) != 0 {
                                        audit_diag(fi, MA_CAT_ESCAPE, false, inst.line, "copying slice/struct containing local stack address into caller pointer", 0)
                                    }
                                }
                            }
                        }
                    } else if op == IROp.Arg {
                        pass_arg_reserve(acnt + 1)
                        g_pass_arg_a[acnt] = inst.a
                        acnt += 1
                    } else if op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall {
                        var role_arg: i64 = 0
                        var role_may: i64 = 0
                        let role = audit_eff_call_role(inst, &role_arg, &role_may)
                        var realloc_old_aid: i64 = -1
                        var realloc_old_mask: u64 = 0 as u64
                        var realloc_old_st: i64 = MA_NONE
                        var realloc_old_slot: i64 = -1

                        // Check for obvious negative constant allocation size
                        if phase == 1 {
                            if role == AllocRole.Alloc && acnt >= 1 {
                                let sz_v = g_pass_arg_a[0]
                                if sz_v >= 0 && g_ma_vreg_ckn[sz_v] != 0 && g_ma_vreg_cval[sz_v] < 0 {
                                    audit_diag(fi, MA_CAT_OOB, true, inst.line, "negative constant allocation size", 0)
                                }
                            } else if role == AllocRole.Realloc && acnt >= 2 {
                                let sz_v = g_pass_arg_a[1]
                                if sz_v >= 0 && g_ma_vreg_ckn[sz_v] != 0 && g_ma_vreg_cval[sz_v] < 0 {
                                    audit_diag(fi, MA_CAT_OOB, true, inst.line, "negative constant reallocation size", 0)
                                }
                            }
                        }

                        // Check all passed args for non-heap free, double-free, or UAF
                        var ai: i64 = 0
                        while ai < acnt {
                            let av = g_pass_arg_a[ai]
                            if av >= 0 {
                                if (role == AllocRole.Free || role == AllocRole.Realloc) && ai == role_arg {
                                    // Catch freeing stack/global/rodata/fn address at compile time
                                    if phase == 1 && (g_ma_vreg_loc[av] & (MA_LOC_STACK | MA_LOC_STATIC)) != 0 {
                                        audit_diag(fi, MA_CAT_DFREE, true, inst.line, "freeing non-heap (stack or static) pointer", 0)
                                    }
                                    let aid = g_ma_vreg_aid[av]
                                    let amask = g_ma_vreg_mask[av]
                                    if aid >= 0 || amask != (0 as u64) {
                                        let st = ma_vreg_eff_st(av, aid_cnt)
                                        if phase == 1 {
                                            if st == MA_FREED {
                                                audit_diag(fi, MA_CAT_DFREE, true, inst.line, "definite double-free of allocation", ma_vreg_ref_free_line(av, aid_cnt))
                                            } else if (st & MA_FREED) != 0 {
                                                audit_diag(fi, MA_CAT_DFREE, false, inst.line, "potential double-free on some control-flow path", ma_vreg_ref_free_line(av, aid_cnt))
                                            }
                                        }
                                        if role == AllocRole.Realloc {
                                            realloc_old_aid = aid
                                            realloc_old_mask = amask
                                            realloc_old_st = st
                                            if g_ma_vreg_is_lea[av] == 0 { realloc_old_slot = g_ma_vreg_sslot[av] }
                                        }
                                        // Update aid states + any local slot currently aliasing them
                                        if amask != (0 as u64) {
                                            var ma: i64 = 0
                                            var mlim = aid_cnt
                                            if mlim > 64 { mlim = 64 }
                                            while ma < mlim {
                                                let bit = (1 as u64) << (ma as u64)
                                                if (amask & bit) != (0 as u64) {
                                                    if role_may == 0 { g_ma_cur_st[ma] = MA_FREED }
                                                    else             { g_ma_cur_st[ma] = g_ma_cur_st[ma] | MA_FREED }
                                                    if g_ma_aid_free_line[ma] == 0 { g_ma_aid_free_line[ma] = inst.line }
                                                }
                                                ma += 1
                                            }
                                            var ss: i64 = 0
                                            while ss < scnt {
                                                let sm = g_ma_cur_smask[ss]
                                                if (sm & amask) != (0 as u64) {
                                                    if role_may == 0 && (sm & (~amask)) == (0 as u64) {
                                                        g_ma_cur_sst[ss] = MA_FREED
                                                    } else {
                                                        g_ma_cur_sst[ss] = g_ma_cur_sst[ss] | MA_FREED
                                                    }
                                                }
                                                ss += 1
                                            }
                                        } else if aid >= 0 && aid < aid_cnt {
                                            if role_may == 0 { g_ma_cur_st[aid] = MA_FREED }
                                            else             { g_ma_cur_st[aid] = g_ma_cur_st[aid] | MA_FREED }
                                            if g_ma_aid_free_line[aid] == 0 { g_ma_aid_free_line[aid] = inst.line }
                                            var ss: i64 = 0
                                            while ss < scnt {
                                                if g_ma_cur_said[ss] == aid {
                                                    if role_may == 0 { g_ma_cur_sst[ss] = MA_FREED }
                                                    else             { g_ma_cur_sst[ss] = g_ma_cur_sst[ss] | MA_FREED }
                                                }
                                                ss += 1
                                            }
                                        }
                                    }
                                } else if role == AllocRole.Consume && ai == role_arg {
                                    let aid = g_ma_vreg_aid[av]
                                    let amask = g_ma_vreg_mask[av]
                                    if aid >= 0 || amask != (0 as u64) {
                                        let st = ma_vreg_eff_st(av, aid_cnt)
                                        if phase == 1 {
                                            if st == MA_FREED {
                                                audit_diag(fi, MA_CAT_UAF, true, inst.line, "definite use-after-free passing freed pointer to @consume", ma_vreg_ref_free_line(av, aid_cnt))
                                            } else if (st & MA_FREED) != 0 {
                                                audit_diag(fi, MA_CAT_UAF, false, inst.line, "potential use-after-free passing pointer to @consume", ma_vreg_ref_free_line(av, aid_cnt))
                                            }
                                        }
                                        if amask != (0 as u64) {
                                            var ma: i64 = 0
                                            var mlim = aid_cnt
                                            if mlim > 64 { mlim = 64 }
                                            while ma < mlim {
                                                if (amask & ((1 as u64) << (ma as u64))) != (0 as u64) {
                                                    if role_may == 0 { g_ma_cur_st[ma] = MA_OTHER }
                                                    else             { g_ma_cur_st[ma] = g_ma_cur_st[ma] | MA_OTHER }
                                                }
                                                ma += 1
                                            }
                                            var ss: i64 = 0
                                            while ss < scnt {
                                                if (g_ma_cur_smask[ss] & amask) != (0 as u64) {
                                                    g_ma_cur_sst[ss] = MA_OTHER
                                                }
                                                ss += 1
                                            }
                                        } else if aid >= 0 && aid < aid_cnt {
                                            if role_may == 0 { g_ma_cur_st[aid] = MA_OTHER }
                                            else             { g_ma_cur_st[aid] = g_ma_cur_st[aid] | MA_OTHER }
                                        }
                                    }
                                } else {
                                    // Unannotated non-consuming read/use
                                    if phase == 1 && (g_ma_vreg_aid[av] >= 0 || g_ma_vreg_mask[av] != (0 as u64)) {
                                        let st = ma_vreg_eff_st(av, aid_cnt)
                                        if st == MA_FREED {
                                            audit_diag(fi, MA_CAT_UAF, true, inst.line, "definite use-after-free passing freed pointer to function", ma_vreg_ref_free_line(av, aid_cnt))
                                        } else if (st & MA_FREED) != 0 {
                                            audit_diag(fi, MA_CAT_UAF, false, inst.line, "potential use-after-free passing pointer to function", ma_vreg_ref_free_line(av, aid_cnt))
                                        }
                                    }
                                }
                            }
                            ai += 1
                        }
                        acnt = 0
                        // If @alloc or @realloc, bind returned vreg to this site's aid as MA_ALIVE
                        let new_aid = g_ma_inst_aid[k]
                        if new_aid >= 0 && inst.dst >= 0 {
                            // Catch loop overwrite leak when same @alloc site is still live from a previous iteration
                            if phase == 1 && role == AllocRole.Alloc {
                                let prev_st = g_ma_cur_st[new_aid]
                                if prev_st == MA_ALIVE {
                                    audit_diag(fi, MA_CAT_LEAK, true, inst.line, "definite memory leak overwriting live allocation in loop", g_ma_aid_alloc_line[new_aid])
                                } else if (prev_st & MA_ALIVE) != 0 {
                                    audit_diag(fi, MA_CAT_LEAK, false, inst.line, "potential memory leak overwriting allocation on some loop path", g_ma_aid_alloc_line[new_aid])
                                }
                            }
                            g_ma_cur_st[new_aid] = MA_ALIVE
                            g_ma_vreg_aid[inst.dst] = new_aid
                            g_ma_vreg_mask[inst.dst] = ma_aid_bit(new_aid)
                            g_ma_vreg_st[inst.dst] = MA_ALIVE
                            g_ma_vreg_loc[inst.dst] = 0
                            g_ma_vreg_null[inst.dst] = MA_NULL_UNCHECKED
                            if role == AllocRole.Realloc && (realloc_old_aid >= 0 || realloc_old_mask != (0 as u64)) {
                                g_ma_aid_realloc_src[new_aid] = realloc_old_aid
                                g_ma_aid_realloc_smask[new_aid] = realloc_old_mask
                                g_ma_aid_realloc_prev[new_aid] = realloc_old_st
                                g_ma_aid_realloc_slot[new_aid] = realloc_old_slot
                            }
                        }
                    } else if op == IROp.Ret {
                        // 1. Check stack-address escape (`return &local` or `return slice/struct containing &local`)
                        if phase == 1 && inst.a >= 0 {
                            if ret_is_ptr && (g_ma_vreg_loc[inst.a] & MA_LOC_STACK) != 0 {
                                audit_diag(fi, MA_CAT_ESCAPE, true, inst.line, "returning address of local stack variable (dangling pointer)", 0)
                            } else if ret_is_agg {
                                var agg_has_stk = (g_ma_vreg_loc[inst.a] & MA_LOC_CONTAINS_STACK) != 0
                                if g_ma_vreg_is_lea[inst.a] != 0 && g_ma_vreg_sslot[inst.a] >= 0 && g_ma_vreg_sslot[inst.a] < scnt {
                                    if (g_ma_cur_sloc[g_ma_vreg_sslot[inst.a]] & MA_LOC_CONTAINS_STACK) != 0 {
                                        agg_has_stk = true
                                    }
                                }
                                if agg_has_stk {
                                    audit_diag(fi, MA_CAT_ESCAPE, true, inst.line, "returning slice/struct containing address of local stack variable (dangling pointer)", 0)
                                }
                            }
                        }
                        // 2. Returning a tracked allocation transfers ownership to caller
                        if inst.a >= 0 {
                            let raid = g_ma_vreg_aid[inst.a]
                            let rmask = g_ma_vreg_mask[inst.a]
                            if raid >= 0 || rmask != (0 as u64) {
                                let rst = ma_vreg_eff_st(inst.a, aid_cnt)
                                if phase == 1 {
                                    if rst == MA_FREED {
                                        audit_diag(fi, MA_CAT_UAF, true, inst.line, "returning already-freed pointer", ma_vreg_ref_free_line(inst.a, aid_cnt))
                                    } else if (rst & MA_FREED) != 0 {
                                        audit_diag(fi, MA_CAT_UAF, false, inst.line, "potentially returning freed pointer", ma_vreg_ref_free_line(inst.a, aid_cnt))
                                    }
                                }
                                if rmask != (0 as u64) {
                                    var ma: i64 = 0
                                    var mlim = aid_cnt
                                    if mlim > 64 { mlim = 64 }
                                    while ma < mlim {
                                        if (rmask & ((1 as u64) << (ma as u64))) != (0 as u64) {
                                            g_ma_cur_st[ma] = MA_OTHER
                                        }
                                        ma += 1
                                    }
                                } else if raid >= 0 && raid < aid_cnt {
                                    g_ma_cur_st[raid] = MA_OTHER
                                }
                            }
                        }
                        // 3. Check for definite or potential memory leaks across all tracked allocations
                        if phase == 1 {
                            var la: i64 = 0
                            while la < aid_cnt {
                                let lst = g_ma_cur_st[la]
                                if lst == MA_ALIVE {
                                    audit_diag(fi, MA_CAT_LEAK, true, inst.line, "definite memory leak before return", g_ma_aid_alloc_line[la])
                                } else if (lst & MA_ALIVE) != 0 {
                                    audit_diag(fi, MA_CAT_LEAK, false, inst.line, "potential memory leak on some control-flow path", g_ma_aid_alloc_line[la])
                                }
                                la += 1
                            }
                        }
                    }
                    k += 1
                }

                // Propagate block exit state into successor blocks (with null-check & realloc-failure path refinement)
                if phase == 0 {
                    let last_inst = &g_ir[start + kend - 1]
                    if (last_inst.op == IROp.BrZ || last_inst.op == IROp.BrNZ) && last_inst.a >= 0 {
                        var cmp_ptr_v: i64 = -1
                        var null_on_taken: bool = false
                        let cv = g_ma_cmp_v[last_inst.a]
                        if cv >= 0 {
                            cmp_ptr_v = cv
                            let is_eq = (g_ma_cmp_eq[last_inst.a] != 0)
                            if last_inst.op == IROp.BrNZ { null_on_taken = is_eq }
                            else                         { null_on_taken = !is_eq }
                        } else if g_ma_vreg_aid[last_inst.a] >= 0 || g_ma_vreg_mask[last_inst.a] != (0 as u64) || g_ma_vreg_null[last_inst.a] != MA_NULL_NONE {
                            cmp_ptr_v = last_inst.a
                            null_on_taken = (last_inst.op == IROp.BrZ)
                        }

                        if cmp_ptr_v >= 0 {
                            let null_aid = g_ma_vreg_aid[cmp_ptr_v]
                            let null_mask = g_ma_vreg_mask[cmp_ptr_v]
                            var cmp_slot: i64 = -1
                            if g_ma_vreg_is_lea[cmp_ptr_v] == 0 { cmp_slot = g_ma_vreg_sslot[cmp_ptr_v] }

                            var a2: i64 = 0
                            while a2 < aid_cnt { g_ma_alt_st[a2] = g_ma_cur_st[a2]; a2 += 1 }
                            var ti2: i64 = 0
                            while ti2 < ts_cnt {
                                let s2 = g_ma_tslots[ti2]
                                g_ma_alt_sst[s2] = g_ma_cur_sst[s2]
                                g_ma_alt_snull[s2] = g_ma_cur_snull[s2]
                                g_ma_alt_snull2[s2] = g_ma_cur_snull[s2]
                                ti2 += 1
                            }

                            // Refine nullability on the compared slot (null branch -> MA_NULL_YES, non-null branch -> MA_NULL_NO)
                            if cmp_slot >= 0 && cmp_slot < scnt {
                                g_ma_alt_snull[cmp_slot] = MA_NULL_YES
                                g_ma_alt_snull2[cmp_slot] = MA_NULL_NO
                            }

                            // On null branch, alloc(s) are null (MA_OTHER), and if @realloc returned null, restore original allocation
                            if null_mask != (0 as u64) {
                                var ma: i64 = 0
                                var mlim = aid_cnt
                                if mlim > 64 { mlim = 64 }
                                while ma < mlim {
                                    if (null_mask & ((1 as u64) << (ma as u64))) != (0 as u64) {
                                        g_ma_alt_st[ma] = MA_OTHER
                                    }
                                    ma += 1
                                }
                                if cmp_slot >= 0 && cmp_slot < scnt { g_ma_alt_sst[cmp_slot] = MA_OTHER }
                            }
                            if null_aid >= 0 && null_aid < aid_cnt {
                                g_ma_alt_st[null_aid] = MA_OTHER
                                if cmp_slot >= 0 && cmp_slot < scnt { g_ma_alt_sst[cmp_slot] = MA_OTHER }
                                let rsrc = g_ma_aid_realloc_src[null_aid]
                                let rsm = g_ma_aid_realloc_smask[null_aid]
                                let rprev = g_ma_aid_realloc_prev[null_aid]
                                let rslot = g_ma_aid_realloc_slot[null_aid]
                                if rprev != MA_NONE {
                                    if rsm != (0 as u64) {
                                        var ma: i64 = 0
                                        var mlim = aid_cnt
                                        if mlim > 64 { mlim = 64 }
                                        while ma < mlim {
                                            if ma != null_aid && (rsm & ((1 as u64) << (ma as u64))) != (0 as u64) && (g_ma_cur_st[ma] & MA_FREED) != 0 {
                                                g_ma_alt_st[ma] = rprev
                                            }
                                            ma += 1
                                        }
                                    } else if rsrc >= 0 && rsrc < aid_cnt && rsrc != null_aid && (g_ma_cur_st[rsrc] & MA_FREED) != 0 {
                                        g_ma_alt_st[rsrc] = rprev
                                    }
                                    if rslot >= 0 && rslot < scnt {
                                        g_ma_alt_sst[rslot] = rprev
                                    }
                                }
                            }

                            if null_on_taken {
                                any_changed += audit_merge_edge(g_ma_succ0[b], aid_cnt, ts_cnt, g_ma_alt_st, g_ma_cur_said, g_ma_cur_smask, g_ma_alt_sst, g_ma_cur_sloc, g_ma_alt_snull)
                                any_changed += audit_merge_edge(g_ma_succ1[b], aid_cnt, ts_cnt, g_ma_cur_st, g_ma_cur_said, g_ma_cur_smask, g_ma_cur_sst, g_ma_cur_sloc, g_ma_alt_snull2)
                            } else {
                                any_changed += audit_merge_edge(g_ma_succ0[b], aid_cnt, ts_cnt, g_ma_cur_st, g_ma_cur_said, g_ma_cur_smask, g_ma_cur_sst, g_ma_cur_sloc, g_ma_alt_snull2)
                                any_changed += audit_merge_edge(g_ma_succ1[b], aid_cnt, ts_cnt, g_ma_alt_st, g_ma_cur_said, g_ma_cur_smask, g_ma_alt_sst, g_ma_cur_sloc, g_ma_alt_snull)
                            }
                        } else {
                            any_changed += audit_merge_edge(g_ma_succ0[b], aid_cnt, ts_cnt, g_ma_cur_st, g_ma_cur_said, g_ma_cur_smask, g_ma_cur_sst, g_ma_cur_sloc, g_ma_cur_snull)
                            any_changed += audit_merge_edge(g_ma_succ1[b], aid_cnt, ts_cnt, g_ma_cur_st, g_ma_cur_said, g_ma_cur_smask, g_ma_cur_sst, g_ma_cur_sloc, g_ma_cur_snull)
                        }
                    } else {
                        any_changed += audit_merge_edge(g_ma_succ0[b], aid_cnt, ts_cnt, g_ma_cur_st, g_ma_cur_said, g_ma_cur_smask, g_ma_cur_sst, g_ma_cur_sloc, g_ma_cur_snull)
                        any_changed += audit_merge_edge(g_ma_succ1[b], aid_cnt, ts_cnt, g_ma_cur_st, g_ma_cur_said, g_ma_cur_smask, g_ma_cur_sst, g_ma_cur_sloc, g_ma_cur_snull)
                    }
                }
                b += 1
            }
            if any_changed == 0 { break }
            iter += 1
        }
        phase += 1
    }
}

fn audit_program() {
    if g_mem_audit == 0 {
        return
    }
    g_audit_errors = 0
    g_audit_warnings = 0
    audit_infer_summaries()
    var fi: i64 = 0
    while fi < g_func_cnt {
        if g_funcs[fi].defined != 0 && g_funcs[fi].is_runtime_fn == 0 {
            audit_fn(fi)
        }
        fi += 1
    }
    if g_audit_errors > 0 {
        eprint_cstr("ficshc: static memory audit failed with ")
        eprint_i64(g_audit_errors)
        eprint_cstr(" error(s) (pass --no-mem-audit or @allow(...) to bypass)\n")
        sys_exit(1)
    }
}
