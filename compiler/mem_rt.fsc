// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
//
// This file is a Runtime Component under Section 5.2 of the License.

// FicshScript Compiler (ficshc) - Tiered Runtime Memory Verification
// Implements all 4 runtime memory tiers:
//   --memory=off        (0): Zero checks, zero hooks, bare-metal speed
//   --memory=fast       (1): DEFAULT (even in -O2). Slice bounds checks,
//                            null-deref traps, O(1) alloc/free double-free &
//                            invalid-free traps, and exit leak summary
//   --memory=strict     (2): Adds compiler-emitted MemCheck on heap accesses,
//                            fast [min,max) external FFI bypass, 0xDD poison +
//                            quarantine UAF & heap buffer overflow detection
//   --memory=provenance (3): Adds spatial+temporal pointer-arithmetic provenance
//                            verification (catches cross-object overflow)

var g_rt_fn_trap: i64 = -1
var g_rt_fn_on_alloc: i64 = -1
var g_rt_fn_on_free: i64 = -1
var g_rt_fn_pre_realloc: i64 = -1
var g_rt_fn_on_realloc: i64 = -1
var g_rt_fn_on_exit: i64 = -1
var g_rt_fn_check_access: i64 = -1
var g_rt_fn_check_prov: i64 = -1
var g_rt_fn_check_range: i64 = -1
var g_rt_fn_try_range: i64 = -1
var g_rt_fn_prov_expose: i64 = -1
var g_rt_fn_prov_from_int: i64 = -1
var g_rt_fn_stack_push: i64 = -1
var g_rt_fn_stack_pop: i64 = -1
var g_rt_fn_race_check: i64 = -1
var g_rt_fn_tsan_range: i64 = -1
var g_rt_fn_tsan_sync_rel: i64 = -1
var g_rt_fn_tsan_sync_acq: i64 = -1
var g_rt_fn_tsan_rw_op: i64 = -1
var g_rt_fn_tsan_fence: i64 = -1
var g_rt_fn_enable_mt: i64 = -1
var g_rt_fn_reg_slab: i64 = -1
var g_rt_fn_check_redzone: i64 = -1
var g_rt_fn_mark_init: i64 = -1
var g_rt_fn_copy_init: i64 = -1
var g_rt_fn_region_alloc: i64 = -1
var g_rt_fn_region_reset: i64 = -1
var g_rt_fn_res_acq: i64 = -1
var g_rt_fn_res_rel: i64 = -1
var g_rt_fn_res_use: i64 = -1
var g_rt_fn_lck_op: i64 = -1
var g_rt_fn_heap_alloc_z: i64 = -1
var g_rt_fn_heap_alloc_ug: i64 = -1
var g_rt_fn_heap_free_ug: i64 = -1
var g_rt_fn_win_init_args: i64 = -1
var g_rt_gl_min_addr: i64 = -1
var g_rt_gl_max_addr: i64 = -1
var g_rt_gl_mru_base: i64 = -1
var g_rt_gl_mru_size: i64 = -1
var g_rt_program_has_allocs: i64 = 0

var g_rt_v_nonnull: *i64 = 0
var g_rt_v_static: *i64 = 0
var g_rt_v_pbase: *i64 = 0
var g_rt_v_slot: *i64 = 0
var g_rt_v_full_init: *i64 = 0
var g_rt_v_zero: *i64 = 0
var g_rt_v_stk_obj: *i64 = 0
var g_rt_v_gen: *i64 = 0
var g_rt_v_cap: i64 = 0
var g_rt_s_static: *i64 = 0
var g_rt_s_nonnull: *i64 = 0
var g_rt_s_pbase: *i64 = 0
var g_rt_s_full_init: *i64 = 0
var g_rt_s_shadow_pb: *i64 = 0
var g_rt_s_stk_need: *i64 = 0
var g_rt_s_gen: *i64 = 0
var g_rt_s_cap: i64 = 0
var g_rt_cur_bb_gen: i64 = 0

fn mem_rt_init() {
    g_rt_v_cap = 8192
    g_rt_s_cap = 1024
    g_rt_v_nonnull   = mmap_alloc_buf(g_rt_v_cap, sizeof(i64)) as *i64
    g_rt_v_static    = mmap_alloc_buf(g_rt_v_cap, sizeof(i64)) as *i64
    g_rt_v_pbase     = mmap_alloc_buf(g_rt_v_cap, sizeof(i64)) as *i64
    g_rt_v_slot      = mmap_alloc_buf(g_rt_v_cap, sizeof(i64)) as *i64
    g_rt_v_full_init = mmap_alloc_buf(g_rt_v_cap, sizeof(i64)) as *i64
    g_rt_v_zero      = mmap_alloc_buf(g_rt_v_cap, sizeof(i64)) as *i64
    g_rt_v_stk_obj   = mmap_alloc_buf(g_rt_v_cap, sizeof(i64)) as *i64
    g_rt_v_gen       = mmap_alloc_buf(g_rt_v_cap, sizeof(i64)) as *i64
    g_rt_s_static    = mmap_alloc_buf(g_rt_s_cap, sizeof(i64)) as *i64
    g_rt_s_nonnull   = mmap_alloc_buf(g_rt_s_cap, sizeof(i64)) as *i64
    g_rt_s_pbase     = mmap_alloc_buf(g_rt_s_cap, sizeof(i64)) as *i64
    g_rt_s_full_init = mmap_alloc_buf(g_rt_s_cap, sizeof(i64)) as *i64
    g_rt_s_shadow_pb = mmap_alloc_buf(g_rt_s_cap, sizeof(i64)) as *i64
    g_rt_s_stk_need  = mmap_alloc_buf(g_rt_s_cap, sizeof(i64)) as *i64
    g_rt_s_gen       = mmap_alloc_buf(g_rt_s_cap, sizeof(i64)) as *i64
    g_rt_cur_bb_gen  = 1
    g_rt_fn_trap = -1
    g_rt_fn_on_alloc = -1
    g_rt_fn_on_free = -1
    g_rt_fn_pre_realloc = -1
    g_rt_fn_on_realloc = -1
    g_rt_fn_on_exit = -1
    g_rt_fn_check_access = -1
    g_rt_fn_check_prov = -1
    g_rt_fn_check_range = -1
    g_rt_fn_try_range = -1
    g_rt_fn_prov_expose = -1
    g_rt_fn_prov_from_int = -1
    g_rt_fn_stack_push = -1
    g_rt_fn_stack_pop = -1
    g_rt_fn_race_check = -1
    g_rt_fn_reg_slab = -1
    g_rt_fn_check_redzone = -1
    g_rt_fn_mark_init = -1
    g_rt_fn_copy_init = -1
    g_rt_fn_region_alloc = -1
    g_rt_fn_region_reset = -1
    g_rt_fn_res_acq = -1
    g_rt_fn_res_rel = -1
    g_rt_fn_res_use = -1
    g_rt_fn_lck_op = -1
    g_rt_fn_heap_alloc_z = -1
    g_rt_fn_win_init_args = -1
    g_rt_gl_min_addr = -1
    g_rt_gl_max_addr = -1
    g_rt_gl_mru_base = -1
    g_rt_gl_mru_size = -1
    g_rt_program_has_allocs = 0
}

fn mem_rt_ensure_vreg_cap(need: i64) {
    if need <= g_rt_v_cap { return }
    let old = g_rt_v_cap
    var nc = old
    g_rt_v_nonnull   = mmap_grow_buf(g_rt_v_nonnull as *u8, old, sizeof(i64), need, &nc) as *i64
    g_rt_v_static    = mmap_grow_buf(g_rt_v_static as *u8, old, sizeof(i64), need, &nc) as *i64
    g_rt_v_pbase     = mmap_grow_buf(g_rt_v_pbase as *u8, old, sizeof(i64), need, &nc) as *i64
    g_rt_v_slot      = mmap_grow_buf(g_rt_v_slot as *u8, old, sizeof(i64), need, &nc) as *i64
    g_rt_v_full_init = mmap_grow_buf(g_rt_v_full_init as *u8, old, sizeof(i64), need, &nc) as *i64
    g_rt_v_zero      = mmap_grow_buf(g_rt_v_zero as *u8, old, sizeof(i64), need, &nc) as *i64
    g_rt_v_stk_obj   = mmap_grow_buf(g_rt_v_stk_obj as *u8, old, sizeof(i64), need, &nc) as *i64
    g_rt_v_gen       = mmap_grow_buf(g_rt_v_gen as *u8, old, sizeof(i64), need, &g_rt_v_cap) as *i64
}

fn mem_rt_ensure_slot_cap(need: i64) {
    if need <= g_rt_s_cap { return }
    let old = g_rt_s_cap
    var nc = old
    g_rt_s_static    = mmap_grow_buf(g_rt_s_static as *u8, old, sizeof(i64), need, &nc) as *i64
    g_rt_s_nonnull   = mmap_grow_buf(g_rt_s_nonnull as *u8, old, sizeof(i64), need, &nc) as *i64
    g_rt_s_pbase     = mmap_grow_buf(g_rt_s_pbase as *u8, old, sizeof(i64), need, &nc) as *i64
    g_rt_s_full_init = mmap_grow_buf(g_rt_s_full_init as *u8, old, sizeof(i64), need, &nc) as *i64
    g_rt_s_shadow_pb = mmap_grow_buf(g_rt_s_shadow_pb as *u8, old, sizeof(i64), need, &nc) as *i64
    g_rt_s_stk_need  = mmap_grow_buf(g_rt_s_stk_need as *u8, old, sizeof(i64), need, &nc) as *i64
    g_rt_s_gen       = mmap_grow_buf(g_rt_s_gen as *u8, old, sizeof(i64), need, &g_rt_s_cap) as *i64
}

// O(1) BB-generation accessors (avoids O(vregs*labels) resets on every IROp.Label)
fn rt_get_v_nonnull(v: i64) -> i64 {
    if g_rt_v_static[v] != 0 { return 1 }
    if g_rt_v_gen[v] == g_rt_cur_bb_gen { return g_rt_v_nonnull[v] }
    return 0
}
fn rt_get_v_pbase(v: i64) -> i64 {
    if g_rt_v_gen[v] == g_rt_cur_bb_gen { return g_rt_v_pbase[v] }
    return -1
}
fn rt_set_v_bb(v: i64, nonnull: i64, pbase: i64) {
    g_rt_v_nonnull[v] = nonnull
    g_rt_v_pbase[v] = pbase
    g_rt_v_gen[v] = g_rt_cur_bb_gen
}
fn rt_set_v_nonnull(v: i64, val: i64) {
    if g_rt_v_gen[v] != g_rt_cur_bb_gen {
        g_rt_v_pbase[v] = -1
        g_rt_v_gen[v] = g_rt_cur_bb_gen
    }
    g_rt_v_nonnull[v] = val
}
fn rt_set_v_pbase(v: i64, pb: i64) {
    if g_rt_v_gen[v] != g_rt_cur_bb_gen {
        g_rt_v_nonnull[v] = (g_rt_v_static[v] != 0) as i64
        g_rt_v_gen[v] = g_rt_cur_bb_gen
    }
    g_rt_v_pbase[v] = pb
}
fn rt_get_s_nonnull(s: i64) -> i64 {
    if g_rt_s_static[s] != 0 { return 1 }
    if g_rt_s_gen[s] == g_rt_cur_bb_gen { return g_rt_s_nonnull[s] }
    return 0
}
fn rt_get_s_pbase(s: i64) -> i64 {
    if g_rt_s_gen[s] == g_rt_cur_bb_gen { return g_rt_s_pbase[s] }
    return -1
}
fn rt_set_s_bb(s: i64, nonnull: i64, pbase: i64) {
    g_rt_s_nonnull[s] = nonnull
    g_rt_s_pbase[s] = pbase
    g_rt_s_gen[s] = g_rt_cur_bb_gen
}
fn rt_set_s_nonnull(s: i64, val: i64) {
    if g_rt_s_gen[s] != g_rt_cur_bb_gen {
        g_rt_s_pbase[s] = -1
        g_rt_s_gen[s] = g_rt_cur_bb_gen
    }
    g_rt_s_nonnull[s] = val
}
fn rt_set_s_pbase(s: i64, pb: i64) {
    if g_rt_s_gen[s] != g_rt_cur_bb_gen {
        g_rt_s_nonnull[s] = (g_rt_s_static[s] != 0) as i64
        g_rt_s_gen[s] = g_rt_cur_bb_gen
    }
    g_rt_s_pbase[s] = pb
}

fn mem_rt_dom32(dom: u64) -> i64 {
    if dom == (0 as u64) { return 0 }
    var h = ((dom ^ (dom >> (32 as u64))) & (0xFFFFFFFF as u64)) as i64
    if h == 0 { h = 1 }
    return h
}

fn rt_emit_str(b: *Buf, s: *u8) {
    buf_bytes(b, s, cstr_len(s))
}

fn rt_emit_i64(b: *Buf, v: i64) {
    var tmp: [24]u8
    var n = v
    if n == 0 { buf_u8(b, 48 as u8); return }
    if n < 0 { buf_u8(b, 45 as u8); n = -n }
    var idx: i64 = 23
    while n > 0 { tmp[idx] = ((n % 10) + 48) as u8; n = n / 10; idx -= 1 }
    buf_bytes(b, &tmp[idx + 1], 23 - idx)
}

fn rt_emit_line(b: *Buf, s: *u8) {
    let n = cstr_len(s)
    buf_bytes(b, s, n)
    buf_u8(b, 10)
}

// Detect whether the user's program declares `fn main(...)` with parameters
fn win_tokens_main_has_params() -> bool {
    var i: i64 = 0
    while i + 3 < g_tok_cnt {
        if g_toks[i].kind == TokKind.KwFn &&
           g_toks[i + 1].kind == TokKind.Ident &&
           str_eq_cstr(g_toks[i + 1].ptr, g_toks[i + 1].len, "main") &&
           g_toks[i + 2].kind == TokKind.LParen &&
           g_toks[i + 3].kind != TokKind.RParen {
            return true
        }
        i += 1
    }
    return false
}

// Inject Win64 CRT command-line parser so `main(argc, argv)` works natively on Windows (all memory modes)
fn win_crt_inject_args_helper() {
    var src: Buf
    buf_init(&src, 4096)
    rt_emit_line(&src, "@abi(\"win64\")")
    rt_emit_line(&src, "@link_name(\"GetCommandLineA\")")
    rt_emit_line(&src, "extern \"kernel32.dll\" fn __ficsh_crt_win_cmdline() -> *u8")
    rt_emit_line(&src, "@abi(\"win64\")")
    rt_emit_line(&src, "@link_name(\"VirtualAlloc\")")
    rt_emit_line(&src, "extern \"kernel32.dll\" fn __ficsh_crt_win_valloc(addr: *void, sz: u64, atype: u32, prot: u32) -> *u8")
    rt_emit_line(&src, "fn __ficsh_crt_win_init_args(out_argv: ***u8) -> i64 {")
    rt_emit_line(&src, "    let cmd = __ficsh_crt_win_cmdline()")
    rt_emit_line(&src, "    if cmd == null { out_argv[0] = null as **u8; return 0 }")
    rt_emit_line(&src, "    var clen: i64 = 0")
    rt_emit_line(&src, "    while cmd[clen] != (0 as u8) { clen += 1 }")
    rt_emit_line(&src, "    let max_args: i64 = (clen / 2) + 4")
    rt_emit_line(&src, "    let ptrs_bytes: i64 = (max_args + 1) * 8")
    rt_emit_line(&src, "    let total_bytes: i64 = ptrs_bytes + clen + max_args + 8")
    rt_emit_line(&src, "    let mem = __ficsh_crt_win_valloc(null, total_bytes as u64, 0x3000 as u32, 0x04 as u32)")
    rt_emit_line(&src, "    if mem == null { out_argv[0] = null as **u8; return 0 }")
    rt_emit_line(&src, "    let arr = mem as **u8")
    rt_emit_line(&src, "    var dst = mem + ptrs_bytes")
    rt_emit_line(&src, "    var argc: i64 = 0")
    rt_emit_line(&src, "    var pos: i64 = 0")
    rt_emit_line(&src, "    while pos < clen && argc < max_args {")
    rt_emit_line(&src, "        while pos < clen && (cmd[pos] == (32 as u8) || cmd[pos] == (9 as u8)) { pos += 1 }")
    rt_emit_line(&src, "        if pos >= clen { break }")
    rt_emit_line(&src, "        arr[argc] = dst")
    rt_emit_line(&src, "        var in_q: i64 = 0")
    rt_emit_line(&src, "        while pos < clen {")
    rt_emit_line(&src, "            let ch = cmd[pos]")
    rt_emit_line(&src, "            if in_q == 0 && (ch == (32 as u8) || ch == (9 as u8)) { break }")
    rt_emit_line(&src, "            if ch == (34 as u8) { in_q = 1 - in_q; pos += 1; continue }")
    rt_emit_line(&src, "            if ch == (92 as u8) && pos + 1 < clen && cmd[pos + 1] == (34 as u8) {")
    rt_emit_line(&src, "                dst[0] = 34 as u8; dst += 1; pos += 2; continue")
    rt_emit_line(&src, "            }")
    rt_emit_line(&src, "            dst[0] = ch; dst += 1; pos += 1")
    rt_emit_line(&src, "        }")
    rt_emit_line(&src, "        dst[0] = 0 as u8; dst += 1")
    rt_emit_line(&src, "        argc += 1")
    rt_emit_line(&src, "    }")
    rt_emit_line(&src, "    arr[argc] = null as *u8")
    rt_emit_line(&src, "    out_argv[0] = arr")
    rt_emit_line(&src, "    return argc")
    rt_emit_line(&src, "}")
    lex_source(src.data, src.len, "<ficsh_rt>")
}

// Inject self-contained cross-platform (Linux + Windows) FicshScript runtime when g_mem_mode >= 1
fn mem_rt_inject_source() {
    if g_target_os == OS_WINDOWS && g_emit_shared == 0 && win_tokens_main_has_params() {
        win_crt_inject_args_helper()
    }
    if g_mem_mode == 0 {
        return
    }
    var src: Buf
    buf_init(&src, 65536)

    // Platform stderr write, abort & raw OS page allocator helpers (Linux/Android syscalls / Windows kernel32 / macOS libSystem)
    rt_emit_line(&src, "@cfg(os == \"windows\")")
    rt_emit_line(&src, "@link_name(\"GetStdHandle\")")
    rt_emit_line(&src, "extern \"kernel32.dll\" fn __ficsh_rt_win_stdh(n: i32) -> *void")
    rt_emit_line(&src, "@cfg(os == \"windows\")")
    rt_emit_line(&src, "@link_name(\"WriteFile\")")
    rt_emit_line(&src, "extern \"kernel32.dll\" fn __ficsh_rt_win_write(h: *void, p: *u8, n: u32, w: *u32, ov: *void) -> i32")
    rt_emit_line(&src, "@cfg(os == \"windows\")")
    rt_emit_line(&src, "@link_name(\"ExitProcess\")")
    rt_emit_line(&src, "extern \"kernel32.dll\" fn __ficsh_rt_win_exit(code: u32)")
    rt_emit_line(&src, "@cfg(os == \"windows\")")
    rt_emit_line(&src, "@link_name(\"VirtualAlloc\")")
    rt_emit_line(&src, "extern \"kernel32.dll\" fn __ficsh_rt_win_valloc(addr: *void, sz: u64, atype: u32, prot: u32) -> *u8")
    rt_emit_line(&src, "@cfg(os == \"windows\")")
    rt_emit_line(&src, "@link_name(\"VirtualFree\")")
    rt_emit_line(&src, "extern \"kernel32.dll\" fn __ficsh_rt_win_vfree(addr: *void, sz: u64, ftype: u32) -> i32")

    rt_emit_line(&src, "@cfg(os == \"macos\")")
    rt_emit_line(&src, "@link_name(\"write\")")
    rt_emit_line(&src, "extern \"libSystem.B.dylib\" fn __ficsh_rt_mac_write(fd: i32, p: *u8, n: u64) -> i64")
    rt_emit_line(&src, "@cfg(os == \"macos\")")
    rt_emit_line(&src, "@link_name(\"_exit\")")
    rt_emit_line(&src, "extern \"libSystem.B.dylib\" fn __ficsh_rt_mac_exit(code: i32)")
    rt_emit_line(&src, "@cfg(os == \"macos\")")
    rt_emit_line(&src, "@link_name(\"mmap\")")
    rt_emit_line(&src, "extern \"libSystem.B.dylib\" fn __ficsh_rt_mac_mmap(addr: *void, len: u64, prot: i32, flags: i32, fd: i32, off: i64) -> *u8")
    rt_emit_line(&src, "@cfg(os == \"macos\")")
    rt_emit_line(&src, "@link_name(\"munmap\")")
    rt_emit_line(&src, "extern \"libSystem.B.dylib\" fn __ficsh_rt_mac_munmap(addr: *void, len: u64) -> i32")

    rt_emit_line(&src, "fn __ficsh_rt_ewrite(p: *u8, n: i64) {")
    rt_emit_line(&src, "    comptime if os == \"windows\" {")
    rt_emit_line(&src, "        let h = __ficsh_rt_win_stdh(-12 as i32)")
    rt_emit_line(&src, "        var wr: u32 = 0 as u32")
    rt_emit_line(&src, "        __ficsh_rt_win_write(h, p, n as u32, &wr, null)")
    rt_emit_line(&src, "    } else if os == \"macos\" {")
    rt_emit_line(&src, "        __ficsh_rt_mac_write(2 as i32, p, n as u64)")
    rt_emit_line(&src, "    } else if arch == \"aarch64\" {")
    rt_emit_line(&src, "        syscall(64, 2, p, n)")
    rt_emit_line(&src, "    } else {")
    rt_emit_line(&src, "        syscall(1, 2, p, n)")
    rt_emit_line(&src, "    }")
    rt_emit_line(&src, "}")

    rt_emit_line(&src, "fn __ficsh_rt_abort() {")
    rt_emit_line(&src, "    comptime if os == \"windows\" {")
    rt_emit_line(&src, "        __ficsh_rt_win_exit(134 as u32)")
    rt_emit_line(&src, "    } else if os == \"macos\" {")
    rt_emit_line(&src, "        __ficsh_rt_mac_exit(134 as i32)")
    rt_emit_line(&src, "    } else if arch == \"aarch64\" {")
    rt_emit_line(&src, "        syscall(94, 134)")
    rt_emit_line(&src, "    } else {")
    rt_emit_line(&src, "        syscall(231, 134)")
    rt_emit_line(&src, "    }")
    rt_emit_line(&src, "}")

    rt_emit_line(&src, "@inline(never)")
    rt_emit_line(&src, "fn __ficsh_rt_mmap(len: i64) -> *u8 {")
    rt_emit_line(&src, "    comptime if os == \"windows\" {")
    rt_emit_line(&src, "        return __ficsh_rt_win_valloc(null, len as u64, 0x3000 as u32, 0x04 as u32)")
    rt_emit_line(&src, "    } else if os == \"macos\" {")
    rt_emit_line(&src, "        let p = __ficsh_rt_mac_mmap(null, len as u64, 3 as i32, 0x1002 as i32, -1 as i32, 0)")
    rt_emit_line(&src, "        if (p as i64) == -1 { return null as *u8 }")
    rt_emit_line(&src, "        return p")
    rt_emit_line(&src, "    } else if arch == \"aarch64\" {")
    rt_emit_line(&src, "        let p = syscall(222, 0, len, 3, 0x22, -1, 0)")
    rt_emit_line(&src, "        if p < 0 { return null as *u8 }")
    rt_emit_line(&src, "        return p as *u8")
    rt_emit_line(&src, "    } else {")
    rt_emit_line(&src, "        let p = syscall(9, 0, len, 3, 0x22, -1, 0)")
    rt_emit_line(&src, "        if p < 0 { return null as *u8 }")
    rt_emit_line(&src, "        return p as *u8")
    rt_emit_line(&src, "    }")
    rt_emit_line(&src, "}")

    rt_emit_line(&src, "@inline(never)")
    rt_emit_line(&src, "fn __ficsh_rt_munmap(ptr: *u8, len: i64) {")
    rt_emit_line(&src, "    if ptr == null { return }")
    rt_emit_line(&src, "    comptime if os == \"windows\" {")
    rt_emit_line(&src, "        __ficsh_rt_win_vfree(ptr as *void, 0 as u64, 0x8000 as u32)")
    rt_emit_line(&src, "    } else if os == \"macos\" {")
    rt_emit_line(&src, "        __ficsh_rt_mac_munmap(ptr as *void, len as u64)")
    rt_emit_line(&src, "    } else if arch == \"aarch64\" {")
    rt_emit_line(&src, "        syscall(215, ptr, len)")
    rt_emit_line(&src, "    } else {")
    rt_emit_line(&src, "        syscall(11, ptr, len)")
    rt_emit_line(&src, "    }")
    rt_emit_line(&src, "}")

    rt_emit_line(&src, "fn __ficsh_rt_ecstr(s: *u8) {")
    rt_emit_line(&src, "    var n: i64 = 0")
    rt_emit_line(&src, "    while s[n] != 0 { n += 1 }")
    rt_emit_line(&src, "    __ficsh_rt_ewrite(s, n)")
    rt_emit_line(&src, "}")

    rt_emit_line(&src, "fn __ficsh_rt_ei64(v: i64) {")
    rt_emit_line(&src, "    var tmp: [24]u8")
    rt_emit_line(&src, "    var n = v")
    rt_emit_line(&src, "    if n == 0 { __ficsh_rt_ewrite(\"0\", 1); return }")
    rt_emit_line(&src, "    if n < 0 { __ficsh_rt_ewrite(\"-\", 1); n = -n }")
    rt_emit_line(&src, "    var idx: i64 = 23")
    rt_emit_line(&src, "    while n > 0 { tmp[idx] = ((n % 10) + 48) as u8; n = n / 10; idx -= 1 }")
    rt_emit_line(&src, "    __ficsh_rt_ewrite(&tmp[idx + 1], 23 - idx)")
    rt_emit_line(&src, "}")

    // Trap dispatcher: kind 1=OOB, 2=NULL, 3=DOUBLE_FREE, 4=INVALID_FREE, 5=UAF, 6=OVERFLOW, 7=PROV,
    // 8=ALLOC_OVERFLOW, 9=INTERIOR_FREE, 10=DOMAIN_MISMATCH, 11=UNINIT, 12=FORGED_PTR, 13=FFI_OOB,
    // 14=DATA_RACE, 15=INVALID_INDIRECT_CALL, 16=RESOURCE_MISUSE, 17=STACK_OVERFLOW (registered local array)
    rt_emit_line(&src, "@inline(never)")
    rt_emit_line(&src, "fn __ficsh_rt_trap(kind: i64, line: i64) {")
    rt_emit_line(&src, "    __ficsh_rt_ecstr(\"ficsh runtime trap [line \")")
    rt_emit_line(&src, "    __ficsh_rt_ei64(line)")
    rt_emit_line(&src, "    __ficsh_rt_ecstr(\"]: \")")
    rt_emit_line(&src, "    if kind == 1 { __ficsh_rt_ecstr(\"slice index out of bounds\\n\") }")
    rt_emit_line(&src, "    else if kind == 2 { __ficsh_rt_ecstr(\"null pointer dereference\\n\") }")
    rt_emit_line(&src, "    else if kind == 3 { __ficsh_rt_ecstr(\"double-free detected\\n\") }")
    rt_emit_line(&src, "    else if kind == 4 { __ficsh_rt_ecstr(\"invalid free of unallocated pointer\\n\") }")
    rt_emit_line(&src, "    else if kind == 5 { __ficsh_rt_ecstr(\"strict use-after-free detected\\n\") }")
    rt_emit_line(&src, "    else if kind == 6 { __ficsh_rt_ecstr(\"strict heap buffer overflow detected\\n\") }")
    rt_emit_line(&src, "    else if kind == 7 { __ficsh_rt_ecstr(\"provenance out-of-bounds pointer escape detected\\n\") }")
    rt_emit_line(&src, "    else if kind == 8 { __ficsh_rt_ecstr(\"allocation size integer overflow detected\\n\") }")
    rt_emit_line(&src, "    else if kind == 9 { __ficsh_rt_ecstr(\"interior pointer free detected\\n\") }")
    rt_emit_line(&src, "    else if kind == 10 { __ficsh_rt_ecstr(\"allocator domain mismatch detected\\n\") }")
    rt_emit_line(&src, "    else if kind == 11 { __ficsh_rt_ecstr(\"uninitialized memory read detected\\n\") }")
    rt_emit_line(&src, "    else if kind == 12 { __ficsh_rt_ecstr(\"provenance forgery into unexposed allocation detected\\n\") }")
    rt_emit_line(&src, "    else if kind == 13 { __ficsh_rt_ecstr(\"external library buffer overflow detected\\n\") }")
    rt_emit_line(&src, "    else if kind == 14 { __ficsh_rt_ecstr(\"concurrent data race or use-after-free detected\\n\") }")
    rt_emit_line(&src, "    else if kind == 15 { __ficsh_rt_ecstr(\"invalid indirect function call target (CFI) detected\\n\") }")
    rt_emit_line(&src, "    else if kind == 17 { __ficsh_rt_ecstr(\"strict stack buffer overflow detected\\n\") }")
    rt_emit_line(&src, "    else { __ficsh_rt_ecstr(\"resource or lock protocol misuse detected\\n\") }")
    rt_emit_line(&src, "    __ficsh_rt_abort()")
    rt_emit_line(&src, "}")

    rt_emit_line(&src, "@inline(never)")
    rt_emit_line(&src, "fn __ficsh_rt_trap_interior(line: i64, off: i64, sz: i64, aline: i64) {")
    rt_emit_line(&src, "    __ficsh_rt_ecstr(\"ficsh runtime trap [line \")")
    rt_emit_line(&src, "    __ficsh_rt_ei64(line)")
    rt_emit_line(&src, "    __ficsh_rt_ecstr(\"]: interior pointer free detected (+\")")
    rt_emit_line(&src, "    __ficsh_rt_ei64(off)")
    rt_emit_line(&src, "    __ficsh_rt_ecstr(\" bytes into \")")
    rt_emit_line(&src, "    __ficsh_rt_ei64(sz)")
    rt_emit_line(&src, "    __ficsh_rt_ecstr(\"-byte allocation from line \")")
    rt_emit_line(&src, "    __ficsh_rt_ei64(aline)")
    rt_emit_line(&src, "    __ficsh_rt_ecstr(\")\\n\")")
    rt_emit_line(&src, "    __ficsh_rt_abort()")
    rt_emit_line(&src, "}")

    // Cache-friendly AoS allocation registry (32B in fast; 64B with init shadow bitmap & region tag in strict+)
    rt_emit_line(&src, "struct __FicshRtEnt {")
    rt_emit_line(&src, "    ptr: u64,")
    rt_emit_line(&src, "    sz: i64,")
    rt_emit_line(&src, "    line: i32,")
    rt_emit_line(&src, "    fline: i32,")
    rt_emit_line(&src, "    st: i32,")
    if g_mem_mode >= 2 {
        rt_emit_line(&src, "    init_all: i32,")
        rt_emit_line(&src, "    init_bm: u64,")
        rt_emit_line(&src, "    init_ext: *u8,")
        rt_emit_line(&src, "    init_any: i32,")
        rt_emit_line(&src, "    dom: u32,")
        rt_emit_line(&src, "    reg: u64,")
    } else {
        rt_emit_line(&src, "    dom: u32,")
    }
    rt_emit_line(&src, "}")
    rt_emit_line(&src, "var __ficsh_rt_min_addr: u64 = 0")
    rt_emit_line(&src, "var __ficsh_rt_max_addr: u64 = 0")
    rt_emit_line(&src, "var __ficsh_rt_live_cnt: i64 = 0")
    rt_emit_line(&src, "var __ficsh_rt_lock: u32 = 0")
    rt_emit_line(&src, "var __ficsh_rt_mt_pad0: [8]u64")
    if g_emit_shared != 0 && g_single_threaded == 0 {
        rt_emit_line(&src, "var __ficsh_rt_mt_on: i32 = 1")
    } else {
        rt_emit_line(&src, "var __ficsh_rt_mt_on: i32 = 0")
    }
    rt_emit_line(&src, "var __ficsh_rt_mt_pad1: [8]u64")
    if g_mem_mode >= 2 {
        rt_emit_line(&src, "var __ficsh_rt_mru_base: [32]u64")
        rt_emit_line(&src, "@inline(always)")
        rt_emit_line(&src, "fn __ficsh_rt_mru_slot(p: u64) -> i64 { return (((((p >> (12 as u64)) * (69905 as u64)) >> (16 as u64)) as i64) & 15) * 2 }")
        rt_emit_line(&src, "@inline(always)")
        rt_emit_line(&src, "fn __ficsh_rt_mru_put(p: u64, base: u64, sz: u64) { let s = __ficsh_rt_mru_slot(p); __ficsh_rt_mru_base[s] = base; __ficsh_rt_mru_base[s + 1] = sz }")
        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_mru_clear_st() { var k: i64 = 0; while k < 32 { __ficsh_rt_mru_base[k + 1] = 0 as u64; k += 2 } }")
        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_enable_mt() { var k: i64 = 0; while k < 32 { atomic_store_ord(&__ficsh_rt_mru_base[k + 1], 0 as u64, 4); k += 2 }; atomic_store_ord(&__ficsh_rt_mt_on, 1 as i32, 4) }")
    } else {
        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_enable_mt() { atomic_store_ord(&__ficsh_rt_mt_on, 1 as i32, 4) }")
    }

    // Synchronization helpers: compiled out completely when --single-threaded
    if g_single_threaded == 0 {
        rt_emit_line(&src, "@inline(always)")
        rt_emit_line(&src, "fn __ficsh_rt_lock_acq() -> bool {")
        rt_emit_line(&src, "    if atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 { return false }")
        rt_emit_line(&src, "    while atomic_cas_val_ord(&__ficsh_rt_lock, 0 as u32, 1 as u32, 1, 0) != 0 {")
        rt_emit_line(&src, "        while atomic_load_ord(&__ficsh_rt_lock, 0) != 0 { asm { \"pause\" } }")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    return true")
        rt_emit_line(&src, "}")
        rt_emit_line(&src, "@inline(always)")
        rt_emit_line(&src, "fn __ficsh_rt_lock_rel(held: bool) {")
        rt_emit_line(&src, "    if held { atomic_store_ord(&__ficsh_rt_lock, 0 as u32, 2) }")
        rt_emit_line(&src, "}")
    } else {
        rt_emit_line(&src, "@inline(always)")
        rt_emit_line(&src, "fn __ficsh_rt_lock_acq() -> bool { return false }")
        rt_emit_line(&src, "@inline(always)")
        rt_emit_line(&src, "fn __ficsh_rt_lock_rel(held: bool) { }")
    }

    rt_emit_line(&src, "@inline(never)")
    rt_emit_line(&src, "fn __ficsh_rt_trap_dfree(line: i64, fline: i64) {")
    rt_emit_line(&src, "    __ficsh_rt_ecstr(\"ficsh runtime trap [line \")")
    rt_emit_line(&src, "    __ficsh_rt_ei64(line)")
    rt_emit_line(&src, "    __ficsh_rt_ecstr(\"]: double-free detected (previously freed at line \")")
    rt_emit_line(&src, "    __ficsh_rt_ei64(fline)")
    rt_emit_line(&src, "    __ficsh_rt_ecstr(\")\\n\")")
    rt_emit_line(&src, "    __ficsh_rt_abort()")
    rt_emit_line(&src, "}")

    // Runtime resource & lock protocol verifier (shared by fast and strict+; elided when PRF_RES_BALANCED)
    rt_emit_line(&src, "struct __FicshRtRes {")
    rt_emit_line(&src, "    handle: i64,")
    rt_emit_line(&src, "    kind: u32,")
    rt_emit_line(&src, "    st: i32,")
    rt_emit_line(&src, "    line: i32,")
    rt_emit_line(&src, "    fline: i32,")
    rt_emit_line(&src, "}")
    rt_emit_line(&src, "struct __FicshRtLck {")
    rt_emit_line(&src, "    addr: u64,")
    rt_emit_line(&src, "    owner: u64,")
    rt_emit_line(&src, "    mode: i32,")
    rt_emit_line(&src, "    line: i32,")
    rt_emit_line(&src, "}")
    rt_emit_line(&src, "var __ficsh_rt_res: [256]__FicshRtRes")
    rt_emit_line(&src, "var __ficsh_rt_res_cnt: i64 = 0")
    rt_emit_line(&src, "var __ficsh_rt_res_live: i64 = 0")
    rt_emit_line(&src, "var __ficsh_rt_lck: [128]__FicshRtLck")
    rt_emit_line(&src, "var __ficsh_rt_lck_live: i64 = 0")
    rt_emit_line(&src, "var __ficsh_rt_res_lock: u32 = 0")

    if g_single_threaded == 0 {
        rt_emit_line(&src, "@inline(always)")
        rt_emit_line(&src, "fn __ficsh_rt_rl_acq() -> bool {")
        rt_emit_line(&src, "    if atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 { return false }")
        rt_emit_line(&src, "    while atomic_cas_val_ord(&__ficsh_rt_res_lock, 0 as u32, 1 as u32, 1, 0) != 0 {")
        rt_emit_line(&src, "        while atomic_load_ord(&__ficsh_rt_res_lock, 0) != 0 { asm { \"pause\" } }")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    return true")
        rt_emit_line(&src, "}")
        rt_emit_line(&src, "@inline(always)")
        rt_emit_line(&src, "fn __ficsh_rt_rl_rel(held: bool) {")
        rt_emit_line(&src, "    if held { atomic_store_ord(&__ficsh_rt_res_lock, 0 as u32, 2) }")
        rt_emit_line(&src, "}")
    } else {
        rt_emit_line(&src, "@inline(always)")
        rt_emit_line(&src, "fn __ficsh_rt_rl_acq() -> bool { return false }")
        rt_emit_line(&src, "@inline(always)")
        rt_emit_line(&src, "fn __ficsh_rt_rl_rel(held: bool) { }")
    }

    rt_emit_line(&src, "fn __ficsh_rt_tid() -> u64 {")
    rt_emit_line(&src, "    comptime if os == \"windows\" || os == \"macos\" {")
    rt_emit_line(&src, "        var sp_p: i64 = 0")
    rt_emit_line(&src, "        let t = ((&sp_p) as u64) >> (19 as u64)")
    rt_emit_line(&src, "        if t == (0 as u64) { return 1 as u64 }")
    rt_emit_line(&src, "        return t")
    rt_emit_line(&src, "    } else if arch == \"aarch64\" {")
    rt_emit_line(&src, "        return syscall(178) as u64")
    rt_emit_line(&src, "    } else {")
    rt_emit_line(&src, "        return syscall(186) as u64")
    rt_emit_line(&src, "    }")
    rt_emit_line(&src, "}")

    rt_emit_line(&src, "@inline(never)")
    rt_emit_line(&src, "fn __ficsh_rt_res_acq(raw_h: i64, kind: i64, fail_mode: i64, line: i64) {")
    rt_emit_line(&src, "    var handle = raw_h")
    rt_emit_line(&src, "    if fail_mode == 3 {")
    rt_emit_line(&src, "        if handle == 0 { return }")
    rt_emit_line(&src, "        handle = ((handle as *u64)[0]) as i64")
    rt_emit_line(&src, "        if handle == 0 { return }")
    rt_emit_line(&src, "    } else if fail_mode == 1 {")
    rt_emit_line(&src, "        if handle < 0 { return }")
    rt_emit_line(&src, "    } else {")
    rt_emit_line(&src, "        if handle == 0 { return }")
    rt_emit_line(&src, "    }")
    rt_emit_line(&src, "    let k32 = kind as u32")
    rt_emit_line(&src, "    let held = __ficsh_rt_rl_acq()")
    rt_emit_line(&src, "    var free_i: i64 = -1")
    rt_emit_line(&src, "    var i: i64 = 0")
    rt_emit_line(&src, "    while i < __ficsh_rt_res_cnt {")
    rt_emit_line(&src, "        let r = &__ficsh_rt_res[i]")
    rt_emit_line(&src, "        if r.handle == handle && r.kind == k32 {")
    rt_emit_line(&src, "            if r.st != (1 as i32) { r.st = 1 as i32; __ficsh_rt_res_live += 1 }")
    rt_emit_line(&src, "            r.line = line as i32; r.fline = 0 as i32")
    rt_emit_line(&src, "            __ficsh_rt_rl_rel(held)")
    rt_emit_line(&src, "            return")
    rt_emit_line(&src, "        }")
    rt_emit_line(&src, "        if free_i < 0 && r.st == (2 as i32) { free_i = i }")
    rt_emit_line(&src, "        i += 1")
    rt_emit_line(&src, "    }")
    rt_emit_line(&src, "    var dst_i = __ficsh_rt_res_cnt")
    rt_emit_line(&src, "    if dst_i < 256 { __ficsh_rt_res_cnt += 1 } else if free_i >= 0 { dst_i = free_i } else { __ficsh_rt_rl_rel(held); return }")
    rt_emit_line(&src, "    let nr = &__ficsh_rt_res[dst_i]")
    rt_emit_line(&src, "    nr.handle = handle; nr.kind = k32; nr.st = 1 as i32; nr.line = line as i32; nr.fline = 0 as i32")
    rt_emit_line(&src, "    __ficsh_rt_res_live += 1")
    rt_emit_line(&src, "    __ficsh_rt_rl_rel(held)")
    rt_emit_line(&src, "}")

    rt_emit_line(&src, "@inline(never)")
    rt_emit_line(&src, "fn __ficsh_rt_res_rel(raw_h: i64, kind: i64, line: i64) {")
    rt_emit_line(&src, "    var handle = raw_h")
    rt_emit_line(&src, "    var is_thr_ptr: bool = false")
    rt_emit_line(&src, "    if (kind >> 32) != 0 {")
    rt_emit_line(&src, "        is_thr_ptr = true")
    rt_emit_line(&src, "        if handle == 0 { return }")
    rt_emit_line(&src, "        handle = ((handle as *u64)[0]) as i64")
    rt_emit_line(&src, "        if handle == 0 {")
    rt_emit_line(&src, "            if ((raw_h as *u8)[9]) == (0x5A as u8) { __ficsh_rt_trap(16, line) }")
    rt_emit_line(&src, "            return")
    rt_emit_line(&src, "        }")
    rt_emit_line(&src, "        (raw_h as *u8)[9] = 0x5A as u8")
    rt_emit_line(&src, "    }")
    rt_emit_line(&src, "    let k32 = (kind & 4294967295) as u32")
    rt_emit_line(&src, "    let held = __ficsh_rt_rl_acq()")
    rt_emit_line(&src, "    var trap_k: i64 = 0")
    rt_emit_line(&src, "    var i: i64 = 0")
    rt_emit_line(&src, "    while i < __ficsh_rt_res_cnt {")
    rt_emit_line(&src, "        let r = &__ficsh_rt_res[i]")
    rt_emit_line(&src, "        if r.handle == handle {")
    rt_emit_line(&src, "            if r.st == (1 as i32) {")
    rt_emit_line(&src, "                if k32 != (0 as u32) && r.kind != (0 as u32) && r.kind != k32 { trap_k = 16; break }")
    rt_emit_line(&src, "                r.st = 2 as i32; r.fline = line as i32; __ficsh_rt_res_live -= 1")
    rt_emit_line(&src, "                break")
    rt_emit_line(&src, "            }")
    rt_emit_line(&src, "            if r.st == (2 as i32) && (k32 == (0 as u32) || r.kind == k32) { trap_k = 16; break }")
    rt_emit_line(&src, "        }")
    rt_emit_line(&src, "        i += 1")
    rt_emit_line(&src, "    }")
    rt_emit_line(&src, "    __ficsh_rt_rl_rel(held)")
    rt_emit_line(&src, "    if trap_k != 0 { __ficsh_rt_trap(trap_k, line) }")
    rt_emit_line(&src, "}")

    rt_emit_line(&src, "@inline(never)")
    rt_emit_line(&src, "fn __ficsh_rt_res_use(handle: i64, kind: i64, line: i64) {")
    rt_emit_line(&src, "    let k32 = kind as u32")
    rt_emit_line(&src, "    let held = __ficsh_rt_rl_acq()")
    rt_emit_line(&src, "    var trap_k: i64 = 0")
    rt_emit_line(&src, "    var i: i64 = 0")
    rt_emit_line(&src, "    while i < __ficsh_rt_res_cnt {")
    rt_emit_line(&src, "        let r = &__ficsh_rt_res[i]")
    rt_emit_line(&src, "        if r.handle == handle {")
    rt_emit_line(&src, "            if r.st == (1 as i32) {")
    rt_emit_line(&src, "                if k32 != (0 as u32) && r.kind != (0 as u32) && r.kind != k32 { trap_k = 16 }")
    rt_emit_line(&src, "                break")
    rt_emit_line(&src, "            }")
    rt_emit_line(&src, "            if r.st == (2 as i32) && (k32 == (0 as u32) || r.kind == k32) { trap_k = 16; break }")
    rt_emit_line(&src, "        }")
    rt_emit_line(&src, "        i += 1")
    rt_emit_line(&src, "    }")
    rt_emit_line(&src, "    __ficsh_rt_rl_rel(held)")
    rt_emit_line(&src, "    if trap_k != 0 { __ficsh_rt_trap(trap_k, line) }")
    rt_emit_line(&src, "}")

    rt_emit_line(&src, "@inline(never)")
    rt_emit_line(&src, "fn __ficsh_rt_lck_op(lck: *u8, op_mode: i64, ok: i64, line: i64) {")
    rt_emit_line(&src, "    let a = lck as u64")
    rt_emit_line(&src, "    if a == (0 as u64) { return }")
    rt_emit_line(&src, "    let op = op_mode & 3")
    rt_emit_line(&src, "    let mode = (op_mode >> 2) & 3")
    rt_emit_line(&src, "    if op == 1 && ok == 0 { return }")
    rt_emit_line(&src, "    let tid = __ficsh_rt_tid()")
    rt_emit_line(&src, "    let held = __ficsh_rt_rl_acq()")
    rt_emit_line(&src, "    var trap_k: i64 = 0")
    rt_emit_line(&src, "    if op == 0 {")
    rt_emit_line(&src, "        var i: i64 = 0")
    rt_emit_line(&src, "        while i < 128 {")
    rt_emit_line(&src, "            if __ficsh_rt_lck[i].addr == a && __ficsh_rt_lck[i].owner == tid { trap_k = 16; break }")
    rt_emit_line(&src, "            i += 1")
    rt_emit_line(&src, "        }")
    rt_emit_line(&src, "    } else if op == 1 {")
    rt_emit_line(&src, "        var i: i64 = 0")
    rt_emit_line(&src, "        while i < 128 {")
    rt_emit_line(&src, "            if __ficsh_rt_lck[i].addr == (0 as u64) {")
    rt_emit_line(&src, "                __ficsh_rt_lck[i].addr = a; __ficsh_rt_lck[i].owner = tid")
    rt_emit_line(&src, "                __ficsh_rt_lck[i].mode = mode as i32; __ficsh_rt_lck[i].line = line as i32")
    rt_emit_line(&src, "                __ficsh_rt_lck_live += 1")
    rt_emit_line(&src, "                break")
    rt_emit_line(&src, "            }")
    rt_emit_line(&src, "            i += 1")
    rt_emit_line(&src, "        }")
    rt_emit_line(&src, "    } else if op == 2 {")
    rt_emit_line(&src, "        var found: bool = false")
    rt_emit_line(&src, "        var i: i64 = 0")
    rt_emit_line(&src, "        while i < 128 {")
    rt_emit_line(&src, "            if __ficsh_rt_lck[i].addr == a && __ficsh_rt_lck[i].owner == tid {")
    rt_emit_line(&src, "                found = true")
    rt_emit_line(&src, "                if mode != 0 && (__ficsh_rt_lck[i].mode as i64) != mode { trap_k = 16 }")
    rt_emit_line(&src, "                __ficsh_rt_lck[i].addr = 0 as u64; __ficsh_rt_lck[i].owner = 0 as u64")
    rt_emit_line(&src, "                __ficsh_rt_lck_live -= 1")
    rt_emit_line(&src, "                break")
    rt_emit_line(&src, "            }")
    rt_emit_line(&src, "            i += 1")
    rt_emit_line(&src, "        }")
    rt_emit_line(&src, "        if !found { trap_k = 16 }")
    rt_emit_line(&src, "    }")
    rt_emit_line(&src, "    __ficsh_rt_rl_rel(held)")
    rt_emit_line(&src, "    if trap_k != 0 { __ficsh_rt_trap(trap_k, line) }")
    rt_emit_line(&src, "}")

    rt_emit_line(&src, "@inline(never)")
    rt_emit_line(&src, "fn __ficsh_rt_res_check_exit(code: i64) -> i64 {")
    rt_emit_line(&src, "    var rc = code")
    rt_emit_line(&src, "    if __ficsh_rt_res_live > 0 {")
    rt_emit_line(&src, "        __ficsh_rt_ecstr(\"ficsh runtime resource leak report: \")")
    rt_emit_line(&src, "        __ficsh_rt_ei64(__ficsh_rt_res_live)")
    rt_emit_line(&src, "        __ficsh_rt_ecstr(\" unclosed handle(s):\\n\")")
    rt_emit_line(&src, "        var shown: i64 = 0")
    rt_emit_line(&src, "        var i: i64 = 0")
    rt_emit_line(&src, "        while i < __ficsh_rt_res_cnt && shown < 16 {")
    rt_emit_line(&src, "            let r = &__ficsh_rt_res[i]")
    rt_emit_line(&src, "            if r.st == (1 as i32) {")
    rt_emit_line(&src, "                __ficsh_rt_ecstr(\"  - leaked resource acquired at line \")")
    rt_emit_line(&src, "                __ficsh_rt_ei64(r.line as i64)")
    rt_emit_line(&src, "                __ficsh_rt_ecstr(\"\\n\")")
    rt_emit_line(&src, "                shown += 1")
    rt_emit_line(&src, "            }")
    rt_emit_line(&src, "            i += 1")
    rt_emit_line(&src, "        }")
    rt_emit_line(&src, "        if rc == 0 { rc = 134 }")
    rt_emit_line(&src, "    }")
    rt_emit_line(&src, "    if __ficsh_rt_lck_live > 0 {")
    rt_emit_line(&src, "        __ficsh_rt_ecstr(\"ficsh runtime lock leak report: \")")
    rt_emit_line(&src, "        __ficsh_rt_ei64(__ficsh_rt_lck_live)")
    rt_emit_line(&src, "        __ficsh_rt_ecstr(\" unreleased lock(s)\\n\")")
    rt_emit_line(&src, "        if rc == 0 { rc = 134 }")
    rt_emit_line(&src, "    }")
    rt_emit_line(&src, "    return rc")
    rt_emit_line(&src, "}")


    if g_mem_mode == 1 {
        mem_rt_emit_fast(&src)
    } else {
        mem_rt_emit_strict_core(&src)
        mem_rt_emit_strict_checks(&src)
        mem_rt_emit_tsan(&src)
    }

    lex_source(src.data, src.len, "<ficsh_rt>")
}

fn mem_rt_emit_fast(src: *Buf) {
    // --memory=fast: 64-shard cache-line-aligned, dynamically growable 32-byte AoS hash table
    // Each shard starts with 128 slots in .bss (64 * 128 = 8192 = 256KB total, zero startup mmap)
    // and grows/compacts independently via raw mmap. Direct 512KB slab striping ((p >> 19) & 63)
    // maps 64 consecutive allocator slabs to 64 strictly distinct shards (0% collisions).
    rt_emit_line(src, "@align(128)")
    rt_emit_line(src, "struct __FicshRtShard {")
    rt_emit_line(src, "    lock: u32,")
    rt_emit_line(src, "    _pad0: u32,")
    rt_emit_line(src, "    ht: *__FicshRtEnt,")
    rt_emit_line(src, "    cap: i64,")
    rt_emit_line(src, "    mask: i64,")
    rt_emit_line(src, "    used: i64,")
    rt_emit_line(src, "    live_cnt: i64,")
    rt_emit_line(src, "    is_mmap: i64,")
    rt_emit_line(src, "    grow_thresh: i64,")
    rt_emit_line(src, "    _pad1: [8]i64,")
    rt_emit_line(src, "}")
    rt_emit_line(src, "var __ficsh_rt_sh: [64]__FicshRtShard")
    rt_emit_line(src, "var __ficsh_rt_ht0: [8192]__FicshRtEnt")

    if g_single_threaded == 0 {
        rt_emit_line(src, "@inline(always)")
        rt_emit_line(src, "fn __ficsh_rt_sh_acq(sh: *__FicshRtShard) -> bool {")
        rt_emit_line(src, "    if atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 { return false }")
        rt_emit_line(src, "    while atomic_cas_val_ord(&sh.lock, 0 as u32, 1 as u32, 1, 0) != 0 {")
        rt_emit_line(src, "        while atomic_load_ord(&sh.lock, 0) != 0 { asm { \"pause\" } }")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    return true")
        rt_emit_line(src, "}")
        rt_emit_line(src, "@inline(always)")
        rt_emit_line(src, "fn __ficsh_rt_sh_rel(sh: *__FicshRtShard, held: bool) {")
        rt_emit_line(src, "    if held { atomic_store_ord(&sh.lock, 0 as u32, 2) }")
        rt_emit_line(src, "}")
    } else {
        rt_emit_line(src, "@inline(always)")
        rt_emit_line(src, "fn __ficsh_rt_sh_acq(sh: *__FicshRtShard) -> bool { return false }")
        rt_emit_line(src, "@inline(always)")
        rt_emit_line(src, "fn __ficsh_rt_sh_rel(sh: *__FicshRtShard, held: bool) { }")
    }

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_sh_grow(si: i64) {")
    rt_emit_line(src, "    let sh = &__ficsh_rt_sh[si]")
    rt_emit_line(src, "    let old_ht = sh.ht")
    rt_emit_line(src, "    let old_cap = sh.cap")
    rt_emit_line(src, "    var new_cap = old_cap")
    rt_emit_line(src, "    if sh.live_cnt * 4 >= old_cap { new_cap = old_cap * 2 }")
    rt_emit_line(src, "    let raw = __ficsh_rt_mmap(new_cap * sizeof(__FicshRtEnt))")
    rt_emit_line(src, "    if raw == null { return }")
    rt_emit_line(src, "    let new_ht = raw as *__FicshRtEnt")
    rt_emit_line(src, "    let nmask = new_cap - 1")
    rt_emit_line(src, "    var nused: i64 = 0")
    rt_emit_line(src, "    var i: i64 = 0")
    rt_emit_line(src, "    while i < old_cap {")
    rt_emit_line(src, "        let oe = &old_ht[i]")
    rt_emit_line(src, "        if oe.ptr != (0 as u64) && oe.st == (1 as i32) {")
    rt_emit_line(src, "            let p = oe.ptr")
    rt_emit_line(src, "            let h = ((p >> 4) ^ (p >> 17)) * (2654435761 as u64)")
    rt_emit_line(src, "            var sl = (h as i64) & nmask")
    rt_emit_line(src, "            while new_ht[sl].ptr != (0 as u64) { sl = (sl + 1) & nmask }")
    rt_emit_line(src, "            let ne = &new_ht[sl]")
    rt_emit_line(src, "            ne.ptr = p; ne.sz = oe.sz; ne.line = oe.line; ne.fline = oe.fline; ne.st = 1 as i32; ne.dom = oe.dom")
    rt_emit_line(src, "            nused += 1")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        i += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    let max_keep = new_cap >> 1")
    rt_emit_line(src, "    i = 0")
    rt_emit_line(src, "    while i < old_cap && nused < max_keep {")
    rt_emit_line(src, "        let oe = &old_ht[i]")
    rt_emit_line(src, "        if oe.ptr != (0 as u64) && oe.st == (2 as i32) {")
    rt_emit_line(src, "            let p = oe.ptr")
    rt_emit_line(src, "            let h = ((p >> 4) ^ (p >> 17)) * (2654435761 as u64)")
    rt_emit_line(src, "            var sl = (h as i64) & nmask")
    rt_emit_line(src, "            while new_ht[sl].ptr != (0 as u64) { sl = (sl + 1) & nmask }")
    rt_emit_line(src, "            let ne = &new_ht[sl]")
    rt_emit_line(src, "            ne.ptr = p; ne.sz = oe.sz; ne.line = oe.line; ne.fline = oe.fline; ne.st = 2 as i32; ne.dom = oe.dom")
    rt_emit_line(src, "            nused += 1")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        i += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    if sh.is_mmap != 0 { __ficsh_rt_munmap(old_ht as *u8, old_cap * sizeof(__FicshRtEnt)) }")
    rt_emit_line(src, "    sh.ht = new_ht; sh.cap = new_cap; sh.mask = nmask; sh.used = nused; sh.is_mmap = 1; sh.grow_thresh = (new_cap * 7) / 10")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_on_alloc_slow(p: u64, asz: i64, line: i64, dom: u32, held: bool) {")
    rt_emit_line(src, "    let h = ((p >> 4) ^ (p >> 17)) * (2654435761 as u64)")
    rt_emit_line(src, "    let si = ((p >> 19) as i64) & 63")
    rt_emit_line(src, "    let sh = &__ficsh_rt_sh[si]")
    rt_emit_line(src, "    if sh.ht == null { sh.ht = &__ficsh_rt_ht0[si * 128]; sh.cap = 128; sh.mask = 127; sh.grow_thresh = 89 }")
    rt_emit_line(src, "    if sh.used >= sh.grow_thresh { __ficsh_rt_sh_grow(si) }")
    rt_emit_line(src, "    let ht = sh.ht")
    rt_emit_line(src, "    let mask = sh.mask")
    rt_emit_line(src, "    let cap = sh.cap")
    rt_emit_line(src, "    var slot = (h as i64) & mask")
    rt_emit_line(src, "    var probes: i64 = 0")
    rt_emit_line(src, "    while probes < cap {")
    rt_emit_line(src, "        let e = &ht[slot]")
    rt_emit_line(src, "        let cur = e.ptr")
    rt_emit_line(src, "        if cur == p {")
    rt_emit_line(src, "            let old_st = e.st")
    rt_emit_line(src, "            e.line = line as i32; e.fline = 0 as i32; e.st = 1 as i32")
    rt_emit_line(src, "            if old_st != (1 as i32) { e.sz = asz; e.dom = dom; sh.live_cnt += 1 }")
    rt_emit_line(src, "            else { if asz != 0 || e.sz <= 0 { e.sz = asz }; if dom != (0 as u32) { e.dom = dom } }")
    rt_emit_line(src, "            __ficsh_rt_sh_rel(sh, held)")
    rt_emit_line(src, "            return")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        if cur == (0 as u64) {")
    rt_emit_line(src, "            e.ptr = p; e.sz = asz; e.line = line as i32; e.fline = 0 as i32; e.st = 1 as i32; e.dom = dom")
    rt_emit_line(src, "            sh.used += 1; sh.live_cnt += 1")
    rt_emit_line(src, "            __ficsh_rt_sh_rel(sh, held)")
    rt_emit_line(src, "            return")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        slot = (slot + 1) & mask")
    rt_emit_line(src, "        probes += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_sh_rel(sh, held)")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_on_alloc(ptr: *u8, sz: i64, line: i64, dom: i64) {")
    rt_emit_line(src, "    if sz < 0 || sz > 281474976710656 { __ficsh_rt_trap(8, line); return }")
    rt_emit_line(src, "    let p = ptr as u64")
    rt_emit_line(src, "    if p == (0 as u64) { return }")
    rt_emit_line(src, "    let asz = sz")
    rt_emit_line(src, "    let d32 = dom as u32")
    rt_emit_line(src, "    let h = ((p >> 4) ^ (p >> 17)) * (2654435761 as u64)")
    rt_emit_line(src, "    let sh = &__ficsh_rt_sh[((p >> 19) as i64) & 63]")
    if g_single_threaded == 0 {
        rt_emit_line(src, "    var held: bool = false")
        rt_emit_line(src, "    if atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 {")
        rt_emit_line(src, "        if sh.used < sh.grow_thresh {")
        rt_emit_line(src, "            let e = &sh.ht[(h as i64) & sh.mask]")
        rt_emit_line(src, "            let cur = e.ptr")
        rt_emit_line(src, "            if cur == p {")
        rt_emit_line(src, "                let old_st = e.st")
        rt_emit_line(src, "                e.line = line as i32; e.fline = 0 as i32; e.st = 1 as i32")
        rt_emit_line(src, "                if old_st != (1 as i32) { e.sz = asz; e.dom = d32; sh.live_cnt += 1; return }")
        rt_emit_line(src, "                if asz != 0 { e.sz = asz } else if e.sz <= 0 { e.sz = asz }")
        rt_emit_line(src, "                if d32 != (0 as u32) { e.dom = d32 }")
        rt_emit_line(src, "                return")
        rt_emit_line(src, "            }")
        rt_emit_line(src, "            if cur == (0 as u64) {")
        rt_emit_line(src, "                e.ptr = p; e.sz = asz; e.line = line as i32; e.fline = 0 as i32; e.st = 1 as i32; e.dom = d32")
        rt_emit_line(src, "                sh.used += 1; sh.live_cnt += 1")
        rt_emit_line(src, "                return")
        rt_emit_line(src, "            }")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "    } else {")
        rt_emit_line(src, "        held = true")
        rt_emit_line(src, "        while atomic_cas_val_ord(&sh.lock, 0 as u32, 1 as u32, 1, 0) != 0 {")
        rt_emit_line(src, "            while atomic_load_ord(&sh.lock, 0) != 0 { asm { \"pause\" } }")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "        if sh.used < sh.grow_thresh {")
        rt_emit_line(src, "            let e = &sh.ht[(h as i64) & sh.mask]")
        rt_emit_line(src, "            let cur = e.ptr")
        rt_emit_line(src, "            if cur == p {")
        rt_emit_line(src, "                let old_st = e.st")
        rt_emit_line(src, "                e.line = line as i32; e.fline = 0 as i32; e.st = 1 as i32")
        rt_emit_line(src, "                if old_st != (1 as i32) { e.sz = asz; e.dom = d32; sh.live_cnt += 1; atomic_store_ord(&sh.lock, 0 as u32, 2); return }")
        rt_emit_line(src, "                if asz != 0 { e.sz = asz } else if e.sz <= 0 { e.sz = asz }")
        rt_emit_line(src, "                if d32 != (0 as u32) { e.dom = d32 }")
        rt_emit_line(src, "                atomic_store_ord(&sh.lock, 0 as u32, 2)")
        rt_emit_line(src, "                return")
        rt_emit_line(src, "            }")
        rt_emit_line(src, "            if cur == (0 as u64) {")
        rt_emit_line(src, "                e.ptr = p; e.sz = asz; e.line = line as i32; e.fline = 0 as i32; e.st = 1 as i32; e.dom = d32")
        rt_emit_line(src, "                sh.used += 1; sh.live_cnt += 1")
        rt_emit_line(src, "                atomic_store_ord(&sh.lock, 0 as u32, 2)")
        rt_emit_line(src, "                return")
        rt_emit_line(src, "            }")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    __ficsh_rt_on_alloc_slow(p, asz, line, d32, held)")
    } else {
        rt_emit_line(src, "    if sh.used < sh.grow_thresh {")
        rt_emit_line(src, "        let e = &sh.ht[(h as i64) & sh.mask]")
        rt_emit_line(src, "        let cur = e.ptr")
        rt_emit_line(src, "        if cur == p {")
        rt_emit_line(src, "            let old_st = e.st")
        rt_emit_line(src, "            e.line = line as i32; e.fline = 0 as i32; e.st = 1 as i32")
        rt_emit_line(src, "            if old_st != (1 as i32) { e.sz = asz; e.dom = d32; sh.live_cnt += 1; return }")
        rt_emit_line(src, "            if asz != 0 { e.sz = asz } else if e.sz <= 0 { e.sz = asz }")
        rt_emit_line(src, "            if d32 != (0 as u32) { e.dom = d32 }")
        rt_emit_line(src, "            return")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "        if cur == (0 as u64) {")
        rt_emit_line(src, "            e.ptr = p; e.sz = asz; e.line = line as i32; e.fline = 0 as i32; e.st = 1 as i32; e.dom = d32")
        rt_emit_line(src, "            sh.used += 1; sh.live_cnt += 1")
        rt_emit_line(src, "            return")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    __ficsh_rt_on_alloc_slow(p, asz, line, d32, false)")
    }
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_on_free_slow(p: u64, line: i64, dom: u32, held: bool) {")
    rt_emit_line(src, "    let h = ((p >> 4) ^ (p >> 17)) * (2654435761 as u64)")
    rt_emit_line(src, "    let sh = &__ficsh_rt_sh[((p >> 19) as i64) & 63]")
    rt_emit_line(src, "    let ht = sh.ht")
    rt_emit_line(src, "    if ht == null { __ficsh_rt_sh_rel(sh, held); __ficsh_rt_trap(4, line); return }")
    rt_emit_line(src, "    let mask = sh.mask")
    rt_emit_line(src, "    let cap = sh.cap")
    rt_emit_line(src, "    var slot = (h as i64) & mask")
    rt_emit_line(src, "    var probes: i64 = 0")
    rt_emit_line(src, "    while probes < cap {")
    rt_emit_line(src, "        let e = &ht[slot]")
    rt_emit_line(src, "        let cur = e.ptr")
    rt_emit_line(src, "        if cur == (0 as u64) { break }")
    rt_emit_line(src, "        if cur == p {")
    rt_emit_line(src, "            if e.st == (2 as i32) { let fl = e.fline as i64; __ficsh_rt_sh_rel(sh, held); __ficsh_rt_trap_dfree(line, fl); return }")
    rt_emit_line(src, "            if dom != (0 as u32) && e.dom != (0 as u32) && e.dom != dom { __ficsh_rt_sh_rel(sh, held); __ficsh_rt_trap(10, line); return }")
    rt_emit_line(src, "            e.st = 2 as i32; e.fline = line as i32; sh.live_cnt -= 1")
    rt_emit_line(src, "            __ficsh_rt_sh_rel(sh, held)")
    rt_emit_line(src, "            return")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        slot = (slot + 1) & mask")
    rt_emit_line(src, "        probes += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    // Slow-path interior pointer check before generic invalid-free trap")
    rt_emit_line(src, "    var si_chk: i64 = 0")
    rt_emit_line(src, "    while si_chk < cap {")
    rt_emit_line(src, "        let ie = &ht[si_chk]")
    rt_emit_line(src, "        if ie.ptr != (0 as u64) && ie.sz > 0 && p > ie.ptr && p < ie.ptr + (ie.sz as u64) {")
    rt_emit_line(src, "            let off = (p - ie.ptr) as i64; let esz = ie.sz; let el = ie.line as i64")
    rt_emit_line(src, "            __ficsh_rt_sh_rel(sh, held)")
    rt_emit_line(src, "            __ficsh_rt_trap_interior(line, off, esz, el)")
    rt_emit_line(src, "            return")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        si_chk += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_sh_rel(sh, held)")
    rt_emit_line(src, "    __ficsh_rt_trap(4, line)")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_on_free(ptr: *u8, line: i64, dom: i64) {")
    rt_emit_line(src, "    let p = ptr as u64")
    rt_emit_line(src, "    if p == (0 as u64) { return }")
    rt_emit_line(src, "    let d32 = dom as u32")
    rt_emit_line(src, "    let h = ((p >> 4) ^ (p >> 17)) * (2654435761 as u64)")
    rt_emit_line(src, "    let sh = &__ficsh_rt_sh[((p >> 19) as i64) & 63]")
    if g_single_threaded == 0 {
        rt_emit_line(src, "    var held: bool = false")
        rt_emit_line(src, "    if atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 {")
        rt_emit_line(src, "        let ht = sh.ht")
        rt_emit_line(src, "        if ht != null {")
        rt_emit_line(src, "            let e0 = &ht[(h as i64) & sh.mask]")
        rt_emit_line(src, "            if e0.ptr == p {")
        rt_emit_line(src, "                if e0.st == (1 as i32) && (d32 == (0 as u32) || e0.dom == (0 as u32) || e0.dom == d32) {")
        rt_emit_line(src, "                    e0.st = 2 as i32; e0.fline = line as i32; sh.live_cnt -= 1")
        rt_emit_line(src, "                    return")
        rt_emit_line(src, "                }")
        rt_emit_line(src, "            }")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "    } else {")
        rt_emit_line(src, "        held = true")
        rt_emit_line(src, "        while atomic_cas_val_ord(&sh.lock, 0 as u32, 1 as u32, 1, 0) != 0 {")
        rt_emit_line(src, "            while atomic_load_ord(&sh.lock, 0) != 0 { asm { \"pause\" } }")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "        let ht = sh.ht")
        rt_emit_line(src, "        if ht != null {")
        rt_emit_line(src, "            let e0 = &ht[(h as i64) & sh.mask]")
        rt_emit_line(src, "            if e0.ptr == p {")
        rt_emit_line(src, "                if e0.st == (1 as i32) && (d32 == (0 as u32) || e0.dom == (0 as u32) || e0.dom == d32) {")
        rt_emit_line(src, "                    e0.st = 2 as i32; e0.fline = line as i32; sh.live_cnt -= 1")
        rt_emit_line(src, "                    atomic_store_ord(&sh.lock, 0 as u32, 2)")
        rt_emit_line(src, "                    return")
        rt_emit_line(src, "                }")
        rt_emit_line(src, "            }")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    __ficsh_rt_on_free_slow(p, line, d32, held)")
    } else {
        rt_emit_line(src, "    let ht = sh.ht")
        rt_emit_line(src, "    if ht != null {")
        rt_emit_line(src, "        let e0 = &ht[(h as i64) & sh.mask]")
        rt_emit_line(src, "        if e0.ptr == p {")
        rt_emit_line(src, "            if e0.st == (1 as i32) && (d32 == (0 as u32) || e0.dom == (0 as u32) || e0.dom == d32) {")
        rt_emit_line(src, "                e0.st = 2 as i32; e0.fline = line as i32; sh.live_cnt -= 1")
        rt_emit_line(src, "                return")
        rt_emit_line(src, "            }")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    __ficsh_rt_on_free_slow(p, line, d32, false)")
    }
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_pre_realloc(ptr: *u8, line: i64, dom: i64) {")
    rt_emit_line(src, "    let p = ptr as u64")
    rt_emit_line(src, "    if p == (0 as u64) { return }")
    rt_emit_line(src, "    let d32 = dom as u32")
    rt_emit_line(src, "    let h = ((p >> 4) ^ (p >> 17)) * (2654435761 as u64)")
    rt_emit_line(src, "    let si = ((p >> 19) as i64) & 63")
    rt_emit_line(src, "    let sh = &__ficsh_rt_sh[si]")
    rt_emit_line(src, "    let held = __ficsh_rt_sh_acq(sh)")
    rt_emit_line(src, "    let ht = sh.ht")
    rt_emit_line(src, "    if ht == null { __ficsh_rt_sh_rel(sh, held); __ficsh_rt_trap(4, line); return }")
    rt_emit_line(src, "    let mask = sh.mask")
    rt_emit_line(src, "    let cap = sh.cap")
    rt_emit_line(src, "    var slot = (h as i64) & mask")
    rt_emit_line(src, "    var probes: i64 = 0")
    rt_emit_line(src, "    while probes < cap {")
    rt_emit_line(src, "        let e = &ht[slot]")
    rt_emit_line(src, "        let cur = e.ptr")
    rt_emit_line(src, "        if cur == (0 as u64) { break }")
    rt_emit_line(src, "        if cur == p {")
    rt_emit_line(src, "            if e.st == (2 as i32) { let fl = e.fline as i64; __ficsh_rt_sh_rel(sh, held); __ficsh_rt_trap_dfree(line, fl); return }")
    rt_emit_line(src, "            if d32 != (0 as u32) && e.dom != (0 as u32) && e.dom != d32 { __ficsh_rt_sh_rel(sh, held); __ficsh_rt_trap(10, line); return }")
    rt_emit_line(src, "            __ficsh_rt_sh_rel(sh, held)")
    rt_emit_line(src, "            return")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        slot = (slot + 1) & mask")
    rt_emit_line(src, "        probes += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    // Slow-path interior pointer check before generic invalid-free trap")
    rt_emit_line(src, "    var si_chk: i64 = 0")
    rt_emit_line(src, "    while si_chk < cap {")
    rt_emit_line(src, "        let ie = &ht[si_chk]")
    rt_emit_line(src, "        if ie.ptr != (0 as u64) && ie.sz > 0 && p > ie.ptr && p < ie.ptr + (ie.sz as u64) {")
    rt_emit_line(src, "            let off = (p - ie.ptr) as i64; let esz = ie.sz; let el = ie.line as i64")
    rt_emit_line(src, "            __ficsh_rt_sh_rel(sh, held)")
    rt_emit_line(src, "            __ficsh_rt_trap_interior(line, off, esz, el)")
    rt_emit_line(src, "            return")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        si_chk += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_sh_rel(sh, held)")
    rt_emit_line(src, "    __ficsh_rt_trap(4, line)")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_on_realloc(old_ptr: *u8, new_ptr: *u8, sz: i64, line: i64, dom: i64) {")
    rt_emit_line(src, "    if new_ptr == null { return }")
    rt_emit_line(src, "    let op = old_ptr as u64")
    rt_emit_line(src, "    let np = new_ptr as u64")
    rt_emit_line(src, "    if op != (0 as u64) && op != np {")
    rt_emit_line(src, "        let h = ((op >> 4) ^ (op >> 17)) * (2654435761 as u64)")
    rt_emit_line(src, "        let si = ((op >> 19) as i64) & 63")
    rt_emit_line(src, "        let sh = &__ficsh_rt_sh[si]")
    rt_emit_line(src, "        let held = __ficsh_rt_sh_acq(sh)")
    rt_emit_line(src, "        let ht = sh.ht")
    rt_emit_line(src, "        if ht != null {")
    rt_emit_line(src, "            let mask = sh.mask")
    rt_emit_line(src, "            let cap = sh.cap")
    rt_emit_line(src, "            var slot = (h as i64) & mask")
    rt_emit_line(src, "            var probes: i64 = 0")
    rt_emit_line(src, "            while probes < cap {")
    rt_emit_line(src, "                let e = &ht[slot]")
    rt_emit_line(src, "                let cur = e.ptr")
    rt_emit_line(src, "                if cur == (0 as u64) { break }")
    rt_emit_line(src, "                if cur == op {")
    rt_emit_line(src, "                    if e.st == (1 as i32) { e.st = 2 as i32; e.fline = line as i32; sh.live_cnt -= 1 }")
    rt_emit_line(src, "                    break")
    rt_emit_line(src, "                }")
    rt_emit_line(src, "                slot = (slot + 1) & mask")
    rt_emit_line(src, "                probes += 1")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        __ficsh_rt_sh_rel(sh, held)")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_on_alloc(new_ptr, sz, line, dom)")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_on_exit(code: i64) -> i64 {")
    rt_emit_line(src, "    var rc = __ficsh_rt_res_check_exit(code)")
    rt_emit_line(src, "    var total_live: i64 = 0")
    rt_emit_line(src, "    var si: i64 = 0")
    rt_emit_line(src, "    while si < 64 { total_live += __ficsh_rt_sh[si].live_cnt; si += 1 }")
    rt_emit_line(src, "    if total_live <= 0 { return rc }")
    rt_emit_line(src, "    __ficsh_rt_ecstr(\"ficsh runtime memory leak report: \")")
    rt_emit_line(src, "    __ficsh_rt_ei64(total_live)")
    rt_emit_line(src, "    __ficsh_rt_ecstr(\" unfreed allocation(s):\\n\")")
    rt_emit_line(src, "    var shown: i64 = 0")
    rt_emit_line(src, "    si = 0")
    rt_emit_line(src, "    while si < 64 && shown < 16 {")
    rt_emit_line(src, "        let sh = &__ficsh_rt_sh[si]")
    rt_emit_line(src, "        let ht = sh.ht")
    rt_emit_line(src, "        if ht != null && sh.live_cnt > 0 {")
    rt_emit_line(src, "            var i: i64 = 0")
    rt_emit_line(src, "            while i < sh.cap && shown < 16 {")
    rt_emit_line(src, "                let e = &ht[i]")
    rt_emit_line(src, "                if e.st == (1 as i32) {")
    rt_emit_line(src, "                    __ficsh_rt_ecstr(\"  - leaked \")")
    rt_emit_line(src, "                    __ficsh_rt_ei64(e.sz)")
    rt_emit_line(src, "                    __ficsh_rt_ecstr(\" bytes allocated at line \")")
    rt_emit_line(src, "                    __ficsh_rt_ei64(e.line as i64)")
    rt_emit_line(src, "                    __ficsh_rt_ecstr(\"\\n\")")
    rt_emit_line(src, "                    shown += 1")
    rt_emit_line(src, "                }")
    rt_emit_line(src, "                i += 1")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        si += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    if rc == 0 { return 134 }")
    rt_emit_line(src, "    return rc")
    rt_emit_line(src, "}")
}

fn mem_rt_emit_strict_core(src: *Buf) {
    // --memory=strict & --memory=provenance: thread-safe, dynamically growable AoS records + hash index
    // Single-threaded fast path keeps inline MRU (base, size); MT mode zeroes mru_size and uses locked lookup.
    rt_emit_line(src, "var __ficsh_rt_lc: [64]i32")
    rt_emit_line(src, "var __ficsh_rt_ht0_ptr: [512]u64")
    rt_emit_line(src, "var __ficsh_rt_ht0_rec: [512]i32")
    rt_emit_line(src, "var __ficsh_rt_rec0: [256]__FicshRtEnt")
    rt_emit_line(src, "var __ficsh_rt_ht_ptr: *u64 = 0")
    rt_emit_line(src, "var __ficsh_rt_ht_rec: *i32 = 0")
    rt_emit_line(src, "var __ficsh_rt_ht_cap: i64 = 512")
    rt_emit_line(src, "var __ficsh_rt_ht_mask: i64 = 511")
    rt_emit_line(src, "var __ficsh_rt_ht_used: i64 = 0")
    rt_emit_line(src, "var __ficsh_rt_ht_mmap: i64 = 0")
    rt_emit_line(src, "var __ficsh_rt_rec: *__FicshRtEnt = 0")
    rt_emit_line(src, "var __ficsh_rt_rec_cap: i64 = 256")
    rt_emit_line(src, "var __ficsh_rt_rec_cnt: i64 = 0")
    rt_emit_line(src, "var __ficsh_rt_rec_mmap: i64 = 0")
    rt_emit_line(src, "var __ficsh_rt_slab_lo: [256]u64")
    rt_emit_line(src, "var __ficsh_rt_slab_hi: [256]u64")
    rt_emit_line(src, "var __ficsh_rt_slab_cnt: i64 = 0")
    rt_emit_line(src, "var __ficsh_rt_bibop_slabs: [16384]u64")
    rt_emit_line(src, "var __ficsh_rt_bibop_cnt: i64 = 0")
    rt_emit_line(src, "var __ficsh_rt_init0: [4096]u8")
    rt_emit_line(src, "var __ficsh_rt_init_pool: *u8 = 0")
    rt_emit_line(src, "var __ficsh_rt_init_pos: i64 = 0")
    rt_emit_line(src, "var __ficsh_rt_init_cap: i64 = 0")
    rt_emit_line(src, "var __ficsh_rt_exp_lo: [256]u64")
    rt_emit_line(src, "var __ficsh_rt_exp_hi: [256]u64")
    rt_emit_line(src, "var __ficsh_rt_exp_cnt: i64 = 0")
    rt_emit_line(src, "var __ficsh_rt_stk_lo: [1024]u64")
    rt_emit_line(src, "var __ficsh_rt_stk_hi: [1024]u64")
    rt_emit_line(src, "var __ficsh_rt_stk_top: [32]i32")
    rt_emit_line(src, "var __ficsh_rt_stk_active: i64 = 0")

    // Tracked-page filter: answers "can this address lie in, or within 256 bytes after, any tracked object or
    // slab?" without the registry lock. Untracked memory (thread stacks, globals, foreign mappings) that sits
    // inside [min_addr, max_addr) would otherwise pay lock + hash miss + a scan of every record on each check.
    // The address space is cut into 64 MiB regions; an insert-only open-addressing table maps a region to a
    // leaf of 16384 per-4-KiB-page u16 counts plus a count of extents covering the whole region (so a huge
    // mapping costs one counter per region, not one per page). A count is the number of tracked extents that
    // touch the page: record [ptr, ptr + sz + 256) while live or quarantined (st 1 / 2), and every slab.
    // Writers run under the registry lock (or single-threaded) and only ever move a count by one, so a page
    // that stays tracked never reads as zero; readers take no lock. Counts saturate and then stick. Any
    // failure (table full, no memory, absurd range) sets pf_off, which makes every lookup answer "maybe".
    rt_emit_line(src, "var __ficsh_rt_pf_key: [4096]u64")
    rt_emit_line(src, "var __ficsh_rt_pf_leaf: [4096]u64")
    rt_emit_line(src, "var __ficsh_rt_pf_full: [4096]u32")
    rt_emit_line(src, "var __ficsh_rt_pf_used: i64 = 0")
    rt_emit_line(src, "var __ficsh_rt_pf_off: i32 = 0")
    rt_emit_line(src, "@inline(always)")
    rt_emit_line(src, "fn __ficsh_rt_pf_maybe(p: u64) -> bool {")
    rt_emit_line(src, "    if atomic_load_ord(&__ficsh_rt_pf_off, 1) != 0 { return true }")
    rt_emit_line(src, "    let rk = (p >> (26 as u64)) + (1 as u64)")
    rt_emit_line(src, "    var sl = (((rk * (2654435761 as u64)) >> (12 as u64)) as i64) & 4095")
    rt_emit_line(src, "    var pr: i64 = 0")
    rt_emit_line(src, "    while pr < 4096 {")
    rt_emit_line(src, "        let k = atomic_load_ord(&__ficsh_rt_pf_key[sl], 1)")
    rt_emit_line(src, "        if k == rk {")
    rt_emit_line(src, "            if atomic_load_ord(&__ficsh_rt_pf_full[sl], 1) != (0 as u32) { return true }")
    rt_emit_line(src, "            let lf = atomic_load_ord(&__ficsh_rt_pf_leaf[sl], 1)")
    rt_emit_line(src, "            if lf == (0 as u64) { return false }")
    rt_emit_line(src, "            return (lf as *u16)[((p >> (12 as u64)) as i64) & 16383] != (0 as u16)")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        if k == (0 as u64) { return false }")
    rt_emit_line(src, "        sl = (sl + 1) & 4095")
    rt_emit_line(src, "        pr += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    return true")
    rt_emit_line(src, "}")
    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_pf_slot(rk: u64) -> i64 {")
    rt_emit_line(src, "    var sl = (((rk * (2654435761 as u64)) >> (12 as u64)) as i64) & 4095")
    rt_emit_line(src, "    var pr: i64 = 0")
    rt_emit_line(src, "    while pr < 4096 {")
    rt_emit_line(src, "        let k = __ficsh_rt_pf_key[sl]")
    rt_emit_line(src, "        if k == rk { return sl }")
    rt_emit_line(src, "        if k == (0 as u64) {")
    rt_emit_line(src, "            if __ficsh_rt_pf_used >= 3072 { return -1 }")
    rt_emit_line(src, "            __ficsh_rt_pf_used += 1")
    rt_emit_line(src, "            atomic_store_ord(&__ficsh_rt_pf_key[sl], rk, 2)")
    rt_emit_line(src, "            return sl")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        sl = (sl + 1) & 4095")
    rt_emit_line(src, "        pr += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    return -1")
    rt_emit_line(src, "}")
    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_pf_upd(lo: u64, hi: u64, add: bool) {")
    rt_emit_line(src, "    if __ficsh_rt_pf_off != (0 as i32) || hi <= lo { return }")
    rt_emit_line(src, "    let p1 = (hi - (1 as u64)) >> (12 as u64)")
    rt_emit_line(src, "    var pg = lo >> (12 as u64)")
    rt_emit_line(src, "    if (p1 >> (14 as u64)) - (pg >> (14 as u64)) >= (2048 as u64) { atomic_store_ord(&__ficsh_rt_pf_off, 1 as i32, 4); return }")
    rt_emit_line(src, "    while pg <= p1 {")
    rt_emit_line(src, "        let rg = pg >> (14 as u64)")
    rt_emit_line(src, "        let sl = __ficsh_rt_pf_slot(rg + (1 as u64))")
    rt_emit_line(src, "        if sl < 0 { atomic_store_ord(&__ficsh_rt_pf_off, 1 as i32, 4); return }")
    rt_emit_line(src, "        let rg_lo = rg << (14 as u64)")
    rt_emit_line(src, "        let rg_hi = rg_lo + (16383 as u64)")
    rt_emit_line(src, "        var e = p1")
    rt_emit_line(src, "        if e > rg_hi { e = rg_hi }")
    rt_emit_line(src, "        if pg == rg_lo && e == rg_hi {")
    rt_emit_line(src, "            let fc = __ficsh_rt_pf_full[sl]")
    rt_emit_line(src, "            if add { if fc != (4294967295 as u32) { atomic_store_ord(&__ficsh_rt_pf_full[sl], fc + (1 as u32), 2) } }")
    rt_emit_line(src, "            else if fc != (0 as u32) && fc != (4294967295 as u32) { atomic_store_ord(&__ficsh_rt_pf_full[sl], fc - (1 as u32), 2) }")
    rt_emit_line(src, "        } else {")
    rt_emit_line(src, "            var lf = __ficsh_rt_pf_leaf[sl] as *u16")
    rt_emit_line(src, "            if lf == null && add {")
    rt_emit_line(src, "                let m = __ficsh_rt_mmap(32768)")
    rt_emit_line(src, "                if m == null { atomic_store_ord(&__ficsh_rt_pf_off, 1 as i32, 4); return }")
    rt_emit_line(src, "                lf = m as *u16")
    rt_emit_line(src, "                atomic_store_ord(&__ficsh_rt_pf_leaf[sl], m as u64, 2)")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "            if lf != null {")
    rt_emit_line(src, "                var i = (pg - rg_lo) as i64")
    rt_emit_line(src, "                let ie = (e - rg_lo) as i64")
    rt_emit_line(src, "                if add {")
    rt_emit_line(src, "                    while i <= ie { let c = lf[i]; if c != (65535 as u16) { lf[i] = (c + (1 as u16)) as u16 }; i += 1 }")
    rt_emit_line(src, "                } else {")
    rt_emit_line(src, "                    while i <= ie { let c = lf[i]; if c != (0 as u16) && c != (65535 as u16) { lf[i] = (c - (1 as u16)) as u16 }; i += 1 }")
    rt_emit_line(src, "                }")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        pg = e + (1 as u64)")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "}")
    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_pf_rec(r: *__FicshRtEnt, add: bool) {")
    rt_emit_line(src, "    let lo = r.ptr")
    rt_emit_line(src, "    if lo == (0 as u64) { return }")
    rt_emit_line(src, "    var s = r.sz")
    rt_emit_line(src, "    if s < 0 { s = 0 }")
    rt_emit_line(src, "    let hi = lo + (s as u64) + (256 as u64)")
    rt_emit_line(src, "    if hi < lo { atomic_store_ord(&__ficsh_rt_pf_off, 1 as i32, 4); return }")
    rt_emit_line(src, "    __ficsh_rt_pf_upd(lo, hi, add)")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_init_alloc_bytes(nbytes: i64) -> *u8 {")
    rt_emit_line(src, "    if nbytes <= 0 || nbytes > 32768 { return null as *u8 }")
    rt_emit_line(src, "    if __ficsh_rt_init_pool == null && nbytes <= 4096 {")
    rt_emit_line(src, "        __ficsh_rt_init_pool = &__ficsh_rt_init0[0]; __ficsh_rt_init_pos = 0; __ficsh_rt_init_cap = 4096")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    if __ficsh_rt_init_pool == null || __ficsh_rt_init_pos + nbytes > __ficsh_rt_init_cap {")
    rt_emit_line(src, "        let chunk: i64 = 1048576")
    rt_emit_line(src, "        let m = __ficsh_rt_mmap(chunk)")
    rt_emit_line(src, "        if m == null { return null as *u8 }")
    rt_emit_line(src, "        __ficsh_rt_init_pool = m; __ficsh_rt_init_pos = 0; __ficsh_rt_init_cap = chunk")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    let out = __ficsh_rt_init_pool + __ficsh_rt_init_pos")
    rt_emit_line(src, "    __ficsh_rt_init_pos += ((nbytes + 7) & (-8))")
    rt_emit_line(src, "    return out")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(always)")
    rt_emit_line(src, "fn __ficsh_rt_is_bibop(slab: u64) -> bool {")
    rt_emit_line(src, "    if slab == (0 as u64) || atomic_load_ord(&__ficsh_rt_bibop_cnt, 1) == 0 { return false }")
    rt_emit_line(src, "    let h = ((slab >> (16 as u64)) ^ (slab >> (29 as u64))) * (2654435761 as u64)")
    rt_emit_line(src, "    var sl = (h as i64) & 16383")
    rt_emit_line(src, "    var pr: i64 = 0")
    rt_emit_line(src, "    while pr < 64 {")
    rt_emit_line(src, "        let cur = atomic_load_ord(&__ficsh_rt_bibop_slabs[sl], 1)")
    rt_emit_line(src, "        if cur == slab { return true }")
    rt_emit_line(src, "        if cur == (0 as u64) { return false }")
    rt_emit_line(src, "        sl = (sl + 1) & 16383")
    rt_emit_line(src, "        pr += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    return false")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_bibop_mark_init(p: u64) {")
    rt_emit_line(src, "    if p < (16 as u64) { return }")
    rt_emit_line(src, "    let raw = p - (16 as u64)")
    rt_emit_line(src, "    let slab = raw & (~(65535 as u64))")
    rt_emit_line(src, "    if !__ficsh_rt_is_bibop(slab) { return }")
    rt_emit_line(src, "    let bh = slab as *u64")
    rt_emit_line(src, "    let doff = bh[2]; let scnt = bh[3]; let recip = bh[5]")
    rt_emit_line(src, "    if recip == (0 as u64) || raw < slab + doff { return }")
    rt_emit_line(src, "    let idx = ((raw - (slab + doff)) * recip) >> (32 as u64)")
    rt_emit_line(src, "    if idx >= scnt { return }")
    rt_emit_line(src, "    let mp = (slab + (64 as u64) + idx * (8 as u64)) as *u64")
    rt_emit_line(src, "    let cur = atomic_load_ord(mp, 1)")
    rt_emit_line(src, "    if ((cur >> (32 as u64)) & (255 as u64)) == (1 as u64) && ((cur >> (40 as u64)) & (255 as u64)) == (0 as u64) {")
    rt_emit_line(src, "        atomic_store_ord(mp, cur | ((1 as u64) << (40 as u64)), 2)")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_ent_mark_init(r: *__FicshRtEnt, off: i64, n: i64) {")
    rt_emit_line(src, "    if r.init_all != (0 as i32) { return }")
    rt_emit_line(src, "    r.init_any = 1 as i32")
    rt_emit_line(src, "    let rsz = r.sz")
    rt_emit_line(src, "    if rsz <= 0 || n < 0 { r.init_all = 1 as i32; r.init_bm = ~(0 as u64); __ficsh_rt_bibop_mark_init(r.ptr); return }")
    rt_emit_line(src, "    if off <= 0 && n >= rsz { r.init_all = 1 as i32; r.init_bm = ~(0 as u64); __ficsh_rt_bibop_mark_init(r.ptr); return }")
    rt_emit_line(src, "    if off < 0 || off >= rsz || n <= 0 { return }")
    rt_emit_line(src, "    var cnt = n")
    rt_emit_line(src, "    if off + cnt > rsz { cnt = rsz - off }")
    rt_emit_line(src, "    if rsz <= 64 {")
    rt_emit_line(src, "        var wm: u64 = ~(0 as u64)")
    rt_emit_line(src, "        if cnt < 64 { wm = (((1 as u64) << (cnt as u64)) - (1 as u64)) << (off as u64) }")
    rt_emit_line(src, "        r.init_bm = r.init_bm | wm")
    rt_emit_line(src, "        var fm: u64 = ~(0 as u64)")
    rt_emit_line(src, "        if rsz < 64 { fm = ((1 as u64) << (rsz as u64)) - (1 as u64) }")
    rt_emit_line(src, "        if (r.init_bm & fm) == fm { r.init_all = 1 as i32; __ficsh_rt_bibop_mark_init(r.ptr) }")
    rt_emit_line(src, "        return")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    if rsz > 262144 { r.init_all = 1 as i32; __ficsh_rt_bibop_mark_init(r.ptr); return }")
    rt_emit_line(src, "    var ext = r.init_ext")
    rt_emit_line(src, "    if ext == null {")
    rt_emit_line(src, "        ext = __ficsh_rt_init_alloc_bytes((rsz + 7) >> 3)")
    rt_emit_line(src, "        if ext == null { r.init_all = 1 as i32; __ficsh_rt_bibop_mark_init(r.ptr); return }")
    rt_emit_line(src, "        r.init_ext = ext")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    var k: i64 = off")
    rt_emit_line(src, "    let kend = off + cnt")
    rt_emit_line(src, "    while k < kend && (k & 7) != 0 { ext[k >> 3] = (ext[k >> 3] | ((1 as u8) << ((k & 7) as u8))) as u8; k += 1 }")
    rt_emit_line(src, "    while k + 8 <= kend { ext[k >> 3] = 255 as u8; k += 8 }")
    rt_emit_line(src, "    while k < kend { ext[k >> 3] = (ext[k >> 3] | ((1 as u8) << ((k & 7) as u8))) as u8; k += 1 }")
    rt_emit_line(src, "    if kend == rsz || off == 0 {")
    rt_emit_line(src, "        let nfull = rsz >> 3")
    rt_emit_line(src, "        let nw64 = nfull >> 3")
    rt_emit_line(src, "        let ew = ext as *u64")
    rt_emit_line(src, "        var all_ok: bool = true")
    rt_emit_line(src, "        var wi: i64 = 0")
    rt_emit_line(src, "        while wi < nw64 { if ew[wi] != (~(0 as u64)) { all_ok = false; break }; wi += 1 }")
    rt_emit_line(src, "        var bi: i64 = nw64 << 3")
    rt_emit_line(src, "        while all_ok && bi < nfull { if ext[bi] != (255 as u8) { all_ok = false; break }; bi += 1 }")
    rt_emit_line(src, "        if all_ok && (rsz & 7) != 0 {")
    rt_emit_line(src, "            let tm = (((1 as i64) << (rsz & 7)) - 1) as u8")
    rt_emit_line(src, "            if (ext[nfull] & tm) != tm { all_ok = false }")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        if all_ok { r.init_all = 1 as i32; __ficsh_rt_bibop_mark_init(r.ptr) }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_ent_check_init(r: *__FicshRtEnt, off: i64, n: i64) -> bool {")
    rt_emit_line(src, "    if r.init_all != (0 as i32) || r.sz <= 0 || n <= 0 { return true }")
    rt_emit_line(src, "    if r.init_any == (0 as i32) { return false }")
    rt_emit_line(src, "    let rsz = r.sz")
    rt_emit_line(src, "    if off < 0 || off >= rsz { return true }")
    rt_emit_line(src, "    var cnt = n")
    rt_emit_line(src, "    if off + cnt > rsz { cnt = rsz - off }")
    rt_emit_line(src, "    if rsz <= 64 {")
    rt_emit_line(src, "        var wm: u64 = ~(0 as u64)")
    rt_emit_line(src, "        if cnt < 64 { wm = (((1 as u64) << (cnt as u64)) - (1 as u64)) << (off as u64) }")
    rt_emit_line(src, "        return (r.init_bm & wm) == wm")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    let ext = r.init_ext")
    rt_emit_line(src, "    if ext == null { return false }")
    rt_emit_line(src, "    var k: i64 = off")
    rt_emit_line(src, "    let kend = off + cnt")
    rt_emit_line(src, "    while k < kend && (k & 7) != 0 { if (ext[k >> 3] & ((1 as u8) << ((k & 7) as u8))) == (0 as u8) { return false }; k += 1 }")
    rt_emit_line(src, "    while k + 8 <= kend { if ext[k >> 3] != (255 as u8) { return false }; k += 8 }")
    rt_emit_line(src, "    while k < kend { if (ext[k >> 3] & ((1 as u8) << ((k & 7) as u8))) == (0 as u8) { return false }; k += 1 }")
    rt_emit_line(src, "    if off == 0 && cnt == rsz { r.init_all = 1 as i32; __ficsh_rt_bibop_mark_init(r.ptr) }")
    rt_emit_line(src, "    return true")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_reg_slab(base: *u8, end_p: *u8) {")
    rt_emit_line(src, "    let lo = base as u64")
    rt_emit_line(src, "    let hi = end_p as u64")
    rt_emit_line(src, "    if lo == (0 as u64) || hi <= lo { return }")
    rt_emit_line(src, "    let is_bp = ((lo & (65535 as u64)) == (0 as u64)) && ((hi - lo) == (65536 as u64))")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "    if is_bp {")
    rt_emit_line(src, "        if __ficsh_rt_bibop_cnt < 11400 {")
    rt_emit_line(src, "            let bh = ((lo >> (16 as u64)) ^ (lo >> (29 as u64))) * (2654435761 as u64)")
    rt_emit_line(src, "            var sl = (bh as i64) & 16383")
    rt_emit_line(src, "            var pr: i64 = 0")
    rt_emit_line(src, "            while pr < 64 {")
    rt_emit_line(src, "                let cur = __ficsh_rt_bibop_slabs[sl]")
    rt_emit_line(src, "                if cur == lo { break }")
    rt_emit_line(src, "                if cur == (0 as u64) {")
    rt_emit_line(src, "                    atomic_store_ord(&__ficsh_rt_bibop_slabs[sl], lo, 2)")
    rt_emit_line(src, "                    atomic_store_ord(&__ficsh_rt_bibop_cnt, __ficsh_rt_bibop_cnt + 1, 2)")
    rt_emit_line(src, "                    break")
    rt_emit_line(src, "                }")
    rt_emit_line(src, "                sl = (sl + 1) & 16383")
    rt_emit_line(src, "                pr += 1")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "    } else if __ficsh_rt_slab_cnt < 256 {")
    rt_emit_line(src, "        __ficsh_rt_slab_lo[__ficsh_rt_slab_cnt] = lo")
    rt_emit_line(src, "        __ficsh_rt_slab_hi[__ficsh_rt_slab_cnt] = hi")
    rt_emit_line(src, "        __ficsh_rt_slab_cnt += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_pf_upd(lo, hi, true)")
    rt_emit_line(src, "    if __ficsh_rt_max_addr == (0 as u64) {")
    rt_emit_line(src, "        atomic_store_ord(&__ficsh_rt_min_addr, lo, 2)")
    rt_emit_line(src, "        atomic_store_ord(&__ficsh_rt_max_addr, hi, 2)")
    rt_emit_line(src, "    } else {")
    rt_emit_line(src, "        if lo < __ficsh_rt_min_addr { atomic_store_ord(&__ficsh_rt_min_addr, lo, 2) }")
    rt_emit_line(src, "        if hi > __ficsh_rt_max_addr { atomic_store_ord(&__ficsh_rt_max_addr, hi, 2) }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "}")

    // rt_forget_range(adr, len): the address range [adr, adr + len) (adr an i64, so no pointer to freed memory is
    // ever formed) is about to go back to the OS: std arena_destroy calls it when a mapping leaves the PROT_NONE
    // quarantine ring. Every live or freed record starting in it becomes st 3 (ignored) and exposures inside it
    // are dropped, so a mapping the runtime is never told about (a thread stack, a raw mmap, foreign malloc) can
    // reuse the range without matching a stale freed record.
    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_forget_range(adr: i64, len: i64) {")
    rt_emit_line(src, "    let lo = adr as u64")
    rt_emit_line(src, "    if lo == (0 as u64) || len <= 0 { return }")
    rt_emit_line(src, "    var hi = lo + (len as u64)")
    rt_emit_line(src, "    if hi < lo { hi = ~(0 as u64) }")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "    if !held { __ficsh_rt_mru_clear_st() }")
    rt_emit_line(src, "    let rec = __ficsh_rt_rec")
    rt_emit_line(src, "    if rec != null {")
    rt_emit_line(src, "        var n = __ficsh_rt_rec_cnt")
    rt_emit_line(src, "        if n > __ficsh_rt_rec_cap { n = __ficsh_rt_rec_cap }")
    rt_emit_line(src, "        var i: i64 = 0")
    rt_emit_line(src, "        while i < n {")
    rt_emit_line(src, "            let r = &rec[i]")
    rt_emit_line(src, "            let st = r.st")
    rt_emit_line(src, "            if (st == (1 as i32) || st == (2 as i32)) && r.ptr >= lo && r.ptr < hi {")
    rt_emit_line(src, "                __ficsh_rt_pf_rec(r, false)")
    rt_emit_line(src, "                if st == (1 as i32) { __ficsh_rt_live_cnt -= 1 }")
    rt_emit_line(src, "                r.st = 3 as i32")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "            i += 1")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    var ei: i64 = 0")
    rt_emit_line(src, "    var eo: i64 = 0")
    rt_emit_line(src, "    while ei < __ficsh_rt_exp_cnt {")
    rt_emit_line(src, "        let elo = __ficsh_rt_exp_lo[ei]")
    rt_emit_line(src, "        if elo < lo || elo >= hi { __ficsh_rt_exp_lo[eo] = elo; __ficsh_rt_exp_hi[eo] = __ficsh_rt_exp_hi[ei]; eo += 1 }")
    rt_emit_line(src, "        ei += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_exp_cnt = eo")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    if g_mem_mode >= 4 {
        rt_emit_line(src, "    __ficsh_rt_tsan_clear_range(lo as *u8, len)")
    }
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_strict_init() {")
    rt_emit_line(src, "    if __ficsh_rt_ht_ptr == null {")
    rt_emit_line(src, "        __ficsh_rt_ht_ptr = &__ficsh_rt_ht0_ptr[0]")
    rt_emit_line(src, "        __ficsh_rt_ht_rec = &__ficsh_rt_ht0_rec[0]")
    rt_emit_line(src, "        __ficsh_rt_rec = &__ficsh_rt_rec0[0]")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_rec_grow() {")
    rt_emit_line(src, "    let old_r = __ficsh_rt_rec")
    rt_emit_line(src, "    let old_cap = __ficsh_rt_rec_cap")
    rt_emit_line(src, "    let new_cap = old_cap * 2")
    rt_emit_line(src, "    let raw = __ficsh_rt_mmap(new_cap * sizeof(__FicshRtEnt))")
    rt_emit_line(src, "    if raw == null { return }")
    rt_emit_line(src, "    let nr = raw as *__FicshRtEnt")
    rt_emit_line(src, "    var i: i64 = 0")
    rt_emit_line(src, "    while i < __ficsh_rt_rec_cnt {")
    rt_emit_line(src, "        let oe = &old_r[i]; let ne = &nr[i]")
    rt_emit_line(src, "        ne.ptr = oe.ptr; ne.sz = oe.sz; ne.line = oe.line; ne.fline = oe.fline; ne.st = oe.st")
    rt_emit_line(src, "        ne.init_all = oe.init_all; ne.init_bm = oe.init_bm; ne.init_ext = oe.init_ext; ne.init_any = oe.init_any; ne.dom = oe.dom; ne.reg = oe.reg")
    rt_emit_line(src, "        i += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    if __ficsh_rt_rec_mmap != 0 { __ficsh_rt_munmap(old_r as *u8, old_cap * sizeof(__FicshRtEnt)) }")
    rt_emit_line(src, "    __ficsh_rt_rec = nr; __ficsh_rt_rec_cap = new_cap; __ficsh_rt_rec_mmap = 1")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_strict_ht_grow() {")
    rt_emit_line(src, "    let old_p = __ficsh_rt_ht_ptr")
    rt_emit_line(src, "    let old_r = __ficsh_rt_ht_rec")
    rt_emit_line(src, "    let old_cap = __ficsh_rt_ht_cap")
    rt_emit_line(src, "    let new_cap = old_cap * 2")
    rt_emit_line(src, "    let rp = __ficsh_rt_mmap(new_cap * 8)")
    rt_emit_line(src, "    let rr = __ficsh_rt_mmap(new_cap * 4)")
    rt_emit_line(src, "    if rp == null || rr == null { return }")
    rt_emit_line(src, "    let np = rp as *u64")
    rt_emit_line(src, "    let nr = rr as *i32")
    rt_emit_line(src, "    let nmask = new_cap - 1")
    rt_emit_line(src, "    var nused: i64 = 0")
    rt_emit_line(src, "    var i: i64 = 0")
    rt_emit_line(src, "    while i < old_cap {")
    rt_emit_line(src, "        let p = old_p[i]")
    rt_emit_line(src, "        if p != (0 as u64) {")
    rt_emit_line(src, "            let x = (p >> 4) ^ (p >> 17)")
    rt_emit_line(src, "            var sl = ((x * (2654435761 as u64)) as i64) & nmask")
    rt_emit_line(src, "            while np[sl] != (0 as u64) { sl = (sl + 1) & nmask }")
    rt_emit_line(src, "            np[sl] = p; nr[sl] = old_r[i]; nused += 1")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        i += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    if __ficsh_rt_ht_mmap != 0 { __ficsh_rt_munmap(old_p as *u8, old_cap * 8); __ficsh_rt_munmap(old_r as *u8, old_cap * 4) }")
    rt_emit_line(src, "    __ficsh_rt_ht_ptr = np; __ficsh_rt_ht_rec = nr; __ficsh_rt_ht_cap = new_cap; __ficsh_rt_ht_mask = nmask; __ficsh_rt_ht_used = nused; __ficsh_rt_ht_mmap = 1")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_on_alloc_locked(p: u64, asz: i64, raw_line: i64, dom: u32, held: bool) {")
    rt_emit_line(src, "    let pre_init = (raw_line & 1073741824) != 0")
    rt_emit_line(src, "    let line = raw_line & 1073741823")
    rt_emit_line(src, "    __ficsh_rt_strict_init()")
    rt_emit_line(src, "    if __ficsh_rt_ht_used * 10 >= __ficsh_rt_ht_cap * 7 { __ficsh_rt_strict_ht_grow() }")
    rt_emit_line(src, "    if __ficsh_rt_rec_cnt >= __ficsh_rt_rec_cap { __ficsh_rt_rec_grow() }")
    rt_emit_line(src, "    var lo = p")
    rt_emit_line(src, "    if lo > 4096 { lo = lo - 4096 }")
    rt_emit_line(src, "    let hi = p + (asz as u64) + 4096")
    rt_emit_line(src, "    if __ficsh_rt_max_addr == (0 as u64) {")
    rt_emit_line(src, "        atomic_store_ord(&__ficsh_rt_min_addr, lo, 2)")
    rt_emit_line(src, "        atomic_store_ord(&__ficsh_rt_max_addr, hi, 2)")
    rt_emit_line(src, "    } else {")
    rt_emit_line(src, "        if lo < __ficsh_rt_min_addr { atomic_store_ord(&__ficsh_rt_min_addr, lo, 2) }")
    rt_emit_line(src, "        if hi > __ficsh_rt_max_addr { atomic_store_ord(&__ficsh_rt_max_addr, hi, 2) }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    let htp = __ficsh_rt_ht_ptr")
    rt_emit_line(src, "    let htr = __ficsh_rt_ht_rec")
    rt_emit_line(src, "    let rec = __ficsh_rt_rec")
    rt_emit_line(src, "    let mask = __ficsh_rt_ht_mask")
    rt_emit_line(src, "    let cap = __ficsh_rt_ht_cap")
    rt_emit_line(src, "    let x = (p >> 4) ^ (p >> 17)")
    rt_emit_line(src, "    var slot = ((x * (2654435761 as u64)) as i64) & mask")
    rt_emit_line(src, "    var probes: i64 = 0")
    rt_emit_line(src, "    while probes < cap {")
    rt_emit_line(src, "        let cur = htp[slot]")
    rt_emit_line(src, "        if cur == (0 as u64) || cur == p {")
    rt_emit_line(src, "            var ri: i64 = htr[slot] as i64")
    rt_emit_line(src, "            var was_alive: bool = false")
    rt_emit_line(src, "            if cur == (0 as u64) {")
    rt_emit_line(src, "                ri = __ficsh_rt_rec_cnt")
    rt_emit_line(src, "                if ri >= __ficsh_rt_rec_cap { ri = ri & (__ficsh_rt_rec_cap - 1) }")
    rt_emit_line(src, "                __ficsh_rt_rec_cnt += 1")
    rt_emit_line(src, "                htp[slot] = p")
    rt_emit_line(src, "                htr[slot] = ri as i32")
    rt_emit_line(src, "                __ficsh_rt_ht_used += 1")
    rt_emit_line(src, "            } else if rec[ri].st == (1 as i32) {")
    rt_emit_line(src, "                was_alive = true")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "            let r = &rec[ri]")
    rt_emit_line(src, "            var eff_sz = asz")
    rt_emit_line(src, "            if was_alive && eff_sz == 0 && r.sz > 0 { eff_sz = r.sz }")
    rt_emit_line(src, "            let pf_had = (r.st == (1 as i32) || r.st == (2 as i32))")
    rt_emit_line(src, "            let pf_same = pf_had && r.ptr == p && r.sz == eff_sz")
    rt_emit_line(src, "            if pf_had && !pf_same { __ficsh_rt_pf_rec(r, false) }")
    rt_emit_line(src, "            r.ptr = p; r.sz = eff_sz; r.line = line as i32; r.fline = 0 as i32; r.st = 1 as i32")
    rt_emit_line(src, "            if !pf_same { __ficsh_rt_pf_rec(r, true) }")
    rt_emit_line(src, "            if !was_alive {")
    rt_emit_line(src, "                r.dom = dom; r.reg = 0 as u64")
    rt_emit_line(src, "                if pre_init || eff_sz <= 0 {")
    rt_emit_line(src, "                    r.init_all = 1 as i32; r.init_any = 1 as i32; r.init_bm = ~(0 as u64); r.init_ext = null as *u8")
    rt_emit_line(src, "                    __ficsh_rt_bibop_mark_init(p)")
    rt_emit_line(src, "                } else {")
    rt_emit_line(src, "                    r.init_all = 0 as i32; r.init_any = 0 as i32; r.init_bm = 0 as u64; r.init_ext = null as *u8")
    rt_emit_line(src, "                }")
    rt_emit_line(src, "            } else if dom != (0 as u32) {")
    rt_emit_line(src, "                r.dom = dom")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "            if eff_sz > 0 { __ficsh_rt_lc[(((p >> 9) ^ (p >> 15)) as i64) & 63] = ri as i32 }")
    rt_emit_line(src, "            if !held && eff_sz > 0 && r.init_all != (0 as i32) { __ficsh_rt_mru_put(p, p, eff_sz as u64) }")
    rt_emit_line(src, "            if !was_alive { __ficsh_rt_live_cnt += 1 }")
    rt_emit_line(src, "            return")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        slot = (slot + 1) & mask")
    rt_emit_line(src, "        probes += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_on_alloc(ptr: *u8, sz: i64, line: i64, dom: i64) {")
    rt_emit_line(src, "    if sz < 0 || sz > 281474976710656 { __ficsh_rt_trap(8, line & 1073741823); return }")
    rt_emit_line(src, "    let p = ptr as u64")
    rt_emit_line(src, "    if p == (0 as u64) { return }")
    rt_emit_line(src, "    let asz = sz")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "    __ficsh_rt_on_alloc_locked(p, asz, line, dom as u32, held)")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    if g_mem_mode >= 4 {
        rt_emit_line(src, "    __ficsh_rt_tsan_clear_range(ptr, asz)")
    }
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_on_free(ptr: *u8, line: i64, dom: i64) {")
    rt_emit_line(src, "    let p = ptr as u64")
    rt_emit_line(src, "    if p == (0 as u64) { return }")
    rt_emit_line(src, "    let d32 = dom as u32")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "    if !held { __ficsh_rt_mru_clear_st() }")
    rt_emit_line(src, "    let htp = __ficsh_rt_ht_ptr")
    rt_emit_line(src, "    if htp == null { __ficsh_rt_lock_rel(held); __ficsh_rt_trap(4, line); return }")
    rt_emit_line(src, "    let htr = __ficsh_rt_ht_rec")
    rt_emit_line(src, "    let rec = __ficsh_rt_rec")
    rt_emit_line(src, "    let mask = __ficsh_rt_ht_mask")
    rt_emit_line(src, "    let cap = __ficsh_rt_ht_cap")
    rt_emit_line(src, "    let x = (p >> 4) ^ (p >> 17)")
    rt_emit_line(src, "    var slot = ((x * (2654435761 as u64)) as i64) & mask")
    rt_emit_line(src, "    var probes: i64 = 0")
    rt_emit_line(src, "    while probes < cap {")
    rt_emit_line(src, "        let cur = htp[slot]")
    rt_emit_line(src, "        if cur == (0 as u64) { break }")
    rt_emit_line(src, "        if cur == p {")
    rt_emit_line(src, "            let ri: i64 = htr[slot] as i64")
    rt_emit_line(src, "            let r = &rec[ri]")
    rt_emit_line(src, "            if r.st == (2 as i32) || r.st == (3 as i32) { let fl = r.fline as i64; __ficsh_rt_lock_rel(held); __ficsh_rt_trap_dfree(line, fl); return }")
    rt_emit_line(src, "            if d32 != (0 as u32) && r.dom != (0 as u32) && r.dom != d32 { __ficsh_rt_lock_rel(held); __ficsh_rt_trap(10, line); return }")
    rt_emit_line(src, "            let psz = r.sz")
    rt_emit_line(src, "            if psz > 32752 { r.st = 3 as i32; __ficsh_rt_pf_rec(r, false) } else { r.st = 2 as i32 }")
    rt_emit_line(src, "            r.fline = line as i32; __ficsh_rt_live_cnt -= 1")
    rt_emit_line(src, "            __ficsh_rt_lock_rel(held)")
    if g_mem_mode >= 4 {
        rt_emit_line(src, "            __ficsh_rt_tsan_mark_free(ptr, psz, line)")
    }
    rt_emit_line(src, "            if d32 == (0 as u32) && psz > 32752 { return }")
    rt_emit_line(src, "            var plim = psz")
    rt_emit_line(src, "            if plim > 4096 { plim = 4096 }")
    rt_emit_line(src, "            let pw = ptr as *u64")
    rt_emit_line(src, "            let wcnt = plim >> 3")
    rt_emit_line(src, "            var wi: i64 = 0")
    rt_emit_line(src, "            while wi < wcnt { pw[wi] = 0xDDDDDDDDDDDDDDDD as u64; wi += 1 }")
    rt_emit_line(src, "            var pi = wcnt << 3")
    rt_emit_line(src, "            while pi < plim { ptr[pi] = 0xDD as u8; pi += 1 }")
    rt_emit_line(src, "            return")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        slot = (slot + 1) & mask")
    rt_emit_line(src, "        probes += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    // Slow-path interior pointer scan before generic invalid-free trap")
    rt_emit_line(src, "    var n_int = __ficsh_rt_rec_cnt")
    rt_emit_line(src, "    if n_int > __ficsh_rt_rec_cap { n_int = __ficsh_rt_rec_cap }")
    rt_emit_line(src, "    var ii: i64 = 0")
    rt_emit_line(src, "    while ii < n_int {")
    rt_emit_line(src, "        let ir = &rec[ii]")
    rt_emit_line(src, "        if ir.ptr != (0 as u64) && ir.sz > 0 && p > ir.ptr && p < ir.ptr + (ir.sz as u64) {")
    rt_emit_line(src, "            let off = (p - ir.ptr) as i64; let esz = ir.sz; let el = ir.line as i64")
    rt_emit_line(src, "            __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "            __ficsh_rt_trap_interior(line, off, esz, el)")
    rt_emit_line(src, "            return")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        ii += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "    __ficsh_rt_trap(4, line)")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_pre_realloc(ptr: *u8, line: i64, dom: i64) {")
    rt_emit_line(src, "    let p = ptr as u64")
    rt_emit_line(src, "    if p == (0 as u64) { return }")
    rt_emit_line(src, "    let d32 = dom as u32")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "    let htp = __ficsh_rt_ht_ptr")
    rt_emit_line(src, "    if htp == null { __ficsh_rt_lock_rel(held); __ficsh_rt_trap(4, line); return }")
    rt_emit_line(src, "    let htr = __ficsh_rt_ht_rec")
    rt_emit_line(src, "    let rec = __ficsh_rt_rec")
    rt_emit_line(src, "    let mask = __ficsh_rt_ht_mask")
    rt_emit_line(src, "    let cap = __ficsh_rt_ht_cap")
    rt_emit_line(src, "    let x = (p >> 4) ^ (p >> 17)")
    rt_emit_line(src, "    var slot = ((x * (2654435761 as u64)) as i64) & mask")
    rt_emit_line(src, "    var probes: i64 = 0")
    rt_emit_line(src, "    while probes < cap {")
    rt_emit_line(src, "        let cur = htp[slot]")
    rt_emit_line(src, "        if cur == (0 as u64) { break }")
    rt_emit_line(src, "        if cur == p {")
    rt_emit_line(src, "            let ri: i64 = htr[slot] as i64")
    rt_emit_line(src, "            let r = &rec[ri]")
    rt_emit_line(src, "            if r.st == (2 as i32) || r.st == (3 as i32) { let fl = r.fline as i64; __ficsh_rt_lock_rel(held); __ficsh_rt_trap_dfree(line, fl); return }")
    rt_emit_line(src, "            if d32 != (0 as u32) && r.dom != (0 as u32) && r.dom != d32 { __ficsh_rt_lock_rel(held); __ficsh_rt_trap(10, line); return }")
    rt_emit_line(src, "            __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "            return")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        slot = (slot + 1) & mask")
    rt_emit_line(src, "        probes += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    // Slow-path interior pointer scan before generic invalid-free trap")
    rt_emit_line(src, "    var n_int = __ficsh_rt_rec_cnt")
    rt_emit_line(src, "    if n_int > __ficsh_rt_rec_cap { n_int = __ficsh_rt_rec_cap }")
    rt_emit_line(src, "    var ii: i64 = 0")
    rt_emit_line(src, "    while ii < n_int {")
    rt_emit_line(src, "        let ir = &rec[ii]")
    rt_emit_line(src, "        if ir.ptr != (0 as u64) && ir.sz > 0 && p > ir.ptr && p < ir.ptr + (ir.sz as u64) {")
    rt_emit_line(src, "            let off = (p - ir.ptr) as i64; let esz = ir.sz; let el = ir.line as i64")
    rt_emit_line(src, "            __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "            __ficsh_rt_trap_interior(line, off, esz, el)")
    rt_emit_line(src, "            return")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        ii += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "    __ficsh_rt_trap(4, line)")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_on_realloc(old_ptr: *u8, new_ptr: *u8, sz: i64, line: i64, dom: i64) {")
    rt_emit_line(src, "    if new_ptr == null { return }")
    rt_emit_line(src, "    let op = old_ptr as u64")
    rt_emit_line(src, "    let np = new_ptr as u64")
    rt_emit_line(src, "    var asz = sz")
    rt_emit_line(src, "    if asz < 0 { asz = 0 }")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "    if !held { __ficsh_rt_mru_clear_st() }")
    rt_emit_line(src, "    let htp = __ficsh_rt_ht_ptr")
    rt_emit_line(src, "    if htp != null && op != (0 as u64) && op != np {")
    rt_emit_line(src, "        let htr = __ficsh_rt_ht_rec")
    rt_emit_line(src, "        let rec = __ficsh_rt_rec")
    rt_emit_line(src, "        let mask = __ficsh_rt_ht_mask")
    rt_emit_line(src, "        let cap = __ficsh_rt_ht_cap")
    rt_emit_line(src, "        let x = (op >> 4) ^ (op >> 17)")
    rt_emit_line(src, "        var slot = ((x * (2654435761 as u64)) as i64) & mask")
    rt_emit_line(src, "        var probes: i64 = 0")
    rt_emit_line(src, "        while probes < cap {")
    rt_emit_line(src, "            let cur = htp[slot]")
    rt_emit_line(src, "            if cur == (0 as u64) { break }")
    rt_emit_line(src, "            if cur == op {")
    rt_emit_line(src, "                let ri: i64 = htr[slot] as i64")
    rt_emit_line(src, "                let r = &rec[ri]")
    rt_emit_line(src, "                if r.st == (1 as i32) { if r.sz > 32752 { r.st = 3 as i32; __ficsh_rt_pf_rec(r, false) } else { r.st = 2 as i32 }; r.fline = line as i32; __ficsh_rt_live_cnt -= 1 }")
    rt_emit_line(src, "                break")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "            slot = (slot + 1) & mask")
    rt_emit_line(src, "            probes += 1")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_on_alloc_locked(np, asz, line, dom as u32, held)")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    if g_mem_mode >= 4 {
        rt_emit_line(src, "    __ficsh_rt_tsan_clear_range(new_ptr, asz)")
    }
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_on_exit(code: i64) -> i64 {")
    rt_emit_line(src, "    var rc = __ficsh_rt_res_check_exit(code)")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "    if __ficsh_rt_live_cnt <= 0 || __ficsh_rt_rec == null { __ficsh_rt_lock_rel(held); return rc }")
    rt_emit_line(src, "    __ficsh_rt_ecstr(\"ficsh runtime memory leak report: \")")
    rt_emit_line(src, "    __ficsh_rt_ei64(__ficsh_rt_live_cnt)")
    rt_emit_line(src, "    __ficsh_rt_ecstr(\" unfreed allocation(s):\\n\")")
    rt_emit_line(src, "    let rec = __ficsh_rt_rec")
    rt_emit_line(src, "    var n = __ficsh_rt_rec_cnt")
    rt_emit_line(src, "    if n > __ficsh_rt_rec_cap { n = __ficsh_rt_rec_cap }")
    rt_emit_line(src, "    var shown: i64 = 0")
    rt_emit_line(src, "    var i: i64 = 0")
    rt_emit_line(src, "    while i < n && shown < 16 {")
    rt_emit_line(src, "        let r = &rec[i]")
    rt_emit_line(src, "        if r.st == (1 as i32) {")
    rt_emit_line(src, "            __ficsh_rt_ecstr(\"  - leaked \")")
    rt_emit_line(src, "            __ficsh_rt_ei64(r.sz)")
    rt_emit_line(src, "            __ficsh_rt_ecstr(\" bytes allocated at line \")")
    rt_emit_line(src, "            __ficsh_rt_ei64(r.line as i64)")
    rt_emit_line(src, "            __ficsh_rt_ecstr(\"\\n\")")
    rt_emit_line(src, "            shown += 1")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        i += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "    if rc == 0 { return 134 }")
    rt_emit_line(src, "    return rc")
    rt_emit_line(src, "}")
}

fn mem_rt_emit_strict_checks(src: *Buf) {

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_check_access_locked(p: u64, raw_asz: i64, line: i64, held: bool, rng_rd: bool) -> i64 {")
    rt_emit_line(src, "    var is_wr: bool = false")
    rt_emit_line(src, "    var asz = raw_asz")
    rt_emit_line(src, "    if asz < 0 { is_wr = true; asz = -asz }")
    rt_emit_line(src, "    let htp = __ficsh_rt_ht_ptr")
    rt_emit_line(src, "    if htp == null { return 0 }")
    rt_emit_line(src, "    let htr = __ficsh_rt_ht_rec")
    rt_emit_line(src, "    let rec = __ficsh_rt_rec")
    rt_emit_line(src, "    let lci = (((p >> 9) ^ (p >> 15)) as i64) & 63")
    rt_emit_line(src, "    let cri = __ficsh_rt_lc[lci] as i64")
    rt_emit_line(src, "    if cri >= 0 && cri < __ficsh_rt_rec_cnt && cri < __ficsh_rt_rec_cap {")
    rt_emit_line(src, "        let cr = &rec[cri]")
    rt_emit_line(src, "        let pe = p + (asz as u64)")
    rt_emit_line(src, "        if cr.st == (1 as i32) && cr.sz > 0 && pe >= p && p >= cr.ptr && pe <= cr.ptr + (cr.sz as u64) {")
    rt_emit_line(src, "            let off = (p - cr.ptr) as i64")
    rt_emit_line(src, "            if is_wr { __ficsh_rt_ent_mark_init(cr, off, asz) }")
    rt_emit_line(src, "            else if rng_rd { if cr.init_all == (0 as i32) && cr.init_any == (0 as i32) { return 11 } }")
    rt_emit_line(src, "            else if !__ficsh_rt_ent_check_init(cr, off, asz) { return 11 }")
    rt_emit_line(src, "            if !held && cr.init_all != (0 as i32) { __ficsh_rt_mru_put(p, cr.ptr, cr.sz as u64) }")
    rt_emit_line(src, "            return 0")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    let mask = __ficsh_rt_ht_mask")
    rt_emit_line(src, "    let cap = __ficsh_rt_ht_cap")
    rt_emit_line(src, "    let x = (p >> 4) ^ (p >> 17)")
    rt_emit_line(src, "    var slot = ((x * (2654435761 as u64)) as i64) & mask")
    rt_emit_line(src, "    var saw_freed: bool = false")
    rt_emit_line(src, "    var pr: i64 = 0")
    rt_emit_line(src, "    while pr < cap {")
    rt_emit_line(src, "        let cur = htp[slot]")
    rt_emit_line(src, "        if cur == (0 as u64) { break }")
    rt_emit_line(src, "        if cur == p {")
    rt_emit_line(src, "            let ri: i64 = htr[slot] as i64")
    rt_emit_line(src, "            let r = &rec[ri]")
    rt_emit_line(src, "            if r.st == (2 as i32) { saw_freed = true; break }")
    rt_emit_line(src, "            if r.st == (3 as i32) { break }")
    rt_emit_line(src, "            let rsz = r.sz")
    rt_emit_line(src, "            if rsz > 0 && asz > rsz { return 6 }")
    rt_emit_line(src, "            if is_wr { __ficsh_rt_ent_mark_init(r, 0, asz) }")
    rt_emit_line(src, "            else if rng_rd { if r.init_all == (0 as i32) && r.init_any == (0 as i32) { return 11 } }")
    rt_emit_line(src, "            else if !__ficsh_rt_ent_check_init(r, 0, asz) { return 11 }")
    rt_emit_line(src, "            if r.st == (1 as i32) && rsz > 0 { __ficsh_rt_lc[lci] = ri as i32 }")
    rt_emit_line(src, "            if !held && r.st == (1 as i32) && rsz > 0 && r.init_all != (0 as i32) { __ficsh_rt_mru_put(p, p, rsz as u64) }")
    rt_emit_line(src, "            return 0")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        slot = (slot + 1) & mask")
    rt_emit_line(src, "        pr += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    var n = __ficsh_rt_rec_cnt")
    rt_emit_line(src, "    if n > __ficsh_rt_rec_cap { n = __ficsh_rt_rec_cap }")
    rt_emit_line(src, "    var i: i64 = 0")
    rt_emit_line(src, "    var saw_oob: bool = false")
    rt_emit_line(src, "    while i < n {")
    rt_emit_line(src, "        let r = &rec[i]")
    rt_emit_line(src, "        let base = r.ptr")
    rt_emit_line(src, "        let rsz = r.sz")
    rt_emit_line(src, "        let st = r.st")
    rt_emit_line(src, "        if rsz > 0 && p >= base && p < base + (rsz as u64) {")
    rt_emit_line(src, "            if st == (1 as i32) {")
    rt_emit_line(src, "                let pe2 = p + (asz as u64)")
    rt_emit_line(src, "                if rsz > 0 && (pe2 < p || pe2 > base + (rsz as u64)) { return 6 }")
    rt_emit_line(src, "                let off2 = (p - base) as i64")
    rt_emit_line(src, "                if is_wr { __ficsh_rt_ent_mark_init(r, off2, asz) }")
    rt_emit_line(src, "                else if rng_rd { if r.init_all == (0 as i32) && r.init_any == (0 as i32) { return 11 } }")
    rt_emit_line(src, "                else if !__ficsh_rt_ent_check_init(r, off2, asz) { return 11 }")
    rt_emit_line(src, "                if rsz > 0 { __ficsh_rt_lc[lci] = i as i32 }")
    rt_emit_line(src, "                if !held && rsz > 0 && r.init_all != (0 as i32) { __ficsh_rt_mru_put(p, base, rsz as u64) }")
    rt_emit_line(src, "                return 0")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "            if st == (2 as i32) { saw_freed = true }")
    rt_emit_line(src, "        } else if st == (1 as i32) && rsz > 0 && p >= base + (rsz as u64) && p < base + (rsz as u64) + 256 {")
    rt_emit_line(src, "            saw_oob = true")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        i += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    if saw_freed { return 5 }")
    rt_emit_line(src, "    if saw_oob   { return 6 }")
    // Slab-ownership OOB check: catches arbitrarily large jumps (>256B!) landing inside any heap slab
    rt_emit_line(src, "    var sl_i: i64 = 0")
    rt_emit_line(src, "    while sl_i < __ficsh_rt_slab_cnt {")
    rt_emit_line(src, "        if p >= __ficsh_rt_slab_lo[sl_i] && p < __ficsh_rt_slab_hi[sl_i] { return 6 }")
    rt_emit_line(src, "        sl_i += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    if __ficsh_rt_is_bibop(p & (~(65535 as u64))) { return 6 }")
    rt_emit_line(src, "    return 0")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_check_access(ptr: *u8, asz: i64, line: i64) {")
    rt_emit_line(src, "    let p = ptr as u64")
    rt_emit_line(src, "    let mx = atomic_load_ord(&__ficsh_rt_max_addr, 1)")
    rt_emit_line(src, "    if mx == (0 as u64) || p >= mx || p < atomic_load_ord(&__ficsh_rt_min_addr, 1) { return }")
    rt_emit_line(src, "    if !__ficsh_rt_pf_maybe(p) { return }")
    rt_emit_line(src, "    let slab = p & (~(65535 as u64))")
    rt_emit_line(src, "    if __ficsh_rt_is_bibop(slab) {")
    rt_emit_line(src, "        let bh = slab as *u64")
    rt_emit_line(src, "        let bsz = bh[1]; let doff = bh[2]; let scnt = bh[3]; let recip = bh[5]")
    rt_emit_line(src, "        if recip != (0 as u64) {")
    rt_emit_line(src, "            if p < slab + doff { __ficsh_rt_trap(6, line); return }")
    rt_emit_line(src, "            let idx = ((p - (slab + doff)) * recip) >> (32 as u64)")
    rt_emit_line(src, "            if idx >= scnt { __ficsh_rt_trap(6, line); return }")
    rt_emit_line(src, "            let meta = atomic_load_ord((slab + (64 as u64) + idx * (8 as u64)) as *u64, 1)")
    rt_emit_line(src, "            let mst = (meta >> (32 as u64)) & (255 as u64)")
    rt_emit_line(src, "            if mst == (2 as u64) { __ficsh_rt_trap(5, line); return }")
    rt_emit_line(src, "            if mst == (0 as u64) { __ficsh_rt_trap(6, line); return }")
    rt_emit_line(src, "            let req_sz = meta & (4294967295 as u64)")
    rt_emit_line(src, "            let ubase = slab + doff + idx * bsz + (16 as u64)")
    rt_emit_line(src, "            var acc_n = asz")
    rt_emit_line(src, "            if acc_n < 0 { acc_n = -acc_n }")
    rt_emit_line(src, "            if p < ubase { __ficsh_rt_trap(6, line); return }")
    rt_emit_line(src, "            let off_u = p - ubase")
    rt_emit_line(src, "            if off_u + (acc_n as u64) < off_u || off_u + (acc_n as u64) > req_sz { __ficsh_rt_trap(6, line); return }")
    rt_emit_line(src, "            if ((meta >> (40 as u64)) & (255 as u64)) != (0 as u64) {")
    rt_emit_line(src, "                if atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 { __ficsh_rt_mru_put(p, ubase, req_sz) }")
    rt_emit_line(src, "                return")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "    let trap_k = __ficsh_rt_check_access_locked(p, asz, line, held, false)")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "    if trap_k != 0 { __ficsh_rt_trap(trap_k, line) }")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_check_prov_locked(bp: u64, dp: u64, raw_asz: i64, line: i64, held: bool) -> i64 {")
    rt_emit_line(src, "    if bp == (0 as u64) { return __ficsh_rt_check_access_locked(dp, raw_asz, line, held, false) }")
    rt_emit_line(src, "    var is_wr: bool = false")
    rt_emit_line(src, "    var asz = raw_asz")
    rt_emit_line(src, "    if asz < 0 { is_wr = true; asz = -asz }")
    // Check registered stack objects first (exact [lo, hi) bounds on unproven LeaLocal arithmetic)
    rt_emit_line(src, "    if __ficsh_rt_stk_active > 0 {")
    rt_emit_line(src, "        let sh = ((bp >> (20 as u64)) as i64) & 31")
    rt_emit_line(src, "        let base_s = sh * 32")
    rt_emit_line(src, "        var si = (__ficsh_rt_stk_top[sh] as i64) - 1")
    rt_emit_line(src, "        while si >= 0 {")
    rt_emit_line(src, "            let slo = __ficsh_rt_stk_lo[base_s + si]")
    rt_emit_line(src, "            let shi = __ficsh_rt_stk_hi[base_s + si]")
    rt_emit_line(src, "            if bp >= slo && bp < shi {")
    rt_emit_line(src, "                let dpe = dp + (asz as u64)")
    rt_emit_line(src, "                if dp < slo || dpe < dp || dpe > shi { return 17 }")
    rt_emit_line(src, "                return 0")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "            si -= 1")
    rt_emit_line(src, "        }")
    // Not a registered stack object. If neither pointer is on a tracked page there is no record to find:
    // skip the hash probe and the scan of every record (an unregistered local on a thread stack).
    rt_emit_line(src, "        if !__ficsh_rt_pf_maybe(bp) && !__ficsh_rt_pf_maybe(dp) { return 0 }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    let htp = __ficsh_rt_ht_ptr")
    rt_emit_line(src, "    if htp == null { return 0 }")
    rt_emit_line(src, "    let htr = __ficsh_rt_ht_rec")
    rt_emit_line(src, "    let rec = __ficsh_rt_rec")
    rt_emit_line(src, "    let mask = __ficsh_rt_ht_mask")
    rt_emit_line(src, "    let cap = __ficsh_rt_ht_cap")
    // Fast O(1) base-pointer hash lookup first
    rt_emit_line(src, "    let x = (bp >> 4) ^ (bp >> 17)")
    rt_emit_line(src, "    var slot = ((x * (2654435761 as u64)) as i64) & mask")
    rt_emit_line(src, "    var saw_freed: bool = false")
    rt_emit_line(src, "    var pr: i64 = 0")
    rt_emit_line(src, "    while pr < cap {")
    rt_emit_line(src, "        let cur = htp[slot]")
    rt_emit_line(src, "        if cur == (0 as u64) { break }")
    rt_emit_line(src, "        if cur == bp {")
    rt_emit_line(src, "            let ri: i64 = htr[slot] as i64")
    rt_emit_line(src, "            let r = &rec[ri]")
    rt_emit_line(src, "            if r.st == (2 as i32) { saw_freed = true; break }")
    rt_emit_line(src, "            if r.st == (3 as i32) { break }")
    rt_emit_line(src, "            let rsz = r.sz")
    if g_mem_mode == 2 {
        rt_emit_line(src, "            if rsz > 0 && (dp < bp || dp + (asz as u64) < dp || dp + (asz as u64) > bp + (rsz as u64)) { return 6 }")
    } else {
        rt_emit_line(src, "            if rsz > 0 && (dp < bp || dp + (asz as u64) < dp || dp + (asz as u64) > bp + (rsz as u64)) { return 7 }")
    }
    rt_emit_line(src, "            let off = (dp - bp) as i64")
    rt_emit_line(src, "            if is_wr { __ficsh_rt_ent_mark_init(r, off, asz) }")
    rt_emit_line(src, "            else if !__ficsh_rt_ent_check_init(r, off, asz) { return 11 }")
    rt_emit_line(src, "            if !held && r.st == (1 as i32) && rsz > 0 && r.init_all != (0 as i32) { __ficsh_rt_mru_put(bp, bp, rsz as u64) }")
    rt_emit_line(src, "            return 0")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        slot = (slot + 1) & mask")
    rt_emit_line(src, "        pr += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    var n = __ficsh_rt_rec_cnt")
    rt_emit_line(src, "    if n > __ficsh_rt_rec_cap { n = __ficsh_rt_rec_cap }")
    rt_emit_line(src, "    var i: i64 = 0")
    rt_emit_line(src, "    while i < n {")
    rt_emit_line(src, "        let r = &rec[i]")
    rt_emit_line(src, "        let ab = r.ptr")
    rt_emit_line(src, "        let rsz = r.sz")
    rt_emit_line(src, "        if rsz > 0 && bp >= ab && bp < ab + (rsz as u64) {")
    rt_emit_line(src, "            if r.st == (1 as i32) {")
    if g_mem_mode == 2 {
        rt_emit_line(src, "                if rsz > 0 && (dp < ab || dp + (asz as u64) < dp || dp + (asz as u64) > ab + (rsz as u64)) { return 6 }")
    } else {
        rt_emit_line(src, "                if rsz > 0 && (dp < ab || dp + (asz as u64) < dp || dp + (asz as u64) > ab + (rsz as u64)) { return 7 }")
    }
    rt_emit_line(src, "                let off2 = (dp - ab) as i64")
    rt_emit_line(src, "                if is_wr { __ficsh_rt_ent_mark_init(r, off2, asz) }")
    rt_emit_line(src, "                else if !__ficsh_rt_ent_check_init(r, off2, asz) { return 11 }")
    rt_emit_line(src, "                if !held && rsz > 0 && r.init_all != (0 as i32) { __ficsh_rt_mru_put(bp, ab, rsz as u64) }")
    rt_emit_line(src, "                return 0")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "            if r.st == (2 as i32) { saw_freed = true }")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        i += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    if saw_freed { return 5 }")
    rt_emit_line(src, "    return __ficsh_rt_check_access_locked(dp, raw_asz, line, held, false)")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_check_prov(base_p: *u8, der_p: *u8, asz: i64, line: i64) {")
    rt_emit_line(src, "    let mx = atomic_load_ord(&__ficsh_rt_max_addr, 1)")
    rt_emit_line(src, "    let stk_a = atomic_load_ord(&__ficsh_rt_stk_active, 1)")
    rt_emit_line(src, "    if mx == (0 as u64) && stk_a == 0 { return }")
    rt_emit_line(src, "    let bp = base_p as u64")
    rt_emit_line(src, "    let dp = der_p as u64")
    rt_emit_line(src, "    let mn = atomic_load_ord(&__ficsh_rt_min_addr, 1)")
    rt_emit_line(src, "    let bp_in = (mx != (0 as u64) && bp >= mn && bp < mx)")
    rt_emit_line(src, "    let dp_in = (mx != (0 as u64) && dp >= mn && dp < mx)")
    // With no registered stack object, an access whose base and target both lie on untracked pages needs
    // nothing. With one, the registry scan comes first (a registered array on a thread stack is the common
    // case and must not pay for the filter); __ficsh_rt_check_prov_locked asks the filter after a miss.
    rt_emit_line(src, "    if stk_a == 0 {")
    rt_emit_line(src, "        if !bp_in && !dp_in { return }")
    rt_emit_line(src, "        if !(bp_in && __ficsh_rt_pf_maybe(bp)) && !(dp_in && __ficsh_rt_pf_maybe(dp)) { return }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    if bp_in {")
    rt_emit_line(src, "        let bslab = bp & (~(65535 as u64))")
    rt_emit_line(src, "        if __ficsh_rt_is_bibop(bslab) {")
    rt_emit_line(src, "            let bh = bslab as *u64")
    rt_emit_line(src, "            let bsz = bh[1]; let doff = bh[2]; let scnt = bh[3]; let recip = bh[5]")
    rt_emit_line(src, "            if recip != (0 as u64) {")
    if g_mem_mode == 2 {
        rt_emit_line(src, "                if bp < bslab + doff { __ficsh_rt_trap(6, line); return }")
    } else {
        rt_emit_line(src, "                if bp < bslab + doff { __ficsh_rt_trap(7, line); return }")
    }
    rt_emit_line(src, "                let idx = ((bp - (bslab + doff)) * recip) >> (32 as u64)")
    if g_mem_mode == 2 {
        rt_emit_line(src, "                if idx >= scnt { __ficsh_rt_trap(6, line); return }")
    } else {
        rt_emit_line(src, "                if idx >= scnt { __ficsh_rt_trap(7, line); return }")
    }
    rt_emit_line(src, "                let meta = atomic_load_ord((bslab + (64 as u64) + idx * (8 as u64)) as *u64, 1)")
    rt_emit_line(src, "                let mst = (meta >> (32 as u64)) & (255 as u64)")
    rt_emit_line(src, "                if mst == (2 as u64) { __ficsh_rt_trap(5, line); return }")
    if g_mem_mode == 2 {
        rt_emit_line(src, "                if mst == (0 as u64) { __ficsh_rt_trap(6, line); return }")
    } else {
        rt_emit_line(src, "                if mst == (0 as u64) { __ficsh_rt_trap(7, line); return }")
    }
    rt_emit_line(src, "                if mst == (1 as u64) {")
    rt_emit_line(src, "                    let req_sz = meta & (4294967295 as u64)")
    rt_emit_line(src, "                    let ubase = bslab + doff + idx * bsz + (16 as u64)")
    rt_emit_line(src, "                    var acc_n = asz")
    rt_emit_line(src, "                    if acc_n < 0 { acc_n = -acc_n }")
    rt_emit_line(src, "                    let dpe = dp + (acc_n as u64)")
    if g_mem_mode == 2 {
        rt_emit_line(src, "                    if dp < ubase || dpe < dp || dpe > ubase + req_sz { __ficsh_rt_trap(6, line); return }")
    } else {
        rt_emit_line(src, "                    if dp < ubase || dpe < dp || dpe > ubase + req_sz { __ficsh_rt_trap(7, line); return }")
    }
    rt_emit_line(src, "                    if acc_n == 0 || ((meta >> (40 as u64)) & (255 as u64)) != (0 as u64) {")
    rt_emit_line(src, "                        if ((meta >> (40 as u64)) & (255 as u64)) != (0 as u64) && atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 { __ficsh_rt_mru_put(bp, ubase, req_sz) }")
    rt_emit_line(src, "                        return")
    rt_emit_line(src, "                    }")
    rt_emit_line(src, "                }")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    if !bp_in && !dp_in {")
    rt_emit_line(src, "        // Stack-only check without O(N) heap record scan")
    rt_emit_line(src, "        let held_s = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "        var trap_s: i64 = 0")
    rt_emit_line(src, "        let sh = ((bp >> (20 as u64)) as i64) & 31")
    rt_emit_line(src, "        let base_s = sh * 32")
    rt_emit_line(src, "        var si = (__ficsh_rt_stk_top[sh] as i64) - 1")
    rt_emit_line(src, "        var acc_n = asz")
    rt_emit_line(src, "        if acc_n < 0 { acc_n = -acc_n }")
    rt_emit_line(src, "        while si >= 0 {")
    rt_emit_line(src, "            let slo = __ficsh_rt_stk_lo[base_s + si]")
    rt_emit_line(src, "            let shi = __ficsh_rt_stk_hi[base_s + si]")
    rt_emit_line(src, "            if bp >= slo && bp < shi {")
    rt_emit_line(src, "                let dpe = dp + (acc_n as u64)")
    rt_emit_line(src, "                if dp < slo || dpe < dp || dpe > shi { trap_s = 17 }")
    rt_emit_line(src, "                break")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "            si -= 1")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        __ficsh_rt_lock_rel(held_s)")
    rt_emit_line(src, "        if trap_s != 0 { __ficsh_rt_trap(trap_s, line) }")
    rt_emit_line(src, "        return")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "    let trap_k = __ficsh_rt_check_prov_locked(bp, dp, asz, line, held)")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "    if trap_k != 0 { __ficsh_rt_trap(trap_k, line) }")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_check_range(ptr: *u8, len: i64, flags: i64, line: i64) {")
    rt_emit_line(src, "    if len <= 0 { return }")
    rt_emit_line(src, "    let p = ptr as u64")
    rt_emit_line(src, "    if p == (0 as u64) { __ficsh_rt_trap(2, line); return }")
    rt_emit_line(src, "    let pe = p + (len as u64)")
    rt_emit_line(src, "    if pe < p { __ficsh_rt_trap(6, line); return }")
    rt_emit_line(src, "    if atomic_load_ord(&__ficsh_rt_stk_active, 1) > 0 {")
    rt_emit_line(src, "        let held_s = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "        let sh = ((p >> (20 as u64)) as i64) & 31")
    rt_emit_line(src, "        let base_s = sh * 32")
    rt_emit_line(src, "        var si = (__ficsh_rt_stk_top[sh] as i64) - 1")
    rt_emit_line(src, "        var stk_oob: bool = false")
    rt_emit_line(src, "        var stk_hit: bool = false")
    rt_emit_line(src, "        while si >= 0 {")
    rt_emit_line(src, "            let slo = __ficsh_rt_stk_lo[base_s + si]")
    rt_emit_line(src, "            let shi = __ficsh_rt_stk_hi[base_s + si]")
    rt_emit_line(src, "            if p >= slo && p < shi { stk_hit = true; if pe > shi { stk_oob = true }; break }")
    rt_emit_line(src, "            si -= 1")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        __ficsh_rt_lock_rel(held_s)")
    rt_emit_line(src, "        if stk_oob { __ficsh_rt_trap(17, line); return }")
    rt_emit_line(src, "        if stk_hit { return }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    let mx = atomic_load_ord(&__ficsh_rt_max_addr, 1)")
    rt_emit_line(src, "    if mx == (0 as u64) || p >= mx || p < atomic_load_ord(&__ficsh_rt_min_addr, 1) { return }")
    rt_emit_line(src, "    if !__ficsh_rt_pf_maybe(p) { return }")
    rt_emit_line(src, "    if atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 {")
    rt_emit_line(src, "        let ms = __ficsh_rt_mru_slot(p)")
    rt_emit_line(src, "        let msz = __ficsh_rt_mru_base[ms + 1]")
    rt_emit_line(src, "        if msz != (0 as u64) && p >= __ficsh_rt_mru_base[ms] && pe <= __ficsh_rt_mru_base[ms] + msz { return }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    let rslab = p & (~(65535 as u64))")
    rt_emit_line(src, "    if __ficsh_rt_is_bibop(rslab) {")
    rt_emit_line(src, "        let bh = rslab as *u64")
    rt_emit_line(src, "        let bsz = bh[1]; let doff = bh[2]; let scnt = bh[3]; let recip = bh[5]")
    rt_emit_line(src, "        if recip != (0 as u64) {")
    rt_emit_line(src, "            if p < rslab + doff { __ficsh_rt_trap(6, line); return }")
    rt_emit_line(src, "            let idx = ((p - (rslab + doff)) * recip) >> (32 as u64)")
    rt_emit_line(src, "            if idx >= scnt { __ficsh_rt_trap(6, line); return }")
    rt_emit_line(src, "            let meta = atomic_load_ord((rslab + (64 as u64) + idx * (8 as u64)) as *u64, 1)")
    rt_emit_line(src, "            let mst = (meta >> (32 as u64)) & (255 as u64)")
    rt_emit_line(src, "            if mst == (2 as u64) { __ficsh_rt_trap(5, line); return }")
    rt_emit_line(src, "            if mst == (0 as u64) { __ficsh_rt_trap(6, line); return }")
    rt_emit_line(src, "            let req_sz = meta & (4294967295 as u64)")
    rt_emit_line(src, "            let ubase = rslab + doff + idx * bsz + (16 as u64)")
    rt_emit_line(src, "            if p < ubase || pe > ubase + req_sz { __ficsh_rt_trap(6, line); return }")
    rt_emit_line(src, "            if ((meta >> (40 as u64)) & (255 as u64)) != (0 as u64) {")
    rt_emit_line(src, "                if atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 { __ficsh_rt_mru_put(p, ubase, req_sz) }")
    rt_emit_line(src, "                return")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    var raw_len = len")
    rt_emit_line(src, "    var rng_rd: bool = true")
    rt_emit_line(src, "    if (flags & 1) != 0 { raw_len = -len; rng_rd = false }")
    rt_emit_line(src, "    else if (flags & 2) != 0 { rng_rd = false }")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "    let trap_k = __ficsh_rt_check_access_locked(p, raw_len, line, held, rng_rd)")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "    if trap_k != 0 { __ficsh_rt_trap(trap_k, line) }")
    rt_emit_line(src, "}")
    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_try_range(ptr: *u8, len: i64, flags: i64) -> i64 {")
    rt_emit_line(src, "    if len <= 0 { return 1 }")
    rt_emit_line(src, "    let p = ptr as u64")
    rt_emit_line(src, "    if p < (65536 as u64) { return 0 }")
    rt_emit_line(src, "    let pe = p + (len as u64)")
    rt_emit_line(src, "    if pe < p { return 0 }")
    rt_emit_line(src, "    if atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 {")
    rt_emit_line(src, "        let ms = __ficsh_rt_mru_slot(p)")
    rt_emit_line(src, "        let msz = __ficsh_rt_mru_base[ms + 1]")
    rt_emit_line(src, "        if msz != (0 as u64) && p >= __ficsh_rt_mru_base[ms] && pe <= __ficsh_rt_mru_base[ms] + msz { return 1 }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    if atomic_load_ord(&__ficsh_rt_stk_active, 1) > 0 {")
    rt_emit_line(src, "        let held_s = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "        let sh = ((p >> (20 as u64)) as i64) & 31")
    rt_emit_line(src, "        let base_s = sh * 32")
    rt_emit_line(src, "        var si = (__ficsh_rt_stk_top[sh] as i64) - 1")
    rt_emit_line(src, "        var res_s: i64 = -1")
    rt_emit_line(src, "        while si >= 0 {")
    rt_emit_line(src, "            let slo = __ficsh_rt_stk_lo[base_s + si]")
    rt_emit_line(src, "            let shi = __ficsh_rt_stk_hi[base_s + si]")
    rt_emit_line(src, "            if p >= slo && p < shi { if pe <= shi { res_s = 1 } else { res_s = 0 }; break }")
    rt_emit_line(src, "            si -= 1")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        __ficsh_rt_lock_rel(held_s)")
    rt_emit_line(src, "        if res_s >= 0 { return res_s }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    let mx = atomic_load_ord(&__ficsh_rt_max_addr, 1)")
    rt_emit_line(src, "    if mx == (0 as u64) || p >= mx || p < atomic_load_ord(&__ficsh_rt_min_addr, 1) { return 1 }")
    rt_emit_line(src, "    if !__ficsh_rt_pf_maybe(p) { return 1 }")
    rt_emit_line(src, "    let rslab = p & (~(65535 as u64))")
    rt_emit_line(src, "    if __ficsh_rt_is_bibop(rslab) {")
    rt_emit_line(src, "        let bh = rslab as *u64")
    rt_emit_line(src, "        let bsz = bh[1]; let doff = bh[2]; let scnt = bh[3]; let recip = bh[5]")
    rt_emit_line(src, "        if recip != (0 as u64) {")
    rt_emit_line(src, "            if p < rslab + doff { return 0 }")
    rt_emit_line(src, "            let idx = ((p - (rslab + doff)) * recip) >> (32 as u64)")
    rt_emit_line(src, "            if idx >= scnt { return 0 }")
    rt_emit_line(src, "            let meta = atomic_load_ord((rslab + (64 as u64) + idx * (8 as u64)) as *u64, 1)")
    rt_emit_line(src, "            let mst = (meta >> (32 as u64)) & (255 as u64)")
    rt_emit_line(src, "            if mst != (1 as u64) { return 0 }")
    rt_emit_line(src, "            let req_sz = meta & (4294967295 as u64)")
    rt_emit_line(src, "            let ubase = rslab + doff + idx * bsz + (16 as u64)")
    rt_emit_line(src, "            if p < ubase || pe > ubase + req_sz { return 0 }")
    rt_emit_line(src, "            if ((meta >> (40 as u64)) & (255 as u64)) != (0 as u64) {")
    rt_emit_line(src, "                if atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 { __ficsh_rt_mru_put(p, ubase, req_sz) }")
    rt_emit_line(src, "                return 1")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    if (flags & 1) != 0 { return 0 }")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "    let trap_k = __ficsh_rt_check_access_locked(p, len, 0, held, false)")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "    if trap_k == 0 { return 1 }")
    rt_emit_line(src, "    return 0")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_mark_init(ptr: *u8, len: i64) {")
    rt_emit_line(src, "    let p = ptr as u64")
    rt_emit_line(src, "    let mx = atomic_load_ord(&__ficsh_rt_max_addr, 1)")
    rt_emit_line(src, "    if p == (0 as u64) || mx == (0 as u64) || p >= mx || p < atomic_load_ord(&__ficsh_rt_min_addr, 1) { return }")
    rt_emit_line(src, "    if !__ficsh_rt_pf_maybe(p) { return }")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "    let rec = __ficsh_rt_rec")
    rt_emit_line(src, "    if rec != null {")
    rt_emit_line(src, "        var n = __ficsh_rt_rec_cnt")
    rt_emit_line(src, "        if n > __ficsh_rt_rec_cap { n = __ficsh_rt_rec_cap }")
    rt_emit_line(src, "        var i: i64 = 0")
    rt_emit_line(src, "        while i < n {")
    rt_emit_line(src, "            let r = &rec[i]")
    rt_emit_line(src, "            if r.st == (1 as i32) && r.sz > 0 && p >= r.ptr && p < r.ptr + (r.sz as u64) {")
    rt_emit_line(src, "                __ficsh_rt_ent_mark_init(r, (p - r.ptr) as i64, len)")
    rt_emit_line(src, "                break")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "            i += 1")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_copy_init(dst: *u8, src_p: *u8, len: i64) {")
    rt_emit_line(src, "    if dst == null || src_p == null || len <= 0 { return }")
    rt_emit_line(src, "    let dp = dst as u64; let sp = src_p as u64")
    rt_emit_line(src, "    if !__ficsh_rt_pf_maybe(dp) || !__ficsh_rt_pf_maybe(sp) { return }")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "    let htp = __ficsh_rt_ht_ptr")
    rt_emit_line(src, "    if htp != null {")
    rt_emit_line(src, "        let htr = __ficsh_rt_ht_rec; let rec = __ficsh_rt_rec; let mask = __ficsh_rt_ht_mask; let cap = __ficsh_rt_ht_cap")
    rt_emit_line(src, "        var sri: i64 = -1; var dri: i64 = -1")
    rt_emit_line(src, "        var sl = ((((sp >> 4) ^ (sp >> 17)) * (2654435761 as u64)) as i64) & mask")
    rt_emit_line(src, "        var pr: i64 = 0")
    rt_emit_line(src, "        while pr < cap && htp[sl] != (0 as u64) { if htp[sl] == sp { sri = htr[sl] as i64; break }; sl = (sl + 1) & mask; pr += 1 }")
    rt_emit_line(src, "        sl = ((((dp >> 4) ^ (dp >> 17)) * (2654435761 as u64)) as i64) & mask")
    rt_emit_line(src, "        pr = 0")
    rt_emit_line(src, "        while pr < cap && htp[sl] != (0 as u64) { if htp[sl] == dp { dri = htr[sl] as i64; break }; sl = (sl + 1) & mask; pr += 1 }")
    rt_emit_line(src, "        if sri >= 0 && dri >= 0 {")
    rt_emit_line(src, "            let sr = &rec[sri]; let dr = &rec[dri]")
    rt_emit_line(src, "            if sr.init_all != (0 as i32) {")
    rt_emit_line(src, "                __ficsh_rt_ent_mark_init(dr, 0, len)")
    rt_emit_line(src, "            } else if sr.init_any != (0 as i32) {")
    rt_emit_line(src, "                var cn = len")
    rt_emit_line(src, "                if sr.sz > 0 && cn > sr.sz { cn = sr.sz }")
    rt_emit_line(src, "                if dr.sz > 0 && cn > dr.sz { cn = dr.sz }")
    rt_emit_line(src, "                if sr.sz > 64 && dr.sz > 64 && dr.sz <= 262144 && sr.init_ext != null {")
    rt_emit_line(src, "                    dr.init_any = 1 as i32")
    rt_emit_line(src, "                    var dext = dr.init_ext")
    rt_emit_line(src, "                    if dext == null { dext = __ficsh_rt_init_alloc_bytes((dr.sz + 7) >> 3); dr.init_ext = dext }")
    rt_emit_line(src, "                    if dext == null { dr.init_all = 1 as i32; __ficsh_rt_bibop_mark_init(dr.ptr) }")
    rt_emit_line(src, "                    else {")
    rt_emit_line(src, "                        let sext = sr.init_ext")
    rt_emit_line(src, "                        let full_b = cn >> 3")
    rt_emit_line(src, "                        var bi: i64 = 0")
    rt_emit_line(src, "                        while bi + 8 <= full_b { ((dext + bi) as *u64)[0] = ((sext + bi) as *u64)[0]; bi += 8 }")
    rt_emit_line(src, "                        while bi < full_b { dext[bi] = sext[bi]; bi += 1 }")
    rt_emit_line(src, "                        var k = full_b << 3")
    rt_emit_line(src, "                        while k < cn { if (sext[k >> 3] & ((1 as u8) << ((k & 7) as u8))) != (0 as u8) { dext[k >> 3] = (dext[k >> 3] | ((1 as u8) << ((k & 7) as u8))) as u8 }; k += 1 }")
    rt_emit_line(src, "                    }")
    rt_emit_line(src, "                } else {")
    rt_emit_line(src, "                    var k: i64 = 0")
    rt_emit_line(src, "                    while k < cn {")
    rt_emit_line(src, "                        if __ficsh_rt_ent_check_init(sr, k, 1) { __ficsh_rt_ent_mark_init(dr, k, 1) }")
    rt_emit_line(src, "                        k += 1")
    rt_emit_line(src, "                    }")
    rt_emit_line(src, "                }")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_prov_expose(ptr: *u8, line: i64) {")
    rt_emit_line(src, "    let p = ptr as u64")
    rt_emit_line(src, "    let mx = atomic_load_ord(&__ficsh_rt_max_addr, 1)")
    rt_emit_line(src, "    if p == (0 as u64) || mx == (0 as u64) || p >= mx || p < atomic_load_ord(&__ficsh_rt_min_addr, 1) { return }")
    rt_emit_line(src, "    if !__ficsh_rt_pf_maybe(p) { return }")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "    let rec = __ficsh_rt_rec")
    rt_emit_line(src, "    if rec != null {")
    rt_emit_line(src, "        var n = __ficsh_rt_rec_cnt")
    rt_emit_line(src, "        if n > __ficsh_rt_rec_cap { n = __ficsh_rt_rec_cap }")
    rt_emit_line(src, "        var i: i64 = 0")
    rt_emit_line(src, "        while i < n {")
    rt_emit_line(src, "            let r = &rec[i]")
    rt_emit_line(src, "            if r.st == (1 as i32) && r.sz > 0 && p >= r.ptr && p <= r.ptr + (r.sz as u64) {")
    rt_emit_line(src, "                let lo = r.ptr; let hi = r.ptr + (r.sz as u64)")
    rt_emit_line(src, "                var dup: bool = false")
    rt_emit_line(src, "                var ei: i64 = 0")
    rt_emit_line(src, "                while ei < __ficsh_rt_exp_cnt { if __ficsh_rt_exp_lo[ei] == lo && __ficsh_rt_exp_hi[ei] == hi { dup = true; break }; ei += 1 }")
    rt_emit_line(src, "                if !dup {")
    rt_emit_line(src, "                    let idx = __ficsh_rt_exp_cnt & 255")
    rt_emit_line(src, "                    __ficsh_rt_exp_lo[idx] = lo; __ficsh_rt_exp_hi[idx] = hi")
    rt_emit_line(src, "                    if __ficsh_rt_exp_cnt < 256 { __ficsh_rt_exp_cnt += 1 }")
    rt_emit_line(src, "                }")
    rt_emit_line(src, "                break")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "            i += 1")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_prov_from_int(ptr: *u8, line: i64) {")
    rt_emit_line(src, "    let p = ptr as u64")
    rt_emit_line(src, "    if p == (0 as u64) { return }")
    rt_emit_line(src, "    if p >= (4096 as u64) && p < (4194304 as u64) { __ficsh_rt_trap(12, line); return }")
    rt_emit_line(src, "    let mx = atomic_load_ord(&__ficsh_rt_max_addr, 1)")
    rt_emit_line(src, "    if mx == (0 as u64) || p >= mx || p < atomic_load_ord(&__ficsh_rt_min_addr, 1) { return }")
    rt_emit_line(src, "    if !__ficsh_rt_pf_maybe(p) { return }")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "    let rec = __ficsh_rt_rec")
    rt_emit_line(src, "    var trap_k: i64 = 0")
    rt_emit_line(src, "    if rec != null {")
    rt_emit_line(src, "        var n = __ficsh_rt_rec_cnt")
    rt_emit_line(src, "        if n > __ficsh_rt_rec_cap { n = __ficsh_rt_rec_cap }")
    rt_emit_line(src, "        var found_live: bool = false")
    rt_emit_line(src, "        var saw_freed: bool = false")
    rt_emit_line(src, "        var i: i64 = 0")
    rt_emit_line(src, "        while i < n {")
    rt_emit_line(src, "            let r = &rec[i]")
    rt_emit_line(src, "            if r.sz > 0 && p >= r.ptr && p < r.ptr + (r.sz as u64) {")
    rt_emit_line(src, "                if r.st == (1 as i32) {")
    rt_emit_line(src, "                    found_live = true")
    rt_emit_line(src, "                    var is_exp: bool = false")
    rt_emit_line(src, "                    var ei: i64 = 0")
    rt_emit_line(src, "                    while ei < __ficsh_rt_exp_cnt { if p >= __ficsh_rt_exp_lo[ei] && p < __ficsh_rt_exp_hi[ei] { is_exp = true; break }; ei += 1 }")
    rt_emit_line(src, "                    if !is_exp { trap_k = 12 }")
    rt_emit_line(src, "                    break")
    rt_emit_line(src, "                } else if r.st == (2 as i32) { saw_freed = true }")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "            i += 1")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        if !found_live {")
    rt_emit_line(src, "            if saw_freed { trap_k = 5 }")
    rt_emit_line(src, "            else {")
    rt_emit_line(src, "                var sl_i: i64 = 0")
    rt_emit_line(src, "                while sl_i < __ficsh_rt_slab_cnt {")
    rt_emit_line(src, "                    if p >= __ficsh_rt_slab_lo[sl_i] && p < __ficsh_rt_slab_hi[sl_i] { trap_k = 12; break }")
    rt_emit_line(src, "                    sl_i += 1")
    rt_emit_line(src, "                }")
    rt_emit_line(src, "                if trap_k == 0 && __ficsh_rt_is_bibop(p & (~(65535 as u64))) { trap_k = 12 }")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "    if trap_k != 0 { __ficsh_rt_trap(trap_k, line) }")
    rt_emit_line(src, "}")

    // Stack-object registry: 32 buckets of 32 [lo, hi) entries, bucket = (addr >> 20) & 31.
    // An object is recorded in every bucket its bytes touch, so a lookup keyed by any interior pointer finds it.
    // Each function epilogue removes its own objects by address range (never by count or by the epilogue's sp),
    // so a frame straddling a 1 MiB boundary, a push dropped for capacity, or another thread sharing a bucket
    // can never leave a stale entry behind or remove an entry that belongs to a different live frame.
    // The common case (one bucket, one thread) stays loop-free; the *_multi helpers handle the rest.
    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_stack_push_multi(lo: u64, hi: u64) {")
    rt_emit_line(src, "    let b0 = (lo >> (20 as u64)) as i64")
    rt_emit_line(src, "    var nb = (((hi - (1 as u64)) >> (20 as u64)) as i64) - b0 + 1")
    rt_emit_line(src, "    if nb > 32 { nb = 32 }")
    rt_emit_line(src, "    var added: i64 = 0")
    rt_emit_line(src, "    var k: i64 = 0")
    rt_emit_line(src, "    while k < nb {")
    rt_emit_line(src, "        let sh = (b0 + k) & 31")
    rt_emit_line(src, "        let top = __ficsh_rt_stk_top[sh] as i64")
    rt_emit_line(src, "        if top < 32 {")
    rt_emit_line(src, "            __ficsh_rt_stk_lo[sh * 32 + top] = lo")
    rt_emit_line(src, "            __ficsh_rt_stk_hi[sh * 32 + top] = hi")
    rt_emit_line(src, "            __ficsh_rt_stk_top[sh] = (top + 1) as i32")
    rt_emit_line(src, "            added += 1")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        k += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    if added > 0 { atomic_store_ord(&__ficsh_rt_stk_active, __ficsh_rt_stk_active + added, 2) }")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_stack_push(addr: *u8, sz: i64, line: i64) {")
    rt_emit_line(src, "    let lo = addr as u64")
    rt_emit_line(src, "    if lo == (0 as u64) || sz <= 0 { return }")
    rt_emit_line(src, "    let hi = lo + (sz as u64)")
    rt_emit_line(src, "    if hi < lo { return }")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "    if ((lo ^ (hi - (1 as u64))) >> (20 as u64)) == (0 as u64) {")
    rt_emit_line(src, "        let sh = ((lo >> (20 as u64)) as i64) & 31")
    rt_emit_line(src, "        let top = __ficsh_rt_stk_top[sh] as i64")
    rt_emit_line(src, "        if top < 32 {")
    rt_emit_line(src, "            __ficsh_rt_stk_lo[sh * 32 + top] = lo")
    rt_emit_line(src, "            __ficsh_rt_stk_hi[sh * 32 + top] = hi")
    rt_emit_line(src, "            __ficsh_rt_stk_top[sh] = (top + 1) as i32")
    rt_emit_line(src, "            atomic_store_ord(&__ficsh_rt_stk_active, __ficsh_rt_stk_active + 1, 2)")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "    } else {")
    rt_emit_line(src, "        __ficsh_rt_stack_push_multi(lo, hi)")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "}")

    // __ficsh_rt_stack_pop is called once per return with [lo, hi) = the box from the returning frame's lowest
    // registered object to its highest object end. The box lies inside that frame, so the entries starting in
    // it are exactly the ones this frame pushed: no other live frame of any thread can own one, and a push
    // dropped for capacity simply has no entry. With one thread they are the newest entries of each bucket;
    // once threads exist, other threads' entries may sit above or between them, so the bucket is compacted.
    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_stack_pop_multi(lo: u64, hi: u64, held: bool) {")
    rt_emit_line(src, "    let b0 = (lo >> (20 as u64)) as i64")
    rt_emit_line(src, "    var nb = (((hi - (1 as u64)) >> (20 as u64)) as i64) - b0 + 1")
    rt_emit_line(src, "    if nb > 32 { nb = 32 }")
    rt_emit_line(src, "    var removed: i64 = 0")
    rt_emit_line(src, "    var k: i64 = 0")
    rt_emit_line(src, "    while k < nb {")
    rt_emit_line(src, "        let sh = (b0 + k) & 31")
    rt_emit_line(src, "        let base_s = sh * 32")
    rt_emit_line(src, "        var top = __ficsh_rt_stk_top[sh] as i64")
    rt_emit_line(src, "        while top > 0 && __ficsh_rt_stk_lo[base_s + top - 1] >= lo && __ficsh_rt_stk_lo[base_s + top - 1] < hi {")
    rt_emit_line(src, "            top -= 1")
    rt_emit_line(src, "            removed += 1")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        if held {")
    rt_emit_line(src, "            var w: i64 = 0")
    rt_emit_line(src, "            var r: i64 = 0")
    rt_emit_line(src, "            while r < top {")
    rt_emit_line(src, "                let elo = __ficsh_rt_stk_lo[base_s + r]")
    rt_emit_line(src, "                if elo >= lo && elo < hi {")
    rt_emit_line(src, "                    removed += 1")
    rt_emit_line(src, "                } else {")
    rt_emit_line(src, "                    if w != r {")
    rt_emit_line(src, "                        __ficsh_rt_stk_lo[base_s + w] = elo")
    rt_emit_line(src, "                        __ficsh_rt_stk_hi[base_s + w] = __ficsh_rt_stk_hi[base_s + r]")
    rt_emit_line(src, "                    }")
    rt_emit_line(src, "                    w += 1")
    rt_emit_line(src, "                }")
    rt_emit_line(src, "                r += 1")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "            top = w")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        __ficsh_rt_stk_top[sh] = top as i32")
    rt_emit_line(src, "        k += 1")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    if removed > 0 {")
    rt_emit_line(src, "        var na = __ficsh_rt_stk_active - removed")
    rt_emit_line(src, "        if na < 0 { na = 0 }")
    rt_emit_line(src, "        atomic_store_ord(&__ficsh_rt_stk_active, na, 2)")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_stack_pop(lo_p: *u8, hi_p: *u8, line: i64) {")
    rt_emit_line(src, "    let lo = lo_p as u64")
    rt_emit_line(src, "    let hi = hi_p as u64")
    rt_emit_line(src, "    if lo == (0 as u64) || hi <= lo { return }")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "    if !held && ((lo ^ (hi - (1 as u64))) >> (20 as u64)) == (0 as u64) {")
    rt_emit_line(src, "        let base_s = (((lo >> (20 as u64)) as i64) & 31) * 32")
    rt_emit_line(src, "        let top0 = __ficsh_rt_stk_top[base_s >> 5] as i64")
    rt_emit_line(src, "        var top = top0")
    rt_emit_line(src, "        while top > 0 && __ficsh_rt_stk_lo[base_s + top - 1] >= lo && __ficsh_rt_stk_lo[base_s + top - 1] < hi { top -= 1 }")
    rt_emit_line(src, "        if top != top0 {")
    rt_emit_line(src, "            __ficsh_rt_stk_top[base_s >> 5] = top as i32")
    rt_emit_line(src, "            atomic_store_ord(&__ficsh_rt_stk_active, __ficsh_rt_stk_active - (top0 - top), 2)")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "    } else {")
    rt_emit_line(src, "        __ficsh_rt_stack_pop_multi(lo, hi, held)")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_region_alloc(reg: *u8, ptr: *u8, sz: i64, line: i64) {")
    rt_emit_line(src, "    let p = ptr as u64")
    rt_emit_line(src, "    if p == (0 as u64) || reg == null { return }")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_str(src, "    __ficsh_rt_on_alloc_locked(p, sz, line, ")
    rt_emit_i64(src, mem_rt_dom32(fnv1a_cstr("region")))
    rt_emit_line(src, " as u32, held)")
    rt_emit_line(src, "    let htp = __ficsh_rt_ht_ptr")
    rt_emit_line(src, "    if htp != null {")
    rt_emit_line(src, "        let htr = __ficsh_rt_ht_rec; let rec = __ficsh_rt_rec")
    rt_emit_line(src, "        let mask = __ficsh_rt_ht_mask; let cap = __ficsh_rt_ht_cap")
    rt_emit_line(src, "        var sl = ((((p >> 4) ^ (p >> 17)) * (2654435761 as u64)) as i64) & mask")
    rt_emit_line(src, "        var pr: i64 = 0")
    rt_emit_line(src, "        while pr < cap && htp[sl] != (0 as u64) {")
    rt_emit_line(src, "            if htp[sl] == p { rec[htr[sl] as i64].reg = reg as u64; break }")
    rt_emit_line(src, "            sl = (sl + 1) & mask; pr += 1")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "}")

    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_region_reset(reg: *u8, is_destroy: i64, line: i64) {")
    rt_emit_line(src, "    let rg = reg as u64")
    rt_emit_line(src, "    if rg == (0 as u64) { return }")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "    if !held { __ficsh_rt_mru_clear_st() }")
    rt_emit_line(src, "    let rec = __ficsh_rt_rec")
    rt_emit_line(src, "    if rec != null {")
    rt_emit_line(src, "        var n = __ficsh_rt_rec_cnt")
    rt_emit_line(src, "        if n > __ficsh_rt_rec_cap { n = __ficsh_rt_rec_cap }")
    rt_emit_line(src, "        var i: i64 = 0")
    rt_emit_line(src, "        while i < n {")
    rt_emit_line(src, "            let r = &rec[i]")
    rt_emit_line(src, "            if r.reg == rg && r.st == (1 as i32) {")
    rt_emit_line(src, "                r.st = 2 as i32; r.fline = line as i32; __ficsh_rt_live_cnt -= 1")
    rt_emit_line(src, "                if r.ptr != (0 as u64) && r.sz > 0 {")
    rt_emit_line(src, "                    var plim = r.sz")
    rt_emit_line(src, "                    if plim > 4096 { plim = 4096 }")
    rt_emit_line(src, "                    let bp = r.ptr as *u8")
    rt_emit_line(src, "                    var pi: i64 = 0")
    rt_emit_line(src, "                    while pi < plim { bp[pi] = 0xDD as u8; pi += 1 }")
    rt_emit_line(src, "                }")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "            i += 1")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "}")


    rt_emit_line(src, "@inline(never)")
    rt_emit_line(src, "fn __ficsh_rt_check_redzone(ptr: *u8, line: i64) {")
    rt_emit_line(src, "    let p = ptr as u64")
    rt_emit_line(src, "    let mx = atomic_load_ord(&__ficsh_rt_max_addr, 1)")
    rt_emit_line(src, "    if p == (0 as u64) || mx == (0 as u64) || p >= mx || p < atomic_load_ord(&__ficsh_rt_min_addr, 1) { return }")
    rt_emit_line(src, "    if !__ficsh_rt_pf_maybe(p) { return }")
    rt_emit_str(src, "    let heap_d32: u32 = ")
    rt_emit_i64(src, mem_rt_dom32(fnv1a_cstr("heap")))
    rt_emit_line(src, " as u32")
    rt_emit_line(src, "    let held = __ficsh_rt_lock_acq()")
    rt_emit_line(src, "    var bad: bool = false")
    rt_emit_line(src, "    let htp = __ficsh_rt_ht_ptr")
    rt_emit_line(src, "    if htp != null {")
    rt_emit_line(src, "        let htr = __ficsh_rt_ht_rec; let rec = __ficsh_rt_rec")
    rt_emit_line(src, "        let mask = __ficsh_rt_ht_mask; let cap = __ficsh_rt_ht_cap")
    rt_emit_line(src, "        var ri: i64 = -1")
    rt_emit_line(src, "        var sl = ((((p >> 4) ^ (p >> 17)) * (2654435761 as u64)) as i64) & mask")
    rt_emit_line(src, "        var pr: i64 = 0")
    rt_emit_line(src, "        while pr < cap && htp[sl] != (0 as u64) {")
    rt_emit_line(src, "            if htp[sl] == p { ri = htr[sl] as i64; break }")
    rt_emit_line(src, "            sl = (sl + 1) & mask; pr += 1")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        if ri < 0 {")
    rt_emit_line(src, "            var n = __ficsh_rt_rec_cnt")
    rt_emit_line(src, "            if n > __ficsh_rt_rec_cap { n = __ficsh_rt_rec_cap }")
    rt_emit_line(src, "            var i: i64 = 0")
    rt_emit_line(src, "            while i < n {")
    rt_emit_line(src, "                let rr = &rec[i]")
    rt_emit_line(src, "                if rr.st == (1 as i32) && rr.sz > 0 && p >= rr.ptr && p < rr.ptr + (rr.sz as u64) { ri = i; break }")
    rt_emit_line(src, "                i += 1")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "        if ri >= 0 {")
    rt_emit_line(src, "            let r = &rec[ri]")
    rt_emit_line(src, "            if r.st == (1 as i32) && r.sz > 0 && r.dom == heap_d32 && (r.sz <= 32720 || r.sz > 32752) {")
    rt_emit_line(src, "                let rzp = (r.ptr + (r.sz as u64)) as *u64")
    rt_emit_line(src, "                let exp = 0xFEFEFEFEFEFEFEFE as u64")
    rt_emit_line(src, "                if rzp[0] != exp || rzp[1] != exp || rzp[2] != exp || rzp[3] != exp { bad = true }")
    rt_emit_line(src, "            }")
    rt_emit_line(src, "        }")
    rt_emit_line(src, "    }")
    rt_emit_line(src, "    __ficsh_rt_lock_rel(held)")
    rt_emit_line(src, "    if bad { __ficsh_rt_trap(13, line) }")
    rt_emit_line(src, "}")
}

fn mem_rt_emit_tsan(src: *Buf) {
    if g_mem_mode < 4 {
        rt_emit_line(src, "@inline(never)")
        rt_emit_line(src, "fn __ficsh_rt_race_check(ptr: *u8, flags_sz: i64, line: i64) { }")
    } else {
        // --- Proof-Elided Zero-Libc FastTrack TSan (--memory=tsan / --memory=full) ---
        rt_emit_line(src, "var __ficsh_rt_tsan_vc: [4096]u32")
        rt_emit_line(src, "var __ficsh_rt_tsan_fence_vc: [64]u32")
        rt_emit_line(src, "var __ficsh_rt_tsan_slot_st: [64]i32")
        rt_emit_line(src, "var __ficsh_rt_tsan_os_tid: [64]u64")
        rt_emit_line(src, "var __ficsh_rt_tsan_os_h: [64]u64")
        rt_emit_line(src, "var __ficsh_rt_tsan_sp_ent: [1024]u64")
        rt_emit_line(src, "var __ficsh_rt_tsan_pg_key: [16384]u64")
        rt_emit_line(src, "var __ficsh_rt_tsan_pg_ptr: [16384]*u64")
        rt_emit_line(src, "var __ficsh_rt_tsan_wlock: [256]u32")
        rt_emit_line(src, "var __ficsh_rt_tsan_sync_key: [4096]u64")
        rt_emit_line(src, "var __ficsh_rt_tsan_sync_vc: *u32 = 0")
        rt_emit_line(src, "var __ficsh_rt_tsan_lock: u32 = 0")
        rt_emit_line(src, "var __ficsh_rt_tsan_pg_lock: u32 = 0")

        rt_emit_line(src, "@inline(always)")
        rt_emit_line(src, "fn __ficsh_rt_tsan_lacq(lk: *u32) {")
        rt_emit_line(src, "    while atomic_cas_val_ord(lk, 0 as u32, 1 as u32, 1, 0) != 0 {")
        rt_emit_line(src, "        while atomic_load_ord(lk, 0) != 0 { asm { \"pause\" } }")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "}")
        rt_emit_line(src, "@inline(always)")
        rt_emit_line(src, "fn __ficsh_rt_tsan_lrel(lk: *u32) { atomic_store_ord(lk, 0 as u32, 2) }")

        rt_emit_line(src, "@inline(never)")
        rt_emit_line(src, "fn __ficsh_rt_tsan_trap(line: i64, prev_line: i64, is_cuaf: i64) {")
        rt_emit_line(src, "    __ficsh_rt_ecstr(\"ficsh runtime trap [line \")")
        rt_emit_line(src, "    __ficsh_rt_ei64(line)")
        rt_emit_line(src, "    if is_cuaf != 0 { __ficsh_rt_ecstr(\"]: data race / concurrent use-after-free detected (prior access/free at line \") }")
        rt_emit_line(src, "    else            { __ficsh_rt_ecstr(\"]: data race detected (conflicting access at line \") }")
        rt_emit_line(src, "    __ficsh_rt_ei64(prev_line)")
        rt_emit_line(src, "    __ficsh_rt_ecstr(\")\\n\")")
        rt_emit_line(src, "    __ficsh_rt_abort()")
        rt_emit_line(src, "}")

        rt_emit_line(src, "@inline(never)")
        rt_emit_line(src, "fn __ficsh_rt_tsan_tid_slow(sp_pg: u64, ci: i64) -> i64 {")
        rt_emit_line(src, "    let raw_t = __ficsh_rt_tid()")
        rt_emit_line(src, "    __ficsh_rt_tsan_lacq(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "    if __ficsh_rt_tsan_slot_st[0] == (0 as i32) {")
        rt_emit_line(src, "        __ficsh_rt_tsan_slot_st[0] = 1 as i32")
        rt_emit_line(src, "        __ficsh_rt_tsan_os_tid[0] = raw_t")
        rt_emit_line(src, "        __ficsh_rt_tsan_vc[0] = 1 as u32")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    var found: i64 = -1")
        rt_emit_line(src, "    var i: i64 = 0")
        rt_emit_line(src, "    while i < 64 {")
        rt_emit_line(src, "        if (__ficsh_rt_tsan_slot_st[i] == (1 as i32) || __ficsh_rt_tsan_slot_st[i] == (3 as i32)) && __ficsh_rt_tsan_os_tid[i] == raw_t { found = i; break }")
        rt_emit_line(src, "        i += 1")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    if found < 0 {")
        rt_emit_line(src, "        i = 1")
        rt_emit_line(src, "        while i < 64 { if __ficsh_rt_tsan_slot_st[i] == (0 as i32) { found = i; break }; i += 1 }")
        rt_emit_line(src, "        if found < 0 {")
        rt_emit_line(src, "            i = 1")
        rt_emit_line(src, "            while i < 64 { if __ficsh_rt_tsan_slot_st[i] == (2 as i32) { found = i; break }; i += 1 }")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "        if found < 0 { found = 63 }")
        rt_emit_line(src, "        __ficsh_rt_tsan_slot_st[found] = 1 as i32")
        rt_emit_line(src, "        __ficsh_rt_tsan_os_tid[found] = raw_t")
        rt_emit_line(src, "        __ficsh_rt_tsan_os_h[found] = 0 as u64")
        rt_emit_line(src, "        var j: i64 = 0")
        rt_emit_line(src, "        while j < 64 {")
        rt_emit_line(src, "            let mv = __ficsh_rt_tsan_vc[j]")
        rt_emit_line(src, "            if mv > __ficsh_rt_tsan_vc[found * 64 + j] { __ficsh_rt_tsan_vc[found * 64 + j] = mv }")
        rt_emit_line(src, "            j += 1")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "        __ficsh_rt_tsan_vc[found * 64 + found] = __ficsh_rt_tsan_vc[found * 64 + found] + (1 as u32)")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    let packed = (sp_pg & (72057594037927935 as u64)) | (((found + 1) as u64) << (56 as u64))")
        rt_emit_line(src, "    atomic_store_ord(&__ficsh_rt_tsan_sp_ent[ci], packed, 2)")
        rt_emit_line(src, "    __ficsh_rt_tsan_lrel(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "    return found")
        rt_emit_line(src, "}")

        rt_emit_line(src, "@inline(always)")
        rt_emit_line(src, "fn __ficsh_rt_tsan_tid() -> i64 {")
        rt_emit_line(src, "    var sp_p: i64 = 0")
        rt_emit_line(src, "    let sp_pg = ((&sp_p) as u64) >> (16 as u64)")
        rt_emit_line(src, "    let ci = (((sp_pg ^ (sp_pg >> (11 as u64))) * (2654435761 as u64)) as i64) & 1023")
        rt_emit_line(src, "    let ent = atomic_load_ord(&__ficsh_rt_tsan_sp_ent[ci], 1)")
        rt_emit_line(src, "    let tag = (ent >> (56 as u64)) as i64")
        rt_emit_line(src, "    if tag > 0 && (ent & (72057594037927935 as u64)) == (sp_pg & (72057594037927935 as u64)) { return tag - 1 }")
        rt_emit_line(src, "    return __ficsh_rt_tsan_tid_slow(sp_pg, ci)")
        rt_emit_line(src, "}")

        // Unified thread lifecycle HB hook: op 0=spawn_prep, 1=bind_h, 2=enter, 3=exit, 4=join, 5=detach
        rt_emit_line(src, "@inline(never)")
        rt_emit_line(src, "fn __ficsh_rt_tsan_thread(op: i64, a: u64, b: u64) -> i64 {")
        rt_emit_line(src, "    if op == 0 {")
        rt_emit_line(src, "        let pt = __ficsh_rt_tsan_tid()")
        rt_emit_line(src, "        __ficsh_rt_tsan_lacq(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "        var sl: i64 = -1")
        rt_emit_line(src, "        var i: i64 = 1")
        rt_emit_line(src, "        while i < 64 { if __ficsh_rt_tsan_slot_st[i] == (0 as i32) { sl = i; break }; i += 1 }")
        rt_emit_line(src, "        if sl < 0 {")
        rt_emit_line(src, "            i = 1")
        rt_emit_line(src, "            while i < 64 { if __ficsh_rt_tsan_slot_st[i] == (2 as i32) && __ficsh_rt_tsan_os_h[i] == (0 as u64) { sl = i; break }; i += 1 }")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "        if sl < 0 {")
        rt_emit_line(src, "            i = 1")
        rt_emit_line(src, "            while i < 64 { if __ficsh_rt_tsan_slot_st[i] == (2 as i32) { sl = i; break }; i += 1 }")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "        if sl < 0 { __ficsh_rt_tsan_lrel(&__ficsh_rt_tsan_lock); return -1 }")
        rt_emit_line(src, "        __ficsh_rt_tsan_slot_st[sl] = 1 as i32")
        rt_emit_line(src, "        __ficsh_rt_tsan_os_tid[sl] = 0 as u64")
        rt_emit_line(src, "        __ficsh_rt_tsan_os_h[sl] = 0 as u64")
        rt_emit_line(src, "        var j: i64 = 0")
        rt_emit_line(src, "        while j < 64 {")
        rt_emit_line(src, "            let pv = __ficsh_rt_tsan_vc[pt * 64 + j]")
        rt_emit_line(src, "            if pv > __ficsh_rt_tsan_vc[sl * 64 + j] { __ficsh_rt_tsan_vc[sl * 64 + j] = pv }")
        rt_emit_line(src, "            j += 1")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "        __ficsh_rt_tsan_vc[sl * 64 + sl] = __ficsh_rt_tsan_vc[sl * 64 + sl] + (1 as u32)")
        rt_emit_line(src, "        __ficsh_rt_tsan_vc[pt * 64 + pt] = __ficsh_rt_tsan_vc[pt * 64 + pt] + (1 as u32)")
        rt_emit_line(src, "        __ficsh_rt_tsan_lrel(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "        return sl")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    if op == 1 {")
        rt_emit_line(src, "        let sl = a as i64")
        rt_emit_line(src, "        if sl > 0 && sl < 64 {")
        rt_emit_line(src, "            __ficsh_rt_tsan_lacq(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "            __ficsh_rt_tsan_os_h[sl] = b")
        rt_emit_line(src, "            __ficsh_rt_tsan_lrel(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "        return 0")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    if op == 2 {")
        rt_emit_line(src, "        let sl = a as i64")
        rt_emit_line(src, "        if sl > 0 && sl < 64 {")
        rt_emit_line(src, "            var sp_p: i64 = 0")
        rt_emit_line(src, "            let sp_pg = ((&sp_p) as u64) >> (16 as u64)")
        rt_emit_line(src, "            let ci = (((sp_pg ^ (sp_pg >> (11 as u64))) * (2654435761 as u64)) as i64) & 1023")
        rt_emit_line(src, "            let raw_t = __ficsh_rt_tid()")
        rt_emit_line(src, "            __ficsh_rt_tsan_lacq(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "            __ficsh_rt_tsan_os_tid[sl] = raw_t")
        rt_emit_line(src, "            let packed = (sp_pg & (72057594037927935 as u64)) | (((sl + 1) as u64) << (56 as u64))")
        rt_emit_line(src, "            atomic_store_ord(&__ficsh_rt_tsan_sp_ent[ci], packed, 2)")
        rt_emit_line(src, "            __ficsh_rt_tsan_lrel(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "        return 0")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    if op == 3 {")
        rt_emit_line(src, "        let sl = a as i64")
        rt_emit_line(src, "        if sl > 0 && sl < 64 {")
        rt_emit_line(src, "            __ficsh_rt_tsan_lacq(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "            let want = (sl + 1) as u64")
        rt_emit_line(src, "            var k: i64 = 0")
        rt_emit_line(src, "            while k < 1024 {")
        rt_emit_line(src, "                if (atomic_load_ord(&__ficsh_rt_tsan_sp_ent[k], 0) >> (56 as u64)) == want {")
        rt_emit_line(src, "                    atomic_store_ord(&__ficsh_rt_tsan_sp_ent[k], 0 as u64, 2)")
        rt_emit_line(src, "                }")
        rt_emit_line(src, "                k += 1")
        rt_emit_line(src, "            }")
        rt_emit_line(src, "            __ficsh_rt_tsan_os_tid[sl] = 0 as u64")
        rt_emit_line(src, "            if __ficsh_rt_tsan_slot_st[sl] == (3 as i32) { __ficsh_rt_tsan_slot_st[sl] = 0 as i32; __ficsh_rt_tsan_os_h[sl] = 0 as u64 }")
        rt_emit_line(src, "            else { __ficsh_rt_tsan_slot_st[sl] = 2 as i32 }")
        rt_emit_line(src, "            __ficsh_rt_tsan_lrel(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "        return 0")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    if op == 4 {")
        rt_emit_line(src, "        let pt = __ficsh_rt_tsan_tid()")
        rt_emit_line(src, "        __ficsh_rt_tsan_lacq(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "        var i: i64 = 1")
        rt_emit_line(src, "        while i < 64 {")
        rt_emit_line(src, "            if __ficsh_rt_tsan_os_h[i] == a && a != (0 as u64) {")
        rt_emit_line(src, "                var j: i64 = 0")
        rt_emit_line(src, "                while j < 64 {")
        rt_emit_line(src, "                    let cv = __ficsh_rt_tsan_vc[i * 64 + j]")
        rt_emit_line(src, "                    if cv > __ficsh_rt_tsan_vc[pt * 64 + j] { __ficsh_rt_tsan_vc[pt * 64 + j] = cv }")
        rt_emit_line(src, "                    j += 1")
        rt_emit_line(src, "                }")
        rt_emit_line(src, "                __ficsh_rt_tsan_vc[pt * 64 + pt] = __ficsh_rt_tsan_vc[pt * 64 + pt] + (1 as u32)")
        rt_emit_line(src, "                __ficsh_rt_tsan_os_h[i] = 0 as u64")
        rt_emit_line(src, "                __ficsh_rt_tsan_slot_st[i] = 0 as i32")
        rt_emit_line(src, "                break")
        rt_emit_line(src, "            }")
        rt_emit_line(src, "            i += 1")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "        __ficsh_rt_tsan_lrel(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "        return 0")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    if op == 5 {")
        rt_emit_line(src, "        __ficsh_rt_tsan_lacq(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "        var i: i64 = 1")
        rt_emit_line(src, "        while i < 64 {")
        rt_emit_line(src, "            if __ficsh_rt_tsan_os_h[i] == a && a != (0 as u64) {")
        rt_emit_line(src, "                __ficsh_rt_tsan_os_h[i] = 0 as u64")
        rt_emit_line(src, "                if __ficsh_rt_tsan_slot_st[i] == (2 as i32) { __ficsh_rt_tsan_slot_st[i] = 0 as i32 }")
        rt_emit_line(src, "                else { __ficsh_rt_tsan_slot_st[i] = 3 as i32 }")
        rt_emit_line(src, "                break")
        rt_emit_line(src, "            }")
        rt_emit_line(src, "            i += 1")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "        __ficsh_rt_tsan_lrel(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    return 0")
        rt_emit_line(src, "}")

        // Sync-object VC map (lazily allocated 1MB = 4096 x 64 u32)
        rt_emit_line(src, "@inline(never)")
        rt_emit_line(src, "fn __ficsh_rt_tsan_sync_slot(key: u64) -> i64 {")
        rt_emit_line(src, "    if __ficsh_rt_tsan_sync_vc == null {")
        rt_emit_line(src, "        let m = __ficsh_rt_mmap(4096 * 64 * 4)")
        rt_emit_line(src, "        if m == null { return -1 }")
        rt_emit_line(src, "        __ficsh_rt_tsan_sync_vc = m as *u32")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    let k = key")
        rt_emit_line(src, "    let h = ((k >> (3 as u64)) ^ (k >> (17 as u64)) ^ (k & (1 as u64))) * (2654435761 as u64)")
        rt_emit_line(src, "    var sl = (h as i64) & 4095")
        rt_emit_line(src, "    var pr: i64 = 0")
        rt_emit_line(src, "    while pr < 64 {")
        rt_emit_line(src, "        let cur = __ficsh_rt_tsan_sync_key[sl]")
        rt_emit_line(src, "        if cur == k { return sl }")
        rt_emit_line(src, "        if cur == (0 as u64) { __ficsh_rt_tsan_sync_key[sl] = k; return sl }")
        rt_emit_line(src, "        sl = (sl + 1) & 4095")
        rt_emit_line(src, "        pr += 1")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    return (h as i64) & 4095")
        rt_emit_line(src, "}")

        rt_emit_line(src, "@inline(never)")
        rt_emit_line(src, "fn __ficsh_rt_tsan_sync_rel(addr: *u8) {")
        rt_emit_line(src, "    if atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 || addr == null { return }")
        rt_emit_line(src, "    let tid = __ficsh_rt_tsan_tid()")
        rt_emit_line(src, "    __ficsh_rt_tsan_lacq(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "    let sl = __ficsh_rt_tsan_sync_slot(addr as u64)")
        rt_emit_line(src, "    if sl >= 0 {")
        rt_emit_line(src, "        let svc = __ficsh_rt_tsan_sync_vc")
        rt_emit_line(src, "        let sbase = sl * 64; let tbase = tid * 64")
        rt_emit_line(src, "        var j: i64 = 0")
        rt_emit_line(src, "        while j < 64 {")
        rt_emit_line(src, "            let tv = __ficsh_rt_tsan_vc[tbase + j]")
        rt_emit_line(src, "            if tv > svc[sbase + j] { svc[sbase + j] = tv }")
        rt_emit_line(src, "            j += 1")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "        __ficsh_rt_tsan_vc[tbase + tid] = __ficsh_rt_tsan_vc[tbase + tid] + (1 as u32)")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    __ficsh_rt_tsan_lrel(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "}")

        rt_emit_line(src, "@inline(never)")
        rt_emit_line(src, "fn __ficsh_rt_tsan_sync_acq(addr: *u8, cond: i64) {")
        rt_emit_line(src, "    if cond == 0 || atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 || addr == null { return }")
        rt_emit_line(src, "    let tid = __ficsh_rt_tsan_tid()")
        rt_emit_line(src, "    __ficsh_rt_tsan_lacq(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "    let sl = __ficsh_rt_tsan_sync_slot(addr as u64)")
        rt_emit_line(src, "    if sl >= 0 {")
        rt_emit_line(src, "        let svc = __ficsh_rt_tsan_sync_vc")
        rt_emit_line(src, "        let sbase = sl * 64; let tbase = tid * 64")
        rt_emit_line(src, "        var j: i64 = 0")
        rt_emit_line(src, "        while j < 64 {")
        rt_emit_line(src, "            let sv = svc[sbase + j]")
        rt_emit_line(src, "            if sv > __ficsh_rt_tsan_vc[tbase + j] { __ficsh_rt_tsan_vc[tbase + j] = sv }")
        rt_emit_line(src, "            j += 1")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    __ficsh_rt_tsan_lrel(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "}")

        // RWLock HB: 0=rdlock (acq wr), 1=rdunlock (rel rd), 2=wrlock (acq wr+rd), 3=wrunlock (rel wr)
        rt_emit_line(src, "@inline(never)")
        rt_emit_line(src, "fn __ficsh_rt_tsan_rw_op(addr: *u8, op: i64, cond: i64) {")
        rt_emit_line(src, "    if cond == 0 || atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 || addr == null { return }")
        rt_emit_line(src, "    if op == 0 { __ficsh_rt_tsan_sync_acq(addr, 1); return }")
        rt_emit_line(src, "    if op == 1 { __ficsh_rt_tsan_sync_rel(((addr as u64) + (1 as u64)) as *u8); return }")
        rt_emit_line(src, "    if op == 2 { __ficsh_rt_tsan_sync_acq(addr, 1); __ficsh_rt_tsan_sync_acq(((addr as u64) + (1 as u64)) as *u8, 1); return }")
        rt_emit_line(src, "    if op == 3 { __ficsh_rt_tsan_sync_rel(addr) }")
        rt_emit_line(src, "}")

        rt_emit_line(src, "@inline(never)")
        rt_emit_line(src, "fn __ficsh_rt_tsan_fence(ord: i64) {")
        rt_emit_line(src, "    if atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 || ord == 0 { return }")
        rt_emit_line(src, "    let tid = __ficsh_rt_tsan_tid()")
        rt_emit_line(src, "    let tbase = tid * 64")
        rt_emit_line(src, "    __ficsh_rt_tsan_lacq(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "    if ord == 2 || ord >= 3 {")
        rt_emit_line(src, "        var j: i64 = 0")
        rt_emit_line(src, "        while j < 64 {")
        rt_emit_line(src, "            let tv = __ficsh_rt_tsan_vc[tbase + j]")
        rt_emit_line(src, "            if tv > __ficsh_rt_tsan_fence_vc[j] { __ficsh_rt_tsan_fence_vc[j] = tv }")
        rt_emit_line(src, "            j += 1")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "        __ficsh_rt_tsan_vc[tbase + tid] = __ficsh_rt_tsan_vc[tbase + tid] + (1 as u32)")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    if ord == 1 || ord >= 3 {")
        rt_emit_line(src, "        var j: i64 = 0")
        rt_emit_line(src, "        while j < 64 {")
        rt_emit_line(src, "            let fv = __ficsh_rt_tsan_fence_vc[j]")
        rt_emit_line(src, "            if fv > __ficsh_rt_tsan_vc[tbase + j] { __ficsh_rt_tsan_vc[tbase + j] = fv }")
        rt_emit_line(src, "            j += 1")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    __ficsh_rt_tsan_lrel(&__ficsh_rt_tsan_lock)")
        rt_emit_line(src, "}")

        // 32KB-page -> 128KB shadow page directory (4 x 64-bit cells per 8-byte word)
        rt_emit_line(src, "@inline(never)")
        rt_emit_line(src, "fn __ficsh_rt_tsan_get_page(pg: u64, create: bool) -> *u64 {")
        rt_emit_line(src, "    let k = (pg << (1 as u64)) | (1 as u64)")
        rt_emit_line(src, "    let h = (pg ^ (pg >> (14 as u64))) * (2654435761 as u64)")
        rt_emit_line(src, "    var sl = (h as i64) & 16383")
        rt_emit_line(src, "    var pr: i64 = 0")
        rt_emit_line(src, "    while pr < 64 {")
        rt_emit_line(src, "        let cur = atomic_load_ord(&__ficsh_rt_tsan_pg_key[sl], 1)")
        rt_emit_line(src, "        if cur == k { return __ficsh_rt_tsan_pg_ptr[sl] }")
        rt_emit_line(src, "        if cur == (0 as u64) { break }")
        rt_emit_line(src, "        sl = (sl + 1) & 16383")
        rt_emit_line(src, "        pr += 1")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    if !create { return null as *u64 }")
        rt_emit_line(src, "    __ficsh_rt_tsan_lacq(&__ficsh_rt_tsan_pg_lock)")
        rt_emit_line(src, "    sl = (h as i64) & 16383")
        rt_emit_line(src, "    pr = 0")
        rt_emit_line(src, "    while pr < 64 {")
        rt_emit_line(src, "        let cur = __ficsh_rt_tsan_pg_key[sl]")
        rt_emit_line(src, "        if cur == k { let res = __ficsh_rt_tsan_pg_ptr[sl]; __ficsh_rt_tsan_lrel(&__ficsh_rt_tsan_pg_lock); return res }")
        rt_emit_line(src, "        if cur == (0 as u64) {")
        rt_emit_line(src, "            let m = __ficsh_rt_mmap(131072)")
        rt_emit_line(src, "            if m == null { __ficsh_rt_tsan_lrel(&__ficsh_rt_tsan_pg_lock); return null as *u64 }")
        rt_emit_line(src, "            let qp = m as *u64")
        rt_emit_line(src, "            __ficsh_rt_tsan_pg_ptr[sl] = qp")
        rt_emit_line(src, "            atomic_store_ord(&__ficsh_rt_tsan_pg_key[sl], k, 2)")
        rt_emit_line(src, "            __ficsh_rt_tsan_lrel(&__ficsh_rt_tsan_pg_lock)")
        rt_emit_line(src, "            return qp")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "        sl = (sl + 1) & 16383")
        rt_emit_line(src, "        pr += 1")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    __ficsh_rt_tsan_lrel(&__ficsh_rt_tsan_pg_lock)")
        rt_emit_line(src, "    return null as *u64")
        rt_emit_line(src, "}")

        // Per-8B-word FastTrack conflict detector (my_kind: 1=READ, 2=WRITE, 3=FREE)
        rt_emit_line(src, "@inline(never)")
        rt_emit_line(src, "fn __ficsh_rt_tsan_check_word(waddr: u64, bmask: u64, my_kind: u64, my_atom: u64, tid: i64, line: i64) {")
        rt_emit_line(src, "    let spg = __ficsh_rt_tsan_get_page(waddr >> (15 as u64), true)")
        rt_emit_line(src, "    if spg == null { return }")
        rt_emit_line(src, "    let widx = ((waddr >> (3 as u64)) & (4095 as u64)) as i64")
        rt_emit_line(src, "    let cells = &spg[widx * 4]")
        rt_emit_line(src, "    let stripe = (((waddr >> (3 as u64)) ^ (waddr >> (11 as u64))) as i64) & 255")
        rt_emit_line(src, "    let tbase = tid * 64")
        rt_emit_line(src, "    let my_ep = __ficsh_rt_tsan_vc[tbase + tid] as u64")
        rt_emit_line(src, "    __ficsh_rt_tsan_lacq(&__ficsh_rt_tsan_wlock[stripe])")
        rt_emit_line(src, "    var same_s: i64 = -1; var empty_s: i64 = -1; var evict_s: i64 = -1")
        rt_emit_line(src, "    var c: i64 = 0")
        rt_emit_line(src, "    while c < 4 {")
        rt_emit_line(src, "        let cell = cells[c]")
        rt_emit_line(src, "        if cell == (0 as u64) { if empty_s < 0 { empty_s = c }; c += 1; continue }")
        rt_emit_line(src, "        let cmask = cell & (255 as u64)")
        rt_emit_line(src, "        if (cmask & bmask) == (0 as u64) { c += 1; continue }")
        rt_emit_line(src, "        let ctid = ((cell >> (8 as u64)) & (63 as u64)) as i64")
        rt_emit_line(src, "        let ckind = (cell >> (14 as u64)) & (3 as u64)")
        rt_emit_line(src, "        let catom = (cell >> (48 as u64)) & (1 as u64)")
        rt_emit_line(src, "        if ctid == tid {")
        rt_emit_line(src, "            if cmask == bmask && ckind == my_kind && catom == my_atom { same_s = c }")
        rt_emit_line(src, "            c += 1; continue")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "        let cep = (cell >> (16 as u64)) & (4294967295 as u64)")
        rt_emit_line(src, "        let hb = (cep <= (__ficsh_rt_tsan_vc[tbase + ctid] as u64))")
        rt_emit_line(src, "        if hb {")
        rt_emit_line(src, "            if my_kind >= (2 as u64) && (cmask & (~bmask)) == (0 as u64) && evict_s < 0 { evict_s = c }")
        rt_emit_line(src, "            c += 1; continue")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "        let is_cuaf: i64 = ((ckind == (3 as u64)) || (my_kind == (3 as u64))) as i64")
        rt_emit_line(src, "        if is_cuaf != 0 || ((ckind == (2 as u64) || my_kind == (2 as u64)) && !(catom != (0 as u64) && my_atom != (0 as u64))) {")
        rt_emit_line(src, "            let pline = ((cell >> (49 as u64)) & (32767 as u64)) as i64")
        rt_emit_line(src, "            __ficsh_rt_tsan_lrel(&__ficsh_rt_tsan_wlock[stripe])")
        rt_emit_line(src, "            __ficsh_rt_tsan_trap(line, pline, is_cuaf)")
        rt_emit_line(src, "            return")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "        c += 1")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "    var dst_s = same_s")
        rt_emit_line(src, "    if dst_s < 0 { dst_s = empty_s }")
        rt_emit_line(src, "    if dst_s < 0 { dst_s = evict_s }")
        rt_emit_line(src, "    if dst_s < 0 { dst_s = ((my_ep + (tid as u64)) as i64) & 3 }")
        rt_emit_line(src, "    let new_cell = (bmask & (255 as u64)) | (((tid as u64) & (63 as u64)) << (8 as u64)) | (my_kind << (14 as u64)) | ((my_ep & (4294967295 as u64)) << (16 as u64)) | (my_atom << (48 as u64)) | (((line as u64) & (32767 as u64)) << (49 as u64))")
        rt_emit_line(src, "    cells[dst_s] = new_cell")
        rt_emit_line(src, "    __ficsh_rt_tsan_lrel(&__ficsh_rt_tsan_wlock[stripe])")
        rt_emit_line(src, "}")

        rt_emit_line(src, "@inline(never)")
        rt_emit_line(src, "fn __ficsh_rt_race_check(ptr: *u8, flags_sz: i64, line: i64) {")
        rt_emit_line(src, "    if atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 || ptr == null { return }")
        rt_emit_line(src, "    let is_wr = (flags_sz >> 30) & 1")
        rt_emit_line(src, "    let is_atom = ((flags_sz >> 29) & 1) as u64")
        rt_emit_line(src, "    var sz = flags_sz & 65535")
        rt_emit_line(src, "    if sz <= 0 { sz = 1 }")
        rt_emit_line(src, "    if sz > 64 { sz = 64 }")
        rt_emit_line(src, "    let my_kind: u64 = (1 + is_wr) as u64")
        rt_emit_line(src, "    let tid = __ficsh_rt_tsan_tid()")
        rt_emit_line(src, "    var cur = ptr as u64")
        rt_emit_line(src, "    var rem = sz")
        rt_emit_line(src, "    while rem > 0 {")
        rt_emit_line(src, "        let boff = (cur & (7 as u64)) as i64")
        rt_emit_line(src, "        var chunk = 8 - boff")
        rt_emit_line(src, "        if chunk > rem { chunk = rem }")
        rt_emit_line(src, "        var bm: u64 = 255 as u64")
        rt_emit_line(src, "        if chunk < 8 { bm = (((1 as u64) << (chunk as u64)) - (1 as u64)) << (boff as u64) }")
        rt_emit_line(src, "        __ficsh_rt_tsan_check_word(cur & (~(7 as u64)), bm, my_kind, is_atom, tid, line)")
        rt_emit_line(src, "        cur = cur + (chunk as u64)")
        rt_emit_line(src, "        rem -= chunk")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "}")

        rt_emit_line(src, "@inline(never)")
        rt_emit_line(src, "fn __ficsh_rt_tsan_range(ptr: *u8, len: i64, is_wr: i64, line: i64) {")
        rt_emit_line(src, "    if atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 || ptr == null || len <= 0 { return }")
        rt_emit_line(src, "    var rem = len")
        rt_emit_line(src, "    if rem > 4096 { rem = 4096 }")
        rt_emit_line(src, "    let my_kind: u64 = (1 + (is_wr & 1)) as u64")
        rt_emit_line(src, "    let tid = __ficsh_rt_tsan_tid()")
        rt_emit_line(src, "    var cur = ptr as u64")
        rt_emit_line(src, "    while rem > 0 {")
        rt_emit_line(src, "        let boff = (cur & (7 as u64)) as i64")
        rt_emit_line(src, "        var chunk = 8 - boff")
        rt_emit_line(src, "        if chunk > rem { chunk = rem }")
        rt_emit_line(src, "        var bm: u64 = 255 as u64")
        rt_emit_line(src, "        if chunk < 8 { bm = (((1 as u64) << (chunk as u64)) - (1 as u64)) << (boff as u64) }")
        rt_emit_line(src, "        __ficsh_rt_tsan_check_word(cur & (~(7 as u64)), bm, my_kind, 0 as u64, tid, line)")
        rt_emit_line(src, "        cur = cur + (chunk as u64)")
        rt_emit_line(src, "        rem -= chunk")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "}")

        rt_emit_line(src, "@inline(never)")
        rt_emit_line(src, "fn __ficsh_rt_tsan_mark_free(ptr: *u8, sz: i64, line: i64) {")
        rt_emit_line(src, "    if atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 || ptr == null { return }")
        rt_emit_line(src, "    var rem = sz")
        rt_emit_line(src, "    if rem <= 0 { rem = 8 }")
        rt_emit_line(src, "    if rem > 4096 { rem = 4096 }")
        rt_emit_line(src, "    let tid = __ficsh_rt_tsan_tid()")
        rt_emit_line(src, "    var cur = ptr as u64")
        rt_emit_line(src, "    while rem > 0 {")
        rt_emit_line(src, "        let boff = (cur & (7 as u64)) as i64")
        rt_emit_line(src, "        var chunk = 8 - boff")
        rt_emit_line(src, "        if chunk > rem { chunk = rem }")
        rt_emit_line(src, "        var bm: u64 = 255 as u64")
        rt_emit_line(src, "        if chunk < 8 { bm = (((1 as u64) << (chunk as u64)) - (1 as u64)) << (boff as u64) }")
        rt_emit_line(src, "        __ficsh_rt_tsan_check_word(cur & (~(7 as u64)), bm, 3 as u64, 0 as u64, tid, line)")
        rt_emit_line(src, "        cur = cur + (chunk as u64)")
        rt_emit_line(src, "        rem -= chunk")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "}")

        rt_emit_line(src, "@inline(never)")
        rt_emit_line(src, "fn __ficsh_rt_tsan_clear_range(ptr: *u8, sz: i64) {")
        rt_emit_line(src, "    if atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 || ptr == null || sz <= 0 { return }")
        rt_emit_line(src, "    var rem = sz")
        rt_emit_line(src, "    if rem > 16777216 { rem = 16777216 }")
        rt_emit_line(src, "    var cur = (ptr as u64) & (~(7 as u64))")
        rt_emit_line(src, "    let end_u = (ptr as u64) + (rem as u64)")
        rt_emit_line(src, "    while cur < end_u {")
        rt_emit_line(src, "        let pg = cur >> (15 as u64)")
        rt_emit_line(src, "        let spg = __ficsh_rt_tsan_get_page(pg, false)")
        rt_emit_line(src, "        let pg_end = (pg + (1 as u64)) << (15 as u64)")
        rt_emit_line(src, "        if spg == null { cur = pg_end; continue }")
        rt_emit_line(src, "        var lim = end_u")
        rt_emit_line(src, "        if pg_end < lim { lim = pg_end }")
        rt_emit_line(src, "        while cur < lim {")
        rt_emit_line(src, "            let widx = ((cur >> (3 as u64)) & (4095 as u64)) as i64")
        rt_emit_line(src, "            let base4 = widx * 4")
        rt_emit_line(src, "            if (spg[base4] | spg[base4 + 1] | spg[base4 + 2] | spg[base4 + 3]) != (0 as u64) {")
        rt_emit_line(src, "                let stripe = (((cur >> (3 as u64)) ^ (cur >> (11 as u64))) as i64) & 255")
        rt_emit_line(src, "                __ficsh_rt_tsan_lacq(&__ficsh_rt_tsan_wlock[stripe])")
        rt_emit_line(src, "                spg[base4] = 0 as u64; spg[base4 + 1] = 0 as u64")
        rt_emit_line(src, "                spg[base4 + 2] = 0 as u64; spg[base4 + 3] = 0 as u64")
        rt_emit_line(src, "                __ficsh_rt_tsan_lrel(&__ficsh_rt_tsan_wlock[stripe])")
        rt_emit_line(src, "            }")
        rt_emit_line(src, "            cur = cur + (8 as u64)")
        rt_emit_line(src, "        }")
        rt_emit_line(src, "    }")
        rt_emit_line(src, "}")
    }
}

fn mem_rt_resolve_symbols() {
    g_rt_fn_trap          = func_find(fnv1a_cstr("__ficsh_rt_trap"))
    g_rt_fn_on_alloc      = func_find(fnv1a_cstr("__ficsh_rt_on_alloc"))
    g_rt_fn_on_free       = func_find(fnv1a_cstr("__ficsh_rt_on_free"))
    g_rt_fn_pre_realloc   = func_find(fnv1a_cstr("__ficsh_rt_pre_realloc"))
    g_rt_fn_on_realloc    = func_find(fnv1a_cstr("__ficsh_rt_on_realloc"))
    g_rt_fn_on_exit       = func_find(fnv1a_cstr("__ficsh_rt_on_exit"))
    g_rt_fn_check_access  = func_find(fnv1a_cstr("__ficsh_rt_check_access"))
    g_rt_fn_check_prov    = func_find(fnv1a_cstr("__ficsh_rt_check_prov"))
    g_rt_fn_check_range   = func_find(fnv1a_cstr("__ficsh_rt_check_range"))
    g_rt_fn_try_range     = func_find(fnv1a_cstr("__ficsh_rt_try_range"))
    g_rt_fn_prov_expose   = func_find(fnv1a_cstr("__ficsh_rt_prov_expose"))
    g_rt_fn_prov_from_int = func_find(fnv1a_cstr("__ficsh_rt_prov_from_int"))
    g_rt_fn_stack_push    = func_find(fnv1a_cstr("__ficsh_rt_stack_push"))
    g_rt_fn_stack_pop     = func_find(fnv1a_cstr("__ficsh_rt_stack_pop"))
    g_rt_fn_race_check    = func_find(fnv1a_cstr("__ficsh_rt_race_check"))
    g_rt_fn_tsan_range    = func_find(fnv1a_cstr("__ficsh_rt_tsan_range"))
    g_rt_fn_tsan_sync_rel = func_find(fnv1a_cstr("__ficsh_rt_tsan_sync_rel"))
    g_rt_fn_tsan_sync_acq = func_find(fnv1a_cstr("__ficsh_rt_tsan_sync_acq"))
    g_rt_fn_tsan_rw_op    = func_find(fnv1a_cstr("__ficsh_rt_tsan_rw_op"))
    g_rt_fn_tsan_fence    = func_find(fnv1a_cstr("__ficsh_rt_tsan_fence"))
    g_rt_fn_enable_mt     = func_find(fnv1a_cstr("__ficsh_rt_enable_mt"))
    g_rt_fn_reg_slab      = func_find(fnv1a_cstr("__ficsh_rt_reg_slab"))
    g_rt_fn_check_redzone = func_find(fnv1a_cstr("__ficsh_rt_check_redzone"))
    g_rt_fn_mark_init     = func_find(fnv1a_cstr("__ficsh_rt_mark_init"))
    g_rt_fn_copy_init     = func_find(fnv1a_cstr("__ficsh_rt_copy_init"))
    g_rt_fn_region_alloc  = func_find(fnv1a_cstr("__ficsh_rt_region_alloc"))
    g_rt_fn_region_reset  = func_find(fnv1a_cstr("__ficsh_rt_region_reset"))
    g_rt_fn_res_acq       = func_find(fnv1a_cstr("__ficsh_rt_res_acq"))
    g_rt_fn_res_rel       = func_find(fnv1a_cstr("__ficsh_rt_res_rel"))
    g_rt_fn_res_use       = func_find(fnv1a_cstr("__ficsh_rt_res_use"))
    g_rt_fn_lck_op        = func_find(fnv1a_cstr("__ficsh_rt_lck_op"))
    g_rt_fn_heap_alloc_z  = func_find(fnv1a_cstr("heap_alloc_zeroed"))
    g_rt_fn_heap_alloc_ug = func_find(fnv1a_cstr("heap_alloc_unguarded"))
    g_rt_fn_heap_free_ug  = func_find(fnv1a_cstr("heap_free_unguarded"))
    g_rt_gl_min_addr      = global_find(fnv1a_cstr("__ficsh_rt_min_addr"))
    g_rt_gl_max_addr      = global_find(fnv1a_cstr("__ficsh_rt_max_addr"))
    g_rt_gl_mru_base      = global_find(fnv1a_cstr("__ficsh_rt_mru_base"))
    g_rt_gl_mru_size      = g_rt_gl_mru_base
}

// Synthesize an instrumented wrapper thunk when LeaFn takes the address of an @alloc/@free/@realloc fn
fn mem_rt_get_or_make_thunk(target: i64) -> i64 {
    if target < 0 || target >= g_func_cnt { return target }
    let role = g_funcs[target].alloc_role
    if role != AllocRole.Alloc && role != AllocRole.Free && role != AllocRole.Realloc {
        return target
    }
    if g_funcs[target].thunk_fn_p1 > 0 {
        return g_funcs[target].thunk_fn_p1 - 1
    }
    funcs_ensure_cap(g_func_cnt + 1)
    let tfi = g_func_cnt
    g_func_cnt += 1
    g_funcs[target].thunk_fn_p1 = tfi + 1
    g_rt_program_has_allocs = 1

    let pstart = g_funcs[target].param_start
    let pcnt   = g_funcs[target].param_cnt
    let rtid   = g_funcs[target].ret_tid
    let rarg   = g_funcs[target].alloc_arg

    g_funcs[tfi].name_hash = fnv1a_cstr("__ficsh_alloc_thunk") ^ ((target as u64) * (2654435761 as u64))
    g_funcs[tfi].mod_hash  = 0 as u64
    g_funcs[tfi].name_ptr  = "__ficsh_alloc_thunk"
    g_funcs[tfi].name_len  = 19
    g_funcs[tfi].ret_tid   = rtid
    g_funcs[tfi].param_start = pstart
    g_funcs[tfi].param_cnt = pcnt
    g_funcs[tfi].abi       = g_funcs[target].abi
    g_funcs[tfi].inline_hint = InlineHint.Never
    g_funcs[tfi].is_hot    = 0
    g_funcs[tfi].is_cold   = 0
    g_funcs[tfi].alloc_role = AllocRole.None
    g_funcs[tfi].alloc_arg = 0
    g_funcs[tfi].defined   = 1
    g_funcs[tfi].is_runtime_fn = 1
    g_funcs[tfi].addr_taken = 1
    g_funcs[tfi].thunk_fn_p1 = 0

    // Create parameter local slots
    all_slots_ensure_cap(g_all_slot_cnt + pcnt + 1)
    let sbase = g_all_slot_cnt
    var k: i64 = 0
    while k < pcnt {
        let idx = g_all_slot_cnt
        g_all_slot_cnt += 1
        g_all_slots[idx].name_hash = 0 as u64
        g_all_slots[idx].type_id   = g_fn_params[pstart + k].type_id
        g_all_slots[idx].stack_off = 0
        g_all_slots[idx].addr_taken = 0
        g_all_slots[idx].home_vreg = -1
        g_all_slots[idx].is_param  = 1
        g_all_slots[idx].param_idx = k
        g_all_slots[idx].is_const  = 0
        k += 1
    }
    g_funcs[tfi].slot_start = sbase
    g_funcs[tfi].slot_count = pcnt

    let ir_s = g_ir_cnt
    var vc: i64 = 0
    var pv: [16]i64
    k = 0
    while k < pcnt && k < 16 {
        let v = vc; vc += 1
        pv[k] = v
        ir_emit(IROp.SlotLoad, v, -1, -1, k, g_fn_params[pstart + k].type_id)
        k += 1
    }

    let dom32 = mem_rt_dom32(g_funcs[target].alloc_domain)

    // Pre-call hook for @free / @realloc
    if role == AllocRole.Free && rarg >= 0 && rarg < pcnt && rarg < 16 && g_rt_fn_on_free >= 0 {
        let lv = vc; vc += 1
        let dv = vc; vc += 1
        ir_emit(IROp.ConstI, lv, -1, -1, 0, TID_I64)
        ir_emit(IROp.ConstI, dv, -1, -1, dom32, TID_I64)
        ir_emit(IROp.Arg, -1, pv[rarg], -1, 0, TID_PTR_U8)
        ir_emit(IROp.Arg, -1, lv, -1, 1, TID_I64)
        ir_emit(IROp.Arg, -1, dv, -1, 2, TID_I64)
        let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_on_free, TID_VOID)
        g_ir[hc].aux = 3
    } else if role == AllocRole.Realloc && rarg >= 0 && rarg < pcnt && rarg < 16 && g_rt_fn_pre_realloc >= 0 {
        let lv = vc; vc += 1
        let dv = vc; vc += 1
        ir_emit(IROp.ConstI, lv, -1, -1, 0, TID_I64)
        ir_emit(IROp.ConstI, dv, -1, -1, dom32, TID_I64)
        ir_emit(IROp.Arg, -1, pv[rarg], -1, 0, TID_PTR_U8)
        ir_emit(IROp.Arg, -1, lv, -1, 1, TID_I64)
        ir_emit(IROp.Arg, -1, dv, -1, 2, TID_I64)
        let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_pre_realloc, TID_VOID)
        g_ir[hc].aux = 3
    }

    // Forward call to target
    k = 0
    while k < pcnt && k < 16 {
        ir_emit(IROp.Arg, -1, pv[k], -1, k, g_fn_params[pstart + k].type_id)
        k += 1
    }
    var rv: i64 = -1
    if rtid != TID_VOID { rv = vc; vc += 1 }
    let tc = ir_emit(IROp.Call, rv, -1, -1, target, rtid)
    g_ir[tc].aux = pcnt

    // Post-call hook for @alloc / @realloc
    if (role == AllocRole.Alloc || role == AllocRole.Realloc) && rv >= 0 && g_rt_fn_on_alloc >= 0 {
        var sz_v: i64 = -1
        var sidx: i64 = -1
        if g_funcs[target].alloc_size_arg_p1 > 0 { sidx = g_funcs[target].alloc_size_arg_p1 - 1 }
        else if role == AllocRole.Alloc   { sidx = 0 }
        else if role == AllocRole.Realloc { sidx = 1 }
        if sidx >= 0 && sidx < pcnt && sidx < 16 && type_is_int(g_fn_params[pstart + sidx].type_id) {
            sz_v = pv[sidx]
        }
        if sz_v < 0 {
            sz_v = vc; vc += 1
            ir_emit(IROp.ConstI, sz_v, -1, -1, 0, TID_I64)
        }
        let lv = vc; vc += 1
        let dv = vc; vc += 1
        ir_emit(IROp.ConstI, lv, -1, -1, 0, TID_I64)
        ir_emit(IROp.ConstI, dv, -1, -1, dom32, TID_I64)
        ir_emit(IROp.Arg, -1, rv, -1, 0, TID_PTR_U8)
        ir_emit(IROp.Arg, -1, sz_v, -1, 1, TID_I64)
        ir_emit(IROp.Arg, -1, lv, -1, 2, TID_I64)
        ir_emit(IROp.Arg, -1, dv, -1, 3, TID_I64)
        let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_on_alloc, TID_VOID)
        g_ir[hc].aux = 4
    }

    ir_emit(IROp.Ret, -1, rv, -1, 0, rtid)
    g_funcs[tfi].ir_start = ir_s
    g_funcs[tfi].ir_count = g_ir_cnt - ir_s
    g_funcs[tfi].vreg_count = vc
    g_funcs[tfi].label_count = 0
    return tfi
}

// Pre-pass: mark addr_taken on all LeaFn targets & rewrite LeaFn of @alloc/@free/@realloc to wrapper thunks
fn mem_rt_prepare_leafns() {
    let orig_fcnt = g_func_cnt
    var fi: i64 = 0
    while fi < orig_fcnt {
        if g_funcs[fi].defined != 0 && g_funcs[fi].is_runtime_fn == 0 {
            let start = g_funcs[fi].ir_start
            let cnt   = g_funcs[fi].ir_count
            var i: i64 = 0
            while i < cnt {
                let inst = &g_ir[start + i]
                if inst.op == IROp.LeaFn && inst.imm >= 0 && inst.imm < orig_fcnt {
                    g_funcs[inst.imm].addr_taken = 1
                    let role = g_funcs[inst.imm].alloc_role
                    if role == AllocRole.Alloc || role == AllocRole.Free || role == AllocRole.Realloc {
                        inst.imm = mem_rt_get_or_make_thunk(inst.imm)
                    }
                }
                i += 1
            }
        }
        fi += 1
    }
}

// Upgrade Add/Sub/Mul/Shl instructions in current emitted BB feeding an @alloc/@realloc size to *OvfTrap
fn mem_rt_upgrade_size_ovf(new_start: i64, sz_v: i64, line: i64) {
    if sz_v < 0 { return }
    var wl: [8]i64
    var wcnt: i64 = 1
    wl[0] = sz_v
    var swl: [4]i64
    var swcnt: i64 = 0
    var pos = g_ir_cnt - 1
    var steps: i64 = 0
    while pos >= new_start && steps < 32 {
        let inst = &g_ir[pos]
        let op = inst.op
        if op == IROp.Label || op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ ||
           op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall {
            break
        }
        if op == IROp.SlotStore && inst.a >= 0 {
            var si: i64 = 0
            while si < swcnt {
                if swl[si] == inst.imm {
                    if wcnt < 8 { wl[wcnt] = inst.a; wcnt += 1 }
                    swl[si] = swl[swcnt - 1]
                    swcnt -= 1
                    break
                }
                si += 1
            }
        } else if inst.dst >= 0 {
            var matched: bool = false
            var wi: i64 = 0
            while wi < wcnt {
                if wl[wi] == inst.dst { matched = true; break }
                wi += 1
            }
            if matched {
                if op == IROp.Add || op == IROp.Sub || op == IROp.Mul || op == IROp.Shl {
                    if op == IROp.Add      { inst.op = IROp.AddOvfTrap }
                    else if op == IROp.Sub { inst.op = IROp.SubOvfTrap }
                    else if op == IROp.Mul { inst.op = IROp.MulOvfTrap }
                    else                   { inst.op = IROp.ShlOvfTrap }
                    inst.imm = line
                    inst.aux = type_is_unsigned(inst.tid) as i64
                    g_stat_ovf_emitted += 1
                    if inst.a >= 0 && wcnt < 8 { wl[wcnt] = inst.a; wcnt += 1 }
                    if inst.b >= 0 && wcnt < 8 { wl[wcnt] = inst.b; wcnt += 1 }
                } else if (op == IROp.Mov || op == IROp.Cast) && inst.a >= 0 && wcnt < 8 {
                    wl[wcnt] = inst.a; wcnt += 1
                } else if op == IROp.SlotLoad && inst.imm >= 0 && swcnt < 4 {
                    swl[swcnt] = inst.imm; swcnt += 1
                }
            }
        }
        pos -= 1
        steps += 1
    }
}

fn mem_rt_instrument_fn(fi: i64) {
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    if cnt <= 0 { return }
    let fn_p = g_funcs[fi].name_ptr
    let fn_l = g_funcs[fi].name_len
    let is_alloc_impl = str_eq_cstr(fn_p, fn_l, "heap_alloc") ||
                        str_eq_cstr(fn_p, fn_l, "heap_alloc_zeroed") ||
                        str_eq_cstr(fn_p, fn_l, "heap_alloc_unguarded") ||
                        str_eq_cstr(fn_p, fn_l, "heap_alloc_slow_ug") ||
                        str_eq_cstr(fn_p, fn_l, "heap_free") ||
                        str_eq_cstr(fn_p, fn_l, "heap_free_unguarded") ||
                        str_eq_cstr(fn_p, fn_l, "heap_realloc") ||
                        str_eq_cstr(fn_p, fn_l, "heap_alloc_slow") ||
                        str_eq_cstr(fn_p, fn_l, "heap_slab_grow") ||
                        str_eq_cstr(fn_p, fn_l, "heap_bibop_grow") ||
                        str_eq_cstr(fn_p, fn_l, "heap_bibop_set_meta") ||
                        str_eq_cstr(fn_p, fn_l, "heap_quarantine_flush") ||
                        str_eq_cstr(fn_p, fn_l, "heap_large_q_push") ||
                        str_eq_cstr(fn_p, fn_l, "heap_mmap_raw") ||
                        str_eq_cstr(fn_p, fn_l, "heap_free_large") ||
                        str_eq_cstr(fn_p, fn_l, "arena_q_push") ||
                        str_eq_cstr(fn_p, fn_l, "arena_unmap") ||
                        str_eq_cstr(fn_p, fn_l, "mem_copy_bytes") ||
                        str_eq_cstr(fn_p, fn_l, "mem_set_bytes") ||
                        str_eq_cstr(fn_p, fn_l, "mem_cmp_bytes") ||
                        str_eq_cstr(fn_p, fn_l, "os_mmap") ||
                        str_eq_cstr(fn_p, fn_l, "os_munmap") ||
                        str_eq_cstr(fn_p, fn_l, "sys_mmap") ||
                        str_eq_cstr(fn_p, fn_l, "sys_munmap") ||
                        (g_funcs[fi].alloc_flags & (MF_REGION_INIT | MF_REGION_ALLOC | MF_REGION_RESET | MF_REGION_DESTROY)) != 0
    let skip_internal_alloc_hooks = str_eq_cstr(fn_p, fn_l, "heap_alloc") ||
                                    ((g_funcs[fi].alloc_role == AllocRole.Alloc || g_funcs[fi].alloc_role == AllocRole.Free) && g_funcs[fi].alloc_domain != (0 as u64)) ||
                                    str_eq_cstr(fn_p, fn_l, "heap_alloc_zeroed") ||
                                    str_eq_cstr(fn_p, fn_l, "heap_alloc_unguarded") ||
                                    str_eq_cstr(fn_p, fn_l, "heap_alloc_slow_ug") ||
                                    str_eq_cstr(fn_p, fn_l, "heap_alloc_slow") ||
                                    str_eq_cstr(fn_p, fn_l, "heap_free") ||
                                    str_eq_cstr(fn_p, fn_l, "heap_free_unguarded") ||
                                    str_eq_cstr(fn_p, fn_l, "heap_slab_grow") ||
                                    str_eq_cstr(fn_p, fn_l, "heap_bibop_grow") ||
                                    str_eq_cstr(fn_p, fn_l, "heap_bibop_set_meta") ||
                                    str_eq_cstr(fn_p, fn_l, "heap_quarantine_flush") ||
                                    str_eq_cstr(fn_p, fn_l, "heap_large_q_push") ||
                                    str_eq_cstr(fn_p, fn_l, "heap_mmap_raw") ||
                                    str_eq_cstr(fn_p, fn_l, "heap_free_large") ||
                                    str_eq_cstr(fn_p, fn_l, "arena_q_push") ||
                                    str_eq_cstr(fn_p, fn_l, "arena_unmap") ||
                                    str_eq_cstr(fn_p, fn_l, "os_mmap") ||
                                    str_eq_cstr(fn_p, fn_l, "os_munmap") ||
                                    str_eq_cstr(fn_p, fn_l, "sys_mmap") ||
                                    str_eq_cstr(fn_p, fn_l, "sys_munmap") ||
                                    str_eq_cstr(fn_p, fn_l, "arena_init") ||
                                    str_eq_cstr(fn_p, fn_l, "arena_destroy") ||
                                    str_eq_cstr(fn_p, fn_l, "arena_reset") ||
                                    str_eq_cstr(fn_p, fn_l, "arena_push")
    let want_memchk = (g_mem_mode == 2 || g_mem_mode == 3 || g_mem_mode == 5)
    let want_prov   = (g_mem_mode == 3 || g_mem_mode == 5)
    let want_tsan   = (g_mem_mode >= 4)
    let fn_mflags = g_funcs[fi].alloc_flags
    let is_tsan_skip_acc  = is_alloc_impl || ma_is_sync_stdlib(fi)
    let is_tsan_skip_sync = is_alloc_impl ||
                            (fn_mflags & (MF_LOCK_ACQ | MF_LOCK_TRY | MF_LOCK_REL)) != 0 ||
                            str_eq_cstr(fn_p, fn_l, "sync_tsan_trampoline") ||
                            str_eq_cstr(fn_p, fn_l, "thread_spawn_raw")
    let skip_res_lck_hooks = is_alloc_impl ||
                             (fn_mflags & (MF_REGION_INIT | MF_REGION_ALLOC | MF_REGION_RESET | MF_REGION_DESTROY |
                                           MF_RES_ACQUIRE | MF_RES_RELEASE | MF_RES_USE |
                                           MF_LOCK_ACQ | MF_LOCK_TRY | MF_LOCK_REL |
                                           MF_THREAD_SPAWN | MF_THREAD_JOIN | MF_THREAD_DETACH)) != 0 ||
                             str_eq_cstr(fn_p, fn_l, "cond_wait")
    let use_prf = (g_mem_audit != 0 && g_mem_no_proof_elision == 0)
    var vc = g_funcs[fi].vreg_count
    let orig_scnt = g_funcs[fi].slot_count
    let orig_sstart = g_funcs[fi].slot_start

    var own_free_slot: i64 = -1
    if g_funcs[fi].alloc_role == AllocRole.Free {
        var osi: i64 = 0
        while osi < orig_scnt {
            let osl = &g_all_slots[orig_sstart + osi]
            if osl.is_param != 0 && osl.param_idx == g_funcs[fi].alloc_arg {
                own_free_slot = osi
                break
            }
            osi += 1
        }
    }

    mem_rt_ensure_vreg_cap(vc + 64)
    mem_rt_ensure_slot_cap(orig_scnt + 64)

    g_rt_cur_bb_gen += 1
    var v: i64 = 0
    while v < vc {
        g_rt_v_static[v] = 0
        g_rt_v_slot[v] = -1
        g_rt_v_full_init[v] = 0
        g_rt_v_zero[v] = 0
        g_rt_v_stk_obj[v] = -1
        g_rt_v_gen[v] = 0
        v += 1
    }
    var si: i64 = 0
    while si < orig_scnt {
        g_rt_s_static[si] = 0
        g_rt_s_full_init[si] = 0
        g_rt_s_shadow_pb[si] = -1
        g_rt_s_stk_need[si] = 0
        g_rt_s_pbase[si] = -1
        g_rt_s_gen[si] = 0
        si += 1
    }

    // Pre-scan function for stack-object pointer arithmetic, labels, and pointer arithmetic
    var has_labels: bool = false
    var has_ptr_arith: bool = false
    var stk_push_cnt: i64 = 0
    if want_memchk && !is_alloc_impl {
        var pi: i64 = 0
        while pi < cnt {
            let pinst = &g_ir[start + pi]
            let pop = pinst.op
            if pop == IROp.Label {
                has_labels = true
            } else if pop == IROp.LeaLocal && pinst.dst >= 0 && pinst.imm >= 0 && pinst.imm < orig_scnt {
                g_rt_v_stk_obj[pinst.dst] = pinst.imm
                g_rt_v_pbase[pinst.dst] = 0
            } else if pop == IROp.SlotStore && pinst.imm >= 0 && pinst.imm < orig_scnt && pinst.a >= 0 {
                g_rt_s_pbase[pinst.imm] = g_rt_v_stk_obj[pinst.a]
            } else if pop == IROp.SlotLoad && pinst.dst >= 0 && pinst.imm >= 0 && pinst.imm < orig_scnt {
                g_rt_v_stk_obj[pinst.dst] = g_rt_s_pbase[pinst.imm]
                if g_rt_s_pbase[pinst.imm] >= 0 { g_rt_v_pbase[pinst.dst] = 0 }
            } else if (pop == IROp.Mov || pop == IROp.Cast) && pinst.dst >= 0 && pinst.a >= 0 {
                g_rt_v_stk_obj[pinst.dst] = g_rt_v_stk_obj[pinst.a]
                g_rt_v_pbase[pinst.dst] = g_rt_v_pbase[pinst.a]
            } else if (pop == IROp.Add || pop == IROp.Sub) && pinst.dst >= 0 && pinst.a >= 0 {
                if type_is_ptr(pinst.tid) { has_ptr_arith = true }
                if g_rt_v_stk_obj[pinst.a] >= 0 {
                    g_rt_v_stk_obj[pinst.dst] = g_rt_v_stk_obj[pinst.a]
                    g_rt_v_pbase[pinst.dst] = 1
                }
            } else if (pop == IROp.Load || pop == IROp.Store || (pop >= IROp.AtomicLoad && pop <= IROp.AtomicFetchXor)) && pinst.a >= 0 {
                let ss = g_rt_v_stk_obj[pinst.a]
                if ss >= 0 && g_rt_v_pbase[pinst.a] != 0 && !(use_prf && (pinst.proof & PRF_INBOUNDS) != 0) {
                    if g_rt_s_stk_need[ss] == 0 {
                        let stid = g_all_slots[orig_sstart + ss].type_id
                        if type_sizeof(stid) > 0 {
                            g_rt_s_stk_need[ss] = 1
                            stk_push_cnt += 1
                        }
                    }
                }
            } else if pop == IROp.Arg && pinst.a >= 0 && g_rt_v_stk_obj[pinst.a] >= 0 {
                let ss = g_rt_v_stk_obj[pinst.a]
                if g_rt_s_stk_need[ss] == 0 {
                    let stid = g_all_slots[orig_sstart + ss].type_id
                    if type_is_array(stid) && type_sizeof(stid) > 0 {
                        g_rt_s_stk_need[ss] = 1
                        stk_push_cnt += 1
                    }
                }
            }
            pi += 1
        }
        // Reset scratch arrays used by pre-scan
        v = 0
        while v < vc {
            g_rt_v_pbase[v] = -1
            g_rt_v_stk_obj[v] = 0
            v += 1
        }
        si = 0
        while si < orig_scnt {
            g_rt_s_pbase[si] = -1
            si += 1
        }
    }

    // Allocate cross-BB shadow provenance-base slots in provenance/full (or when pushed stack objects cross labels)
    var scnt = orig_scnt
    var sstart = orig_sstart
    var use_shadow_pb: bool = false
    if !is_alloc_impl && has_labels && ((want_prov && has_ptr_arith) || stk_push_cnt > 0) {
        var sh_cnt: i64 = 0
        si = 0
        while si < orig_scnt {
            let sl = &g_all_slots[orig_sstart + si]
            if type_is_ptr(sl.type_id) && sl.addr_taken == 0 {
                sh_cnt += 1
            }
            si += 1
        }
        if sh_cnt > 0 {
            all_slots_ensure_cap(g_all_slot_cnt + orig_scnt + sh_cnt + 1)
            let nsbase = g_all_slot_cnt
            si = 0
            while si < orig_scnt {
                g_all_slots[nsbase + si] = g_all_slots[orig_sstart + si]
                si += 1
            }
            g_all_slot_cnt = nsbase + orig_scnt
            var sh_idx: i64 = 0
            si = 0
            while si < orig_scnt {
                let sl = &g_all_slots[nsbase + si]
                if type_is_ptr(sl.type_id) && sl.addr_taken == 0 {
                    let sh_slot = orig_scnt + sh_idx
                    let gidx = g_all_slot_cnt
                    g_all_slot_cnt += 1
                    g_all_slots[gidx].name_hash = 0 as u64
                    g_all_slots[gidx].type_id = TID_PTR_U8
                    g_all_slots[gidx].stack_off = 0
                    g_all_slots[gidx].addr_taken = 0
                    g_all_slots[gidx].home_vreg = -1
                    g_all_slots[gidx].is_param = 0
                    g_all_slots[gidx].param_idx = 0
                    g_all_slots[gidx].is_const = 0
                    g_rt_s_shadow_pb[si] = sh_slot
                    sh_idx += 1
                }
                si += 1
            }
            g_funcs[fi].slot_start = nsbase
            g_funcs[fi].slot_count = orig_scnt + sh_cnt
            sstart = nsbase
            scnt = orig_scnt + sh_cnt
            mem_rt_ensure_slot_cap(scnt + 16)
            var zi: i64 = orig_scnt
            while zi < scnt {
                g_rt_s_static[zi] = 0
                g_rt_s_full_init[zi] = 0
                g_rt_s_shadow_pb[zi] = -1
                g_rt_s_stk_need[zi] = 0
                g_rt_s_gen[zi] = 0
                zi += 1
            }
            use_shadow_pb = true
        }
    }

    let new_start = g_ir_cnt
    var pend_cnt: i64 = 0

    // Emit function-entry StackObjPush for registered stack objects and initialize shadow provenance slots
    if stk_push_cnt > 0 && g_rt_fn_stack_push >= 0 {
        si = 0
        while si < orig_scnt {
            if g_rt_s_stk_need[si] != 0 {
                let ssz = type_sizeof(g_all_slots[sstart + si].type_id)
                let av = vc; vc += 1
                mem_rt_ensure_vreg_cap(vc + 64)
                ir_emit(IROp.LeaLocal, av, -1, -1, si, TID_PTR_U8)
                let sp = ir_emit(IROp.StackObjPush, -1, av, -1, ssz, TID_VOID)
                g_ir[sp].aux = 0
            }
            si += 1
        }
    }
    if use_shadow_pb {
        var zero_sh_v: i64 = -1
        si = 0
        while si < orig_scnt {
            let sh = g_rt_s_shadow_pb[si]
            if sh >= 0 {
                if g_all_slots[sstart + si].is_param != 0 {
                    let pv = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.SlotLoad, pv, -1, -1, si, g_all_slots[sstart + si].type_id)
                    ir_emit(IROp.SlotStore, -1, pv, -1, sh, TID_PTR_U8)
                } else {
                    if zero_sh_v < 0 {
                        zero_sh_v = vc; vc += 1
                        mem_rt_ensure_vreg_cap(vc + 64)
                        ir_emit(IROp.ConstI, zero_sh_v, -1, -1, 0, TID_PTR_U8)
                    }
                    ir_emit(IROp.SlotStore, -1, zero_sh_v, -1, sh, TID_PTR_U8)
                }
            }
            si += 1
        }
    }

    var i: i64 = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        let op = inst.op

        if op == IROp.BoundsTrap {
            if use_prf && (inst.proof & PRF_INBOUNDS) != 0 {
                g_stat_prf_bounds += 1
                i += 1
                continue
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].aux = inst.aux
            g_ir[ni].line = inst.line
            g_ir[ni].proof = inst.proof
            i += 1
            continue
        }

        if op == IROp.Label || op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ {
            // O(1) BB-generation bump resets per-BB non-null & intra-block provenance base
            if op == IROp.Label {
                g_rt_cur_bb_gen += 1
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].aux = inst.aux
            g_ir[ni].sret = inst.sret
            g_ir[ni].line = inst.line
            i += 1
            continue
        }

        if op == IROp.ConstI {
            if inst.dst >= 0 {
                g_rt_v_zero[inst.dst] = (inst.imm == 0) as i64
                g_rt_v_static[inst.dst] = 0
                rt_set_v_bb(inst.dst, (inst.imm != 0) as i64, -1)
                g_rt_v_slot[inst.dst] = -1
                g_rt_v_full_init[inst.dst] = 0
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].line = inst.line
            i += 1
            continue
        }

        if op == IROp.LeaLocal || op == IROp.LeaGlobal || op == IROp.LeaRodata || op == IROp.LeaFn {
            if inst.dst >= 0 {
                g_rt_v_zero[inst.dst] = 0
                g_rt_v_full_init[inst.dst] = 0
                g_rt_v_slot[inst.dst] = -1
                if op == IROp.LeaLocal && inst.imm >= 0 && inst.imm < orig_scnt && g_rt_s_stk_need[inst.imm] != 0 {
                    g_rt_v_static[inst.dst] = 2
                    rt_set_v_bb(inst.dst, 1, inst.dst)
                } else {
                    g_rt_v_static[inst.dst] = 1
                    rt_set_v_bb(inst.dst, 1, -1)
                }
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].line = inst.line
            i += 1
            continue
        }

        if op == IROp.SlotStore {
            if inst.imm >= 0 && inst.imm < scnt && inst.a >= 0 {
                g_rt_s_static[inst.imm] = g_rt_v_static[inst.a]
                rt_set_s_bb(inst.imm, rt_get_v_nonnull(inst.a), rt_get_v_pbase(inst.a))
                g_rt_s_full_init[inst.imm] = g_rt_v_full_init[inst.a]
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].line = inst.line
            if use_shadow_pb && inst.imm >= 0 && inst.imm < orig_scnt && inst.a >= 0 {
                let sh = g_rt_s_shadow_pb[inst.imm]
                if sh >= 0 {
                    var pb_v = rt_get_v_pbase(inst.a)
                    if pb_v < 0 { pb_v = inst.a }
                    ir_emit(IROp.SlotStore, -1, pb_v, -1, sh, TID_PTR_U8)
                }
            }
            i += 1
            continue
        }
        if op == IROp.SlotLoad {
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].line = inst.line
            if inst.dst >= 0 && inst.imm >= 0 && inst.imm < scnt {
                g_rt_v_static[inst.dst] = g_rt_s_static[inst.imm]
                let spb = rt_get_s_pbase(inst.imm)
                rt_set_v_bb(inst.dst, rt_get_s_nonnull(inst.imm), spb)
                g_rt_v_full_init[inst.dst] = g_rt_s_full_init[inst.imm]
                g_rt_v_zero[inst.dst] = 0
                g_rt_v_slot[inst.dst] = inst.imm
                if use_shadow_pb && inst.imm < orig_scnt && spb < 0 {
                    let sh = g_rt_s_shadow_pb[inst.imm]
                    if sh >= 0 {
                        let pb_v = vc; vc += 1
                        mem_rt_ensure_vreg_cap(vc + 64)
                        ir_emit(IROp.SlotLoad, pb_v, -1, -1, sh, TID_PTR_U8)
                        rt_set_v_pbase(inst.dst, pb_v)
                        rt_set_s_pbase(inst.imm, pb_v)
                        g_rt_v_static[pb_v] = 0
                        rt_set_v_bb(pb_v, 0, -1)
                        g_rt_v_slot[pb_v] = -1
                    }
                }
            }
            i += 1
            continue
        }
        if op == IROp.Mov || op == IROp.Cast || op == IROp.Add || op == IROp.Sub {
            if inst.dst >= 0 && inst.a >= 0 {
                g_rt_v_static[inst.dst] = g_rt_v_static[inst.a]
                var d_nn: i64 = (g_rt_v_static[inst.a] != 0) as i64
                if op == IROp.Mov || op == IROp.Cast {
                    d_nn = rt_get_v_nonnull(inst.a)
                    g_rt_v_slot[inst.dst] = g_rt_v_slot[inst.a]
                    g_rt_v_zero[inst.dst] = g_rt_v_zero[inst.a]
                    g_rt_v_full_init[inst.dst] = g_rt_v_full_init[inst.a]
                } else {
                    g_rt_v_slot[inst.dst] = -1
                    g_rt_v_zero[inst.dst] = 0
                    g_rt_v_full_init[inst.dst] = g_rt_v_full_init[inst.a]
                }
                var d_pb = rt_get_v_pbase(inst.a)
                if d_pb < 0 && (op == IROp.Add || op == IROp.Sub) && g_rt_v_static[inst.a] != 1 {
                    d_pb = inst.a
                }
                rt_set_v_bb(inst.dst, d_nn, d_pb)
            }
            // PNVI-ae-udi runtime provenance hooks on unproven Ptr<->Int casts in provenance/full
            if op == IROp.Cast && want_prov && !is_alloc_impl && inst.a >= 0 {
                if type_is_ptr(inst.imm) && type_is_int(inst.tid) && g_rt_v_static[inst.a] == 0 && g_rt_v_zero[inst.a] == 0 {
                    if !(use_prf && (inst.proof & PRF_SAME_OBJ) != 0) && g_rt_fn_prov_expose >= 0 {
                        let pe = ir_emit(IROp.ProvExpose, -1, inst.a, -1, 0, TID_VOID)
                        g_ir[pe].aux = inst.line
                        g_ir[pe].line = inst.line
                    }
                }
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].aux = inst.aux
            g_ir[ni].line = inst.line
            g_ir[ni].proof = inst.proof
            if op == IROp.Cast && want_prov && !is_alloc_impl && inst.dst >= 0 && inst.a >= 0 {
                if type_is_int(inst.imm) && type_is_ptr(inst.tid) && g_rt_v_zero[inst.a] == 0 {
                    if !(use_prf && (inst.proof & PRF_SAME_OBJ) != 0) && g_rt_fn_prov_from_int >= 0 {
                        let pf = ir_emit(IROp.ProvFromInt, -1, inst.dst, -1, 0, TID_VOID)
                        g_ir[pf].aux = inst.line
                        g_ir[pf].line = inst.line
                    }
                    rt_set_v_pbase(inst.dst, inst.dst)
                }
            }
            i += 1
            continue
        }

        // Memory loads, stores & atomic memory ops: emit NullTrap + MemCheck/ProvCheck (with proof elision)
        if op == IROp.Load || op == IROp.Store || (op >= IROp.AtomicLoad && op <= IROp.AtomicFetchXor) {
            let is_wr: i64 = (op == IROp.Store || op == IROp.AtomicStore) as i64
            if inst.a >= 0 && g_rt_v_static[inst.a] == 2 {
                // Registered stack object: never null; check provenance bounds on derived pointer arithmetic
                if want_memchk && !is_alloc_impl {
                    let pb = rt_get_v_pbase(inst.a)
                    if pb >= 0 && pb != inst.a {
                        if use_prf && (inst.proof & PRF_INBOUNDS) != 0 {
                            g_stat_prf_memchk += 1
                        } else {
                            let asz = type_sizeof(inst.tid)
                            let pc = ir_emit(IROp.ProvCheck, -1, pb, inst.a, asz, TID_VOID)
                            g_ir[pc].aux = (inst.line & 536870911) | (is_wr << 30) | (1 << 29)
                            g_ir[pc].line = inst.line
                            g_ir[pc].proof = inst.proof
                            g_stat_memchk_emitted += 1
                        }
                    }
                }
            } else if inst.a >= 0 && g_rt_v_static[inst.a] == 0 {
                var null_chk_v = inst.a
                let apb = rt_get_v_pbase(inst.a)
                if apb >= 0 { null_chk_v = apb }
                let nslot = g_rt_v_slot[null_chk_v]
                if use_prf && (inst.proof & PRF_NONNULL) != 0 {
                    rt_set_v_nonnull(null_chk_v, 1)
                    if nslot >= 0 && nslot < scnt { rt_set_s_nonnull(nslot, 1) }
                    g_stat_prf_null += 1
                } else if rt_get_v_nonnull(null_chk_v) == 0 && (nslot < 0 || rt_get_s_nonnull(nslot) == 0) {
                    let nt = ir_emit(IROp.NullTrap, -1, null_chk_v, -1, inst.line, TID_VOID)
                    g_ir[nt].line = inst.line
                    rt_set_v_nonnull(null_chk_v, 1)
                    if nslot >= 0 && nslot < scnt { rt_set_s_nonnull(nslot, 1) }
                    g_stat_null_emitted += 1
                } else {
                    g_stat_null_elim += 1
                }
                if want_memchk && !is_alloc_impl {
                    let init_elide_ok = ((inst.proof & PRF_INIT) != 0) || (is_wr != 0 && g_rt_v_full_init[inst.a] != 0)
                    if !want_prov {
                        if use_prf && (inst.proof & (PRF_LIVE | PRF_INBOUNDS)) == (PRF_LIVE | PRF_INBOUNDS) && init_elide_ok {
                            g_stat_prf_memchk += 1
                        } else {
                            let asz = type_sizeof(inst.tid)
                            let mc = ir_emit(IROp.MemCheck, -1, inst.a, -1, asz, TID_VOID)
                            g_ir[mc].aux = (inst.line & 536870911) | (is_wr << 30)
                            g_ir[mc].line = inst.line
                            g_ir[mc].proof = inst.proof
                            g_stat_memchk_emitted += 1
                        }
                    } else {
                        if use_prf && (inst.proof & (PRF_LIVE | PRF_INBOUNDS | PRF_SAME_OBJ)) == (PRF_LIVE | PRF_INBOUNDS | PRF_SAME_OBJ) && init_elide_ok {
                            g_stat_prf_memchk += 1
                        } else {
                            let asz = type_sizeof(inst.tid)
                            if apb >= 0 && apb != inst.a {
                                let pc = ir_emit(IROp.ProvCheck, -1, apb, inst.a, asz, TID_VOID)
                                g_ir[pc].aux = (inst.line & 536870911) | (is_wr << 30)
                                g_ir[pc].line = inst.line
                                g_ir[pc].proof = inst.proof
                            } else {
                                let mc = ir_emit(IROp.MemCheck, -1, inst.a, -1, asz, TID_VOID)
                                g_ir[mc].aux = (inst.line & 536870911) | (is_wr << 30)
                                g_ir[mc].line = inst.line
                                g_ir[mc].proof = inst.proof
                            }
                            g_stat_memchk_emitted += 1
                        }
                    }
                }
            }
            // In provenance/full modes, verify spatial provenance of derived pointer values stored to memory
            if op == IROp.Store && want_prov && !is_alloc_impl && inst.b >= 0 && type_is_ptr(inst.tid) &&
               g_rt_v_static[inst.b] == 0 && !(use_prf && (inst.proof & PRF_SAME_OBJ) != 0) {
                let vpb = rt_get_v_pbase(inst.b)
                if vpb >= 0 && vpb != inst.b {
                    let pc2 = ir_emit(IROp.ProvCheck, -1, vpb, inst.b, 0, TID_VOID)
                    g_ir[pc2].aux = (inst.line & 536870911)
                    g_ir[pc2].line = inst.line
                    g_ir[pc2].proof = inst.proof
                }
            }
            let is_atom_op: i64 = (op >= IROp.AtomicLoad && op <= IROp.AtomicFetchXor) as i64
            let is_wr_tsan: i64 = (op == IROp.Store || op == IROp.AtomicStore || (op >= IROp.AtomicXchg && op <= IROp.AtomicFetchXor)) as i64
            // TSan pre-op release HB edge for Release/AcqRel/SeqCst atomic writes/RMWs
            if want_tsan && !is_tsan_skip_sync && is_atom_op != 0 && g_rt_fn_tsan_sync_rel >= 0 && inst.a >= 0 {
                if (op == IROp.AtomicStore || (op >= IROp.AtomicXchg && op <= IROp.AtomicFetchXor)) &&
                   (inst.imm == ATOMIC_RELEASE || inst.imm >= ATOMIC_ACQ_REL) {
                    ir_emit(IROp.Arg, -1, inst.a, -1, 0, TID_PTR_U8)
                    let hr = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_tsan_sync_rel, TID_VOID)
                    g_ir[hr].aux = 1
                }
            }
            // Proof-elided FastTrack TSan RaceCheck (elided on PRF_THREAD_LOCAL & single-threaded modules)
            if want_tsan && !is_tsan_skip_acc && g_rt_fn_race_check >= 0 && inst.a >= 0 {
                if use_prf && ((inst.proof & PRF_THREAD_LOCAL) != 0 || g_ma_prog_mt == 0) {
                    g_stat_prf_race += 1
                } else {
                    var rc_ptr_v = inst.a
                    if (op == IROp.Load || op == IROp.Store) && inst.imm != 0 {
                        let off_v = vc; vc += 1
                        let eff_v = vc; vc += 1
                        mem_rt_ensure_vreg_cap(vc + 64)
                        ir_emit(IROp.ConstI, off_v, -1, -1, inst.imm, TID_I64)
                        ir_emit(IROp.Add, eff_v, inst.a, off_v, 0, TID_PTR_U8)
                        rc_ptr_v = eff_v
                    }
                    var rsz = type_sizeof(inst.tid)
                    if rsz <= 0 { rsz = 8 }
                    let rflg = (is_wr_tsan << 30) | (is_atom_op << 29) | (rsz & 65535)
                    let rc = ir_emit(IROp.RaceCheck, -1, rc_ptr_v, -1, rflg, TID_VOID)
                    g_ir[rc].aux = inst.line
                    g_ir[rc].line = inst.line
                }
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].aux = inst.aux
            g_ir[ni].sret = inst.sret
            g_ir[ni].line = inst.line
            g_ir[ni].proof = inst.proof
            // TSan post-op acquire HB edge for Acquire/AcqRel/SeqCst atomic loads/RMWs
            if want_tsan && !is_tsan_skip_sync && is_atom_op != 0 && g_rt_fn_tsan_sync_acq >= 0 && inst.a >= 0 {
                if (op == IROp.AtomicLoad || (op >= IROp.AtomicXchg && op <= IROp.AtomicFetchXor)) &&
                   (inst.imm == ATOMIC_ACQUIRE || inst.imm >= ATOMIC_ACQ_REL) {
                    let c1 = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.ConstI, c1, -1, -1, 1, TID_I64)
                    ir_emit(IROp.Arg, -1, inst.a, -1, 0, TID_PTR_U8)
                    ir_emit(IROp.Arg, -1, c1, -1, 1, TID_I64)
                    let ha = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_tsan_sync_acq, TID_VOID)
                    g_ir[ha].aux = 2
                }
            }
            i += 1
            continue
        }

        // AtomicFence: establish TSan fence HB edge for Release/Acquire/AcqRel/SeqCst fences
        if op == IROp.AtomicFence {
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].aux = inst.aux
            g_ir[ni].line = inst.line
            if want_tsan && !is_tsan_skip_sync && g_rt_fn_tsan_fence >= 0 && inst.imm != 0 {
                let ov = vc; vc += 1
                mem_rt_ensure_vreg_cap(vc + 64)
                ir_emit(IROp.ConstI, ov, -1, -1, inst.imm, TID_I64)
                ir_emit(IROp.Arg, -1, ov, -1, 0, TID_I64)
                let hf = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_tsan_fence, TID_VOID)
                g_ir[hf].aux = 1
            }
            i += 1
            continue
        }

        // Bulk memory ops (Memcpy / Memzero): check full byte range in strict/provenance/full unless proven safe
        if op == IROp.Memcpy || op == IROp.Memzero {
            if want_memchk && !is_alloc_impl && inst.imm > 0 {
                let dst_full = (inst.a >= 0 && g_rt_v_full_init[inst.a] != 0)
                let dst_elide = use_prf && (inst.proof & (PRF_LIVE | PRF_INBOUNDS)) == (PRF_LIVE | PRF_INBOUNDS) && dst_full
                let src_elide = use_prf && (inst.proof & (PRF_LIVE | PRF_INBOUNDS | PRF_INIT)) == (PRF_LIVE | PRF_INBOUNDS | PRF_INIT)
                if inst.a >= 0 && g_rt_v_static[inst.a] == 0 {
                    if dst_elide {
                        g_stat_prf_memchk += 1
                    } else {
                        let mr = ir_emit(IROp.MemCheckRange, -1, inst.a, -1, (inst.imm << 4) | 1, TID_VOID)
                        g_ir[mr].aux = inst.line
                        g_ir[mr].line = inst.line
                        g_stat_memchk_emitted += 1
                    }
                }
                if op == IROp.Memcpy && inst.b >= 0 && g_rt_v_static[inst.b] == 0 {
                    if src_elide {
                        g_stat_prf_memchk += 1
                    } else {
                        let mr2 = ir_emit(IROp.MemCheckRange, -1, inst.b, -1, (inst.imm << 4) | 0, TID_VOID)
                        g_ir[mr2].aux = inst.line
                        g_ir[mr2].line = inst.line
                        g_stat_memchk_emitted += 1
                    }
                }
            }
            if want_tsan && !is_tsan_skip_acc && g_rt_fn_tsan_range >= 0 && inst.imm > 0 {
                if use_prf && ((inst.proof & PRF_THREAD_LOCAL) != 0 || g_ma_prog_mt == 0) {
                    g_stat_prf_race += 1
                } else {
                    let lenv = vc; vc += 1
                    let wrv = vc; vc += 1
                    let lnv = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.ConstI, lenv, -1, -1, inst.imm, TID_I64)
                    ir_emit(IROp.ConstI, wrv, -1, -1, 1, TID_I64)
                    ir_emit(IROp.ConstI, lnv, -1, -1, inst.line, TID_I64)
                    if inst.a >= 0 {
                        ir_emit(IROp.Arg, -1, inst.a, -1, 0, TID_PTR_U8)
                        ir_emit(IROp.Arg, -1, lenv, -1, 1, TID_I64)
                        ir_emit(IROp.Arg, -1, wrv, -1, 2, TID_I64)
                        ir_emit(IROp.Arg, -1, lnv, -1, 3, TID_I64)
                        let h1 = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_tsan_range, TID_VOID)
                        g_ir[h1].aux = 4
                    }
                    if op == IROp.Memcpy && inst.b >= 0 {
                        let rdv = vc; vc += 1
                        mem_rt_ensure_vreg_cap(vc + 64)
                        ir_emit(IROp.ConstI, rdv, -1, -1, 0, TID_I64)
                        ir_emit(IROp.Arg, -1, inst.b, -1, 0, TID_PTR_U8)
                        ir_emit(IROp.Arg, -1, lenv, -1, 1, TID_I64)
                        ir_emit(IROp.Arg, -1, rdv, -1, 2, TID_I64)
                        ir_emit(IROp.Arg, -1, lnv, -1, 3, TID_I64)
                        let h2 = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_tsan_range, TID_VOID)
                        g_ir[h2].aux = 4
                    }
                }
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].aux = inst.aux
            g_ir[ni].sret = inst.sret
            g_ir[ni].line = inst.line
            g_ir[ni].proof = inst.proof
            i += 1
            continue
        }

        // Buffer Arg instructions so we can inspect/hook @alloc, @free, @realloc
        if op == IROp.Arg {
            pass_arg_reserve(pend_cnt + 1)
            g_pass_arg_a[pend_cnt] = start + i
            pend_cnt += 1
            i += 1
            continue
        }

        if op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall {
            var role_arg: i64 = 0
            let role = audit_call_role(inst, &role_arg)
            let cfl = ma_call_flags(inst)
            let rarg_idx = ma_call_res_arg(inst)
            let rkind32 = mem_rt_dom32(ma_call_res_kind(inst))
            let rfail = ma_call_res_fail(inst)
            let elide_res = use_prf && (inst.proof & PRF_RES_BALANCED) != 0
            let do_alloc_hooks = !skip_internal_alloc_hooks
            let do_res_hooks = !skip_res_lck_hooks && !elide_res

            if (role == AllocRole.Alloc || role == AllocRole.Free || role == AllocRole.Realloc) && do_alloc_hooks {
                g_rt_program_has_allocs = 1
            }
            if !skip_res_lck_hooks && (cfl & (MF_REGION_INIT | MF_REGION_ALLOC)) != 0 {
                g_rt_program_has_allocs = 1
            }
            if do_res_hooks && (cfl & (MF_RES_ACQUIRE | MF_THREAD_SPAWN | MF_LOCK_ACQ | MF_LOCK_TRY)) != 0 {
                g_rt_program_has_allocs = 1
            }

            // Capture size arg, free ptr arg, region/resource/lock args, and FFI contracts BEFORE flushing args
            var free_ptr_v: i64 = -1
            if (role == AllocRole.Free || role == AllocRole.Realloc) && role_arg >= 0 && role_arg < pend_cnt {
                free_ptr_v = g_ir[g_pass_arg_a[role_arg]].a
            }
            var alloc_sz_v: i64 = -1
            if role == AllocRole.Alloc || role == AllocRole.Realloc || (cfl & MF_REGION_ALLOC) != 0 {
                var eff_r = role
                if eff_r == AllocRole.None { eff_r = AllocRole.Alloc }
                let sidx = ma_call_size_arg(inst, eff_r)
                if sidx >= 0 && sidx < pend_cnt {
                    let sa = &g_ir[g_pass_arg_a[sidx]]
                    if type_is_int(sa.tid) { alloc_sz_v = sa.a }
                }
            }
            var res_arg_v: i64 = -1
            if rarg_idx >= 0 && rarg_idx < pend_cnt {
                res_arg_v = g_ir[g_pass_arg_a[rarg_idx]].a
            }

            var cc_k: [8]i64
            var cc_p: [8]i64
            var cc_l: [8]i64
            var cc_cnt: i64 = 0
            if g_mem_mode >= 2 && !is_alloc_impl && (op == IROp.Call || op == IROp.CallExtern) {
                cc_cnt = ma_get_call_contracts(inst, &cc_k[0], &cc_p[0], &cc_l[0])
            }
            var has_cstr_write: bool = false
            if cc_cnt > 0 {
                var ci0: i64 = 0
                while ci0 < cc_cnt {
                    if cc_k[ci0] == MC_WRITES_CSTR { has_cstr_write = true; break }
                    ci0 += 1
                }
            }

            var ext_ptrs: [8]i64
            var ext_pcnt: i64 = 0
            if op == IROp.CallExtern && role == AllocRole.None && g_mem_mode >= 2 && !is_alloc_impl && (cc_cnt == 0 || has_cstr_write) {
                var ep: i64 = 0
                while ep < pend_cnt && ext_pcnt < 8 {
                    let ea = &g_ir[g_pass_arg_a[ep]]
                    if type_is_ptr(ea.tid) && ea.a >= 0 && g_rt_v_static[ea.a] == 0 {
                        ext_ptrs[ext_pcnt] = ea.a
                        ext_pcnt += 1
                    }
                    ep += 1
                }
            }

            // Emit pre-call FFI MemCheckRange for @reads / @writes / @inout contracts (elided when proven)
            if want_memchk && cc_cnt > 0 && !(use_prf && (inst.proof & (PRF_INBOUNDS | PRF_LIVE)) == (PRF_INBOUNDS | PRF_LIVE)) {
                var ci: i64 = 0
                while ci < cc_cnt {
                    let ck = cc_k[ci]
                    if ck == MC_READS || ck == MC_WRITES || ck == MC_INOUT {
                        let pa_i = cc_p[ci]
                        let la_i = cc_l[ci]
                        if pa_i >= 0 && pa_i < pend_cnt && la_i >= 0 && la_i < pend_cnt {
                            let pv = g_ir[g_pass_arg_a[pa_i]].a
                            let lv = g_ir[g_pass_arg_a[la_i]].a
                            if pv >= 0 && lv >= 0 && g_rt_v_static[pv] != 1 {
                                if ck == MC_READS || ck == MC_INOUT {
                                    let mr = ir_emit(IROp.MemCheckRange, -1, pv, lv, 0, TID_VOID)
                                    g_ir[mr].aux = inst.line
                                    g_ir[mr].line = inst.line
                                    g_stat_memchk_emitted += 1
                                }
                                if ck == MC_WRITES || ck == MC_INOUT {
                                    let mr2 = ir_emit(IROp.MemCheckRange, -1, pv, lv, 1, TID_VOID)
                                    g_ir[mr2].aux = inst.line
                                    g_ir[mr2].line = inst.line
                                    g_stat_memchk_emitted += 1
                                }
                            }
                        }
                    } else if ck == MC_READS_CSTR {
                        let pa_i = cc_p[ci]
                        if pa_i >= 0 && pa_i < pend_cnt {
                            let pv = g_ir[g_pass_arg_a[pa_i]].a
                            if pv >= 0 && g_rt_v_static[pv] == 0 {
                                let mc = ir_emit(IROp.MemCheck, -1, pv, -1, 1, TID_VOID)
                                g_ir[mc].aux = inst.line & 536870911
                                g_ir[mc].line = inst.line
                                g_stat_memchk_emitted += 1
                            }
                        }
                    }
                    ci += 1
                }
            }
            // Emit pre-call TSan range checks for @reads / @writes / @inout contracts (e.g. mem_copy_bytes / memcpy)
            if want_tsan && !is_tsan_skip_acc && cc_cnt > 0 && g_rt_fn_tsan_range >= 0 && !(use_prf && g_ma_prog_mt == 0) {
                var ci: i64 = 0
                while ci < cc_cnt {
                    let ck = cc_k[ci]
                    if ck == MC_READS || ck == MC_WRITES || ck == MC_INOUT {
                        let pa_i = cc_p[ci]
                        let la_i = cc_l[ci]
                        if pa_i >= 0 && pa_i < pend_cnt && la_i >= 0 && la_i < pend_cnt {
                            let pv = g_ir[g_pass_arg_a[pa_i]].a
                            let lv = g_ir[g_pass_arg_a[la_i]].a
                            if pv >= 0 && lv >= 0 {
                                let lnv = vc; vc += 1
                                mem_rt_ensure_vreg_cap(vc + 64)
                                ir_emit(IROp.ConstI, lnv, -1, -1, inst.line, TID_I64)
                                if ck == MC_READS || ck == MC_INOUT {
                                    let rdv = vc; vc += 1
                                    mem_rt_ensure_vreg_cap(vc + 64)
                                    ir_emit(IROp.ConstI, rdv, -1, -1, 0, TID_I64)
                                    ir_emit(IROp.Arg, -1, pv, -1, 0, TID_PTR_U8)
                                    ir_emit(IROp.Arg, -1, lv, -1, 1, TID_I64)
                                    ir_emit(IROp.Arg, -1, rdv, -1, 2, TID_I64)
                                    ir_emit(IROp.Arg, -1, lnv, -1, 3, TID_I64)
                                    let h1 = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_tsan_range, TID_VOID)
                                    g_ir[h1].aux = 4
                                }
                                if ck == MC_WRITES || ck == MC_INOUT {
                                    let wrv = vc; vc += 1
                                    mem_rt_ensure_vreg_cap(vc + 64)
                                    ir_emit(IROp.ConstI, wrv, -1, -1, 1, TID_I64)
                                    ir_emit(IROp.Arg, -1, pv, -1, 0, TID_PTR_U8)
                                    ir_emit(IROp.Arg, -1, lv, -1, 1, TID_I64)
                                    ir_emit(IROp.Arg, -1, wrv, -1, 2, TID_I64)
                                    ir_emit(IROp.Arg, -1, lnv, -1, 3, TID_I64)
                                    let h2 = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_tsan_range, TID_VOID)
                                    g_ir[h2].aux = 4
                                }
                            }
                        }
                    }
                    ci += 1
                }
            }
            // Enable MT mode on raw extern pthread_create / CreateThread in tsan/full
            var win_cv_mtx_v: i64 = -1
            if want_tsan && op == IROp.CallExtern && inst.imm >= 0 && inst.imm < g_ext_fn_cnt {
                let enm = g_ext_fns[inst.imm].sym_name
                if enm != null && (cstr_eq(enm, "pthread_create") || cstr_eq(enm, "CreateThread")) && g_rt_fn_enable_mt >= 0 {
                    let hem = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_enable_mt, TID_VOID)
                    g_ir[hem].aux = 0
                } else if enm != null && cstr_eq(enm, "SleepConditionVariableSRW") && pend_cnt >= 2 && g_rt_fn_tsan_sync_rel >= 0 {
                    win_cv_mtx_v = g_ir[g_pass_arg_a[1]].a
                    if win_cv_mtx_v >= 0 {
                        ir_emit(IROp.Arg, -1, win_cv_mtx_v, -1, 0, TID_PTR_U8)
                        let hr = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_tsan_sync_rel, TID_VOID)
                        g_ir[hr].aux = 1
                    }
                }
            }
            // TSan pre-call lock release HB edge (mutex_unlock / spin_unlock / rwlock_rdunlock / rwlock_wrunlock)
            if want_tsan && !is_tsan_skip_sync && (cfl & MF_LOCK_REL) != 0 && res_arg_v >= 0 {
                let rw_wr_k = mem_rt_dom32(fnv1a_cstr("rwlock_wr"))
                if (cfl & MF_RWLOCK_RD) != 0 && g_rt_fn_tsan_rw_op >= 0 {
                    let opv = vc; vc += 1; let c1 = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.ConstI, opv, -1, -1, 1, TID_I64)
                    ir_emit(IROp.ConstI, c1, -1, -1, 1, TID_I64)
                    ir_emit(IROp.Arg, -1, res_arg_v, -1, 0, TID_PTR_U8)
                    ir_emit(IROp.Arg, -1, opv, -1, 1, TID_I64)
                    ir_emit(IROp.Arg, -1, c1, -1, 2, TID_I64)
                    let hr = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_tsan_rw_op, TID_VOID)
                    g_ir[hr].aux = 3
                } else if rkind32 == rw_wr_k && g_rt_fn_tsan_rw_op >= 0 {
                    let opv = vc; vc += 1; let c1 = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.ConstI, opv, -1, -1, 3, TID_I64)
                    ir_emit(IROp.ConstI, c1, -1, -1, 1, TID_I64)
                    ir_emit(IROp.Arg, -1, res_arg_v, -1, 0, TID_PTR_U8)
                    ir_emit(IROp.Arg, -1, opv, -1, 1, TID_I64)
                    ir_emit(IROp.Arg, -1, c1, -1, 2, TID_I64)
                    let hr = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_tsan_rw_op, TID_VOID)
                    g_ir[hr].aux = 3
                } else if g_rt_fn_tsan_sync_rel >= 0 {
                    ir_emit(IROp.Arg, -1, res_arg_v, -1, 0, TID_PTR_U8)
                    let hr = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_tsan_sync_rel, TID_VOID)
                    g_ir[hr].aux = 1
                }
            }

            // Upgrade unproven arithmetic feeding @alloc/@realloc/@region_alloc size to trapping overflow ops
            if (role == AllocRole.Alloc || role == AllocRole.Realloc || (cfl & MF_REGION_ALLOC) != 0) && alloc_sz_v >= 0 && !is_alloc_impl {
                if use_prf && (inst.proof & PRF_NO_OVERFLOW) != 0 {
                    g_stat_prf_ovf += 1
                } else {
                    mem_rt_upgrade_size_ovf(new_start, alloc_sz_v, inst.line)
                }
            }

            // Indirect call protection: NullTrap in fast/tsan, inline CFI magic check in strict/provenance/full (elided if PRF_CFI_KNOWN)
            if op == IROp.CallInd && inst.a >= 0 {
                if want_memchk && g_emit_shared == 0 && inst.imm != 0 && !str_eq_cstr(fn_p, fn_l, "sync_tsan_trampoline") {
                    if use_prf && (inst.proof & PRF_CFI_KNOWN) != 0 {
                        g_stat_prf_cfi += 1
                    } else {
                        let cc = ir_emit(IROp.CfiCheck, -1, inst.a, -1, inst.imm, TID_VOID)
                        g_ir[cc].aux = inst.line
                        g_ir[cc].line = inst.line
                    }
                } else if g_rt_v_static[inst.a] == 0 {
                    if use_prf && (inst.proof & PRF_NONNULL) != 0 {
                        g_stat_prf_null += 1
                    } else if rt_get_v_nonnull(inst.a) == 0 {
                        let nt = ir_emit(IROp.NullTrap, -1, inst.a, -1, inst.line, TID_VOID)
                        g_ir[nt].line = inst.line
                        rt_set_v_nonnull(inst.a, 1)
                        g_stat_null_emitted += 1
                    }
                }
            }

            // Proof-based local lifecycle elision (paired alloc+free proven non-escaping, single-free, inbounds & initialized)
            let elide_lc = use_prf && (inst.proof & PRF_LOCAL_LIFECYCLE) != 0 && (g_mem_mode >= 1 && g_mem_mode <= 3)
            let skip_own_free = (own_free_slot >= 0 && free_ptr_v >= 0 && g_rt_v_slot[free_ptr_v] == own_free_slot)
            let dom_free32 = mem_rt_dom32(ma_call_domain(inst, role_arg))
            let dom_alloc32 = mem_rt_dom32(ma_call_domain(inst, -1))

            // Pre-call hook for @free (checks domain + poisons) or @realloc (validates alive + domain without poisoning)
            if role == AllocRole.Free && free_ptr_v >= 0 && g_rt_fn_on_free >= 0 && do_alloc_hooks && !skip_own_free {
                if elide_lc {
                    g_stat_prf_alloc += 1
                } else {
                    let line_v = vc; vc += 1
                    let dom_v = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.ConstI, line_v, -1, -1, inst.line, TID_I64)
                    ir_emit(IROp.ConstI, dom_v, -1, -1, dom_free32, TID_I64)
                    ir_emit(IROp.Arg, -1, free_ptr_v, -1, 0, TID_PTR_U8)
                    ir_emit(IROp.Arg, -1, line_v, -1, 1, TID_I64)
                    ir_emit(IROp.Arg, -1, dom_v, -1, 2, TID_I64)
                    let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_on_free, TID_VOID)
                    g_ir[hc].aux = 3
                }
            } else if role == AllocRole.Realloc && free_ptr_v >= 0 && g_rt_fn_pre_realloc >= 0 && do_alloc_hooks {
                let line_v = vc; vc += 1
                let dom_v = vc; vc += 1
                mem_rt_ensure_vreg_cap(vc + 64)
                ir_emit(IROp.ConstI, line_v, -1, -1, inst.line, TID_I64)
                ir_emit(IROp.ConstI, dom_v, -1, -1, dom_free32, TID_I64)
                ir_emit(IROp.Arg, -1, free_ptr_v, -1, 0, TID_PTR_U8)
                ir_emit(IROp.Arg, -1, line_v, -1, 1, TID_I64)
                ir_emit(IROp.Arg, -1, dom_v, -1, 2, TID_I64)
                let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_pre_realloc, TID_VOID)
                g_ir[hc].aux = 3
            }

            // Pre-call region reset/destroy hooks (poison before arena_destroy munmaps!)
            if !skip_res_lck_hooks && res_arg_v >= 0 && (cfl & (MF_REGION_RESET | MF_REGION_DESTROY)) != 0 {
                let is_des: i64 = ((cfl & MF_REGION_DESTROY) != 0) as i64
                if g_mem_mode >= 2 && g_rt_fn_region_reset >= 0 {
                    let dv = vc; vc += 1
                    let lv = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.ConstI, dv, -1, -1, is_des, TID_I64)
                    ir_emit(IROp.ConstI, lv, -1, -1, inst.line, TID_I64)
                    ir_emit(IROp.Arg, -1, res_arg_v, -1, 0, TID_PTR_U8)
                    ir_emit(IROp.Arg, -1, dv, -1, 1, TID_I64)
                    ir_emit(IROp.Arg, -1, lv, -1, 2, TID_I64)
                    let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_region_reset, TID_VOID)
                    g_ir[hc].aux = 3
                }
                if is_des != 0 && g_rt_fn_res_rel >= 0 {
                    let kv = vc; vc += 1
                    let lv = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.ConstI, kv, -1, -1, mem_rt_dom32(fnv1a_cstr("region")), TID_I64)
                    ir_emit(IROp.ConstI, lv, -1, -1, inst.line, TID_I64)
                    ir_emit(IROp.Arg, -1, res_arg_v, -1, 0, TID_I64)
                    ir_emit(IROp.Arg, -1, kv, -1, 1, TID_I64)
                    ir_emit(IROp.Arg, -1, lv, -1, 2, TID_I64)
                    let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_res_rel, TID_VOID)
                    g_ir[hc].aux = 3
                }
            }

            // Pre-call resource release/use, thread join/detach, and lock protocol hooks (elided if PRF_RES_BALANCED)
            if do_res_hooks && res_arg_v >= 0 {
                if (cfl & (MF_RES_RELEASE | MF_THREAD_JOIN | MF_THREAD_DETACH)) != 0 && g_rt_fn_res_rel >= 0 {
                    var ekind = rkind32
                    if (cfl & (MF_THREAD_JOIN | MF_THREAD_DETACH)) != 0 {
                        ekind = mem_rt_dom32(fnv1a_cstr("thread")) | (1 << 32)
                    }
                    let kv = vc; vc += 1
                    let lv = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.ConstI, kv, -1, -1, ekind, TID_I64)
                    ir_emit(IROp.ConstI, lv, -1, -1, inst.line, TID_I64)
                    ir_emit(IROp.Arg, -1, res_arg_v, -1, 0, TID_I64)
                    ir_emit(IROp.Arg, -1, kv, -1, 1, TID_I64)
                    ir_emit(IROp.Arg, -1, lv, -1, 2, TID_I64)
                    let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_res_rel, TID_VOID)
                    g_ir[hc].aux = 3
                } else if (cfl & MF_RES_USE) != 0 && g_rt_fn_res_use >= 0 {
                    let kv = vc; vc += 1
                    let lv = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.ConstI, kv, -1, -1, rkind32, TID_I64)
                    ir_emit(IROp.ConstI, lv, -1, -1, inst.line, TID_I64)
                    ir_emit(IROp.Arg, -1, res_arg_v, -1, 0, TID_I64)
                    ir_emit(IROp.Arg, -1, kv, -1, 1, TID_I64)
                    ir_emit(IROp.Arg, -1, lv, -1, 2, TID_I64)
                    let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_res_use, TID_VOID)
                    g_ir[hc].aux = 3
                } else if (cfl & (MF_LOCK_ACQ | MF_LOCK_TRY | MF_LOCK_REL)) != 0 && g_rt_fn_lck_op >= 0 {
                    var lmode: i64 = 1
                    if (cfl & MF_RWLOCK_RD) != 0 { lmode = 2 }
                    var lop: i64 = 0
                    if (cfl & MF_LOCK_REL) != 0 { lop = 2 }
                    let omv = vc; vc += 1
                    let okv = vc; vc += 1
                    let lv = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.ConstI, omv, -1, -1, (lmode << 2) | lop, TID_I64)
                    ir_emit(IROp.ConstI, okv, -1, -1, 1, TID_I64)
                    ir_emit(IROp.ConstI, lv, -1, -1, inst.line, TID_I64)
                    ir_emit(IROp.Arg, -1, res_arg_v, -1, 0, TID_PTR_U8)
                    ir_emit(IROp.Arg, -1, omv, -1, 1, TID_I64)
                    ir_emit(IROp.Arg, -1, okv, -1, 2, TID_I64)
                    ir_emit(IROp.Arg, -1, lv, -1, 3, TID_I64)
                    let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_lck_op, TID_VOID)
                    g_ir[hc].aux = 4
                }
            }

            // Emit original call args + call (in --memory=fast, deterministically zero unproven raw heap_alloc)
            var pa: i64 = 0
            while pa < pend_cnt {
                let ai = &g_ir[g_pass_arg_a[pa]]
                let ni = ir_emit(ai.op, ai.dst, ai.a, ai.b, ai.imm, ai.tid)
                g_ir[ni].aux = ai.aux
                g_ir[ni].line = ai.line
                g_ir[ni].proof = ai.proof
                pa += 1
            }
            pend_cnt = 0

            var call_imm = inst.imm
            if g_mem_mode == 1 && op == IROp.Call && !is_alloc_impl && g_rt_fn_heap_alloc_z >= 0 &&
               inst.imm >= 0 && str_eq_cstr(g_funcs[inst.imm].name_ptr, g_funcs[inst.imm].name_len, "heap_alloc") &&
               !(use_prf && (inst.proof & PRF_ALLOC_FULL_INIT) != 0) {
                call_imm = g_rt_fn_heap_alloc_z
            } else if elide_lc && g_mem_mode >= 2 && g_mem_mode <= 3 && op == IROp.Call && !is_alloc_impl && inst.imm >= 0 {
                if g_rt_fn_heap_alloc_ug >= 0 && str_eq_cstr(g_funcs[inst.imm].name_ptr, g_funcs[inst.imm].name_len, "heap_alloc") {
                    call_imm = g_rt_fn_heap_alloc_ug
                } else if g_rt_fn_heap_free_ug >= 0 && str_eq_cstr(g_funcs[inst.imm].name_ptr, g_funcs[inst.imm].name_len, "heap_free") {
                    call_imm = g_rt_fn_heap_free_ug
                }
            }

            let orig = ir_emit(op, inst.dst, inst.a, inst.b, call_imm, inst.tid)
            g_ir[orig].aux = inst.aux
            g_ir[orig].sret = inst.sret
            g_ir[orig].line = inst.line
            g_ir[orig].proof = inst.proof

            // Post-call hook for @alloc or @realloc (registers pointer, size, source line & domain)
            if role == AllocRole.Alloc && inst.dst >= 0 && g_rt_fn_on_alloc >= 0 && do_alloc_hooks {
                let pre_init = (use_prf && (inst.proof & PRF_ALLOC_FULL_INIT) != 0) ||
                               ma_is_zeroed_alloc(inst) || !ma_is_raw_uninit_alloc(inst)
                if pre_init { g_rt_v_full_init[inst.dst] = 1 }
                else        { g_rt_v_full_init[inst.dst] = 0 }
                if elide_lc {
                    g_rt_v_full_init[inst.dst] = 1
                    g_stat_prf_alloc += 1
                } else {
                    var sz_v = alloc_sz_v
                    if sz_v < 0 {
                        sz_v = vc; vc += 1
                        mem_rt_ensure_vreg_cap(vc + 64)
                        ir_emit(IROp.ConstI, sz_v, -1, -1, 0, TID_I64)
                    }
                    var enc_line = inst.line
                    if g_mem_mode >= 2 && pre_init { enc_line = enc_line | 1073741824 }
                    let line_v = vc; vc += 1
                    let dom_v = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.ConstI, line_v, -1, -1, enc_line, TID_I64)
                    ir_emit(IROp.ConstI, dom_v, -1, -1, dom_alloc32, TID_I64)
                    ir_emit(IROp.Arg, -1, inst.dst, -1, 0, TID_PTR_U8)
                    ir_emit(IROp.Arg, -1, sz_v, -1, 1, TID_I64)
                    ir_emit(IROp.Arg, -1, line_v, -1, 2, TID_I64)
                    ir_emit(IROp.Arg, -1, dom_v, -1, 3, TID_I64)
                    let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_on_alloc, TID_VOID)
                    g_ir[hc].aux = 4
                }
                rt_set_v_pbase(inst.dst, inst.dst)
            } else if role == AllocRole.Realloc && inst.dst >= 0 && g_rt_fn_on_realloc >= 0 && do_alloc_hooks {
                g_rt_v_full_init[inst.dst] = 0
                var sz_v = alloc_sz_v
                if sz_v < 0 {
                    sz_v = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.ConstI, sz_v, -1, -1, 0, TID_I64)
                }
                let line_v = vc; vc += 1
                let dom_v = vc; vc += 1
                mem_rt_ensure_vreg_cap(vc + 64)
                ir_emit(IROp.ConstI, line_v, -1, -1, inst.line, TID_I64)
                ir_emit(IROp.ConstI, dom_v, -1, -1, dom_alloc32, TID_I64)
                if op == IROp.Call && g_rt_fn_on_alloc >= 0 {
                    // Internal FicshScript @realloc (e.g. heap_realloc) already freed old_ptr via hooked
                    // @free BEFORE returning it to the free list; only refresh new_ptr's line metadata
                    // so we never race with another thread reusing old_ptr
                    ir_emit(IROp.Arg, -1, inst.dst, -1, 0, TID_PTR_U8)
                    ir_emit(IROp.Arg, -1, sz_v, -1, 1, TID_I64)
                    ir_emit(IROp.Arg, -1, line_v, -1, 2, TID_I64)
                    ir_emit(IROp.Arg, -1, dom_v, -1, 3, TID_I64)
                    let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_on_alloc, TID_VOID)
                    g_ir[hc].aux = 4
                } else {
                    var old_v = free_ptr_v
                    if old_v < 0 {
                        old_v = vc; vc += 1
                        mem_rt_ensure_vreg_cap(vc + 64)
                        ir_emit(IROp.ConstI, old_v, -1, -1, 0, TID_PTR_U8)
                    }
                    ir_emit(IROp.Arg, -1, old_v, -1, 0, TID_PTR_U8)
                    ir_emit(IROp.Arg, -1, inst.dst, -1, 1, TID_PTR_U8)
                    ir_emit(IROp.Arg, -1, sz_v, -1, 2, TID_I64)
                    ir_emit(IROp.Arg, -1, line_v, -1, 3, TID_I64)
                    ir_emit(IROp.Arg, -1, dom_v, -1, 4, TID_I64)
                    let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_on_realloc, TID_VOID)
                    g_ir[hc].aux = 5
                }
                rt_set_v_pbase(inst.dst, inst.dst)
            }

            // Post-call region init & region alloc hooks
            if !skip_res_lck_hooks {
                if (cfl & MF_REGION_INIT) != 0 && res_arg_v >= 0 && g_rt_fn_res_acq >= 0 {
                    let kv = vc; vc += 1
                    let fv = vc; vc += 1
                    let lv = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.ConstI, kv, -1, -1, mem_rt_dom32(fnv1a_cstr("region")), TID_I64)
                    ir_emit(IROp.ConstI, fv, -1, -1, 0, TID_I64)
                    ir_emit(IROp.ConstI, lv, -1, -1, inst.line, TID_I64)
                    ir_emit(IROp.Arg, -1, res_arg_v, -1, 0, TID_I64)
                    ir_emit(IROp.Arg, -1, kv, -1, 1, TID_I64)
                    ir_emit(IROp.Arg, -1, fv, -1, 2, TID_I64)
                    ir_emit(IROp.Arg, -1, lv, -1, 3, TID_I64)
                    let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_res_acq, TID_VOID)
                    g_ir[hc].aux = 4
                } else if (cfl & MF_REGION_ALLOC) != 0 && res_arg_v >= 0 && inst.dst >= 0 {
                    g_rt_v_full_init[inst.dst] = 0
                    rt_set_v_pbase(inst.dst, inst.dst)
                    if g_mem_mode >= 2 && g_rt_fn_region_alloc >= 0 {
                        var sz_v = alloc_sz_v
                        if sz_v < 0 {
                            sz_v = vc; vc += 1
                            mem_rt_ensure_vreg_cap(vc + 64)
                            ir_emit(IROp.ConstI, sz_v, -1, -1, 0, TID_I64)
                        }
                        let lv = vc; vc += 1
                        mem_rt_ensure_vreg_cap(vc + 64)
                        ir_emit(IROp.ConstI, lv, -1, -1, inst.line, TID_I64)
                        ir_emit(IROp.Arg, -1, res_arg_v, -1, 0, TID_PTR_U8)
                        ir_emit(IROp.Arg, -1, inst.dst, -1, 1, TID_PTR_U8)
                        ir_emit(IROp.Arg, -1, sz_v, -1, 2, TID_I64)
                        ir_emit(IROp.Arg, -1, lv, -1, 3, TID_I64)
                        let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_region_alloc, TID_VOID)
                        g_ir[hc].aux = 4
                    }
                }
            }

            // Post-call resource acquire, thread spawn, and lock acquire/try_acquire hooks
            if do_res_hooks {
                if (cfl & MF_RES_ACQUIRE) != 0 && inst.dst >= 0 && g_rt_fn_res_acq >= 0 {
                    let kv = vc; vc += 1
                    let fv = vc; vc += 1
                    let lv = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.ConstI, kv, -1, -1, rkind32, TID_I64)
                    ir_emit(IROp.ConstI, fv, -1, -1, rfail, TID_I64)
                    ir_emit(IROp.ConstI, lv, -1, -1, inst.line, TID_I64)
                    ir_emit(IROp.Arg, -1, inst.dst, -1, 0, TID_I64)
                    ir_emit(IROp.Arg, -1, kv, -1, 1, TID_I64)
                    ir_emit(IROp.Arg, -1, fv, -1, 2, TID_I64)
                    ir_emit(IROp.Arg, -1, lv, -1, 3, TID_I64)
                    let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_res_acq, TID_VOID)
                    g_ir[hc].aux = 4
                } else if (cfl & MF_THREAD_SPAWN) != 0 && g_rt_fn_res_acq >= 0 {
                    var th_v = inst.sret
                    var tfm: i64 = 3
                    if th_v < 0 && inst.dst >= 0 { th_v = inst.dst; tfm = 0 }
                    if th_v >= 0 {
                        let kv = vc; vc += 1
                        let fv = vc; vc += 1
                        let lv = vc; vc += 1
                        mem_rt_ensure_vreg_cap(vc + 64)
                        ir_emit(IROp.ConstI, kv, -1, -1, mem_rt_dom32(fnv1a_cstr("thread")), TID_I64)
                        ir_emit(IROp.ConstI, fv, -1, -1, tfm, TID_I64)
                        ir_emit(IROp.ConstI, lv, -1, -1, inst.line, TID_I64)
                        ir_emit(IROp.Arg, -1, th_v, -1, 0, TID_I64)
                        ir_emit(IROp.Arg, -1, kv, -1, 1, TID_I64)
                        ir_emit(IROp.Arg, -1, fv, -1, 2, TID_I64)
                        ir_emit(IROp.Arg, -1, lv, -1, 3, TID_I64)
                        let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_res_acq, TID_VOID)
                        g_ir[hc].aux = 4
                    }
                } else if (cfl & (MF_LOCK_ACQ | MF_LOCK_TRY)) != 0 && res_arg_v >= 0 && g_rt_fn_lck_op >= 0 {
                    var lmode: i64 = 1
                    if (cfl & MF_RWLOCK_RD) != 0 { lmode = 2 }
                    var okv: i64 = -1
                    if (cfl & MF_LOCK_TRY) != 0 && inst.dst >= 0 {
                        okv = inst.dst
                    } else {
                        okv = vc; vc += 1
                        mem_rt_ensure_vreg_cap(vc + 64)
                        ir_emit(IROp.ConstI, okv, -1, -1, 1, TID_I64)
                    }
                    let omv = vc; vc += 1
                    let lv = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.ConstI, omv, -1, -1, (lmode << 2) | 1, TID_I64)
                    ir_emit(IROp.ConstI, lv, -1, -1, inst.line, TID_I64)
                    ir_emit(IROp.Arg, -1, res_arg_v, -1, 0, TID_PTR_U8)
                    ir_emit(IROp.Arg, -1, omv, -1, 1, TID_I64)
                    ir_emit(IROp.Arg, -1, okv, -1, 2, TID_I64)
                    ir_emit(IROp.Arg, -1, lv, -1, 3, TID_I64)
                    let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_lck_op, TID_VOID)
                    g_ir[hc].aux = 4
                }
            }

            // Post-call TSan lock acquire HB edge (mutex_lock / spin_lock / rwlock_rdlock / rwlock_wrlock / try_*)
            if want_tsan && !is_tsan_skip_sync && (cfl & (MF_LOCK_ACQ | MF_LOCK_TRY)) != 0 && res_arg_v >= 0 {
                let rw_wr_k = mem_rt_dom32(fnv1a_cstr("rwlock_wr"))
                var ok_v: i64 = -1
                if (cfl & MF_LOCK_TRY) != 0 && inst.dst >= 0 {
                    ok_v = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.Cast, ok_v, inst.dst, -1, inst.tid, TID_I64)
                } else {
                    ok_v = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.ConstI, ok_v, -1, -1, 1, TID_I64)
                }
                if (cfl & MF_RWLOCK_RD) != 0 && g_rt_fn_tsan_rw_op >= 0 {
                    let opv = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.ConstI, opv, -1, -1, 0, TID_I64)
                    ir_emit(IROp.Arg, -1, res_arg_v, -1, 0, TID_PTR_U8)
                    ir_emit(IROp.Arg, -1, opv, -1, 1, TID_I64)
                    ir_emit(IROp.Arg, -1, ok_v, -1, 2, TID_I64)
                    let ha = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_tsan_rw_op, TID_VOID)
                    g_ir[ha].aux = 3
                } else if rkind32 == rw_wr_k && g_rt_fn_tsan_rw_op >= 0 {
                    let opv = vc; vc += 1
                    mem_rt_ensure_vreg_cap(vc + 64)
                    ir_emit(IROp.ConstI, opv, -1, -1, 2, TID_I64)
                    ir_emit(IROp.Arg, -1, res_arg_v, -1, 0, TID_PTR_U8)
                    ir_emit(IROp.Arg, -1, opv, -1, 1, TID_I64)
                    ir_emit(IROp.Arg, -1, ok_v, -1, 2, TID_I64)
                    let ha = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_tsan_rw_op, TID_VOID)
                    g_ir[ha].aux = 3
                } else if g_rt_fn_tsan_sync_acq >= 0 {
                    ir_emit(IROp.Arg, -1, res_arg_v, -1, 0, TID_PTR_U8)
                    ir_emit(IROp.Arg, -1, ok_v, -1, 1, TID_I64)
                    let ha = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_tsan_sync_acq, TID_VOID)
                    g_ir[ha].aux = 2
                }
            }
            if want_tsan && win_cv_mtx_v >= 0 && g_rt_fn_tsan_sync_acq >= 0 {
                let c1 = vc; vc += 1
                mem_rt_ensure_vreg_cap(vc + 64)
                ir_emit(IROp.ConstI, c1, -1, -1, 1, TID_I64)
                ir_emit(IROp.Arg, -1, win_cv_mtx_v, -1, 0, TID_PTR_U8)
                ir_emit(IROp.Arg, -1, c1, -1, 1, TID_I64)
                let ha = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_tsan_sync_acq, TID_VOID)
                g_ir[ha].aux = 2
            }

            // Post-call opaque/cstr FFI buffer init marking + 0xFE trailing redzone verification in strict/provenance/full
            if want_memchk && ext_pcnt > 0 {
                let neg1_v = vc; vc += 1
                let rzl_v = vc; vc += 1
                mem_rt_ensure_vreg_cap(vc + 64)
                ir_emit(IROp.ConstI, neg1_v, -1, -1, -1, TID_I64)
                ir_emit(IROp.ConstI, rzl_v, -1, -1, inst.line, TID_I64)
                var ep: i64 = 0
                while ep < ext_pcnt {
                    if g_rt_fn_check_redzone >= 0 {
                        ir_emit(IROp.Arg, -1, ext_ptrs[ep], -1, 0, TID_PTR_U8)
                        ir_emit(IROp.Arg, -1, rzl_v, -1, 1, TID_I64)
                        let rz = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_check_redzone, TID_VOID)
                        g_ir[rz].aux = 2
                    }
                    if g_rt_fn_mark_init >= 0 {
                        ir_emit(IROp.Arg, -1, ext_ptrs[ep], -1, 0, TID_PTR_U8)
                        ir_emit(IROp.Arg, -1, neg1_v, -1, 1, TID_I64)
                        let mc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_mark_init, TID_VOID)
                        g_ir[mc].aux = 2
                    }
                    ep += 1
                }
            }
            i += 1
            continue
        }

        // Flush any dangling buffered Args (defensive)
        var pa: i64 = 0
        while pa < pend_cnt {
            let ai = &g_ir[g_pass_arg_a[pa]]
            let ni = ir_emit(ai.op, ai.dst, ai.a, ai.b, ai.imm, ai.tid)
            g_ir[ni].aux = ai.aux
            g_ir[ni].line = ai.line
            pa += 1
        }
        pend_cnt = 0

        if op == IROp.Ret && want_prov && !is_alloc_impl && inst.a >= 0 && type_is_ptr(g_funcs[fi].ret_tid) &&
           g_rt_v_static[inst.a] == 0 && !(use_prf && (inst.proof & PRF_SAME_OBJ) != 0) {
            let rpb = rt_get_v_pbase(inst.a)
            if rpb >= 0 && rpb != inst.a {
                let pcr = ir_emit(IROp.ProvCheck, -1, rpb, inst.a, 0, TID_VOID)
                g_ir[pcr].aux = (inst.line & 536870911)
                g_ir[pcr].line = inst.line
                g_ir[pcr].proof = inst.proof
            }
        }
        if op == IROp.Ret && stk_push_cnt > 0 && g_rt_fn_stack_pop >= 0 {
            // One pop per return covering [lowest registered object, highest object end) of this frame,
            // computed branchlessly from the slots' addresses (see __ficsh_rt_stack_pop).
            var box_lo: i64 = -1
            var box_hi: i64 = -1
            var psi: i64 = 0
            while psi < orig_scnt {
                if g_rt_s_stk_need[psi] != 0 {
                    let pssz = type_sizeof(g_all_slots[sstart + psi].type_id)
                    mem_rt_ensure_vreg_cap(vc + 72)
                    let pav = vc; vc += 1
                    ir_emit(IROp.LeaLocal, pav, -1, -1, psi, TID_PTR_U8)
                    let pcv = vc; vc += 1
                    ir_emit(IROp.ConstI, pcv, -1, -1, pssz, TID_I64)
                    let pev = vc; vc += 1
                    ir_emit(IROp.Add, pev, pav, pcv, 0, TID_PTR_U8)
                    if box_lo < 0 {
                        box_lo = pav
                        box_hi = pev
                    } else {
                        let c_lo = vc; vc += 1
                        ir_emit(IROp.ULt, c_lo, pav, box_lo, 0, TID_BOOL)
                        let m_lo = vc; vc += 1
                        let s_lo = ir_emit(IROp.Select, m_lo, c_lo, pav, 0, TID_PTR_U8)
                        g_ir[s_lo].aux = box_lo
                        box_lo = m_lo
                        let c_hi = vc; vc += 1
                        ir_emit(IROp.UGt, c_hi, pev, box_hi, 0, TID_BOOL)
                        let m_hi = vc; vc += 1
                        let s_hi = ir_emit(IROp.Select, m_hi, c_hi, pev, 0, TID_PTR_U8)
                        g_ir[s_hi].aux = box_hi
                        box_hi = m_hi
                    }
                }
                psi += 1
            }
            let sp = ir_emit(IROp.StackObjPop, -1, box_lo, box_hi, 0, TID_VOID)
            g_ir[sp].aux = 0
            g_ir[sp].line = inst.line
        }

        let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
        g_ir[ni].aux = inst.aux
        g_ir[ni].sret = inst.sret
        g_ir[ni].line = inst.line
        g_ir[ni].proof = inst.proof
        i += 1
    }

    g_funcs[fi].ir_start = new_start
    g_funcs[fi].ir_count = g_ir_cnt - new_start
    g_funcs[fi].vreg_count = vc
}

fn mem_rt_instrument_program() {
    if g_mem_mode == 0 {
        return
    }
    mem_rt_resolve_symbols()
    g_rt_program_has_allocs = 0
    mem_rt_prepare_leafns()
    var fi: i64 = 0
    while fi < g_func_cnt {
        if g_funcs[fi].defined != 0 && g_funcs[fi].is_runtime_fn == 0 {
            mem_rt_instrument_fn(fi)
            ir_reclaim_old()
        }
        fi += 1
    }
}
