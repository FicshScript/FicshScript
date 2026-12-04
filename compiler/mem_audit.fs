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
const MA_LOC_PTR_INT        = 16
const MA_LOC_PTR_INT_BAD    = 32

// Nullability abstract lattice bitflags
const MA_NULL_NONE      = 0
const MA_NULL_YES       = 1
const MA_NULL_NO        = 2
const MA_NULL_UNCHECKED = 4

// Pointer offset lattice (for interior-pointer free detection & constant bounds proofs)
const MA_OFF_ZERO    = 0   // exact allocation base (offset == 0)
const MA_OFF_NONZERO = 1   // definitely displaced (off_val holds exact signed byte offset if known)
const MA_OFF_MAYBE   = 2   // unknown or branch-ambiguous offset

// Arithmetic overflow lattice (for allocation-size overflow detection)
const MA_OVF_NONE = 0
const MA_OVF_DEF  = 1
const MA_OVF_MAY  = 2

const MA_MAX_ALLOC_BYTES = 281474976710656 // 1 << 48 (256 TB)

// 256-bit AidSet (4 x u64, bit 255 = overflow summary bit) & Heap-Field Graph constants
const MA_MASK_WORDS = 4
const MA_HF_STRIDE  = 64
const MA_HF_LOCAL   = 1
const MA_HF_HEAP    = 2
const MA_HF_PARAM   = 3
const MA_HF_GLOBAL  = 4

// Interprocedural multi-effect & container-field summary constants
const MA_PEFF_MUST_FREE = 1
const MA_PEFF_MAY_FREE  = 2
const MA_PEFF_CONSUME   = 4
const MA_PEFF_REALLOC   = 8
const MA_MAX_PEFF_ARGS  = 8

const MA_FEFF_ALLOC     = 1
const MA_FEFF_FREE      = 2
const MA_FEFF_USE       = 3
const MA_MAX_FEFF       = 4

// Linear resource & lock typestate constants
const MA_MAX_RES    = 32
const MA_RES_NONE   = 0
const MA_RES_OPEN   = 1
const MA_RES_CLOSED = 2
const MA_RES_FAILED = 4
const MA_RES_OTHER  = 8

const MA_MAX_LOCKS  = 16
const MA_LK_UNHELD  = 1
const MA_LK_WR      = 2
const MA_LK_RD      = 4

// Symbolic interval bounds (half INT64_MAX so addition/subtraction never wraps)
const MA_INF_LO = -4611686018427387904
const MA_INF_HI =  4611686018427387904
const MA_FIN_HI =  2305843009213693952
const MA_FIN_LO = -2305843009213693952

var g_audit_errors: i64 = 0
var g_audit_warnings: i64 = 0
var g_ma_prog_mt: i64 = 0           // 1 if module spawns threads or emits --shared (0 => 0.0ms concurrency bypass)

// Growable interprocedural summary buffers (indexed by func idx)
var g_ma_sum_ret_alloc: *i64 = 0    // 1 = inferred must-return alloc
var g_ma_sum_ret_dom: *u64 = 0      // inferred return allocator domain hash
var g_ma_sum_ret_zero: *i64 = 0     // 1 = inferred return allocation is zeroed/initialized
var g_ma_sum_param_role: *i64 = 0   // AllocRole.Free / Consume / None (first param compat)
var g_ma_sum_param_arg: *i64 = 0    // 0-based param idx
var g_ma_sum_param_may: *i64 = 0    // 0 = must, 1 = may
var g_ma_sum_peff: *i64 = 0         // [sum_cap * 8] MA_PEFF_* bitmask per param 0..7
var g_ma_sum_pdom: *u64 = 0         // [sum_cap * 8] domain hash per param 0..7
var g_ma_sum_feff_cnt: *i64 = 0     // [sum_cap] number of container field effects (0..4)
var g_ma_sum_feff_param: *i64 = 0   // [sum_cap * 4] param idx
var g_ma_sum_feff_off: *i64 = 0     // [sum_cap * 4] field byte offset
var g_ma_sum_feff_kind: *i64 = 0    // [sum_cap * 4] MA_FEFF_*
var g_ma_sum_feff_dom: *u64 = 0     // [sum_cap * 4] domain hash
var g_ma_sum_pborrow: *i64 = 0      // [sum_cap * 8] 1 iff pointer param never escapes/frees/stores/returns
var g_ma_sum_pproven: *i64 = 0      // [sum_cap * 8] 1 iff pborrow==1 AND all param derefs statically proven safe
var g_ma_cal_cnt: *i64 = 0          // [sum_cap] -1=ineligible, 0=eligible no calls, >0=direct calls seen
var g_ma_cal_expected: *i64 = 0     // [sum_cap] exact total direct Call sites targeting fi across whole program
var g_ma_cal_pnn: *i64 = 0          // [sum_cap * 8] 1 iff all callers pass MA_NULL_NO
var g_ma_cal_plive: *i64 = 0        // [sum_cap * 8] 1 iff all callers pass live single-obj ptr
var g_ma_cal_pmin_sz: *i64 = 0      // [sum_cap * 8] min guaranteed available byte size across all callers
var g_ma_cal_pinit: *i64 = 0        // [sum_cap * 8] 1 iff all callers pass fully-initialized ptr
var g_ma_cal_pilo: *i64 = 0         // [sum_cap * 8] min integer arg lower bound across all callers
var g_ma_cal_pihi: *i64 = 0         // [sum_cap * 8] max integer arg upper bound across all callers
var g_ma_cal_psz_q: *i64 = 0        // [sum_cap * 8] param index q where avail_sz >= arg[q]*sc + ad (-1=none)
var g_ma_cal_psz_sc: *i64 = 0       // [sum_cap * 8] symbolic scale
var g_ma_cal_psz_ad: *i64 = 0       // [sum_cap * 8] symbolic additive constant
var g_ma_topo_order: *i64 = 0       // [sum_cap] Tarjan reverse-topo order (callees first; walk backward for callers first)
var g_ma_in_cycle: *i64 = 0         // [sum_cap] 1 if fn is recursive or in a multi-fn SCC cycle
var g_ma_topo_cnt: i64 = 0
var g_ma_sum_cap: i64 = 0
var g_ma_prog_has_spawn: i64 = 0    // 1 if program spawns threads (disables cross-caller live proof)

// Deferred PRF_LOCAL_LIFECYCLE candidates (allocations only passed to BORROW_ONLY helpers)
var g_ma_dlc_fi: [256]i64
var g_ma_dlc_air: [256]i64
var g_ma_dlc_fir: [256]i64
var g_ma_dlc_ccnt: [256]i64
var g_ma_dlc_cfi: [1024]i64         // [256 * 4]
var g_ma_dlc_cp: [1024]i64          // [256 * 4]
var g_ma_dlc_cnt: i64 = 0

// Growable per-function scratch buffers (no fixed per-fn alloc/block/slot/vreg caps)
var g_ma_blk_start: *i64 = 0
var g_ma_blk_end: *i64 = 0
var g_ma_succ0: *i64 = 0
var g_ma_succ1: *i64 = 0
var g_ma_reached: *i64 = 0
var g_ma_dirty: *i64 = 0
var g_ma_blk_visits: *i64 = 0
var g_ma_rpo: *i64 = 0
var g_ma_rpo_pos: *i64 = 0
var g_ma_dfs_stk: *i64 = 0
var g_ma_dfs_vis: *i64 = 0
var g_ma_blk_cap: i64 = 0

var g_ma_lbl_blk: *i64 = 0
var g_ma_lbl_cap: i64 = 0

var g_ma_in_st: *i64 = 0         // [blk_cnt * aid_cnt]
var g_ma_in_init_must: *u64 = 0  // [blk_cnt * aid_cnt]
var g_ma_in_init_may: *u64 = 0   // [blk_cnt * aid_cnt]
var g_ma_in_init_all: *i64 = 0   // [blk_cnt * aid_cnt]
var g_ma_in_init_any: *i64 = 0   // [blk_cnt * aid_cnt]
var g_ma_in_st_cap: i64 = 0

var g_ma_in_said: *i64 = 0       // [blk_cnt * ts_cnt]
var g_ma_in_smask: *u64 = 0      // [blk_cnt * ts_cnt * 4]
var g_ma_in_sst: *i64 = 0        // [blk_cnt * ts_cnt]
var g_ma_in_sloc: *i64 = 0       // [blk_cnt * ts_cnt]
var g_ma_in_snull: *i64 = 0      // [blk_cnt * ts_cnt]
var g_ma_in_soff_st: *i64 = 0    // [blk_cnt * ts_cnt]
var g_ma_in_soff_val: *i64 = 0   // [blk_cnt * ts_cnt]
var g_ma_in_sfn: *i64 = 0        // [blk_cnt * ts_cnt]
var g_ma_in_sl_cap: i64 = 0

// Numeric interval & symbolic relational state per integer slot [blk_cnt * is_cnt]
var g_ma_in_rlo: *i64 = 0
var g_ma_in_rhi: *i64 = 0
var g_ma_in_rlt_slot: *i64 = 0
var g_ma_in_rlt_off: *i64 = 0
var g_ma_in_rng_cap: i64 = 0

// Field-sensitive abstract heap & aggregate graph [blk_cnt * MA_HF_STRIDE]
var g_ma_in_hf_aid: *i64 = 0
var g_ma_in_hf_mask: *u64 = 0    // [blk_cnt * MA_HF_STRIDE * 4]
var g_ma_in_hf_st: *i64 = 0
var g_ma_in_hf_null: *i64 = 0
var g_ma_in_hf_off_st: *i64 = 0
var g_ma_in_hf_off_val: *i64 = 0
var g_ma_in_hf_cap: i64 = 0

var g_ma_hf_kind: [64]i64
var g_ma_hf_id: [64]i64
var g_ma_hf_off: [64]i64
var g_ma_cur_hf_aid: [64]i64
var g_ma_cur_hf_mask: [256]u64
var g_ma_cur_hf_st: [64]i64
var g_ma_cur_hf_null: [64]i64
var g_ma_cur_hf_off_st: [64]i64
var g_ma_cur_hf_off_val: [64]i64
var g_ma_alt_hf_st: [64]i64

var g_ma_inst_aid: *i64 = 0      // per IR inst in current fn -> aid or -1
var g_ma_free_inst_aid: *i64 = 0 // per IR inst -> unique aid freed (-1=none, -2=multi)
var g_ma_inst_cap: i64 = 0

var g_ma_vreg_aid: *i64 = 0
var g_ma_vreg_mask: *u64 = 0     // [vreg_cap * 4]
var g_ma_vreg_st: *i64 = 0
var g_ma_vreg_loc: *i64 = 0
var g_ma_vreg_null: *i64 = 0
var g_ma_vreg_off_st: *i64 = 0   // MA_OFF_*
var g_ma_vreg_off_val: *i64 = 0  // signed byte offset from base when off_st != MAYBE
var g_ma_vreg_off_lo: *i64 = 0   // dynamic byte-offset lower bound
var g_ma_vreg_off_hi: *i64 = 0   // dynamic byte-offset upper bound
var g_ma_vreg_off_rlt_s: *i64 = 0 // dynamic byte offset: off < slot[s]*scale + rlt_off*scale
var g_ma_vreg_off_rlt_sc: *i64 = 0
var g_ma_vreg_off_rlt_o: *i64 = 0
var g_ma_vreg_off_req_s: *i64 = 0 // exact byte offset: off == slot[s]*scale + req_add
var g_ma_vreg_off_req_sc: *i64 = 0
var g_ma_vreg_off_req_a: *i64 = 0
var g_ma_vreg_ovf: *i64 = 0      // MA_OVF_*
var g_ma_vreg_fn: *i64 = 0       // LeaFn target fi (-1=none, -2=ambiguous)
var g_ma_vreg_sslot: *i64 = 0    // local slot index if LeaLocal or SlotLoad
var g_ma_vreg_is_lea: *i64 = 0   // 1 if vreg is address of sslot (LeaLocal), 0 if value from SlotLoad
var g_ma_vreg_ckn: *i64 = 0      // 1 if constant int value known
var g_ma_vreg_cval: *i64 = 0     // constant int value
var g_ma_vreg_rlo: *i64 = 0      // numeric interval [rlo, rhi]
var g_ma_vreg_rhi: *i64 = 0
var g_ma_vreg_rlt_s: *i64 = 0    // v < slot[rlt_s] + rlt_o (scaled by rlt_sc)
var g_ma_vreg_rlt_sc: *i64 = 0
var g_ma_vreg_rlt_o: *i64 = 0
var g_ma_vreg_req_s: *i64 = 0    // v == slot[req_s] * req_sc + req_a
var g_ma_vreg_req_sc: *i64 = 0
var g_ma_vreg_req_a: *i64 = 0
var g_ma_cmp_v: *i64 = 0         // vreg compared against null (0), or -1
var g_ma_cmp_eq: *i64 = 0        // 1 if Eq(v, 0), 0 if Ne(v, 0)
var g_ma_cmp_op: *i64 = 0        // relational compare IROp (SLt/SLe/SGt/SGe/ULt/ULe/UGt/UGe/Eq/Ne) or 0
var g_ma_cmp_a: *i64 = 0         // LHS vreg of relational compare
var g_ma_cmp_b: *i64 = 0         // RHS vreg of relational compare
var g_ma_is_zero: *i64 = 0       // 1 if vreg is ConstI(0)
var g_ma_vreg_ro_len: *i64 = 0   // >=0 if vreg is LeaRodata C-string of known byte length
var g_ma_vreg_cap: i64 = 0

var g_ma_aid_alloc_line: *i64 = 0
var g_ma_aid_free_line: *i64 = 0
var g_ma_aid_domain: *u64 = 0    // allocator domain hash (0 = unspecified)
var g_ma_aid_region: *i64 = 0    // -1=normal heap, -2=region handle, >=0=region owner key
var g_ma_aid_realloc_src: *i64 = 0
var g_ma_aid_realloc_smask: *u64 = 0 // [aid_cap * 4]
var g_ma_aid_realloc_prev: *i64 = 0
var g_ma_aid_realloc_slot: *i64 = 0
var g_ma_aid_size_kn: *i64 = 0       // 1 if constant non-negative alloc size known
var g_ma_aid_size_val: *i64 = 0      // exact byte size of allocation
var g_ma_aid_sz_slot: *i64 = 0       // symbolic alloc size: slot * scale + add
var g_ma_aid_sz_scale: *i64 = 0
var g_ma_aid_sz_add: *i64 = 0
var g_ma_aid_raw_uninit: *i64 = 0    // 1 if raw uninitialized allocator (heap_alloc/malloc/arena_push)
var g_ma_aid_uninit_rd: *i64 = 0     // 1 if any load from aid lacked PRF_INIT
var g_ma_aid_full_init: *i64 = 0     // 1 if aid was proven fully initialized
var g_ma_aid_alloc_ir: *i64 = 0      // IR idx within fn of @alloc site (-1 if @realloc/CallInd)
var g_ma_aid_free_ir: *i64 = 0       // IR idx within fn of single @free site (-1 if none)
var g_ma_aid_free_cnt: *i64 = 0      // distinct @free sites touching this aid
var g_ma_aid_escaped: *i64 = 0       // 1 if returned, stored to mem, passed to non-free call, or LeaLocal-aliased
var g_ma_aid_bad_deref: *i64 = 0     // 1 if any dereference lacked static bounds proof
var g_ma_aid_bad_free: *i64 = 0      // 1 if double-free, may-free, interior-free, or realloc-touched
var g_ma_aid_alive_ret: *i64 = 0     // 1 if MA_ALIVE at any Ret or loop overwrite
var g_ma_aid_from_param: *i64 = 0    // -1 if local alloc, 0..7 if synthetic caller-proven param aid
var g_ma_aid_bcal_cnt: *i64 = 0      // count of BORROW_ONLY call sites this local aid was passed to
var g_ma_aid_bcal_fi: *i64 = 0       // [aid_cap * 4] callee fi
var g_ma_aid_bcal_p: *i64 = 0        // [aid_cap * 4] callee param idx
var g_ma_cur_st: *i64 = 0
var g_ma_alt_st: *i64 = 0
var g_ma_cur_init_must: *u64 = 0
var g_ma_cur_init_may: *u64 = 0
var g_ma_cur_init_all: *i64 = 0
var g_ma_cur_init_any: *i64 = 0
var g_ma_aid_cap: i64 = 0

var g_ma_cur_said: *i64 = 0
var g_ma_cur_smask: *u64 = 0         // [slot_cap * 4]
var g_ma_cur_sst: *i64 = 0
var g_ma_cur_sloc: *i64 = 0
var g_ma_cur_snull: *i64 = 0
var g_ma_cur_soff_st: *i64 = 0
var g_ma_cur_soff_val: *i64 = 0
var g_ma_cur_sfn: *i64 = 0
var g_ma_cur_sckn: *i64 = 0
var g_ma_cur_scval: *i64 = 0
var g_ma_cur_rlo: *i64 = 0
var g_ma_cur_rhi: *i64 = 0
var g_ma_cur_rlt_slot: *i64 = 0
var g_ma_cur_rlt_off: *i64 = 0
var g_ma_alt_rlo: *i64 = 0
var g_ma_alt_rhi: *i64 = 0
var g_ma_alt_rlt_slot: *i64 = 0
var g_ma_alt_rlt_off: *i64 = 0
var g_ma_alt2_rlo: *i64 = 0
var g_ma_alt2_rhi: *i64 = 0
var g_ma_alt2_rlt_slot: *i64 = 0
var g_ma_alt2_rlt_off: *i64 = 0
var g_ma_alt_sst: *i64 = 0
var g_ma_alt_snull: *i64 = 0
var g_ma_alt_snull2: *i64 = 0
var g_ma_tslots: *i64 = 0
var g_ma_islots: *i64 = 0
var g_ma_slot_cap: i64 = 0

fn audit_init() {
    g_ma_sum_cap    = 512
    g_ma_blk_cap    = 256
    g_ma_lbl_cap    = 1024
    g_ma_in_st_cap  = 16384
    g_ma_in_sl_cap  = 65536
    g_ma_in_rng_cap = 65536
    g_ma_in_hf_cap  = 16384
    g_ma_inst_cap   = 4096
    g_ma_vreg_cap   = 8192
    g_ma_aid_cap    = 64
    g_ma_slot_cap   = 256

    g_ma_sum_ret_alloc  = mmap_alloc_buf(g_ma_sum_cap, sizeof(i64)) as *i64
    g_ma_sum_ret_dom    = mmap_alloc_buf(g_ma_sum_cap, sizeof(u64)) as *u64
    g_ma_sum_ret_zero   = mmap_alloc_buf(g_ma_sum_cap, sizeof(i64)) as *i64
    g_ma_sum_param_role = mmap_alloc_buf(g_ma_sum_cap, sizeof(i64)) as *i64
    g_ma_sum_param_arg  = mmap_alloc_buf(g_ma_sum_cap, sizeof(i64)) as *i64
    g_ma_sum_param_may  = mmap_alloc_buf(g_ma_sum_cap, sizeof(i64)) as *i64
    g_ma_sum_peff       = mmap_alloc_buf(g_ma_sum_cap * MA_MAX_PEFF_ARGS, sizeof(i64)) as *i64
    g_ma_sum_pdom       = mmap_alloc_buf(g_ma_sum_cap * MA_MAX_PEFF_ARGS, sizeof(u64)) as *u64
    g_ma_sum_feff_cnt   = mmap_alloc_buf(g_ma_sum_cap, sizeof(i64)) as *i64
    g_ma_sum_feff_param = mmap_alloc_buf(g_ma_sum_cap * MA_MAX_FEFF, sizeof(i64)) as *i64
    g_ma_sum_feff_off   = mmap_alloc_buf(g_ma_sum_cap * MA_MAX_FEFF, sizeof(i64)) as *i64
    g_ma_sum_feff_kind  = mmap_alloc_buf(g_ma_sum_cap * MA_MAX_FEFF, sizeof(i64)) as *i64
    g_ma_sum_feff_dom   = mmap_alloc_buf(g_ma_sum_cap * MA_MAX_FEFF, sizeof(u64)) as *u64
    g_ma_sum_pborrow    = mmap_alloc_buf(g_ma_sum_cap * MA_MAX_PEFF_ARGS, sizeof(i64)) as *i64
    g_ma_sum_pproven    = mmap_alloc_buf(g_ma_sum_cap * MA_MAX_PEFF_ARGS, sizeof(i64)) as *i64
    g_ma_cal_cnt        = mmap_alloc_buf(g_ma_sum_cap, sizeof(i64)) as *i64
    g_ma_cal_expected   = mmap_alloc_buf(g_ma_sum_cap, sizeof(i64)) as *i64
    g_ma_cal_pnn        = mmap_alloc_buf(g_ma_sum_cap * MA_MAX_PEFF_ARGS, sizeof(i64)) as *i64
    g_ma_cal_plive      = mmap_alloc_buf(g_ma_sum_cap * MA_MAX_PEFF_ARGS, sizeof(i64)) as *i64
    g_ma_cal_pmin_sz    = mmap_alloc_buf(g_ma_sum_cap * MA_MAX_PEFF_ARGS, sizeof(i64)) as *i64
    g_ma_cal_pinit      = mmap_alloc_buf(g_ma_sum_cap * MA_MAX_PEFF_ARGS, sizeof(i64)) as *i64
    g_ma_cal_pilo       = mmap_alloc_buf(g_ma_sum_cap * MA_MAX_PEFF_ARGS, sizeof(i64)) as *i64
    g_ma_cal_pihi       = mmap_alloc_buf(g_ma_sum_cap * MA_MAX_PEFF_ARGS, sizeof(i64)) as *i64
    g_ma_cal_psz_q      = mmap_alloc_buf(g_ma_sum_cap * MA_MAX_PEFF_ARGS, sizeof(i64)) as *i64
    g_ma_cal_psz_sc     = mmap_alloc_buf(g_ma_sum_cap * MA_MAX_PEFF_ARGS, sizeof(i64)) as *i64
    g_ma_cal_psz_ad     = mmap_alloc_buf(g_ma_sum_cap * MA_MAX_PEFF_ARGS, sizeof(i64)) as *i64
    g_ma_topo_order     = mmap_alloc_buf(g_ma_sum_cap, sizeof(i64)) as *i64
    g_ma_in_cycle       = mmap_alloc_buf(g_ma_sum_cap, sizeof(i64)) as *i64

    g_ma_blk_start  = mmap_alloc_buf(g_ma_blk_cap, sizeof(i64)) as *i64
    g_ma_blk_end    = mmap_alloc_buf(g_ma_blk_cap, sizeof(i64)) as *i64
    g_ma_succ0      = mmap_alloc_buf(g_ma_blk_cap, sizeof(i64)) as *i64
    g_ma_succ1      = mmap_alloc_buf(g_ma_blk_cap, sizeof(i64)) as *i64
    g_ma_reached    = mmap_alloc_buf(g_ma_blk_cap, sizeof(i64)) as *i64
    g_ma_dirty      = mmap_alloc_buf(g_ma_blk_cap, sizeof(i64)) as *i64
    g_ma_blk_visits = mmap_alloc_buf(g_ma_blk_cap, sizeof(i64)) as *i64
    g_ma_rpo        = mmap_alloc_buf(g_ma_blk_cap, sizeof(i64)) as *i64
    g_ma_rpo_pos    = mmap_alloc_buf(g_ma_blk_cap, sizeof(i64)) as *i64
    g_ma_dfs_stk    = mmap_alloc_buf(g_ma_blk_cap, sizeof(i64)) as *i64
    g_ma_dfs_vis    = mmap_alloc_buf(g_ma_blk_cap, sizeof(i64)) as *i64
    g_ma_lbl_blk    = mmap_alloc_buf(g_ma_lbl_cap, sizeof(i64)) as *i64

    g_ma_in_st        = mmap_alloc_buf(g_ma_in_st_cap, sizeof(i64)) as *i64
    g_ma_in_init_must = mmap_alloc_buf(g_ma_in_st_cap, sizeof(u64)) as *u64
    g_ma_in_init_may  = mmap_alloc_buf(g_ma_in_st_cap, sizeof(u64)) as *u64
    g_ma_in_init_all  = mmap_alloc_buf(g_ma_in_st_cap, sizeof(i64)) as *i64
    g_ma_in_init_any  = mmap_alloc_buf(g_ma_in_st_cap, sizeof(i64)) as *i64

    g_ma_in_said     = mmap_alloc_buf(g_ma_in_sl_cap, sizeof(i64)) as *i64
    g_ma_in_smask    = mmap_alloc_buf(g_ma_in_sl_cap * MA_MASK_WORDS, sizeof(u64)) as *u64
    g_ma_in_sst      = mmap_alloc_buf(g_ma_in_sl_cap, sizeof(i64)) as *i64
    g_ma_in_sloc     = mmap_alloc_buf(g_ma_in_sl_cap, sizeof(i64)) as *i64
    g_ma_in_snull    = mmap_alloc_buf(g_ma_in_sl_cap, sizeof(i64)) as *i64
    g_ma_in_soff_st  = mmap_alloc_buf(g_ma_in_sl_cap, sizeof(i64)) as *i64
    g_ma_in_soff_val = mmap_alloc_buf(g_ma_in_sl_cap, sizeof(i64)) as *i64
    g_ma_in_sfn      = mmap_alloc_buf(g_ma_in_sl_cap, sizeof(i64)) as *i64

    g_ma_in_rlo      = mmap_alloc_buf(g_ma_in_rng_cap, sizeof(i64)) as *i64
    g_ma_in_rhi      = mmap_alloc_buf(g_ma_in_rng_cap, sizeof(i64)) as *i64
    g_ma_in_rlt_slot = mmap_alloc_buf(g_ma_in_rng_cap, sizeof(i64)) as *i64
    g_ma_in_rlt_off  = mmap_alloc_buf(g_ma_in_rng_cap, sizeof(i64)) as *i64

    g_ma_in_hf_aid     = mmap_alloc_buf(g_ma_in_hf_cap, sizeof(i64)) as *i64
    g_ma_in_hf_mask    = mmap_alloc_buf(g_ma_in_hf_cap * MA_MASK_WORDS, sizeof(u64)) as *u64
    g_ma_in_hf_st      = mmap_alloc_buf(g_ma_in_hf_cap, sizeof(i64)) as *i64
    g_ma_in_hf_null    = mmap_alloc_buf(g_ma_in_hf_cap, sizeof(i64)) as *i64
    g_ma_in_hf_off_st  = mmap_alloc_buf(g_ma_in_hf_cap, sizeof(i64)) as *i64
    g_ma_in_hf_off_val = mmap_alloc_buf(g_ma_in_hf_cap, sizeof(i64)) as *i64

    g_ma_inst_aid      = mmap_alloc_buf(g_ma_inst_cap, sizeof(i64)) as *i64
    g_ma_free_inst_aid = mmap_alloc_buf(g_ma_inst_cap, sizeof(i64)) as *i64

    g_ma_vreg_aid        = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_mask       = mmap_alloc_buf(g_ma_vreg_cap * MA_MASK_WORDS, sizeof(u64)) as *u64
    g_ma_vreg_st         = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_loc        = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_null       = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_off_st     = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_off_val    = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_off_lo     = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_off_hi     = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_off_rlt_s  = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_off_rlt_sc = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_off_rlt_o  = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_off_req_s  = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_off_req_sc = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_off_req_a  = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_ovf        = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_fn         = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_sslot      = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_is_lea     = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_ckn        = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_cval       = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_rlo        = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_rhi        = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_rlt_s      = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_rlt_sc     = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_rlt_o      = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_req_s      = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_req_sc     = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_req_a      = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_cmp_v           = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_cmp_eq          = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_cmp_op          = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_cmp_a           = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_cmp_b           = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_is_zero         = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64
    g_ma_vreg_ro_len     = mmap_alloc_buf(g_ma_vreg_cap, sizeof(i64)) as *i64

    g_ma_aid_alloc_line    = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_free_line     = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_domain        = mmap_alloc_buf(g_ma_aid_cap, sizeof(u64)) as *u64
    g_ma_aid_region        = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_realloc_src   = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_realloc_smask = mmap_alloc_buf(g_ma_aid_cap * MA_MASK_WORDS, sizeof(u64)) as *u64
    g_ma_aid_realloc_prev  = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_realloc_slot  = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_size_kn       = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_size_val      = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_sz_slot       = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_sz_scale      = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_sz_add        = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_raw_uninit    = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_uninit_rd     = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_full_init     = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_alloc_ir      = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_free_ir       = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_free_cnt      = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_escaped       = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_bad_deref     = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_bad_free      = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_alive_ret     = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_from_param    = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_bcal_cnt      = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_aid_bcal_fi       = mmap_alloc_buf(g_ma_aid_cap * 4, sizeof(i64)) as *i64
    g_ma_aid_bcal_p        = mmap_alloc_buf(g_ma_aid_cap * 4, sizeof(i64)) as *i64
    g_ma_cur_st            = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_alt_st            = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_cur_init_must     = mmap_alloc_buf(g_ma_aid_cap, sizeof(u64)) as *u64
    g_ma_cur_init_may      = mmap_alloc_buf(g_ma_aid_cap, sizeof(u64)) as *u64
    g_ma_cur_init_all      = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64
    g_ma_cur_init_any      = mmap_alloc_buf(g_ma_aid_cap, sizeof(i64)) as *i64

    g_ma_cur_said     = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_cur_smask    = mmap_alloc_buf(g_ma_slot_cap * MA_MASK_WORDS, sizeof(u64)) as *u64
    g_ma_cur_sst      = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_cur_sloc     = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_cur_snull    = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_cur_soff_st  = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_cur_soff_val = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_cur_sfn      = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_cur_sckn     = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_cur_scval    = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_cur_rlo      = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_cur_rhi      = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_cur_rlt_slot = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_cur_rlt_off  = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_alt_rlo      = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_alt_rhi      = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_alt_rlt_slot = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_alt_rlt_off  = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_alt2_rlo     = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_alt2_rhi     = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_alt2_rlt_slot = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_alt2_rlt_off  = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_alt_sst      = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_alt_snull    = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_alt_snull2   = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_tslots       = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
    g_ma_islots       = mmap_alloc_buf(g_ma_slot_cap, sizeof(i64)) as *i64
}

fn ma_ensure_sum_cap(need: i64) {
    if need <= g_ma_sum_cap { return }
    let old = g_ma_sum_cap
    var nc = old
    var nc8 = old * MA_MAX_PEFF_ARGS
    var nc4 = old * MA_MAX_FEFF
    g_ma_sum_ret_alloc  = mmap_grow_buf(g_ma_sum_ret_alloc as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_sum_ret_dom    = mmap_grow_buf(g_ma_sum_ret_dom as *u8, old, sizeof(u64), need, &nc) as *u64
    g_ma_sum_ret_zero   = mmap_grow_buf(g_ma_sum_ret_zero as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_sum_param_role = mmap_grow_buf(g_ma_sum_param_role as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_sum_param_arg  = mmap_grow_buf(g_ma_sum_param_arg as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_sum_param_may  = mmap_grow_buf(g_ma_sum_param_may as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_sum_peff       = mmap_grow_buf(g_ma_sum_peff as *u8, old * MA_MAX_PEFF_ARGS, sizeof(i64), need * MA_MAX_PEFF_ARGS, &nc8) as *i64
    g_ma_sum_pdom       = mmap_grow_buf(g_ma_sum_pdom as *u8, old * MA_MAX_PEFF_ARGS, sizeof(u64), need * MA_MAX_PEFF_ARGS, &nc8) as *u64
    g_ma_sum_feff_cnt   = mmap_grow_buf(g_ma_sum_feff_cnt as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_sum_feff_param = mmap_grow_buf(g_ma_sum_feff_param as *u8, old * MA_MAX_FEFF, sizeof(i64), need * MA_MAX_FEFF, &nc4) as *i64
    g_ma_sum_feff_off   = mmap_grow_buf(g_ma_sum_feff_off as *u8, old * MA_MAX_FEFF, sizeof(i64), need * MA_MAX_FEFF, &nc4) as *i64
    g_ma_sum_feff_kind  = mmap_grow_buf(g_ma_sum_feff_kind as *u8, old * MA_MAX_FEFF, sizeof(i64), need * MA_MAX_FEFF, &nc4) as *i64
    g_ma_sum_feff_dom   = mmap_grow_buf(g_ma_sum_feff_dom as *u8, old * MA_MAX_FEFF, sizeof(u64), need * MA_MAX_FEFF, &nc4) as *u64
    g_ma_sum_pborrow    = mmap_grow_buf(g_ma_sum_pborrow as *u8, old * MA_MAX_PEFF_ARGS, sizeof(i64), need * MA_MAX_PEFF_ARGS, &nc8) as *i64
    g_ma_sum_pproven    = mmap_grow_buf(g_ma_sum_pproven as *u8, old * MA_MAX_PEFF_ARGS, sizeof(i64), need * MA_MAX_PEFF_ARGS, &nc8) as *i64
    g_ma_cal_cnt        = mmap_grow_buf(g_ma_cal_cnt as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cal_expected   = mmap_grow_buf(g_ma_cal_expected as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cal_pnn        = mmap_grow_buf(g_ma_cal_pnn as *u8, old * MA_MAX_PEFF_ARGS, sizeof(i64), need * MA_MAX_PEFF_ARGS, &nc8) as *i64
    g_ma_cal_plive      = mmap_grow_buf(g_ma_cal_plive as *u8, old * MA_MAX_PEFF_ARGS, sizeof(i64), need * MA_MAX_PEFF_ARGS, &nc8) as *i64
    g_ma_cal_pmin_sz    = mmap_grow_buf(g_ma_cal_pmin_sz as *u8, old * MA_MAX_PEFF_ARGS, sizeof(i64), need * MA_MAX_PEFF_ARGS, &nc8) as *i64
    g_ma_cal_pinit      = mmap_grow_buf(g_ma_cal_pinit as *u8, old * MA_MAX_PEFF_ARGS, sizeof(i64), need * MA_MAX_PEFF_ARGS, &nc8) as *i64
    g_ma_cal_pilo       = mmap_grow_buf(g_ma_cal_pilo as *u8, old * MA_MAX_PEFF_ARGS, sizeof(i64), need * MA_MAX_PEFF_ARGS, &nc8) as *i64
    g_ma_cal_pihi       = mmap_grow_buf(g_ma_cal_pihi as *u8, old * MA_MAX_PEFF_ARGS, sizeof(i64), need * MA_MAX_PEFF_ARGS, &nc8) as *i64
    g_ma_cal_psz_q      = mmap_grow_buf(g_ma_cal_psz_q as *u8, old * MA_MAX_PEFF_ARGS, sizeof(i64), need * MA_MAX_PEFF_ARGS, &nc8) as *i64
    g_ma_cal_psz_sc     = mmap_grow_buf(g_ma_cal_psz_sc as *u8, old * MA_MAX_PEFF_ARGS, sizeof(i64), need * MA_MAX_PEFF_ARGS, &nc8) as *i64
    g_ma_cal_psz_ad     = mmap_grow_buf(g_ma_cal_psz_ad as *u8, old * MA_MAX_PEFF_ARGS, sizeof(i64), need * MA_MAX_PEFF_ARGS, &nc8) as *i64
    g_ma_topo_order     = mmap_grow_buf(g_ma_topo_order as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_in_cycle       = mmap_grow_buf(g_ma_in_cycle as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_sum_cap = nc
}

fn ma_ensure_blk_cap(need: i64) {
    if need <= g_ma_blk_cap { return }
    let old = g_ma_blk_cap
    var nc = old
    g_ma_blk_start  = mmap_grow_buf(g_ma_blk_start as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_blk_end    = mmap_grow_buf(g_ma_blk_end as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_succ0      = mmap_grow_buf(g_ma_succ0 as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_succ1      = mmap_grow_buf(g_ma_succ1 as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_reached    = mmap_grow_buf(g_ma_reached as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_dirty      = mmap_grow_buf(g_ma_dirty as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_blk_visits = mmap_grow_buf(g_ma_blk_visits as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_rpo        = mmap_grow_buf(g_ma_rpo as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_rpo_pos    = mmap_grow_buf(g_ma_rpo_pos as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_dfs_stk    = mmap_grow_buf(g_ma_dfs_stk as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_dfs_vis    = mmap_grow_buf(g_ma_dfs_vis as *u8, old, sizeof(i64), need, &g_ma_blk_cap) as *i64
}

fn ma_ensure_lbl_cap(need: i64) {
    if need <= g_ma_lbl_cap { return }
    g_ma_lbl_blk = mmap_grow_buf(g_ma_lbl_blk as *u8, g_ma_lbl_cap, sizeof(i64), need, &g_ma_lbl_cap) as *i64
}

fn ma_ensure_inst_cap(need: i64) {
    if need <= g_ma_inst_cap { return }
    let old = g_ma_inst_cap
    var nc = old
    g_ma_inst_aid      = mmap_grow_buf(g_ma_inst_aid as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_free_inst_aid = mmap_grow_buf(g_ma_free_inst_aid as *u8, old, sizeof(i64), need, &g_ma_inst_cap) as *i64
}

fn ma_ensure_vreg_cap(need: i64) {
    if need <= g_ma_vreg_cap { return }
    let old = g_ma_vreg_cap
    var nc = old
    var nc4 = old * MA_MASK_WORDS
    g_ma_vreg_aid        = mmap_grow_buf(g_ma_vreg_aid as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_mask       = mmap_grow_buf(g_ma_vreg_mask as *u8, old * MA_MASK_WORDS, sizeof(u64), need * MA_MASK_WORDS, &nc4) as *u64
    g_ma_vreg_st         = mmap_grow_buf(g_ma_vreg_st as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_loc        = mmap_grow_buf(g_ma_vreg_loc as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_null       = mmap_grow_buf(g_ma_vreg_null as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_off_st     = mmap_grow_buf(g_ma_vreg_off_st as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_off_val    = mmap_grow_buf(g_ma_vreg_off_val as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_off_lo     = mmap_grow_buf(g_ma_vreg_off_lo as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_off_hi     = mmap_grow_buf(g_ma_vreg_off_hi as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_off_rlt_s  = mmap_grow_buf(g_ma_vreg_off_rlt_s as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_off_rlt_sc = mmap_grow_buf(g_ma_vreg_off_rlt_sc as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_off_rlt_o  = mmap_grow_buf(g_ma_vreg_off_rlt_o as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_off_req_s  = mmap_grow_buf(g_ma_vreg_off_req_s as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_off_req_sc = mmap_grow_buf(g_ma_vreg_off_req_sc as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_off_req_a  = mmap_grow_buf(g_ma_vreg_off_req_a as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_ovf        = mmap_grow_buf(g_ma_vreg_ovf as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_fn         = mmap_grow_buf(g_ma_vreg_fn as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_sslot      = mmap_grow_buf(g_ma_vreg_sslot as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_is_lea     = mmap_grow_buf(g_ma_vreg_is_lea as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_ckn        = mmap_grow_buf(g_ma_vreg_ckn as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_cval       = mmap_grow_buf(g_ma_vreg_cval as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_rlo        = mmap_grow_buf(g_ma_vreg_rlo as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_rhi        = mmap_grow_buf(g_ma_vreg_rhi as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_rlt_s      = mmap_grow_buf(g_ma_vreg_rlt_s as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_rlt_sc     = mmap_grow_buf(g_ma_vreg_rlt_sc as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_rlt_o      = mmap_grow_buf(g_ma_vreg_rlt_o as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_req_s      = mmap_grow_buf(g_ma_vreg_req_s as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_req_sc     = mmap_grow_buf(g_ma_vreg_req_sc as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_req_a      = mmap_grow_buf(g_ma_vreg_req_a as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cmp_v           = mmap_grow_buf(g_ma_cmp_v as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cmp_eq          = mmap_grow_buf(g_ma_cmp_eq as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cmp_op          = mmap_grow_buf(g_ma_cmp_op as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cmp_a           = mmap_grow_buf(g_ma_cmp_a as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cmp_b           = mmap_grow_buf(g_ma_cmp_b as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_is_zero         = mmap_grow_buf(g_ma_is_zero as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_vreg_ro_len     = mmap_grow_buf(g_ma_vreg_ro_len as *u8, old, sizeof(i64), need, &g_ma_vreg_cap) as *i64
}

fn ma_ensure_aid_cap(need: i64) {
    if need <= g_ma_aid_cap { return }
    let old = g_ma_aid_cap
    var nc = old
    var nc4 = old * MA_MASK_WORDS
    g_ma_aid_alloc_line    = mmap_grow_buf(g_ma_aid_alloc_line as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_free_line     = mmap_grow_buf(g_ma_aid_free_line as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_domain        = mmap_grow_buf(g_ma_aid_domain as *u8, old, sizeof(u64), need, &nc) as *u64
    g_ma_aid_region        = mmap_grow_buf(g_ma_aid_region as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_realloc_src   = mmap_grow_buf(g_ma_aid_realloc_src as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_realloc_smask = mmap_grow_buf(g_ma_aid_realloc_smask as *u8, old * MA_MASK_WORDS, sizeof(u64), need * MA_MASK_WORDS, &nc4) as *u64
    g_ma_aid_realloc_prev  = mmap_grow_buf(g_ma_aid_realloc_prev as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_realloc_slot  = mmap_grow_buf(g_ma_aid_realloc_slot as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_size_kn       = mmap_grow_buf(g_ma_aid_size_kn as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_size_val      = mmap_grow_buf(g_ma_aid_size_val as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_sz_slot       = mmap_grow_buf(g_ma_aid_sz_slot as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_sz_scale      = mmap_grow_buf(g_ma_aid_sz_scale as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_sz_add        = mmap_grow_buf(g_ma_aid_sz_add as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_raw_uninit    = mmap_grow_buf(g_ma_aid_raw_uninit as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_uninit_rd     = mmap_grow_buf(g_ma_aid_uninit_rd as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_full_init     = mmap_grow_buf(g_ma_aid_full_init as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_alloc_ir      = mmap_grow_buf(g_ma_aid_alloc_ir as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_free_ir       = mmap_grow_buf(g_ma_aid_free_ir as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_free_cnt      = mmap_grow_buf(g_ma_aid_free_cnt as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_escaped       = mmap_grow_buf(g_ma_aid_escaped as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_bad_deref     = mmap_grow_buf(g_ma_aid_bad_deref as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_bad_free      = mmap_grow_buf(g_ma_aid_bad_free as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_alive_ret     = mmap_grow_buf(g_ma_aid_alive_ret as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_from_param    = mmap_grow_buf(g_ma_aid_from_param as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_bcal_cnt      = mmap_grow_buf(g_ma_aid_bcal_cnt as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_aid_bcal_fi       = mmap_grow_buf(g_ma_aid_bcal_fi as *u8, old * 4, sizeof(i64), need * 4, &nc4) as *i64
    g_ma_aid_bcal_p        = mmap_grow_buf(g_ma_aid_bcal_p as *u8, old * 4, sizeof(i64), need * 4, &nc4) as *i64
    g_ma_cur_st            = mmap_grow_buf(g_ma_cur_st as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_alt_st            = mmap_grow_buf(g_ma_alt_st as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_init_must     = mmap_grow_buf(g_ma_cur_init_must as *u8, old, sizeof(u64), need, &nc) as *u64
    g_ma_cur_init_may      = mmap_grow_buf(g_ma_cur_init_may as *u8, old, sizeof(u64), need, &nc) as *u64
    g_ma_cur_init_all      = mmap_grow_buf(g_ma_cur_init_all as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_init_any      = mmap_grow_buf(g_ma_cur_init_any as *u8, old, sizeof(i64), need, &g_ma_aid_cap) as *i64
}

fn ma_ensure_slot_cap(need: i64) {
    if need <= g_ma_slot_cap { return }
    let old = g_ma_slot_cap
    var nc = old
    var nc4 = old * MA_MASK_WORDS
    g_ma_cur_said      = mmap_grow_buf(g_ma_cur_said as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_smask     = mmap_grow_buf(g_ma_cur_smask as *u8, old * MA_MASK_WORDS, sizeof(u64), need * MA_MASK_WORDS, &nc4) as *u64
    g_ma_cur_sst       = mmap_grow_buf(g_ma_cur_sst as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_sloc      = mmap_grow_buf(g_ma_cur_sloc as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_snull     = mmap_grow_buf(g_ma_cur_snull as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_soff_st   = mmap_grow_buf(g_ma_cur_soff_st as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_soff_val  = mmap_grow_buf(g_ma_cur_soff_val as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_sfn       = mmap_grow_buf(g_ma_cur_sfn as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_sckn      = mmap_grow_buf(g_ma_cur_sckn as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_scval     = mmap_grow_buf(g_ma_cur_scval as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_rlo       = mmap_grow_buf(g_ma_cur_rlo as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_rhi       = mmap_grow_buf(g_ma_cur_rhi as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_rlt_slot  = mmap_grow_buf(g_ma_cur_rlt_slot as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_cur_rlt_off   = mmap_grow_buf(g_ma_cur_rlt_off as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_alt_rlo       = mmap_grow_buf(g_ma_alt_rlo as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_alt_rhi       = mmap_grow_buf(g_ma_alt_rhi as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_alt_rlt_slot  = mmap_grow_buf(g_ma_alt_rlt_slot as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_alt_rlt_off   = mmap_grow_buf(g_ma_alt_rlt_off as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_alt2_rlo      = mmap_grow_buf(g_ma_alt2_rlo as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_alt2_rhi      = mmap_grow_buf(g_ma_alt2_rhi as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_alt2_rlt_slot = mmap_grow_buf(g_ma_alt2_rlt_slot as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_alt2_rlt_off  = mmap_grow_buf(g_ma_alt2_rlt_off as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_alt_sst       = mmap_grow_buf(g_ma_alt_sst as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_alt_snull     = mmap_grow_buf(g_ma_alt_snull as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_alt_snull2    = mmap_grow_buf(g_ma_alt_snull2 as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_tslots        = mmap_grow_buf(g_ma_tslots as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_islots        = mmap_grow_buf(g_ma_islots as *u8, old, sizeof(i64), need, &g_ma_slot_cap) as *i64
}

fn ma_ensure_in_st_cap(need: i64) {
    if need <= g_ma_in_st_cap { return }
    let old = g_ma_in_st_cap
    var nc = old
    g_ma_in_st        = mmap_grow_buf(g_ma_in_st as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_in_init_must = mmap_grow_buf(g_ma_in_init_must as *u8, old, sizeof(u64), need, &nc) as *u64
    g_ma_in_init_may  = mmap_grow_buf(g_ma_in_init_may as *u8, old, sizeof(u64), need, &nc) as *u64
    g_ma_in_init_all  = mmap_grow_buf(g_ma_in_init_all as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_in_init_any  = mmap_grow_buf(g_ma_in_init_any as *u8, old, sizeof(i64), need, &g_ma_in_st_cap) as *i64
}

fn ma_ensure_in_sl_cap(need: i64) {
    if need <= g_ma_in_sl_cap { return }
    let old = g_ma_in_sl_cap
    var nc = old
    var nc4 = old * MA_MASK_WORDS
    g_ma_in_said     = mmap_grow_buf(g_ma_in_said as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_in_smask    = mmap_grow_buf(g_ma_in_smask as *u8, old * MA_MASK_WORDS, sizeof(u64), need * MA_MASK_WORDS, &nc4) as *u64
    g_ma_in_sst      = mmap_grow_buf(g_ma_in_sst as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_in_sloc     = mmap_grow_buf(g_ma_in_sloc as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_in_snull    = mmap_grow_buf(g_ma_in_snull as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_in_soff_st  = mmap_grow_buf(g_ma_in_soff_st as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_in_soff_val = mmap_grow_buf(g_ma_in_soff_val as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_in_sfn      = mmap_grow_buf(g_ma_in_sfn as *u8, old, sizeof(i64), need, &g_ma_in_sl_cap) as *i64
}

fn ma_ensure_in_rng_cap(need: i64) {
    if need <= g_ma_in_rng_cap { return }
    let old = g_ma_in_rng_cap
    var nc = old
    g_ma_in_rlo      = mmap_grow_buf(g_ma_in_rlo as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_in_rhi      = mmap_grow_buf(g_ma_in_rhi as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_in_rlt_slot = mmap_grow_buf(g_ma_in_rlt_slot as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_in_rlt_off  = mmap_grow_buf(g_ma_in_rlt_off as *u8, old, sizeof(i64), need, &g_ma_in_rng_cap) as *i64
}

fn ma_ensure_in_hf_cap(need: i64) {
    if need <= g_ma_in_hf_cap { return }
    let old = g_ma_in_hf_cap
    var nc = old
    var nc4 = old * MA_MASK_WORDS
    g_ma_in_hf_aid     = mmap_grow_buf(g_ma_in_hf_aid as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_in_hf_mask    = mmap_grow_buf(g_ma_in_hf_mask as *u8, old * MA_MASK_WORDS, sizeof(u64), need * MA_MASK_WORDS, &nc4) as *u64
    g_ma_in_hf_st      = mmap_grow_buf(g_ma_in_hf_st as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_in_hf_null    = mmap_grow_buf(g_ma_in_hf_null as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_in_hf_off_st  = mmap_grow_buf(g_ma_in_hf_off_st as *u8, old, sizeof(i64), need, &nc) as *i64
    g_ma_in_hf_off_val = mmap_grow_buf(g_ma_in_hf_off_val as *u8, old, sizeof(i64), need, &g_ma_in_hf_cap) as *i64
}

// --- 256-bit AidSet Helpers (stride = MA_MASK_WORDS = 4) ---
fn ma_mask_words(aid_cnt: i64) -> i64 {
    if aid_cnt <= 0   { return 0 }
    if aid_cnt <= 64  { return 1 }
    if aid_cnt <= 128 { return 2 }
    if aid_cnt <= 192 { return 3 }
    return 4
}

fn ma_mask_zero(arr: *u64, idx: i64) {
    let b = idx * 4
    arr[b] = 0 as u64; arr[b + 1] = 0 as u64; arr[b + 2] = 0 as u64; arr[b + 3] = 0 as u64
}

fn ma_mask_zero_n(arr: *u64, idx: i64, nw: i64) {
    if nw <= 0 { return }
    let b = idx * 4
    var w: i64 = 0
    while w < nw { arr[b + w] = 0 as u64; w += 1 }
}

fn ma_mask_copy(dst: *u64, di: i64, src: *u64, si: i64, nw: i64) {
    if nw <= 0 { return }
    let db = di * 4; let sb = si * 4
    var w: i64 = 0
    while w < nw { dst[db + w] = src[sb + w]; w += 1 }
}

fn ma_mask_or_into(dst: *u64, di: i64, src: *u64, si: i64, nw: i64) -> i64 {
    let db = di * 4; let sb = si * 4
    var ch: i64 = 0
    var w: i64 = 0
    while w < nw {
        let ov = dst[db + w]
        let nv = ov | src[sb + w]
        if nv != ov { dst[db + w] = nv; ch = 1 }
        w += 1
    }
    return ch
}

fn ma_mask_set_bit(arr: *u64, idx: i64, aid: i64) {
    if aid < 0 { return }
    var bit = aid
    if bit >= 255 { bit = 255 }
    let w = bit >> 6
    let sh = (bit & 63) as u64
    arr[idx * 4 + w] = arr[idx * 4 + w] | ((1 as u64) << sh)
}

fn ma_mask_set_single(arr: *u64, idx: i64, aid: i64) {
    ma_mask_zero(arr, idx)
    ma_mask_set_bit(arr, idx, aid)
}

fn ma_mask_has_bit(arr: *u64, idx: i64, aid: i64) -> bool {
    if aid < 0 { return false }
    var bit = aid
    if bit >= 255 { bit = 255 }
    return (arr[idx * 4 + (bit >> 6)] & ((1 as u64) << ((bit & 63) as u64))) != (0 as u64)
}

fn ma_mask_nonzero(arr: *u64, idx: i64, nw: i64) -> bool {
    let b = idx * 4
    var w: i64 = 0
    while w < nw {
        if arr[b + w] != (0 as u64) { return true }
        w += 1
    }
    return false
}

fn ma_mask_intersects(a: *u64, ai: i64, b: *u64, bi: i64, nw: i64) -> bool {
    let ab = ai * 4; let bb = bi * 4
    var w: i64 = 0
    while w < nw {
        if (a[ab + w] & b[bb + w]) != (0 as u64) { return true }
        w += 1
    }
    return false
}

fn ma_mask_is_subset(sub: *u64, si: i64, sup: *u64, pi: i64, nw: i64) -> bool {
    let sb = si * 4; let pb = pi * 4
    var w: i64 = 0
    while w < nw {
        if (sub[sb + w] & (~sup[pb + w])) != (0 as u64) { return false }
        w += 1
    }
    return true
}

fn ma_mask_is_singleton(arr: *u64, idx: i64, aid: i64, nw: i64) -> bool {
    if aid < 0 || aid >= 255 { return false }
    let tw = aid >> 6
    let tbit = (1 as u64) << ((aid & 63) as u64)
    let b = idx * 4
    var w: i64 = 0
    while w < nw {
        let want: u64 = 0 as u64
        var exp = want
        if w == tw { exp = tbit }
        if arr[b + w] != exp { return false }
        w += 1
    }
    return true
}

fn ma_clamp_rng(v: i64) -> i64 {
    if v < MA_INF_LO { return MA_INF_LO }
    if v > MA_INF_HI { return MA_INF_HI }
    return v
}

fn ma_rng_add(a: i64, b: i64) -> i64 {
    if a <= MA_INF_LO || b <= MA_INF_LO { return MA_INF_LO }
    if a >= MA_INF_HI || b >= MA_INF_HI { return MA_INF_HI }
    return ma_clamp_rng(a + b)
}

fn ma_rng_sub(a: i64, b: i64) -> i64 {
    if a <= MA_INF_LO || b >= MA_INF_HI { return MA_INF_LO }
    if a >= MA_INF_HI || b <= MA_INF_LO { return MA_INF_HI }
    return ma_clamp_rng(a - b)
}

fn ma_byte_mask(off: i64, w: i64) -> u64 {
    if off < 0 || w <= 0 || off >= 64 { return 0 as u64 }
    var cnt = w
    if off + cnt > 64 { cnt = 64 - off }
    if cnt >= 64 { return ~(0 as u64) }
    return (((1 as u64) << (cnt as u64)) - (1 as u64)) << (off as u64)
}

fn ma_full_mask(sz: i64) -> u64 {
    if sz <= 0 { return 0 as u64 }
    if sz >= 64 { return ~(0 as u64) }
    return ((1 as u64) << (sz as u64)) - (1 as u64)
}

fn ma_is_raw_uninit_alloc(inst: *IRInst) -> bool {
    if inst.op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt {
        let p = g_funcs[inst.imm].name_ptr
        let l = g_funcs[inst.imm].name_len
        if str_eq_cstr(p, l, "heap_alloc") || str_eq_cstr(p, l, "arena_push") { return true }
    } else if inst.op == IROp.CallExtern && inst.imm >= 0 && inst.imm < g_ext_fn_cnt {
        let nm = g_ext_fns[inst.imm].sym_name
        if nm != null && cstr_eq(nm, "malloc") { return true }
    }
    return false
}

fn ma_is_zeroed_alloc(inst: *IRInst) -> bool {
    if inst.op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt {
        let p = g_funcs[inst.imm].name_ptr
        let l = g_funcs[inst.imm].name_len
        if str_eq_cstr(p, l, "heap_alloc_zeroed") { return true }
        if (g_funcs[inst.imm].alloc_flags & MF_ZEROED) != 0 { return true }
    } else if inst.op == IROp.CallExtern && inst.imm >= 0 && inst.imm < g_ext_fn_cnt {
        let nm = g_ext_fns[inst.imm].sym_name
        if nm != null && cstr_eq(nm, "calloc") { return true }
        if (g_ext_fns[inst.imm].alloc_flags & MF_ZEROED) != 0 { return true }
    }
    return false
}

fn ma_invert_cmp_op(op: i64) -> i64 {
    if op == IROp.SLt { return IROp.SGe }
    if op == IROp.SGe { return IROp.SLt }
    if op == IROp.SLe { return IROp.SGt }
    if op == IROp.SGt { return IROp.SLe }
    if op == IROp.ULt { return IROp.UGe }
    if op == IROp.UGe { return IROp.ULt }
    if op == IROp.ULe { return IROp.UGt }
    if op == IROp.UGt { return IROp.ULe }
    if op == IROp.Eq  { return IROp.Ne }
    if op == IROp.Ne  { return IROp.Eq }
    return 0
}

fn ma_add_ovf(a: i64, b: i64) -> bool {
    let r = a + b
    if b > 0 && r < a { return true }
    if b < 0 && r > a { return true }
    return false
}

fn ma_sub_ovf(a: i64, b: i64) -> bool {
    let r = a - b
    if b < 0 && r < a { return true }
    if b > 0 && r > a { return true }
    return false
}

fn ma_mul_ovf(a: i64, b: i64) -> bool {
    if a == 0 || b == 0 { return false }
    if (a == -1 && b == (-9223372036854775807 - 1)) || (b == -1 && a == (-9223372036854775807 - 1)) {
        return true
    }
    let r = a * b
    return (r / a) != b
}

fn ma_shl_ovf(a: i64, b: i64) -> bool {
    if b < 0 || b >= 64 { return true }
    let r = a << b
    return (r >> b) != a
}

fn ma_cat_name(cat: i64) -> *u8 {
    if cat == MA_CAT_LEAK       { return "mem_leak" }
    if cat == MA_CAT_UAF        { return "mem_uaf" }
    if cat == MA_CAT_DFREE      { return "mem_double_free" }
    if cat == MA_CAT_ESCAPE     { return "mem_escape" }
    if cat == MA_CAT_NULL       { return "mem_null" }
    if cat == MA_CAT_OOB        { return "mem_oob" }
    if cat == MA_CAT_UNCHECKED  { return "mem_unchecked_alloc" }
    if cat == MA_CAT_CONCURRENT { return "mem_concurrent" }
    if cat == MA_CAT_RACE       { return "mem_race" }
    if cat == MA_CAT_UNINIT     { return "mem_uninit" }
    if cat == MA_CAT_ALLOC_OVF  { return "mem_alloc_overflow" }
    if cat == MA_CAT_INTERIOR   { return "mem_interior_free" }
    if cat == MA_CAT_PTR_INT    { return "mem_ptr_int_cast" }
    if cat == MA_CAT_INDIRECT   { return "mem_indirect_call" }
    if cat == MA_CAT_MISMATCH   { return "mem_alloc_mismatch" }
    if cat == MA_CAT_FFI        { return "mem_ffi" }
    if cat == MA_CAT_RESOURCE   { return "mem_resource" }
    if cat == MA_CAT_LOCK       { return "mem_lock" }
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
            if cstr_eq(nm, "malloc") || cstr_eq(nm, "calloc") || cstr_eq(nm, "strdup") { return AllocRole.Alloc }
            if cstr_eq(nm, "free")    { out_arg[0] = 0; return AllocRole.Free }
            if cstr_eq(nm, "realloc") { out_arg[0] = 0; return AllocRole.Realloc }
            if cstr_eq(nm, "VirtualAlloc") { return AllocRole.Alloc }
            if cstr_eq(nm, "VirtualFree")  { out_arg[0] = 0; return AllocRole.Free }
        }
    }
    return AllocRole.None
}

// Resolve allocator domain hash for a Call / CallExtern (0 = unspecified/wildcard)
fn ma_call_domain(inst: *IRInst, param_idx: i64) -> u64 {
    if inst.op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt {
        let f = &g_funcs[inst.imm]
        if f.alloc_domain != (0 as u64) { return f.alloc_domain }
        if (f.alloc_flags & MF_REGION_ALLOC) != 0 { return fnv1a_cstr("region") }
        if str_eq_cstr(f.name_ptr, f.name_len, "heap_alloc") ||
           str_eq_cstr(f.name_ptr, f.name_len, "heap_alloc_zeroed") ||
           str_eq_cstr(f.name_ptr, f.name_len, "heap_free") ||
           str_eq_cstr(f.name_ptr, f.name_len, "heap_realloc") {
            return fnv1a_cstr("heap")
        }
        if str_eq_cstr(f.name_ptr, f.name_len, "os_mmap") || str_eq_cstr(f.name_ptr, f.name_len, "os_munmap") {
            return fnv1a_cstr("mmap")
        }
        if param_idx < 0 { return g_ma_sum_ret_dom[inst.imm] }
        if param_idx < MA_MAX_PEFF_ARGS { return g_ma_sum_pdom[inst.imm * MA_MAX_PEFF_ARGS + param_idx] }
    } else if inst.op == IROp.CallExtern && inst.imm >= 0 && inst.imm < g_ext_fn_cnt {
        let ef = &g_ext_fns[inst.imm]
        if ef.alloc_domain != (0 as u64) { return ef.alloc_domain }
        let nm = ef.sym_name
        if nm != null {
            if cstr_eq(nm, "malloc") || cstr_eq(nm, "calloc") || cstr_eq(nm, "realloc") ||
               cstr_eq(nm, "free") || cstr_eq(nm, "strdup") {
                return fnv1a_cstr("libc")
            }
            if cstr_eq(nm, "VirtualAlloc") || cstr_eq(nm, "VirtualFree") {
                return fnv1a_cstr("mmap")
            }
        }
    }
    return 0 as u64
}

fn ma_call_size_arg(inst: *IRInst, role: i64) -> i64 {
    if inst.op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt {
        let p1 = g_funcs[inst.imm].alloc_size_arg_p1
        if p1 > 0 { return p1 - 1 }
    } else if inst.op == IROp.CallExtern && inst.imm >= 0 && inst.imm < g_ext_fn_cnt {
        let p1 = g_ext_fns[inst.imm].alloc_size_arg_p1
        if p1 > 0 { return p1 - 1 }
        let nm = g_ext_fns[inst.imm].sym_name
        if nm != null && cstr_eq(nm, "strdup") { return -1 }
        if nm != null && cstr_eq(nm, "VirtualAlloc") { return 1 }
    }
    if role == AllocRole.Alloc   { return 0 }
    if role == AllocRole.Realloc { return 1 }
    return -1
}

fn ma_call_flags(inst: *IRInst) -> i64 {
    if inst.op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt {
        return g_funcs[inst.imm].alloc_flags
    }
    if inst.op == IROp.CallExtern && inst.imm >= 0 && inst.imm < g_ext_fn_cnt {
        let fl = g_ext_fns[inst.imm].alloc_flags
        if fl != 0 { return fl }
        let nm = g_ext_fns[inst.imm].sym_name
        if nm != null {
            if cstr_eq(nm, "fopen") || cstr_eq(nm, "open") || cstr_eq(nm, "socket") || cstr_eq(nm, "CreateFileA") {
                return MF_RES_ACQUIRE
            }
            if cstr_eq(nm, "fclose") || cstr_eq(nm, "close") || cstr_eq(nm, "closesocket") || cstr_eq(nm, "CloseHandle") {
                return MF_RES_RELEASE
            }
        }
    }
    return 0
}

fn ma_call_res_kind(inst: *IRInst) -> u64 {
    if inst.op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt {
        return g_funcs[inst.imm].res_kind
    }
    if inst.op == IROp.CallExtern && inst.imm >= 0 && inst.imm < g_ext_fn_cnt {
        if g_ext_fns[inst.imm].res_kind != (0 as u64) { return g_ext_fns[inst.imm].res_kind }
        let nm = g_ext_fns[inst.imm].sym_name
        if nm != null {
            if cstr_eq(nm, "fopen") || cstr_eq(nm, "fclose") { return fnv1a_cstr("FILE") }
            if cstr_eq(nm, "open") || cstr_eq(nm, "close")   { return fnv1a_cstr("fd") }
            if cstr_eq(nm, "socket") || cstr_eq(nm, "closesocket") { return fnv1a_cstr("socket") }
            if cstr_eq(nm, "CreateFileA") || cstr_eq(nm, "CloseHandle") { return fnv1a_cstr("handle") }
        }
    }
    return 0 as u64
}

fn ma_call_res_fail(inst: *IRInst) -> i64 {
    if inst.op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt {
        return g_funcs[inst.imm].res_fail
    }
    if inst.op == IROp.CallExtern && inst.imm >= 0 && inst.imm < g_ext_fn_cnt {
        if g_ext_fns[inst.imm].alloc_flags != 0 { return g_ext_fns[inst.imm].res_fail }
        let nm = g_ext_fns[inst.imm].sym_name
        if nm != null {
            if cstr_eq(nm, "open") || cstr_eq(nm, "socket") { return 1 } // <0
            if cstr_eq(nm, "fopen") || cstr_eq(nm, "CreateFileA") { return 0 } // null
        }
    }
    return 0
}

fn ma_call_res_arg(inst: *IRInst) -> i64 {
    if inst.op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt {
        return g_funcs[inst.imm].res_arg
    }
    if inst.op == IROp.CallExtern && inst.imm >= 0 && inst.imm < g_ext_fn_cnt {
        return g_ext_fns[inst.imm].res_arg
    }
    return 0
}

// Resolve explicit + built-in libc/POSIX/Win32 FFI memory contracts (up to 8 per call)
fn ma_get_call_contracts(inst: *IRInst, out_k: *i64, out_p: *i64, out_l: *i64) -> i64 {
    var cnt: i64 = 0
    if inst.op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt {
        let cs = g_funcs[inst.imm].contract_start
        let cc = g_funcs[inst.imm].contract_cnt
        var i: i64 = 0
        while i < cc && cnt < 8 {
            out_k[cnt] = g_mem_contracts[cs + i].kind
            out_p[cnt] = g_mem_contracts[cs + i].ptr_arg
            out_l[cnt] = g_mem_contracts[cs + i].len_arg
            cnt += 1
            i += 1
        }
        return cnt
    }
    if inst.op == IROp.CallExtern && inst.imm >= 0 && inst.imm < g_ext_fn_cnt {
        let ef = &g_ext_fns[inst.imm]
        if ef.contract_cnt > 0 {
            var i: i64 = 0
            while i < ef.contract_cnt && cnt < 8 {
                out_k[cnt] = g_mem_contracts[ef.contract_start + i].kind
                out_p[cnt] = g_mem_contracts[ef.contract_start + i].ptr_arg
                out_l[cnt] = g_mem_contracts[ef.contract_start + i].len_arg
                cnt += 1
                i += 1
            }
            return cnt
        }
        let nm = ef.sym_name
        if nm != null {
            if cstr_eq(nm, "memcpy") || cstr_eq(nm, "memmove") {
                out_k[0] = MC_WRITES; out_p[0] = 0; out_l[0] = 2
                out_k[1] = MC_READS;  out_p[1] = 1; out_l[1] = 2
                out_k[2] = MC_NONNULL; out_p[2] = 0; out_l[2] = -1
                out_k[3] = MC_NONNULL; out_p[3] = 1; out_l[3] = -1
                return 4
            }
            if cstr_eq(nm, "memset") {
                out_k[0] = MC_WRITES; out_p[0] = 0; out_l[0] = 2
                out_k[1] = MC_NONNULL; out_p[1] = 0; out_l[1] = -1
                return 2
            }
            if cstr_eq(nm, "memcmp") {
                out_k[0] = MC_READS; out_p[0] = 0; out_l[0] = 2
                out_k[1] = MC_READS; out_p[1] = 1; out_l[1] = 2
                return 2
            }
            if cstr_eq(nm, "strcpy") {
                out_k[0] = MC_WRITES_CSTR; out_p[0] = 0; out_l[0] = 1
                out_k[1] = MC_READS_CSTR;  out_p[1] = 1; out_l[1] = -1
                out_k[2] = MC_NONNULL;     out_p[2] = 0; out_l[2] = -1
                return 3
            }
            if cstr_eq(nm, "strncpy") {
                out_k[0] = MC_WRITES; out_p[0] = 0; out_l[0] = 2
                out_k[1] = MC_READS;  out_p[1] = 1; out_l[1] = 2
                return 2
            }
            if cstr_eq(nm, "strlen") || cstr_eq(nm, "puts") || cstr_eq(nm, "strdup") {
                out_k[0] = MC_READS_CSTR; out_p[0] = 0; out_l[0] = -1
                out_k[1] = MC_NONNULL;    out_p[1] = 0; out_l[1] = -1
                return 2
            }
            if cstr_eq(nm, "read") || cstr_eq(nm, "recv") {
                out_k[0] = MC_WRITES; out_p[0] = 1; out_l[0] = 2
                return 1
            }
            if cstr_eq(nm, "write") || cstr_eq(nm, "send") {
                out_k[0] = MC_READS; out_p[0] = 1; out_l[0] = 2
                return 1
            }
        }
    }
    return 0
}

// Resolve effective static AllocRole including interprocedural summaries (static auditor ONLY)
fn audit_eff_call_role(inst: *IRInst, out_arg: *i64, out_may: *i64) -> i64 {
    out_may[0] = 0
    let explicit = audit_call_role(inst, out_arg)
    if explicit != AllocRole.None { return explicit }
    if inst.op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt {
        let cfi = inst.imm
        if (g_funcs[cfi].alloc_flags & MF_REGION_ALLOC) != 0 {
            return AllocRole.Alloc
        }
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

// Summarize one function `fi` given current summary tables; returns 1 if `fi`'s summary changed
fn audit_summarize_one(fi: i64, in_scc_id: *i64, cur_scc: i64) -> i64 {
    if g_funcs[fi].defined == 0 || g_funcs[fi].is_runtime_fn != 0 { return 0 }
    if g_funcs[fi].alloc_role != AllocRole.None || (g_funcs[fi].alloc_flags & (MF_REGION_INIT | MF_REGION_ALLOC | MF_REGION_RESET | MF_REGION_DESTROY)) != 0 {
        return 0
    }
    let fn_p = g_funcs[fi].name_ptr
    let fn_l = g_funcs[fi].name_len
    if str_eq_cstr(fn_p, fn_l, "heap_alloc_slow") || str_eq_cstr(fn_p, fn_l, "heap_slab_grow") ||
       str_eq_cstr(fn_p, fn_l, "heap_quarantine_flush") || str_eq_cstr(fn_p, fn_l, "heap_large_q_push") ||
       str_eq_cstr(fn_p, fn_l, "heap_mmap_raw") || str_eq_cstr(fn_p, fn_l, "heap_free_large") ||
       str_eq_cstr(fn_p, fn_l, "arena_q_push") || str_eq_cstr(fn_p, fn_l, "arena_unmap") ||
       str_eq_cstr(fn_p, fn_l, "sys_mmap") || str_eq_cstr(fn_p, fn_l, "sys_munmap") {
        return 0
    }
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    if cnt <= 0 { return 0 }
    let vc     = g_funcs[fi].vreg_count
    let sstart = g_funcs[fi].slot_start
    let scnt   = g_funcs[fi].slot_count
    ma_ensure_vreg_cap(vc)
    ma_ensure_slot_cap(scnt)

    // Reuse scratch buffers:
    //   vreg_aid = 1 if fresh alloc, vreg_loc = param_idx (-1 if none), vreg_is_lea = 1 if LeaLocal
    //   vreg_off_val = field byte offset from param ptr (-1 if not direct param+off)
    //   vreg_rlo = domain hash (cast to i64) of fresh alloc, vreg_rhi = field_load param_idx (-1 if not loaded from param field)
    //   vreg_cval = field_load byte offset
    var v: i64 = 0
    while v < vc {
        g_ma_vreg_aid[v] = 0
        g_ma_vreg_loc[v] = -1
        g_ma_vreg_is_lea[v] = 0
        g_ma_vreg_off_val[v] = 0
        g_ma_vreg_rlo[v] = 0
        g_ma_vreg_rhi[v] = -1
        g_ma_vreg_cval[v] = 0
        g_ma_is_zero[v] = 0
        g_ma_cmp_v[v] = -1
        g_ma_cmp_eq[v] = 0
        v += 1
    }
    var s: i64 = 0
    while s < scnt {
        g_ma_cur_said[s] = 0
        g_ma_cur_soff_val[s] = 0
        g_ma_cur_rlo[s] = 0
        g_ma_cur_rhi[s] = -1
        g_ma_cur_scval[s] = 0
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
    var ret_dom: u64 = 0 as u64
    var ret_zero: i64 = 1
    var saw_non_null_br: i64 = 0
    var peff: [8]i64
    var pdom: [8]u64
    var p_blk_h: [8]i64
    var p_saw_fr: [8]i64
    var p_saw_scc: [8]i64
    var p_bad_ret: [8]i64
    var p_esc: [8]i64
    var pi0: i64 = 0
    while pi0 < MA_MAX_PEFF_ARGS {
        peff[pi0] = 0; pdom[pi0] = 0 as u64
        p_blk_h[pi0] = 0; p_saw_fr[pi0] = 0; p_saw_scc[pi0] = 0; p_bad_ret[pi0] = 0
        p_esc[pi0] = 1
        pi0 += 1
    }
    var ps0: i64 = 0
    while ps0 < scnt {
        let sl0 = &g_all_slots[sstart + ps0]
        if sl0.is_param != 0 && type_is_ptr(sl0.type_id) && sl0.addr_taken == 0 &&
           sl0.param_idx >= 0 && sl0.param_idx < MA_MAX_PEFF_ARGS {
            p_esc[sl0.param_idx] = 0
        }
        ps0 += 1
    }

    var fe_param: [4]i64
    var fe_off: [4]i64
    var fe_kind: [4]i64
    var fe_dom: [4]u64
    var fe_cnt: i64 = 0

    var acnt: i64 = 0
    var k: i64 = 0
    while k < cnt {
        let inst = &g_ir[start + k]
        let op = inst.op
        if op == IROp.Label {
            var pb0: i64 = 0
            while pb0 < MA_MAX_PEFF_ARGS { p_blk_h[pb0] = 0; pb0 += 1 }
        } else if op == IROp.BrZ || op == IROp.BrNZ {
            // Recognize `if param == null { return }` null-guard so recursive destructors stay MUST_FREE!
            var is_null_ret_guard: bool = false
            if inst.a >= 0 && g_ma_cmp_v[inst.a] >= 0 && g_ma_vreg_loc[g_ma_cmp_v[inst.a]] >= 0 {
                // Check if fallthrough is just `Ret` (or `ConstI; Ret`)
                if k + 1 < cnt && (g_ir[start + k + 1].op == IROp.Ret ||
                   (k + 2 < cnt && g_ir[start + k + 1].op == IROp.ConstI && g_ir[start + k + 2].op == IROp.Ret)) {
                    is_null_ret_guard = true
                }
            }
            if !is_null_ret_guard { saw_non_null_br = 1 }
        } else if op == IROp.Eq || op == IROp.Ne {
            if inst.dst >= 0 && inst.a >= 0 && inst.b >= 0 {
                if g_ma_is_zero[inst.b] != 0 { g_ma_cmp_v[inst.dst] = inst.a; g_ma_cmp_eq[inst.dst] = (op == IROp.Eq) as i64 }
                else if g_ma_is_zero[inst.a] != 0 { g_ma_cmp_v[inst.dst] = inst.b; g_ma_cmp_eq[inst.dst] = (op == IROp.Eq) as i64 }
            }
        } else if op == IROp.ConstI {
            if inst.dst >= 0 && inst.imm == 0 { g_ma_is_zero[inst.dst] = 1 }
            if inst.dst >= 0 { g_ma_vreg_cval[inst.dst] = inst.imm }
        } else if op == IROp.LeaLocal {
            if inst.dst >= 0 { g_ma_vreg_is_lea[inst.dst] = 1 }
            if inst.imm >= 0 && inst.imm < scnt {
                let lsl = &g_all_slots[sstart + inst.imm]
                if lsl.is_param != 0 && lsl.param_idx >= 0 && lsl.param_idx < MA_MAX_PEFF_ARGS {
                    p_esc[lsl.param_idx] = 1
                }
            }
        } else if op == IROp.SlotLoad {
            if inst.dst >= 0 && inst.imm >= 0 && inst.imm < scnt {
                let d = inst.dst
                g_ma_vreg_aid[d]     = g_ma_cur_said[inst.imm]
                g_ma_vreg_loc[d]     = g_ma_cur_sloc[inst.imm]
                g_ma_vreg_off_val[d] = g_ma_cur_soff_val[inst.imm]
                g_ma_vreg_rlo[d]     = g_ma_cur_rlo[inst.imm]
                g_ma_vreg_rhi[d]     = g_ma_cur_rhi[inst.imm]
                g_ma_vreg_cval[d]    = g_ma_cur_scval[inst.imm]
            }
        } else if op == IROp.SlotStore {
            if inst.imm >= 0 && inst.imm < scnt && inst.a >= 0 {
                let av = inst.a
                g_ma_cur_said[inst.imm]     = g_ma_vreg_aid[av]
                g_ma_cur_sloc[inst.imm]     = g_ma_vreg_loc[av]
                g_ma_cur_soff_val[inst.imm] = g_ma_vreg_off_val[av]
                g_ma_cur_rlo[inst.imm]      = g_ma_vreg_rlo[av]
                g_ma_cur_rhi[inst.imm]      = g_ma_vreg_rhi[av]
                g_ma_cur_scval[inst.imm]    = g_ma_vreg_cval[av]
            }
        } else if op == IROp.Mov || op == IROp.Cast {
            if inst.dst >= 0 && inst.a >= 0 {
                let d = inst.dst; let av = inst.a
                if op == IROp.Cast && type_is_int(inst.tid) && g_ma_vreg_loc[av] >= 0 && g_ma_vreg_loc[av] < MA_MAX_PEFF_ARGS {
                    p_esc[g_ma_vreg_loc[av]] = 1
                }
                g_ma_vreg_aid[d]     = g_ma_vreg_aid[av]
                g_ma_vreg_loc[d]     = g_ma_vreg_loc[av]
                g_ma_vreg_is_lea[d]  = g_ma_vreg_is_lea[av]
                g_ma_vreg_off_val[d] = g_ma_vreg_off_val[av]
                g_ma_vreg_rlo[d]     = g_ma_vreg_rlo[av]
                g_ma_vreg_rhi[d]     = g_ma_vreg_rhi[av]
                g_ma_vreg_cval[d]    = g_ma_vreg_cval[av]
            }
        } else if op == IROp.Add || op == IROp.Sub {
            if inst.dst >= 0 && inst.a >= 0 {
                let d = inst.dst
                g_ma_vreg_is_lea[d] = g_ma_vreg_is_lea[inst.a]
                if g_ma_vreg_loc[inst.a] >= 0 {
                    let pi = g_ma_vreg_loc[inst.a]
                    if g_ma_vreg_off_val[inst.a] >= 0 && inst.b >= 0 && op == IROp.Add &&
                       g_ma_vreg_cval[inst.b] >= 0 && g_ma_vreg_cval[inst.b] < 256 {
                        g_ma_vreg_loc[d] = pi
                        g_ma_vreg_off_val[d] = g_ma_vreg_off_val[inst.a] + g_ma_vreg_cval[inst.b]
                    } else {
                        g_ma_vreg_loc[d] = pi
                        g_ma_vreg_off_val[d] = -1
                    }
                }
                if g_ma_vreg_rhi[inst.a] >= 0 {
                    // Pointer arithmetic on field loaded from param struct -> field use!
                    let fp = g_ma_vreg_rhi[inst.a]
                    let fo = g_ma_vreg_cval[inst.a]
                    g_ma_vreg_rhi[d] = fp
                    g_ma_vreg_cval[d] = fo
                }
            }
        } else if op == IROp.Load || op == IROp.LoadIdx {
            if inst.dst >= 0 && inst.a >= 0 {
                let d = inst.dst
                if g_ma_vreg_loc[inst.a] >= 0 && g_ma_vreg_off_val[inst.a] >= 0 && type_is_ptr(inst.tid) {
                    // Loading pointer field from param struct: `p.data`!
                    g_ma_vreg_rhi[d] = g_ma_vreg_loc[inst.a]
                    g_ma_vreg_cval[d] = g_ma_vreg_off_val[inst.a] + inst.imm
                } else if g_ma_vreg_rhi[inst.a] >= 0 {
                    // Dereferencing pointer loaded from param struct field -> FEFF_USE
                    let fp = g_ma_vreg_rhi[inst.a]
                    let fo = g_ma_vreg_cval[inst.a]
                    var found: bool = false
                    var fi2: i64 = 0
                    while fi2 < fe_cnt { if fe_param[fi2] == fp && fe_off[fi2] == fo { found = true; break }; fi2 += 1 }
                    if !found && fe_cnt < MA_MAX_FEFF {
                        fe_param[fe_cnt] = fp; fe_off[fe_cnt] = fo; fe_kind[fe_cnt] = MA_FEFF_USE; fe_dom[fe_cnt] = 0 as u64
                        fe_cnt += 1
                    }
                }
            }
        } else if op == IROp.Store || op == IROp.StoreIdx {
            var val_v = inst.b
            if op == IROp.StoreIdx { val_v = inst.sret }
            if inst.a >= 0 && g_ma_vreg_rhi[inst.a] >= 0 {
                // Storing through pointer loaded from param struct field -> FEFF_USE
                let fp = g_ma_vreg_rhi[inst.a]
                let fo = g_ma_vreg_cval[inst.a]
                var found: bool = false
                var fi2: i64 = 0
                while fi2 < fe_cnt { if fe_param[fi2] == fp && fe_off[fi2] == fo { found = true; break }; fi2 += 1 }
                if !found && fe_cnt < MA_MAX_FEFF {
                    fe_param[fe_cnt] = fp; fe_off[fe_cnt] = fo; fe_kind[fe_cnt] = MA_FEFF_USE; fe_dom[fe_cnt] = 0 as u64
                    fe_cnt += 1
                }
            }
            if val_v >= 0 && inst.a >= 0 && g_ma_vreg_is_lea[inst.a] == 0 {
                // Storing fresh allocation into param struct field -> FEFF_ALLOC!
                if g_ma_vreg_aid[val_v] != 0 && g_ma_vreg_loc[inst.a] >= 0 && g_ma_vreg_off_val[inst.a] >= 0 && op == IROp.Store {
                    let fp = g_ma_vreg_loc[inst.a]
                    let fo = g_ma_vreg_off_val[inst.a] + inst.imm
                    let fd = g_ma_vreg_rlo[val_v] as u64
                    var ex: i64 = -1
                    var fi2: i64 = 0
                    while fi2 < fe_cnt { if fe_param[fi2] == fp && fe_off[fi2] == fo { ex = fi2; break }; fi2 += 1 }
                    if ex >= 0 {
                        // Reallocating/overwriting field (e.g. vec_push growing) -> upgrade to USE, not FREE
                        if fe_kind[ex] == MA_FEFF_FREE { fe_kind[ex] = MA_FEFF_USE }
                        else if fe_kind[ex] != MA_FEFF_USE { fe_kind[ex] = MA_FEFF_ALLOC; fe_dom[ex] = fd }
                    } else if fe_cnt < MA_MAX_FEFF {
                        fe_param[fe_cnt] = fp; fe_off[fe_cnt] = fo; fe_kind[fe_cnt] = MA_FEFF_ALLOC; fe_dom[fe_cnt] = fd
                        fe_cnt += 1
                    }
                }
                let pi = g_ma_vreg_loc[val_v]
                if pi >= 0 && pi < MA_MAX_PEFF_ARGS {
                    p_esc[pi] = 1
                    if g_ma_vreg_off_val[val_v] == 0 {
                        peff[pi] = peff[pi] | MA_PEFF_CONSUME
                    }
                }
            } else if val_v >= 0 {
                let pi = g_ma_vreg_loc[val_v]
                if pi >= 0 && pi < MA_MAX_PEFF_ARGS { p_esc[pi] = 1 }
            }
        } else if op == IROp.Arg {
            pass_arg_reserve(acnt + 1)
            g_pass_arg_a[acnt] = inst.a
            acnt += 1
        } else if op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall {
            var rarg: i64 = 0
            var rmay: i64 = 0
            let role = audit_eff_call_role(inst, &rarg, &rmay)
            // Apply multi-param effects from callee summary (or explicit @free/@consume/@realloc)
            if op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt && g_funcs[inst.imm].alloc_role == AllocRole.None {
                let cfi = inst.imm
                var cp: i64 = 0
                while cp < acnt && cp < MA_MAX_PEFF_ARGS {
                    let eff = g_ma_sum_peff[cfi * MA_MAX_PEFF_ARGS + cp]
                    let cdom = g_ma_sum_pdom[cfi * MA_MAX_PEFF_ARGS + cp]
                    if eff != 0 {
                        let av = g_pass_arg_a[cp]
                        if av >= 0 {
                            let pi = g_ma_vreg_loc[av]
                            if pi >= 0 && pi < MA_MAX_PEFF_ARGS && g_ma_vreg_off_val[av] == 0 {
                                if (eff & MA_PEFF_MUST_FREE) != 0 {
                                    if saw_non_null_br == 0 { peff[pi] = peff[pi] | MA_PEFF_MUST_FREE }
                                    else                    { peff[pi] = peff[pi] | MA_PEFF_MAY_FREE }
                                    p_blk_h[pi] = 1; p_saw_fr[pi] = 1
                                    if cdom != (0 as u64) { pdom[pi] = cdom }
                                } else if (eff & MA_PEFF_MAY_FREE) != 0 {
                                    peff[pi] = peff[pi] | MA_PEFF_MAY_FREE
                                    if cdom != (0 as u64) { pdom[pi] = cdom }
                                } else if (eff & MA_PEFF_CONSUME) != 0 {
                                    peff[pi] = peff[pi] | MA_PEFF_CONSUME
                                }
                            } else if g_ma_vreg_rhi[av] >= 0 && ((eff & (MA_PEFF_MUST_FREE | MA_PEFF_MAY_FREE)) != 0) {
                                let fp = g_ma_vreg_rhi[av]; let fo = g_ma_vreg_cval[av]
                                var ex: i64 = -1
                                var fi2: i64 = 0
                                while fi2 < fe_cnt { if fe_param[fi2] == fp && fe_off[fi2] == fo { ex = fi2; break }; fi2 += 1 }
                                if ex >= 0 {
                                    if fe_kind[ex] == MA_FEFF_USE { fe_kind[ex] = MA_FEFF_FREE; fe_dom[ex] = cdom }
                                } else if fe_cnt < MA_MAX_FEFF {
                                    fe_param[fe_cnt] = fp; fe_off[fe_cnt] = fo; fe_kind[fe_cnt] = MA_FEFF_FREE; fe_dom[fe_cnt] = cdom
                                    fe_cnt += 1
                                }
                            }
                        }
                    }
                    cp += 1
                }
                // Track recursive tail/peer calls within the same SCC passing parameter `pi`
                if in_scc_id[cfi] == cur_scc {
                    var scp: i64 = 0
                    while scp < acnt && scp < MA_MAX_PEFF_ARGS {
                        let sav = g_pass_arg_a[scp]
                        if sav >= 0 && g_ma_vreg_loc[sav] >= 0 && g_ma_vreg_loc[sav] < MA_MAX_PEFF_ARGS && g_ma_vreg_off_val[sav] == 0 {
                            let spi = g_ma_vreg_loc[sav]
                            p_blk_h[spi] = 1
                            p_saw_scc[spi] = 1
                        }
                        scp += 1
                    }
                }
                // Propagate container field effects through wrapper calls (e.g. wrapper calling vec_free(p))
                let cfc = g_ma_sum_feff_cnt[cfi]
                var fj: i64 = 0
                while fj < cfc {
                    let cfp = g_ma_sum_feff_param[cfi * MA_MAX_FEFF + fj]
                    if cfp >= 0 && cfp < acnt {
                        let av = g_pass_arg_a[cfp]
                        if av >= 0 && g_ma_vreg_loc[av] >= 0 && g_ma_vreg_off_val[av] >= 0 {
                            let np = g_ma_vreg_loc[av]
                            let no = g_ma_vreg_off_val[av] + g_ma_sum_feff_off[cfi * MA_MAX_FEFF + fj]
                            let nk = g_ma_sum_feff_kind[cfi * MA_MAX_FEFF + fj]
                            let nd = g_ma_sum_feff_dom[cfi * MA_MAX_FEFF + fj]
                            var ex: i64 = -1
                            var fi2: i64 = 0
                            while fi2 < fe_cnt { if fe_param[fi2] == np && fe_off[fi2] == no { ex = fi2; break }; fi2 += 1 }
                            if ex < 0 && fe_cnt < MA_MAX_FEFF {
                                fe_param[fe_cnt] = np; fe_off[fe_cnt] = no; fe_kind[fe_cnt] = nk; fe_dom[fe_cnt] = nd
                                fe_cnt += 1
                            }
                        }
                    }
                    fj += 1
                }
            }
            if (role == AllocRole.Free || role == AllocRole.Consume || role == AllocRole.Realloc) && rarg >= 0 && rarg < acnt {
                let av = g_pass_arg_a[rarg]
                let cdom = ma_call_domain(inst, rarg)
                if av >= 0 {
                    let pi = g_ma_vreg_loc[av]
                    if pi >= 0 && pi < MA_MAX_PEFF_ARGS && g_ma_vreg_off_val[av] == 0 {
                        if role == AllocRole.Free || role == AllocRole.Realloc {
                            if saw_non_null_br == 0 && rmay == 0 { peff[pi] = peff[pi] | MA_PEFF_MUST_FREE }
                            else                                 { peff[pi] = peff[pi] | MA_PEFF_MAY_FREE }
                            if rmay == 0 { p_blk_h[pi] = 1; p_saw_fr[pi] = 1 }
                            if cdom != (0 as u64) { pdom[pi] = cdom }
                        } else if role == AllocRole.Consume {
                            peff[pi] = peff[pi] | MA_PEFF_CONSUME
                        }
                    } else if g_ma_vreg_rhi[av] >= 0 && role == AllocRole.Free {
                        let fp = g_ma_vreg_rhi[av]; let fo = g_ma_vreg_cval[av]
                        var ex: i64 = -1
                        var fi2: i64 = 0
                        while fi2 < fe_cnt { if fe_param[fi2] == fp && fe_off[fi2] == fo { ex = fi2; break }; fi2 += 1 }
                        if ex >= 0 {
                            if fe_kind[ex] == MA_FEFF_USE { fe_kind[ex] = MA_FEFF_FREE; fe_dom[ex] = cdom }
                        } else if fe_cnt < MA_MAX_FEFF {
                            fe_param[fe_cnt] = fp; fe_off[fe_cnt] = fo; fe_kind[fe_cnt] = MA_FEFF_FREE; fe_dom[fe_cnt] = cdom
                            fe_cnt += 1
                        }
                    } else if g_ma_vreg_rhi[av] >= 0 && role == AllocRole.Realloc {
                        let fp = g_ma_vreg_rhi[av]; let fo = g_ma_vreg_cval[av]
                        var ex: i64 = -1
                        var fi2: i64 = 0
                        while fi2 < fe_cnt { if fe_param[fi2] == fp && fe_off[fi2] == fo { ex = fi2; break }; fi2 += 1 }
                        if ex >= 0 { fe_kind[ex] = MA_FEFF_USE }
                        else if fe_cnt < MA_MAX_FEFF {
                            fe_param[fe_cnt] = fp; fe_off[fe_cnt] = fo; fe_kind[fe_cnt] = MA_FEFF_USE; fe_dom[fe_cnt] = 0 as u64
                            fe_cnt += 1
                        }
                    }
                }
            }
            // Check borrow-only escape across call arguments
            var bci: i64 = 0
            while bci < acnt {
                let bav = g_pass_arg_a[bci]
                if bav >= 0 {
                    let bpi = g_ma_vreg_loc[bav]
                    if bpi >= 0 && bpi < MA_MAX_PEFF_ARGS {
                        var safe_borrow: bool = false
                        if op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt &&
                           g_funcs[inst.imm].defined != 0 && g_funcs[inst.imm].alloc_role == AllocRole.None &&
                           in_scc_id[inst.imm] != cur_scc && bci < MA_MAX_PEFF_ARGS &&
                           g_ma_sum_pborrow[inst.imm * MA_MAX_PEFF_ARGS + bci] != 0 {
                            safe_borrow = true
                        }
                        if !safe_borrow { p_esc[bpi] = 1 }
                    }
                }
                bci += 1
            }
            acnt = 0
            if (role == AllocRole.Alloc || role == AllocRole.Realloc) && inst.dst >= 0 {
                g_ma_vreg_aid[inst.dst] = 1
                g_ma_vreg_rlo[inst.dst] = ma_call_domain(inst, -1) as i64
                if !ma_is_zeroed_alloc(inst) { ret_zero = 0 }
            }
        } else if op == IROp.Ret {
            var rp0: i64 = 0
            while rp0 < MA_MAX_PEFF_ARGS {
                if p_blk_h[rp0] == 0 { p_bad_ret[rp0] = 1 }
                rp0 += 1
            }
            if inst.a >= 0 {
                let rpi = g_ma_vreg_loc[inst.a]
                if rpi >= 0 && rpi < MA_MAX_PEFF_ARGS { p_esc[rpi] = 1 }
            }
            if ret_is_ptr && inst.a >= 0 {
                if g_ma_vreg_aid[inst.a] != 0 {
                    ret_alloc_cnt += 1
                    let rd = g_ma_vreg_rlo[inst.a] as u64
                    if rd != (0 as u64) { ret_dom = rd }
                } else if g_ma_is_zero[inst.a] == 0 {
                    ret_other_cnt += 1
                }
            }
        }
        k += 1
    }

    var changed: i64 = 0
    var new_ret_alloc: i64 = 0
    if ret_is_ptr && ret_alloc_cnt > 0 && ret_other_cnt == 0 { new_ret_alloc = 1 }
    if new_ret_alloc != g_ma_sum_ret_alloc[fi] { g_ma_sum_ret_alloc[fi] = new_ret_alloc; changed = 1 }
    if new_ret_alloc != 0 && ret_dom != g_ma_sum_ret_dom[fi] { g_ma_sum_ret_dom[fi] = ret_dom; changed = 1 }
    if new_ret_alloc != 0 && ret_zero != g_ma_sum_ret_zero[fi] { g_ma_sum_ret_zero[fi] = ret_zero; changed = 1 }

    var first_role: i64 = AllocRole.None
    var first_arg: i64 = 0
    var first_may: i64 = 0
    var pi: i64 = 0
    while pi < MA_MAX_PEFF_ARGS {
        if p_saw_fr[pi] != 0 && p_saw_scc[pi] != 0 && p_bad_ret[pi] == 0 {
            peff[pi] = (peff[pi] & (~MA_PEFF_MAY_FREE)) | MA_PEFF_MUST_FREE
        }
        let idx = fi * MA_MAX_PEFF_ARGS + pi
        if g_mem_mode >= 2 {
            if peff[pi] != 0 { p_esc[pi] = 1 }
            let nb: i64 = (p_esc[pi] == 0) as i64
            if nb != g_ma_sum_pborrow[idx] { g_ma_sum_pborrow[idx] = nb; changed = 1 }
        }
        if peff[pi] != g_ma_sum_peff[idx] { g_ma_sum_peff[idx] = peff[pi]; changed = 1 }
        if pdom[pi] != g_ma_sum_pdom[idx] { g_ma_sum_pdom[idx] = pdom[pi]; changed = 1 }
        if first_role == AllocRole.None && peff[pi] != 0 {
            if (peff[pi] & MA_PEFF_MUST_FREE) != 0      { first_role = AllocRole.Free; first_arg = pi; first_may = 0 }
            else if (peff[pi] & MA_PEFF_MAY_FREE) != 0  { first_role = AllocRole.Free; first_arg = pi; first_may = 1 }
            else if (peff[pi] & MA_PEFF_CONSUME) != 0   { first_role = AllocRole.Consume; first_arg = pi; first_may = 0 }
        }
        pi += 1
    }
    if first_role != g_ma_sum_param_role[fi] || first_arg != g_ma_sum_param_arg[fi] || first_may != g_ma_sum_param_may[fi] {
        g_ma_sum_param_role[fi] = first_role
        g_ma_sum_param_arg[fi]  = first_arg
        g_ma_sum_param_may[fi]  = first_may
        changed = 1
    }
    // Only record container field effects if function does not return an alloc and is not in a recursive SCC
    if new_ret_alloc == 0 && fe_cnt != g_ma_sum_feff_cnt[fi] {
        g_ma_sum_feff_cnt[fi] = fe_cnt
        changed = 1
    }
    if new_ret_alloc == 0 {
        var fj: i64 = 0
        while fj < fe_cnt {
            let fidx = fi * MA_MAX_FEFF + fj
            if g_ma_sum_feff_param[fidx] != fe_param[fj] || g_ma_sum_feff_off[fidx] != fe_off[fj] ||
               g_ma_sum_feff_kind[fidx] != fe_kind[fj] || g_ma_sum_feff_dom[fidx] != fe_dom[fj] {
                g_ma_sum_feff_param[fidx] = fe_param[fj]
                g_ma_sum_feff_off[fidx]   = fe_off[fj]
                g_ma_sum_feff_kind[fidx]  = fe_kind[fj]
                g_ma_sum_feff_dom[fidx]   = fe_dom[fj]
                changed = 1
            }
            fj += 1
        }
    }
    return changed
}

// Interprocedural Tarjan SCC bottom-up multi-effect & container-field summary solver (O(V + E))
fn audit_infer_summaries() {
    let n = g_func_cnt
    if n <= 0 { return }
    ma_ensure_sum_cap(n)
    var fi: i64 = 0
    while fi < n {
        g_ma_sum_ret_alloc[fi] = 0
        g_ma_sum_ret_dom[fi]   = 0 as u64
        g_ma_sum_ret_zero[fi]  = 0
        g_ma_sum_param_role[fi] = AllocRole.None
        g_ma_sum_param_arg[fi]  = 0
        g_ma_sum_param_may[fi]  = 0
        g_ma_sum_feff_cnt[fi]   = 0
        var pi: i64 = 0
        while pi < MA_MAX_PEFF_ARGS {
            g_ma_sum_peff[fi * MA_MAX_PEFF_ARGS + pi] = 0
            g_ma_sum_pdom[fi * MA_MAX_PEFF_ARGS + pi] = 0 as u64
            g_ma_sum_pborrow[fi * MA_MAX_PEFF_ARGS + pi] = 0
            g_ma_sum_pproven[fi * MA_MAX_PEFF_ARGS + pi] = 0
            pi += 1
        }
        g_ma_in_cycle[fi] = 0
        g_ma_cal_cnt[fi] = -1
        g_ma_cal_expected[fi] = 0
        fi += 1
    }
    g_ma_topo_cnt = 0
    g_ma_prog_has_spawn = 0

    // 1. Build direct call-graph CSR adjacency list + pre-scan LeaFn (addr_taken) & thread spawns
    let cg_head = mmap_alloc_buf(n + 1, sizeof(i64)) as *i64
    var edge_cnt: i64 = 0
    fi = 0
    while fi < n {
        cg_head[fi] = edge_cnt
        if g_funcs[fi].defined != 0 && g_funcs[fi].is_runtime_fn == 0 {
            let s = g_funcs[fi].ir_start; let c = g_funcs[fi].ir_count
            var i: i64 = 0
            while i < c {
                let inst = &g_ir[s + i]
                if inst.op == IROp.Call && inst.imm >= 0 && inst.imm < n {
                    edge_cnt += 1
                    g_ma_cal_expected[inst.imm] += 1
                    var sp_e: i64 = 0; var sp_c: i64 = 0; var sp_k: i64 = 0
                    if ma_is_spawn_call(inst, &sp_e, &sp_c, &sp_k) || (ma_call_flags(inst) & MF_THREAD_SPAWN) != 0 {
                        g_ma_prog_has_spawn = 1
                    }
                } else if inst.op == IROp.LeaFn && inst.imm >= 0 && inst.imm < n {
                    g_funcs[inst.imm].addr_taken = 1
                }
                i += 1
            }
        }
        fi += 1
    }
    cg_head[n] = edge_cnt
    var edge_cap = edge_cnt + 1
    let cg_edges = mmap_alloc_buf(edge_cap, sizeof(i64)) as *i64
    var epos: i64 = 0
    fi = 0
    while fi < n {
        if g_funcs[fi].defined != 0 && g_funcs[fi].is_runtime_fn == 0 {
            let s = g_funcs[fi].ir_start; let c = g_funcs[fi].ir_count
            var i: i64 = 0
            while i < c {
                let inst = &g_ir[s + i]
                if inst.op == IROp.Call && inst.imm >= 0 && inst.imm < n {
                    cg_edges[epos] = inst.imm
                    epos += 1
                }
                i += 1
            }
        }
        fi += 1
    }

    // 2. Iterative Tarjan SCC (outputs SCCs directly in reverse topological order: callees BEFORE callers!)
    let disc   = mmap_alloc_buf(n, sizeof(i64)) as *i64
    let low    = mmap_alloc_buf(n, sizeof(i64)) as *i64
    let on_stk = mmap_alloc_buf(n, sizeof(i64)) as *i64
    let tstk   = mmap_alloc_buf(n, sizeof(i64)) as *i64
    let scc_id = mmap_alloc_buf(n, sizeof(i64)) as *i64
    let dfs_u  = mmap_alloc_buf(n + 1, sizeof(i64)) as *i64
    let dfs_ei = mmap_alloc_buf(n + 1, sizeof(i64)) as *i64
    let scc_nodes = mmap_alloc_buf(n, sizeof(i64)) as *i64
    var i0: i64 = 0
    while i0 < n { disc[i0] = -1; scc_id[i0] = -1; i0 += 1 }

    var timer: i64 = 0
    var tsp: i64 = 0
    var cur_scc: i64 = 0
    var root: i64 = 0
    while root < n {
        if disc[root] >= 0 { root += 1; continue }
        var dsp: i64 = 0
        disc[root] = timer; low[root] = timer; timer += 1
        tstk[tsp] = root; tsp += 1; on_stk[root] = 1
        dfs_u[0] = root; dfs_ei[0] = cg_head[root]; dsp = 1

        while dsp > 0 {
            let u = dfs_u[dsp - 1]
            let ei = dfs_ei[dsp - 1]
            if ei < cg_head[u + 1] {
                dfs_ei[dsp - 1] = ei + 1
                let w = cg_edges[ei]
                if disc[w] < 0 {
                    disc[w] = timer; low[w] = timer; timer += 1
                    tstk[tsp] = w; tsp += 1; on_stk[w] = 1
                    dfs_u[dsp] = w; dfs_ei[dsp] = cg_head[w]; dsp += 1
                } else if on_stk[w] != 0 {
                    if disc[w] < low[u] { low[u] = disc[w] }
                }
            } else {
                dsp -= 1
                if dsp > 0 {
                    let par = dfs_u[dsp - 1]
                    if low[u] < low[par] { low[par] = low[u] }
                }
                if low[u] == disc[u] {
                    // Pop one complete SCC and solve it immediately (all callees outside SCC are already solved!)
                    var sc_cnt: i64 = 0
                    while true {
                        tsp -= 1
                        let w = tstk[tsp]
                        on_stk[w] = 0
                        scc_id[w] = cur_scc
                        scc_nodes[sc_cnt] = w
                        sc_cnt += 1
                        if w == u { break }
                    }
                    var max_it: i64 = 1
                    var is_cyc: i64 = 0
                    if sc_cnt > 1 {
                        is_cyc = 1
                        max_it = sc_cnt + 2
                        if max_it > 8 { max_it = 8 }
                    } else {
                        // Self-recursive function: run up to 3 fixpoint passes
                        var se = cg_head[u]
                        while se < cg_head[u + 1] {
                            if cg_edges[se] == u { max_it = 3; is_cyc = 1; break }
                            se += 1
                        }
                    }
                    var si0: i64 = 0
                    while si0 < sc_cnt {
                        let wn = scc_nodes[si0]
                        g_ma_in_cycle[wn] = is_cyc
                        g_ma_topo_order[g_ma_topo_cnt] = wn
                        g_ma_topo_cnt += 1
                        si0 += 1
                    }
                    var it: i64 = 0
                    while it < max_it {
                        var chg: i64 = 0
                        var si: i64 = 0
                        while si < sc_cnt {
                            chg += audit_summarize_one(scc_nodes[si], scc_id, cur_scc)
                            si += 1
                        }
                        if chg == 0 { break }
                        it += 1
                    }
                    cur_scc += 1
                }
            }
        }
        root += 1
    }

    sys_munmap(cg_head as *u8, (n + 1) * sizeof(i64))
    sys_munmap(cg_edges as *u8, edge_cap * sizeof(i64))
    sys_munmap(disc as *u8, n * sizeof(i64))
    sys_munmap(low as *u8, n * sizeof(i64))
    sys_munmap(on_stk as *u8, n * sizeof(i64))
    sys_munmap(tstk as *u8, n * sizeof(i64))
    sys_munmap(scc_id as *u8, n * sizeof(i64))
    sys_munmap(dfs_u as *u8, (n + 1) * sizeof(i64))
    sys_munmap(dfs_ei as *u8, (n + 1) * sizeof(i64))
    sys_munmap(scc_nodes as *u8, n * sizeof(i64))
}

// Compute effective state of a pointer vreg (prefers handle state from slot if known; 256-bit AidSet)
fn ma_vreg_eff_st(v: i64, aid_cnt: i64) -> i64 {
    let vst = g_ma_vreg_st[v]
    if vst != MA_NONE { return vst }
    let nw = ma_mask_words(aid_cnt)
    if ma_mask_nonzero(g_ma_vreg_mask, v, nw) {
        var st: i64 = MA_NONE
        var lim = aid_cnt
        if lim > 255 { lim = 255 }
        var a: i64 = 0
        while a < lim {
            if ma_mask_has_bit(g_ma_vreg_mask, v, a) {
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
    let nw = ma_mask_words(aid_cnt)
    if ma_mask_nonzero(g_ma_vreg_mask, v, nw) {
        var lim = aid_cnt
        if lim > 255 { lim = 255 }
        var a: i64 = 0
        while a < lim {
            if ma_mask_has_bit(g_ma_vreg_mask, v, a) && g_ma_aid_free_line[a] > 0 {
                return g_ma_aid_free_line[a]
            }
            a += 1
        }
    }
    return 0
}

fn ma_mark_aid_escaped(aid: i64, mask_arr: *u64, mask_idx: i64, aid_cnt: i64) {
    if aid >= 0 && aid < aid_cnt { g_ma_aid_escaped[aid] = 1 }
    let nw = ma_mask_words(aid_cnt)
    if mask_arr != null && ma_mask_nonzero(mask_arr, mask_idx, nw) {
        var lim = aid_cnt
        if lim > 255 { lim = 255 }
        var ma: i64 = 0
        while ma < lim {
            if ma_mask_has_bit(mask_arr, mask_idx, ma) {
                g_ma_aid_escaped[ma] = 1
            }
            ma += 1
        }
    }
}

// --- Field-Sensitive Heap & Aggregate Field Graph Helpers ---
fn ma_hf_find(hf_cnt: i64, kind: i64, id: i64, off: i64) -> i64 {
    var hi: i64 = 0
    while hi < hf_cnt {
        if g_ma_hf_kind[hi] == kind && g_ma_hf_id[hi] == id && g_ma_hf_off[hi] == off {
            return hi
        }
        hi += 1
    }
    return -1
}

fn ma_hf_find_or_add(hf_cnt_p: *i64, kind: i64, id: i64, off: i64, blk_cnt: i64) -> i64 {
    let cur = hf_cnt_p[0]
    let ex = ma_hf_find(cur, kind, id, off)
    if ex >= 0 { return ex }
    if cur >= MA_HF_STRIDE { return -1 }
    if cur == 0 {
        ma_ensure_in_hf_cap(blk_cnt * MA_HF_STRIDE)
    }
    let hi = cur
    hf_cnt_p[0] = cur + 1
    g_ma_hf_kind[hi] = kind
    g_ma_hf_id[hi] = id
    g_ma_hf_off[hi] = off
    g_ma_cur_hf_aid[hi] = -1
    ma_mask_zero(&g_ma_cur_hf_mask[0], hi)
    g_ma_cur_hf_st[hi] = MA_NONE
    g_ma_cur_hf_null[hi] = MA_NULL_NONE
    g_ma_cur_hf_off_st[hi] = MA_OFF_ZERO
    g_ma_cur_hf_off_val[hi] = 0
    var b: i64 = 0
    while b < blk_cnt {
        let idx = b * MA_HF_STRIDE + hi
        g_ma_in_hf_aid[idx] = -1
        ma_mask_zero(g_ma_in_hf_mask, idx)
        g_ma_in_hf_st[idx] = MA_NONE
        g_ma_in_hf_null[idx] = MA_NULL_NONE
        g_ma_in_hf_off_st[idx] = MA_OFF_ZERO
        g_ma_in_hf_off_val[idx] = 0
        b += 1
    }
    return hi
}

fn ma_resolve_obj_key(addr_v: i64, disp: i64, aid_cnt: i64, out_kind: *i64, out_id: *i64, out_off: *i64) -> bool {
    if addr_v < 0 { return false }
    let ost = g_ma_vreg_off_st[addr_v]
    if ost == MA_OFF_MAYBE { return false }
    let ov = g_ma_vreg_off_val[addr_v]
    if ost == MA_OFF_NONZERO && ov == 0 { return false }
    let eff_off = ov + disp
    if g_ma_vreg_is_lea[addr_v] != 0 && g_ma_vreg_sslot[addr_v] >= 0 {
        out_kind[0] = MA_HF_LOCAL
        out_id[0] = g_ma_vreg_sslot[addr_v]
        out_off[0] = eff_off
        return true
    }
    let aid = g_ma_vreg_aid[addr_v]
    let nw = ma_mask_words(aid_cnt)
    if aid >= 0 && aid < aid_cnt && (!ma_mask_nonzero(g_ma_vreg_mask, addr_v, nw) || ma_mask_is_singleton(g_ma_vreg_mask, addr_v, aid, nw)) {
        out_kind[0] = MA_HF_HEAP
        out_id[0] = aid
        out_off[0] = eff_off
        return true
    }
    if (g_ma_vreg_loc[addr_v] & MA_LOC_PARAM_PTR) != 0 && g_ma_vreg_sslot[addr_v] >= 0 {
        out_kind[0] = MA_HF_PARAM
        out_id[0] = g_ma_vreg_sslot[addr_v]
        out_off[0] = eff_off
        return true
    }
    return false
}

// Transitively mark allocations stored inside object `(kind, id)` as escaped (and optionally MA_OTHER)
fn ma_escape_obj_fields(hf_cnt: i64, kind: i64, id: i64, aid_cnt: i64, mark_other: bool, depth: i64) {
    if hf_cnt <= 0 || depth >= 4 { return }
    let nw = ma_mask_words(aid_cnt)
    var hi: i64 = 0
    while hi < hf_cnt {
        if g_ma_hf_kind[hi] == kind && g_ma_hf_id[hi] == id {
            let ca = g_ma_cur_hf_aid[hi]
            let has_m = ma_mask_nonzero(&g_ma_cur_hf_mask[0], hi, nw)
            if ca >= 0 || has_m {
                ma_mark_aid_escaped(ca, &g_ma_cur_hf_mask[0], hi, aid_cnt)
                if mark_other {
                    if ca >= 0 && ca < aid_cnt {
                        if g_ma_cur_st[ca] != MA_FREED { g_ma_cur_st[ca] = MA_OTHER }
                        g_ma_cur_init_any[ca] = 1
                        g_ma_cur_init_may[ca] = ~(0 as u64)
                        ma_escape_obj_fields(hf_cnt, MA_HF_HEAP, ca, aid_cnt, true, depth + 1)
                    }
                    if has_m {
                        var lim = aid_cnt
                        if lim > 255 { lim = 255 }
                        var ma: i64 = 0
                        while ma < lim {
                            if ma_mask_has_bit(&g_ma_cur_hf_mask[0], hi, ma) {
                                if g_ma_cur_st[ma] != MA_FREED { g_ma_cur_st[ma] = MA_OTHER }
                                g_ma_cur_init_any[ma] = 1
                                g_ma_cur_init_may[ma] = ~(0 as u64)
                                ma_escape_obj_fields(hf_cnt, MA_HF_HEAP, ma, aid_cnt, true, depth + 1)
                            }
                            ma += 1
                        }
                    }
                }
            }
        }
        hi += 1
    }
}

fn ma_init_chunk_shift(sz: i64) -> i64 {
    if sz <= 64    { return 0 }
    if sz <= 128   { return 1 }
    if sz <= 256   { return 2 }
    if sz <= 512   { return 3 }
    if sz <= 1024  { return 4 }
    if sz <= 2048  { return 5 }
    if sz <= 4096  { return 6 }
    if sz <= 8192  { return 7 }
    if sz <= 16384 { return 8 }
    if sz <= 32768 { return 9 }
    if sz <= 65536 { return 10 }
    return 0
}

fn ma_init_bits_for(asz: i64, off: i64, w: i64) -> u64 {
    if off < 0 || w <= 0 || asz > 65536 { return 0 as u64 }
    let sh = ma_init_chunk_shift(asz)
    if sh == 0 {
        if off + w <= 64 { return ma_byte_mask(off, w) }
        return 0 as u64
    }
    let unit = 1 << sh
    if (off & (unit - 1)) != 0 || w < unit || (w & (unit - 1)) != 0 { return 0 as u64 }
    let coff = off >> sh
    let cw   = w >> sh
    if coff + cw <= 64 { return ma_byte_mask(coff, cw) }
    return 0 as u64
}

fn ma_init_may_bits_for(asz: i64, off: i64, w: i64) -> u64 {
    if off < 0 || w <= 0 || asz <= 0 || asz > 65536 { return 0 as u64 }
    let sh = ma_init_chunk_shift(asz)
    let c0 = off >> sh
    let c1 = (off + w - 1) >> sh
    if c0 >= 64 { return 0 as u64 }
    var ce = c1
    if ce > 63 { ce = 63 }
    return ma_byte_mask(c0, ce - c0 + 1)
}

// Iterative Reverse Post-Order (RPO) over CFG starting from block 0
fn ma_compute_rpo(blk_cnt: i64) -> i64 {
    ma_ensure_blk_cap(blk_cnt * 2 + 4)
    var b: i64 = 0
    while b < blk_cnt {
        g_ma_dfs_vis[b] = 0
        g_ma_rpo_pos[b] = blk_cnt
        b += 1
    }
    var sp: i64 = 0
    var post_cnt: i64 = 0
    // Stack encodes (blk << 1) | state (0 = enter, 1 = post-exit)
    g_ma_dfs_stk[0] = 0
    sp = 1
    g_ma_dfs_vis[0] = 1
    while sp > 0 {
        sp -= 1
        let item = g_ma_dfs_stk[sp]
        let u = item >> 1
        let st = item & 1
        if st == 1 {
            g_ma_rpo[post_cnt] = u
            post_cnt += 1
            continue
        }
        // Push post-exit then unvisited children (succ1 then succ0 so succ0 visited first)
        g_ma_dfs_stk[sp] = (u << 1) | 1
        sp += 1
        let s1 = g_ma_succ1[u]
        if s1 >= 0 && s1 < blk_cnt && g_ma_dfs_vis[s1] == 0 {
            g_ma_dfs_vis[s1] = 1
            g_ma_dfs_stk[sp] = s1 << 1
            sp += 1
        }
        let s0 = g_ma_succ0[u]
        if s0 >= 0 && s0 < blk_cnt && g_ma_dfs_vis[s0] == 0 {
            g_ma_dfs_vis[s0] = 1
            g_ma_dfs_stk[sp] = s0 << 1
            sp += 1
        }
    }
    // Reverse postorder in place -> RPO
    var lo: i64 = 0
    var hi: i64 = post_cnt - 1
    while lo < hi {
        let tmp = g_ma_rpo[lo]
        g_ma_rpo[lo] = g_ma_rpo[hi]
        g_ma_rpo[hi] = tmp
        lo += 1
        hi -= 1
    }
    var k: i64 = 0
    while k < post_cnt {
        g_ma_rpo_pos[g_ma_rpo[k]] = k
        k += 1
    }
    return post_cnt
}

// Refine integer slot intervals & symbolic upper-bound (lt_slot) along a branch condition `av <op> bv`
fn ma_refine_cmp_branch(cmp_op: i64, av: i64, bv: i64,
                        rlo: *i64, rhi: *i64, rlt_s: *i64, rlt_o: *i64, scnt: i64) {
    if cmp_op == 0 || av < 0 || bv < 0 { return }
    var sa: i64 = -1
    var a_add: i64 = 0
    if g_ma_vreg_is_lea[av] == 0 { sa = g_ma_vreg_sslot[av] }
    if sa < 0 && g_ma_vreg_req_s[av] >= 0 && g_ma_vreg_req_sc[av] == 1 {
        sa = g_ma_vreg_req_s[av]
        a_add = g_ma_vreg_req_a[av]
    }
    var sb: i64 = -1
    var b_add: i64 = 0
    if g_ma_vreg_is_lea[bv] == 0 { sb = g_ma_vreg_sslot[bv] }
    if sb < 0 && g_ma_vreg_req_s[bv] >= 0 && g_ma_vreg_req_sc[bv] == 1 {
        sb = g_ma_vreg_req_s[bv]
        b_add = g_ma_vreg_req_a[bv]
    }
    let a_lo = g_ma_vreg_rlo[av]
    let a_hi = g_ma_vreg_rhi[av]
    let b_lo = g_ma_vreg_rlo[bv]
    let b_hi = g_ma_vreg_rhi[bv]

    if cmp_op == IROp.SLt {
        if sa >= 0 && sa < scnt {
            if b_hi < MA_INF_HI {
                let nh = ma_clamp_rng(b_hi - 1 - a_add)
                if nh < rhi[sa] { rhi[sa] = nh }
            }
            if sb >= 0 && sb < scnt && sb != sa { rlt_s[sa] = sb; rlt_o[sa] = b_add - a_add }
        }
        if sb >= 0 && sb < scnt {
            if a_lo > MA_INF_LO {
                let nl = ma_clamp_rng(a_lo + 1 - b_add)
                if nl > rlo[sb] { rlo[sb] = nl }
            }
        }
    } else if cmp_op == IROp.SLe {
        if sa >= 0 && sa < scnt {
            if b_hi < MA_INF_HI {
                let nh = ma_clamp_rng(b_hi - a_add)
                if nh < rhi[sa] { rhi[sa] = nh }
            }
            if sb >= 0 && sb < scnt && sb != sa { rlt_s[sa] = sb; rlt_o[sa] = b_add - a_add + 1 }
        }
        if sb >= 0 && sb < scnt {
            if a_lo > MA_INF_LO {
                let nl = ma_clamp_rng(a_lo - b_add)
                if nl > rlo[sb] { rlo[sb] = nl }
            }
        }
    } else if cmp_op == IROp.SGt {
        if sa >= 0 && sa < scnt {
            if b_lo > MA_INF_LO {
                let nl = ma_clamp_rng(b_lo + 1 - a_add)
                if nl > rlo[sa] { rlo[sa] = nl }
            }
        }
        if sb >= 0 && sb < scnt {
            if a_hi < MA_INF_HI {
                let nh = ma_clamp_rng(a_hi - 1 - b_add)
                if nh < rhi[sb] { rhi[sb] = nh }
            }
            if sa >= 0 && sa < scnt && sa != sb { rlt_s[sb] = sa; rlt_o[sb] = a_add - b_add }
        }
    } else if cmp_op == IROp.SGe {
        if sa >= 0 && sa < scnt {
            if b_lo > MA_INF_LO {
                let nl = ma_clamp_rng(b_lo - a_add)
                if nl > rlo[sa] { rlo[sa] = nl }
            }
        }
        if sb >= 0 && sb < scnt {
            if a_hi < MA_INF_HI {
                let nh = ma_clamp_rng(a_hi - b_add)
                if nh < rhi[sb] { rhi[sb] = nh }
            }
            if sa >= 0 && sa < scnt && sa != sb { rlt_s[sb] = sa; rlt_o[sb] = a_add - b_add + 1 }
        }
    } else if cmp_op == IROp.ULt {
        if sa >= 0 && sa < scnt && a_add == 0 {
            if b_hi >= 0 && b_hi < MA_INF_HI {
                if rlo[sa] < 0 { rlo[sa] = 0 }
                if b_hi - 1 < rhi[sa] { rhi[sa] = b_hi - 1 }
            }
            if sb >= 0 && sb < scnt && sb != sa && b_add == 0 && b_lo >= 0 {
                if rlo[sa] < 0 { rlo[sa] = 0 }
                rlt_s[sa] = sb; rlt_o[sa] = 0
            }
        }
    } else if cmp_op == IROp.ULe {
        if sa >= 0 && sa < scnt && a_add == 0 {
            if b_hi >= 0 && b_hi < MA_INF_HI {
                if rlo[sa] < 0 { rlo[sa] = 0 }
                if b_hi < rhi[sa] { rhi[sa] = b_hi }
            }
            if sb >= 0 && sb < scnt && sb != sa && b_add == 0 && b_lo >= 0 {
                if rlo[sa] < 0 { rlo[sa] = 0 }
                rlt_s[sa] = sb; rlt_o[sa] = 1
            }
        }
    } else if cmp_op == IROp.Eq {
        if sa >= 0 && sa < scnt && g_ma_vreg_ckn[bv] != 0 {
            let cv = ma_clamp_rng(g_ma_vreg_cval[bv] - a_add)
            rlo[sa] = cv; rhi[sa] = cv
        }
        if sb >= 0 && sb < scnt && g_ma_vreg_ckn[av] != 0 {
            let cv = ma_clamp_rng(g_ma_vreg_cval[av] - b_add)
            rlo[sb] = cv; rhi[sb] = cv
        }
    }
}

// Propagate state from block `src_blk` into successor block `dst_blk`; returns 1 if changed
fn audit_merge_edge(src_blk: i64, dst_blk: i64, aid_cnt: i64, ts_cnt: i64, is_cnt: i64, hf_cnt: i64,
                    cur_st: *i64, cur_said: *i64, cur_smask: *u64,
                    cur_sst: *i64, cur_sloc: *i64, cur_snull: *i64,
                    cur_rlo: *i64, cur_rhi: *i64, cur_rlt_s: *i64, cur_rlt_o: *i64,
                    cur_hf_st: *i64) -> i64 {
    if dst_blk < 0 { return 0 }
    var changed: i64 = 0
    let first = (g_ma_reached[dst_blk] == 0)
    if first {
        g_ma_reached[dst_blk] = 1
        changed = 1
    }
    let nw = ma_mask_words(aid_cnt)
    let is_widen = !first && (g_ma_rpo_pos[dst_blk] <= g_ma_rpo_pos[src_blk] || g_ma_blk_visits[dst_blk] >= 3)

    let st_base = dst_blk * aid_cnt
    var a: i64 = 0
    while a < aid_cnt {
        let idx = st_base + a
        let old_s = g_ma_in_st[idx]
        var new_s = cur_st[a]
        if !first { new_s = old_s | cur_st[a] }
        if new_s != old_s {
            g_ma_in_st[idx] = new_s
            changed = 1
        }
        // Merge init lattice: must/all intersect (&), may/any union (|)
        let old_im = g_ma_in_init_must[idx]
        var new_im = g_ma_cur_init_must[a]
        if !first { new_im = old_im & g_ma_cur_init_must[a] }
        if new_im != old_im { g_ma_in_init_must[idx] = new_im; changed = 1 }

        let old_iy = g_ma_in_init_may[idx]
        var new_iy = g_ma_cur_init_may[a]
        if !first { new_iy = old_iy | g_ma_cur_init_may[a] }
        if new_iy != old_iy { g_ma_in_init_may[idx] = new_iy; changed = 1 }

        let old_ia = g_ma_in_init_all[idx]
        var new_ia = g_ma_cur_init_all[a]
        if !first { new_ia = old_ia & g_ma_cur_init_all[a] }
        if new_ia != old_ia { g_ma_in_init_all[idx] = new_ia; changed = 1 }

        let old_in = g_ma_in_init_any[idx]
        var new_in = g_ma_cur_init_any[a]
        if !first { new_in = old_in | g_ma_cur_init_any[a] }
        if new_in != old_in { g_ma_in_init_any[idx] = new_in; changed = 1 }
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
            else if old_a == -1 { new_a = cur_said[s] }
            else if new_a == -1 { new_a = old_a }
            else if old_a <= -2 || new_a <= -2 { new_a = -1 }
            else { new_a = old_a }
        }
        if new_a != old_a {
            g_ma_in_said[idx] = new_a
            changed = 1
        }
        if nw > 0 {
            if first {
                ma_mask_copy(g_ma_in_smask, idx, cur_smask, s, nw)
            } else {
                if ma_mask_or_into(g_ma_in_smask, idx, cur_smask, s, nw) != 0 { changed = 1 }
            }
            let old_ss = g_ma_in_sst[idx]
            var new_ss = cur_sst[s]
            if !first { new_ss = old_ss | cur_sst[s] }
            if new_ss != old_ss {
                g_ma_in_sst[idx] = new_ss
                changed = 1
            }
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
        // Merge pointer offset state
        let old_os = g_ma_in_soff_st[idx]
        let old_ov = g_ma_in_soff_val[idx]
        var new_os = g_ma_cur_soff_st[s]
        var new_ov = g_ma_cur_soff_val[s]
        if !first {
            if old_os == MA_OFF_MAYBE || new_os == MA_OFF_MAYBE {
                new_os = MA_OFF_MAYBE
                if is_widen { new_ov = 0 }
                else if old_ov > new_ov { new_ov = old_ov }
            } else if old_os != new_os {
                new_os = MA_OFF_MAYBE
                if !is_widen && old_ov >= 0 && new_ov >= 0 {
                    if old_ov > new_ov { new_ov = old_ov }
                } else {
                    new_ov = 0
                }
            } else if old_os == MA_OFF_NONZERO && old_ov != new_ov {
                new_os = MA_OFF_NONZERO; new_ov = 0
            }
        }
        if new_os != old_os || new_ov != old_ov {
            g_ma_in_soff_st[idx] = new_os
            g_ma_in_soff_val[idx] = new_ov
            changed = 1
        }
        // Merge function-pointer target
        let old_fn = g_ma_in_sfn[idx]
        var new_fn = g_ma_cur_sfn[s]
        if !first {
            if old_fn == new_fn { new_fn = old_fn }
            else if old_fn == -1 { new_fn = new_fn }
            else if new_fn == -1 { new_fn = old_fn }
            else { new_fn = -2 }
        }
        if new_fn != old_fn {
            g_ma_in_sfn[idx] = new_fn
            changed = 1
        }
        ti += 1
    }

    // Merge numeric intervals + symbolic upper-bound constraints (with back-edge widening)
    let r_base = dst_blk * is_cnt
    var ii: i64 = 0
    while ii < is_cnt {
        let s = g_ma_islots[ii]
        let idx = r_base + ii
        let old_lo = g_ma_in_rlo[idx]
        let old_hi = g_ma_in_rhi[idx]
        var new_lo = cur_rlo[s]
        var new_hi = cur_rhi[s]
        if !first {
            if new_lo < old_lo {
                if is_widen { new_lo = MA_INF_LO }
            } else {
                new_lo = old_lo
            }
            if new_hi > old_hi {
                if is_widen { new_hi = MA_INF_HI }
            } else {
                new_hi = old_hi
            }
        }
        if new_lo != old_lo || new_hi != old_hi {
            g_ma_in_rlo[idx] = new_lo
            g_ma_in_rhi[idx] = new_hi
            changed = 1
        }
        let old_ls = g_ma_in_rlt_slot[idx]
        let old_lo2 = g_ma_in_rlt_off[idx]
        var new_ls = cur_rlt_s[s]
        var new_lo2 = cur_rlt_o[s]
        if !first {
            if old_ls == new_ls && old_ls >= 0 {
                if new_lo2 < old_lo2 { new_lo2 = old_lo2 }
                if is_widen && new_lo2 > old_lo2 { new_ls = -1; new_lo2 = 0 }
            } else {
                new_ls = -1; new_lo2 = 0
            }
        }
        if new_ls != old_ls || new_lo2 != old_lo2 {
            g_ma_in_rlt_slot[idx] = new_ls
            g_ma_in_rlt_off[idx] = new_lo2
            changed = 1
        }
        ii += 1
    }

    // Merge active heap-field graph entries
    if hf_cnt > 0 {
        let hf_base = dst_blk * MA_HF_STRIDE
        var hi: i64 = 0
        while hi < hf_cnt {
            let idx = hf_base + hi
            let old_a = g_ma_in_hf_aid[idx]
            var new_a = g_ma_cur_hf_aid[hi]
            if !first {
                if old_a == new_a { new_a = old_a }
                else if old_a < 0 { new_a = new_a }
                else { new_a = old_a }
            }
            if new_a != old_a { g_ma_in_hf_aid[idx] = new_a; changed = 1 }
            if first {
                ma_mask_copy(g_ma_in_hf_mask, idx, &g_ma_cur_hf_mask[0], hi, nw)
            } else {
                if ma_mask_or_into(g_ma_in_hf_mask, idx, &g_ma_cur_hf_mask[0], hi, nw) != 0 { changed = 1 }
            }
            let old_st = g_ma_in_hf_st[idx]
            var new_st = cur_hf_st[hi]
            if !first { new_st = old_st | cur_hf_st[hi] }
            if new_st != old_st { g_ma_in_hf_st[idx] = new_st; changed = 1 }

            let old_n = g_ma_in_hf_null[idx]
            var new_n = g_ma_cur_hf_null[hi]
            if !first { new_n = old_n | g_ma_cur_hf_null[hi] }
            if new_n != old_n { g_ma_in_hf_null[idx] = new_n; changed = 1 }

            let old_os = g_ma_in_hf_off_st[idx]
            let old_ov = g_ma_in_hf_off_val[idx]
            var new_os = g_ma_cur_hf_off_st[hi]
            var new_ov = g_ma_cur_hf_off_val[hi]
            if !first {
                if old_os == MA_OFF_MAYBE || new_os == MA_OFF_MAYBE || old_os != new_os {
                    new_os = MA_OFF_MAYBE; new_ov = 0
                } else if old_os == MA_OFF_NONZERO && old_ov != new_ov {
                    new_os = MA_OFF_NONZERO; new_ov = 0
                }
            }
            if new_os != old_os || new_ov != old_ov {
                g_ma_in_hf_off_st[idx] = new_os
                g_ma_in_hf_off_val[idx] = new_ov
                changed = 1
            }
            hi += 1
        }
    }

    if changed != 0 { g_ma_dirty[dst_blk] = 1 }
    return changed
}

// Check pointer dereference for null, UAF, static/symbolic OOB (heap + stack), & uninit read; returns PRF_* bits
fn ma_check_ptr_deref(fi: i64, ptr_v: i64, disp: i64, acc_width: i64, is_load: bool,
                      aid_cnt: i64, sstart: i64, scnt: i64, line: i64,
                      uaf_def_msg: *u8, uaf_pot_msg: *u8) -> i64 {
    if ptr_v < 0 { return 0 }
    var prf: i64 = 0
    let nst = g_ma_vreg_null[ptr_v]
    if nst == MA_NULL_YES {
        audit_diag(fi, MA_CAT_NULL, true, line, "definite null pointer dereference", 0)
    } else if nst == MA_NULL_NO {
        prf = prf | PRF_NONNULL
    } else if g_mem_warn_unchecked != 0 && nst == MA_NULL_UNCHECKED {
        audit_diag(fi, MA_CAT_UNCHECKED, false, line, "dereferencing allocation without null check", 0)
    }

    let loc = g_ma_vreg_loc[ptr_v]
    let bad_prov = (loc & MA_LOC_PTR_INT_BAD) != 0
    if bad_prov && (loc & MA_LOC_PTR_INT) != 0 {
        audit_diag(fi, MA_CAT_PTR_INT, true, line, "dereferencing pointer with cross-object/corrupted provenance", 0)
    }

    // 1. Stack local LeaLocal bounds verification
    if g_ma_vreg_is_lea[ptr_v] != 0 && g_ma_vreg_sslot[ptr_v] >= 0 && g_ma_vreg_sslot[ptr_v] < scnt && acc_width > 0 {
        let sl_sz = type_sizeof(g_all_slots[sstart + g_ma_vreg_sslot[ptr_v]].type_id)
        if sl_sz > 0 {
            let ost = g_ma_vreg_off_st[ptr_v]
            let ov  = g_ma_vreg_off_val[ptr_v]
            if ost == MA_OFF_ZERO || (ost == MA_OFF_NONZERO && ov != 0) {
                let eff_off = ov + disp
                if eff_off < 0 || eff_off + acc_width > sl_sz {
                    audit_diag(fi, MA_CAT_OOB, true, line, "compile-time stack buffer out-of-bounds access", 0)
                } else if !bad_prov {
                    prf = prf | PRF_LIVE | PRF_INBOUNDS | PRF_SAME_OBJ | PRF_INIT
                }
            } else {
                let eff_lo = ma_rng_add(g_ma_vreg_off_lo[ptr_v], disp)
                let eff_hi = ma_rng_add(g_ma_vreg_off_hi[ptr_v], disp)
                if eff_lo >= sl_sz || (eff_hi < MA_FIN_HI && eff_hi < 0) {
                    audit_diag(fi, MA_CAT_OOB, true, line, "definite stack buffer out-of-bounds access", 0)
                } else if eff_lo >= 0 && eff_hi < MA_FIN_HI && eff_hi + acc_width <= sl_sz {
                    if !bad_prov { prf = prf | PRF_LIVE | PRF_INBOUNDS | PRF_SAME_OBJ | PRF_INIT }
                } else if (eff_hi < MA_FIN_HI && eff_hi + acc_width > sl_sz) || (eff_lo > MA_FIN_LO && eff_lo < 0) {
                    audit_diag(fi, MA_CAT_OOB, false, line, "potential stack buffer out-of-bounds access", 0)
                }
            }
        }
        return prf
    }

    // 2. Heap allocation lifecycle, bounds (constant + symbolic), & definite initialization check
    let aid = g_ma_vreg_aid[ptr_v]
    let nw = ma_mask_words(aid_cnt)
    let has_m = ma_mask_nonzero(g_ma_vreg_mask, ptr_v, nw)
    if aid >= 0 || has_m {
        let st = ma_vreg_eff_st(ptr_v, aid_cnt)
        if st == MA_FREED {
            audit_diag(fi, MA_CAT_UAF, true, line, uaf_def_msg, ma_vreg_ref_free_line(ptr_v, aid_cnt))
            if aid >= 0 && aid < aid_cnt { g_ma_aid_bad_deref[aid] = 1 }
        } else if (st & MA_FREED) != 0 {
            audit_diag(fi, MA_CAT_UAF, false, line, uaf_pot_msg, ma_vreg_ref_free_line(ptr_v, aid_cnt))
            if aid >= 0 && aid < aid_cnt { g_ma_aid_bad_deref[aid] = 1 }
        } else if st == MA_ALIVE && aid >= 0 && aid < aid_cnt &&
                  (!has_m || ma_mask_is_singleton(g_ma_vreg_mask, ptr_v, aid, nw)) {
            let is_param_aid = (g_ma_aid_from_param[aid] >= 0)
            let ost = g_ma_vreg_off_st[ptr_v]
            let ov  = g_ma_vreg_off_val[ptr_v]
            var proven_oob_ok: bool = false
            var exact_off: i64 = -1

            if acc_width > 0 {
                // Case A: Exact constant offset + known constant allocation size
                if g_ma_aid_size_kn[aid] != 0 && (ost == MA_OFF_ZERO || (ost == MA_OFF_NONZERO && ov != 0)) {
                    let eff_off = ov + disp
                    exact_off = eff_off
                    let asz = g_ma_aid_size_val[aid]
                    if eff_off < 0 || eff_off + acc_width > asz {
                        if !is_param_aid {
                            audit_diag(fi, MA_CAT_OOB, true, line, "compile-time heap buffer out-of-bounds access", g_ma_aid_alloc_line[aid])
                        }
                        g_ma_aid_bad_deref[aid] = 1
                    } else {
                        proven_oob_ok = true
                    }
                } else {
                    // Case B: Dynamic concrete interval against constant allocation size
                    let eff_lo = ma_rng_add(g_ma_vreg_off_lo[ptr_v], disp)
                    let eff_hi = ma_rng_add(g_ma_vreg_off_hi[ptr_v], disp)
                    if g_ma_aid_size_kn[aid] != 0 {
                        let asz = g_ma_aid_size_val[aid]
                        if eff_lo >= asz || (eff_lo > MA_INF_LO && eff_lo + acc_width > asz) || (eff_hi < MA_FIN_HI && eff_hi < 0) {
                            if !is_param_aid {
                                audit_diag(fi, MA_CAT_OOB, true, line, "definite dynamic heap buffer out-of-bounds access", g_ma_aid_alloc_line[aid])
                            }
                            g_ma_aid_bad_deref[aid] = 1
                        } else if eff_lo >= 0 && eff_hi < MA_FIN_HI && eff_hi + acc_width <= asz {
                            proven_oob_ok = true
                        } else if (eff_hi < MA_FIN_HI && eff_hi >= asz) || (eff_lo > MA_FIN_LO && eff_lo < 0) ||
                                  (ost == MA_OFF_MAYBE && ov > 0 && ov + disp >= asz) {
                            if !is_param_aid {
                                audit_diag(fi, MA_CAT_OOB, false, line, "potential dynamic heap buffer out-of-bounds access", g_ma_aid_alloc_line[aid])
                            }
                            g_ma_aid_bad_deref[aid] = 1
                        } else {
                            g_ma_aid_bad_deref[aid] = 1
                        }
                    }
                    // Case C: Symbolic relational bound against symbolic alloc size (slot * scale + add)
                    let sz_s  = g_ma_aid_sz_slot[aid]
                    let sz_sc = g_ma_aid_sz_scale[aid]
                    let sz_ad = g_ma_aid_sz_add[aid]
                    if !proven_oob_ok && sz_s >= 0 && sz_sc > 0 {
                        // Exact symbolic index `p[n]` on `alloc(n * sc + ad)`
                        if g_ma_vreg_off_req_s[ptr_v] == sz_s && g_ma_vreg_off_req_sc[ptr_v] == sz_sc {
                            let eq_add = g_ma_vreg_off_req_a[ptr_v] + disp
                            if eq_add >= sz_ad {
                                if !is_param_aid {
                                    audit_diag(fi, MA_CAT_OOB, true, line, "definite symbolic heap buffer out-of-bounds access", g_ma_aid_alloc_line[aid])
                                }
                                g_ma_aid_bad_deref[aid] = 1
                            } else if eff_lo >= 0 && eq_add + acc_width <= sz_ad {
                                proven_oob_ok = true
                            }
                        } else if g_ma_vreg_off_rlt_s[ptr_v] == sz_s && g_ma_vreg_off_rlt_sc[ptr_v] == sz_sc {
                            // Scaled relational bound: off <= (slot + rlt_o - 1) * sc + disp
                            let ro = g_ma_vreg_off_rlt_o[ptr_v]
                            let max_extra = (ro - 1) * sz_sc + disp + acc_width
                            if eff_lo >= 0 && max_extra <= sz_ad {
                                proven_oob_ok = true
                            } else if max_extra > sz_ad {
                                if !is_param_aid {
                                    audit_diag(fi, MA_CAT_OOB, false, line, "potential symbolic off-by-one heap buffer out-of-bounds access", g_ma_aid_alloc_line[aid])
                                }
                                g_ma_aid_bad_deref[aid] = 1
                            }
                        }
                    }
                }
            }

            if proven_oob_ok && !bad_prov {
                prf = prf | PRF_LIVE | PRF_INBOUNDS | PRF_SAME_OBJ
                if !is_load {
                    if g_ma_cur_init_all[aid] != 0 || g_ma_aid_raw_uninit[aid] == 0 {
                        prf = prf | PRF_INIT
                    }
                }
            } else {
                g_ma_aid_bad_deref[aid] = 1
            }

            // Definite initialization verification on reads from raw uninitialized heap allocations
            if is_load && acc_width > 0 {
                if g_ma_cur_init_all[aid] != 0 {
                    prf = prf | PRF_INIT
                } else if g_ma_aid_raw_uninit[aid] != 0 {
                    if g_ma_cur_init_any[aid] == 0 {
                        if !is_param_aid {
                            audit_diag(fi, MA_CAT_UNINIT, true, line, "reading from uninitialized heap allocation", g_ma_aid_alloc_line[aid])
                        }
                        g_ma_aid_uninit_rd[aid] = 1
                    } else if exact_off >= 0 {
                        let asz_i = g_ma_aid_size_val[aid]
                        var need_m: u64 = 0 as u64
                        var may_m: u64 = 0 as u64
                        if g_ma_aid_size_kn[aid] != 0 {
                            need_m = ma_init_bits_for(asz_i, exact_off, acc_width)
                            may_m  = ma_init_may_bits_for(asz_i, exact_off, acc_width)
                        } else if exact_off + acc_width <= 64 {
                            need_m = ma_byte_mask(exact_off, acc_width)
                            may_m  = need_m
                        }
                        if need_m != (0 as u64) && (g_ma_cur_init_must[aid] & need_m) == need_m {
                            prf = prf | PRF_INIT
                        } else if !is_param_aid && (g_ma_cur_init_any[aid] & 2) == 0 && may_m != (0 as u64) && g_ma_aid_size_kn[aid] != 0 && asz_i <= 65536 {
                            if (g_ma_cur_init_may[aid] & may_m) == (0 as u64) ||
                               (asz_i <= 64 && (g_ma_cur_init_may[aid] & may_m) != may_m) {
                                audit_diag(fi, MA_CAT_UNINIT, true, line, "reading uninitialized field/bytes of heap allocation", g_ma_aid_alloc_line[aid])
                            } else if need_m != (0 as u64) {
                                audit_diag(fi, MA_CAT_UNINIT, false, line, "reading potentially uninitialized heap memory on some path", g_ma_aid_alloc_line[aid])
                            }
                            g_ma_aid_uninit_rd[aid] = 1
                        } else {
                            g_ma_aid_uninit_rd[aid] = 1
                        }
                    } else {
                        g_ma_aid_uninit_rd[aid] = 1
                    }
                } else {
                    prf = prf | PRF_INIT
                }
            }
        } else {
            if aid >= 0 && aid < aid_cnt { g_ma_aid_bad_deref[aid] = 1; if is_load { g_ma_aid_uninit_rd[aid] = 1 } }
        }
    }
    return prf
}

// Verify explicit & built-in FFI memory contracts (@reads/@writes/@inout/@reads_cstr/@writes_cstr/@nonnull/@escapes)
fn ma_check_ffi_contracts(fi: i64, inst: *IRInst, acnt: i64, aid_cnt: i64, sstart: i64, scnt: i64, phase: i64) {
    var ck: [8]i64
    var cp: [8]i64
    var cl: [8]i64
    let ccnt = ma_get_call_contracts(inst, &ck[0], &cp[0], &cl[0])
    if ccnt <= 0 { return }
    var all_range_proven: bool = true
    var has_range_contract: bool = false
    var ci: i64 = 0
    while ci < ccnt {
        let kind = ck[ci]
        let pa   = cp[ci]
        let la   = cl[ci]
        if pa >= 0 && pa < acnt {
            let pv = g_pass_arg_a[pa]
            if pv >= 0 {
                let aid = g_ma_vreg_aid[pv]
                let nw = ma_mask_words(aid_cnt)
                let has_m = ma_mask_nonzero(g_ma_vreg_mask, pv, nw)
                if kind == MC_NONNULL {
                    if phase == 1 && g_ma_vreg_null[pv] == MA_NULL_YES {
                        audit_diag(fi, MA_CAT_NULL, true, inst.line, "passing definite null pointer to @nonnull parameter", 0)
                    }
                } else if kind == MC_ESCAPES {
                    if phase == 1 && (g_ma_vreg_loc[pv] & MA_LOC_STACK) != 0 {
                        audit_diag(fi, MA_CAT_ESCAPE, true, inst.line, "passing address of local stack variable to @escapes parameter", 0)
                    }
                } else if kind == MC_READS_CSTR {
                    if phase == 1 && (aid >= 0 || has_m) {
                        let st = ma_vreg_eff_st(pv, aid_cnt)
                        if st == MA_FREED {
                            audit_diag(fi, MA_CAT_UAF, true, inst.line, "definite use-after-free passing freed string to FFI call", ma_vreg_ref_free_line(pv, aid_cnt))
                        }
                    }
                } else if kind == MC_WRITES_CSTR {
                    // e.g. strcpy(dst, src): check src rodata literal length against dst buffer size
                    has_range_contract = true
                    var proved: bool = false
                    if la >= 0 && la < acnt {
                        let sv = g_pass_arg_a[la]
                        if sv >= 0 && g_ma_vreg_ro_len[sv] >= 0 {
                            let need_b = g_ma_vreg_ro_len[sv] + 1
                            var avail: i64 = -1
                            if aid >= 0 && aid < aid_cnt && g_ma_aid_size_kn[aid] != 0 &&
                               (g_ma_vreg_off_st[pv] == MA_OFF_ZERO || (g_ma_vreg_off_st[pv] == MA_OFF_NONZERO && g_ma_vreg_off_val[pv] != 0)) {
                                avail = g_ma_aid_size_val[aid] - g_ma_vreg_off_val[pv]
                            } else if g_ma_vreg_is_lea[pv] != 0 && g_ma_vreg_sslot[pv] >= 0 && g_ma_vreg_sslot[pv] < scnt {
                                avail = type_sizeof(g_all_slots[sstart + g_ma_vreg_sslot[pv]].type_id) - g_ma_vreg_off_val[pv]
                            }
                            if avail >= 0 {
                                if need_b > avail {
                                    if phase == 1 {
                                        audit_diag(fi, MA_CAT_FFI, true, inst.line, "FFI string write overflows destination buffer", 0)
                                    }
                                } else {
                                    proved = true
                                }
                            }
                        }
                    }
                    if !proved { all_range_proven = false }
                    if aid >= 0 && aid < aid_cnt {
                        g_ma_cur_init_any[aid] = g_ma_cur_init_any[aid] | 2
                        g_ma_cur_init_may[aid] = ~(0 as u64)
                    }
                } else if kind == MC_READS || kind == MC_WRITES || kind == MC_INOUT {
                    has_range_contract = true
                    var proved: bool = false
                    var live_ok: bool = true
                    if aid >= 0 || has_m {
                        let st = ma_vreg_eff_st(pv, aid_cnt)
                        if st == MA_FREED {
                            live_ok = false
                            if phase == 1 {
                                audit_diag(fi, MA_CAT_UAF, true, inst.line, "definite use-after-free in FFI memory operation", ma_vreg_ref_free_line(pv, aid_cnt))
                            }
                        } else if (st & MA_FREED) != 0 {
                            live_ok = false
                        }
                    }
                    // Determine available buffer bytes & requested length bounds
                    var avail: i64 = -1
                    var off_ok: bool = (g_ma_vreg_off_st[pv] == MA_OFF_ZERO || (g_ma_vreg_off_st[pv] == MA_OFF_NONZERO && g_ma_vreg_off_val[pv] != 0))
                    var off_v: i64 = g_ma_vreg_off_val[pv]
                    if off_ok && aid >= 0 && aid < aid_cnt && g_ma_aid_size_kn[aid] != 0 && (!has_m || ma_mask_is_singleton(g_ma_vreg_mask, pv, aid, nw)) {
                        avail = g_ma_aid_size_val[aid] - off_v
                    } else if off_ok && g_ma_vreg_is_lea[pv] != 0 && g_ma_vreg_sslot[pv] >= 0 && g_ma_vreg_sslot[pv] < scnt {
                        avail = type_sizeof(g_all_slots[sstart + g_ma_vreg_sslot[pv]].type_id) - off_v
                    }
                    var len_lo: i64 = MA_INF_LO
                    var len_hi: i64 = MA_INF_HI
                    var lv: i64 = -1
                    if la >= 0 && la < acnt {
                        lv = g_pass_arg_a[la]
                        if lv >= 0 {
                            len_lo = g_ma_vreg_rlo[lv]
                            len_hi = g_ma_vreg_rhi[lv]
                        }
                    }
                    if avail >= 0 {
                        if off_v < 0 || len_lo > avail || (len_hi < MA_FIN_HI && len_hi < 0) {
                            if phase == 1 {
                                audit_diag(fi, MA_CAT_FFI, true, inst.line, "FFI buffer access exceeds allocation bounds", 0)
                            }
                            if aid >= 0 && aid < aid_cnt { g_ma_aid_bad_deref[aid] = 1 }
                        } else if live_ok && off_v >= 0 && len_lo >= 0 && len_hi < MA_FIN_HI && len_hi <= avail {
                            proved = true
                        }
                    } else if live_ok && lv >= 0 && aid >= 0 && aid < aid_cnt && off_v == 0 &&
                              g_ma_aid_sz_slot[aid] >= 0 && g_ma_aid_sz_scale[aid] == 1 && g_ma_aid_sz_add[aid] >= 0 {
                        if g_ma_vreg_req_s[lv] == g_ma_aid_sz_slot[aid] && g_ma_vreg_req_sc[lv] == 1 &&
                           g_ma_vreg_req_a[lv] <= g_ma_aid_sz_add[aid] && len_lo >= 0 {
                            proved = true
                        } else if g_ma_vreg_rlt_s[lv] == g_ma_aid_sz_slot[aid] && g_ma_vreg_rlt_sc[lv] == 1 &&
                                  g_ma_vreg_rlt_o[lv] <= g_ma_aid_sz_add[aid] + 1 && len_lo >= 0 {
                            proved = true
                        }
                    }
                    if (kind == MC_READS || kind == MC_INOUT) && aid >= 0 && aid < aid_cnt {
                        if g_ma_cur_init_all[aid] == 0 && g_ma_aid_raw_uninit[aid] != 0 {
                            if g_ma_cur_init_any[aid] == 0 {
                                if phase == 1 {
                                    audit_diag(fi, MA_CAT_UNINIT, true, inst.line, "reading uninitialized heap buffer in FFI call", g_ma_aid_alloc_line[aid])
                                }
                                g_ma_aid_uninit_rd[aid] = 1
                            }
                            proved = false
                        }
                    }
                    if (kind == MC_WRITES || kind == MC_INOUT) && aid >= 0 && aid < aid_cnt {
                        if g_ma_cur_init_all[aid] == 0 && g_ma_aid_raw_uninit[aid] != 0 {
                            proved = false
                        }
                        g_ma_cur_init_any[aid] = g_ma_cur_init_any[aid] | 2
                        g_ma_cur_init_may[aid] = ~(0 as u64)
                        if off_ok && off_v == 0 && g_ma_aid_size_kn[aid] != 0 && len_lo >= g_ma_aid_size_val[aid] {
                            g_ma_cur_init_all[aid] = 1
                            g_ma_cur_init_must[aid] = ~(0 as u64)
                            g_ma_aid_full_init[aid] = 1
                        }
                    }
                    if !proved { all_range_proven = false }
                }
            }
        }
        ci += 1
    }
    if phase == 1 && has_range_contract && all_range_proven {
        inst.proof = inst.proof | PRF_INBOUNDS | PRF_LIVE
    }
}

// Dedicated RPO CFG linear typestate verifier for non-memory resources (FDs, sockets, threads) & locks.
// Zero cost on functions without resource/lock calls (bypassed via has_res_or_lock == false).
fn audit_fn_resources_and_locks(fi: i64, blk_cnt: i64, rpo_cnt: i64, sstart: i64, scnt: i64) {
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    let vc    = g_funcs[fi].vreg_count
    let fn_fl = g_funcs[fi].alloc_flags
    let is_lock_acq_fn = (fn_fl & (MF_LOCK_ACQ | MF_LOCK_TRY)) != 0
    let is_lock_rel_fn = (fn_fl & MF_LOCK_REL) != 0

    // 1. Pre-scan IR for resource acquisitions (up to MA_MAX_RES)
    var res_cnt: i64 = 0
    var res_kind: [32]u64
    var res_fail: [32]i64
    var res_line: [32]i64
    var res_acq_ir: [32]i64
    var res_rel_ir: [32]i64
    var res_rel_cnt: [32]i64
    var res_bad: [32]i64
    var res_esc: [32]i64
    var res_is_thr: [32]i64

    var k: i64 = 0
    while k < cnt {
        g_ma_inst_aid[k] = -1
        g_ma_free_inst_aid[k] = -1
        let inst = &g_ir[start + k]
        if inst.op == IROp.Call || inst.op == IROp.CallExtern {
            let fl = ma_call_flags(inst)
            if (fl & (MF_RES_ACQUIRE | MF_THREAD_SPAWN)) != 0 && res_cnt < MA_MAX_RES {
                let r = res_cnt
                res_cnt += 1
                g_ma_inst_aid[k] = r
                res_kind[r]    = ma_call_res_kind(inst)
                res_fail[r]    = ma_call_res_fail(inst)
                res_line[r]    = inst.line
                res_acq_ir[r]  = k
                res_rel_ir[r]  = -1
                res_rel_cnt[r] = 0
                res_bad[r]     = 0
                res_esc[r]     = 0
                res_is_thr[r]  = ((fl & MF_THREAD_SPAWN) != 0) as i64
                if res_is_thr[r] != 0 { res_fail[r] = 2 }
            }
        }
        k += 1
    }

    // Lock object table (up to MA_MAX_LOCKS distinct lock keys per function)
    var lck_cnt: i64 = 0
    var lck_kind: [16]i64
    var lck_id: [16]i64
    var lck_off: [16]i64
    var lck_line: [16]i64
    var lck_bad: [16]i64
    var lck_acq_ir: [16]i64
    var lck_rel_ir: [16]i64

    // Per-block dataflow tables (allocated only for functions with resources/locks!)
    let in_res = mmap_alloc_buf(blk_cnt * MA_MAX_RES, sizeof(i64)) as *i64
    let in_lck = mmap_alloc_buf(blk_cnt * MA_MAX_LOCKS, sizeof(i64)) as *i64
    let in_srid = mmap_alloc_buf(blk_cnt * (scnt + 1), sizeof(i64)) as *i64
    let cur_srid = mmap_alloc_buf(scnt + 1, sizeof(i64)) as *i64
    let v_rid = mmap_alloc_buf(vc + 1, sizeof(i64)) as *i64
    let v_key_k = mmap_alloc_buf(vc + 1, sizeof(i64)) as *i64
    let v_key_id = mmap_alloc_buf(vc + 1, sizeof(i64)) as *i64
    let v_key_off = mmap_alloc_buf(vc + 1, sizeof(i64)) as *i64
    let v_ckn = mmap_alloc_buf(vc + 1, sizeof(i64)) as *i64
    let v_cval = mmap_alloc_buf(vc + 1, sizeof(i64)) as *i64
    let v_cmp_rid = mmap_alloc_buf(vc + 1, sizeof(i64)) as *i64
    let v_cmp_ok_t = mmap_alloc_buf(vc + 1, sizeof(i64)) as *i64 // 1 if true branch means OPEN/HELD
    let v_cmp_lck = mmap_alloc_buf(vc + 1, sizeof(i64)) as *i64
    let v_cmp_lrd = mmap_alloc_buf(vc + 1, sizeof(i64)) as *i64
    let s_key_k = mmap_alloc_buf(scnt + 1, sizeof(i64)) as *i64
    let s_key_id = mmap_alloc_buf(scnt + 1, sizeof(i64)) as *i64
    let s_key_off = mmap_alloc_buf(scnt + 1, sizeof(i64)) as *i64

    var b: i64 = 0
    while b < blk_cnt {
        g_ma_reached[b] = 0
        g_ma_dirty[b] = 0
        var r0: i64 = 0
        while r0 < MA_MAX_RES { in_res[b * MA_MAX_RES + r0] = MA_RES_NONE; r0 += 1 }
        var l0: i64 = 0
        while l0 < MA_MAX_LOCKS { in_lck[b * MA_MAX_LOCKS + l0] = MA_LK_UNHELD; l0 += 1 }
        var s0: i64 = 0
        while s0 < scnt { in_srid[b * (scnt + 1) + s0] = -1; s0 += 1 }
        b += 1
    }
    g_ma_reached[0] = 1
    g_ma_dirty[0] = 1
    var r0: i64 = 0
    while r0 < res_cnt { in_res[r0] = MA_RES_OTHER; r0 += 1 }

    var cur_res: [32]i64
    var alt_res: [32]i64
    var cur_lck: [16]i64
    var alt_lck: [16]i64

    var s_init: i64 = 0
    while s_init < scnt {
        let sl = &g_all_slots[sstart + s_init]
        if sl.is_param != 0 && type_is_ptr(sl.type_id) {
            s_key_k[s_init] = MA_HF_PARAM; s_key_id[s_init] = sl.param_idx; s_key_off[s_init] = 0
        } else {
            s_key_k[s_init] = 0; s_key_id[s_init] = -1; s_key_off[s_init] = 0
        }
        s_init += 1
    }

    var phase: i64 = 0
    while phase < 2 {
        var max_it: i64 = blk_cnt * 4 + 16
        if max_it > 64 { max_it = 64 }
        if phase == 1 { max_it = 1 }
        var it: i64 = 0
        while it < max_it {
            var any_chg: i64 = 0
            var ri: i64 = 0
            while ri < rpo_cnt {
                b = g_ma_rpo[ri]
                if g_ma_reached[b] == 0 { ri += 1; continue }
                if phase == 0 {
                    if g_ma_dirty[b] == 0 { ri += 1; continue }
                    g_ma_dirty[b] = 0
                }
                var r: i64 = 0
                while r < res_cnt { cur_res[r] = in_res[b * MA_MAX_RES + r]; r += 1 }
                var l: i64 = 0
                while l < lck_cnt { cur_lck[l] = in_lck[b * MA_MAX_LOCKS + l]; l += 1 }
                var s: i64 = 0
                while s < scnt {
                    cur_srid[s] = in_srid[b * (scnt + 1) + s]
                    s += 1
                }
                var v0: i64 = 0
                while v0 < vc {
                    v_rid[v0] = -1; v_key_k[v0] = 0; v_key_id[v0] = -1; v_key_off[v0] = 0
                    v_ckn[v0] = 0; v_cval[v0] = 0
                    v_cmp_rid[v0] = -1; v_cmp_ok_t[v0] = 0
                    v_cmp_lck[v0] = -1; v_cmp_lrd[v0] = 0
                    v0 += 1
                }

                var acnt: i64 = 0
                k = g_ma_blk_start[b]
                let kend = g_ma_blk_end[b]
                while k < kend {
                    let inst = &g_ir[start + k]
                    let op = inst.op
                    if op == IROp.ConstI && inst.dst >= 0 {
                        v_ckn[inst.dst] = 1; v_cval[inst.dst] = inst.imm
                    } else if op == IROp.LeaLocal && inst.dst >= 0 {
                        v_key_k[inst.dst] = MA_HF_LOCAL; v_key_id[inst.dst] = inst.imm; v_key_off[inst.dst] = 0
                        if inst.imm >= 0 && inst.imm < scnt && cur_srid[inst.imm] >= 0 {
                            v_rid[inst.dst] = cur_srid[inst.imm]
                        }
                    } else if op == IROp.LeaGlobal && inst.dst >= 0 {
                        v_key_k[inst.dst] = MA_HF_GLOBAL; v_key_id[inst.dst] = inst.imm; v_key_off[inst.dst] = 0
                    } else if op == IROp.SlotLoad && inst.dst >= 0 && inst.imm >= 0 && inst.imm < scnt {
                        v_rid[inst.dst] = cur_srid[inst.imm]
                        v_key_k[inst.dst] = s_key_k[inst.imm]
                        v_key_id[inst.dst] = s_key_id[inst.imm]
                        v_key_off[inst.dst] = s_key_off[inst.imm]
                    } else if op == IROp.SlotStore && inst.imm >= 0 && inst.imm < scnt && inst.a >= 0 {
                        cur_srid[inst.imm] = v_rid[inst.a]
                        s_key_k[inst.imm] = v_key_k[inst.a]
                        s_key_id[inst.imm] = v_key_id[inst.a]
                        s_key_off[inst.imm] = v_key_off[inst.a]
                    } else if (op == IROp.Mov || op == IROp.Cast) && inst.dst >= 0 && inst.a >= 0 {
                        v_rid[inst.dst] = v_rid[inst.a]
                        v_key_k[inst.dst] = v_key_k[inst.a]
                        v_key_id[inst.dst] = v_key_id[inst.a]
                        v_key_off[inst.dst] = v_key_off[inst.a]
                        v_cmp_rid[inst.dst] = v_cmp_rid[inst.a]
                        v_cmp_ok_t[inst.dst] = v_cmp_ok_t[inst.a]
                        v_cmp_lck[inst.dst] = v_cmp_lck[inst.a]
                        v_cmp_lrd[inst.dst] = v_cmp_lrd[inst.a]
                    } else if op == IROp.Add && inst.dst >= 0 && inst.a >= 0 && inst.b >= 0 {
                        if v_key_k[inst.a] != 0 && v_ckn[inst.b] != 0 {
                            v_key_k[inst.dst] = v_key_k[inst.a]
                            v_key_id[inst.dst] = v_key_id[inst.a]
                            v_key_off[inst.dst] = v_key_off[inst.a] + v_cval[inst.b]
                        }
                    } else if op == IROp.Load && inst.dst >= 0 && inst.a >= 0 {
                        if v_key_k[inst.a] != 0 && type_is_ptr(inst.tid) {
                            // Loading `*Mutex` field from struct param (e.g. `c.lock`): treat field offset as lock key
                            v_key_k[inst.dst] = v_key_k[inst.a]
                            v_key_id[inst.dst] = v_key_id[inst.a]
                            v_key_off[inst.dst] = v_key_off[inst.a] + inst.imm + 10000
                        }
                    } else if op == IROp.Store && inst.a >= 0 && inst.b >= 0 {
                        let srid = v_rid[inst.b]
                        if srid >= 0 && srid < res_cnt {
                            if v_key_k[inst.a] == MA_HF_LOCAL && v_key_id[inst.a] >= 0 && v_key_id[inst.a] < scnt && v_key_off[inst.a] == 0 && inst.imm == 0 {
                                cur_srid[v_key_id[inst.a]] = srid
                            } else {
                                // Stored into heap/global/param/array -> resource escaped to caller/container
                                cur_res[srid] = MA_RES_OTHER
                                res_esc[srid] = 1
                            }
                        }
                    } else if op == IROp.Memcpy && inst.a >= 0 && inst.b >= 0 {
                        var srid = v_rid[inst.b]
                        if srid < 0 && v_key_k[inst.b] == MA_HF_LOCAL && v_key_id[inst.b] >= 0 && v_key_id[inst.b] < scnt {
                            srid = cur_srid[v_key_id[inst.b]]
                        }
                        if srid >= 0 && srid < res_cnt {
                            if v_key_k[inst.a] == MA_HF_LOCAL && v_key_id[inst.a] >= 0 && v_key_id[inst.a] < scnt && v_key_off[inst.a] == 0 {
                                cur_srid[v_key_id[inst.a]] = srid
                            } else {
                                cur_res[srid] = MA_RES_OTHER
                                res_esc[srid] = 1
                            }
                        }
                    } else if op == IROp.LNot && inst.dst >= 0 && inst.a >= 0 {
                        if v_cmp_rid[inst.a] >= 0 {
                            v_cmp_rid[inst.dst] = v_cmp_rid[inst.a]
                            v_cmp_ok_t[inst.dst] = 1 - v_cmp_ok_t[inst.a]
                        }
                        if v_cmp_lck[inst.a] >= 0 {
                            v_cmp_lck[inst.dst] = v_cmp_lck[inst.a]
                            v_cmp_lrd[inst.dst] = v_cmp_lrd[inst.a]
                            v_cmp_ok_t[inst.dst] = 1 - v_cmp_ok_t[inst.a]
                        }
                    } else if (op == IROp.SLt || op == IROp.SGe || op == IROp.Eq || op == IROp.Ne) &&
                              inst.dst >= 0 && inst.a >= 0 && inst.b >= 0 {
                        let ar = v_rid[inst.a]
                        if ar >= 0 && ar < res_cnt && v_ckn[inst.b] != 0 && v_cval[inst.b] == 0 {
                            if res_fail[ar] == 1 && op == IROp.SLt { v_cmp_rid[inst.dst] = ar; v_cmp_ok_t[inst.dst] = 0 }
                            else if res_fail[ar] == 1 && op == IROp.SGe { v_cmp_rid[inst.dst] = ar; v_cmp_ok_t[inst.dst] = 1 }
                            else if res_fail[ar] == 0 && op == IROp.Eq  { v_cmp_rid[inst.dst] = ar; v_cmp_ok_t[inst.dst] = 0 }
                            else if res_fail[ar] == 0 && op == IROp.Ne  { v_cmp_rid[inst.dst] = ar; v_cmp_ok_t[inst.dst] = 1 }
                        }
                    } else if op == IROp.Arg {
                        pass_arg_reserve(acnt + 1)
                        g_pass_arg_a[acnt] = inst.a
                        acnt += 1
                    } else if op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall {
                        let fl = ma_call_flags(inst)
                        let rkind = ma_call_res_kind(inst)
                        let rarg  = ma_call_res_arg(inst)
                        var handled_arg: i64 = -1
                        if (fl & (MF_RES_RELEASE | MF_THREAD_JOIN | MF_THREAD_DETACH)) != 0 && rarg >= 0 && rarg < acnt {
                            handled_arg = rarg
                            let av = g_pass_arg_a[rarg]
                            var rid: i64 = -1
                            if av >= 0 {
                                rid = v_rid[av]
                                if rid < 0 && v_key_k[av] == MA_HF_LOCAL && v_key_id[av] >= 0 && v_key_id[av] < scnt {
                                    rid = cur_srid[v_key_id[av]]
                                }
                            }
                            if rid >= 0 && rid < res_cnt {
                                if rkind != (0 as u64) && res_kind[rid] != (0 as u64) && res_kind[rid] != rkind {
                                    if phase == 1 {
                                        audit_diag(fi, MA_CAT_RESOURCE, true, inst.line, "releasing resource with mismatched handle kind", res_line[rid])
                                    }
                                    res_bad[rid] = 1
                                } else {
                                    let rst = cur_res[rid]
                                    if phase == 1 {
                                        if rst == MA_RES_CLOSED {
                                            audit_diag(fi, MA_CAT_RESOURCE, true, inst.line, "definite double-release of resource handle", res_line[rid])
                                            res_bad[rid] = 1
                                        } else if (rst & MA_RES_CLOSED) != 0 {
                                            audit_diag(fi, MA_CAT_RESOURCE, false, inst.line, "potential double-release of resource handle on some path", res_line[rid])
                                            res_bad[rid] = 1
                                        }
                                        if res_rel_ir[rid] < 0 { res_rel_ir[rid] = k; res_rel_cnt[rid] = 1 }
                                        else if res_rel_ir[rid] != k { res_rel_cnt[rid] += 1 }
                                        g_ma_free_inst_aid[k] = 1000 + rid
                                    }
                                    cur_res[rid] = MA_RES_CLOSED
                                }
                            }
                        } else if (fl & MF_RES_USE) != 0 && rarg >= 0 && rarg < acnt {
                            handled_arg = rarg
                            let av = g_pass_arg_a[rarg]
                            if av >= 0 {
                                let rid = v_rid[av]
                                if rid >= 0 && rid < res_cnt {
                                    if phase == 1 { g_ma_free_inst_aid[k] = 1000 + rid }
                                    if rkind != (0 as u64) && res_kind[rid] != (0 as u64) && res_kind[rid] != rkind {
                                        if phase == 1 {
                                            audit_diag(fi, MA_CAT_RESOURCE, true, inst.line, "using resource with mismatched handle kind", res_line[rid])
                                        }
                                        res_bad[rid] = 1
                                    } else if cur_res[rid] == MA_RES_CLOSED {
                                        if phase == 1 {
                                            audit_diag(fi, MA_CAT_RESOURCE, true, inst.line, "use-after-close of released resource handle", res_line[rid])
                                        }
                                        res_bad[rid] = 1
                                    }
                                }
                            }
                        } else if (fl & (MF_LOCK_ACQ | MF_LOCK_TRY | MF_LOCK_REL)) != 0 && rarg >= 0 && rarg < acnt {
                            handled_arg = rarg
                            let av = g_pass_arg_a[rarg]
                            if av >= 0 && v_key_k[av] != 0 {
                                let kk = v_key_k[av]; let kid = v_key_id[av]; let koff = v_key_off[av]
                                var li: i64 = -1
                                var l2: i64 = 0
                                while l2 < lck_cnt {
                                    if lck_kind[l2] == kk && lck_id[l2] == kid && lck_off[l2] == koff { li = l2; break }
                                    l2 += 1
                                }
                                if li < 0 && lck_cnt < MA_MAX_LOCKS {
                                    li = lck_cnt; lck_cnt += 1
                                    lck_kind[li] = kk; lck_id[li] = kid; lck_off[li] = koff
                                    lck_line[li] = inst.line; lck_bad[li] = 0
                                    lck_acq_ir[li] = -1; lck_rel_ir[li] = -1
                                    cur_lck[li] = MA_LK_UNHELD
                                }
                                if li >= 0 {
                                    let is_rd = (fl & MF_RWLOCK_RD) != 0
                                    let is_wr = (fl & MF_RWLOCK_WR) != 0
                                    let lst = cur_lck[li]
                                    if (fl & MF_LOCK_ACQ) != 0 {
                                        if lst == MA_LK_WR || lst == MA_LK_RD {
                                            if phase == 1 {
                                                audit_diag(fi, MA_CAT_LOCK, true, inst.line, "re-acquiring already held lock (self-deadlock)", lck_line[li])
                                            }
                                            lck_bad[li] = 1
                                        }
                                        if is_rd { cur_lck[li] = MA_LK_RD } else { cur_lck[li] = MA_LK_WR }
                                        lck_line[li] = inst.line
                                        if phase == 1 { lck_acq_ir[li] = k; g_ma_free_inst_aid[k] = li }
                                    } else if (fl & MF_LOCK_TRY) != 0 {
                                        if lst == MA_LK_WR || lst == MA_LK_RD {
                                            if phase == 1 {
                                                audit_diag(fi, MA_CAT_LOCK, true, inst.line, "try-locking already held lock", lck_line[li])
                                            }
                                            lck_bad[li] = 1
                                        }
                                        if inst.dst >= 0 {
                                            v_cmp_lck[inst.dst] = li
                                            v_cmp_lrd[inst.dst] = is_rd as i64
                                            v_cmp_ok_t[inst.dst] = 1
                                        }
                                        if is_rd { cur_lck[li] = MA_LK_UNHELD | MA_LK_RD }
                                        else     { cur_lck[li] = MA_LK_UNHELD | MA_LK_WR }
                                        lck_line[li] = inst.line
                                        if phase == 1 { lck_acq_ir[li] = k; g_ma_free_inst_aid[k] = li }
                                    } else {
                                        // MF_LOCK_REL
                                        if !is_lock_rel_fn {
                                            if lst == MA_LK_UNHELD {
                                                if phase == 1 {
                                                    audit_diag(fi, MA_CAT_LOCK, true, inst.line, "releasing unheld lock", 0)
                                                }
                                                lck_bad[li] = 1
                                            } else if is_rd && lst == MA_LK_WR {
                                                if phase == 1 {
                                                    audit_diag(fi, MA_CAT_LOCK, true, inst.line, "releasing write-locked rwlock with rdunlock", lck_line[li])
                                                }
                                                lck_bad[li] = 1
                                            } else if is_wr && lst == MA_LK_RD {
                                                if phase == 1 {
                                                    audit_diag(fi, MA_CAT_LOCK, true, inst.line, "releasing read-locked rwlock with wrunlock", lck_line[li])
                                                }
                                                lck_bad[li] = 1
                                            }
                                        }
                                        cur_lck[li] = MA_LK_UNHELD
                                        if phase == 1 { lck_rel_ir[li] = k; g_ma_free_inst_aid[k] = li }
                                    }
                                }
                            }
                        } else if op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt &&
                                  str_eq_cstr(g_funcs[inst.imm].name_ptr, g_funcs[inst.imm].name_len, "thread_valid") &&
                                  acnt >= 1 && inst.dst >= 0 {
                            handled_arg = 0
                            let av = g_pass_arg_a[0]
                            var rid: i64 = -1
                            if av >= 0 {
                                rid = v_rid[av]
                                if rid < 0 && v_key_k[av] == MA_HF_LOCAL && v_key_id[av] >= 0 && v_key_id[av] < scnt {
                                    rid = cur_srid[v_key_id[av]]
                                }
                            }
                            if rid >= 0 && rid < res_cnt {
                                v_cmp_rid[inst.dst] = rid
                                v_cmp_ok_t[inst.dst] = 1
                            }
                        }
                        // Unannotated calls receiving a resource escape it conservatively
                        var ai: i64 = 0
                        while ai < acnt {
                            if ai != handled_arg {
                                let av = g_pass_arg_a[ai]
                                if av >= 0 {
                                    var erid = v_rid[av]
                                    if erid < 0 && v_key_k[av] == MA_HF_LOCAL && v_key_id[av] >= 0 && v_key_id[av] < scnt {
                                        erid = cur_srid[v_key_id[av]]
                                    }
                                    if erid >= 0 && erid < res_cnt {
                                        cur_res[erid] = MA_RES_OTHER
                                        res_esc[erid] = 1
                                    }
                                }
                            }
                            ai += 1
                        }
                        acnt = 0
                        // Bind newly acquired resource
                        let nrid = g_ma_inst_aid[k]
                        if nrid >= 0 && nrid < res_cnt {
                            if res_fail[nrid] == 1 || res_fail[nrid] == 0 || res_fail[nrid] == 2 {
                                cur_res[nrid] = MA_RES_OPEN | MA_RES_FAILED
                            } else {
                                cur_res[nrid] = MA_RES_OPEN
                            }
                            if inst.dst >= 0 { v_rid[inst.dst] = nrid }
                            if inst.sret >= 0 {
                                if v_key_k[inst.sret] == MA_HF_LOCAL && v_key_id[inst.sret] >= 0 && v_key_id[inst.sret] < scnt && v_key_off[inst.sret] == 0 {
                                    cur_srid[v_key_id[inst.sret]] = nrid
                                    v_rid[inst.sret] = nrid
                                } else {
                                    // Returned aggregate written directly into array element / heap / struct field -> escaped
                                    cur_res[nrid] = MA_RES_OTHER
                                    res_esc[nrid] = 1
                                }
                            }
                        }
                    } else if op == IROp.Ret {
                        // Returned resource transfers ownership to caller
                        if inst.a >= 0 {
                            var rrid = v_rid[inst.a]
                            if rrid < 0 && v_key_k[inst.a] == MA_HF_LOCAL && v_key_id[inst.a] >= 0 && v_key_id[inst.a] < scnt {
                                rrid = cur_srid[v_key_id[inst.a]]
                            }
                            if rrid >= 0 && rrid < res_cnt {
                                cur_res[rrid] = MA_RES_OTHER
                                res_esc[rrid] = 1
                            }
                        }
                        if phase == 1 {
                            var r2: i64 = 0
                            while r2 < res_cnt {
                                let rst = cur_res[r2]
                                if rst == MA_RES_OPEN || rst == (MA_RES_OPEN | MA_RES_FAILED) {
                                    if res_is_thr[r2] != 0 {
                                        audit_diag(fi, MA_CAT_RESOURCE, true, inst.line, "thread handle leaked without thread_join or thread_detach", res_line[r2])
                                    } else {
                                        audit_diag(fi, MA_CAT_RESOURCE, true, inst.line, "definite resource leak (unclosed handle before return)", res_line[r2])
                                    }
                                    res_bad[r2] = 1
                                } else if (rst & MA_RES_OPEN) != 0 && (rst & MA_RES_OTHER) == 0 {
                                    audit_diag(fi, MA_CAT_RESOURCE, false, inst.line, "potential resource leak on some control-flow path", res_line[r2])
                                    res_bad[r2] = 1
                                }
                                r2 += 1
                            }
                            if !is_lock_acq_fn {
                                var l2: i64 = 0
                                while l2 < lck_cnt {
                                    let lst = cur_lck[l2]
                                    if lst == MA_LK_WR || lst == MA_LK_RD {
                                        audit_diag(fi, MA_CAT_LOCK, true, inst.line, "returning while holding lock (lock leak / deadlock)", lck_line[l2])
                                        lck_bad[l2] = 1
                                    } else if (lst & (MA_LK_WR | MA_LK_RD)) != 0 {
                                        audit_diag(fi, MA_CAT_LOCK, false, inst.line, "potentially returning while holding lock on some path", lck_line[l2])
                                        lck_bad[l2] = 1
                                    }
                                    l2 += 1
                                }
                            }
                        }
                    }
                    k += 1
                }

                // Propagate resource & lock state along outgoing CFG edges (with constant-branch, fail-check & try_lock refinement!)
                if phase == 0 && kend > g_ma_blk_start[b] {
                    let last = &g_ir[start + kend - 1]
                    var skip_e0: bool = false
                    var skip_e1: bool = false
                    if (last.op == IROp.BrZ || last.op == IROp.BrNZ) && last.a >= 0 && v_ckn[last.a] != 0 {
                        let cv = v_cval[last.a]
                        let taken = (last.op == IROp.BrZ && cv == 0) || (last.op == IROp.BrNZ && cv != 0)
                        if taken { skip_e1 = true } else { skip_e0 = true }
                    }
                    var e_i: i64 = 0
                    while e_i < 2 {
                        if (e_i == 0 && skip_e0) || (e_i == 1 && skip_e1) { e_i += 1; continue }
                        var dst = g_ma_succ0[b]
                        if e_i == 1 { dst = g_ma_succ1[b] }
                        if dst >= 0 && dst < blk_cnt {
                            var r2: i64 = 0
                            while r2 < res_cnt { alt_res[r2] = cur_res[r2]; r2 += 1 }
                            var l2: i64 = 0
                            while l2 < lck_cnt { alt_lck[l2] = cur_lck[l2]; l2 += 1 }
                            if (last.op == IROp.BrZ || last.op == IROp.BrNZ) && last.a >= 0 {
                                // Taken edge (e_i==0): BrNZ means cond true, BrZ means cond false
                                let cond_true = ((e_i == 0 && last.op == IROp.BrNZ) || (e_i == 1 && last.op == IROp.BrZ))
                                let cr = v_cmp_rid[last.a]
                                if cr >= 0 && cr < res_cnt {
                                    let is_open_path = (cond_true && v_cmp_ok_t[last.a] != 0) || (!cond_true && v_cmp_ok_t[last.a] == 0)
                                    if is_open_path { alt_res[cr] = MA_RES_OPEN }
                                    else            { alt_res[cr] = MA_RES_FAILED }
                                }
                                let cl = v_cmp_lck[last.a]
                                if cl >= 0 && cl < lck_cnt {
                                    let is_held_path = (cond_true && v_cmp_ok_t[last.a] != 0) || (!cond_true && v_cmp_ok_t[last.a] == 0)
                                    if is_held_path {
                                        if v_cmp_lrd[last.a] != 0 { alt_lck[cl] = MA_LK_RD } else { alt_lck[cl] = MA_LK_WR }
                                    } else {
                                        alt_lck[cl] = MA_LK_UNHELD
                                    }
                                }
                            }
                            let first = (g_ma_reached[dst] == 0)
                            g_ma_reached[dst] = 1
                            var chg: i64 = 0
                            if first { chg = 1 }
                            r2 = 0
                            while r2 < res_cnt {
                                let idx = dst * MA_MAX_RES + r2
                                var nv = alt_res[r2]
                                if !first { nv = in_res[idx] | nv }
                                if nv != in_res[idx] { in_res[idx] = nv; chg = 1 }
                                r2 += 1
                            }
                            l2 = 0
                            while l2 < lck_cnt {
                                let idx = dst * MA_MAX_LOCKS + l2
                                var nv = alt_lck[l2]
                                if !first { nv = in_lck[idx] | nv }
                                if nv != in_lck[idx] { in_lck[idx] = nv; chg = 1 }
                                l2 += 1
                            }
                            var s2: i64 = 0
                            while s2 < scnt {
                                let idx = dst * (scnt + 1) + s2
                                var nv = cur_srid[s2]
                                if !first && in_srid[idx] >= 0 && in_srid[idx] != nv { nv = in_srid[idx] }
                                if nv != in_srid[idx] { in_srid[idx] = nv; chg = 1 }
                                s2 += 1
                            }
                            if chg != 0 { g_ma_dirty[dst] = 1; any_chg = 1 }
                        }
                        e_i += 1
                    }
                }
                ri += 1
            }
            if any_chg == 0 { break }
            it += 1
        }
        phase += 1
    }

    // Stamp PRF_RES_BALANCED uniformly across ALL sites of cleanly balanced, non-escaping resources & locks
    var r3: i64 = 0
    while r3 < res_cnt {
        if res_bad[r3] == 0 && res_esc[r3] == 0 && res_acq_ir[r3] >= 0 && res_rel_ir[r3] >= 0 {
            g_ir[start + res_acq_ir[r3]].proof = g_ir[start + res_acq_ir[r3]].proof | PRF_RES_BALANCED
        }
        r3 += 1
    }
    var ks: i64 = 0
    while ks < cnt {
        let tag = g_ma_free_inst_aid[ks]
        if tag >= 1000 {
            let rid = tag - 1000
            if rid >= 0 && rid < res_cnt && res_bad[rid] == 0 && res_esc[rid] == 0 && res_acq_ir[rid] >= 0 && res_rel_ir[rid] >= 0 {
                g_ir[start + ks].proof = g_ir[start + ks].proof | PRF_RES_BALANCED
            }
        } else if tag >= 0 && tag < lck_cnt {
            if lck_bad[tag] == 0 && lck_acq_ir[tag] >= 0 && lck_rel_ir[tag] >= 0 {
                g_ir[start + ks].proof = g_ir[start + ks].proof | PRF_RES_BALANCED
            }
        }
        ks += 1
    }

    sys_munmap(in_res as *u8, blk_cnt * MA_MAX_RES * sizeof(i64))
    sys_munmap(in_lck as *u8, blk_cnt * MA_MAX_LOCKS * sizeof(i64))
    sys_munmap(in_srid as *u8, blk_cnt * (scnt + 1) * sizeof(i64))
    sys_munmap(cur_srid as *u8, (scnt + 1) * sizeof(i64))
    sys_munmap(v_rid as *u8, (vc + 1) * sizeof(i64))
    sys_munmap(v_key_k as *u8, (vc + 1) * sizeof(i64))
    sys_munmap(v_key_id as *u8, (vc + 1) * sizeof(i64))
    sys_munmap(v_key_off as *u8, (vc + 1) * sizeof(i64))
    sys_munmap(v_ckn as *u8, (vc + 1) * sizeof(i64))
    sys_munmap(v_cval as *u8, (vc + 1) * sizeof(i64))
    sys_munmap(v_cmp_rid as *u8, (vc + 1) * sizeof(i64))
    sys_munmap(v_cmp_ok_t as *u8, (vc + 1) * sizeof(i64))
    sys_munmap(v_cmp_lck as *u8, (vc + 1) * sizeof(i64))
    sys_munmap(v_cmp_lrd as *u8, (vc + 1) * sizeof(i64))
    sys_munmap(s_key_k as *u8, (scnt + 1) * sizeof(i64))
    sys_munmap(s_key_id as *u8, (scnt + 1) * sizeof(i64))
    sys_munmap(s_key_off as *u8, (scnt + 1) * sizeof(i64))
}

@inline(never)
fn ma_init_param_aids(fi: i64, sstart: i64, scnt: i64, aid_cnt_p: *i64, param_aid: *i64) {
    var ps_i: i64 = 0
    while ps_i < scnt {
        let psl = &g_all_slots[sstart + ps_i]
        if psl.is_param != 0 && type_is_ptr(psl.type_id) &&
           psl.param_idx >= 0 && psl.param_idx < MA_MAX_PEFF_ARGS {
            let p = psl.param_idx
            let cidx = fi * MA_MAX_PEFF_ARGS + p
            if g_ma_cal_plive[cidx] != 0 && (g_ma_cal_pmin_sz[cidx] > 0 || g_ma_cal_psz_q[cidx] >= 0) {
                let pa = *aid_cnt_p
                ma_ensure_aid_cap(pa + 1)
                *aid_cnt_p = pa + 1
                param_aid[p] = pa
                g_ma_aid_alloc_line[pa] = 0
                g_ma_aid_free_line[pa] = 0
                g_ma_aid_domain[pa] = 0 as u64
                g_ma_aid_region[pa] = -1
                g_ma_aid_realloc_src[pa] = -1
                ma_mask_zero(g_ma_aid_realloc_smask, pa)
                g_ma_aid_realloc_prev[pa] = MA_NONE
                g_ma_aid_realloc_slot[pa] = -1
                if g_ma_cal_pmin_sz[cidx] > 0 {
                    g_ma_aid_size_kn[pa] = 1
                    g_ma_aid_size_val[pa] = g_ma_cal_pmin_sz[cidx]
                } else {
                    g_ma_aid_size_kn[pa] = 0
                    g_ma_aid_size_val[pa] = 0
                }
                g_ma_aid_sz_slot[pa] = -1
                g_ma_aid_sz_scale[pa] = 0
                g_ma_aid_sz_add[pa] = 0
                let pq = g_ma_cal_psz_q[cidx]
                if pq >= 0 && g_ma_cal_psz_sc[cidx] > 0 {
                    var qs_i: i64 = 0
                    while qs_i < scnt {
                        let qsl = &g_all_slots[sstart + qs_i]
                        if qsl.is_param != 0 && qsl.param_idx == pq {
                            g_ma_aid_sz_slot[pa] = qs_i
                            g_ma_aid_sz_scale[pa] = g_ma_cal_psz_sc[cidx]
                            g_ma_aid_sz_add[pa] = g_ma_cal_psz_ad[cidx]
                            break
                        }
                        qs_i += 1
                    }
                }
                if g_ma_cal_pinit[cidx] != 0 { g_ma_aid_raw_uninit[pa] = 0 }
                else                         { g_ma_aid_raw_uninit[pa] = 1 }
                g_ma_aid_uninit_rd[pa] = 0
                g_ma_aid_full_init[pa] = g_ma_cal_pinit[cidx]
                g_ma_aid_alloc_ir[pa] = -1
                g_ma_aid_free_ir[pa] = -1
                g_ma_aid_free_cnt[pa] = 0
                g_ma_aid_escaped[pa] = 1
                g_ma_aid_bad_deref[pa] = 0
                g_ma_aid_bad_free[pa] = 0
                g_ma_aid_alive_ret[pa] = 0
                g_ma_aid_from_param[pa] = p
                g_ma_aid_bcal_cnt[pa] = 0
            }
        }
        ps_i += 1
    }
}

@inline(never)
fn ma_record_call_facts(cfi: i64, acnt: i64, aid_cnt: i64, sstart: i64, scnt: i64, nw: i64) {
    if g_ma_cal_cnt[cfi] < 0 || acnt != g_funcs[cfi].param_cnt || acnt > MA_MAX_PEFF_ARGS { return }
    let first_c = (g_ma_cal_cnt[cfi] == 0)
    var cp: i64 = 0
    while cp < acnt {
        let cav = g_pass_arg_a[cp]
        let cidx = cfi * MA_MAX_PEFF_ARGS + cp
        var c_nn: i64 = 0
        var c_live: i64 = 0
        var c_asz: i64 = 0
        var c_init: i64 = 0
        var c_lo: i64 = MA_INF_LO
        var c_hi: i64 = MA_INF_HI
        var c_q: i64 = -1
        var c_sc: i64 = 0
        var c_ad: i64 = 0
        if cav >= 0 {
            if g_ma_vreg_null[cav] == MA_NULL_NO { c_nn = 1 }
            if g_ma_vreg_ckn[cav] != 0 {
                c_lo = g_ma_vreg_cval[cav]
                c_hi = g_ma_vreg_cval[cav]
            } else {
                c_lo = g_ma_vreg_rlo[cav]
                c_hi = g_ma_vreg_rhi[cav]
            }
            if g_ma_prog_has_spawn == 0 {
                let cost = g_ma_vreg_off_st[cav]
                let cov  = g_ma_vreg_off_val[cav]
                let caid = g_ma_vreg_aid[cav]
                let chm  = ma_mask_nonzero(g_ma_vreg_mask, cav, nw)
                if g_ma_vreg_is_lea[cav] != 0 && g_ma_vreg_sslot[cav] >= 0 && g_ma_vreg_sslot[cav] < scnt {
                    let ssz = type_sizeof(g_all_slots[sstart + g_ma_vreg_sslot[cav]].type_id)
                    if cost == MA_OFF_ZERO && ssz > 0 {
                        c_live = 1; c_asz = ssz; c_init = 1; c_nn = 1
                    } else if cost == MA_OFF_NONZERO && cov >= 0 && cov <= ssz {
                        c_live = 1; c_asz = ssz - cov; c_init = 1; c_nn = 1
                    }
                } else if caid >= 0 && caid < aid_cnt && ma_vreg_eff_st(cav, aid_cnt) == MA_ALIVE &&
                          (!chm || ma_mask_is_singleton(g_ma_vreg_mask, cav, caid, nw)) {
                    c_live = 1
                    if g_ma_cur_init_all[caid] != 0 || g_ma_aid_raw_uninit[caid] == 0 { c_init = 1 }
                    if g_ma_aid_size_kn[caid] != 0 {
                        let asz_a = g_ma_aid_size_val[caid]
                        if cost == MA_OFF_ZERO && asz_a > 0 { c_asz = asz_a }
                        else if cost == MA_OFF_NONZERO && cov >= 0 && cov <= asz_a { c_asz = asz_a - cov }
                    }
                }
                if c_live != 0 && cost == MA_OFF_ZERO {
                    var elem_w: i64 = 1
                    var csi: i64 = 0
                    while csi < g_funcs[cfi].slot_count {
                        let csl = &g_all_slots[g_funcs[cfi].slot_start + csi]
                        if csl.is_param != 0 && csl.param_idx == cp {
                            if type_is_ptr(csl.type_id) {
                                let ew = type_sizeof(g_types[csl.type_id].inner)
                                if ew > 0 { elem_w = ew }
                            }
                            break
                        }
                        csi += 1
                    }
                    var cq: i64 = 0
                    while cq < acnt {
                        if cq != cp && g_pass_arg_a[cq] >= 0 {
                            let qv_reg = g_pass_arg_a[cq]
                            if caid >= 0 && caid < aid_cnt && g_ma_aid_sz_slot[caid] >= 0 &&
                               g_ma_vreg_is_lea[qv_reg] == 0 && g_ma_vreg_sslot[qv_reg] == g_ma_aid_sz_slot[caid] {
                                c_q = cq; c_sc = g_ma_aid_sz_scale[caid]; c_ad = g_ma_aid_sz_add[caid]
                                break
                            } else if c_asz > 0 && g_ma_vreg_ckn[qv_reg] != 0 && g_ma_vreg_cval[qv_reg] > 0 {
                                let qval = g_ma_vreg_cval[qv_reg]
                                if elem_w > 0 && qval <= 281474976710656 / elem_w && c_asz >= qval * elem_w {
                                    c_q = cq; c_sc = elem_w; c_ad = c_asz - qval * elem_w
                                    break
                                } else if c_asz >= qval {
                                    c_q = cq; c_sc = 1; c_ad = c_asz - qval
                                    break
                                }
                            }
                        }
                        cq += 1
                    }
                }
            }
        }
        if first_c {
            g_ma_cal_pnn[cidx]     = c_nn
            g_ma_cal_plive[cidx]   = c_live
            g_ma_cal_pmin_sz[cidx] = c_asz
            g_ma_cal_pinit[cidx]   = c_init
            g_ma_cal_pilo[cidx]    = c_lo
            g_ma_cal_pihi[cidx]    = c_hi
            g_ma_cal_psz_q[cidx]   = c_q
            g_ma_cal_psz_sc[cidx]  = c_sc
            g_ma_cal_psz_ad[cidx]  = c_ad
        } else {
            g_ma_cal_pnn[cidx]   = g_ma_cal_pnn[cidx] & c_nn
            g_ma_cal_plive[cidx] = g_ma_cal_plive[cidx] & c_live
            if c_asz < g_ma_cal_pmin_sz[cidx] { g_ma_cal_pmin_sz[cidx] = c_asz }
            g_ma_cal_pinit[cidx] = g_ma_cal_pinit[cidx] & c_init
            if c_lo < g_ma_cal_pilo[cidx] { g_ma_cal_pilo[cidx] = c_lo }
            if c_hi > g_ma_cal_pihi[cidx] { g_ma_cal_pihi[cidx] = c_hi }
            if g_ma_cal_psz_q[cidx] >= 0 {
                if c_q == g_ma_cal_psz_q[cidx] && c_sc == g_ma_cal_psz_sc[cidx] {
                    if c_ad < g_ma_cal_psz_ad[cidx] { g_ma_cal_psz_ad[cidx] = c_ad }
                } else {
                    g_ma_cal_psz_q[cidx] = -1
                }
            }
        }
        cp += 1
    }
    g_ma_cal_cnt[cfi] += 1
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

    // Quick pre-scan: assign deterministic alloc_ids, mark LeaFn addr_taken, detect ptr-int casts & skip trivial functions
    var aid_cnt: i64 = 0
    var has_interesting: bool = false
    var has_zero: bool = false
    var has_deref: bool = false
    var has_ptr_int: bool = false
    var has_bounds: bool = false
    var has_local_arr: bool = false
    var has_lea_local: bool = false
    var has_ptr_store: bool = false
    var has_ptr_arith: bool = false
    var has_res_or_lock: bool = false

    var i: i64 = 0
    while i < cnt {
        g_ma_inst_aid[i] = -1
        g_ma_free_inst_aid[i] = -1
        let inst = &g_ir[start + i]
        let op = inst.op
        if op == IROp.LeaFn && inst.imm >= 0 && inst.imm < g_func_cnt {
            g_funcs[inst.imm].addr_taken = 1
            has_interesting = true
        } else if op == IROp.Cast {
            if (type_is_ptr(inst.imm) && type_is_int(inst.tid)) || (type_is_int(inst.imm) && type_is_ptr(inst.tid)) {
                has_ptr_int = true
                has_interesting = true
            }
        } else if op == IROp.Call || op == IROp.CallExtern {
            var arg_i: i64 = 0
            var may_f: i64 = 0
            let role = audit_eff_call_role(inst, &arg_i, &may_f)
            let cfl = ma_call_flags(inst)
            if (cfl & (MF_RES_ACQUIRE | MF_RES_RELEASE | MF_RES_USE | MF_LOCK_ACQ | MF_LOCK_TRY | MF_LOCK_REL |
                       MF_THREAD_SPAWN | MF_THREAD_JOIN | MF_THREAD_DETACH)) != 0 {
                has_res_or_lock = true
                has_interesting = true
            }
            var has_feff_alloc: bool = false
            var feff_dom: u64 = 0 as u64
            if op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt && g_ma_sum_feff_cnt[inst.imm] > 0 {
                has_interesting = true
                var fj: i64 = 0
                while fj < g_ma_sum_feff_cnt[inst.imm] {
                    if g_ma_sum_feff_kind[inst.imm * MA_MAX_FEFF + fj] == MA_FEFF_ALLOC {
                        has_feff_alloc = true
                        feff_dom = g_ma_sum_feff_dom[inst.imm * MA_MAX_FEFF + fj]
                        break
                    }
                    fj += 1
                }
            }
            var ck_tmp: [8]i64; var cp_tmp: [8]i64; var cl_tmp: [8]i64
            if ma_get_call_contracts(inst, &ck_tmp[0], &cp_tmp[0], &cl_tmp[0]) > 0 {
                has_interesting = true
            }
            if (cfl & (MF_REGION_INIT | MF_REGION_ALLOC | MF_REGION_RESET | MF_REGION_DESTROY)) != 0 {
                has_interesting = true
            }
            if role != AllocRole.None || (cfl & MF_REGION_INIT) != 0 || has_feff_alloc {
                has_interesting = true
                if role == AllocRole.Alloc || role == AllocRole.Realloc || (cfl & MF_REGION_INIT) != 0 || has_feff_alloc {
                    ma_ensure_aid_cap(aid_cnt + 1)
                    g_ma_inst_aid[i] = aid_cnt
                    g_ma_aid_alloc_line[aid_cnt] = inst.line
                    g_ma_aid_free_line[aid_cnt] = 0
                    if (cfl & MF_REGION_INIT) != 0 {
                        g_ma_aid_domain[aid_cnt] = fnv1a_cstr("region_handle")
                        g_ma_aid_region[aid_cnt] = -2
                    } else if has_feff_alloc && role == AllocRole.None {
                        g_ma_aid_domain[aid_cnt] = feff_dom
                        g_ma_aid_region[aid_cnt] = -1
                    } else {
                        g_ma_aid_domain[aid_cnt] = ma_call_domain(inst, -1)
                        g_ma_aid_region[aid_cnt] = -1
                    }
                    g_ma_aid_realloc_src[aid_cnt] = -1
                    ma_mask_zero(g_ma_aid_realloc_smask, aid_cnt)
                    g_ma_aid_realloc_prev[aid_cnt] = MA_NONE
                    g_ma_aid_realloc_slot[aid_cnt] = -1
                    g_ma_aid_size_kn[aid_cnt] = 0
                    g_ma_aid_size_val[aid_cnt] = 0
                    g_ma_aid_sz_slot[aid_cnt] = -1
                    g_ma_aid_sz_scale[aid_cnt] = 0
                    g_ma_aid_sz_add[aid_cnt] = 0
                    if (role == AllocRole.Alloc && ma_is_raw_uninit_alloc(inst)) || (cfl & MF_REGION_ALLOC) != 0 {
                        g_ma_aid_raw_uninit[aid_cnt] = 1
                    } else {
                        g_ma_aid_raw_uninit[aid_cnt] = 0
                    }
                    g_ma_aid_uninit_rd[aid_cnt] = 0
                    g_ma_aid_full_init[aid_cnt] = 0
                    if role == AllocRole.Alloc && (cfl & MF_REGION_ALLOC) == 0 && !has_feff_alloc {
                        g_ma_aid_alloc_ir[aid_cnt] = i
                    } else {
                        g_ma_aid_alloc_ir[aid_cnt] = -1
                    }
                    g_ma_aid_free_ir[aid_cnt] = -1
                    g_ma_aid_free_cnt[aid_cnt] = 0
                    g_ma_aid_escaped[aid_cnt] = 0
                    g_ma_aid_bad_deref[aid_cnt] = 0
                    g_ma_aid_bad_free[aid_cnt] = 0
                    g_ma_aid_alive_ret[aid_cnt] = 0
                    g_ma_aid_from_param[aid_cnt] = -1
                    g_ma_aid_bcal_cnt[aid_cnt] = 0
                    aid_cnt += 1
                }
            }
        } else if op == IROp.CallInd {
            has_interesting = true
            // Reserve a potential aid slot in case CallInd resolves to an @alloc function
            if type_is_ptr(inst.tid) {
                ma_ensure_aid_cap(aid_cnt + 1)
                g_ma_inst_aid[i] = aid_cnt
                g_ma_aid_alloc_line[aid_cnt] = inst.line
                g_ma_aid_free_line[aid_cnt] = 0
                g_ma_aid_domain[aid_cnt] = 0 as u64
                g_ma_aid_region[aid_cnt] = -1
                g_ma_aid_realloc_src[aid_cnt] = -1
                ma_mask_zero(g_ma_aid_realloc_smask, aid_cnt)
                g_ma_aid_realloc_prev[aid_cnt] = MA_NONE
                g_ma_aid_realloc_slot[aid_cnt] = -1
                g_ma_aid_size_kn[aid_cnt] = 0
                g_ma_aid_size_val[aid_cnt] = 0
                g_ma_aid_sz_slot[aid_cnt] = -1
                g_ma_aid_sz_scale[aid_cnt] = 0
                g_ma_aid_sz_add[aid_cnt] = 0
                g_ma_aid_raw_uninit[aid_cnt] = 0
                g_ma_aid_uninit_rd[aid_cnt] = 0
                g_ma_aid_full_init[aid_cnt] = 0
                g_ma_aid_alloc_ir[aid_cnt] = -1
                g_ma_aid_free_ir[aid_cnt] = -1
                g_ma_aid_free_cnt[aid_cnt] = 0
                g_ma_aid_escaped[aid_cnt] = 1
                g_ma_aid_bad_deref[aid_cnt] = 1
                g_ma_aid_bad_free[aid_cnt] = 1
                g_ma_aid_alive_ret[aid_cnt] = 0
                g_ma_aid_from_param[aid_cnt] = -1
                g_ma_aid_bcal_cnt[aid_cnt] = 0
                aid_cnt += 1
            }
        } else if op == IROp.LeaLocal {
            has_lea_local = true
            if inst.imm >= 0 && inst.imm < scnt {
                let ltid = g_all_slots[sstart + inst.imm].type_id
                if ltid >= 0 && g_types[ltid].kind == TypeKind.Array { has_local_arr = true }
            }
        } else if op == IROp.Add || op == IROp.Sub {
            if type_is_ptr(inst.tid) { has_ptr_arith = true }
        } else if op == IROp.BoundsTrap {
            has_interesting = true
            has_bounds = true
        } else if op == IROp.ConstI && inst.imm == 0 {
            has_zero = true
        } else if op == IROp.Load || op == IROp.Store || op == IROp.LoadIdx || op == IROp.StoreIdx ||
                  (op >= IROp.AtomicLoad && op <= IROp.AtomicCas) {
            has_deref = true
            if op == IROp.Store && (type_is_ptr(inst.tid) || type_is_aggregate(inst.tid)) { has_ptr_store = true }
        }
        i += 1
    }
    if has_zero && has_deref { has_interesting = true }
    if has_lea_local && (ret_is_ptr || ret_is_agg || has_ptr_store || (has_local_arr && has_ptr_arith)) { has_interesting = true }
    let has_cal_proof = (g_mem_mode >= 2 && g_ma_cal_cnt[fi] > 0 && g_ma_cal_cnt[fi] == g_ma_cal_expected[fi])
    if has_cal_proof && has_deref { has_interesting = true }
    if !has_interesting && !ret_is_ptr && !ret_is_agg {
        if !has_deref {
            var bp0: i64 = 0
            while bp0 < MA_MAX_PEFF_ARGS {
                g_ma_sum_pproven[fi * MA_MAX_PEFF_ARGS + bp0] = g_ma_sum_pborrow[fi * MA_MAX_PEFF_ARGS + bp0]
                bp0 += 1
            }
        }
        return
    }

    // Synthesize caller-owned parameter aids for non-exported internal functions with proven caller invariants
    var param_aid: [8]i64
    var pi_init: i64 = 0
    while pi_init < MA_MAX_PEFF_ARGS { param_aid[pi_init] = -1; pi_init += 1 }
    if has_cal_proof && g_ma_prog_has_spawn == 0 {
        ma_init_param_aids(fi, sstart, scnt, &aid_cnt, &param_aid[0])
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

    // Short-circuit jump threading for `&&` / `||` lowering:
    // If block `b` sets `v = const_i(0)` (or `1`) and goes unconditionally to a merge block `m`
    // whose only action is `brz v, L_skip` (or `brnz v, L_true`), thread `b` directly to `L_skip`/`L_true`
    // so the opposite branch does not merge unrefined range/null state from the short-circuited path!
    b = 0
    while b < blk_cnt {
        let m = g_ma_succ0[b]
        if m >= 0 && m < blk_cnt && g_ma_succ1[b] < 0 {
            let ms = g_ma_blk_start[m]
            let me = g_ma_blk_end[m]
            // Merge block `m` is `[Label,] BrZ/BrNZ cond_v`
            var br_i = ms
            if br_i < me && g_ir[start + br_i].op == IROp.Label { br_i += 1 }
            if br_i == me - 1 {
                let br_inst = &g_ir[start + br_i]
                if (br_inst.op == IROp.BrZ || br_inst.op == IROp.BrNZ) && br_inst.a >= 0 {
                    let cond_v = br_inst.a
                    // Check if block `b` assigns a constant 0 or 1 to `cond_v` right before leaving `b`
                    var bi = g_ma_blk_end[b] - 1
                    if bi >= g_ma_blk_start[b] && g_ir[start + bi].op == IROp.Jmp { bi -= 1 }
                    if bi >= g_ma_blk_start[b] {
                        let assign = &g_ir[start + bi]
                        var cknown: i64 = -1
                        if assign.op == IROp.ConstI && assign.dst == cond_v {
                            if assign.imm == 0 { cknown = 0 } else { cknown = 1 }
                        } else if assign.op == IROp.Mov && assign.dst == cond_v && bi > g_ma_blk_start[b] {
                            let prev = &g_ir[start + bi - 1]
                            if prev.op == IROp.ConstI && prev.dst == assign.a {
                                if prev.imm == 0 { cknown = 0 } else { cknown = 1 }
                            }
                        }
                        if cknown == 0 {
                            if br_inst.op == IROp.BrZ { g_ma_succ0[b] = g_ma_succ0[m] }
                            else                      { g_ma_succ0[b] = g_ma_succ1[m] }
                        } else if cknown == 1 {
                            if br_inst.op == IROp.BrNZ { g_ma_succ0[b] = g_ma_succ0[m] }
                            else                       { g_ma_succ0[b] = g_ma_succ1[m] }
                        }
                    }
                }
            }
        }
        b += 1
    }

    let rpo_cnt = ma_compute_rpo(blk_cnt)
    let nw = ma_mask_words(aid_cnt)
    let track_ranges = (has_bounds || aid_cnt > 0 || (has_local_arr && has_ptr_arith))

    // Compact tracked-slot lists:
    //   g_ma_tslots: ptr/agg/fnptr slots (+ 64-bit int slots when function has ptr<->int casts)
    //   g_ma_islots: scalar integer slots used in bounds/alloc/index math (bounded to <= 48 per fn for O(N) compile speed)
    var ts_cnt: i64 = 0
    var is_cnt: i64 = 0
    var s0: i64 = 0
    while s0 < scnt {
        let sl0 = &g_all_slots[sstart + s0]
        let stid0 = sl0.type_id
        if type_is_ptr(stid0) || type_is_aggregate(stid0) ||
           (stid0 >= 0 && g_types[stid0].kind == TypeKind.FnPtr) ||
           (has_ptr_int && type_is_int(stid0) && type_sizeof(stid0) >= 8) {
            g_ma_tslots[ts_cnt] = s0
            ts_cnt += 1
        }
        if track_ranges && (type_is_int(stid0) || (stid0 >= 0 && g_types[stid0].kind == TypeKind.Slice)) && is_cnt < 48 {
            g_ma_islots[is_cnt] = s0
            is_cnt += 1
        }
        g_ma_cur_said[s0] = -1
        ma_mask_zero_n(g_ma_cur_smask, s0, nw)
        g_ma_cur_sst[s0] = MA_NONE
        g_ma_cur_sloc[s0] = 0
        g_ma_cur_snull[s0] = MA_NULL_NONE
        g_ma_cur_soff_st[s0] = MA_OFF_ZERO
        g_ma_cur_soff_val[s0] = 0
        g_ma_cur_sfn[s0] = -1
        g_ma_cur_sckn[s0] = 0
        g_ma_cur_scval[s0] = 0
        g_ma_cur_rlo[s0] = MA_INF_LO
        g_ma_cur_rhi[s0] = MA_INF_HI
        g_ma_cur_rlt_slot[s0] = -1
        g_ma_cur_rlt_off[s0] = 0
        s0 += 1
    }
    // In huge functions (>256 blocks) with no allocs/bounds, skip integer-range CFG tracking
    if blk_cnt > 256 && aid_cnt == 0 && !has_bounds { is_cnt = 0 }

    // Initialize block entry states
    if aid_cnt > 0 { ma_ensure_in_st_cap(blk_cnt * aid_cnt) }
    if ts_cnt > 0  { ma_ensure_in_sl_cap(blk_cnt * ts_cnt) }
    if is_cnt > 0  { ma_ensure_in_rng_cap(blk_cnt * is_cnt) }
    var hf_cnt: i64 = 0

    b = 0
    while b < blk_cnt {
        g_ma_reached[b] = 0
        g_ma_dirty[b] = 0
        g_ma_blk_visits[b] = 0
        var a: i64 = 0
        while a < aid_cnt {
            let idx = b * aid_cnt + a
            g_ma_in_st[idx] = MA_NONE
            g_ma_in_init_must[idx] = 0 as u64
            g_ma_in_init_may[idx] = 0 as u64
            g_ma_in_init_all[idx] = 0
            g_ma_in_init_any[idx] = 0
            a += 1
        }
        var ti: i64 = 0
        while ti < ts_cnt {
            let idx = b * ts_cnt + ti
            g_ma_in_said[idx] = -1
            if nw > 0 { ma_mask_zero_n(g_ma_in_smask, idx, nw) }
            g_ma_in_sst[idx] = MA_NONE
            g_ma_in_sloc[idx] = 0
            g_ma_in_snull[idx] = MA_NULL_NONE
            g_ma_in_soff_st[idx] = MA_OFF_ZERO
            g_ma_in_soff_val[idx] = 0
            g_ma_in_sfn[idx] = -1
            ti += 1
        }
        var ii: i64 = 0
        while ii < is_cnt {
            let idx = b * is_cnt + ii
            g_ma_in_rlo[idx] = MA_INF_LO
            g_ma_in_rhi[idx] = MA_INF_HI
            g_ma_in_rlt_slot[idx] = -1
            g_ma_in_rlt_off[idx] = 0
            ii += 1
        }
        b += 1
    }
    g_ma_reached[0] = 1
    g_ma_dirty[0] = 1
    var a0: i64 = 0
    while a0 < aid_cnt {
        if g_ma_aid_from_param[a0] >= 0 {
            let p0 = g_ma_aid_from_param[a0]
            let ini0 = g_ma_cal_pinit[fi * MA_MAX_PEFF_ARGS + p0]
            g_ma_in_st[a0] = MA_ALIVE
            g_ma_in_init_must[a0] = 0 as u64
            g_ma_in_init_may[a0] = 0 as u64
            g_ma_in_init_all[a0] = ini0
            g_ma_in_init_any[a0] = ini0
        } else {
            g_ma_in_st[a0] = MA_OTHER
            g_ma_in_init_must[a0] = 0 as u64
            g_ma_in_init_may[a0] = 0 as u64
            g_ma_in_init_all[a0] = 0
            g_ma_in_init_any[a0] = 0
        }
        a0 += 1
    }
    var ti0: i64 = 0
    while ti0 < ts_cnt {
        let sl0 = &g_all_slots[sstart + g_ma_tslots[ti0]]
        if sl0.is_param != 0 && type_is_ptr(sl0.type_id) {
            g_ma_in_sloc[ti0] = MA_LOC_PARAM_PTR
            g_ma_in_snull[ti0] = MA_NULL_YES | MA_NULL_NO
            if has_cal_proof && sl0.param_idx >= 0 && sl0.param_idx < MA_MAX_PEFF_ARGS {
                let p0 = sl0.param_idx
                if g_ma_cal_pnn[fi * MA_MAX_PEFF_ARGS + p0] != 0 {
                    g_ma_in_snull[ti0] = MA_NULL_NO
                }
                let pa0 = param_aid[p0]
                if pa0 >= 0 {
                    g_ma_in_said[ti0] = pa0
                    if nw > 0 { ma_mask_set_single(g_ma_in_smask, ti0, pa0) }
                    g_ma_in_sst[ti0] = MA_ALIVE
                    g_ma_in_snull[ti0] = MA_NULL_NO
                }
            }
        }
        ti0 += 1
    }
    var ii0: i64 = 0
    while ii0 < is_cnt {
        let sl0 = &g_all_slots[sstart + g_ma_islots[ii0]]
        if sl0.is_param != 0 && type_is_unsigned(sl0.type_id) {
            g_ma_in_rlo[ii0] = 0
            let sw = type_sizeof(sl0.type_id)
            if sw == 1      { g_ma_in_rhi[ii0] = 255 }
            else if sw == 2 { g_ma_in_rhi[ii0] = 65535 }
            else if sw == 4 { g_ma_in_rhi[ii0] = 4294967295 }
        }
        if has_cal_proof && sl0.is_param != 0 && type_is_int(sl0.type_id) &&
           sl0.param_idx >= 0 && sl0.param_idx < MA_MAX_PEFF_ARGS {
            let cidx = fi * MA_MAX_PEFF_ARGS + sl0.param_idx
            let clo = g_ma_cal_pilo[cidx]
            let chi = g_ma_cal_pihi[cidx]
            if clo > g_ma_in_rlo[ii0] { g_ma_in_rlo[ii0] = clo }
            if chi < g_ma_in_rhi[ii0] { g_ma_in_rhi[ii0] = chi }
        }
        ii0 += 1
    }

    // Converged RPO fixed-point CFG dataflow + final diagnostic pass (phase 0 = solve, phase 1 = emit diagnostics)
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
                    if nw > 0 { ma_mask_zero_n(g_ma_vreg_mask, v, nw) }
                    g_ma_vreg_st[v] = MA_NONE
                    g_ma_vreg_loc[v] = 0
                    g_ma_vreg_null[v] = MA_NULL_NONE
                    g_ma_vreg_off_st[v] = MA_OFF_ZERO
                    g_ma_vreg_off_val[v] = 0
                    g_ma_vreg_ovf[v] = MA_OVF_NONE
                    g_ma_vreg_fn[v] = -1
                    g_ma_vreg_sslot[v] = -1
                    g_ma_vreg_is_lea[v] = 0
                    g_ma_vreg_ckn[v] = 0
                    g_ma_vreg_cval[v] = 0
                    g_ma_cmp_v[v] = -1
                    g_ma_cmp_eq[v] = 0
                    g_ma_cmp_op[v] = 0
                    g_ma_cmp_a[v] = -1
                    g_ma_cmp_b[v] = -1
                    g_ma_is_zero[v] = 0
                    g_ma_vreg_ro_len[v] = -1
                    if track_ranges {
                        g_ma_vreg_off_lo[v] = MA_INF_LO
                        g_ma_vreg_off_hi[v] = MA_INF_HI
                        g_ma_vreg_off_rlt_s[v] = -1
                        g_ma_vreg_off_rlt_sc[v] = 0
                        g_ma_vreg_off_rlt_o[v] = 0
                        g_ma_vreg_off_req_s[v] = -1
                        g_ma_vreg_off_req_sc[v] = 0
                        g_ma_vreg_off_req_a[v] = 0
                        g_ma_vreg_rlo[v] = MA_INF_LO
                        g_ma_vreg_rhi[v] = MA_INF_HI
                        g_ma_vreg_rlt_s[v] = -1
                        g_ma_vreg_rlt_sc[v] = 1
                        g_ma_vreg_rlt_o[v] = 0
                        g_ma_vreg_req_s[v] = -1
                        g_ma_vreg_req_sc[v] = 1
                        g_ma_vreg_req_a[v] = 0
                    }
                    v += 1
                }
            }

            var ri: i64 = 0
            while ri < rpo_cnt {
                b = g_ma_rpo[ri]
                if g_ma_reached[b] == 0 { ri += 1; continue }
                if phase == 0 {
                    if g_ma_dirty[b] == 0 { ri += 1; continue }
                    g_ma_dirty[b] = 0
                    g_ma_blk_visits[b] += 1
                }
                var a: i64 = 0
                while a < aid_cnt {
                    let idx = b * aid_cnt + a
                    g_ma_cur_st[a]        = g_ma_in_st[idx]
                    g_ma_cur_init_must[a] = g_ma_in_init_must[idx]
                    g_ma_cur_init_may[a]  = g_ma_in_init_may[idx]
                    g_ma_cur_init_all[a]  = g_ma_in_init_all[idx]
                    g_ma_cur_init_any[a]  = g_ma_in_init_any[idx]
                    a += 1
                }
                var ti: i64 = 0
                while ti < ts_cnt {
                    let s = g_ma_tslots[ti]
                    let idx = b * ts_cnt + ti
                    g_ma_cur_said[s]     = g_ma_in_said[idx]
                    if nw > 0 { ma_mask_copy(g_ma_cur_smask, s, g_ma_in_smask, idx, nw) }
                    g_ma_cur_sst[s]      = g_ma_in_sst[idx]
                    g_ma_cur_sloc[s]     = g_ma_in_sloc[idx]
                    g_ma_cur_snull[s]    = g_ma_in_snull[idx]
                    g_ma_cur_soff_st[s]  = g_ma_in_soff_st[idx]
                    g_ma_cur_soff_val[s] = g_ma_in_soff_val[idx]
                    g_ma_cur_sfn[s]      = g_ma_in_sfn[idx]
                    ti += 1
                }
                if track_ranges && scnt > is_cnt {
                    var us: i64 = 0
                    while us < scnt {
                        g_ma_cur_rlo[us] = MA_INF_LO
                        g_ma_cur_rhi[us] = MA_INF_HI
                        g_ma_cur_rlt_slot[us] = -1
                        g_ma_cur_rlt_off[us] = 0
                        us += 1
                    }
                }
                var ii: i64 = 0
                while ii < is_cnt {
                    let s = g_ma_islots[ii]
                    let idx = b * is_cnt + ii
                    g_ma_cur_rlo[s]      = g_ma_in_rlo[idx]
                    g_ma_cur_rhi[s]      = g_ma_in_rhi[idx]
                    g_ma_cur_rlt_slot[s] = g_ma_in_rlt_slot[idx]
                    g_ma_cur_rlt_off[s]  = g_ma_in_rlt_off[idx]
                    ii += 1
                }
                if hf_cnt > 0 {
                    let hf_base = b * MA_HF_STRIDE
                    var hi: i64 = 0
                    while hi < hf_cnt {
                        let idx = hf_base + hi
                        g_ma_cur_hf_aid[hi]     = g_ma_in_hf_aid[idx]
                        ma_mask_copy(&g_ma_cur_hf_mask[0], hi, g_ma_in_hf_mask, idx, nw)
                        g_ma_cur_hf_st[hi]      = g_ma_in_hf_st[idx]
                        g_ma_cur_hf_null[hi]    = g_ma_in_hf_null[idx]
                        g_ma_cur_hf_off_st[hi]  = g_ma_in_hf_off_st[idx]
                        g_ma_cur_hf_off_val[hi] = g_ma_in_hf_off_val[idx]
                        hi += 1
                    }
                }

                var acnt: i64 = 0
                var k = g_ma_blk_start[b]
                let kend = g_ma_blk_end[b]
                while k < kend {
                    let inst = &g_ir[start + k]
                    let op = inst.op

                    if op == IROp.ConstI {
                        if inst.dst >= 0 {
                            let d = inst.dst
                            g_ma_vreg_aid[d] = -1
                            if nw > 0 { ma_mask_zero_n(g_ma_vreg_mask, d, nw) }
                            g_ma_vreg_st[d] = MA_NONE
                            g_ma_vreg_loc[d] = 0
                            g_ma_vreg_off_st[d] = MA_OFF_ZERO
                            g_ma_vreg_off_val[d] = 0
                            g_ma_vreg_off_lo[d] = 0
                            g_ma_vreg_off_hi[d] = 0
                            g_ma_vreg_off_rlt_s[d] = -1
                            g_ma_vreg_off_req_s[d] = -1
                            g_ma_vreg_ovf[d] = MA_OVF_NONE
                            g_ma_vreg_fn[d] = -1
                            g_ma_vreg_sslot[d] = -1
                            g_ma_vreg_is_lea[d] = 0
                            g_ma_vreg_ckn[d] = 1
                            g_ma_vreg_cval[d] = inst.imm
                            let cv = ma_clamp_rng(inst.imm)
                            g_ma_vreg_rlo[d] = cv
                            g_ma_vreg_rhi[d] = cv
                            g_ma_vreg_rlt_s[d] = -1
                            g_ma_vreg_rlt_sc[d] = 1
                            g_ma_vreg_rlt_o[d] = 0
                            g_ma_vreg_req_s[d] = -1
                            g_ma_vreg_req_sc[d] = 1
                            g_ma_vreg_req_a[d] = 0
                            if inst.imm == 0 {
                                g_ma_is_zero[d] = 1
                                g_ma_vreg_null[d] = MA_NULL_YES
                            } else {
                                g_ma_is_zero[d] = 0
                                g_ma_vreg_null[d] = MA_NULL_NO
                            }
                        }
                    } else if op == IROp.LeaLocal {
                        if inst.dst >= 0 {
                            let d = inst.dst
                            g_ma_vreg_loc[d] = MA_LOC_STACK
                            g_ma_vreg_aid[d] = -1
                            ma_mask_zero(g_ma_vreg_mask, d)
                            g_ma_vreg_st[d] = MA_NONE
                            g_ma_vreg_null[d] = MA_NULL_NO
                            g_ma_vreg_off_st[d] = MA_OFF_ZERO
                            g_ma_vreg_off_val[d] = 0
                            g_ma_vreg_off_lo[d] = 0
                            g_ma_vreg_off_hi[d] = 0
                            g_ma_vreg_off_rlt_s[d] = -1
                            g_ma_vreg_off_req_s[d] = -1
                            g_ma_vreg_ovf[d] = MA_OVF_NONE
                            g_ma_vreg_fn[d] = -1
                            g_ma_vreg_sslot[d] = inst.imm
                            g_ma_vreg_is_lea[d] = 1
                        }
                        // Taking &local_ptr (out-param): conservatively untrack to avoid false leak/null
                        if inst.imm >= 0 && inst.imm < scnt {
                            let stid = g_all_slots[sstart + inst.imm].type_id
                            if type_is_ptr(stid) {
                                let oa = g_ma_cur_said[inst.imm]
                                ma_mark_aid_escaped(oa, g_ma_cur_smask, inst.imm, aid_cnt)
                                if oa >= 0 && oa < aid_cnt { g_ma_cur_st[oa] = MA_OTHER }
                                if ma_mask_nonzero(g_ma_cur_smask, inst.imm, nw) {
                                    var lim = aid_cnt
                                    if lim > 255 { lim = 255 }
                                    var ma: i64 = 0
                                    while ma < lim {
                                        if ma_mask_has_bit(g_ma_cur_smask, inst.imm, ma) {
                                            g_ma_cur_st[ma] = MA_OTHER
                                        }
                                        ma += 1
                                    }
                                }
                                g_ma_cur_said[inst.imm] = -1
                                ma_mask_zero(g_ma_cur_smask, inst.imm)
                                g_ma_cur_sst[inst.imm] = MA_OTHER
                                g_ma_cur_snull[inst.imm] = MA_NULL_YES | MA_NULL_NO
                                g_ma_cur_soff_st[inst.imm] = MA_OFF_ZERO
                                g_ma_cur_soff_val[inst.imm] = 0
                            } else if type_is_int(stid) {
                                // Address-taken integer local may be modified through pointer -> widen range
                                g_ma_cur_rlo[inst.imm] = MA_INF_LO
                                g_ma_cur_rhi[inst.imm] = MA_INF_HI
                                g_ma_cur_rlt_slot[inst.imm] = -1
                                g_ma_cur_rlt_off[inst.imm] = 0
                            }
                        }
                    } else if op == IROp.LeaGlobal || op == IROp.LeaRodata || op == IROp.LeaFn {
                        if inst.dst >= 0 {
                            let d = inst.dst
                            g_ma_vreg_loc[d] = MA_LOC_STATIC
                            g_ma_vreg_aid[d] = -1
                            ma_mask_zero(g_ma_vreg_mask, d)
                            g_ma_vreg_st[d] = MA_NONE
                            g_ma_vreg_null[d] = MA_NULL_NO
                            g_ma_vreg_off_st[d] = MA_OFF_ZERO
                            g_ma_vreg_off_val[d] = 0
                            g_ma_vreg_off_lo[d] = 0
                            g_ma_vreg_off_hi[d] = 0
                            g_ma_vreg_off_rlt_s[d] = -1
                            g_ma_vreg_off_req_s[d] = -1
                            g_ma_vreg_ovf[d] = MA_OVF_NONE
                            if op == IROp.LeaFn { g_ma_vreg_fn[d] = inst.imm }
                            else                { g_ma_vreg_fn[d] = -1 }
                            if op == IROp.LeaRodata && inst.imm >= 0 && inst.imm < g_rodata.len {
                                var rl: i64 = 0
                                let rop = g_rodata.data
                                while inst.imm + rl < g_rodata.len && rl < 4096 && rop[inst.imm + rl] != (0 as u8) {
                                    rl += 1
                                }
                                g_ma_vreg_ro_len[d] = rl
                            } else {
                                g_ma_vreg_ro_len[d] = -1
                            }
                            g_ma_vreg_sslot[d] = -1
                            g_ma_vreg_is_lea[d] = 0
                        }
                    } else if op == IROp.SlotLoad {
                        if inst.dst >= 0 && inst.imm >= 0 && inst.imm < scnt {
                            let d = inst.dst
                            let sl = inst.imm
                            let saved_a = g_ma_cur_said[sl]
                            if saved_a <= -2 {
                                g_ma_vreg_aid[d] = -1
                                g_ma_vreg_is_lea[d] = 1
                                g_ma_vreg_sslot[d] = -(saved_a + 2)
                            } else {
                                g_ma_vreg_aid[d] = saved_a
                                g_ma_vreg_is_lea[d] = 0
                                g_ma_vreg_sslot[d] = sl
                            }
                            if nw > 0 { ma_mask_copy(g_ma_vreg_mask, d, g_ma_cur_smask, sl, nw) }
                            g_ma_vreg_st[d] = g_ma_cur_sst[sl]
                            g_ma_vreg_loc[d] = g_ma_cur_sloc[sl]
                            g_ma_vreg_null[d] = g_ma_cur_snull[sl]
                            g_ma_vreg_off_st[d] = g_ma_cur_soff_st[sl]
                            g_ma_vreg_off_val[d] = g_ma_cur_soff_val[sl]
                            if g_ma_cur_soff_st[sl] == MA_OFF_ZERO {
                                g_ma_vreg_off_lo[d] = 0; g_ma_vreg_off_hi[d] = 0
                            } else if g_ma_cur_soff_st[sl] == MA_OFF_NONZERO && g_ma_cur_soff_val[sl] != 0 {
                                let ov = ma_clamp_rng(g_ma_cur_soff_val[sl])
                                g_ma_vreg_off_lo[d] = ov; g_ma_vreg_off_hi[d] = ov
                            } else {
                                g_ma_vreg_off_lo[d] = MA_INF_LO; g_ma_vreg_off_hi[d] = MA_INF_HI
                            }
                            g_ma_vreg_off_rlt_s[d] = -1
                            g_ma_vreg_off_req_s[d] = -1
                            g_ma_vreg_ovf[d] = MA_OVF_NONE
                            g_ma_vreg_fn[d] = g_ma_cur_sfn[sl]
                            g_ma_vreg_rlo[d] = g_ma_cur_rlo[sl]
                            g_ma_vreg_rhi[d] = g_ma_cur_rhi[sl]
                            g_ma_vreg_rlt_s[d] = g_ma_cur_rlt_slot[sl]
                            g_ma_vreg_rlt_sc[d] = 1
                            g_ma_vreg_rlt_o[d] = g_ma_cur_rlt_off[sl]
                            g_ma_vreg_req_s[d] = sl
                            g_ma_vreg_req_sc[d] = 1
                            g_ma_vreg_req_a[d] = 0
                            // Only propagate exact known constant from immutable `let` slots or singleton range
                            if g_all_slots[sstart + sl].is_const != 0 && g_ma_cur_sckn[sl] != 0 {
                                g_ma_vreg_ckn[d] = 1
                                g_ma_vreg_cval[d] = g_ma_cur_scval[sl]
                            } else if g_ma_cur_rlo[sl] == g_ma_cur_rhi[sl] && g_ma_cur_rlo[sl] > MA_INF_LO && g_ma_cur_rhi[sl] < MA_INF_HI {
                                g_ma_vreg_ckn[d] = 1
                                g_ma_vreg_cval[d] = g_ma_cur_rlo[sl]
                            } else {
                                g_ma_vreg_ckn[d] = 0
                            }
                        }
                    } else if op == IROp.SlotStore {
                        if inst.imm >= 0 && inst.imm < scnt && inst.a >= 0 {
                            let sl = inst.imm
                            let av = inst.a
                            if g_ma_vreg_aid[av] < 0 && g_ma_vreg_is_lea[av] != 0 && g_ma_vreg_sslot[av] >= 0 {
                                g_ma_cur_said[sl] = -(g_ma_vreg_sslot[av] + 2)
                            } else {
                                g_ma_cur_said[sl] = g_ma_vreg_aid[av]
                            }
                            if nw > 0 { ma_mask_copy(g_ma_cur_smask, sl, g_ma_vreg_mask, av, nw) }
                            g_ma_cur_sst[sl] = ma_vreg_eff_st(av, aid_cnt)
                            g_ma_cur_sloc[sl] = g_ma_vreg_loc[av]
                            g_ma_cur_snull[sl] = g_ma_vreg_null[av]
                            g_ma_cur_soff_st[sl] = g_ma_vreg_off_st[av]
                            g_ma_cur_soff_val[sl] = g_ma_vreg_off_val[av]
                            g_ma_cur_sfn[sl] = g_ma_vreg_fn[av]
                            if g_all_slots[sstart + sl].is_const != 0 && g_ma_vreg_ckn[av] != 0 {
                                g_ma_cur_sckn[sl] = 1
                                g_ma_cur_scval[sl] = g_ma_vreg_cval[av]
                            } else {
                                g_ma_cur_sckn[sl] = 0
                            }
                            g_ma_cur_rlo[sl] = g_ma_vreg_rlo[av]
                            g_ma_cur_rhi[sl] = g_ma_vreg_rhi[av]
                            if g_ma_vreg_rlt_sc[av] == 1 {
                                g_ma_cur_rlt_slot[sl] = g_ma_vreg_rlt_s[av]
                                g_ma_cur_rlt_off[sl]  = g_ma_vreg_rlt_o[av]
                            } else {
                                g_ma_cur_rlt_slot[sl] = -1
                                g_ma_cur_rlt_off[sl]  = 0
                            }
                            // Invalidate any other integer slot whose symbolic upper bound depended on `sl`
                            var ii2: i64 = 0
                            while ii2 < is_cnt {
                                let os = g_ma_islots[ii2]
                                if os != sl && g_ma_cur_rlt_slot[os] == sl {
                                    g_ma_cur_rlt_slot[os] = -1
                                    g_ma_cur_rlt_off[os]  = 0
                                }
                                ii2 += 1
                            }
                        }
                    } else if op == IROp.Mov || op == IROp.Cast {
                        if inst.dst >= 0 && inst.a >= 0 {
                            let d = inst.dst
                            let av = inst.a
                            g_ma_vreg_aid[d] = g_ma_vreg_aid[av]
                            ma_mask_copy(g_ma_vreg_mask, d, g_ma_vreg_mask, av, nw)
                            g_ma_vreg_st[d] = g_ma_vreg_st[av]
                            g_ma_vreg_loc[d] = g_ma_vreg_loc[av]
                            g_ma_vreg_null[d] = g_ma_vreg_null[av]
                            g_ma_vreg_off_st[d] = g_ma_vreg_off_st[av]
                            g_ma_vreg_off_val[d] = g_ma_vreg_off_val[av]
                            g_ma_vreg_off_lo[d] = g_ma_vreg_off_lo[av]
                            g_ma_vreg_off_hi[d] = g_ma_vreg_off_hi[av]
                            g_ma_vreg_off_rlt_s[d] = g_ma_vreg_off_rlt_s[av]
                            g_ma_vreg_off_rlt_sc[d] = g_ma_vreg_off_rlt_sc[av]
                            g_ma_vreg_off_rlt_o[d] = g_ma_vreg_off_rlt_o[av]
                            g_ma_vreg_off_req_s[d] = g_ma_vreg_off_req_s[av]
                            g_ma_vreg_off_req_sc[d] = g_ma_vreg_off_req_sc[av]
                            g_ma_vreg_off_req_a[d] = g_ma_vreg_off_req_a[av]
                            g_ma_vreg_ovf[d] = g_ma_vreg_ovf[av]
                            g_ma_vreg_fn[d] = g_ma_vreg_fn[av]
                            g_ma_vreg_sslot[d] = g_ma_vreg_sslot[av]
                            g_ma_vreg_is_lea[d] = g_ma_vreg_is_lea[av]
                            g_ma_vreg_ro_len[d] = g_ma_vreg_ro_len[av]
                            g_ma_vreg_ckn[d] = g_ma_vreg_ckn[av]
                            g_ma_vreg_cval[d] = g_ma_vreg_cval[av]
                            g_ma_vreg_rlo[d] = g_ma_vreg_rlo[av]
                            g_ma_vreg_rhi[d] = g_ma_vreg_rhi[av]
                            g_ma_vreg_rlt_s[d] = g_ma_vreg_rlt_s[av]
                            g_ma_vreg_rlt_sc[d] = g_ma_vreg_rlt_sc[av]
                            g_ma_vreg_rlt_o[d] = g_ma_vreg_rlt_o[av]
                            g_ma_vreg_req_s[d] = g_ma_vreg_req_s[av]
                            g_ma_vreg_req_sc[d] = g_ma_vreg_req_sc[av]
                            g_ma_vreg_req_a[d] = g_ma_vreg_req_a[av]
                            g_ma_is_zero[d] = g_ma_is_zero[av]
                            if op == IROp.Mov && g_ma_is_zero[av] == 0 {
                                if g_ma_cmp_v[av] >= 0 {
                                    g_ma_cmp_v[d] = g_ma_cmp_v[av]
                                    g_ma_cmp_eq[d] = g_ma_cmp_eq[av]
                                }
                                if g_ma_cmp_op[av] != 0 {
                                    g_ma_cmp_op[d] = g_ma_cmp_op[av]
                                    g_ma_cmp_a[d] = g_ma_cmp_a[av]
                                    g_ma_cmp_b[d] = g_ma_cmp_b[av]
                                }
                            }
                            if op == IROp.Cast {
                                // Ptr -> Int: attach provenance taint (and mark escaped for local-lifecycle safety)
                                if type_is_ptr(inst.imm) && type_is_int(inst.tid) {
                                    g_ma_vreg_loc[d] = g_ma_vreg_loc[av] | MA_LOC_PTR_INT
                                    ma_mark_aid_escaped(g_ma_vreg_aid[av], g_ma_vreg_mask, av, aid_cnt)
                                } else if type_is_int(inst.imm) && type_is_ptr(inst.tid) {
                                    // Int -> Ptr: verify provenance, diagnose forged/corrupted casts, stamp PRF_SAME_OBJ on clean roundtrip
                                    if g_ma_is_zero[av] != 0 {
                                        g_ma_vreg_null[d] = MA_NULL_YES
                                        g_ma_vreg_loc[d] = 0
                                    } else if (g_ma_vreg_loc[av] & MA_LOC_PTR_INT_BAD) != 0 {
                                        g_ma_vreg_loc[d] = g_ma_vreg_loc[av] | MA_LOC_PTR_INT_BAD
                                        if phase == 1 {
                                            audit_diag(fi, MA_CAT_PTR_INT, g_mem_strict_static != 0, inst.line, "integer-to-pointer cast with corrupted/cross-object provenance", 0)
                                        }
                                    } else if g_ma_vreg_aid[av] < 0 && !ma_mask_nonzero(g_ma_vreg_mask, av, nw) &&
                                              (g_ma_vreg_loc[av] & (MA_LOC_STACK | MA_LOC_STATIC | MA_LOC_PARAM_PTR | MA_LOC_PTR_INT)) == 0 {
                                        if g_ma_vreg_ckn[av] != 0 && g_ma_vreg_cval[av] != 0 {
                                            g_ma_vreg_loc[d] = MA_LOC_PTR_INT_BAD
                                            if phase == 1 {
                                                audit_diag(fi, MA_CAT_PTR_INT, g_mem_strict_static != 0, inst.line, "integer-to-pointer cast from non-pointer constant (forged pointer)", 0)
                                            }
                                        }
                                    } else if (g_ma_vreg_loc[av] & MA_LOC_PTR_INT) != 0 && g_ma_vreg_aid[av] >= 0 &&
                                              g_ma_vreg_off_st[av] != MA_OFF_MAYBE {
                                        if phase == 1 { inst.proof = inst.proof | PRF_SAME_OBJ }
                                    }
                                } else if type_is_int(inst.tid) && type_is_int(inst.imm) {
                                    // Narrowing cast of dynamic integer can truncate allocation size
                                    if type_sizeof(inst.tid) < type_sizeof(inst.imm) && g_ma_vreg_ckn[av] == 0 {
                                        g_ma_vreg_ovf[d] = MA_OVF_MAY
                                    }
                                    // Unsigned integer type range tightening
                                    if type_is_unsigned(inst.tid) {
                                        let dw = type_sizeof(inst.tid)
                                        if g_ma_vreg_rlo[d] < 0 { g_ma_vreg_rlo[d] = 0 }
                                        if dw == 1 && g_ma_vreg_rhi[d] > 255 { g_ma_vreg_rhi[d] = 255 }
                                        else if dw == 2 && g_ma_vreg_rhi[d] > 65535 { g_ma_vreg_rhi[d] = 65535 }
                                        else if dw == 4 && g_ma_vreg_rhi[d] > 4294967295 { g_ma_vreg_rhi[d] = 4294967295 }
                                        if inst.tid == TID_BOOL && g_ma_vreg_rhi[d] > 1 { g_ma_vreg_rhi[d] = 1 }
                                    }
                                }
                            }
                        }
                    } else if op == IROp.And || op == IROp.Or || op == IROp.Xor || op == IROp.URem || op == IROp.SRem || op == IROp.Shr {
                        if inst.dst >= 0 && inst.a >= 0 && inst.b >= 0 {
                            let d = inst.dst
                            let av = inst.a
                            let bv = inst.b
                            g_ma_vreg_rlo[d] = MA_INF_LO
                            g_ma_vreg_rhi[d] = MA_INF_HI
                            g_ma_vreg_rlt_s[d] = -1
                            g_ma_vreg_req_s[d] = -1
                            g_ma_vreg_ckn[d] = 0
                            // Pointer-tainted integer bit-tagging (Or low tag, And align-untag, Xor obfuscation)
                            let a_pi = (g_ma_vreg_loc[av] & MA_LOC_PTR_INT) != 0
                            let b_pi = (g_ma_vreg_loc[bv] & MA_LOC_PTR_INT) != 0
                            if a_pi && !b_pi {
                                g_ma_vreg_aid[d] = g_ma_vreg_aid[av]
                                ma_mask_copy(g_ma_vreg_mask, d, g_ma_vreg_mask, av, nw)
                                g_ma_vreg_st[d] = g_ma_vreg_st[av]
                                g_ma_vreg_loc[d] = g_ma_vreg_loc[av]
                                g_ma_vreg_null[d] = g_ma_vreg_null[av]
                                if op == IROp.Or && g_ma_vreg_ckn[bv] != 0 && g_ma_vreg_cval[bv] >= 0 && g_ma_vreg_cval[bv] <= 7 {
                                    g_ma_vreg_off_st[d] = MA_OFF_NONZERO
                                    g_ma_vreg_off_val[d] = g_ma_vreg_cval[bv]
                                } else if op == IROp.And && g_ma_vreg_ckn[bv] != 0 &&
                                          (g_ma_vreg_cval[bv] == -2 || g_ma_vreg_cval[bv] == -4 || g_ma_vreg_cval[bv] == -8 || g_ma_vreg_cval[bv] == -16) {
                                    g_ma_vreg_off_st[d] = MA_OFF_ZERO
                                    g_ma_vreg_off_val[d] = 0
                                    g_ma_vreg_off_lo[d] = 0
                                    g_ma_vreg_off_hi[d] = 0
                                } else {
                                    g_ma_vreg_off_st[d] = MA_OFF_MAYBE
                                    g_ma_vreg_off_val[d] = 0
                                }
                            } else if a_pi && b_pi {
                                g_ma_vreg_loc[d] = MA_LOC_PTR_INT | MA_LOC_PTR_INT_BAD
                                g_ma_vreg_off_st[d] = MA_OFF_MAYBE
                            }
                            // Numeric range tightening for bitmasks, modulo, and unsigned shifts
                            if op == IROp.And {
                                if g_ma_vreg_ckn[bv] != 0 && g_ma_vreg_cval[bv] >= 0 {
                                    g_ma_vreg_rlo[d] = 0
                                    g_ma_vreg_rhi[d] = ma_clamp_rng(g_ma_vreg_cval[bv])
                                } else if g_ma_vreg_ckn[av] != 0 && g_ma_vreg_cval[av] >= 0 {
                                    g_ma_vreg_rlo[d] = 0
                                    g_ma_vreg_rhi[d] = ma_clamp_rng(g_ma_vreg_cval[av])
                                }
                            } else if op == IROp.URem {
                                if g_ma_vreg_ckn[bv] != 0 && g_ma_vreg_cval[bv] > 0 {
                                    g_ma_vreg_rlo[d] = 0
                                    g_ma_vreg_rhi[d] = ma_clamp_rng(g_ma_vreg_cval[bv] - 1)
                                }
                            } else if op == IROp.SRem {
                                if g_ma_vreg_rlo[av] >= 0 && g_ma_vreg_ckn[bv] != 0 && g_ma_vreg_cval[bv] > 0 {
                                    g_ma_vreg_rlo[d] = 0
                                    g_ma_vreg_rhi[d] = ma_clamp_rng(g_ma_vreg_cval[bv] - 1)
                                }
                            } else if op == IROp.Shr {
                                if g_ma_vreg_ckn[bv] != 0 && g_ma_vreg_cval[bv] >= 0 && g_ma_vreg_cval[bv] < 64 {
                                    let sh = g_ma_vreg_cval[bv]
                                    if g_ma_vreg_rlo[av] >= 0 && g_ma_vreg_rhi[av] < MA_INF_HI {
                                        g_ma_vreg_rlo[d] = g_ma_vreg_rlo[av] >> sh
                                        g_ma_vreg_rhi[d] = g_ma_vreg_rhi[av] >> sh
                                    } else if type_is_unsigned(inst.tid) && sh >= 1 {
                                        g_ma_vreg_rlo[d] = 0
                                        g_ma_vreg_rhi[d] = ma_clamp_rng((~(0 as u64) >> (sh as u64)) as i64)
                                    }
                                }
                            }
                        }
                    } else if op == IROp.Add || op == IROp.Sub {
                        if inst.dst >= 0 && inst.a >= 0 {
                            let d = inst.dst
                            var src_p = inst.a
                            var off_v = inst.b
                            let a_has_p = (g_ma_vreg_aid[inst.a] >= 0 || ma_mask_nonzero(g_ma_vreg_mask, inst.a, nw) || g_ma_vreg_loc[inst.a] != 0)
                            let b_has_p = (inst.b >= 0 && (g_ma_vreg_aid[inst.b] >= 0 || ma_mask_nonzero(g_ma_vreg_mask, inst.b, nw) || g_ma_vreg_loc[inst.b] != 0))
                            if op == IROp.Add && !a_has_p && b_has_p {
                                src_p = inst.b
                                off_v = inst.a
                            }
                            g_ma_vreg_aid[d] = g_ma_vreg_aid[src_p]
                            ma_mask_copy(g_ma_vreg_mask, d, g_ma_vreg_mask, src_p, nw)
                            g_ma_vreg_st[d] = g_ma_vreg_st[src_p]
                            g_ma_vreg_loc[d] = g_ma_vreg_loc[src_p]
                            if a_has_p || b_has_p {
                                g_ma_vreg_sslot[d] = g_ma_vreg_sslot[src_p]
                                g_ma_vreg_is_lea[d] = g_ma_vreg_is_lea[src_p]
                            } else {
                                g_ma_vreg_sslot[d] = -1
                                g_ma_vreg_is_lea[d] = 0
                            }
                            g_ma_vreg_null[d] = g_ma_vreg_null[src_p]
                            g_ma_vreg_fn[d] = -1
                            // Detect cross-object pointer-integer arithmetic (e.g. a + (b - a))
                            if (a_has_p && b_has_p && inst.b >= 0 &&
                                g_ma_vreg_aid[inst.a] != g_ma_vreg_aid[inst.b]) ||
                               ((g_ma_vreg_loc[inst.a] & MA_LOC_PTR_INT_BAD) != 0) ||
                               (inst.b >= 0 && (g_ma_vreg_loc[inst.b] & MA_LOC_PTR_INT_BAD) != 0) {
                                g_ma_vreg_loc[d] = g_ma_vreg_loc[d] | MA_LOC_PTR_INT | MA_LOC_PTR_INT_BAD
                            }
                            // Pointer offset lattice + dynamic byte-offset range propagation
                            if a_has_p || b_has_p {
                                let prev_st = g_ma_vreg_off_st[src_p]
                                let prev_ov = g_ma_vreg_off_val[src_p]
                                if off_v >= 0 && g_ma_vreg_ckn[off_v] != 0 && (prev_st == MA_OFF_ZERO || prev_st == MA_OFF_NONZERO) {
                                    let dv = g_ma_vreg_cval[off_v]
                                    if prev_st == MA_OFF_NONZERO && prev_ov == 0 {
                                        g_ma_vreg_off_st[d] = MA_OFF_MAYBE
                                        g_ma_vreg_off_val[d] = 0
                                        g_ma_vreg_off_lo[d] = MA_INF_LO
                                        g_ma_vreg_off_hi[d] = MA_INF_HI
                                    } else {
                                        var nv = prev_ov + dv
                                        if op == IROp.Sub { nv = prev_ov - dv }
                                        g_ma_vreg_off_val[d] = nv
                                        let cv = ma_clamp_rng(nv)
                                        g_ma_vreg_off_lo[d] = cv
                                        g_ma_vreg_off_hi[d] = cv
                                        if nv == 0 { g_ma_vreg_off_st[d] = MA_OFF_ZERO }
                                        else       { g_ma_vreg_off_st[d] = MA_OFF_NONZERO }
                                    }
                                    g_ma_vreg_off_rlt_s[d] = -1
                                    g_ma_vreg_off_req_s[d] = -1
                                } else {
                                    g_ma_vreg_off_st[d] = MA_OFF_MAYBE
                                    if prev_st == MA_OFF_MAYBE && prev_ov > 0 && off_v >= 0 && g_ma_vreg_ckn[off_v] != 0 {
                                        if op == IROp.Add { g_ma_vreg_off_val[d] = prev_ov + g_ma_vreg_cval[off_v] }
                                        else              { g_ma_vreg_off_val[d] = prev_ov - g_ma_vreg_cval[off_v] }
                                    } else {
                                        g_ma_vreg_off_val[d] = 0
                                    }
                                    if off_v >= 0 {
                                        let p_lo = g_ma_vreg_off_lo[src_p]
                                        let p_hi = g_ma_vreg_off_hi[src_p]
                                        if op == IROp.Add {
                                            g_ma_vreg_off_lo[d] = ma_rng_add(p_lo, g_ma_vreg_rlo[off_v])
                                            g_ma_vreg_off_hi[d] = ma_rng_add(p_hi, g_ma_vreg_rhi[off_v])
                                            if prev_st == MA_OFF_ZERO {
                                                g_ma_vreg_off_rlt_s[d]  = g_ma_vreg_rlt_s[off_v]
                                                g_ma_vreg_off_rlt_sc[d] = g_ma_vreg_rlt_sc[off_v]
                                                g_ma_vreg_off_rlt_o[d]  = g_ma_vreg_rlt_o[off_v]
                                                g_ma_vreg_off_req_s[d]  = g_ma_vreg_req_s[off_v]
                                                g_ma_vreg_off_req_sc[d] = g_ma_vreg_req_sc[off_v]
                                                g_ma_vreg_off_req_a[d]  = g_ma_vreg_req_a[off_v]
                                            } else {
                                                g_ma_vreg_off_rlt_s[d] = -1
                                                g_ma_vreg_off_req_s[d] = -1
                                            }
                                        } else {
                                            g_ma_vreg_off_lo[d] = ma_rng_sub(p_lo, g_ma_vreg_rhi[off_v])
                                            g_ma_vreg_off_hi[d] = ma_rng_sub(p_hi, g_ma_vreg_rlo[off_v])
                                            g_ma_vreg_off_rlt_s[d] = -1
                                            g_ma_vreg_off_req_s[d] = -1
                                        }
                                    } else {
                                        g_ma_vreg_off_lo[d] = MA_INF_LO
                                        g_ma_vreg_off_hi[d] = MA_INF_HI
                                        g_ma_vreg_off_rlt_s[d] = -1
                                        g_ma_vreg_off_req_s[d] = -1
                                    }
                                }
                            } else {
                                g_ma_vreg_off_st[d] = MA_OFF_ZERO
                                g_ma_vreg_off_val[d] = 0
                                g_ma_vreg_off_lo[d] = 0
                                g_ma_vreg_off_hi[d] = 0
                                g_ma_vreg_off_rlt_s[d] = -1
                                g_ma_vreg_off_req_s[d] = -1
                            }
                            // Numeric interval + symbolic linear relation + overflow check
                            g_ma_vreg_rlt_s[d] = -1
                            g_ma_vreg_req_s[d] = -1
                            if inst.b >= 0 {
                                let av = inst.a; let bv = inst.b
                                if op == IROp.Add {
                                    g_ma_vreg_rlo[d] = ma_rng_add(g_ma_vreg_rlo[av], g_ma_vreg_rlo[bv])
                                    g_ma_vreg_rhi[d] = ma_rng_add(g_ma_vreg_rhi[av], g_ma_vreg_rhi[bv])
                                    if g_ma_vreg_req_s[av] >= 0 && g_ma_vreg_ckn[bv] != 0 {
                                        g_ma_vreg_req_s[d]  = g_ma_vreg_req_s[av]
                                        g_ma_vreg_req_sc[d] = g_ma_vreg_req_sc[av]
                                        g_ma_vreg_req_a[d]  = g_ma_vreg_req_a[av] + g_ma_vreg_cval[bv]
                                    } else if g_ma_vreg_req_s[bv] >= 0 && g_ma_vreg_ckn[av] != 0 {
                                        g_ma_vreg_req_s[d]  = g_ma_vreg_req_s[bv]
                                        g_ma_vreg_req_sc[d] = g_ma_vreg_req_sc[bv]
                                        g_ma_vreg_req_a[d]  = g_ma_vreg_req_a[bv] + g_ma_vreg_cval[av]
                                    }
                                    if g_ma_vreg_rlt_s[av] >= 0 && g_ma_vreg_rlt_sc[av] == 1 && g_ma_vreg_ckn[bv] != 0 {
                                        g_ma_vreg_rlt_s[d]  = g_ma_vreg_rlt_s[av]
                                        g_ma_vreg_rlt_sc[d] = 1
                                        g_ma_vreg_rlt_o[d]  = g_ma_vreg_rlt_o[av] + g_ma_vreg_cval[bv]
                                    }
                                } else {
                                    g_ma_vreg_rlo[d] = ma_rng_sub(g_ma_vreg_rlo[av], g_ma_vreg_rhi[bv])
                                    g_ma_vreg_rhi[d] = ma_rng_sub(g_ma_vreg_rhi[av], g_ma_vreg_rlo[bv])
                                    if g_ma_vreg_req_s[av] >= 0 && g_ma_vreg_ckn[bv] != 0 {
                                        g_ma_vreg_req_s[d]  = g_ma_vreg_req_s[av]
                                        g_ma_vreg_req_sc[d] = g_ma_vreg_req_sc[av]
                                        g_ma_vreg_req_a[d]  = g_ma_vreg_req_a[av] - g_ma_vreg_cval[bv]
                                    }
                                    if g_ma_vreg_rlt_s[av] >= 0 && g_ma_vreg_rlt_sc[av] == 1 && g_ma_vreg_ckn[bv] != 0 {
                                        g_ma_vreg_rlt_s[d]  = g_ma_vreg_rlt_s[av]
                                        g_ma_vreg_rlt_sc[d] = 1
                                        g_ma_vreg_rlt_o[d]  = g_ma_vreg_rlt_o[av] - g_ma_vreg_cval[bv]
                                    }
                                }
                                if g_ma_vreg_ckn[av] != 0 && g_ma_vreg_ckn[bv] != 0 {
                                    let ca = g_ma_vreg_cval[av]
                                    let cb = g_ma_vreg_cval[bv]
                                    g_ma_vreg_ckn[d] = 1
                                    var ovf_now: bool = false
                                    if op == IROp.Add { ovf_now = ma_add_ovf(ca, cb); g_ma_vreg_cval[d] = ca + cb }
                                    else              { ovf_now = ma_sub_ovf(ca, cb); g_ma_vreg_cval[d] = ca - cb }
                                    if ovf_now || g_ma_vreg_ovf[av] == MA_OVF_DEF || g_ma_vreg_ovf[bv] == MA_OVF_DEF {
                                        g_ma_vreg_ovf[d] = MA_OVF_DEF
                                    } else {
                                        g_ma_vreg_ovf[d] = MA_OVF_NONE
                                    }
                                } else {
                                    g_ma_vreg_ckn[d] = 0
                                    if g_ma_vreg_ovf[av] == MA_OVF_DEF || g_ma_vreg_ovf[bv] == MA_OVF_DEF {
                                        g_ma_vreg_ovf[d] = MA_OVF_DEF
                                    } else if g_ma_vreg_ovf[av] == MA_OVF_NONE && g_ma_vreg_ovf[bv] == MA_OVF_NONE &&
                                              g_ma_vreg_rlo[av] > MA_FIN_LO && g_ma_vreg_rhi[av] < MA_FIN_HI &&
                                              g_ma_vreg_rlo[bv] > MA_FIN_LO && g_ma_vreg_rhi[bv] < MA_FIN_HI {
                                        g_ma_vreg_ovf[d] = MA_OVF_NONE
                                    } else {
                                        g_ma_vreg_ovf[d] = MA_OVF_MAY
                                    }
                                }
                            }
                        }
                    } else if op == IROp.Mul || op == IROp.Shl {
                        if inst.dst >= 0 && inst.a >= 0 && inst.b >= 0 {
                            let d = inst.dst
                            let av = inst.a; let bv = inst.b
                            g_ma_vreg_rlo[d] = MA_INF_LO
                            g_ma_vreg_rhi[d] = MA_INF_HI
                            g_ma_vreg_rlt_s[d] = -1
                            g_ma_vreg_req_s[d] = -1
                            g_ma_vreg_ckn[d] = 0
                            // Compute positive constant multiplier `sc` if available (Mul by const or Shl by const)
                            var sc: i64 = 0
                            var var_v: i64 = -1
                            if op == IROp.Mul {
                                if g_ma_vreg_ckn[bv] != 0 && g_ma_vreg_cval[bv] > 0 && g_ma_vreg_cval[bv] <= 65536 {
                                    sc = g_ma_vreg_cval[bv]; var_v = av
                                } else if g_ma_vreg_ckn[av] != 0 && g_ma_vreg_cval[av] > 0 && g_ma_vreg_cval[av] <= 65536 {
                                    sc = g_ma_vreg_cval[av]; var_v = bv
                                }
                            } else if op == IROp.Shl && g_ma_vreg_ckn[bv] != 0 && g_ma_vreg_cval[bv] >= 0 && g_ma_vreg_cval[bv] <= 16 {
                                sc = 1 << g_ma_vreg_cval[bv]; var_v = av
                            }
                            if sc > 0 && var_v >= 0 {
                                let vlo = g_ma_vreg_rlo[var_v]
                                let vhi = g_ma_vreg_rhi[var_v]
                                if vlo > MA_INF_LO / sc && vlo < MA_INF_HI / sc { g_ma_vreg_rlo[d] = ma_clamp_rng(vlo * sc) }
                                if vhi > MA_INF_LO / sc && vhi < MA_INF_HI / sc { g_ma_vreg_rhi[d] = ma_clamp_rng(vhi * sc) }
                                if g_ma_vreg_rlt_s[var_v] >= 0 && g_ma_vreg_rlt_sc[var_v] == 1 {
                                    g_ma_vreg_rlt_s[d]  = g_ma_vreg_rlt_s[var_v]
                                    g_ma_vreg_rlt_sc[d] = sc
                                    g_ma_vreg_rlt_o[d]  = g_ma_vreg_rlt_o[var_v]
                                }
                                if g_ma_vreg_req_s[var_v] >= 0 && g_ma_vreg_req_sc[var_v] == 1 {
                                    g_ma_vreg_req_s[d]  = g_ma_vreg_req_s[var_v]
                                    g_ma_vreg_req_sc[d] = sc
                                    g_ma_vreg_req_a[d]  = g_ma_vreg_req_a[var_v] * sc
                                }
                            }
                            if g_ma_vreg_ckn[av] != 0 && g_ma_vreg_ckn[bv] != 0 {
                                let ca = g_ma_vreg_cval[av]
                                let cb = g_ma_vreg_cval[bv]
                                g_ma_vreg_ckn[d] = 1
                                var ovf_now: bool = false
                                if op == IROp.Mul {
                                    ovf_now = ma_mul_ovf(ca, cb)
                                    g_ma_vreg_cval[d] = ca * cb
                                } else {
                                    ovf_now = ma_shl_ovf(ca, cb)
                                    if cb >= 0 && cb < 64 { g_ma_vreg_cval[d] = ca << cb }
                                    else                  { g_ma_vreg_cval[d] = 0 }
                                }
                                let cv = ma_clamp_rng(g_ma_vreg_cval[d])
                                g_ma_vreg_rlo[d] = cv; g_ma_vreg_rhi[d] = cv
                                if g_ma_vreg_cval[d] == 0 { g_ma_is_zero[d] = 1 }
                                if ovf_now || g_ma_vreg_ovf[av] == MA_OVF_DEF || g_ma_vreg_ovf[bv] == MA_OVF_DEF {
                                    g_ma_vreg_ovf[d] = MA_OVF_DEF
                                } else {
                                    g_ma_vreg_ovf[d] = MA_OVF_NONE
                                }
                            } else {
                                if g_ma_vreg_ovf[av] == MA_OVF_DEF || g_ma_vreg_ovf[bv] == MA_OVF_DEF {
                                    g_ma_vreg_ovf[d] = MA_OVF_DEF
                                } else if sc > 0 && var_v >= 0 && g_ma_vreg_ovf[var_v] == MA_OVF_NONE &&
                                          g_ma_vreg_rlo[var_v] >= 0 && g_ma_vreg_rhi[var_v] < MA_FIN_HI &&
                                          g_ma_vreg_rhi[var_v] <= MA_MAX_ALLOC_BYTES / sc {
                                    g_ma_vreg_ovf[d] = MA_OVF_NONE
                                } else {
                                    g_ma_vreg_ovf[d] = MA_OVF_MAY
                                }
                            }
                        }
                    } else if op == IROp.BitNot {
                        if inst.dst >= 0 && inst.a >= 0 {
                            let d = inst.dst
                            let av = inst.a
                            if g_ma_vreg_ckn[av] != 0 {
                                g_ma_vreg_ckn[d] = 1
                                g_ma_vreg_cval[d] = ~g_ma_vreg_cval[av]
                                let cv = ma_clamp_rng(g_ma_vreg_cval[d])
                                g_ma_vreg_rlo[d] = cv
                                g_ma_vreg_rhi[d] = cv
                            }
                        }
                    } else if op == IROp.Neg {
                        if inst.dst >= 0 && inst.a >= 0 {
                            let d = inst.dst
                            let av = inst.a
                            g_ma_vreg_rlo[d] = ma_rng_sub(0, g_ma_vreg_rhi[av])
                            g_ma_vreg_rhi[d] = ma_rng_sub(0, g_ma_vreg_rlo[av])
                            if g_ma_vreg_ckn[av] != 0 {
                                g_ma_vreg_ckn[d] = 1
                                g_ma_vreg_cval[d] = -g_ma_vreg_cval[av]
                                if g_ma_vreg_cval[av] == (-9223372036854775807 - 1) {
                                    g_ma_vreg_ovf[d] = MA_OVF_DEF
                                }
                            }
                        }
                    } else if op == IROp.Select {
                        if inst.dst >= 0 && inst.b >= 0 && inst.aux >= 0 {
                            let d = inst.dst
                            ma_mask_copy(g_ma_vreg_mask, d, g_ma_vreg_mask, inst.b, nw)
                            ma_mask_or_into(g_ma_vreg_mask, d, g_ma_vreg_mask, inst.aux, nw)
                            g_ma_vreg_aid[d] = g_ma_vreg_aid[inst.b]
                            if g_ma_vreg_aid[d] < 0 { g_ma_vreg_aid[d] = g_ma_vreg_aid[inst.aux] }
                            g_ma_vreg_st[d] = ma_vreg_eff_st(inst.b, aid_cnt) | ma_vreg_eff_st(inst.aux, aid_cnt)
                            g_ma_vreg_loc[d] = g_ma_vreg_loc[inst.b] | g_ma_vreg_loc[inst.aux]
                            g_ma_vreg_null[d] = g_ma_vreg_null[inst.b] | g_ma_vreg_null[inst.aux]
                            var slo = g_ma_vreg_rlo[inst.b]
                            if g_ma_vreg_rlo[inst.aux] < slo { slo = g_ma_vreg_rlo[inst.aux] }
                            var shi = g_ma_vreg_rhi[inst.b]
                            if g_ma_vreg_rhi[inst.aux] > shi { shi = g_ma_vreg_rhi[inst.aux] }
                            g_ma_vreg_rlo[d] = slo; g_ma_vreg_rhi[d] = shi
                            if g_ma_vreg_off_st[inst.b] == g_ma_vreg_off_st[inst.aux] && g_ma_vreg_off_val[inst.b] == g_ma_vreg_off_val[inst.aux] {
                                g_ma_vreg_off_st[d] = g_ma_vreg_off_st[inst.b]
                                g_ma_vreg_off_val[d] = g_ma_vreg_off_val[inst.b]
                            } else {
                                g_ma_vreg_off_st[d] = MA_OFF_MAYBE
                                g_ma_vreg_off_val[d] = 0
                            }
                            if g_ma_vreg_fn[inst.b] == g_ma_vreg_fn[inst.aux] { g_ma_vreg_fn[d] = g_ma_vreg_fn[inst.b] }
                            else { g_ma_vreg_fn[d] = -2 }
                        }
                    } else if op == IROp.LNot {
                        if inst.dst >= 0 && inst.a >= 0 {
                            if g_ma_cmp_v[inst.a] >= 0 {
                                g_ma_cmp_v[inst.dst] = g_ma_cmp_v[inst.a]
                                g_ma_cmp_eq[inst.dst] = 1 - g_ma_cmp_eq[inst.a]
                            }
                            if g_ma_cmp_op[inst.a] != 0 {
                                g_ma_cmp_op[inst.dst] = ma_invert_cmp_op(g_ma_cmp_op[inst.a])
                                g_ma_cmp_a[inst.dst] = g_ma_cmp_a[inst.a]
                                g_ma_cmp_b[inst.dst] = g_ma_cmp_b[inst.a]
                            }
                        }
                    } else if op == IROp.Eq || op == IROp.Ne || op == IROp.SLt || op == IROp.SLe ||
                              op == IROp.SGt || op == IROp.SGe || op == IROp.ULt || op == IROp.ULe ||
                              op == IROp.UGt || op == IROp.UGe {
                        if inst.dst >= 0 && inst.a >= 0 && inst.b >= 0 {
                            g_ma_cmp_op[inst.dst] = op
                            g_ma_cmp_a[inst.dst] = inst.a
                            g_ma_cmp_b[inst.dst] = inst.b
                            if op == IROp.Eq || op == IROp.Ne {
                                if g_ma_is_zero[inst.b] != 0 {
                                    g_ma_cmp_v[inst.dst] = inst.a
                                    g_ma_cmp_eq[inst.dst] = (op == IROp.Eq) as i64
                                } else if g_ma_is_zero[inst.a] != 0 {
                                    g_ma_cmp_v[inst.dst] = inst.b
                                    g_ma_cmp_eq[inst.dst] = (op == IROp.Eq) as i64
                                }
                            }
                        }
                    } else if op == IROp.BoundsTrap {
                        if inst.a >= 0 && inst.b >= 0 {
                            let iv_lo = g_ma_vreg_rlo[inst.a]
                            let iv_hi = g_ma_vreg_rhi[inst.a]
                            let lv_lo = g_ma_vreg_rlo[inst.b]
                            let lv_hi = g_ma_vreg_rhi[inst.b]
                            var b_slot: i64 = -1
                            if g_ma_vreg_is_lea[inst.b] == 0 { b_slot = g_ma_vreg_sslot[inst.b] }
                            var is_oob_err: bool = false
                            if lv_hi >= 0 && lv_hi < MA_FIN_HI && (iv_lo >= lv_hi || (iv_hi < MA_FIN_HI && iv_hi < 0)) {
                                is_oob_err = true
                                if phase == 1 { audit_diag(fi, MA_CAT_OOB, true, inst.line, "compile-time index out of bounds", 0) }
                            } else if iv_lo >= 0 && lv_lo >= 0 && iv_hi < MA_FIN_HI && iv_hi < lv_lo {
                                if phase == 1 { inst.proof = inst.proof | PRF_INBOUNDS }
                            } else if iv_lo >= 0 && b_slot >= 0 && g_ma_vreg_rlt_s[inst.a] == b_slot &&
                                      g_ma_vreg_rlt_sc[inst.a] == 1 && g_ma_vreg_rlt_o[inst.a] <= 0 {
                                if phase == 1 { inst.proof = inst.proof | PRF_INBOUNDS }
                            } else if b_slot >= 0 && g_ma_vreg_req_s[inst.a] == b_slot &&
                                      g_ma_vreg_req_sc[inst.a] == 1 && g_ma_vreg_req_a[inst.a] >= 0 {
                                is_oob_err = true
                                if phase == 1 { audit_diag(fi, MA_CAT_OOB, true, inst.line, "compile-time symbolic index out of bounds", 0) }
                            }
                            // Passing BoundsTrap dominates the immediately following address arithmetic
                            if !is_oob_err {
                                if g_ma_vreg_rlo[inst.a] < 0 { g_ma_vreg_rlo[inst.a] = 0 }
                                if lv_hi > 0 && lv_hi < MA_FIN_HI && lv_hi - 1 < g_ma_vreg_rhi[inst.a] {
                                    g_ma_vreg_rhi[inst.a] = lv_hi - 1
                                }
                            }
                        }
                    } else if op == IROp.Load || op == IROp.LoadIdx {
                        if phase == 1 && inst.a >= 0 {
                            let disp_v: i64 = inst.imm
                            var acc_w: i64 = type_sizeof(inst.tid)
                            if op == IROp.LoadIdx { acc_w = 0 }
                            let prf = ma_check_ptr_deref(fi, inst.a, disp_v, acc_w, true, aid_cnt, sstart, scnt, inst.line,
                                "definite use-after-free on pointer read",
                                "potential use-after-free on pointer read")
                            inst.proof = inst.proof | prf
                        }
                        // Field-sensitive heap/struct/slice alias read
                        if inst.dst >= 0 {
                            let d = inst.dst
                            g_ma_vreg_aid[d] = -1
                            ma_mask_zero(g_ma_vreg_mask, d)
                            g_ma_vreg_st[d] = MA_NONE
                            g_ma_vreg_loc[d] = 0
                            g_ma_vreg_null[d] = MA_NULL_NONE
                            g_ma_vreg_off_st[d] = MA_OFF_ZERO
                            g_ma_vreg_off_val[d] = 0
                            g_ma_vreg_rlo[d] = MA_INF_LO
                            g_ma_vreg_rhi[d] = MA_INF_HI
                            g_ma_vreg_rlt_s[d] = -1
                            g_ma_vreg_req_s[d] = -1
                            g_ma_vreg_ckn[d] = 0
                            if type_is_unsigned(inst.tid) && type_is_int(inst.tid) {
                                g_ma_vreg_rlo[d] = 0
                                let lw = type_sizeof(inst.tid)
                                if lw == 1      { g_ma_vreg_rhi[d] = 255 }
                                else if lw == 2 { g_ma_vreg_rhi[d] = 65535 }
                                else if lw == 4 { g_ma_vreg_rhi[d] = 4294967295 }
                            }
                            if op == IROp.Load && inst.a >= 0 && g_ma_vreg_is_lea[inst.a] != 0 &&
                               g_ma_vreg_sslot[inst.a] >= 0 && g_ma_vreg_sslot[inst.a] < scnt &&
                               g_ma_vreg_off_st[inst.a] != MA_OFF_MAYBE && (g_ma_vreg_off_val[inst.a] + inst.imm) == 8 {
                                let ssl = g_ma_vreg_sslot[inst.a]
                                let sstid = g_all_slots[sstart + ssl].type_id
                                if sstid >= 0 && g_types[sstid].kind == TypeKind.Slice {
                                    let rlo = g_ma_cur_rlo[ssl]
                                    let rhi = g_ma_cur_rhi[ssl]
                                    g_ma_vreg_rlo[d] = rlo
                                    g_ma_vreg_rhi[d] = rhi
                                    if rlo == rhi && rlo > MA_FIN_LO && rhi < MA_FIN_HI {
                                        g_ma_vreg_ckn[d] = 1
                                        g_ma_vreg_cval[d] = rlo
                                    }
                                }
                            }
                            if op == IROp.Load && hf_cnt > 0 && type_is_ptr(inst.tid) && inst.a >= 0 {
                                var okind: i64 = 0; var oid: i64 = 0; var ooff: i64 = 0
                                if ma_resolve_obj_key(inst.a, inst.imm, aid_cnt, &okind, &oid, &ooff) {
                                    let hi = ma_hf_find(hf_cnt, okind, oid, ooff)
                                    if hi >= 0 && (g_ma_cur_hf_aid[hi] >= 0 || ma_mask_nonzero(&g_ma_cur_hf_mask[0], hi, nw)) {
                                        g_ma_vreg_aid[d] = g_ma_cur_hf_aid[hi]
                                        ma_mask_copy(g_ma_vreg_mask, d, &g_ma_cur_hf_mask[0], hi, nw)
                                        g_ma_vreg_st[d] = g_ma_cur_hf_st[hi]
                                        g_ma_vreg_null[d] = g_ma_cur_hf_null[hi]
                                        g_ma_vreg_off_st[d] = g_ma_cur_hf_off_st[hi]
                                        g_ma_vreg_off_val[d] = g_ma_cur_hf_off_val[hi]
                                    }
                                }
                            }
                        }
                    } else if op == IROp.Store || op == IROp.StoreIdx {
                        if phase == 1 && inst.a >= 0 {
                            let disp_v: i64 = inst.imm
                            var acc_w: i64 = type_sizeof(inst.tid)
                            if op == IROp.StoreIdx { acc_w = 0 }
                            let prf = ma_check_ptr_deref(fi, inst.a, disp_v, acc_w, false, aid_cnt, sstart, scnt, inst.line,
                                "definite use-after-free on pointer write",
                                "potential use-after-free on pointer write")
                            inst.proof = inst.proof | prf
                        }
                        // Update per-aid definite initialization lattice on heap stores
                        if inst.a >= 0 {
                            let daid = g_ma_vreg_aid[inst.a]
                            if daid >= 0 && daid < aid_cnt &&
                               (!ma_mask_nonzero(g_ma_vreg_mask, inst.a, nw) || ma_mask_is_singleton(g_ma_vreg_mask, inst.a, daid, nw)) {
                                let wbytes = type_sizeof(inst.tid)
                                let dost = g_ma_vreg_off_st[inst.a]
                                let dov  = g_ma_vreg_off_val[inst.a]
                                if op == IROp.Store && wbytes > 0 && (dost == MA_OFF_ZERO || (dost == MA_OFF_NONZERO && dov != 0)) {
                                    g_ma_cur_init_any[daid] = g_ma_cur_init_any[daid] | 1
                                    let eoff = dov + inst.imm
                                    var wmask: u64 = 0 as u64
                                    var may_mask: u64 = 0 as u64
                                    if g_ma_aid_size_kn[daid] != 0 {
                                        wmask = ma_init_bits_for(g_ma_aid_size_val[daid], eoff, wbytes)
                                        may_mask = ma_init_may_bits_for(g_ma_aid_size_val[daid], eoff, wbytes)
                                    } else if eoff >= 0 && eoff + wbytes <= 64 {
                                        wmask = ma_byte_mask(eoff, wbytes)
                                        may_mask = wmask
                                    }
                                    if wmask != (0 as u64) {
                                        g_ma_cur_init_must[daid] = g_ma_cur_init_must[daid] | wmask
                                        if g_ma_aid_size_kn[daid] != 0 && g_ma_aid_size_val[daid] > 0 && g_ma_aid_size_val[daid] <= 512 {
                                            let sh = ma_init_chunk_shift(g_ma_aid_size_val[daid])
                                            let nchunks = (g_ma_aid_size_val[daid] + (1 << sh) - 1) >> sh
                                            let full = ma_full_mask(nchunks)
                                            if full != (0 as u64) && (g_ma_cur_init_must[daid] & full) == full {
                                                g_ma_cur_init_all[daid] = 1
                                                g_ma_aid_full_init[daid] = 1
                                            }
                                        }
                                    }
                                    if may_mask != (0 as u64) {
                                        g_ma_cur_init_may[daid] = g_ma_cur_init_may[daid] | may_mask
                                    }
                                    if g_ma_aid_size_kn[daid] != 0 && g_ma_aid_size_val[daid] > 262144 {
                                        g_ma_cur_init_all[daid] = 1
                                        g_ma_aid_full_init[daid] = 1
                                    }
                                } else {
                                    g_ma_cur_init_any[daid] = g_ma_cur_init_any[daid] | 2
                                    g_ma_cur_init_may[daid] = ~(0 as u64)
                                    if g_ma_aid_size_kn[daid] != 0 && g_ma_aid_size_val[daid] > 262144 {
                                        g_ma_cur_init_all[daid] = 1
                                        g_ma_aid_full_init[daid] = 1
                                    }
                                }
                            }
                        }
                        var val_v = inst.b
                        if op == IROp.StoreIdx { val_v = inst.sret }
                        if op == IROp.Store && inst.a >= 0 && val_v >= 0 && g_ma_vreg_is_lea[inst.a] != 0 &&
                           g_ma_vreg_sslot[inst.a] >= 0 && g_ma_vreg_sslot[inst.a] < scnt &&
                           g_ma_vreg_off_st[inst.a] != MA_OFF_MAYBE && (g_ma_vreg_off_val[inst.a] + inst.imm) == 8 {
                            let dsl = g_ma_vreg_sslot[inst.a]
                            let dstid = g_all_slots[sstart + dsl].type_id
                            if dstid >= 0 && g_types[dstid].kind == TypeKind.Slice {
                                g_ma_cur_rlo[dsl] = g_ma_vreg_rlo[val_v]
                                g_ma_cur_rhi[dsl] = g_ma_vreg_rhi[val_v]
                            }
                        }
                        if val_v >= 0 {
                            let vaid = g_ma_vreg_aid[val_v]
                            let vhas_m = ma_mask_nonzero(g_ma_vreg_mask, val_v, nw)
                            // Check if storing an already-freed pointer value
                            if phase == 1 && (vaid >= 0 || vhas_m) {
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
                            // Field-sensitive heap/struct/slice alias tracking (keeps aid live for local/heap fields!)
                            var okind: i64 = 0; var oid: i64 = 0; var ooff: i64 = 0
                            let has_key = (op == IROp.Store && inst.a >= 0 && ma_resolve_obj_key(inst.a, inst.imm, aid_cnt, &okind, &oid, &ooff))
                            if vaid >= 0 || vhas_m {
                                ma_mark_aid_escaped(vaid, g_ma_vreg_mask, val_v, aid_cnt)
                                // Self-referential heap link (e.g. nd.next = head where both are from the same alloc site):
                                // treat as summary recursive chain (escape to MA_OTHER, do not alias cur.next == cur).
                                let is_self_link = has_key && okind == MA_HF_HEAP && oid >= 0 &&
                                                   (oid == vaid || (vhas_m && ma_mask_has_bit(g_ma_vreg_mask, val_v, oid)))
                                if is_self_link && oid < aid_cnt { g_ma_aid_escaped[oid] = 2 }
                                var recorded_hf: bool = false
                                if has_key && !is_self_link {
                                    let hi = ma_hf_find_or_add(&hf_cnt, okind, oid, ooff, blk_cnt)
                                    if hi >= 0 {
                                        g_ma_cur_hf_aid[hi] = vaid
                                        ma_mask_copy(&g_ma_cur_hf_mask[0], hi, g_ma_vreg_mask, val_v, nw)
                                        g_ma_cur_hf_st[hi] = ma_vreg_eff_st(val_v, aid_cnt)
                                        g_ma_cur_hf_null[hi] = g_ma_vreg_null[val_v]
                                        g_ma_cur_hf_off_st[hi] = g_ma_vreg_off_st[val_v]
                                        g_ma_cur_hf_off_val[hi] = g_ma_vreg_off_val[val_v]
                                        recorded_hf = true
                                    }
                                }
                                // Escape ownership to MA_OTHER when stored to global, param ptr, unknown ptr, or already-escaped heap obj
                                var do_other: bool = !recorded_hf || is_self_link
                                if recorded_hf {
                                    if okind == MA_HF_PARAM { do_other = true }
                                    else if okind == MA_HF_HEAP && oid >= 0 && oid < aid_cnt && g_ma_cur_st[oid] == MA_OTHER { do_other = true }
                                }
                                if do_other {
                                    if vaid >= 0 && vaid < aid_cnt && g_ma_cur_st[vaid] != MA_FREED {
                                        g_ma_cur_st[vaid] = MA_OTHER
                                    }
                                    if vhas_m {
                                        var lim = aid_cnt
                                        if lim > 255 { lim = 255 }
                                        var ma: i64 = 0
                                        while ma < lim {
                                            if ma_mask_has_bit(g_ma_vreg_mask, val_v, ma) && g_ma_cur_st[ma] != MA_FREED {
                                                g_ma_cur_st[ma] = MA_OTHER
                                            }
                                            ma += 1
                                        }
                                    }
                                }
                            } else if has_key && hf_cnt > 0 {
                                // Overwriting tracked field with non-tracked value (e.g. null) clears field alias
                                let hi = ma_hf_find(hf_cnt, okind, oid, ooff)
                                if hi >= 0 {
                                    g_ma_cur_hf_aid[hi] = -1
                                    ma_mask_zero(&g_ma_cur_hf_mask[0], hi)
                                    g_ma_cur_hf_st[hi] = MA_NONE
                                    g_ma_cur_hf_null[hi] = MA_NULL_NONE
                                }
                            }
                        }
                    } else if op >= IROp.AtomicLoad && op <= IROp.AtomicFetchXor {
                        if phase == 1 && inst.a >= 0 {
                            let is_ld = (op == IROp.AtomicLoad)
                            let prf = ma_check_ptr_deref(fi, inst.a, 0, type_sizeof(inst.tid), is_ld, aid_cnt, sstart, scnt, inst.line,
                                "definite use-after-free in atomic memory operation",
                                "potential use-after-free in atomic memory operation")
                            inst.proof = inst.proof | prf
                        }
                        if op != IROp.AtomicLoad && inst.a >= 0 {
                            let daid = g_ma_vreg_aid[inst.a]
                            if daid >= 0 && daid < aid_cnt { g_ma_cur_init_any[daid] = 1 }
                        }
                    } else if op == IROp.Memcpy || op == IROp.Memzero {
                        if phase == 1 && inst.a >= 0 {
                            let prf_d = ma_check_ptr_deref(fi, inst.a, 0, inst.imm, false, aid_cnt, sstart, scnt, inst.line,
                                "definite use-after-free in memory copy/zero",
                                "potential use-after-free in memory copy/zero")
                            if op == IROp.Memzero { inst.proof = inst.proof | prf_d }
                            else if inst.b >= 0 {
                                let prf_s = ma_check_ptr_deref(fi, inst.b, 0, inst.imm, false, aid_cnt, sstart, scnt, inst.line,
                                    "definite use-after-free in memory copy source",
                                    "potential use-after-free in memory copy source")
                                // Catch copying from a completely uninitialized heap allocation (zero struct-padding FPs)
                                let said = g_ma_vreg_aid[inst.b]
                                if said >= 0 && said < aid_cnt && g_ma_aid_raw_uninit[said] != 0 &&
                                   g_ma_cur_st[said] == MA_ALIVE && g_ma_cur_init_all[said] == 0 && g_ma_cur_init_any[said] == 0 {
                                    audit_diag(fi, MA_CAT_UNINIT, true, inst.line, "copying from uninitialized heap allocation", g_ma_aid_alloc_line[said])
                                    g_ma_aid_uninit_rd[said] = 1
                                }
                                inst.proof = inst.proof | (prf_d & prf_s)
                            }
                        }
                        // Mark destination heap allocation initialized
                        if inst.a >= 0 {
                            let daid = g_ma_vreg_aid[inst.a]
                            if daid >= 0 && daid < aid_cnt {
                                g_ma_cur_init_any[daid] = g_ma_cur_init_any[daid] | 2
                                g_ma_cur_init_may[daid] = ~(0 as u64)
                                if g_ma_vreg_off_st[inst.a] == MA_OFF_ZERO &&
                                   (g_ma_aid_size_kn[daid] == 0 || inst.imm >= g_ma_aid_size_val[daid]) {
                                    g_ma_cur_init_all[daid] = 1
                                    g_ma_aid_full_init[daid] = 1
                                }
                            }
                        }
                        if op == IROp.Memcpy && inst.b >= 0 {
                            // Propagate Slice length range across aggregate Memcpy
                            if inst.a >= 0 && g_ma_vreg_is_lea[inst.a] != 0 && g_ma_vreg_is_lea[inst.b] != 0 &&
                               g_ma_vreg_sslot[inst.a] >= 0 && g_ma_vreg_sslot[inst.a] < scnt &&
                               g_ma_vreg_sslot[inst.b] >= 0 && g_ma_vreg_sslot[inst.b] < scnt {
                                let dsl = g_ma_vreg_sslot[inst.a]; let ssl = g_ma_vreg_sslot[inst.b]
                                let dtid = g_all_slots[sstart + dsl].type_id
                                let stid = g_all_slots[sstart + ssl].type_id
                                if dtid >= 0 && g_types[dtid].kind == TypeKind.Slice && stid >= 0 && g_types[stid].kind == TypeKind.Slice {
                                    g_ma_cur_rlo[dsl] = g_ma_cur_rlo[ssl]
                                    g_ma_cur_rhi[dsl] = g_ma_cur_rhi[ssl]
                                }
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
                            // Propagate tracked heap-field bindings across local aggregate Memcpy (or escape on copy to global/param)
                            if hf_cnt > 0 && g_ma_vreg_is_lea[inst.b] != 0 && g_ma_vreg_sslot[inst.b] >= 0 && g_ma_vreg_sslot[inst.b] < scnt {
                                let ssl = g_ma_vreg_sslot[inst.b]
                                if inst.a >= 0 && g_ma_vreg_is_lea[inst.a] != 0 && g_ma_vreg_sslot[inst.a] >= 0 && g_ma_vreg_sslot[inst.a] < scnt {
                                    let dsl = g_ma_vreg_sslot[inst.a]
                                    let snap_cnt = hf_cnt
                                    var hi: i64 = 0
                                    while hi < snap_cnt {
                                        if g_ma_hf_kind[hi] == MA_HF_LOCAL && g_ma_hf_id[hi] == ssl {
                                            let dhi = ma_hf_find_or_add(&hf_cnt, MA_HF_LOCAL, dsl, g_ma_hf_off[hi], blk_cnt)
                                            if dhi >= 0 {
                                                g_ma_cur_hf_aid[dhi] = g_ma_cur_hf_aid[hi]
                                                ma_mask_copy(&g_ma_cur_hf_mask[0], dhi, &g_ma_cur_hf_mask[0], hi, nw)
                                                g_ma_cur_hf_st[dhi] = g_ma_cur_hf_st[hi]
                                                g_ma_cur_hf_null[dhi] = g_ma_cur_hf_null[hi]
                                                g_ma_cur_hf_off_st[dhi] = g_ma_cur_hf_off_st[hi]
                                                g_ma_cur_hf_off_val[dhi] = g_ma_cur_hf_off_val[hi]
                                            }
                                        }
                                        hi += 1
                                    }
                                } else {
                                    ma_escape_obj_fields(hf_cnt, MA_HF_LOCAL, ssl, aid_cnt, true, 0)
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
                        var role: i64 = audit_eff_call_role(inst, &role_arg, &role_may)
                        let cfl = ma_call_flags(inst)
                        var ind_cfi: i64 = -1
                        // Resolve statically known CallInd target OR effect-qualified fn pointer type
                        if op == IROp.CallInd && inst.a >= 0 {
                            let cfi = g_ma_vreg_fn[inst.a]
                            if cfi >= 0 && cfi < g_func_cnt {
                                ind_cfi = cfi
                                if phase == 1 { inst.proof = inst.proof | PRF_CFI_KNOWN }
                                if g_funcs[cfi].alloc_role != AllocRole.None {
                                    role = g_funcs[cfi].alloc_role
                                    role_arg = g_funcs[cfi].alloc_arg
                                    role_may = 0
                                } else if g_ma_sum_ret_alloc[cfi] != 0 {
                                    role = AllocRole.Alloc
                                } else if g_ma_sum_param_role[cfi] != AllocRole.None {
                                    role = g_ma_sum_param_role[cfi]
                                    role_arg = g_ma_sum_param_arg[cfi]
                                    role_may = g_ma_sum_param_may[cfi]
                                }
                            } else {
                                let teff = (inst.proof >> 24) & 255
                                if teff != 0 {
                                    role = teff & 7
                                    role_arg = (teff >> 4) & 15
                                    role_may = 0
                                } else if phase == 1 && g_mem_strict_static != 0 {
                                    // Under --mem-strict-static, warn/error on unresolved indirect call taking owned heap ptr
                                    var ia: i64 = 0
                                    while ia < acnt {
                                        let iav = g_pass_arg_a[ia]
                                        if iav >= 0 && (g_ma_vreg_aid[iav] >= 0 || ma_mask_nonzero(g_ma_vreg_mask, iav, nw)) {
                                            audit_diag(fi, MA_CAT_INDIRECT, true, inst.line, "unresolved indirect call on owned heap pointer without effect qualification", 0)
                                            break
                                        }
                                        ia += 1
                                    }
                                }
                            }
                        }
                        var realloc_old_aid: i64 = -1
                        var realloc_old_mask: [4]u64
                        realloc_old_mask[0] = 0 as u64; realloc_old_mask[1] = 0 as u64
                        realloc_old_mask[2] = 0 as u64; realloc_old_mask[3] = 0 as u64
                        var realloc_old_has_m: bool = false
                        var realloc_old_st: i64 = MA_NONE
                        var realloc_old_slot: i64 = -1
                        var alloc_sz_kn: i64 = 0
                        var alloc_sz_val: i64 = 0
                        var alloc_sz_slot: i64 = -1
                        var alloc_sz_scale: i64 = 0
                        var alloc_sz_add: i64 = 0

                        // Check allocation-size overflow, symbolic size & negative size + stamp PRF_NO_OVERFLOW
                        var sz_arg_v: i64 = -1
                        var sz_role = role
                        if sz_role == AllocRole.None && (cfl & MF_REGION_ALLOC) != 0 { sz_role = AllocRole.Alloc }
                        let sz_arg_i = ma_call_size_arg(inst, sz_role)
                        if (role == AllocRole.Alloc || role == AllocRole.Realloc || (cfl & MF_REGION_ALLOC) != 0) && sz_arg_i >= 0 && sz_arg_i < acnt {
                            sz_arg_v = g_pass_arg_a[sz_arg_i]
                        }
                        if sz_arg_v >= 0 {
                            if g_ma_vreg_req_s[sz_arg_v] >= 0 && g_ma_vreg_req_sc[sz_arg_v] > 0 {
                                alloc_sz_slot  = g_ma_vreg_req_s[sz_arg_v]
                                alloc_sz_scale = g_ma_vreg_req_sc[sz_arg_v]
                                alloc_sz_add   = g_ma_vreg_req_a[sz_arg_v]
                            }
                            if g_ma_vreg_ckn[sz_arg_v] != 0 && g_ma_vreg_ovf[sz_arg_v] == MA_OVF_NONE {
                                let sv = g_ma_vreg_cval[sz_arg_v]
                                if sv >= 0 && sv <= MA_MAX_ALLOC_BYTES {
                                    alloc_sz_kn = 1
                                    alloc_sz_val = sv
                                    if phase == 1 { inst.proof = inst.proof | PRF_NO_OVERFLOW }
                                }
                            } else if g_ma_vreg_ovf[sz_arg_v] == MA_OVF_NONE &&
                                      g_ma_vreg_rlo[sz_arg_v] >= 0 && g_ma_vreg_rhi[sz_arg_v] <= MA_MAX_ALLOC_BYTES {
                                if phase == 1 { inst.proof = inst.proof | PRF_NO_OVERFLOW }
                            }
                            if phase == 1 {
                                if g_ma_vreg_ovf[sz_arg_v] == MA_OVF_DEF {
                                    audit_diag(fi, MA_CAT_ALLOC_OVF, true, inst.line, "compile-time integer overflow in allocation size", 0)
                                } else if (g_ma_vreg_ckn[sz_arg_v] != 0 && g_ma_vreg_cval[sz_arg_v] < 0) ||
                                          (g_ma_vreg_rhi[sz_arg_v] < 0) {
                                    if role == AllocRole.Realloc {
                                        audit_diag(fi, MA_CAT_ALLOC_OVF, true, inst.line, "negative constant reallocation size", 0)
                                    } else {
                                        audit_diag(fi, MA_CAT_ALLOC_OVF, true, inst.line, "negative constant allocation size", 0)
                                    }
                                } else if (g_ma_vreg_ckn[sz_arg_v] != 0 && g_ma_vreg_cval[sz_arg_v] > MA_MAX_ALLOC_BYTES) ||
                                          (g_ma_vreg_rlo[sz_arg_v] > MA_MAX_ALLOC_BYTES) {
                                    audit_diag(fi, MA_CAT_ALLOC_OVF, true, inst.line, "allocation size exceeds maximum allowed limit (possible overflow)", 0)
                                } else if g_mem_strict_static != 0 &&
                                          (g_ma_vreg_ovf[sz_arg_v] == MA_OVF_MAY || g_ma_vreg_rlo[sz_arg_v] < 0 || g_ma_vreg_rhi[sz_arg_v] > MA_MAX_ALLOC_BYTES) {
                                    audit_diag(fi, MA_CAT_ALLOC_OVF, true, inst.line, "unbounded arithmetic in allocation size may overflow", 0)
                                }
                            }
                        }

                        // Resolve region owner key if this is a @region_* operation
                        var reg_key: i64 = -1
                        var reg_lsl: i64 = -1
                        if (cfl & (MF_REGION_INIT | MF_REGION_ALLOC | MF_REGION_RESET | MF_REGION_DESTROY)) != 0 {
                            let ra = ma_call_res_arg(inst)
                            if ra >= 0 && ra < acnt && g_pass_arg_a[ra] >= 0 {
                                let rav = g_pass_arg_a[ra]
                                if g_ma_vreg_is_lea[rav] != 0 && g_ma_vreg_sslot[rav] >= 0 && g_ma_vreg_sslot[rav] < scnt {
                                    reg_lsl = g_ma_vreg_sslot[rav]
                                    reg_key = reg_lsl
                                } else if (g_ma_vreg_loc[rav] & MA_LOC_PARAM_PTR) != 0 && g_ma_vreg_sslot[rav] >= 0 {
                                    reg_key = 10000 + g_ma_vreg_sslot[rav]
                                }
                            }
                        }
                        if (cfl & MF_REGION_INIT) != 0 && reg_lsl >= 0 && g_ma_inst_aid[k] >= 0 {
                            let rh_aid = g_ma_inst_aid[k]
                            g_ma_aid_escaped[rh_aid] = 1
                            let hi = ma_hf_find_or_add(&hf_cnt, MA_HF_LOCAL, reg_lsl, -1, blk_cnt)
                            if hi >= 0 {
                                g_ma_cur_st[rh_aid] = MA_ALIVE
                                g_ma_cur_hf_aid[hi] = rh_aid
                                ma_mask_set_single(&g_ma_cur_hf_mask[0], hi, rh_aid)
                                g_ma_cur_hf_st[hi] = MA_ALIVE
                                g_ma_cur_hf_null[hi] = MA_NULL_NO
                            } else {
                                g_ma_cur_st[rh_aid] = MA_OTHER
                            }
                        } else if (cfl & (MF_REGION_RESET | MF_REGION_DESTROY)) != 0 && reg_key >= 0 {
                            // Invalidate all allocations owned by this region
                            var ra2: i64 = 0
                            while ra2 < aid_cnt {
                                if g_ma_aid_region[ra2] == reg_key {
                                    g_ma_cur_st[ra2] = MA_FREED
                                    if g_ma_aid_free_line[ra2] == 0 { g_ma_aid_free_line[ra2] = inst.line }
                                    var ss2: i64 = 0
                                    while ss2 < scnt {
                                        if g_ma_cur_said[ss2] == ra2 { g_ma_cur_sst[ss2] = MA_FREED }
                                        ss2 += 1
                                    }
                                    var hi2: i64 = 0
                                    while hi2 < hf_cnt {
                                        if g_ma_cur_hf_aid[hi2] == ra2 { g_ma_cur_hf_st[hi2] = MA_FREED }
                                        hi2 += 1
                                    }
                                }
                                ra2 += 1
                            }
                            if (cfl & MF_REGION_DESTROY) != 0 && reg_lsl >= 0 && hf_cnt > 0 {
                                let hi = ma_hf_find(hf_cnt, MA_HF_LOCAL, reg_lsl, -1)
                                if hi >= 0 {
                                    let rha = g_ma_cur_hf_aid[hi]
                                    if rha >= 0 && rha < aid_cnt {
                                        if phase == 1 && g_ma_cur_st[rha] == MA_FREED {
                                            audit_diag(fi, MA_CAT_DFREE, true, inst.line, "definite double-destroy of region/arena", g_ma_aid_free_line[rha])
                                        }
                                        g_ma_cur_st[rha] = MA_FREED
                                        g_ma_cur_hf_st[hi] = MA_FREED
                                        if g_ma_aid_free_line[rha] == 0 { g_ma_aid_free_line[rha] = inst.line }
                                    }
                                }
                            }
                        }

                        // Apply inferred container field effects (vec_init/free/push, map_init/free, strbuf, pool)
                        var feff_handled_arg: i64 = -1
                        if op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt && g_ma_sum_feff_cnt[inst.imm] > 0 {
                            let cfi = inst.imm
                            let cfc = g_ma_sum_feff_cnt[cfi]
                            var fj: i64 = 0
                            while fj < cfc {
                                let fp = g_ma_sum_feff_param[cfi * MA_MAX_FEFF + fj]
                                let fo = g_ma_sum_feff_off[cfi * MA_MAX_FEFF + fj]
                                let fk = g_ma_sum_feff_kind[cfi * MA_MAX_FEFF + fj]
                                if fp >= 0 && fp < acnt && g_pass_arg_a[fp] >= 0 {
                                    let fav = g_pass_arg_a[fp]
                                    if g_ma_vreg_is_lea[fav] != 0 && g_ma_vreg_sslot[fav] >= 0 && g_ma_vreg_sslot[fav] < scnt &&
                                       g_ma_vreg_off_st[fav] != MA_OFF_MAYBE {
                                        let flsl = g_ma_vreg_sslot[fav]
                                        let eff_fo = g_ma_vreg_off_val[fav] + fo
                                        if fk == MA_FEFF_ALLOC && fj == 0 && g_ma_inst_aid[k] >= 0 && role == AllocRole.None {
                                            feff_handled_arg = fp
                                            let caid = g_ma_inst_aid[k]
                                            g_ma_aid_escaped[caid] = 1
                                            let hi = ma_hf_find_or_add(&hf_cnt, MA_HF_LOCAL, flsl, eff_fo, blk_cnt)
                                            if hi >= 0 {
                                                g_ma_cur_st[caid] = MA_ALIVE
                                                g_ma_cur_hf_aid[hi] = caid
                                                ma_mask_set_single(&g_ma_cur_hf_mask[0], hi, caid)
                                                g_ma_cur_hf_st[hi] = MA_ALIVE
                                                g_ma_cur_hf_null[hi] = MA_NULL_NO
                                            } else {
                                                g_ma_cur_st[caid] = MA_OTHER
                                            }
                                        } else if fk == MA_FEFF_FREE && hf_cnt > 0 {
                                            feff_handled_arg = fp
                                            let hi = ma_hf_find(hf_cnt, MA_HF_LOCAL, flsl, eff_fo)
                                            if hi >= 0 {
                                                let caid = g_ma_cur_hf_aid[hi]
                                                if caid >= 0 && caid < aid_cnt {
                                                    if phase == 1 && g_ma_cur_st[caid] == MA_FREED {
                                                        audit_diag(fi, MA_CAT_DFREE, true, inst.line, "definite double-free of container", g_ma_aid_free_line[caid])
                                                    }
                                                    g_ma_cur_st[caid] = MA_FREED
                                                    g_ma_cur_hf_st[hi] = MA_FREED
                                                    if g_ma_aid_free_line[caid] == 0 { g_ma_aid_free_line[caid] = inst.line }
                                                }
                                            }
                                        } else if fk == MA_FEFF_USE && hf_cnt > 0 {
                                            feff_handled_arg = fp
                                            let hi = ma_hf_find(hf_cnt, MA_HF_LOCAL, flsl, eff_fo)
                                            if hi >= 0 {
                                                let caid = g_ma_cur_hf_aid[hi]
                                                if phase == 1 && caid >= 0 && caid < aid_cnt && g_ma_cur_st[caid] == MA_FREED {
                                                    audit_diag(fi, MA_CAT_UAF, true, inst.line, "definite use-after-free on container after free", g_ma_aid_free_line[caid])
                                                }
                                            }
                                        }
                                    } else if fk == MA_FEFF_FREE && hf_cnt > 0 && g_ma_vreg_off_st[fav] == MA_OFF_ZERO {
                                        let haid = g_ma_vreg_aid[fav]
                                        if haid >= 0 && haid < aid_cnt {
                                            let hi = ma_hf_find(hf_cnt, MA_HF_HEAP, haid, fo)
                                            if hi >= 0 {
                                                let caid = g_ma_cur_hf_aid[hi]
                                                if caid >= 0 && caid < aid_cnt {
                                                    g_ma_cur_st[caid] = MA_FREED
                                                    g_ma_cur_hf_st[hi] = MA_FREED
                                                    if g_ma_aid_free_line[caid] == 0 { g_ma_aid_free_line[caid] = inst.line }
                                                    ma_escape_obj_fields(hf_cnt, MA_HF_HEAP, caid, aid_cnt, true, 0)
                                                }
                                            }
                                        }
                                    }
                                }
                                fj += 1
                            }
                        }

                        // Verify explicit & built-in FFI memory contracts (@reads/@writes/@inout/@nonnull/@escapes)
                        ma_check_ffi_contracts(fi, inst, acnt, aid_cnt, sstart, scnt, phase)

                        // Collect whole-program caller-to-callee parameter invariants at phase == 1
                        if phase == 1 && g_mem_mode >= 2 && op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt {
                            ma_record_call_facts(inst.imm, acnt, aid_cnt, sstart, scnt, nw)
                        }

                        // Check all passed args for non-heap free, domain mismatch, interior free, double-free, or UAF
                        // Supports simultaneous multi-parameter effects from Tarjan SCC summaries!
                        var ai: i64 = 0
                        while ai < acnt {
                            let av = g_pass_arg_a[ai]
                            if av >= 0 {
                                let aid = g_ma_vreg_aid[av]
                                let ahas_m = ma_mask_nonzero(g_ma_vreg_mask, av, nw)
                                var a_role: i64 = AllocRole.None
                                var a_may: i64 = 0
                                var a_dom: u64 = 0 as u64
                                if (role == AllocRole.Free || role == AllocRole.Realloc || role == AllocRole.Consume) && ai == role_arg {
                                    a_role = role
                                    a_may  = role_may
                                    if op == IROp.CallInd && ind_cfi >= 0 {
                                        a_dom = g_funcs[ind_cfi].alloc_domain
                                        if a_dom == (0 as u64) && ai < MA_MAX_PEFF_ARGS { a_dom = g_ma_sum_pdom[ind_cfi * MA_MAX_PEFF_ARGS + ai] }
                                    } else {
                                        a_dom = ma_call_domain(inst, ai)
                                    }
                                } else if (op == IROp.Call || ind_cfi >= 0) && ai < MA_MAX_PEFF_ARGS {
                                    var sum_fi = ind_cfi
                                    if op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt && g_funcs[inst.imm].alloc_role == AllocRole.None {
                                        sum_fi = inst.imm
                                    }
                                    if sum_fi >= 0 && sum_fi < g_func_cnt {
                                        let pe = g_ma_sum_peff[sum_fi * MA_MAX_PEFF_ARGS + ai]
                                        if (pe & MA_PEFF_MUST_FREE) != 0     { a_role = AllocRole.Free; a_may = 0; a_dom = g_ma_sum_pdom[sum_fi * MA_MAX_PEFF_ARGS + ai] }
                                        else if (pe & MA_PEFF_MAY_FREE) != 0 { a_role = AllocRole.Free; a_may = 1; a_dom = g_ma_sum_pdom[sum_fi * MA_MAX_PEFF_ARGS + ai] }
                                        else if (pe & MA_PEFF_CONSUME) != 0  { a_role = AllocRole.Consume; a_may = 0 }
                                    }
                                }

                                if a_role == AllocRole.Free || a_role == AllocRole.Realloc {
                                    // Catch freeing stack/global/rodata/fn address at compile time
                                    if phase == 1 && (g_ma_vreg_loc[av] & (MA_LOC_STACK | MA_LOC_STATIC)) != 0 {
                                        audit_diag(fi, MA_CAT_DFREE, true, inst.line, "freeing non-heap (stack or static) pointer", 0)
                                    }
                                    // Check allocator domain mismatch (e.g. heap_free(malloc(...)) or heap_free(os_mmap(...)))
                                    if phase == 1 && aid >= 0 && aid < aid_cnt && a_dom != (0 as u64) &&
                                       g_ma_aid_domain[aid] != (0 as u64) && g_ma_aid_domain[aid] != a_dom {
                                        audit_diag(fi, MA_CAT_MISMATCH, true, inst.line, "freeing pointer with mismatched allocator domain", g_ma_aid_alloc_line[aid])
                                        g_ma_aid_bad_free[aid] = 1
                                    }
                                    // Check freeing interior/displaced pointer
                                    let ost = g_ma_vreg_off_st[av]
                                    var is_interior_err: bool = false
                                    if ost == MA_OFF_NONZERO {
                                        is_interior_err = true
                                        if phase == 1 {
                                            audit_diag(fi, MA_CAT_INTERIOR, true, inst.line, "freeing interior pointer (non-zero offset from allocation base)", ma_vreg_ref_free_line(av, aid_cnt))
                                        }
                                        if aid >= 0 && aid < aid_cnt { g_ma_aid_bad_free[aid] = 1 }
                                    } else if ost == MA_OFF_MAYBE {
                                        if phase == 1 {
                                            audit_diag(fi, MA_CAT_INTERIOR, false, inst.line, "potentially freeing interior/displaced pointer", 0)
                                        }
                                        if aid >= 0 && aid < aid_cnt { g_ma_aid_bad_free[aid] = 1 }
                                    } else if phase == 1 {
                                        inst.proof = inst.proof | PRF_EXACT_BASE
                                    }
                                    if !is_interior_err && (aid >= 0 || ahas_m) {
                                        let st = ma_vreg_eff_st(av, aid_cnt)
                                        if phase == 1 {
                                            if st == MA_FREED {
                                                audit_diag(fi, MA_CAT_DFREE, true, inst.line, "definite double-free of allocation", ma_vreg_ref_free_line(av, aid_cnt))
                                                if aid >= 0 && aid < aid_cnt { g_ma_aid_bad_free[aid] = 1 }
                                            } else if (st & MA_FREED) != 0 {
                                                audit_diag(fi, MA_CAT_DFREE, false, inst.line, "potential double-free on some control-flow path", ma_vreg_ref_free_line(av, aid_cnt))
                                                if aid >= 0 && aid < aid_cnt { g_ma_aid_bad_free[aid] = 1 }
                                            }
                                            // Record single direct free-site linkage for PRF_LOCAL_LIFECYCLE proof
                                            if a_role == AllocRole.Free && a_may == 0 && op == IROp.Call && g_funcs[inst.imm].alloc_role == AllocRole.Free &&
                                               aid >= 0 && aid < aid_cnt && (!ahas_m || ma_mask_is_singleton(g_ma_vreg_mask, av, aid, nw)) {
                                                if g_ma_aid_free_ir[aid] < 0 {
                                                    g_ma_aid_free_ir[aid] = k
                                                    g_ma_aid_free_cnt[aid] = 1
                                                } else if g_ma_aid_free_ir[aid] != k {
                                                    g_ma_aid_free_cnt[aid] += 1
                                                }
                                                if g_ma_free_inst_aid[k] == -1 { g_ma_free_inst_aid[k] = aid }
                                                else if g_ma_free_inst_aid[k] != aid { g_ma_free_inst_aid[k] = -2 }
                                            } else if aid >= 0 && aid < aid_cnt {
                                                g_ma_aid_bad_free[aid] = 1
                                            }
                                        }
                                        if a_role == AllocRole.Realloc {
                                            realloc_old_aid = aid
                                            ma_mask_copy(&realloc_old_mask[0], 0, g_ma_vreg_mask, av, nw)
                                            realloc_old_has_m = ahas_m
                                            realloc_old_st = st
                                            if g_ma_vreg_is_lea[av] == 0 { realloc_old_slot = g_ma_vreg_sslot[av] }
                                            ma_mark_aid_escaped(aid, g_ma_vreg_mask, av, aid_cnt)
                                        }
                                        // Update aid states + all aliasing local slots + all aliasing heap/struct/slice fields!
                                        if ahas_m {
                                            var lim = aid_cnt
                                            if lim > 255 { lim = 255 }
                                            var ma: i64 = 0
                                            while ma < lim {
                                                if ma_mask_has_bit(g_ma_vreg_mask, av, ma) {
                                                    if a_may == 0 { g_ma_cur_st[ma] = MA_FREED }
                                                    else          { g_ma_cur_st[ma] = g_ma_cur_st[ma] | MA_FREED }
                                                    if g_ma_aid_free_line[ma] == 0 { g_ma_aid_free_line[ma] = inst.line }
                                                }
                                                ma += 1
                                            }
                                            var ss: i64 = 0
                                            while ss < scnt {
                                                if ma_mask_intersects(g_ma_cur_smask, ss, g_ma_vreg_mask, av, nw) {
                                                    if a_may == 0 && ma_mask_is_subset(g_ma_cur_smask, ss, g_ma_vreg_mask, av, nw) {
                                                        g_ma_cur_sst[ss] = MA_FREED
                                                    } else {
                                                        g_ma_cur_sst[ss] = g_ma_cur_sst[ss] | MA_FREED
                                                    }
                                                }
                                                ss += 1
                                            }
                                            var hi: i64 = 0
                                            while hi < hf_cnt {
                                                if ma_mask_intersects(&g_ma_cur_hf_mask[0], hi, g_ma_vreg_mask, av, nw) {
                                                    if a_may == 0 && ma_mask_is_subset(&g_ma_cur_hf_mask[0], hi, g_ma_vreg_mask, av, nw) {
                                                        g_ma_cur_hf_st[hi] = MA_FREED
                                                    } else {
                                                        g_ma_cur_hf_st[hi] = g_ma_cur_hf_st[hi] | MA_FREED
                                                    }
                                                }
                                                if a_role == AllocRole.Free && a_may == 0 && g_ma_hf_kind[hi] == MA_HF_HEAP &&
                                                   g_ma_hf_id[hi] >= 0 && ma_mask_has_bit(g_ma_vreg_mask, av, g_ma_hf_id[hi]) {
                                                    g_ma_cur_hf_aid[hi] = -1
                                                    ma_mask_zero(&g_ma_cur_hf_mask[0], hi)
                                                    g_ma_cur_hf_st[hi] = MA_NONE
                                                }
                                                hi += 1
                                            }
                                        } else if aid >= 0 && aid < aid_cnt {
                                            if a_may == 0 { g_ma_cur_st[aid] = MA_FREED }
                                            else          { g_ma_cur_st[aid] = g_ma_cur_st[aid] | MA_FREED }
                                            if g_ma_aid_free_line[aid] == 0 { g_ma_aid_free_line[aid] = inst.line }
                                            var ss: i64 = 0
                                            while ss < scnt {
                                                if g_ma_cur_said[ss] == aid {
                                                    if a_may == 0 { g_ma_cur_sst[ss] = MA_FREED }
                                                    else          { g_ma_cur_sst[ss] = g_ma_cur_sst[ss] | MA_FREED }
                                                }
                                                ss += 1
                                            }
                                            var hi: i64 = 0
                                            while hi < hf_cnt {
                                                if g_ma_cur_hf_aid[hi] == aid {
                                                    if a_may == 0 { g_ma_cur_hf_st[hi] = MA_FREED }
                                                    else          { g_ma_cur_hf_st[hi] = g_ma_cur_hf_st[hi] | MA_FREED }
                                                }
                                                if a_role == AllocRole.Free && a_may == 0 &&
                                                   g_ma_hf_kind[hi] == MA_HF_HEAP && g_ma_hf_id[hi] == aid {
                                                    g_ma_cur_hf_aid[hi] = -1
                                                    ma_mask_zero(&g_ma_cur_hf_mask[0], hi)
                                                    g_ma_cur_hf_st[hi] = MA_NONE
                                                }
                                                hi += 1
                                            }
                                        }
                                    }
                                } else if a_role == AllocRole.Consume {
                                    ma_mark_aid_escaped(aid, g_ma_vreg_mask, av, aid_cnt)
                                    if aid >= 0 || ahas_m {
                                        let st = ma_vreg_eff_st(av, aid_cnt)
                                        if phase == 1 {
                                            if st == MA_FREED {
                                                audit_diag(fi, MA_CAT_UAF, true, inst.line, "definite use-after-free passing freed pointer to @consume", ma_vreg_ref_free_line(av, aid_cnt))
                                            } else if (st & MA_FREED) != 0 {
                                                audit_diag(fi, MA_CAT_UAF, false, inst.line, "potential use-after-free passing pointer to @consume", ma_vreg_ref_free_line(av, aid_cnt))
                                            }
                                        }
                                        if ahas_m {
                                            var lim = aid_cnt
                                            if lim > 255 { lim = 255 }
                                            var ma: i64 = 0
                                            while ma < lim {
                                                if ma_mask_has_bit(g_ma_vreg_mask, av, ma) {
                                                    if a_may == 0 { g_ma_cur_st[ma] = MA_OTHER }
                                                    else          { g_ma_cur_st[ma] = g_ma_cur_st[ma] | MA_OTHER }
                                                    ma_escape_obj_fields(hf_cnt, MA_HF_HEAP, ma, aid_cnt, true, 0)
                                                }
                                                ma += 1
                                            }
                                            var ss: i64 = 0
                                            while ss < scnt {
                                                if ma_mask_intersects(g_ma_cur_smask, ss, g_ma_vreg_mask, av, nw) {
                                                    g_ma_cur_sst[ss] = MA_OTHER
                                                }
                                                ss += 1
                                            }
                                        } else if aid >= 0 && aid < aid_cnt {
                                            if a_may == 0 { g_ma_cur_st[aid] = MA_OTHER }
                                            else          { g_ma_cur_st[aid] = g_ma_cur_st[aid] | MA_OTHER }
                                            ma_escape_obj_fields(hf_cnt, MA_HF_HEAP, aid, aid_cnt, true, 0)
                                        }
                                    }
                                } else {
                                    // Unannotated call argument: check UAF, mark escaped for lifecycle elision
                                    // (unless passed to a BORROW_ONLY callee, where lifecycle elision defers to callee proof),
                                    // and escape fields of passed &local_struct (unless handled by region/container summary).
                                    if aid >= 0 || ahas_m {
                                        var deferred_borrow: bool = false
                                        if op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt && ai < MA_MAX_PEFF_ARGS &&
                                           g_ma_sum_pborrow[inst.imm * MA_MAX_PEFF_ARGS + ai] != 0 &&
                                           aid >= 0 && aid < aid_cnt && !ahas_m && g_ma_aid_from_param[aid] < 0 {
                                            let bcnt = g_ma_aid_bcal_cnt[aid]
                                            var seen_b: bool = false
                                            var bj: i64 = 0
                                            while bj < bcnt {
                                                if g_ma_aid_bcal_fi[aid * 4 + bj] == inst.imm && g_ma_aid_bcal_p[aid * 4 + bj] == ai {
                                                    seen_b = true; break
                                                }
                                                bj += 1
                                            }
                                            if seen_b {
                                                deferred_borrow = true
                                            } else if bcnt < 4 {
                                                g_ma_aid_bcal_fi[aid * 4 + bcnt] = inst.imm
                                                g_ma_aid_bcal_p[aid * 4 + bcnt] = ai
                                                g_ma_aid_bcal_cnt[aid] = bcnt + 1
                                                deferred_borrow = true
                                            }
                                        }
                                        if !deferred_borrow {
                                            ma_mark_aid_escaped(aid, g_ma_vreg_mask, av, aid_cnt)
                                        }
                                        if aid >= 0 && aid < aid_cnt {
                                            g_ma_cur_init_any[aid] = 1
                                            g_ma_cur_init_may[aid] = ~(0 as u64)
                                        }
                                        if phase == 1 {
                                            let st = ma_vreg_eff_st(av, aid_cnt)
                                            if st == MA_FREED {
                                                audit_diag(fi, MA_CAT_UAF, true, inst.line, "definite use-after-free passing freed pointer to function", ma_vreg_ref_free_line(av, aid_cnt))
                                            } else if (st & MA_FREED) != 0 {
                                                audit_diag(fi, MA_CAT_UAF, false, inst.line, "potential use-after-free passing pointer to function", ma_vreg_ref_free_line(av, aid_cnt))
                                            }
                                        }
                                    }
                                    if hf_cnt > 0 && ai != feff_handled_arg &&
                                       (cfl & (MF_REGION_INIT | MF_REGION_ALLOC | MF_REGION_RESET | MF_REGION_DESTROY)) == 0 &&
                                       g_ma_vreg_is_lea[av] != 0 && g_ma_vreg_sslot[av] >= 0 && g_ma_vreg_sslot[av] < scnt {
                                        let lsl = g_ma_vreg_sslot[av]
                                        ma_escape_obj_fields(hf_cnt, MA_HF_LOCAL, lsl, aid_cnt, true, 0)
                                    }
                                }
                            }
                            ai += 1
                        }
                        acnt = 0
                        // If @alloc, @realloc, or @region_alloc, bind returned vreg to aid as MA_ALIVE
                        let new_aid = g_ma_inst_aid[k]
                        if (role == AllocRole.Alloc || role == AllocRole.Realloc || (cfl & MF_REGION_ALLOC) != 0) && new_aid >= 0 && inst.dst >= 0 {
                            if (cfl & MF_REGION_ALLOC) != 0 && reg_key >= 0 {
                                g_ma_aid_region[new_aid] = reg_key
                                g_ma_aid_domain[new_aid] = fnv1a_cstr("region")
                            }
                            if op == IROp.CallInd && ind_cfi >= 0 {
                                let idom = g_funcs[ind_cfi].alloc_domain
                                if idom != (0 as u64) { g_ma_aid_domain[new_aid] = idom }
                                else if g_ma_sum_ret_dom[ind_cfi] != (0 as u64) { g_ma_aid_domain[new_aid] = g_ma_sum_ret_dom[ind_cfi] }
                            }
                            if alloc_sz_kn != 0 {
                                g_ma_aid_size_kn[new_aid] = 1
                                g_ma_aid_size_val[new_aid] = alloc_sz_val
                            }
                            if alloc_sz_slot >= 0 {
                                g_ma_aid_sz_slot[new_aid]  = alloc_sz_slot
                                g_ma_aid_sz_scale[new_aid] = alloc_sz_scale
                                g_ma_aid_sz_add[new_aid]   = alloc_sz_add
                            }
                            // Catch loop overwrite leak when same @alloc site is still live from a previous iteration
                            if phase == 1 && role == AllocRole.Alloc && (cfl & MF_REGION_ALLOC) == 0 && g_ma_aid_escaped[new_aid] != 2 {
                                let prev_st = g_ma_cur_st[new_aid]
                                if prev_st == MA_ALIVE {
                                    audit_diag(fi, MA_CAT_LEAK, true, inst.line, "definite memory leak overwriting live allocation in loop", g_ma_aid_alloc_line[new_aid])
                                    g_ma_aid_alive_ret[new_aid] = 1
                                } else if (prev_st & MA_ALIVE) != 0 {
                                    audit_diag(fi, MA_CAT_LEAK, false, inst.line, "potential memory leak overwriting allocation on some loop path", g_ma_aid_alloc_line[new_aid])
                                    g_ma_aid_alive_ret[new_aid] = 1
                                }
                            }
                            g_ma_cur_st[new_aid] = MA_ALIVE
                            // Initialize definite-init state for new allocation
                            if role == AllocRole.Alloc || (cfl & MF_REGION_ALLOC) != 0 {
                                if g_ma_aid_raw_uninit[new_aid] != 0 {
                                    g_ma_cur_init_must[new_aid] = 0 as u64
                                    g_ma_cur_init_may[new_aid]  = 0 as u64
                                    g_ma_cur_init_all[new_aid]  = 0
                                    g_ma_cur_init_any[new_aid]  = 0
                                } else {
                                    g_ma_cur_init_must[new_aid] = ~(0 as u64)
                                    g_ma_cur_init_may[new_aid]  = ~(0 as u64)
                                    g_ma_cur_init_all[new_aid]  = 1
                                    g_ma_cur_init_any[new_aid]  = 1
                                    g_ma_aid_full_init[new_aid] = 1
                                }
                            } else if role == AllocRole.Realloc {
                                if realloc_old_aid >= 0 && realloc_old_aid < aid_cnt &&
                                   g_ma_aid_size_kn[realloc_old_aid] != 0 && alloc_sz_kn != 0 &&
                                   alloc_sz_val > g_ma_aid_size_val[realloc_old_aid] && alloc_sz_val <= 64 &&
                                   g_ma_aid_size_val[realloc_old_aid] <= 64 {
                                    let old_sz = g_ma_aid_size_val[realloc_old_aid]
                                    let keep_m = ma_full_mask(old_sz)
                                    g_ma_aid_raw_uninit[new_aid] = 1
                                    g_ma_cur_init_must[new_aid] = g_ma_cur_init_must[realloc_old_aid] & keep_m
                                    g_ma_cur_init_may[new_aid]  = g_ma_cur_init_may[realloc_old_aid] & keep_m
                                    g_ma_cur_init_all[new_aid]  = 0
                                    g_ma_cur_init_any[new_aid]  = 1
                                } else {
                                    g_ma_cur_init_must[new_aid] = ~(0 as u64)
                                    g_ma_cur_init_may[new_aid]  = ~(0 as u64)
                                    g_ma_cur_init_all[new_aid]  = 1
                                    g_ma_cur_init_any[new_aid]  = 1
                                }
                            }
                            let d = inst.dst
                            g_ma_vreg_aid[d] = new_aid
                            ma_mask_set_single(g_ma_vreg_mask, d, new_aid)
                            g_ma_vreg_st[d] = MA_ALIVE
                            g_ma_vreg_loc[d] = 0
                            g_ma_vreg_null[d] = MA_NULL_UNCHECKED
                            g_ma_vreg_off_st[d] = MA_OFF_ZERO
                            g_ma_vreg_off_val[d] = 0
                            g_ma_vreg_off_lo[d] = 0
                            g_ma_vreg_off_hi[d] = 0
                            g_ma_vreg_off_rlt_s[d] = -1
                            g_ma_vreg_off_req_s[d] = -1
                            if role == AllocRole.Realloc && (realloc_old_aid >= 0 || realloc_old_has_m) {
                                g_ma_aid_realloc_src[new_aid] = realloc_old_aid
                                ma_mask_copy(g_ma_aid_realloc_smask, new_aid, &realloc_old_mask[0], 0, nw)
                                g_ma_aid_realloc_prev[new_aid] = realloc_old_st
                                g_ma_aid_realloc_slot[new_aid] = realloc_old_slot
                            }
                        } else if inst.dst >= 0 {
                            // Clear stale vreg metadata on non-alloc calls returning a fresh value
                            let d = inst.dst
                            g_ma_vreg_aid[d] = -1
                            ma_mask_zero(g_ma_vreg_mask, d)
                            g_ma_vreg_st[d] = MA_NONE
                            g_ma_vreg_loc[d] = 0
                            g_ma_vreg_null[d] = MA_NULL_NONE
                            g_ma_vreg_off_st[d] = MA_OFF_ZERO
                            g_ma_vreg_off_val[d] = 0
                            g_ma_vreg_ckn[d] = 0
                            g_ma_vreg_rlo[d] = MA_INF_LO
                            g_ma_vreg_rhi[d] = MA_INF_HI
                            g_ma_vreg_rlt_s[d] = -1
                            g_ma_vreg_req_s[d] = -1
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
                        // 2. Returning a tracked allocation (or aggregate holding tracked fields) transfers ownership to caller
                        if inst.a >= 0 {
                            let raid = g_ma_vreg_aid[inst.a]
                            let rhas_m = ma_mask_nonzero(g_ma_vreg_mask, inst.a, nw)
                            ma_mark_aid_escaped(raid, g_ma_vreg_mask, inst.a, aid_cnt)
                            if raid >= 0 || rhas_m {
                                let rst = ma_vreg_eff_st(inst.a, aid_cnt)
                                if phase == 1 {
                                    if rst == MA_FREED {
                                        audit_diag(fi, MA_CAT_UAF, true, inst.line, "returning already-freed pointer", ma_vreg_ref_free_line(inst.a, aid_cnt))
                                    } else if (rst & MA_FREED) != 0 {
                                        audit_diag(fi, MA_CAT_UAF, false, inst.line, "potentially returning freed pointer", ma_vreg_ref_free_line(inst.a, aid_cnt))
                                    }
                                }
                                if rhas_m {
                                    var lim = aid_cnt
                                    if lim > 255 { lim = 255 }
                                    var ma: i64 = 0
                                    while ma < lim {
                                        if ma_mask_has_bit(g_ma_vreg_mask, inst.a, ma) {
                                            g_ma_cur_st[ma] = MA_OTHER
                                            ma_escape_obj_fields(hf_cnt, MA_HF_HEAP, ma, aid_cnt, true, 0)
                                        }
                                        ma += 1
                                    }
                                } else if raid >= 0 && raid < aid_cnt {
                                    g_ma_cur_st[raid] = MA_OTHER
                                    ma_escape_obj_fields(hf_cnt, MA_HF_HEAP, raid, aid_cnt, true, 0)
                                }
                            }
                            if hf_cnt > 0 && ret_is_agg && g_ma_vreg_is_lea[inst.a] != 0 &&
                               g_ma_vreg_sslot[inst.a] >= 0 && g_ma_vreg_sslot[inst.a] < scnt {
                                ma_escape_obj_fields(hf_cnt, MA_HF_LOCAL, g_ma_vreg_sslot[inst.a], aid_cnt, true, 0)
                            }
                        }
                        // 3. Escape allocations stored into caller-owned param objects, then check for leaks
                        var pa_r: i64 = 0
                        while pa_r < aid_cnt {
                            if g_ma_aid_from_param[pa_r] >= 0 {
                                ma_escape_obj_fields(hf_cnt, MA_HF_HEAP, pa_r, aid_cnt, true, 0)
                            }
                            pa_r += 1
                        }
                        if phase == 1 {
                            var la: i64 = 0
                            while la < aid_cnt {
                                if g_ma_aid_region[la] >= 0 || g_ma_aid_from_param[la] >= 0 { la += 1; continue }
                                let lst = g_ma_cur_st[la]
                                if lst == MA_ALIVE {
                                    audit_diag(fi, MA_CAT_LEAK, true, inst.line, "definite memory leak before return", g_ma_aid_alloc_line[la])
                                    g_ma_aid_alive_ret[la] = 1
                                } else if (lst & MA_ALIVE) != 0 {
                                    audit_diag(fi, MA_CAT_LEAK, false, inst.line, "potential memory leak on some control-flow path", g_ma_aid_alloc_line[la])
                                    g_ma_aid_alive_ret[la] = 1
                                }
                                la += 1
                            }
                        }
                    }
                    k += 1
                }

                // Propagate block exit state into successor blocks (with null/realloc & O(1) numeric range branch refinement)
                if phase == 0 {
                    let last_inst = &g_ir[start + kend - 1]
                    if (last_inst.op == IROp.BrZ || last_inst.op == IROp.BrNZ) && last_inst.a >= 0 {
                        // A. O(1) numeric range refinement: save/restore ONLY the <=2 slots compared (avoids O(is_cnt) copy per branch!)
                        let cop = g_ma_cmp_op[last_inst.a]
                        var ca: i64 = -1; var cb: i64 = -1
                        var rsa: i64 = -1; var rsb: i64 = -1
                        var sav_a_lo: i64 = 0; var sav_a_hi: i64 = 0; var sav_a_ls: i64 = -1; var sav_a_lo2: i64 = 0
                        var sav_b_lo: i64 = 0; var sav_b_hi: i64 = 0; var sav_b_ls: i64 = -1; var sav_b_lo2: i64 = 0
                        var op_s0: i64 = 0; var op_s1: i64 = 0
                        if is_cnt > 0 && cop != 0 {
                            ca = g_ma_cmp_a[last_inst.a]
                            cb = g_ma_cmp_b[last_inst.a]
                            if ca >= 0 && g_ma_vreg_is_lea[ca] == 0 { rsa = g_ma_vreg_sslot[ca] }
                            if rsa < 0 && ca >= 0 && g_ma_vreg_req_s[ca] >= 0 && g_ma_vreg_req_sc[ca] == 1 { rsa = g_ma_vreg_req_s[ca] }
                            if cb >= 0 && g_ma_vreg_is_lea[cb] == 0 { rsb = g_ma_vreg_sslot[cb] }
                            if rsb < 0 && cb >= 0 && g_ma_vreg_req_s[cb] >= 0 && g_ma_vreg_req_sc[cb] == 1 { rsb = g_ma_vreg_req_s[cb] }
                            if rsa >= 0 && rsa < scnt {
                                sav_a_lo = g_ma_cur_rlo[rsa]; sav_a_hi = g_ma_cur_rhi[rsa]
                                sav_a_ls = g_ma_cur_rlt_slot[rsa]; sav_a_lo2 = g_ma_cur_rlt_off[rsa]
                            }
                            if rsb >= 0 && rsb < scnt && rsb != rsa {
                                sav_b_lo = g_ma_cur_rlo[rsb]; sav_b_hi = g_ma_cur_rhi[rsb]
                                sav_b_ls = g_ma_cur_rlt_slot[rsb]; sav_b_lo2 = g_ma_cur_rlt_off[rsb]
                            }
                            let inv_op = ma_invert_cmp_op(cop)
                            if last_inst.op == IROp.BrNZ { op_s0 = cop; op_s1 = inv_op }
                            else                         { op_s0 = inv_op; op_s1 = cop }
                        }

                        // B. Null-check & realloc-failure path refinement
                        var cmp_ptr_v: i64 = -1
                        var null_on_taken: bool = false
                        let cv = g_ma_cmp_v[last_inst.a]
                        if cv >= 0 {
                            cmp_ptr_v = cv
                            let is_eq = (g_ma_cmp_eq[last_inst.a] != 0)
                            if last_inst.op == IROp.BrNZ { null_on_taken = is_eq }
                            else                         { null_on_taken = !is_eq }
                        } else if g_ma_vreg_aid[last_inst.a] >= 0 || ma_mask_nonzero(g_ma_vreg_mask, last_inst.a, nw) || g_ma_vreg_null[last_inst.a] != MA_NULL_NONE {
                            cmp_ptr_v = last_inst.a
                            null_on_taken = (last_inst.op == IROp.BrZ)
                        }

                        var p_st0 = g_ma_cur_st; var p_sst0 = g_ma_cur_sst; var p_sn0 = g_ma_cur_snull; var p_hf0 = &g_ma_cur_hf_st[0]
                        var p_st1 = g_ma_cur_st; var p_sst1 = g_ma_cur_sst; var p_sn1 = g_ma_cur_snull; var p_hf1 = &g_ma_cur_hf_st[0]
                        if cmp_ptr_v >= 0 {
                            let null_aid = g_ma_vreg_aid[cmp_ptr_v]
                            let null_has_m = ma_mask_nonzero(g_ma_vreg_mask, cmp_ptr_v, nw)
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
                            var hi2: i64 = 0
                            while hi2 < hf_cnt { g_ma_alt_hf_st[hi2] = g_ma_cur_hf_st[hi2]; hi2 += 1 }

                            if cmp_slot >= 0 && cmp_slot < scnt {
                                g_ma_alt_snull[cmp_slot] = MA_NULL_YES
                                g_ma_alt_snull2[cmp_slot] = MA_NULL_NO
                            }
                            if null_has_m {
                                var lim = aid_cnt
                                if lim > 255 { lim = 255 }
                                var ma: i64 = 0
                                while ma < lim {
                                    if ma_mask_has_bit(g_ma_vreg_mask, cmp_ptr_v, ma) { g_ma_alt_st[ma] = MA_OTHER }
                                    ma += 1
                                }
                                if cmp_slot >= 0 && cmp_slot < scnt { g_ma_alt_sst[cmp_slot] = MA_OTHER }
                            }
                            if null_aid >= 0 && null_aid < aid_cnt {
                                g_ma_alt_st[null_aid] = MA_OTHER
                                if cmp_slot >= 0 && cmp_slot < scnt { g_ma_alt_sst[cmp_slot] = MA_OTHER }
                                let rsrc = g_ma_aid_realloc_src[null_aid]
                                let rsm_nz = ma_mask_nonzero(g_ma_aid_realloc_smask, null_aid, nw)
                                let rprev = g_ma_aid_realloc_prev[null_aid]
                                let rslot = g_ma_aid_realloc_slot[null_aid]
                                if rprev != MA_NONE {
                                    if rsm_nz {
                                        var lim = aid_cnt
                                        if lim > 255 { lim = 255 }
                                        var ma: i64 = 0
                                        while ma < lim {
                                            if ma != null_aid && ma_mask_has_bit(g_ma_aid_realloc_smask, null_aid, ma) && (g_ma_cur_st[ma] & MA_FREED) != 0 {
                                                g_ma_alt_st[ma] = rprev
                                            }
                                            ma += 1
                                        }
                                    } else if rsrc >= 0 && rsrc < aid_cnt && rsrc != null_aid && (g_ma_cur_st[rsrc] & MA_FREED) != 0 {
                                        g_ma_alt_st[rsrc] = rprev
                                    }
                                    if rslot >= 0 && rslot < scnt { g_ma_alt_sst[rslot] = rprev }
                                    var rs: i64 = 0
                                    while rs < scnt {
                                        if (rsm_nz && ma_mask_intersects(g_ma_cur_smask, rs, g_ma_aid_realloc_smask, null_aid, nw)) ||
                                           (rsrc >= 0 && g_ma_cur_said[rs] == rsrc) {
                                            g_ma_alt_sst[rs] = rprev
                                        }
                                        rs += 1
                                    }
                                    var rhi: i64 = 0
                                    while rhi < hf_cnt {
                                        if (rsm_nz && ma_mask_intersects(&g_ma_cur_hf_mask[0], rhi, g_ma_aid_realloc_smask, null_aid, nw)) ||
                                           (rsrc >= 0 && g_ma_cur_hf_aid[rhi] == rsrc) {
                                            g_ma_alt_hf_st[rhi] = rprev
                                        }
                                        rhi += 1
                                    }
                                }
                            }
                            if null_on_taken {
                                p_st0 = g_ma_alt_st; p_sst0 = g_ma_alt_sst; p_sn0 = g_ma_alt_snull; p_hf0 = &g_ma_alt_hf_st[0]
                                p_sn1 = g_ma_alt_snull2
                            } else {
                                p_sn0 = g_ma_alt_snull2
                                p_st1 = g_ma_alt_st; p_sst1 = g_ma_alt_sst; p_sn1 = g_ma_alt_snull; p_hf1 = &g_ma_alt_hf_st[0]
                            }
                        }

                        // Merge taken edge succ0 with in-place refinement
                        if op_s0 != 0 { ma_refine_cmp_branch(op_s0, ca, cb, g_ma_cur_rlo, g_ma_cur_rhi, g_ma_cur_rlt_slot, g_ma_cur_rlt_off, scnt) }
                        any_changed += audit_merge_edge(b, g_ma_succ0[b], aid_cnt, ts_cnt, is_cnt, hf_cnt,
                            p_st0, g_ma_cur_said, g_ma_cur_smask, p_sst0, g_ma_cur_sloc, p_sn0,
                            g_ma_cur_rlo, g_ma_cur_rhi, g_ma_cur_rlt_slot, g_ma_cur_rlt_off, p_hf0)
                        if op_s0 != 0 {
                            if rsa >= 0 && rsa < scnt {
                                g_ma_cur_rlo[rsa] = sav_a_lo; g_ma_cur_rhi[rsa] = sav_a_hi
                                g_ma_cur_rlt_slot[rsa] = sav_a_ls; g_ma_cur_rlt_off[rsa] = sav_a_lo2
                            }
                            if rsb >= 0 && rsb < scnt && rsb != rsa {
                                g_ma_cur_rlo[rsb] = sav_b_lo; g_ma_cur_rhi[rsb] = sav_b_hi
                                g_ma_cur_rlt_slot[rsb] = sav_b_ls; g_ma_cur_rlt_off[rsb] = sav_b_lo2
                            }
                        }
                        // Merge fallthrough edge succ1 with in-place refinement
                        if op_s1 != 0 { ma_refine_cmp_branch(op_s1, ca, cb, g_ma_cur_rlo, g_ma_cur_rhi, g_ma_cur_rlt_slot, g_ma_cur_rlt_off, scnt) }
                        any_changed += audit_merge_edge(b, g_ma_succ1[b], aid_cnt, ts_cnt, is_cnt, hf_cnt,
                            p_st1, g_ma_cur_said, g_ma_cur_smask, p_sst1, g_ma_cur_sloc, p_sn1,
                            g_ma_cur_rlo, g_ma_cur_rhi, g_ma_cur_rlt_slot, g_ma_cur_rlt_off, p_hf1)
                    } else {
                        any_changed += audit_merge_edge(b, g_ma_succ0[b], aid_cnt, ts_cnt, is_cnt, hf_cnt,
                            g_ma_cur_st, g_ma_cur_said, g_ma_cur_smask, g_ma_cur_sst, g_ma_cur_sloc, g_ma_cur_snull,
                            g_ma_cur_rlo, g_ma_cur_rhi, g_ma_cur_rlt_slot, g_ma_cur_rlt_off, &g_ma_cur_hf_st[0])
                        any_changed += audit_merge_edge(b, g_ma_succ1[b], aid_cnt, ts_cnt, is_cnt, hf_cnt,
                            g_ma_cur_st, g_ma_cur_said, g_ma_cur_smask, g_ma_cur_sst, g_ma_cur_sloc, g_ma_cur_snull,
                            g_ma_cur_rlo, g_ma_cur_rhi, g_ma_cur_rlt_slot, g_ma_cur_rlt_off, &g_ma_cur_hf_st[0])
                    }
                }
                ri += 1
            }
            if any_changed == 0 { break }
            iter += 1
        }
        phase += 1
    }

    // Record per-parameter static proof status for BORROW_ONLY helpers
    var pp_i: i64 = 0
    while pp_i < MA_MAX_PEFF_ARGS {
        let pidx = fi * MA_MAX_PEFF_ARGS + pp_i
        if g_ma_sum_pborrow[pidx] != 0 {
            let pa_p = param_aid[pp_i]
            if pa_p >= 0 && g_ma_aid_bad_deref[pa_p] == 0 && g_ma_aid_uninit_rd[pa_p] == 0 {
                g_ma_sum_pproven[pidx] = 1
            } else if !has_deref {
                g_ma_sum_pproven[pidx] = 1
            }
        }
        pp_i += 1
    }

    // Stamp PRF_LOCAL_LIFECYCLE & PRF_ALLOC_FULL_INIT on statically proven local/initialized allocations
    var la: i64 = 0
    while la < aid_cnt {
        let air = g_ma_aid_alloc_ir[la]
        let fir = g_ma_aid_free_ir[la]
        if air >= 0 && fir >= 0 && g_ma_aid_free_cnt[la] == 1 &&
           g_ma_free_inst_aid[fir] == la &&
           g_ma_aid_escaped[la] == 0 && g_ma_aid_bad_free[la] == 0 &&
           g_ma_aid_bad_deref[la] == 0 && g_ma_aid_uninit_rd[la] == 0 &&
           g_ma_aid_alive_ret[la] == 0 {
            let bcnt = g_ma_aid_bcal_cnt[la]
            if bcnt == 0 {
                g_ir[start + air].proof = g_ir[start + air].proof | PRF_LOCAL_LIFECYCLE
                g_ir[start + fir].proof = g_ir[start + fir].proof | PRF_LOCAL_LIFECYCLE
            } else if g_ma_dlc_cnt < 256 && g_ma_prog_has_spawn == 0 {
                let di = g_ma_dlc_cnt
                g_ma_dlc_fi[di] = fi
                g_ma_dlc_air[di] = air
                g_ma_dlc_fir[di] = fir
                g_ma_dlc_ccnt[di] = bcnt
                var bj: i64 = 0
                while bj < bcnt {
                    g_ma_dlc_cfi[di * 4 + bj] = g_ma_aid_bcal_fi[la * 4 + bj]
                    g_ma_dlc_cp[di * 4 + bj]  = g_ma_aid_bcal_p[la * 4 + bj]
                    bj += 1
                }
                g_ma_dlc_cnt += 1
            }
        }
        if air >= 0 && g_ma_aid_uninit_rd[la] == 0 &&
           ((g_ma_aid_escaped[la] == 0 && g_ma_aid_bcal_cnt[la] == 0) || g_ma_aid_full_init[la] != 0) {
            g_ir[start + air].proof = g_ir[start + air].proof | PRF_ALLOC_FULL_INIT
        }
        la += 1
    }

    // Run linear resource (FDs, sockets, threads) & lock typestate verification only when needed
    if has_res_or_lock {
        audit_fn_resources_and_locks(fi, blk_cnt, rpo_cnt, sstart, scnt)
    }
}

// --- Sub-Pass 1 & 5: Static Concurrency, Thread-Escape (PRF_THREAD_LOCAL), Concurrent-UAF & RacerD ---
fn ma_is_sync_stdlib(fi: i64) -> bool {
    if fi < 0 || fi >= g_func_cnt { return false }
    let p = g_funcs[fi].name_ptr
    let l = g_funcs[fi].name_len
    if p == null || l <= 0 { return false }
    if str_eq_cstr(p, l, "thread_spawn") || str_eq_cstr(p, l, "thread_spawn_raw") ||
       str_eq_cstr(p, l, "thread_join") || str_eq_cstr(p, l, "thread_detach") ||
       str_eq_cstr(p, l, "sync_tsan_trampoline") ||
       str_eq_cstr(p, l, "tpool_init") || str_eq_cstr(p, l, "tpool_worker_main") ||
       str_eq_cstr(p, l, "tpool_submit") || str_eq_cstr(p, l, "tpool_try_submit") ||
       str_eq_cstr(p, l, "tpool_wait_idle") || str_eq_cstr(p, l, "tpool_destroy") ||
       str_eq_cstr(p, l, "parallel_for") || str_eq_cstr(p, l, "par_for_worker") ||
       str_eq_cstr(p, l, "par_for_run_chunks") ||
       str_eq_cstr(p, l, "mutex_lock") || str_eq_cstr(p, l, "mutex_try_lock") || str_eq_cstr(p, l, "mutex_unlock") ||
       str_eq_cstr(p, l, "spin_lock") || str_eq_cstr(p, l, "spin_try_lock") || str_eq_cstr(p, l, "spin_unlock") ||
       str_eq_cstr(p, l, "rwlock_rdlock") || str_eq_cstr(p, l, "rwlock_try_rdlock") || str_eq_cstr(p, l, "rwlock_rdunlock") ||
       str_eq_cstr(p, l, "rwlock_wrlock") || str_eq_cstr(p, l, "rwlock_try_wrlock") || str_eq_cstr(p, l, "rwlock_wrunlock") ||
       str_eq_cstr(p, l, "cond_wait") || str_eq_cstr(p, l, "cond_notify_one") || str_eq_cstr(p, l, "cond_notify_all") ||
       str_eq_cstr(p, l, "sem_init") || str_eq_cstr(p, l, "sem_wait") || str_eq_cstr(p, l, "sem_try_wait") ||
       str_eq_cstr(p, l, "sem_post") || str_eq_cstr(p, l, "sem_post_n") ||
       str_eq_cstr(p, l, "barrier_init") || str_eq_cstr(p, l, "barrier_wait") ||
       str_eq_cstr(p, l, "once_run") ||
       str_eq_cstr(p, l, "heap_alloc") || str_eq_cstr(p, l, "heap_alloc_zeroed") ||
       str_eq_cstr(p, l, "heap_alloc_unguarded") || str_eq_cstr(p, l, "heap_alloc_slow_ug") ||
       str_eq_cstr(p, l, "heap_alloc_slow") || str_eq_cstr(p, l, "heap_free") ||
       str_eq_cstr(p, l, "heap_free_unguarded") ||
       str_eq_cstr(p, l, "heap_realloc") || str_eq_cstr(p, l, "heap_slab_grow") ||
       str_eq_cstr(p, l, "heap_bibop_grow") || str_eq_cstr(p, l, "heap_bibop_set_meta") ||
       str_eq_cstr(p, l, "heap_quarantine_flush") || str_eq_cstr(p, l, "heap_large_q_push") ||
       str_eq_cstr(p, l, "heap_free_large") || str_eq_cstr(p, l, "mem_enable_mt") ||
       str_eq_cstr(p, l, "arena_q_push") || str_eq_cstr(p, l, "arena_unmap") {
        return true
    }
    // Generic monomorphizations: thread_spawn$..., chan_init$..., chan_send$..., chan_recv$..., chan_try_send$..., chan_try_recv$..., chan_close$..., chan_free$...
    if l >= 13 && str_eq(p, 13, "thread_spawn$", 13) { return true }
    if l >= 5  && str_eq(p, 5,  "chan_", 5)          { return true }
    return false
}

fn ma_is_spawn_call(inst: *IRInst, out_entry_arg: *i64, out_ctx_arg: *i64, out_kind: *i64) -> bool {
    // out_kind: 1 = thread_spawn, 2 = tpool_submit, 3 = parallel_for
    if inst.op == IROp.Call && inst.imm >= 0 && inst.imm < g_func_cnt {
        let f = &g_funcs[inst.imm]
        if (f.alloc_flags & MF_THREAD_SPAWN) != 0 {
            out_entry_arg[0] = 0; out_ctx_arg[0] = 1; out_kind[0] = 1
            return true
        }
        if str_eq_cstr(f.name_ptr, f.name_len, "tpool_submit") || str_eq_cstr(f.name_ptr, f.name_len, "tpool_try_submit") {
            out_entry_arg[0] = 1; out_ctx_arg[0] = 2; out_kind[0] = 2
            return true
        }
        if str_eq_cstr(f.name_ptr, f.name_len, "parallel_for") {
            out_entry_arg[0] = 3; out_ctx_arg[0] = 4; out_kind[0] = 3
            return true
        }
    } else if inst.op == IROp.CallExtern && inst.imm >= 0 && inst.imm < g_ext_fn_cnt {
        let nm = g_ext_fns[inst.imm].sym_name
        if nm != null && (cstr_eq(nm, "pthread_create") || cstr_eq(nm, "CreateThread")) {
            out_entry_arg[0] = 2; out_ctx_arg[0] = 3; out_kind[0] = 1
            return true
        }
    }
    return false
}

fn ma_is_sync_barrier_call(inst: *IRInst) -> bool {
    if inst.op != IROp.Call || inst.imm < 0 || inst.imm >= g_func_cnt { return false }
    let p = g_funcs[inst.imm].name_ptr
    let l = g_funcs[inst.imm].name_len
    if p == null || l <= 0 { return false }
    if str_eq_cstr(p, l, "barrier_wait") || str_eq_cstr(p, l, "cond_wait") ||
       str_eq_cstr(p, l, "cond_notify_one") || str_eq_cstr(p, l, "cond_notify_all") ||
       str_eq_cstr(p, l, "sem_wait") || str_eq_cstr(p, l, "sem_try_wait") || str_eq_cstr(p, l, "sem_post") ||
       str_eq_cstr(p, l, "once_run") || str_eq_cstr(p, l, "tpool_wait_idle") || str_eq_cstr(p, l, "tpool_destroy") {
        return true
    }
    if l >= 5 && str_eq(p, 5, "chan_", 5) { return true }
    return false
}

fn ma_is_chan_send_call(inst: *IRInst, out_try: *i64) -> bool {
    out_try[0] = 0
    if inst.op != IROp.Call || inst.imm < 0 || inst.imm >= g_func_cnt { return false }
    let p = g_funcs[inst.imm].name_ptr
    let l = g_funcs[inst.imm].name_len
    if p == null { return false }
    if l >= 9 && str_eq(p, 9, "chan_send", 9) { return true }
    if l >= 13 && str_eq(p, 13, "chan_try_send", 13) { out_try[0] = 1; return true }
    return false
}

fn ma_conc_lock_hash(kk: i64, kid: i64, koff: i64) -> u64 {
    var h: u64 = 0xcbf29ce484222325 as u64
    let pr: u64 = 0x00000100000001b3 as u64
    h = (h ^ (kk as u64)) * pr
    h = (h ^ (kid as u64)) * pr
    h = (h ^ (koff as u64)) * pr
    if h == (0 as u64) { h = 1 as u64 }
    return h
}

fn audit_concurrency() {
    g_ma_prog_mt = 0
    if g_emit_shared != 0 { g_ma_prog_mt = 1 }
    let n = g_func_cnt
    if n <= 0 { return }

    // 1. Fast O(IR) check: does this module spawn any threads at all? (0.0 ms bypass on single-threaded programs!)
    var has_any_spawn: bool = false
    var fi: i64 = 0
    while fi < n {
        if g_funcs[fi].defined != 0 && g_funcs[fi].is_runtime_fn == 0 && !ma_is_sync_stdlib(fi) {
            let s = g_funcs[fi].ir_start; let c = g_funcs[fi].ir_count
            var k: i64 = 0
            while k < c {
                let inst = &g_ir[s + k]
                if inst.op == IROp.Call || inst.op == IROp.CallExtern {
                    var ea: i64 = 0; var ca: i64 = 0; var sk: i64 = 0
                    var tr0: i64 = 0
                    if ma_is_spawn_call(inst, &ea, &ca, &sk) || ma_is_chan_send_call(inst, &tr0) {
                        has_any_spawn = true
                        break
                    }
                }
                k += 1
            }
            if has_any_spawn { break }
        }
        fi += 1
    }
    if !has_any_spawn { return }
    g_ma_prog_mt = 1

    // 2. Collect all spawn sites, worker entry roots, multi-thread multiplicity, and shared ctx bindings
    let in_worker   = mmap_alloc_buf(n, sizeof(i64)) as *i64
    let worker_mul  = mmap_alloc_buf(n, sizeof(i64)) as *i64
    let has_spawn_f = mmap_alloc_buf(n, sizeof(i64)) as *i64
    let worker_ctx_id  = mmap_alloc_buf(n, sizeof(i64)) as *i64 // unique shared ctx id if worker spawned on shared ctx
    let worker_ctx_sh  = mmap_alloc_buf(n, sizeof(i64)) as *i64 // 1 if multiple threads or parent+worker share ctx
    let worker_is_pf   = mmap_alloc_buf(n, sizeof(i64)) as *i64 // 1 if spawned as parallel_for callback
    var i0: i64 = 0
    while i0 < n { worker_ctx_id[i0] = -1; i0 += 1 }

    var next_ctx_group: i64 = 1
    var grp_sh: [128]i64
    var g0: i64 = 0
    while g0 < 128 { grp_sh[g0] = 0; g0 += 1 }
    var gl_cap = g_global_cnt + 1
    let gl_shared = mmap_alloc_buf(gl_cap, sizeof(i64)) as *i64

    // Per-worker-group & global relaxed-publication tracking (up to 128 objects)
    var pub_obj_k: [128]i64
    var pub_obj_id: [128]i64
    var pub_rel_wr_line: [128]i64
    var pub_rel_wr_fi: [128]i64
    var pub_rel_rd_line: [128]i64
    var pub_rel_rd_fi: [128]i64
    var pub_cnt: i64 = 0

    // Discover worker entry points + shared ctx groups in every user function
    fi = 0
    while fi < n {
        if g_funcs[fi].defined != 0 && g_funcs[fi].is_runtime_fn == 0 && !ma_is_sync_stdlib(fi) {
            let s = g_funcs[fi].ir_start; let c = g_funcs[fi].ir_count
            let vc = g_funcs[fi].vreg_count; let scnt = g_funcs[fi].slot_count
            ma_ensure_vreg_cap(vc + 1)
            ma_ensure_slot_cap(scnt + 1)
            var v: i64 = 0
            while v < vc {
                g_ma_vreg_fn[v] = -1; g_ma_vreg_sslot[v] = -1; g_ma_vreg_is_lea[v] = 0
                g_ma_vreg_off_st[v] = MA_OFF_ZERO; g_ma_vreg_ckn[v] = 0; g_ma_vreg_cval[v] = 0
                v += 1
            }
            var sl: i64 = 0
            while sl < scnt { g_ma_cur_sfn[sl] = -1; g_ma_cur_said[sl] = -1; sl += 1 }
            // Compute exact backward-edge loop spans [loop_lo, loop_hi] so non-loop spawns inside `if` are not marked multi!
            var lbl_id: [128]i64; var lbl_pos: [128]i64; var lbl_cnt: i64 = 0
            var loop_lo: [32]i64; var loop_hi: [32]i64; var loop_cnt: i64 = 0
            var k: i64 = 0
            while k < c {
                let op0 = g_ir[s + k].op
                if op0 == IROp.Label && lbl_cnt < 128 {
                    lbl_id[lbl_cnt] = g_ir[s + k].imm; lbl_pos[lbl_cnt] = k; lbl_cnt += 1
                } else if (op0 == IROp.Jmp || op0 == IROp.BrZ || op0 == IROp.BrNZ) && loop_cnt < 32 {
                    let tgt = g_ir[s + k].imm
                    var li: i64 = 0
                    while li < lbl_cnt {
                        if lbl_id[li] == tgt && lbl_pos[li] < k {
                            loop_lo[loop_cnt] = lbl_pos[li]; loop_hi[loop_cnt] = k; loop_cnt += 1
                            break
                        }
                        li += 1
                    }
                }
                k += 1
            }
            var acnt: i64 = 0
            var loc_ctx_slot: [16]i64
            var loc_ctx_grp: [16]i64
            var loc_ctx_cnt: i64 = 0
            k = 0
            while k < c {
                let inst = &g_ir[s + k]
                let op = inst.op
                if op == IROp.LeaFn && inst.dst >= 0 {
                    g_ma_vreg_fn[inst.dst] = inst.imm
                } else if op == IROp.LeaLocal && inst.dst >= 0 {
                    g_ma_vreg_sslot[inst.dst] = inst.imm; g_ma_vreg_is_lea[inst.dst] = 1
                    g_ma_vreg_off_st[inst.dst] = MA_OFF_ZERO
                } else if op == IROp.ConstI && inst.dst >= 0 {
                    g_ma_vreg_ckn[inst.dst] = 1; g_ma_vreg_cval[inst.dst] = inst.imm
                } else if (op == IROp.Mov || op == IROp.Cast) && inst.dst >= 0 && inst.a >= 0 {
                    g_ma_vreg_fn[inst.dst] = g_ma_vreg_fn[inst.a]
                    g_ma_vreg_sslot[inst.dst] = g_ma_vreg_sslot[inst.a]
                    g_ma_vreg_is_lea[inst.dst] = g_ma_vreg_is_lea[inst.a]
                    g_ma_vreg_off_st[inst.dst] = g_ma_vreg_off_st[inst.a]
                } else if (op == IROp.Add || op == IROp.Sub) && inst.dst >= 0 && inst.a >= 0 {
                    g_ma_vreg_sslot[inst.dst] = g_ma_vreg_sslot[inst.a]
                    g_ma_vreg_is_lea[inst.dst] = g_ma_vreg_is_lea[inst.a]
                    if inst.b >= 0 && g_ma_vreg_ckn[inst.b] == 0 {
                        g_ma_vreg_off_st[inst.dst] = MA_OFF_MAYBE // loop-indexed array element e.g. &arr[t]
                    } else {
                        g_ma_vreg_off_st[inst.dst] = g_ma_vreg_off_st[inst.a]
                    }
                } else if op == IROp.SlotStore && inst.imm >= 0 && inst.imm < scnt && inst.a >= 0 {
                    g_ma_cur_sfn[inst.imm] = g_ma_vreg_fn[inst.a]
                    if g_ma_vreg_is_lea[inst.a] != 0 { g_ma_cur_said[inst.imm] = g_ma_vreg_sslot[inst.a] }
                } else if op == IROp.SlotLoad && inst.dst >= 0 && inst.imm >= 0 && inst.imm < scnt {
                    g_ma_vreg_fn[inst.dst] = g_ma_cur_sfn[inst.imm]
                    if g_ma_cur_said[inst.imm] >= 0 {
                        g_ma_vreg_sslot[inst.dst] = g_ma_cur_said[inst.imm]
                        g_ma_vreg_is_lea[inst.dst] = 1
                    } else {
                        g_ma_vreg_sslot[inst.dst] = 100000 + inst.imm
                    }
                } else if op == IROp.Arg {
                    pass_arg_reserve(acnt + 1)
                    g_pass_arg_a[acnt] = inst.a
                    acnt += 1
                } else if op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall {
                    var ea: i64 = 0; var ca: i64 = 0; var sk: i64 = 0
                    if ma_is_spawn_call(inst, &ea, &ca, &sk) {
                        has_spawn_f[fi] = 1
                        var inst_in_loop: i64 = 0
                        var li: i64 = 0
                        while li < loop_cnt {
                            if k >= loop_lo[li] && k <= loop_hi[li] { inst_in_loop = 1; break }
                            li += 1
                        }
                        var wfi: i64 = -1
                        if ea >= 0 && ea < acnt && g_pass_arg_a[ea] >= 0 {
                            wfi = g_ma_vreg_fn[g_pass_arg_a[ea]]
                        }
                        if wfi >= 0 && wfi < n {
                            in_worker[wfi] = 1
                            worker_mul[wfi] += 1
                            if sk == 3 { worker_is_pf[wfi] = 1 }
                            if sk == 3 || inst_in_loop != 0 { worker_mul[wfi] += 2 }
                            // Bind shared ctx group if ctx is a non-indexed local/heap pointer (not &arr[t])
                            if ca >= 0 && ca < acnt && g_pass_arg_a[ca] >= 0 {
                                let cv = g_pass_arg_a[ca]
                                if g_ma_vreg_off_st[cv] != MA_OFF_MAYBE {
                                    var cslot = g_ma_vreg_sslot[cv]
                                    if cslot < 0 { cslot = -(k + 1) }
                                    var grp: i64 = -1
                                    var ci: i64 = 0
                                    while ci < loc_ctx_cnt {
                                        if loc_ctx_slot[ci] == cslot { grp = loc_ctx_grp[ci]; break }
                                        ci += 1
                                    }
                                    if grp < 0 {
                                        grp = next_ctx_group; next_ctx_group += 1
                                        if loc_ctx_cnt < 16 {
                                            loc_ctx_slot[loc_ctx_cnt] = cslot
                                            loc_ctx_grp[loc_ctx_cnt] = grp
                                            loc_ctx_cnt += 1
                                        }
                                        if sk == 3 || inst_in_loop != 0 {
                                            worker_ctx_sh[wfi] = 1
                                            if grp < 128 { grp_sh[grp] = 1 }
                                        }
                                    } else {
                                        // Same ctx passed to >=2 spawns -> definitely shared across threads!
                                        worker_ctx_sh[wfi] = 1
                                        if grp < 128 { grp_sh[grp] = 1 }
                                    }
                                    worker_ctx_id[wfi] = grp
                                }
                            }
                        }
                    }
                    acnt = 0
                }
                k += 1
            }
        }
        fi += 1
    }

    // Back-propagate shared ctx group flag to the first worker spawned on the same ctx!
    fi = 0
    while fi < n {
        if worker_ctx_id[fi] >= 0 && worker_ctx_id[fi] < 128 && grp_sh[worker_ctx_id[fi]] != 0 {
            worker_ctx_sh[fi] = 1
        }
        fi += 1
    }

    // Propagate in_worker & worker_mul transitively across direct call graph (BFS)
    let bfs_q = mmap_alloc_buf(n + 1, sizeof(i64)) as *i64
    var qh: i64 = 0; var qt: i64 = 0
    fi = 0
    while fi < n {
        if in_worker[fi] != 0 { bfs_q[qt] = fi; qt += 1 }
        fi += 1
    }
    while qh < qt {
        let u = bfs_q[qh]; qh += 1
        if g_funcs[u].defined == 0 || g_funcs[u].is_runtime_fn != 0 || ma_is_sync_stdlib(u) { continue }
        let s = g_funcs[u].ir_start; let c = g_funcs[u].ir_count
        var k: i64 = 0
        while k < c {
            let inst = &g_ir[s + k]
            if inst.op == IROp.Call && inst.imm >= 0 && inst.imm < n && !ma_is_sync_stdlib(inst.imm) {
                let w = inst.imm
                if in_worker[w] == 0 {
                    in_worker[w] = 1
                    worker_mul[w] = worker_mul[u]
                    bfs_q[qt] = w; qt += 1
                } else if worker_mul[u] > worker_mul[w] {
                    worker_mul[w] = worker_mul[u]
                }
            }
            k += 1
        }
    }

    // 3. Identify shared globals (any global touched in any worker-reachable function)
    fi = 0
    while fi < n {
        if in_worker[fi] != 0 && g_funcs[fi].defined != 0 && g_funcs[fi].is_runtime_fn == 0 && !ma_is_sync_stdlib(fi) {
            let s = g_funcs[fi].ir_start; let c = g_funcs[fi].ir_count
            var k: i64 = 0
            while k < c {
                let inst = &g_ir[s + k]
                if inst.op == IROp.LeaGlobal && inst.imm >= 0 && inst.imm < g_global_cnt {
                    gl_shared[inst.imm] = 1
                }
                k += 1
            }
        }
        fi += 1
    }

    // 4. Shared access log for RacerD cross-thread comparison (up to 1024 entries)
    let MA_MAX_CACC: i64 = 1024
    let acc_kind   = mmap_alloc_buf(MA_MAX_CACC, sizeof(i64)) as *i64 // 1=GLOBAL, 2=CTX
    let acc_id     = mmap_alloc_buf(MA_MAX_CACC, sizeof(i64)) as *i64 // global idx or ctx group
    let acc_off    = mmap_alloc_buf(MA_MAX_CACC, sizeof(i64)) as *i64 // field byte offset
    let acc_wid    = mmap_alloc_buf(MA_MAX_CACC, sizeof(i64)) as *i64 // access byte width
    let acc_fi     = mmap_alloc_buf(MA_MAX_CACC, sizeof(i64)) as *i64
    let acc_line   = mmap_alloc_buf(MA_MAX_CACC, sizeof(i64)) as *i64
    let acc_wr     = mmap_alloc_buf(MA_MAX_CACC, sizeof(i64)) as *i64
    let acc_atom   = mmap_alloc_buf(MA_MAX_CACC, sizeof(i64)) as *i64
    let acc_lck_h  = mmap_alloc_buf(MA_MAX_CACC, sizeof(u64)) as *u64
    let acc_lck_rd = mmap_alloc_buf(MA_MAX_CACC, sizeof(i64)) as *i64
    let acc_multi  = mmap_alloc_buf(MA_MAX_CACC, sizeof(i64)) as *i64
    let acc_hsync  = mmap_alloc_buf(MA_MAX_CACC, sizeof(i64)) as *i64
    var acc_cnt: i64 = 0

    // 5. Per-function scan: stamp PRF_THREAD_LOCAL, check Concurrent-UAF, check rwlock-rd write, collect RacerD accesses & relaxed-pub
    fi = 0
    while fi < n {
        if g_funcs[fi].defined == 0 || g_funcs[fi].is_runtime_fn != 0 || ma_is_sync_stdlib(fi) {
            fi += 1; continue
        }
        let fsup = g_mem_suppress_mask | g_funcs[fi].mem_suppress
        let s = g_funcs[fi].ir_start; let c = g_funcs[fi].ir_count
        let vc = g_funcs[fi].vreg_count; let scnt = g_funcs[fi].slot_count
        let sstart = g_funcs[fi].slot_start
        if c <= 0 { fi += 1; continue }

        ma_ensure_vreg_cap(vc + 1)
        ma_ensure_slot_cap(scnt + 1)

        // Reuse vreg scratch:
        //   vreg_loc = esc_thread (1=thread-shared, 0=thread-local)
        //   vreg_aid = local heap alloc id (k+1) or -1
        //   vreg_sslot = local slot idx (if LeaLocal) or -1
        //   vreg_is_lea = 1 if LeaLocal, 2 if LeaGlobal (sslot = global idx), 3 if param ptr (sslot = param_idx)
        //   vreg_off_val = constant byte offset from base (-1 if unknown)
        //   vreg_ckn / vreg_cval = constant int
        //   vreg_fn = LeaFn target fi
        //   vreg_st = 1 if loaded from AtomicLoad(RELAXED)
        var v: i64 = 0
        while v < vc {
            g_ma_vreg_loc[v] = 0; g_ma_vreg_aid[v] = -1; g_ma_vreg_sslot[v] = -1
            g_ma_vreg_is_lea[v] = 0; g_ma_vreg_off_val[v] = 0; g_ma_vreg_off_st[v] = MA_OFF_ZERO
            g_ma_vreg_ckn[v] = 0; g_ma_vreg_cval[v] = 0; g_ma_vreg_fn[v] = -1; g_ma_vreg_st[v] = 0
            v += 1
        }
        var sl: i64 = 0
        while sl < scnt {
            let lsl = &g_all_slots[sstart + sl]
            g_ma_cur_said[sl] = -1
            g_ma_cur_sfn[sl] = -1
            g_ma_cur_soff_val[sl] = 0
            g_ma_cur_soff_st[sl] = MA_OFF_ZERO
            g_ma_cur_rlo[sl] = -1  // holds_hid (heap alloc stored into this local struct)
            g_ma_cur_rhi[sl] = -1  // holds_lsl (local &var stored into this local struct)
            if lsl.is_param != 0 && type_is_ptr(lsl.type_id) {
                g_ma_cur_sloc[sl] = 1
                g_ma_cur_sst[sl] = 3  // param ptr tag
                g_ma_cur_scval[sl] = lsl.param_idx
            } else {
                g_ma_cur_sloc[sl] = 0
                g_ma_cur_sst[sl] = 0
                g_ma_cur_scval[sl] = -1
            }
            sl += 1
        }

        // Quick pre-scan of fi for lock-free sync primitives (Release/Acquire/Fence/Barrier/Once/CondVar/Channel)
        var fn_has_sync: i64 = 0
        var fn_has_fence_rel: i64 = 0
        var fn_has_fence_acq: i64 = 0
        var fn_has_rel_store: i64 = 0
        var fn_has_acq_load: i64 = 0
        var k: i64 = 0
        while k < c {
            let inst = &g_ir[s + k]
            let op = inst.op
            if op == IROp.AtomicFence {
                fn_has_sync = 1
                if inst.imm >= ATOMIC_RELEASE { fn_has_fence_rel = 1 }
                if inst.imm == ATOMIC_ACQUIRE || inst.imm >= ATOMIC_ACQ_REL { fn_has_fence_acq = 1 }
            } else if op >= IROp.AtomicLoad && op <= IROp.AtomicFetchXor {
                if inst.imm >= ATOMIC_ACQUIRE { fn_has_sync = 1 }
                if (op == IROp.AtomicStore || op >= IROp.AtomicXchg) && inst.imm >= ATOMIC_RELEASE { fn_has_rel_store = 1 }
                if (op == IROp.AtomicLoad || op >= IROp.AtomicXchg) && (inst.imm == ATOMIC_ACQUIRE || inst.imm >= ATOMIC_ACQ_REL) { fn_has_acq_load = 1 }
            } else if op == IROp.Call && ma_is_sync_barrier_call(inst) {
                fn_has_sync = 1
            }
            k += 1
        }

        // Pre-scan for thread-escaping locals & allocs in fi (Steensgaard-style 1-pass escape mark)
        var acnt: i64 = 0
        var active_spawn_seen: bool = false
        k = 0
        while k < c {
            let inst = &g_ir[s + k]
            let op = inst.op
            if op == IROp.LeaLocal && inst.dst >= 0 {
                g_ma_vreg_sslot[inst.dst] = inst.imm; g_ma_vreg_is_lea[inst.dst] = 1
                if inst.imm >= 0 && inst.imm < scnt { g_ma_vreg_loc[inst.dst] = g_ma_cur_sloc[inst.imm] }
            } else if op == IROp.LeaGlobal && inst.dst >= 0 {
                g_ma_vreg_sslot[inst.dst] = inst.imm; g_ma_vreg_is_lea[inst.dst] = 2
                if inst.imm >= 0 && inst.imm < g_global_cnt { g_ma_vreg_loc[inst.dst] = gl_shared[inst.imm] }
            } else if op == IROp.SlotLoad && inst.dst >= 0 && inst.imm >= 0 && inst.imm < scnt {
                g_ma_vreg_loc[inst.dst] = g_ma_cur_sloc[inst.imm]
                g_ma_vreg_is_lea[inst.dst] = g_ma_cur_sst[inst.imm]
                g_ma_vreg_sslot[inst.dst] = g_ma_cur_scval[inst.imm]
                g_ma_vreg_aid[inst.dst] = g_ma_cur_said[inst.imm]
            } else if op == IROp.SlotStore && inst.imm >= 0 && inst.imm < scnt && inst.a >= 0 {
                if g_ma_vreg_loc[inst.a] != 0 { g_ma_cur_sloc[inst.imm] = 1 }
                g_ma_cur_sst[inst.imm] = g_ma_vreg_is_lea[inst.a]
                g_ma_cur_scval[inst.imm] = g_ma_vreg_sslot[inst.a]
                g_ma_cur_said[inst.imm] = g_ma_vreg_aid[inst.a]
            } else if (op == IROp.Mov || op == IROp.Cast || op == IROp.Add || op == IROp.Sub) && inst.dst >= 0 && inst.a >= 0 {
                g_ma_vreg_loc[inst.dst] = g_ma_vreg_loc[inst.a]
                g_ma_vreg_is_lea[inst.dst] = g_ma_vreg_is_lea[inst.a]
                g_ma_vreg_sslot[inst.dst] = g_ma_vreg_sslot[inst.a]
                g_ma_vreg_aid[inst.dst] = g_ma_vreg_aid[inst.a]
            } else if op == IROp.Load && inst.dst >= 0 && inst.a >= 0 {
                if g_ma_vreg_loc[inst.a] != 0 && type_is_ptr(inst.tid) { g_ma_vreg_loc[inst.dst] = 1 }
            } else if op == IROp.Store && inst.a >= 0 && inst.b >= 0 {
                if g_ma_vreg_loc[inst.a] != 0 && g_ma_vreg_is_lea[inst.b] == 1 && g_ma_vreg_sslot[inst.b] >= 0 && g_ma_vreg_sslot[inst.b] < scnt {
                    g_ma_cur_sloc[g_ma_vreg_sslot[inst.b]] = 1
                }
            } else if op == IROp.Arg {
                pass_arg_reserve(acnt + 1)
                g_pass_arg_a[acnt] = inst.a; acnt += 1
            } else if op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall {
                var ea: i64 = 0; var ca: i64 = 0; var sk: i64 = 0
                var tr_f: i64 = 0
                if ma_is_spawn_call(inst, &ea, &ca, &sk) {
                    active_spawn_seen = true
                    if ca >= 0 && ca < acnt && g_pass_arg_a[ca] >= 0 {
                        let cv = g_pass_arg_a[ca]
                        g_ma_vreg_loc[cv] = 1
                        if g_ma_vreg_is_lea[cv] == 1 && g_ma_vreg_sslot[cv] >= 0 && g_ma_vreg_sslot[cv] < scnt {
                            g_ma_cur_sloc[g_ma_vreg_sslot[cv]] = 1
                        }
                    }
                } else if ma_is_chan_send_call(inst, &tr_f) {
                    var ai2: i64 = 0
                    while ai2 < acnt {
                        let av = g_pass_arg_a[ai2]
                        if av >= 0 && g_ma_vreg_is_lea[av] == 1 && g_ma_vreg_sslot[av] >= 0 && g_ma_vreg_sslot[av] < scnt {
                            g_ma_cur_sloc[g_ma_vreg_sslot[av]] = 1
                        }
                        ai2 += 1
                    }
                } else if active_spawn_seen && !ma_is_sync_barrier_call(inst) {
                    var ra: i64 = 0
                    let r = audit_call_role(inst, &ra)
                    if r == AllocRole.None && ma_call_flags(inst) == 0 {
                        var ai2: i64 = 0
                        while ai2 < acnt {
                            let av = g_pass_arg_a[ai2]
                            if av >= 0 && g_ma_vreg_is_lea[av] == 1 && g_ma_vreg_sslot[av] >= 0 && g_ma_vreg_sslot[av] < scnt {
                                g_ma_cur_sloc[g_ma_vreg_sslot[av]] = 1
                            }
                            ai2 += 1
                        }
                    }
                }
                acnt = 0
            }
            k += 1
        }

        // Main pass over fi: stamp PRF_THREAD_LOCAL, check Concurrent-UAF, locksets, rwlock-rd writes, relaxed-pub
        var held_lck_h: [8]u64
        var held_lck_rd: [8]i64
        var held_lck_cnt: i64 = 0

        var st_slot: [32]i64
        var st_vreg: [32]i64
        var st_moved: [32]i64
        var st_state: [32]i64  // 1=running, 2=joined, 3=detached
        var st_hid: [32]i64
        var st_lsl: [32]i64
        var st_line: [32]i64
        var st_cnt: i64 = 0

        var tp_hid: [16]i64
        var tp_lsl: [16]i64
        var tp_line: [16]i64
        var tp_cnt: i64 = 0
        var tp_dead_slot: [16]i64
        var tp_dead_cnt: i64 = 0

        var chan_sent_hid: [32]i64
        var chan_sent_line: [32]i64
        var chan_sent_cnt: i64 = 0

        var saw_nonatom_wr_obj_k: i64 = 0
        var saw_nonatom_wr_obj_id: i64 = -1
        var saw_nonatom_wr_line: i64 = 0
        var saw_rel_atom_rd_obj_k: i64 = 0
        var saw_rel_atom_rd_obj_id: i64 = -1
        var saw_rel_atom_rd_line: i64 = 0

        var active_thr_live: i64 = 0
        var hid_esc: [64]i64
        var h0: i64 = 0
        while h0 < 64 { hid_esc[h0] = 0; h0 += 1 }
        var next_hid: i64 = 0

        v = 0
        while v < vc {
            g_ma_vreg_loc[v] = 0; g_ma_vreg_aid[v] = -1; g_ma_vreg_sslot[v] = -1
            g_ma_vreg_is_lea[v] = 0; g_ma_vreg_off_val[v] = 0; g_ma_vreg_off_st[v] = MA_OFF_ZERO
            g_ma_vreg_ckn[v] = 0; g_ma_vreg_cval[v] = 0; g_ma_vreg_fn[v] = -1
            v += 1
        }
        sl = 0
        while sl < scnt {
            let lsl = &g_all_slots[sstart + sl]
            g_ma_cur_said[sl] = -1; g_ma_cur_rlo[sl] = -1; g_ma_cur_rhi[sl] = -1
            g_ma_cur_soff_val[sl] = 0; g_ma_cur_soff_st[sl] = MA_OFF_ZERO
            if lsl.is_param != 0 && type_is_ptr(lsl.type_id) {
                g_ma_cur_sloc[sl] = 1; g_ma_cur_sst[sl] = 3; g_ma_cur_scval[sl] = lsl.param_idx
            } else {
                // Keep g_ma_cur_sloc[sl] from pre-scan for LeaLocal escape!
                g_ma_cur_sst[sl] = 0; g_ma_cur_scval[sl] = -1
            }
            sl += 1
        }

        acnt = 0
        k = 0
        while k < c {
            let inst = &g_ir[s + k]
            let op = inst.op
            if op == IROp.ConstI && inst.dst >= 0 {
                g_ma_vreg_ckn[inst.dst] = 1; g_ma_vreg_cval[inst.dst] = inst.imm
            } else if op == IROp.LeaFn && inst.dst >= 0 {
                g_ma_vreg_fn[inst.dst] = inst.imm
            } else if op == IROp.LeaLocal && inst.dst >= 0 {
                g_ma_vreg_is_lea[inst.dst] = 1; g_ma_vreg_sslot[inst.dst] = inst.imm
                g_ma_vreg_off_val[inst.dst] = 0; g_ma_vreg_off_st[inst.dst] = MA_OFF_ZERO
                if inst.imm >= 0 && inst.imm < scnt { g_ma_vreg_loc[inst.dst] = g_ma_cur_sloc[inst.imm] }
            } else if op == IROp.LeaGlobal && inst.dst >= 0 {
                g_ma_vreg_is_lea[inst.dst] = 2; g_ma_vreg_sslot[inst.dst] = inst.imm
                g_ma_vreg_off_val[inst.dst] = 0; g_ma_vreg_off_st[inst.dst] = MA_OFF_ZERO
                if inst.imm >= 0 && inst.imm < g_global_cnt { g_ma_vreg_loc[inst.dst] = gl_shared[inst.imm] }
            } else if op == IROp.LeaRodata && inst.dst >= 0 {
                g_ma_vreg_loc[inst.dst] = 0
            } else if op == IROp.SlotLoad && inst.dst >= 0 && inst.imm >= 0 && inst.imm < scnt {
                let d = inst.dst; let si2 = inst.imm
                g_ma_vreg_loc[d] = g_ma_cur_sloc[si2]
                g_ma_vreg_aid[d] = g_ma_cur_said[si2]
                if g_ma_cur_said[si2] >= 0 && g_ma_cur_said[si2] < 64 && hid_esc[g_ma_cur_said[si2]] != 0 { g_ma_vreg_loc[d] = 1 }
                g_ma_vreg_is_lea[d] = g_ma_cur_sst[si2]
                g_ma_vreg_sslot[d] = g_ma_cur_scval[si2]
                g_ma_vreg_off_val[d] = g_ma_cur_soff_val[si2]
                g_ma_vreg_off_st[d] = g_ma_cur_soff_st[si2]
            } else if op == IROp.SlotStore && inst.imm >= 0 && inst.imm < scnt && inst.a >= 0 {
                let si2 = inst.imm; let av = inst.a
                if g_ma_vreg_loc[av] != 0 { g_ma_cur_sloc[si2] = 1 }
                g_ma_cur_said[si2] = g_ma_vreg_aid[av]
                g_ma_cur_sst[si2] = g_ma_vreg_is_lea[av]
                g_ma_cur_scval[si2] = g_ma_vreg_sslot[av]
                g_ma_cur_soff_val[si2] = g_ma_vreg_off_val[av]
                g_ma_cur_soff_st[si2] = g_ma_vreg_off_st[av]
                // Forward scalar thread-spawn return vreg into its destination stack variable
                var sti: i64 = 0
                while sti < st_cnt {
                    if st_state[sti] == 1 && st_vreg[sti] == av && st_slot[sti] < 0 { st_slot[sti] = si2 }
                    sti += 1
                }
            } else if (op == IROp.Mov || op == IROp.Cast) && inst.dst >= 0 && inst.a >= 0 {
                let d = inst.dst; let av = inst.a
                g_ma_vreg_loc[d] = g_ma_vreg_loc[av]
                g_ma_vreg_aid[d] = g_ma_vreg_aid[av]
                g_ma_vreg_is_lea[d] = g_ma_vreg_is_lea[av]
                g_ma_vreg_sslot[d] = g_ma_vreg_sslot[av]
                g_ma_vreg_off_val[d] = g_ma_vreg_off_val[av]
                g_ma_vreg_off_st[d] = g_ma_vreg_off_st[av]
                g_ma_vreg_fn[d] = g_ma_vreg_fn[av]
            } else if (op == IROp.Add || op == IROp.Sub) && inst.dst >= 0 && inst.a >= 0 {
                let d = inst.dst; let av = inst.a
                g_ma_vreg_loc[d] = g_ma_vreg_loc[av]
                g_ma_vreg_aid[d] = g_ma_vreg_aid[av]
                g_ma_vreg_is_lea[d] = g_ma_vreg_is_lea[av]
                g_ma_vreg_sslot[d] = g_ma_vreg_sslot[av]
                if inst.b >= 0 && g_ma_vreg_ckn[inst.b] != 0 && g_ma_vreg_off_st[av] != MA_OFF_MAYBE {
                    if op == IROp.Add { g_ma_vreg_off_val[d] = g_ma_vreg_off_val[av] + g_ma_vreg_cval[inst.b] }
                    else              { g_ma_vreg_off_val[d] = g_ma_vreg_off_val[av] - g_ma_vreg_cval[inst.b] }
                    if g_ma_vreg_off_val[d] == 0 { g_ma_vreg_off_st[d] = MA_OFF_ZERO } else { g_ma_vreg_off_st[d] = MA_OFF_NONZERO }
                } else {
                    g_ma_vreg_off_val[d] = 0; g_ma_vreg_off_st[d] = MA_OFF_MAYBE
                }
            } else if op == IROp.Load || op == IROp.Store || op == IROp.LoadIdx || op == IROp.StoreIdx ||
                      op == IROp.Memcpy || op == IROp.Memzero || (op >= IROp.AtomicLoad && op <= IROp.AtomicFetchXor) {
                let is_wr: i64 = (op == IROp.Store || op == IROp.StoreIdx || op == IROp.Memcpy || op == IROp.Memzero ||
                                  op == IROp.AtomicStore || (op >= IROp.AtomicXchg && op <= IROp.AtomicFetchXor)) as i64
                let is_atom: i64 = (op >= IROp.AtomicLoad && op <= IROp.AtomicFetchXor) as i64

                // Forward anonymous sret temp Thread handle copied via Memcpy(LeaLocal(dst), LeaLocal(tmp_sret), 16)
                if op == IROp.Memcpy && inst.a >= 0 && inst.b >= 0 &&
                   g_ma_vreg_is_lea[inst.a] == 1 && g_ma_vreg_is_lea[inst.b] == 1 &&
                   g_ma_vreg_off_st[inst.b] == MA_OFF_ZERO {
                    let dsl = g_ma_vreg_sslot[inst.a]; let ssl = g_ma_vreg_sslot[inst.b]
                    if dsl >= 0 && dsl < scnt && ssl >= 0 && ssl < scnt {
                        if g_ma_cur_rlo[ssl] >= 0 { g_ma_cur_rlo[dsl] = g_ma_cur_rlo[ssl] }
                        if g_ma_cur_rhi[ssl] >= 0 { g_ma_cur_rhi[dsl] = g_ma_cur_rhi[ssl] }
                    }
                    var sti: i64 = 0
                    while sti < st_cnt {
                        if st_state[sti] == 1 && st_moved[sti] == 0 && st_slot[sti] == ssl {
                            st_slot[sti] = dsl; st_moved[sti] = 1
                        }
                        sti += 1
                    }
                }

                // Stamp PRF_THREAD_LOCAL if base pointer(s) are provably thread-local
                var is_tl: bool = (inst.a >= 0 && g_ma_vreg_loc[inst.a] == 0)
                if is_tl && inst.a >= 0 && g_ma_vreg_aid[inst.a] >= 0 && g_ma_vreg_aid[inst.a] < 64 && hid_esc[g_ma_vreg_aid[inst.a]] != 0 {
                    is_tl = false
                }
                if is_tl && op == IROp.Memcpy && inst.b >= 0 && g_ma_vreg_loc[inst.b] != 0 { is_tl = false }
                if is_tl { inst.proof = inst.proof | PRF_THREAD_LOCAL }

                // Track storing heap ptr or &local into local ctx struct (for concurrent-UAF)
                if op == IROp.Store && inst.a >= 0 && inst.b >= 0 {
                    if g_ma_vreg_is_lea[inst.a] == 1 && g_ma_vreg_sslot[inst.a] >= 0 && g_ma_vreg_sslot[inst.a] < scnt {
                        let dst_sl = g_ma_vreg_sslot[inst.a]
                        if g_ma_vreg_aid[inst.b] >= 0 { g_ma_cur_rlo[dst_sl] = g_ma_vreg_aid[inst.b] }
                        if g_ma_vreg_is_lea[inst.b] == 1 && g_ma_vreg_sslot[inst.b] >= 0 { g_ma_cur_rhi[dst_sl] = g_ma_vreg_sslot[inst.b] }
                    } else if g_ma_vreg_loc[inst.a] != 0 && g_ma_vreg_aid[inst.b] >= 0 && g_ma_vreg_aid[inst.b] < 64 {
                        hid_esc[g_ma_vreg_aid[inst.b]] = 1
                    }
                }
                if (op == IROp.Load || op == IROp.LoadIdx) && inst.dst >= 0 && inst.a >= 0 {
                    if g_ma_vreg_loc[inst.a] != 0 && type_is_ptr(inst.tid) {
                        g_ma_vreg_loc[inst.dst] = 1
                        // Track *T field loaded from param struct (e.g. c.mtx, c.scnt) as distinct pointee object (tag=4)
                        if g_ma_vreg_is_lea[inst.a] == 3 {
                            g_ma_vreg_is_lea[inst.dst] = 4
                            g_ma_vreg_sslot[inst.dst] = g_ma_vreg_off_val[inst.a] + inst.imm
                            g_ma_vreg_off_val[inst.dst] = 0
                            g_ma_vreg_off_st[inst.dst] = MA_OFF_ZERO
                        }
                    }
                }

                // Concurrent UAF: accessing heap pointer after chan_send ownership transfer
                if inst.a >= 0 && g_ma_vreg_aid[inst.a] >= 0 && (fsup & MA_CAT_CONCURRENT) == 0 {
                    let ahid = g_ma_vreg_aid[inst.a]
                    var csi: i64 = 0
                    while csi < chan_sent_cnt {
                        if chan_sent_hid[csi] == ahid {
                            audit_diag(fi, MA_CAT_CONCURRENT, true, inst.line, "concurrent use-after-free: accessing heap memory after chan_send transfer", chan_sent_line[csi])
                            break
                        }
                        csi += 1
                    }
                }

                // Determine shared object target (1=GLOBAL, 2=CTX_FIELD, 3=CTX_PTR_FIELD_POINTEE) for RacerD & relaxed-pub
                var okind: i64 = 0; var oid: i64 = -1; var ooff: i64 = 0
                let is_dyn_idx = (op == IROp.LoadIdx || op == IROp.StoreIdx) && (inst.b < 0 || g_ma_vreg_ckn[inst.b] == 0)
                var imm_disp: i64 = 0
                if op == IROp.Load || op == IROp.Store || op == IROp.LoadIdx || op == IROp.StoreIdx { imm_disp = inst.imm }
                if inst.a >= 0 {
                    if g_ma_vreg_is_lea[inst.a] == 2 && g_ma_vreg_sslot[inst.a] >= 0 && g_ma_vreg_sslot[inst.a] < g_global_cnt &&
                       gl_shared[g_ma_vreg_sslot[inst.a]] != 0 {
                        okind = 1; oid = g_ma_vreg_sslot[inst.a]
                        if !is_dyn_idx && g_ma_vreg_off_st[inst.a] != MA_OFF_MAYBE {
                            ooff = g_ma_vreg_off_val[inst.a] + imm_disp
                            if (op == IROp.LoadIdx || op == IROp.StoreIdx) && inst.b >= 0 && g_ma_vreg_ckn[inst.b] != 0 {
                                ooff += g_ma_vreg_cval[inst.b] * inst.aux
                            }
                        } else { ooff = -1 }
                    } else if g_ma_vreg_is_lea[inst.a] == 3 && in_worker[fi] != 0 && worker_ctx_id[fi] >= 0 && worker_ctx_sh[fi] != 0 {
                        okind = 2; oid = worker_ctx_id[fi]
                        if !is_dyn_idx && g_ma_vreg_off_st[inst.a] != MA_OFF_MAYBE {
                            ooff = g_ma_vreg_off_val[inst.a] + imm_disp
                            if (op == IROp.LoadIdx || op == IROp.StoreIdx) && inst.b >= 0 && g_ma_vreg_ckn[inst.b] != 0 {
                                ooff += g_ma_vreg_cval[inst.b] * inst.aux
                            }
                        } else { ooff = -1 }
                    } else if g_ma_vreg_is_lea[inst.a] == 4 && in_worker[fi] != 0 && worker_ctx_id[fi] >= 0 && worker_ctx_sh[fi] != 0 {
                        okind = 3; oid = worker_ctx_id[fi] * 256 + (g_ma_vreg_sslot[inst.a] & 255)
                        if !is_dyn_idx && g_ma_vreg_off_st[inst.a] != MA_OFF_MAYBE {
                            ooff = g_ma_vreg_off_val[inst.a] + imm_disp
                            if (op == IROp.LoadIdx || op == IROp.StoreIdx) && inst.b >= 0 && g_ma_vreg_ckn[inst.b] != 0 {
                                ooff += g_ma_vreg_cval[inst.b] * inst.aux
                            }
                        } else { ooff = -1 }
                    }
                }

                // Check write under rwlock_rdlock (always an immediate static race error!)
                var cur_lck_h: u64 = 0 as u64
                var cur_lck_rd: i64 = 0
                if held_lck_cnt > 0 {
                    // Prefer exclusive lock if any held
                    var li: i64 = 0
                    while li < held_lck_cnt {
                        if held_lck_rd[li] == 0 { cur_lck_h = held_lck_h[li]; cur_lck_rd = 0; break }
                        li += 1
                    }
                    if cur_lck_h == (0 as u64) { cur_lck_h = held_lck_h[0]; cur_lck_rd = 1 }
                }
                if is_wr != 0 && is_atom == 0 && cur_lck_h != (0 as u64) && cur_lck_rd != 0 && !is_tl &&
                   (okind != 0 || (in_worker[fi] != 0 && inst.a >= 0 && (g_ma_vreg_is_lea[inst.a] == 3 || g_ma_vreg_is_lea[inst.a] == 4))) {
                    audit_diag(fi, MA_CAT_RACE, true, inst.line, "data race: writing to shared memory while holding only rwlock read lock", 0)
                }

                // Track relaxed-atomic publication hazards
                if okind != 0 {
                    if is_atom == 0 && is_wr != 0 && cur_lck_h == (0 as u64) {
                        saw_nonatom_wr_obj_k = okind; saw_nonatom_wr_obj_id = oid; saw_nonatom_wr_line = inst.line
                    } else if op == IROp.AtomicStore && inst.imm == ATOMIC_RELAXED && fn_has_fence_rel == 0 && fn_has_rel_store == 0 &&
                              saw_nonatom_wr_obj_k != 0 {
                        // Non-atomic shared write published via ORDER_RELAXED atomic store!
                        var pi: i64 = -1; var j: i64 = 0
                        while j < pub_cnt { if pub_obj_k[j] == okind && pub_obj_id[j] == oid { pi = j; break }; j += 1 }
                        if pi < 0 && pub_cnt < 128 {
                            pi = pub_cnt; pub_cnt += 1
                            pub_obj_k[pi] = okind; pub_obj_id[pi] = oid
                            pub_rel_wr_line[pi] = 0; pub_rel_rd_line[pi] = 0
                        }
                        if pi >= 0 { pub_rel_wr_line[pi] = inst.line; pub_rel_wr_fi[pi] = fi }
                    } else if op == IROp.AtomicLoad && inst.imm == ATOMIC_RELAXED && fn_has_fence_acq == 0 && fn_has_acq_load == 0 {
                        saw_rel_atom_rd_obj_k = okind; saw_rel_atom_rd_obj_id = oid; saw_rel_atom_rd_line = inst.line
                    } else if is_atom == 0 && is_wr == 0 && cur_lck_h == (0 as u64) && saw_rel_atom_rd_obj_k != 0 {
                        var pi: i64 = -1; var j: i64 = 0
                        while j < pub_cnt { if pub_obj_k[j] == saw_rel_atom_rd_obj_k && pub_obj_id[j] == saw_rel_atom_rd_obj_id { pi = j; break }; j += 1 }
                        if pi < 0 && pub_cnt < 128 {
                            pi = pub_cnt; pub_cnt += 1
                            pub_obj_k[pi] = saw_rel_atom_rd_obj_k; pub_obj_id[pi] = saw_rel_atom_rd_obj_id
                            pub_rel_wr_line[pi] = 0; pub_rel_rd_line[pi] = 0
                        }
                        if pi >= 0 { pub_rel_rd_line[pi] = saw_rel_atom_rd_line; pub_rel_rd_fi[pi] = fi }
                    }

                    // Record shared access in RacerD table (only if worker or parent while threads are active!)
                    if (in_worker[fi] != 0 || active_thr_live > 0) && acc_cnt < MA_MAX_CACC {
                        var aw = type_sizeof(inst.tid)
                        if op == IROp.Memcpy || op == IROp.Memzero { aw = inst.imm }
                        if aw <= 0 { aw = 8 }
                        var is_multi: i64 = (worker_mul[fi] >= 2) as i64
                        // parallel_for callbacks operate on disjoint [s, e) element partitions; fixed offsets still conflict!
                        if worker_is_pf[fi] != 0 && ooff < 0 { is_multi = 0 }
                        acc_kind[acc_cnt]   = okind
                        acc_id[acc_cnt]     = oid
                        acc_off[acc_cnt]    = ooff
                        acc_wid[acc_cnt]    = aw
                        acc_fi[acc_cnt]     = fi
                        acc_line[acc_cnt]   = inst.line
                        acc_wr[acc_cnt]     = is_wr
                        acc_atom[acc_cnt]   = is_atom
                        acc_lck_h[acc_cnt]  = cur_lck_h
                        acc_lck_rd[acc_cnt] = cur_lck_rd
                        acc_multi[acc_cnt]  = is_multi
                        acc_hsync[acc_cnt]  = fn_has_sync
                        acc_cnt += 1
                    }
                }
            } else if op == IROp.Arg {
                pass_arg_reserve(acnt + 1)
                g_pass_arg_a[acnt] = inst.a; acnt += 1
            } else if op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall {
                let cfl = ma_call_flags(inst)
                let rarg = ma_call_res_arg(inst)
                var role_arg: i64 = 0
                let role = audit_call_role(inst, &role_arg)
                var ea: i64 = 0; var ca: i64 = 0; var sk: i64 = 0
                var tr_f: i64 = 0

                // Track lock acquire / release for RacerD lockset
                if (cfl & (MF_LOCK_ACQ | MF_LOCK_TRY | MF_LOCK_REL)) != 0 && rarg >= 0 && rarg < acnt && g_pass_arg_a[rarg] >= 0 {
                    let lv = g_pass_arg_a[rarg]
                    let lk_k = g_ma_vreg_is_lea[lv]
                    let lk_id = g_ma_vreg_sslot[lv]
                    let lk_off = g_ma_vreg_off_val[lv]
                    if lk_k != 0 {
                        let lh = ma_conc_lock_hash(lk_k, lk_id, lk_off)
                        let lrd: i64 = ((cfl & MF_RWLOCK_RD) != 0) as i64
                        if (cfl & (MF_LOCK_ACQ | MF_LOCK_TRY)) != 0 {
                            if held_lck_cnt < 8 {
                                held_lck_h[held_lck_cnt] = lh
                                held_lck_rd[held_lck_cnt] = lrd
                                held_lck_cnt += 1
                            }
                        } else {
                            var li: i64 = held_lck_cnt - 1
                            while li >= 0 {
                                if held_lck_h[li] == lh {
                                    held_lck_h[li] = held_lck_h[held_lck_cnt - 1]
                                    held_lck_rd[li] = held_lck_rd[held_lck_cnt - 1]
                                    held_lck_cnt -= 1
                                    break
                                }
                                li -= 1
                            }
                        }
                    }
                }

                // Track thread_spawn / tpool_submit / parallel_for
                if ma_is_spawn_call(inst, &ea, &ca, &sk) {
                    var ctx_hid: i64 = -1; var ctx_lsl: i64 = -1
                    if ca >= 0 && ca < acnt && g_pass_arg_a[ca] >= 0 {
                        let cv = g_pass_arg_a[ca]
                        ctx_hid = g_ma_vreg_aid[cv]
                        if g_ma_vreg_is_lea[cv] == 1 && g_ma_vreg_sslot[cv] >= 0 && g_ma_vreg_sslot[cv] < scnt {
                            ctx_lsl = g_ma_vreg_sslot[cv]
                            if ctx_hid < 0 { ctx_hid = g_ma_cur_rlo[ctx_lsl] }
                            if g_ma_cur_rhi[ctx_lsl] >= 0 { ctx_lsl = g_ma_cur_rhi[ctx_lsl] }
                        }
                        if ctx_hid >= 0 && ctx_hid < 64 { hid_esc[ctx_hid] = 1 }
                    }
                    if sk == 1 && st_cnt < 32 {
                        var tsl: i64 = -1
                        if inst.sret >= 0 && g_ma_vreg_is_lea[inst.sret] == 1 {
                            tsl = g_ma_vreg_sslot[inst.sret]
                        }
                        st_slot[st_cnt] = tsl; st_vreg[st_cnt] = inst.dst; st_moved[st_cnt] = 0; st_state[st_cnt] = 1
                        st_hid[st_cnt] = ctx_hid; st_lsl[st_cnt] = ctx_lsl; st_line[st_cnt] = inst.line
                        st_cnt += 1
                        active_thr_live += 1
                    } else if sk == 2 && tp_cnt < 16 {
                        var is_dead_tp: bool = false
                        if acnt >= 1 && g_pass_arg_a[0] >= 0 && g_ma_vreg_is_lea[g_pass_arg_a[0]] == 1 {
                            let psl = g_ma_vreg_sslot[g_pass_arg_a[0]]
                            var di: i64 = 0
                            while di < tp_dead_cnt {
                                if tp_dead_slot[di] == psl { is_dead_tp = true; break }
                                di += 1
                            }
                        }
                        if !is_dead_tp {
                            tp_hid[tp_cnt] = ctx_hid; tp_lsl[tp_cnt] = ctx_lsl; tp_line[tp_cnt] = inst.line
                            tp_cnt += 1
                            active_thr_live += 1
                        }
                    }
                } else if (cfl & (MF_THREAD_JOIN | MF_THREAD_DETACH)) != 0 && rarg >= 0 && rarg < acnt && g_pass_arg_a[rarg] >= 0 {
                    let tv = g_pass_arg_a[rarg]
                    let is_det = (cfl & MF_THREAD_DETACH) != 0
                    var tsl: i64 = -1
                    if g_ma_vreg_is_lea[tv] == 1 { tsl = g_ma_vreg_sslot[tv] }
                    var ti: i64 = 0
                    while ti < st_cnt {
                        if st_state[ti] == 1 && (tsl < 0 || st_slot[ti] < 0 || st_slot[ti] == tsl) {
                            if is_det { st_state[ti] = 3 }
                            else      { st_state[ti] = 2; if active_thr_live > 0 { active_thr_live -= 1 } }
                        }
                        ti += 1
                    }
                } else if op == IROp.Call && inst.imm >= 0 && inst.imm < n &&
                          (str_eq_cstr(g_funcs[inst.imm].name_ptr, g_funcs[inst.imm].name_len, "tpool_wait_idle") ||
                           str_eq_cstr(g_funcs[inst.imm].name_ptr, g_funcs[inst.imm].name_len, "tpool_destroy")) {
                    tp_cnt = 0
                    if str_eq_cstr(g_funcs[inst.imm].name_ptr, g_funcs[inst.imm].name_len, "tpool_destroy") &&
                       acnt >= 1 && g_pass_arg_a[0] >= 0 && g_ma_vreg_is_lea[g_pass_arg_a[0]] == 1 && tp_dead_cnt < 16 {
                        tp_dead_slot[tp_dead_cnt] = g_ma_vreg_sslot[g_pass_arg_a[0]]
                        tp_dead_cnt += 1
                    }
                } else if ma_is_chan_send_call(inst, &tr_f) && tr_f == 0 && acnt >= 2 && g_pass_arg_a[1] >= 0 {
                    // Unconditional chan_send(ch, val): transfer ownership of heap pointer `val` (or struct field).
                    // If the return value is checked by `if !chan_send(...) { heap_free(p) }`, do not false-error on the failure branch.
                    var is_checked_send: bool = false
                    if inst.dst >= 0 {
                        if k + 1 < c && (g_ir[s + k + 1].op == IROp.BrZ || g_ir[s + k + 1].op == IROp.BrNZ) && g_ir[s + k + 1].a == inst.dst {
                            is_checked_send = true
                        } else if k + 2 < c && g_ir[s + k + 1].op == IROp.LNot && g_ir[s + k + 1].a == inst.dst &&
                                  (g_ir[s + k + 2].op == IROp.BrZ || g_ir[s + k + 2].op == IROp.BrNZ) && g_ir[s + k + 2].a == g_ir[s + k + 1].dst {
                            is_checked_send = true
                        }
                    }
                    let vv = g_pass_arg_a[1]
                    var shid = g_ma_vreg_aid[vv]
                    if shid < 0 && g_ma_vreg_is_lea[vv] == 1 && g_ma_vreg_sslot[vv] >= 0 && g_ma_vreg_sslot[vv] < scnt {
                        shid = g_ma_cur_rlo[g_ma_vreg_sslot[vv]]
                    }
                    if shid >= 0 {
                        if shid < 64 { hid_esc[shid] = 1 }
                        if !is_checked_send && chan_sent_cnt < 32 {
                            chan_sent_hid[chan_sent_cnt] = shid
                            chan_sent_line[chan_sent_cnt] = inst.line
                            chan_sent_cnt += 1
                        }
                    }
                }

                // Concurrent-UAF check on @free / @realloc
                if (role == AllocRole.Free || role == AllocRole.Realloc) && role_arg >= 0 && role_arg < acnt && g_pass_arg_a[role_arg] >= 0 {
                    let fv = g_pass_arg_a[role_arg]
                    let fhid = g_ma_vreg_aid[fv]
                    if fhid >= 0 {
                        var ti: i64 = 0
                        while ti < st_cnt {
                            if (st_state[ti] == 1 || st_state[ti] == 3) && st_hid[ti] == fhid {
                                audit_diag(fi, MA_CAT_CONCURRENT, true, inst.line, "concurrent use-after-free: freeing memory shared with active or detached thread before thread_join", st_line[ti])
                                break
                            }
                            ti += 1
                        }
                        var pi2: i64 = 0
                        while pi2 < tp_cnt {
                            if tp_hid[pi2] == fhid {
                                audit_diag(fi, MA_CAT_CONCURRENT, true, inst.line, "concurrent use-after-free: freeing context submitted to threadpool before tpool_wait_idle", tp_line[pi2])
                                break
                            }
                            pi2 += 1
                        }
                        var ci2: i64 = 0
                        while ci2 < chan_sent_cnt {
                            if chan_sent_hid[ci2] == fhid {
                                audit_diag(fi, MA_CAT_CONCURRENT, true, inst.line, "concurrent use-after-free: freeing heap memory after ownership transfer via chan_send", chan_sent_line[ci2])
                                break
                            }
                            ci2 += 1
                        }
                    }
                }

                acnt = 0
                if (role == AllocRole.Alloc || role == AllocRole.Realloc) && inst.dst >= 0 {
                    let nh = next_hid; next_hid += 1
                    g_ma_vreg_aid[inst.dst] = nh
                    g_ma_vreg_loc[inst.dst] = 0
                } else if inst.dst >= 0 {
                    g_ma_vreg_aid[inst.dst] = -1
                    if type_is_ptr(inst.tid) { g_ma_vreg_loc[inst.dst] = 1 } else { g_ma_vreg_loc[inst.dst] = 0 }
                }
            } else if op == IROp.Ret {
                // Concurrent-UAF check: returning while local stack var is referenced by running/detached thread or active tpool task
                var ti: i64 = 0
                while ti < st_cnt {
                    if (st_state[ti] == 1 || st_state[ti] == 3) && st_lsl[ti] >= 0 {
                        audit_diag(fi, MA_CAT_CONCURRENT, true, inst.line, "concurrent use-after-free: local stack variable escapes to unjoined or detached thread", st_line[ti])
                    }
                    ti += 1
                }
                var pi2: i64 = 0
                while pi2 < tp_cnt {
                    if tp_lsl[pi2] >= 0 {
                        audit_diag(fi, MA_CAT_CONCURRENT, true, inst.line, "concurrent use-after-free: local stack variable submitted to threadpool without tpool_wait_idle", tp_line[pi2])
                    }
                    pi2 += 1
                }
            }
            k += 1
        }
        fi += 1
    }

    // 6. Report broken ORDER_RELAXED publication pairs
    var pj: i64 = 0
    while pj < pub_cnt {
        if pub_rel_wr_line[pj] > 0 && pub_rel_rd_line[pj] > 0 {
            audit_diag(pub_rel_wr_fi[pj], MA_CAT_RACE, true, pub_rel_wr_line[pj], "data race: broken publication using ORDER_RELAXED atomic (requires ORDER_RELEASE/ORDER_ACQUIRE)", pub_rel_rd_line[pj])
        }
        pj += 1
    }

    // 7. RacerD Cross-Thread Access Comparison (deduplicated per shared (kind, id, off))
    var rep_k: [64]i64; var rep_id: [64]i64; var rep_off: [64]i64; var rep_cnt: i64 = 0
    var a: i64 = 0
    while a < acc_cnt {
        if acc_wr[a] == 0 { a += 1; continue }
        var b: i64 = 0
        while b < acc_cnt {
            if a == b && acc_multi[a] == 0 { b += 1; continue }
            if acc_kind[a] != acc_kind[b] || acc_id[a] != acc_id[b] { b += 1; continue }
            // Check overlapping byte ranges (disjoint struct fields NEVER conflict!)
            if acc_off[a] >= 0 && acc_off[b] >= 0 {
                if acc_off[a] + acc_wid[a] <= acc_off[b] || acc_off[b] + acc_wid[b] <= acc_off[a] {
                    b += 1; continue
                }
            }
            if acc_atom[a] != 0 && acc_atom[b] != 0 { b += 1; continue }
            if acc_fi[a] == acc_fi[b] && acc_multi[a] == 0 { b += 1; continue }
            // Check lockset protection (same exclusive lock, or wrlock + rdlock on same RWLock)
            let same_lck = (acc_lck_h[a] != (0 as u64) && acc_lck_h[a] == acc_lck_h[b])
            if same_lck && acc_lck_rd[a] == 0 && (acc_wr[b] == 0 || acc_lck_rd[b] == 0) {
                b += 1; continue
            }
            let mismatched_lck = (acc_lck_h[a] != (0 as u64) && acc_lck_h[b] != (0 as u64) && acc_lck_h[a] != acc_lck_h[b])
            // Skip custom lock-free/barrier protocols unless locks are actively mismatched or atomic/non-atomic are mixed
            if !mismatched_lck && acc_atom[a] == acc_atom[b] && (acc_hsync[a] != 0 || acc_hsync[b] != 0) {
                b += 1; continue
            }
            // Deduplicate per (kind, id, off)
            var dup: bool = false
            var ri: i64 = 0
            while ri < rep_cnt {
                if rep_k[ri] == acc_kind[a] && rep_id[ri] == acc_id[a] && rep_off[ri] == acc_off[a] { dup = true; break }
                ri += 1
            }
            if !dup {
                if rep_cnt < 64 {
                    rep_k[rep_cnt] = acc_kind[a]; rep_id[rep_cnt] = acc_id[a]; rep_off[rep_cnt] = acc_off[a]
                    rep_cnt += 1
                }
                if mismatched_lck {
                    audit_diag(acc_fi[a], MA_CAT_RACE, true, acc_line[a], "data race: shared memory accessed concurrently under mismatched locks", acc_line[b])
                } else if acc_atom[a] != acc_atom[b] {
                    audit_diag(acc_fi[a], MA_CAT_RACE, true, acc_line[a], "data race: mixed atomic and non-atomic concurrent access to shared variable", acc_line[b])
                } else {
                    audit_diag(acc_fi[a], MA_CAT_RACE, true, acc_line[a], "data race: unsynchronized concurrent write to shared memory", acc_line[b])
                }
            }
            b += 1
        }
        a += 1
    }

    sys_munmap(in_worker as *u8, n * sizeof(i64))
    sys_munmap(worker_mul as *u8, n * sizeof(i64))
    sys_munmap(has_spawn_f as *u8, n * sizeof(i64))
    sys_munmap(worker_ctx_id as *u8, n * sizeof(i64))
    sys_munmap(worker_ctx_sh as *u8, n * sizeof(i64))
    sys_munmap(worker_is_pf as *u8, n * sizeof(i64))
    sys_munmap(gl_shared as *u8, gl_cap * sizeof(i64))
    sys_munmap(bfs_q as *u8, (n + 1) * sizeof(i64))
    sys_munmap(acc_kind as *u8, MA_MAX_CACC * sizeof(i64))
    sys_munmap(acc_id as *u8, MA_MAX_CACC * sizeof(i64))
    sys_munmap(acc_off as *u8, MA_MAX_CACC * sizeof(i64))
    sys_munmap(acc_wid as *u8, MA_MAX_CACC * sizeof(i64))
    sys_munmap(acc_fi as *u8, MA_MAX_CACC * sizeof(i64))
    sys_munmap(acc_line as *u8, MA_MAX_CACC * sizeof(i64))
    sys_munmap(acc_wr as *u8, MA_MAX_CACC * sizeof(i64))
    sys_munmap(acc_atom as *u8, MA_MAX_CACC * sizeof(i64))
    sys_munmap(acc_lck_h as *u8, MA_MAX_CACC * sizeof(u64))
    sys_munmap(acc_lck_rd as *u8, MA_MAX_CACC * sizeof(i64))
    sys_munmap(acc_multi as *u8, MA_MAX_CACC * sizeof(i64))
    sys_munmap(acc_hsync as *u8, MA_MAX_CACC * sizeof(i64))
}

fn audit_program() {
    g_ma_prog_mt = 0
    if g_mem_audit == 0 {
        g_ma_prog_mt = 1
        return
    }
    g_audit_errors = 0
    g_audit_warnings = 0
    g_ma_dlc_cnt = 0
    audit_infer_summaries()
    // Mark non-exported, non-address-taken, non-recursive functions eligible for caller-to-callee proofs
    let h_main = fnv1a_cstr("main")
    var fi: i64 = 0
    while fi < g_func_cnt {
        let f = &g_funcs[fi]
        if f.defined != 0 && f.is_runtime_fn == 0 && f.is_exported == 0 &&
           f.addr_taken == 0 && f.alloc_role == AllocRole.None && f.alloc_flags == 0 &&
           g_ma_in_cycle[fi] == 0 && f.name_hash != h_main &&
           f.param_cnt > 0 && f.param_cnt <= MA_MAX_PEFF_ARGS &&
           g_ma_cal_expected[fi] > 0 {
            g_ma_cal_cnt[fi] = 0
        } else {
            g_ma_cal_cnt[fi] = -1
        }
        fi += 1
    }
    // Audit in caller-before-callee order (reverse of Tarjan SCC output) so caller proofs flow into callees
    var ti: i64 = g_ma_topo_cnt - 1
    while ti >= 0 {
        let u = g_ma_topo_order[ti]
        if u >= 0 && u < g_func_cnt && g_funcs[u].defined != 0 && g_funcs[u].is_runtime_fn == 0 {
            audit_fn(u)
        }
        ti -= 1
    }
    // Finalize deferred PRF_LOCAL_LIFECYCLE for allocations passed only to statically-proven BORROW_ONLY helpers
    if g_ma_prog_has_spawn == 0 {
        var di: i64 = 0
        while di < g_ma_dlc_cnt {
            var all_p: bool = true
            var bj: i64 = 0
            while bj < g_ma_dlc_ccnt[di] {
                let cfi = g_ma_dlc_cfi[di * 4 + bj]
                let cp  = g_ma_dlc_cp[di * 4 + bj]
                if cfi < 0 || cfi >= g_func_cnt || cp < 0 || cp >= MA_MAX_PEFF_ARGS ||
                   g_ma_sum_pproven[cfi * MA_MAX_PEFF_ARGS + cp] == 0 {
                    all_p = false; break
                }
                bj += 1
            }
            if all_p {
                let st_d = g_funcs[g_ma_dlc_fi[di]].ir_start
                g_ir[st_d + g_ma_dlc_air[di]].proof = g_ir[st_d + g_ma_dlc_air[di]].proof | PRF_LOCAL_LIFECYCLE
                g_ir[st_d + g_ma_dlc_fir[di]].proof = g_ir[st_d + g_ma_dlc_fir[di]].proof | PRF_LOCAL_LIFECYCLE
            }
            di += 1
        }
    }
    audit_concurrency()
    if g_audit_errors > 0 {
        eprint_cstr("ficshc: static memory audit failed with ")
        eprint_i64(g_audit_errors)
        eprint_cstr(" error(s) (pass --no-mem-audit or @allow(...) to bypass)\n")
        sys_exit(1)
    }
}
