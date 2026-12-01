// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// FicshScript Compiler (ficshc) — Static CFG Allocation-Flow Auditor
// =============================================================================
// Non-Rust philosophy: unrestricted C-style raw pointers & arbitrary aliasing!
//   - Tracks @alloc, @free(i), @consume(i), @realloc(i) across CFG basic blocks
//   - Hard ERROR on definite bugs: unconditional leak, definite double-free,
//     definite use-after-free, and returning address of local stack variable
//   - WARNING on branch-ambiguous paths (MaybeAlive / MaybeFreed)
//   - Unannotated calls `foo(p)` are non-consuming reads (NOT ownership transfers)
//   - Disabled via --no-mem-audit; warnings promoted via --mem-warnings-as-errors
// =============================================================================

const MA_NONE  = 0
const MA_ALIVE = 1
const MA_FREED = 2
const MA_OTHER = 4

const MAX_AUDIT_AIDS  = 64
const MAX_AUDIT_BLKS  = 1024
const MAX_AUDIT_SLOTS = 256

var g_audit_errors: i64 = 0
var g_audit_warnings: i64 = 0

// Scratch buffers (allocated once in audit_init())
var g_ma_blk_start: *i64 = 0
var g_ma_blk_end: *i64 = 0
var g_ma_succ0: *i64 = 0
var g_ma_succ1: *i64 = 0
var g_ma_lbl_blk: *i64 = 0
var g_ma_reached: *i64 = 0
var g_ma_in_st: *i64 = 0      // [MAX_AUDIT_BLKS * MAX_AUDIT_AIDS]
var g_ma_in_said: *i64 = 0    // [MAX_AUDIT_BLKS * MAX_AUDIT_SLOTS]
var g_ma_in_sloc: *i64 = 0    // [MAX_AUDIT_BLKS * MAX_AUDIT_SLOTS]
var g_ma_inst_aid: *i64 = 0   // per IR inst in current fn -> aid or -1
var g_ma_vreg_aid: *i64 = 0
var g_ma_vreg_loc: *i64 = 0
var g_ma_cmp_v: *i64 = 0      // vreg compared against null (0), or -1
var g_ma_cmp_eq: *i64 = 0     // 1 if Eq(v, 0), 0 if Ne(v, 0)
var g_ma_is_zero: *i64 = 0    // 1 if vreg is ConstI(0)

fn audit_init() {
    g_ma_blk_start = arena_alloc(MAX_AUDIT_BLKS * sizeof(i64)) as *i64
    g_ma_blk_end   = arena_alloc(MAX_AUDIT_BLKS * sizeof(i64)) as *i64
    g_ma_succ0     = arena_alloc(MAX_AUDIT_BLKS * sizeof(i64)) as *i64
    g_ma_succ1     = arena_alloc(MAX_AUDIT_BLKS * sizeof(i64)) as *i64
    g_ma_lbl_blk   = arena_alloc(MAX_FN_LABELS * sizeof(i64)) as *i64
    g_ma_reached   = arena_alloc(MAX_AUDIT_BLKS * sizeof(i64)) as *i64
    g_ma_in_st     = arena_alloc(MAX_AUDIT_BLKS * MAX_AUDIT_AIDS * sizeof(i64)) as *i64
    g_ma_in_said   = arena_alloc(MAX_AUDIT_BLKS * MAX_AUDIT_SLOTS * sizeof(i64)) as *i64
    g_ma_in_sloc   = arena_alloc(MAX_AUDIT_BLKS * MAX_AUDIT_SLOTS * sizeof(i64)) as *i64
    g_ma_inst_aid  = arena_alloc(65536 * sizeof(i64)) as *i64
    g_ma_vreg_aid  = arena_alloc(MAX_VREGS * sizeof(i64)) as *i64
    g_ma_vreg_loc  = arena_alloc(MAX_VREGS * sizeof(i64)) as *i64
    g_ma_cmp_v     = arena_alloc(MAX_VREGS * sizeof(i64)) as *i64
    g_ma_cmp_eq    = arena_alloc(MAX_VREGS * sizeof(i64)) as *i64
    g_ma_is_zero   = arena_alloc(MAX_VREGS * sizeof(i64)) as *i64
}

fn audit_diag(fi: i64, is_err: bool, line: i64, msg: *u8, ref_line: i64) {
    var hard = is_err
    if !hard && g_mem_werror != 0 { hard = true }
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
    eprint_cstr("]: ")
    eprint_cstr(msg)
    if ref_line > 0 {
        eprint_cstr(" (allocation/free at line ")
        eprint_i64(ref_line)
        eprint_cstr(")")
    }
    eprint_cstr("\n")
}

// Resolve AllocRole for a Call or CallExtern instruction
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

// Propagate state from block predecessor into successor block `dst_blk`; returns 1 if changed
fn audit_merge_edge(dst_blk: i64, aid_cnt: i64, scnt: i64, cur_st: *i64, cur_said: *i64, cur_sloc: *i64) -> i64 {
    if dst_blk < 0 { return 0 }
    var changed: i64 = 0
    let first = (g_ma_reached[dst_blk] == 0)
    if first {
        g_ma_reached[dst_blk] = 1
        changed = 1
    }
    let st_base = dst_blk * MAX_AUDIT_AIDS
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
    let sl_base = dst_blk * MAX_AUDIT_SLOTS
    var s: i64 = 0
    while s < scnt {
        let old_a = g_ma_in_said[sl_base + s]
        var new_a = cur_said[s]
        if !first {
            if old_a == new_a { new_a = old_a }
            else if old_a < 0 { new_a = cur_said[s] }
            else if cur_said[s] < 0 { new_a = old_a }
            else { new_a = old_a }
        }
        if new_a != old_a {
            g_ma_in_said[sl_base + s] = new_a
            changed = 1
        }
        let old_l = g_ma_in_sloc[sl_base + s]
        let new_l = old_l | cur_sloc[s]
        if new_l != old_l {
            g_ma_in_sloc[sl_base + s] = new_l
            changed = 1
        }
        s += 1
    }
    return changed
}

fn audit_fn(fi: i64) {
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    if cnt <= 0 || cnt >= 65536 { return }
    let vc    = g_funcs[fi].vreg_count
    let lcnt  = g_funcs[fi].label_count
    let sstart = g_funcs[fi].slot_start
    var scnt  = g_funcs[fi].slot_count
    if scnt > MAX_AUDIT_SLOTS { scnt = MAX_AUDIT_SLOTS }
    let ret_is_ptr = type_is_ptr(g_funcs[fi].ret_tid)

    // Quick pre-scan: assign deterministic alloc_ids & skip functions with nothing to audit
    var aid_cnt: i64 = 0
    var aid_alloc_line: [64]i64
    var aid_free_line: [64]i64
    var has_any_role: bool = false

    var i: i64 = 0
    while i < cnt {
        g_ma_inst_aid[i] = -1
        let inst = &g_ir[start + i]
        if inst.op == IROp.Call || inst.op == IROp.CallExtern {
            var arg_i: i64 = 0
            let role = audit_call_role(inst, &arg_i)
            if role != AllocRole.None {
                has_any_role = true
                if (role == AllocRole.Alloc || role == AllocRole.Realloc) && aid_cnt < MAX_AUDIT_AIDS {
                    g_ma_inst_aid[i] = aid_cnt
                    aid_alloc_line[aid_cnt] = inst.line
                    aid_free_line[aid_cnt] = 0
                    aid_cnt += 1
                }
            }
        }
        i += 1
    }
    if !has_any_role && !ret_is_ptr {
        return
    }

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
            if blk_cnt >= MAX_AUDIT_BLKS { return }
            g_ma_blk_start[blk_cnt] = i
            g_ma_lbl_blk[g_ir[start + i].dst] = blk_cnt
            blk_cnt += 1
            in_blk = true
            i += 1
            continue
        }
        if !in_blk {
            if blk_cnt >= MAX_AUDIT_BLKS { return }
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

    // Initialize block entry states
    b = 0
    while b < blk_cnt {
        g_ma_reached[b] = 0
        var a: i64 = 0
        while a < aid_cnt { g_ma_in_st[b * MAX_AUDIT_AIDS + a] = MA_NONE; a += 1 }
        var s: i64 = 0
        while s < scnt {
            g_ma_in_said[b * MAX_AUDIT_SLOTS + s] = -1
            g_ma_in_sloc[b * MAX_AUDIT_SLOTS + s] = 0
            s += 1
        }
        b += 1
    }
    g_ma_reached[0] = 1
    var a0: i64 = 0
    while a0 < aid_cnt { g_ma_in_st[a0] = MA_OTHER; a0 += 1 }

    // Fixed-point CFG dataflow + final diagnostic pass (phase 0 = solve, phase 1 = emit diagnostics!)
    var cur_st: [64]i64
    var cur_said: [256]i64
    var cur_sloc: [256]i64
    var alt_st: [64]i64
    var arg_v: [16]i64

    var phase: i64 = 0
    while phase < 2 {
        var max_it: i64 = 8
        if phase == 1 { max_it = 1 }
        var iter: i64 = 0
        while iter < max_it {
            var any_changed: i64 = 0
            // Reset per-vreg maps once per sweep
            var v: i64 = 0
            while v < vc {
                g_ma_vreg_aid[v] = -1
                g_ma_vreg_loc[v] = 0
                g_ma_cmp_v[v] = -1
                g_ma_cmp_eq[v] = 0
                g_ma_is_zero[v] = 0
                v += 1
            }

            b = 0
            while b < blk_cnt {
                if g_ma_reached[b] == 0 { b += 1; continue }
                var a: i64 = 0
                while a < aid_cnt { cur_st[a] = g_ma_in_st[b * MAX_AUDIT_AIDS + a]; a += 1 }
                var s: i64 = 0
                while s < scnt {
                    cur_said[s] = g_ma_in_said[b * MAX_AUDIT_SLOTS + s]
                    cur_sloc[s] = g_ma_in_sloc[b * MAX_AUDIT_SLOTS + s]
                    s += 1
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
                            g_ma_vreg_loc[inst.dst] = 0
                            if inst.imm == 0 { g_ma_is_zero[inst.dst] = 1 }
                        }
                    } else if op == IROp.LeaLocal {
                        if inst.dst >= 0 {
                            g_ma_vreg_loc[inst.dst] = 1
                            g_ma_vreg_aid[inst.dst] = -1
                        }
                        // Taking &local_ptr (out-param): conservatively untrack to avoid false leak
                        if inst.imm >= 0 && inst.imm < scnt {
                            let stid = g_all_slots[sstart + inst.imm].type_id
                            if type_is_ptr(stid) {
                                let oa = cur_said[inst.imm]
                                if oa >= 0 && oa < aid_cnt { cur_st[oa] = MA_OTHER }
                                cur_said[inst.imm] = -1
                            }
                        }
                    } else if op == IROp.SlotLoad {
                        if inst.dst >= 0 && inst.imm >= 0 && inst.imm < scnt {
                            g_ma_vreg_aid[inst.dst] = cur_said[inst.imm]
                            g_ma_vreg_loc[inst.dst] = cur_sloc[inst.imm]
                        }
                    } else if op == IROp.SlotStore {
                        if inst.imm >= 0 && inst.imm < scnt && inst.a >= 0 {
                            cur_said[inst.imm] = g_ma_vreg_aid[inst.a]
                            cur_sloc[inst.imm] = g_ma_vreg_loc[inst.a]
                        }
                    } else if op == IROp.Mov || op == IROp.Cast || op == IROp.Add || op == IROp.Sub {
                        if inst.dst >= 0 && inst.a >= 0 {
                            g_ma_vreg_aid[inst.dst] = g_ma_vreg_aid[inst.a]
                            g_ma_vreg_loc[inst.dst] = g_ma_vreg_loc[inst.a]
                        }
                    } else if op == IROp.Eq || op == IROp.Ne {
                        if inst.dst >= 0 && inst.a >= 0 && inst.b >= 0 {
                            if g_ma_is_zero[inst.b] != 0 && g_ma_vreg_aid[inst.a] >= 0 {
                                g_ma_cmp_v[inst.dst] = inst.a
                                g_ma_cmp_eq[inst.dst] = (op == IROp.Eq) as i64
                            } else if g_ma_is_zero[inst.a] != 0 && g_ma_vreg_aid[inst.b] >= 0 {
                                g_ma_cmp_v[inst.dst] = inst.b
                                g_ma_cmp_eq[inst.dst] = (op == IROp.Eq) as i64
                            }
                        }
                    } else if op == IROp.Load || op == IROp.LoadIdx {
                        // Check UAF on dereferenced pointer
                        if phase == 1 && inst.a >= 0 {
                            let aid = g_ma_vreg_aid[inst.a]
                            if aid >= 0 && aid < aid_cnt {
                                let st = cur_st[aid]
                                if st == MA_FREED {
                                    audit_diag(fi, true, inst.line, "definite use-after-free on pointer read", aid_free_line[aid])
                                } else if (st & MA_FREED) != 0 {
                                    audit_diag(fi, false, inst.line, "potential use-after-free on pointer read", aid_free_line[aid])
                                }
                            }
                        }
                    } else if op == IROp.Store || op == IROp.StoreIdx {
                        // Check UAF on destination pointer
                        if phase == 1 && inst.a >= 0 {
                            let aid = g_ma_vreg_aid[inst.a]
                            if aid >= 0 && aid < aid_cnt {
                                let st = cur_st[aid]
                                if st == MA_FREED {
                                    audit_diag(fi, true, inst.line, "definite use-after-free on pointer write", aid_free_line[aid])
                                } else if (st & MA_FREED) != 0 {
                                    audit_diag(fi, false, inst.line, "potential use-after-free on pointer write", aid_free_line[aid])
                                }
                            }
                        }
                        // Storing a tracked pointer into memory (struct field / array / global / out-param) transfers ownership!
                        var val_v = inst.b
                        if op == IROp.StoreIdx { val_v = inst.sret }
                        if val_v >= 0 {
                            let vaid = g_ma_vreg_aid[val_v]
                            if vaid >= 0 && vaid < aid_cnt {
                                cur_st[vaid] = MA_OTHER
                            }
                        }
                    } else if op == IROp.Memcpy || op == IROp.Memzero {
                        if phase == 1 && inst.a >= 0 {
                            let aid = g_ma_vreg_aid[inst.a]
                            if aid >= 0 && aid < aid_cnt {
                                let st = cur_st[aid]
                                if st == MA_FREED {
                                    audit_diag(fi, true, inst.line, "definite use-after-free in memory copy/zero", aid_free_line[aid])
                                } else if (st & MA_FREED) != 0 {
                                    audit_diag(fi, false, inst.line, "potential use-after-free in memory copy/zero", aid_free_line[aid])
                                }
                            }
                        }
                        if phase == 1 && op == IROp.Memcpy && inst.b >= 0 {
                            let aid = g_ma_vreg_aid[inst.b]
                            if aid >= 0 && aid < aid_cnt {
                                let st = cur_st[aid]
                                if st == MA_FREED {
                                    audit_diag(fi, true, inst.line, "definite use-after-free in memory copy source", aid_free_line[aid])
                                } else if (st & MA_FREED) != 0 {
                                    audit_diag(fi, false, inst.line, "potential use-after-free in memory copy source", aid_free_line[aid])
                                }
                            }
                        }
                    } else if op == IROp.Arg {
                        if acnt < 16 {
                            arg_v[acnt] = inst.a
                            acnt += 1
                        }
                    } else if op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall {
                        var role_arg: i64 = 0
                        let role = audit_call_role(inst, &role_arg)
                        // Check all passed args for UAF (or double-free if Free/Realloc!)
                        var ai: i64 = 0
                        while ai < acnt {
                            let av = arg_v[ai]
                            if av >= 0 {
                                let aid = g_ma_vreg_aid[av]
                                if aid >= 0 && aid < aid_cnt {
                                    let st = cur_st[aid]
                                    if (role == AllocRole.Free || role == AllocRole.Realloc) && ai == role_arg {
                                        if phase == 1 {
                                            if st == MA_FREED {
                                                audit_diag(fi, true, inst.line, "definite double-free of allocation", aid_free_line[aid])
                                            } else if (st & MA_FREED) != 0 {
                                                audit_diag(fi, false, inst.line, "potential double-free on some control-flow path", aid_free_line[aid])
                                            }
                                        }
                                        cur_st[aid] = MA_FREED
                                        if aid_free_line[aid] == 0 { aid_free_line[aid] = inst.line }
                                    } else if role == AllocRole.Consume && ai == role_arg {
                                        if phase == 1 {
                                            if st == MA_FREED {
                                                audit_diag(fi, true, inst.line, "definite use-after-free passing freed pointer to @consume", aid_free_line[aid])
                                            } else if (st & MA_FREED) != 0 {
                                                audit_diag(fi, false, inst.line, "potential use-after-free passing pointer to @consume", aid_free_line[aid])
                                            }
                                        }
                                        cur_st[aid] = MA_OTHER // explicit @consume transfers ownership
                                    } else {
                                        // Unannotated call: non-consuming read/use (DO NOT transfer ownership!)
                                        if phase == 1 {
                                            if st == MA_FREED {
                                                audit_diag(fi, true, inst.line, "definite use-after-free passing freed pointer to function", aid_free_line[aid])
                                            } else if (st & MA_FREED) != 0 {
                                                audit_diag(fi, false, inst.line, "potential use-after-free passing pointer to function", aid_free_line[aid])
                                            }
                                        }
                                    }
                                }
                            }
                            ai += 1
                        }
                        acnt = 0
                        // If @alloc or @realloc, bind returned vreg to this site's aid as MA_ALIVE!
                        let new_aid = g_ma_inst_aid[k]
                        if new_aid >= 0 && inst.dst >= 0 {
                            cur_st[new_aid] = MA_ALIVE
                            g_ma_vreg_aid[inst.dst] = new_aid
                            g_ma_vreg_loc[inst.dst] = 0
                        }
                    } else if op == IROp.Ret {
                        // 1. Check stack-address escape (`return &local`)!
                        if phase == 1 && ret_is_ptr && inst.a >= 0 && g_ma_vreg_loc[inst.a] != 0 {
                            audit_diag(fi, true, inst.line, "returning address of local stack variable (dangling pointer)", 0)
                        }
                        // 2. Returning a tracked allocation transfers ownership to caller!
                        if inst.a >= 0 {
                            let raid = g_ma_vreg_aid[inst.a]
                            if raid >= 0 && raid < aid_cnt {
                                if phase == 1 {
                                    if cur_st[raid] == MA_FREED {
                                        audit_diag(fi, true, inst.line, "returning already-freed pointer", aid_free_line[raid])
                                    } else if (cur_st[raid] & MA_FREED) != 0 {
                                        audit_diag(fi, false, inst.line, "potentially returning freed pointer", aid_free_line[raid])
                                    }
                                }
                                cur_st[raid] = MA_OTHER
                            }
                        }
                        // 3. Check for definite or potential memory leaks across all tracked allocations!
                        if phase == 1 {
                            var la: i64 = 0
                            while la < aid_cnt {
                                let lst = cur_st[la]
                                if lst == MA_ALIVE {
                                    audit_diag(fi, true, inst.line, "definite memory leak before return", aid_alloc_line[la])
                                } else if (lst & MA_ALIVE) != 0 {
                                    audit_diag(fi, false, inst.line, "potential memory leak on some control-flow path", aid_alloc_line[la])
                                }
                                la += 1
                            }
                        }
                    }
                    k += 1
                }

                // Propagate block exit state into successor blocks (with null-check path refinement!)
                if phase == 0 {
                    let last_inst = &g_ir[start + kend - 1]
                    if (last_inst.op == IROp.BrZ || last_inst.op == IROp.BrNZ) && last_inst.a >= 0 {
                        // Check if branching on `p == null` / `p != null` / `p` directly!
                        var null_aid: i64 = -1
                        var null_on_taken: bool = false
                        let cv = g_ma_cmp_v[last_inst.a]
                        if cv >= 0 {
                            null_aid = g_ma_vreg_aid[cv]
                            let is_eq = (g_ma_cmp_eq[last_inst.a] != 0)
                            if last_inst.op == IROp.BrNZ { null_on_taken = is_eq }
                            else                         { null_on_taken = !is_eq }
                        } else if g_ma_vreg_aid[last_inst.a] >= 0 {
                            null_aid = g_ma_vreg_aid[last_inst.a]
                            null_on_taken = (last_inst.op == IROp.BrZ)
                        }

                        if null_aid >= 0 && null_aid < aid_cnt {
                            var a2: i64 = 0
                            while a2 < aid_cnt { alt_st[a2] = cur_st[a2]; a2 += 1 }
                            alt_st[null_aid] = MA_OTHER
                            if null_on_taken {
                                any_changed += audit_merge_edge(g_ma_succ0[b], aid_cnt, scnt, &alt_st[0], &cur_said[0], &cur_sloc[0])
                                any_changed += audit_merge_edge(g_ma_succ1[b], aid_cnt, scnt, &cur_st[0], &cur_said[0], &cur_sloc[0])
                            } else {
                                any_changed += audit_merge_edge(g_ma_succ0[b], aid_cnt, scnt, &cur_st[0], &cur_said[0], &cur_sloc[0])
                                any_changed += audit_merge_edge(g_ma_succ1[b], aid_cnt, scnt, &alt_st[0], &cur_said[0], &cur_sloc[0])
                            }
                        } else {
                            any_changed += audit_merge_edge(g_ma_succ0[b], aid_cnt, scnt, &cur_st[0], &cur_said[0], &cur_sloc[0])
                            any_changed += audit_merge_edge(g_ma_succ1[b], aid_cnt, scnt, &cur_st[0], &cur_said[0], &cur_sloc[0])
                        }
                    } else {
                        any_changed += audit_merge_edge(g_ma_succ0[b], aid_cnt, scnt, &cur_st[0], &cur_said[0], &cur_sloc[0])
                        any_changed += audit_merge_edge(g_ma_succ1[b], aid_cnt, scnt, &cur_st[0], &cur_said[0], &cur_sloc[0])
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
        eprint_cstr(" error(s) (pass --no-mem-audit to bypass)\n")
        sys_exit(1)
    }
}
