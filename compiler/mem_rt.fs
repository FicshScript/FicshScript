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
var g_rt_v_cap: i64 = 0
var g_rt_s_static: *i64 = 0
var g_rt_s_nonnull: *i64 = 0
var g_rt_s_pbase: *i64 = 0
var g_rt_s_cap: i64 = 0

fn mem_rt_init() {
    g_rt_v_cap = 8192
    g_rt_s_cap = 1024
    g_rt_v_nonnull  = mmap_alloc_buf(g_rt_v_cap, sizeof(i64)) as *i64
    g_rt_v_static   = mmap_alloc_buf(g_rt_v_cap, sizeof(i64)) as *i64
    g_rt_v_pbase    = mmap_alloc_buf(g_rt_v_cap, sizeof(i64)) as *i64
    g_rt_v_slot     = mmap_alloc_buf(g_rt_v_cap, sizeof(i64)) as *i64
    g_rt_s_static   = mmap_alloc_buf(g_rt_s_cap, sizeof(i64)) as *i64
    g_rt_s_nonnull  = mmap_alloc_buf(g_rt_s_cap, sizeof(i64)) as *i64
    g_rt_s_pbase    = mmap_alloc_buf(g_rt_s_cap, sizeof(i64)) as *i64
    g_rt_fn_trap = -1
    g_rt_fn_on_alloc = -1
    g_rt_fn_on_free = -1
    g_rt_fn_pre_realloc = -1
    g_rt_fn_on_realloc = -1
    g_rt_fn_on_exit = -1
    g_rt_fn_check_access = -1
    g_rt_fn_check_prov = -1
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
    g_rt_v_nonnull = mmap_grow_buf(g_rt_v_nonnull as *u8, old, sizeof(i64), need, &nc) as *i64
    g_rt_v_static  = mmap_grow_buf(g_rt_v_static as *u8, old, sizeof(i64), need, &nc) as *i64
    g_rt_v_pbase   = mmap_grow_buf(g_rt_v_pbase as *u8, old, sizeof(i64), need, &nc) as *i64
    g_rt_v_slot    = mmap_grow_buf(g_rt_v_slot as *u8, old, sizeof(i64), need, &g_rt_v_cap) as *i64
}

fn mem_rt_ensure_slot_cap(need: i64) {
    if need <= g_rt_s_cap { return }
    let old = g_rt_s_cap
    var nc = old
    g_rt_s_static  = mmap_grow_buf(g_rt_s_static as *u8, old, sizeof(i64), need, &nc) as *i64
    g_rt_s_nonnull = mmap_grow_buf(g_rt_s_nonnull as *u8, old, sizeof(i64), need, &nc) as *i64
    g_rt_s_pbase   = mmap_grow_buf(g_rt_s_pbase as *u8, old, sizeof(i64), need, &g_rt_s_cap) as *i64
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

    // Trap dispatcher: kind 1=OOB, 2=NULL, 3=DOUBLE_FREE, 4=INVALID_FREE, 5=UAF, 6=OVERFLOW, 7=PROV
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
    rt_emit_line(&src, "    else { __ficsh_rt_ecstr(\"provenance out-of-bounds pointer escape detected\\n\") }")
    rt_emit_line(&src, "    __ficsh_rt_abort()")
    rt_emit_line(&src, "}")

    // Cache-friendly 32-byte AoS allocation registry (1 cache line per slot)
    rt_emit_line(&src, "struct __FicshRtEnt {")
    rt_emit_line(&src, "    ptr: u64,")
    rt_emit_line(&src, "    sz: i64,")
    rt_emit_line(&src, "    line: i32,")
    rt_emit_line(&src, "    fline: i32,")
    rt_emit_line(&src, "    st: i32,")
    rt_emit_line(&src, "    _pad: i32,")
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
        rt_emit_line(&src, "var __ficsh_rt_mru_base: u64 = 0")
        rt_emit_line(&src, "var __ficsh_rt_mru_size: u64 = 0")
        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_enable_mt() { atomic_store_ord(&__ficsh_rt_mru_size, 0 as u64, 4); atomic_store_ord(&__ficsh_rt_mt_on, 1 as i32, 4) }")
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

    if g_mem_mode == 1 {
        // --memory=fast: 64-shard cache-line-aligned, dynamically growable 32-byte AoS hash table
        // Each shard starts with 128 slots in .bss (64 * 128 = 8192 = 256KB total, zero startup mmap)
        // and grows/compacts independently via raw mmap. Direct 512KB slab striping ((p >> 19) & 63)
        // maps 64 consecutive allocator slabs to 64 strictly distinct shards (0% collisions).
        rt_emit_line(&src, "@align(128)")
        rt_emit_line(&src, "struct __FicshRtShard {")
        rt_emit_line(&src, "    lock: u32,")
        rt_emit_line(&src, "    _pad0: u32,")
        rt_emit_line(&src, "    ht: *__FicshRtEnt,")
        rt_emit_line(&src, "    cap: i64,")
        rt_emit_line(&src, "    mask: i64,")
        rt_emit_line(&src, "    used: i64,")
        rt_emit_line(&src, "    live_cnt: i64,")
        rt_emit_line(&src, "    is_mmap: i64,")
        rt_emit_line(&src, "    grow_thresh: i64,")
        rt_emit_line(&src, "    _pad1: [8]i64,")
        rt_emit_line(&src, "}")
        rt_emit_line(&src, "var __ficsh_rt_sh: [64]__FicshRtShard")
        rt_emit_line(&src, "var __ficsh_rt_ht0: [8192]__FicshRtEnt")

        if g_single_threaded == 0 {
            rt_emit_line(&src, "@inline(always)")
            rt_emit_line(&src, "fn __ficsh_rt_sh_acq(sh: *__FicshRtShard) -> bool {")
            rt_emit_line(&src, "    if atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 { return false }")
            rt_emit_line(&src, "    while atomic_cas_val_ord(&sh.lock, 0 as u32, 1 as u32, 1, 0) != 0 {")
            rt_emit_line(&src, "        while atomic_load_ord(&sh.lock, 0) != 0 { asm { \"pause\" } }")
            rt_emit_line(&src, "    }")
            rt_emit_line(&src, "    return true")
            rt_emit_line(&src, "}")
            rt_emit_line(&src, "@inline(always)")
            rt_emit_line(&src, "fn __ficsh_rt_sh_rel(sh: *__FicshRtShard, held: bool) {")
            rt_emit_line(&src, "    if held { atomic_store_ord(&sh.lock, 0 as u32, 2) }")
            rt_emit_line(&src, "}")
        } else {
            rt_emit_line(&src, "@inline(always)")
            rt_emit_line(&src, "fn __ficsh_rt_sh_acq(sh: *__FicshRtShard) -> bool { return false }")
            rt_emit_line(&src, "@inline(always)")
            rt_emit_line(&src, "fn __ficsh_rt_sh_rel(sh: *__FicshRtShard, held: bool) { }")
        }

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_sh_grow(si: i64) {")
        rt_emit_line(&src, "    let sh = &__ficsh_rt_sh[si]")
        rt_emit_line(&src, "    let old_ht = sh.ht")
        rt_emit_line(&src, "    let old_cap = sh.cap")
        rt_emit_line(&src, "    var new_cap = old_cap")
        rt_emit_line(&src, "    if sh.live_cnt * 4 >= old_cap { new_cap = old_cap * 2 }")
        rt_emit_line(&src, "    let raw = __ficsh_rt_mmap(new_cap * sizeof(__FicshRtEnt))")
        rt_emit_line(&src, "    if raw == null { return }")
        rt_emit_line(&src, "    let new_ht = raw as *__FicshRtEnt")
        rt_emit_line(&src, "    let nmask = new_cap - 1")
        rt_emit_line(&src, "    var nused: i64 = 0")
        rt_emit_line(&src, "    var i: i64 = 0")
        rt_emit_line(&src, "    while i < old_cap {")
        rt_emit_line(&src, "        let oe = &old_ht[i]")
        rt_emit_line(&src, "        if oe.ptr != (0 as u64) && oe.st == (1 as i32) {")
        rt_emit_line(&src, "            let p = oe.ptr")
        rt_emit_line(&src, "            let h = ((p >> 4) ^ (p >> 17)) * (2654435761 as u64)")
        rt_emit_line(&src, "            var sl = (h as i64) & nmask")
        rt_emit_line(&src, "            while new_ht[sl].ptr != (0 as u64) { sl = (sl + 1) & nmask }")
        rt_emit_line(&src, "            let ne = &new_ht[sl]")
        rt_emit_line(&src, "            ne.ptr = p; ne.sz = oe.sz; ne.line = oe.line; ne.fline = oe.fline; ne.st = 1 as i32")
        rt_emit_line(&src, "            nused += 1")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        i += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    let max_keep = new_cap >> 1")
        rt_emit_line(&src, "    i = 0")
        rt_emit_line(&src, "    while i < old_cap && nused < max_keep {")
        rt_emit_line(&src, "        let oe = &old_ht[i]")
        rt_emit_line(&src, "        if oe.ptr != (0 as u64) && oe.st == (2 as i32) {")
        rt_emit_line(&src, "            let p = oe.ptr")
        rt_emit_line(&src, "            let h = ((p >> 4) ^ (p >> 17)) * (2654435761 as u64)")
        rt_emit_line(&src, "            var sl = (h as i64) & nmask")
        rt_emit_line(&src, "            while new_ht[sl].ptr != (0 as u64) { sl = (sl + 1) & nmask }")
        rt_emit_line(&src, "            let ne = &new_ht[sl]")
        rt_emit_line(&src, "            ne.ptr = p; ne.sz = oe.sz; ne.line = oe.line; ne.fline = oe.fline; ne.st = 2 as i32")
        rt_emit_line(&src, "            nused += 1")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        i += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    if sh.is_mmap != 0 { __ficsh_rt_munmap(old_ht as *u8, old_cap * sizeof(__FicshRtEnt)) }")
        rt_emit_line(&src, "    sh.ht = new_ht; sh.cap = new_cap; sh.mask = nmask; sh.used = nused; sh.is_mmap = 1; sh.grow_thresh = (new_cap * 7) / 10")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_alloc_slow(p: u64, asz: i64, line: i64, held: bool) {")
        rt_emit_line(&src, "    let h = ((p >> 4) ^ (p >> 17)) * (2654435761 as u64)")
        rt_emit_line(&src, "    let si = ((p >> 19) as i64) & 63")
        rt_emit_line(&src, "    let sh = &__ficsh_rt_sh[si]")
        rt_emit_line(&src, "    if sh.ht == null { sh.ht = &__ficsh_rt_ht0[si * 128]; sh.cap = 128; sh.mask = 127; sh.grow_thresh = 89 }")
        rt_emit_line(&src, "    if sh.used >= sh.grow_thresh { __ficsh_rt_sh_grow(si) }")
        rt_emit_line(&src, "    let ht = sh.ht")
        rt_emit_line(&src, "    let mask = sh.mask")
        rt_emit_line(&src, "    let cap = sh.cap")
        rt_emit_line(&src, "    var slot = (h as i64) & mask")
        rt_emit_line(&src, "    var probes: i64 = 0")
        rt_emit_line(&src, "    while probes < cap {")
        rt_emit_line(&src, "        let e = &ht[slot]")
        rt_emit_line(&src, "        let cur = e.ptr")
        rt_emit_line(&src, "        if cur == p {")
        rt_emit_line(&src, "            let old_st = e.st")
        rt_emit_line(&src, "            e.line = line as i32; e.fline = 0 as i32; e.st = 1 as i32")
        rt_emit_line(&src, "            if old_st != (1 as i32) { e.sz = asz; sh.live_cnt += 1 }")
        rt_emit_line(&src, "            else if asz != 0 || e.sz <= 0 { e.sz = asz }")
        rt_emit_line(&src, "            __ficsh_rt_sh_rel(sh, held)")
        rt_emit_line(&src, "            return")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        if cur == (0 as u64) {")
        rt_emit_line(&src, "            e.ptr = p; e.sz = asz; e.line = line as i32; e.fline = 0 as i32; e.st = 1 as i32")
        rt_emit_line(&src, "            sh.used += 1; sh.live_cnt += 1")
        rt_emit_line(&src, "            __ficsh_rt_sh_rel(sh, held)")
        rt_emit_line(&src, "            return")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        slot = (slot + 1) & mask")
        rt_emit_line(&src, "        probes += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    __ficsh_rt_sh_rel(sh, held)")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_alloc(ptr: *u8, sz: i64, line: i64) {")
        rt_emit_line(&src, "    let p = ptr as u64")
        rt_emit_line(&src, "    if p == (0 as u64) { return }")
        rt_emit_line(&src, "    var asz = sz")
        rt_emit_line(&src, "    if asz < 0 { asz = 0 }")
        rt_emit_line(&src, "    let h = ((p >> 4) ^ (p >> 17)) * (2654435761 as u64)")
        rt_emit_line(&src, "    let sh = &__ficsh_rt_sh[((p >> 19) as i64) & 63]")
        if g_single_threaded == 0 {
            rt_emit_line(&src, "    var held: bool = false")
            rt_emit_line(&src, "    if atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 {")
            rt_emit_line(&src, "        if sh.used < sh.grow_thresh {")
            rt_emit_line(&src, "            let e = &sh.ht[(h as i64) & sh.mask]")
            rt_emit_line(&src, "            let cur = e.ptr")
            rt_emit_line(&src, "            if cur == p {")
            rt_emit_line(&src, "                let old_st = e.st")
            rt_emit_line(&src, "                e.line = line as i32; e.fline = 0 as i32; e.st = 1 as i32")
            rt_emit_line(&src, "                if old_st != (1 as i32) { e.sz = asz; sh.live_cnt += 1; return }")
            rt_emit_line(&src, "                if asz != 0 { e.sz = asz } else if e.sz <= 0 { e.sz = asz }")
            rt_emit_line(&src, "                return")
            rt_emit_line(&src, "            }")
            rt_emit_line(&src, "            if cur == (0 as u64) {")
            rt_emit_line(&src, "                e.ptr = p; e.sz = asz; e.line = line as i32; e.fline = 0 as i32; e.st = 1 as i32")
            rt_emit_line(&src, "                sh.used += 1; sh.live_cnt += 1")
            rt_emit_line(&src, "                return")
            rt_emit_line(&src, "            }")
            rt_emit_line(&src, "        }")
            rt_emit_line(&src, "    } else {")
            rt_emit_line(&src, "        held = true")
            rt_emit_line(&src, "        while atomic_cas_val_ord(&sh.lock, 0 as u32, 1 as u32, 1, 0) != 0 {")
            rt_emit_line(&src, "            while atomic_load_ord(&sh.lock, 0) != 0 { asm { \"pause\" } }")
            rt_emit_line(&src, "        }")
            rt_emit_line(&src, "        if sh.used < sh.grow_thresh {")
            rt_emit_line(&src, "            let e = &sh.ht[(h as i64) & sh.mask]")
            rt_emit_line(&src, "            let cur = e.ptr")
            rt_emit_line(&src, "            if cur == p {")
            rt_emit_line(&src, "                let old_st = e.st")
            rt_emit_line(&src, "                e.line = line as i32; e.fline = 0 as i32; e.st = 1 as i32")
            rt_emit_line(&src, "                if old_st != (1 as i32) { e.sz = asz; sh.live_cnt += 1; atomic_store_ord(&sh.lock, 0 as u32, 2); return }")
            rt_emit_line(&src, "                if asz != 0 { e.sz = asz } else if e.sz <= 0 { e.sz = asz }")
            rt_emit_line(&src, "                atomic_store_ord(&sh.lock, 0 as u32, 2)")
            rt_emit_line(&src, "                return")
            rt_emit_line(&src, "            }")
            rt_emit_line(&src, "            if cur == (0 as u64) {")
            rt_emit_line(&src, "                e.ptr = p; e.sz = asz; e.line = line as i32; e.fline = 0 as i32; e.st = 1 as i32")
            rt_emit_line(&src, "                sh.used += 1; sh.live_cnt += 1")
            rt_emit_line(&src, "                atomic_store_ord(&sh.lock, 0 as u32, 2)")
            rt_emit_line(&src, "                return")
            rt_emit_line(&src, "            }")
            rt_emit_line(&src, "        }")
            rt_emit_line(&src, "    }")
            rt_emit_line(&src, "    __ficsh_rt_on_alloc_slow(p, asz, line, held)")
        } else {
            rt_emit_line(&src, "    if sh.used < sh.grow_thresh {")
            rt_emit_line(&src, "        let e = &sh.ht[(h as i64) & sh.mask]")
            rt_emit_line(&src, "        let cur = e.ptr")
            rt_emit_line(&src, "        if cur == p {")
            rt_emit_line(&src, "            let old_st = e.st")
            rt_emit_line(&src, "            e.line = line as i32; e.fline = 0 as i32; e.st = 1 as i32")
            rt_emit_line(&src, "            if old_st != (1 as i32) { e.sz = asz; sh.live_cnt += 1; return }")
            rt_emit_line(&src, "            if asz != 0 { e.sz = asz } else if e.sz <= 0 { e.sz = asz }")
            rt_emit_line(&src, "            return")
            rt_emit_line(&src, "        }")
            rt_emit_line(&src, "        if cur == (0 as u64) {")
            rt_emit_line(&src, "            e.ptr = p; e.sz = asz; e.line = line as i32; e.fline = 0 as i32; e.st = 1 as i32")
            rt_emit_line(&src, "            sh.used += 1; sh.live_cnt += 1")
            rt_emit_line(&src, "            return")
            rt_emit_line(&src, "        }")
            rt_emit_line(&src, "    }")
            rt_emit_line(&src, "    __ficsh_rt_on_alloc_slow(p, asz, line, false)")
        }
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_free_slow(p: u64, line: i64, held: bool) {")
        rt_emit_line(&src, "    let h = ((p >> 4) ^ (p >> 17)) * (2654435761 as u64)")
        rt_emit_line(&src, "    let sh = &__ficsh_rt_sh[((p >> 19) as i64) & 63]")
        rt_emit_line(&src, "    let ht = sh.ht")
        rt_emit_line(&src, "    if ht == null { __ficsh_rt_sh_rel(sh, held); __ficsh_rt_trap(4, line); return }")
        rt_emit_line(&src, "    let mask = sh.mask")
        rt_emit_line(&src, "    let cap = sh.cap")
        rt_emit_line(&src, "    var slot = (h as i64) & mask")
        rt_emit_line(&src, "    var probes: i64 = 0")
        rt_emit_line(&src, "    while probes < cap {")
        rt_emit_line(&src, "        let e = &ht[slot]")
        rt_emit_line(&src, "        let cur = e.ptr")
        rt_emit_line(&src, "        if cur == (0 as u64) { break }")
        rt_emit_line(&src, "        if cur == p {")
        rt_emit_line(&src, "            if e.st == (2 as i32) { let fl = e.fline as i64; __ficsh_rt_sh_rel(sh, held); __ficsh_rt_trap_dfree(line, fl); return }")
        rt_emit_line(&src, "            e.st = 2 as i32; e.fline = line as i32; sh.live_cnt -= 1")
        rt_emit_line(&src, "            __ficsh_rt_sh_rel(sh, held)")
        rt_emit_line(&src, "            return")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        slot = (slot + 1) & mask")
        rt_emit_line(&src, "        probes += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    __ficsh_rt_sh_rel(sh, held)")
        rt_emit_line(&src, "    __ficsh_rt_trap(4, line)")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_free(ptr: *u8, line: i64) {")
        rt_emit_line(&src, "    let p = ptr as u64")
        rt_emit_line(&src, "    if p == (0 as u64) { return }")
        rt_emit_line(&src, "    let h = ((p >> 4) ^ (p >> 17)) * (2654435761 as u64)")
        rt_emit_line(&src, "    let sh = &__ficsh_rt_sh[((p >> 19) as i64) & 63]")
        if g_single_threaded == 0 {
            rt_emit_line(&src, "    var held: bool = false")
            rt_emit_line(&src, "    if atomic_load_ord(&__ficsh_rt_mt_on, 1) == 0 {")
            rt_emit_line(&src, "        let ht = sh.ht")
            rt_emit_line(&src, "        if ht != null {")
            rt_emit_line(&src, "            let e0 = &ht[(h as i64) & sh.mask]")
            rt_emit_line(&src, "            if e0.ptr == p {")
            rt_emit_line(&src, "                if e0.st == (1 as i32) {")
            rt_emit_line(&src, "                    e0.st = 2 as i32; e0.fline = line as i32; sh.live_cnt -= 1")
            rt_emit_line(&src, "                    return")
            rt_emit_line(&src, "                }")
            rt_emit_line(&src, "            }")
            rt_emit_line(&src, "        }")
            rt_emit_line(&src, "    } else {")
            rt_emit_line(&src, "        held = true")
            rt_emit_line(&src, "        while atomic_cas_val_ord(&sh.lock, 0 as u32, 1 as u32, 1, 0) != 0 {")
            rt_emit_line(&src, "            while atomic_load_ord(&sh.lock, 0) != 0 { asm { \"pause\" } }")
            rt_emit_line(&src, "        }")
            rt_emit_line(&src, "        let ht = sh.ht")
            rt_emit_line(&src, "        if ht != null {")
            rt_emit_line(&src, "            let e0 = &ht[(h as i64) & sh.mask]")
            rt_emit_line(&src, "            if e0.ptr == p {")
            rt_emit_line(&src, "                if e0.st == (1 as i32) {")
            rt_emit_line(&src, "                    e0.st = 2 as i32; e0.fline = line as i32; sh.live_cnt -= 1")
            rt_emit_line(&src, "                    atomic_store_ord(&sh.lock, 0 as u32, 2)")
            rt_emit_line(&src, "                    return")
            rt_emit_line(&src, "                }")
            rt_emit_line(&src, "            }")
            rt_emit_line(&src, "        }")
            rt_emit_line(&src, "    }")
            rt_emit_line(&src, "    __ficsh_rt_on_free_slow(p, line, held)")
        } else {
            rt_emit_line(&src, "    let ht = sh.ht")
            rt_emit_line(&src, "    if ht != null {")
            rt_emit_line(&src, "        let e0 = &ht[(h as i64) & sh.mask]")
            rt_emit_line(&src, "        if e0.ptr == p {")
            rt_emit_line(&src, "            if e0.st == (1 as i32) {")
            rt_emit_line(&src, "                e0.st = 2 as i32; e0.fline = line as i32; sh.live_cnt -= 1")
            rt_emit_line(&src, "                return")
            rt_emit_line(&src, "            }")
            rt_emit_line(&src, "        }")
            rt_emit_line(&src, "    }")
            rt_emit_line(&src, "    __ficsh_rt_on_free_slow(p, line, false)")
        }
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_pre_realloc(ptr: *u8, line: i64) {")
        rt_emit_line(&src, "    let p = ptr as u64")
        rt_emit_line(&src, "    if p == (0 as u64) { return }")
        rt_emit_line(&src, "    let h = ((p >> 4) ^ (p >> 17)) * (2654435761 as u64)")
        rt_emit_line(&src, "    let si = ((p >> 19) as i64) & 63")
        rt_emit_line(&src, "    let sh = &__ficsh_rt_sh[si]")
        rt_emit_line(&src, "    let held = __ficsh_rt_sh_acq(sh)")
        rt_emit_line(&src, "    let ht = sh.ht")
        rt_emit_line(&src, "    if ht == null { __ficsh_rt_sh_rel(sh, held); __ficsh_rt_trap(4, line); return }")
        rt_emit_line(&src, "    let mask = sh.mask")
        rt_emit_line(&src, "    let cap = sh.cap")
        rt_emit_line(&src, "    var slot = (h as i64) & mask")
        rt_emit_line(&src, "    var probes: i64 = 0")
        rt_emit_line(&src, "    while probes < cap {")
        rt_emit_line(&src, "        let e = &ht[slot]")
        rt_emit_line(&src, "        let cur = e.ptr")
        rt_emit_line(&src, "        if cur == (0 as u64) { break }")
        rt_emit_line(&src, "        if cur == p {")
        rt_emit_line(&src, "            if e.st == (2 as i32) { let fl = e.fline as i64; __ficsh_rt_sh_rel(sh, held); __ficsh_rt_trap_dfree(line, fl); return }")
        rt_emit_line(&src, "            __ficsh_rt_sh_rel(sh, held)")
        rt_emit_line(&src, "            return")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        slot = (slot + 1) & mask")
        rt_emit_line(&src, "        probes += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    __ficsh_rt_sh_rel(sh, held)")
        rt_emit_line(&src, "    __ficsh_rt_trap(4, line)")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_realloc(old_ptr: *u8, new_ptr: *u8, sz: i64, line: i64) {")
        rt_emit_line(&src, "    if new_ptr == null { return }")
        rt_emit_line(&src, "    let op = old_ptr as u64")
        rt_emit_line(&src, "    let np = new_ptr as u64")
        rt_emit_line(&src, "    if op != (0 as u64) && op != np {")
        rt_emit_line(&src, "        let h = ((op >> 4) ^ (op >> 17)) * (2654435761 as u64)")
        rt_emit_line(&src, "        let si = ((op >> 19) as i64) & 63")
        rt_emit_line(&src, "        let sh = &__ficsh_rt_sh[si]")
        rt_emit_line(&src, "        let held = __ficsh_rt_sh_acq(sh)")
        rt_emit_line(&src, "        let ht = sh.ht")
        rt_emit_line(&src, "        if ht != null {")
        rt_emit_line(&src, "            let mask = sh.mask")
        rt_emit_line(&src, "            let cap = sh.cap")
        rt_emit_line(&src, "            var slot = (h as i64) & mask")
        rt_emit_line(&src, "            var probes: i64 = 0")
        rt_emit_line(&src, "            while probes < cap {")
        rt_emit_line(&src, "                let e = &ht[slot]")
        rt_emit_line(&src, "                let cur = e.ptr")
        rt_emit_line(&src, "                if cur == (0 as u64) { break }")
        rt_emit_line(&src, "                if cur == op {")
        rt_emit_line(&src, "                    if e.st == (1 as i32) { e.st = 2 as i32; e.fline = line as i32; sh.live_cnt -= 1 }")
        rt_emit_line(&src, "                    break")
        rt_emit_line(&src, "                }")
        rt_emit_line(&src, "                slot = (slot + 1) & mask")
        rt_emit_line(&src, "                probes += 1")
        rt_emit_line(&src, "            }")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        __ficsh_rt_sh_rel(sh, held)")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    __ficsh_rt_on_alloc(new_ptr, sz, line)")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_exit(code: i64) -> i64 {")
        rt_emit_line(&src, "    var total_live: i64 = 0")
        rt_emit_line(&src, "    var si: i64 = 0")
        rt_emit_line(&src, "    while si < 64 { total_live += __ficsh_rt_sh[si].live_cnt; si += 1 }")
        rt_emit_line(&src, "    if total_live <= 0 { return code }")
        rt_emit_line(&src, "    __ficsh_rt_ecstr(\"ficsh runtime memory leak report: \")")
        rt_emit_line(&src, "    __ficsh_rt_ei64(total_live)")
        rt_emit_line(&src, "    __ficsh_rt_ecstr(\" unfreed allocation(s):\\n\")")
        rt_emit_line(&src, "    var shown: i64 = 0")
        rt_emit_line(&src, "    si = 0")
        rt_emit_line(&src, "    while si < 64 && shown < 16 {")
        rt_emit_line(&src, "        let sh = &__ficsh_rt_sh[si]")
        rt_emit_line(&src, "        let ht = sh.ht")
        rt_emit_line(&src, "        if ht != null && sh.live_cnt > 0 {")
        rt_emit_line(&src, "            var i: i64 = 0")
        rt_emit_line(&src, "            while i < sh.cap && shown < 16 {")
        rt_emit_line(&src, "                let e = &ht[i]")
        rt_emit_line(&src, "                if e.st == (1 as i32) {")
        rt_emit_line(&src, "                    __ficsh_rt_ecstr(\"  - leaked \")")
        rt_emit_line(&src, "                    __ficsh_rt_ei64(e.sz)")
        rt_emit_line(&src, "                    __ficsh_rt_ecstr(\" bytes allocated at line \")")
        rt_emit_line(&src, "                    __ficsh_rt_ei64(e.line as i64)")
        rt_emit_line(&src, "                    __ficsh_rt_ecstr(\"\\n\")")
        rt_emit_line(&src, "                    shown += 1")
        rt_emit_line(&src, "                }")
        rt_emit_line(&src, "                i += 1")
        rt_emit_line(&src, "            }")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        si += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    if code == 0 { return 134 }")
        rt_emit_line(&src, "    return code")
        rt_emit_line(&src, "}")
    } else {
        // --memory=strict & --memory=provenance: thread-safe, dynamically growable AoS records + hash index
        // Single-threaded fast path keeps inline MRU (base, size); MT mode zeroes mru_size and uses locked lookup.
        rt_emit_line(&src, "var __ficsh_rt_lc: [64]i32")
        rt_emit_line(&src, "var __ficsh_rt_ht0_ptr: [8192]u64")
        rt_emit_line(&src, "var __ficsh_rt_ht0_rec: [8192]i32")
        rt_emit_line(&src, "var __ficsh_rt_rec0: [4096]__FicshRtEnt")
        rt_emit_line(&src, "var __ficsh_rt_ht_ptr: *u64 = 0")
        rt_emit_line(&src, "var __ficsh_rt_ht_rec: *i32 = 0")
        rt_emit_line(&src, "var __ficsh_rt_ht_cap: i64 = 8192")
        rt_emit_line(&src, "var __ficsh_rt_ht_mask: i64 = 8191")
        rt_emit_line(&src, "var __ficsh_rt_ht_used: i64 = 0")
        rt_emit_line(&src, "var __ficsh_rt_ht_mmap: i64 = 0")
        rt_emit_line(&src, "var __ficsh_rt_rec: *__FicshRtEnt = 0")
        rt_emit_line(&src, "var __ficsh_rt_rec_cap: i64 = 4096")
        rt_emit_line(&src, "var __ficsh_rt_rec_cnt: i64 = 0")
        rt_emit_line(&src, "var __ficsh_rt_rec_mmap: i64 = 0")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_strict_init() {")
        rt_emit_line(&src, "    if __ficsh_rt_ht_ptr == null {")
        rt_emit_line(&src, "        __ficsh_rt_ht_ptr = &__ficsh_rt_ht0_ptr[0]")
        rt_emit_line(&src, "        __ficsh_rt_ht_rec = &__ficsh_rt_ht0_rec[0]")
        rt_emit_line(&src, "        __ficsh_rt_rec = &__ficsh_rt_rec0[0]")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_rec_grow() {")
        rt_emit_line(&src, "    let old_r = __ficsh_rt_rec")
        rt_emit_line(&src, "    let old_cap = __ficsh_rt_rec_cap")
        rt_emit_line(&src, "    let new_cap = old_cap * 2")
        rt_emit_line(&src, "    let raw = __ficsh_rt_mmap(new_cap * sizeof(__FicshRtEnt))")
        rt_emit_line(&src, "    if raw == null { return }")
        rt_emit_line(&src, "    let nr = raw as *__FicshRtEnt")
        rt_emit_line(&src, "    var i: i64 = 0")
        rt_emit_line(&src, "    while i < __ficsh_rt_rec_cnt {")
        rt_emit_line(&src, "        let oe = &old_r[i]; let ne = &nr[i]")
        rt_emit_line(&src, "        ne.ptr = oe.ptr; ne.sz = oe.sz; ne.line = oe.line; ne.fline = oe.fline; ne.st = oe.st")
        rt_emit_line(&src, "        i += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    if __ficsh_rt_rec_mmap != 0 { __ficsh_rt_munmap(old_r as *u8, old_cap * sizeof(__FicshRtEnt)) }")
        rt_emit_line(&src, "    __ficsh_rt_rec = nr; __ficsh_rt_rec_cap = new_cap; __ficsh_rt_rec_mmap = 1")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_strict_ht_grow() {")
        rt_emit_line(&src, "    let old_p = __ficsh_rt_ht_ptr")
        rt_emit_line(&src, "    let old_r = __ficsh_rt_ht_rec")
        rt_emit_line(&src, "    let old_cap = __ficsh_rt_ht_cap")
        rt_emit_line(&src, "    let new_cap = old_cap * 2")
        rt_emit_line(&src, "    let rp = __ficsh_rt_mmap(new_cap * 8)")
        rt_emit_line(&src, "    let rr = __ficsh_rt_mmap(new_cap * 4)")
        rt_emit_line(&src, "    if rp == null || rr == null { return }")
        rt_emit_line(&src, "    let np = rp as *u64")
        rt_emit_line(&src, "    let nr = rr as *i32")
        rt_emit_line(&src, "    let nmask = new_cap - 1")
        rt_emit_line(&src, "    var nused: i64 = 0")
        rt_emit_line(&src, "    var i: i64 = 0")
        rt_emit_line(&src, "    while i < old_cap {")
        rt_emit_line(&src, "        let p = old_p[i]")
        rt_emit_line(&src, "        if p != (0 as u64) {")
        rt_emit_line(&src, "            let x = (p >> 4) ^ (p >> 17)")
        rt_emit_line(&src, "            var sl = ((x * (2654435761 as u64)) as i64) & nmask")
        rt_emit_line(&src, "            while np[sl] != (0 as u64) { sl = (sl + 1) & nmask }")
        rt_emit_line(&src, "            np[sl] = p; nr[sl] = old_r[i]; nused += 1")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        i += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    if __ficsh_rt_ht_mmap != 0 { __ficsh_rt_munmap(old_p as *u8, old_cap * 8); __ficsh_rt_munmap(old_r as *u8, old_cap * 4) }")
        rt_emit_line(&src, "    __ficsh_rt_ht_ptr = np; __ficsh_rt_ht_rec = nr; __ficsh_rt_ht_cap = new_cap; __ficsh_rt_ht_mask = nmask; __ficsh_rt_ht_used = nused; __ficsh_rt_ht_mmap = 1")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_alloc_locked(p: u64, asz: i64, line: i64, held: bool) {")
        rt_emit_line(&src, "    __ficsh_rt_strict_init()")
        rt_emit_line(&src, "    if __ficsh_rt_ht_used * 10 >= __ficsh_rt_ht_cap * 7 { __ficsh_rt_strict_ht_grow() }")
        rt_emit_line(&src, "    if __ficsh_rt_rec_cnt >= __ficsh_rt_rec_cap { __ficsh_rt_rec_grow() }")
        rt_emit_line(&src, "    var lo = p")
        rt_emit_line(&src, "    if lo > 4096 { lo = lo - 4096 }")
        rt_emit_line(&src, "    let hi = p + (asz as u64) + 4096")
        rt_emit_line(&src, "    if __ficsh_rt_max_addr == (0 as u64) {")
        rt_emit_line(&src, "        atomic_store_ord(&__ficsh_rt_min_addr, lo, 2)")
        rt_emit_line(&src, "        atomic_store_ord(&__ficsh_rt_max_addr, hi, 2)")
        rt_emit_line(&src, "    } else {")
        rt_emit_line(&src, "        if lo < __ficsh_rt_min_addr { atomic_store_ord(&__ficsh_rt_min_addr, lo, 2) }")
        rt_emit_line(&src, "        if hi > __ficsh_rt_max_addr { atomic_store_ord(&__ficsh_rt_max_addr, hi, 2) }")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    let htp = __ficsh_rt_ht_ptr")
        rt_emit_line(&src, "    let htr = __ficsh_rt_ht_rec")
        rt_emit_line(&src, "    let rec = __ficsh_rt_rec")
        rt_emit_line(&src, "    let mask = __ficsh_rt_ht_mask")
        rt_emit_line(&src, "    let cap = __ficsh_rt_ht_cap")
        rt_emit_line(&src, "    let x = (p >> 4) ^ (p >> 17)")
        rt_emit_line(&src, "    var slot = ((x * (2654435761 as u64)) as i64) & mask")
        rt_emit_line(&src, "    var probes: i64 = 0")
        rt_emit_line(&src, "    while probes < cap {")
        rt_emit_line(&src, "        let cur = htp[slot]")
        rt_emit_line(&src, "        if cur == (0 as u64) || cur == p {")
        rt_emit_line(&src, "            var ri: i64 = htr[slot] as i64")
        rt_emit_line(&src, "            var was_alive: bool = false")
        rt_emit_line(&src, "            if cur == (0 as u64) {")
        rt_emit_line(&src, "                ri = __ficsh_rt_rec_cnt")
        rt_emit_line(&src, "                if ri >= __ficsh_rt_rec_cap { ri = ri & (__ficsh_rt_rec_cap - 1) }")
        rt_emit_line(&src, "                __ficsh_rt_rec_cnt += 1")
        rt_emit_line(&src, "                htp[slot] = p")
        rt_emit_line(&src, "                htr[slot] = ri as i32")
        rt_emit_line(&src, "                __ficsh_rt_ht_used += 1")
        rt_emit_line(&src, "            } else if rec[ri].st == (1 as i32) {")
        rt_emit_line(&src, "                was_alive = true")
        rt_emit_line(&src, "            }")
        rt_emit_line(&src, "            let r = &rec[ri]")
        rt_emit_line(&src, "            var eff_sz = asz")
        rt_emit_line(&src, "            if was_alive && eff_sz == 0 && r.sz > 0 { eff_sz = r.sz }")
        rt_emit_line(&src, "            r.ptr = p; r.sz = eff_sz; r.line = line as i32; r.fline = 0 as i32; r.st = 1 as i32")
        rt_emit_line(&src, "            if eff_sz > 0 { __ficsh_rt_lc[(((p >> 9) ^ (p >> 15)) as i64) & 63] = ri as i32 }")
        rt_emit_line(&src, "            if !held && eff_sz > 0 { __ficsh_rt_mru_base = p; __ficsh_rt_mru_size = eff_sz as u64 }")
        rt_emit_line(&src, "            if !was_alive { __ficsh_rt_live_cnt += 1 }")
        rt_emit_line(&src, "            return")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        slot = (slot + 1) & mask")
        rt_emit_line(&src, "        probes += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_alloc(ptr: *u8, sz: i64, line: i64) {")
        rt_emit_line(&src, "    let p = ptr as u64")
        rt_emit_line(&src, "    if p == (0 as u64) { return }")
        rt_emit_line(&src, "    var asz = sz")
        rt_emit_line(&src, "    if asz < 0 { asz = 0 }")
        rt_emit_line(&src, "    let held = __ficsh_rt_lock_acq()")
        rt_emit_line(&src, "    __ficsh_rt_on_alloc_locked(p, asz, line, held)")
        rt_emit_line(&src, "    __ficsh_rt_lock_rel(held)")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_free(ptr: *u8, line: i64) {")
        rt_emit_line(&src, "    let p = ptr as u64")
        rt_emit_line(&src, "    if p == (0 as u64) { return }")
        rt_emit_line(&src, "    let held = __ficsh_rt_lock_acq()")
        rt_emit_line(&src, "    __ficsh_rt_mru_base = 0 as u64")
        rt_emit_line(&src, "    __ficsh_rt_mru_size = 0 as u64")
        rt_emit_line(&src, "    let htp = __ficsh_rt_ht_ptr")
        rt_emit_line(&src, "    if htp == null { __ficsh_rt_lock_rel(held); __ficsh_rt_trap(4, line); return }")
        rt_emit_line(&src, "    let htr = __ficsh_rt_ht_rec")
        rt_emit_line(&src, "    let rec = __ficsh_rt_rec")
        rt_emit_line(&src, "    let mask = __ficsh_rt_ht_mask")
        rt_emit_line(&src, "    let cap = __ficsh_rt_ht_cap")
        rt_emit_line(&src, "    let x = (p >> 4) ^ (p >> 17)")
        rt_emit_line(&src, "    var slot = ((x * (2654435761 as u64)) as i64) & mask")
        rt_emit_line(&src, "    var probes: i64 = 0")
        rt_emit_line(&src, "    while probes < cap {")
        rt_emit_line(&src, "        let cur = htp[slot]")
        rt_emit_line(&src, "        if cur == (0 as u64) { break }")
        rt_emit_line(&src, "        if cur == p {")
        rt_emit_line(&src, "            let ri: i64 = htr[slot] as i64")
        rt_emit_line(&src, "            let r = &rec[ri]")
        rt_emit_line(&src, "            if r.st == (2 as i32) || r.st == (3 as i32) { let fl = r.fline as i64; __ficsh_rt_lock_rel(held); __ficsh_rt_trap_dfree(line, fl); return }")
        rt_emit_line(&src, "            let psz = r.sz")
        rt_emit_line(&src, "            if psz > 32752 { r.st = 3 as i32 } else { r.st = 2 as i32 }")
        rt_emit_line(&src, "            r.fline = line as i32; __ficsh_rt_live_cnt -= 1")
        rt_emit_line(&src, "            __ficsh_rt_lock_rel(held)")
        rt_emit_line(&src, "            var plim = psz")
        rt_emit_line(&src, "            if plim > 4096 { plim = 4096 }")
        rt_emit_line(&src, "            let pw = ptr as *u64")
        rt_emit_line(&src, "            let wcnt = plim >> 3")
        rt_emit_line(&src, "            var wi: i64 = 0")
        rt_emit_line(&src, "            while wi < wcnt { pw[wi] = 0xDDDDDDDDDDDDDDDD as u64; wi += 1 }")
        rt_emit_line(&src, "            var pi = wcnt << 3")
        rt_emit_line(&src, "            while pi < plim { ptr[pi] = 0xDD as u8; pi += 1 }")
        rt_emit_line(&src, "            return")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        slot = (slot + 1) & mask")
        rt_emit_line(&src, "        probes += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    __ficsh_rt_lock_rel(held)")
        rt_emit_line(&src, "    __ficsh_rt_trap(4, line)")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_pre_realloc(ptr: *u8, line: i64) {")
        rt_emit_line(&src, "    let p = ptr as u64")
        rt_emit_line(&src, "    if p == (0 as u64) { return }")
        rt_emit_line(&src, "    let held = __ficsh_rt_lock_acq()")
        rt_emit_line(&src, "    let htp = __ficsh_rt_ht_ptr")
        rt_emit_line(&src, "    if htp == null { __ficsh_rt_lock_rel(held); __ficsh_rt_trap(4, line); return }")
        rt_emit_line(&src, "    let htr = __ficsh_rt_ht_rec")
        rt_emit_line(&src, "    let rec = __ficsh_rt_rec")
        rt_emit_line(&src, "    let mask = __ficsh_rt_ht_mask")
        rt_emit_line(&src, "    let cap = __ficsh_rt_ht_cap")
        rt_emit_line(&src, "    let x = (p >> 4) ^ (p >> 17)")
        rt_emit_line(&src, "    var slot = ((x * (2654435761 as u64)) as i64) & mask")
        rt_emit_line(&src, "    var probes: i64 = 0")
        rt_emit_line(&src, "    while probes < cap {")
        rt_emit_line(&src, "        let cur = htp[slot]")
        rt_emit_line(&src, "        if cur == (0 as u64) { break }")
        rt_emit_line(&src, "        if cur == p {")
        rt_emit_line(&src, "            let ri: i64 = htr[slot] as i64")
        rt_emit_line(&src, "            let r = &rec[ri]")
        rt_emit_line(&src, "            if r.st == (2 as i32) || r.st == (3 as i32) { let fl = r.fline as i64; __ficsh_rt_lock_rel(held); __ficsh_rt_trap_dfree(line, fl); return }")
        rt_emit_line(&src, "            __ficsh_rt_lock_rel(held)")
        rt_emit_line(&src, "            return")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        slot = (slot + 1) & mask")
        rt_emit_line(&src, "        probes += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    __ficsh_rt_lock_rel(held)")
        rt_emit_line(&src, "    __ficsh_rt_trap(4, line)")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_realloc(old_ptr: *u8, new_ptr: *u8, sz: i64, line: i64) {")
        rt_emit_line(&src, "    if new_ptr == null { return }")
        rt_emit_line(&src, "    let op = old_ptr as u64")
        rt_emit_line(&src, "    let np = new_ptr as u64")
        rt_emit_line(&src, "    var asz = sz")
        rt_emit_line(&src, "    if asz < 0 { asz = 0 }")
        rt_emit_line(&src, "    let held = __ficsh_rt_lock_acq()")
        rt_emit_line(&src, "    __ficsh_rt_mru_base = 0 as u64")
        rt_emit_line(&src, "    __ficsh_rt_mru_size = 0 as u64")
        rt_emit_line(&src, "    let htp = __ficsh_rt_ht_ptr")
        rt_emit_line(&src, "    if htp != null && op != (0 as u64) && op != np {")
        rt_emit_line(&src, "        let htr = __ficsh_rt_ht_rec")
        rt_emit_line(&src, "        let rec = __ficsh_rt_rec")
        rt_emit_line(&src, "        let mask = __ficsh_rt_ht_mask")
        rt_emit_line(&src, "        let cap = __ficsh_rt_ht_cap")
        rt_emit_line(&src, "        let x = (op >> 4) ^ (op >> 17)")
        rt_emit_line(&src, "        var slot = ((x * (2654435761 as u64)) as i64) & mask")
        rt_emit_line(&src, "        var probes: i64 = 0")
        rt_emit_line(&src, "        while probes < cap {")
        rt_emit_line(&src, "            let cur = htp[slot]")
        rt_emit_line(&src, "            if cur == (0 as u64) { break }")
        rt_emit_line(&src, "            if cur == op {")
        rt_emit_line(&src, "                let ri: i64 = htr[slot] as i64")
        rt_emit_line(&src, "                let r = &rec[ri]")
        rt_emit_line(&src, "                if r.st == (1 as i32) { if r.sz > 32752 { r.st = 3 as i32 } else { r.st = 2 as i32 }; r.fline = line as i32; __ficsh_rt_live_cnt -= 1 }")
        rt_emit_line(&src, "                break")
        rt_emit_line(&src, "            }")
        rt_emit_line(&src, "            slot = (slot + 1) & mask")
        rt_emit_line(&src, "            probes += 1")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    __ficsh_rt_on_alloc_locked(np, asz, line, held)")
        rt_emit_line(&src, "    __ficsh_rt_lock_rel(held)")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_exit(code: i64) -> i64 {")
        rt_emit_line(&src, "    let held = __ficsh_rt_lock_acq()")
        rt_emit_line(&src, "    if __ficsh_rt_live_cnt <= 0 || __ficsh_rt_rec == null { __ficsh_rt_lock_rel(held); return code }")
        rt_emit_line(&src, "    __ficsh_rt_ecstr(\"ficsh runtime memory leak report: \")")
        rt_emit_line(&src, "    __ficsh_rt_ei64(__ficsh_rt_live_cnt)")
        rt_emit_line(&src, "    __ficsh_rt_ecstr(\" unfreed allocation(s):\\n\")")
        rt_emit_line(&src, "    let rec = __ficsh_rt_rec")
        rt_emit_line(&src, "    var n = __ficsh_rt_rec_cnt")
        rt_emit_line(&src, "    if n > __ficsh_rt_rec_cap { n = __ficsh_rt_rec_cap }")
        rt_emit_line(&src, "    var shown: i64 = 0")
        rt_emit_line(&src, "    var i: i64 = 0")
        rt_emit_line(&src, "    while i < n && shown < 16 {")
        rt_emit_line(&src, "        let r = &rec[i]")
        rt_emit_line(&src, "        if r.st == (1 as i32) {")
        rt_emit_line(&src, "            __ficsh_rt_ecstr(\"  - leaked \")")
        rt_emit_line(&src, "            __ficsh_rt_ei64(r.sz)")
        rt_emit_line(&src, "            __ficsh_rt_ecstr(\" bytes allocated at line \")")
        rt_emit_line(&src, "            __ficsh_rt_ei64(r.line as i64)")
        rt_emit_line(&src, "            __ficsh_rt_ecstr(\"\\n\")")
        rt_emit_line(&src, "            shown += 1")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        i += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    __ficsh_rt_lock_rel(held)")
        rt_emit_line(&src, "    if code == 0 { return 134 }")
        rt_emit_line(&src, "    return code")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_check_access_locked(p: u64, asz: i64, line: i64, held: bool) -> i64 {")
        rt_emit_line(&src, "    let htp = __ficsh_rt_ht_ptr")
        rt_emit_line(&src, "    if htp == null { return 0 }")
        rt_emit_line(&src, "    let htr = __ficsh_rt_ht_rec")
        rt_emit_line(&src, "    let rec = __ficsh_rt_rec")
        rt_emit_line(&src, "    let lci = (((p >> 9) ^ (p >> 15)) as i64) & 63")
        rt_emit_line(&src, "    let cri = __ficsh_rt_lc[lci] as i64")
        rt_emit_line(&src, "    if cri >= 0 && cri < __ficsh_rt_rec_cnt && cri < __ficsh_rt_rec_cap {")
        rt_emit_line(&src, "        let cr = &rec[cri]")
        rt_emit_line(&src, "        let pe = p + (asz as u64)")
        rt_emit_line(&src, "        if cr.st == (1 as i32) && cr.sz > 0 && pe >= p && p >= cr.ptr && pe <= cr.ptr + (cr.sz as u64) {")
        rt_emit_line(&src, "            if !held { __ficsh_rt_mru_base = cr.ptr; __ficsh_rt_mru_size = cr.sz as u64 }")
        rt_emit_line(&src, "            return 0")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    let mask = __ficsh_rt_ht_mask")
        rt_emit_line(&src, "    let cap = __ficsh_rt_ht_cap")
        rt_emit_line(&src, "    let x = (p >> 4) ^ (p >> 17)")
        rt_emit_line(&src, "    var slot = ((x * (2654435761 as u64)) as i64) & mask")
        rt_emit_line(&src, "    var saw_freed: bool = false")
        rt_emit_line(&src, "    var pr: i64 = 0")
        rt_emit_line(&src, "    while pr < cap {")
        rt_emit_line(&src, "        let cur = htp[slot]")
        rt_emit_line(&src, "        if cur == (0 as u64) { break }")
        rt_emit_line(&src, "        if cur == p {")
        rt_emit_line(&src, "            let ri: i64 = htr[slot] as i64")
        rt_emit_line(&src, "            let r = &rec[ri]")
        rt_emit_line(&src, "            if r.st == (2 as i32) { saw_freed = true; break }")
        rt_emit_line(&src, "            if r.st == (3 as i32) { break }")
        rt_emit_line(&src, "            let rsz = r.sz")
        rt_emit_line(&src, "            if rsz > 0 && asz > rsz { return 6 }")
        rt_emit_line(&src, "            if r.st == (1 as i32) && rsz > 0 { __ficsh_rt_lc[lci] = ri as i32 }")
        rt_emit_line(&src, "            if !held && r.st == (1 as i32) && rsz > 0 { __ficsh_rt_mru_base = p; __ficsh_rt_mru_size = rsz as u64 }")
        rt_emit_line(&src, "            return 0")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        slot = (slot + 1) & mask")
        rt_emit_line(&src, "        pr += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    var n = __ficsh_rt_rec_cnt")
        rt_emit_line(&src, "    if n > __ficsh_rt_rec_cap { n = __ficsh_rt_rec_cap }")
        rt_emit_line(&src, "    var i: i64 = 0")
        rt_emit_line(&src, "    var saw_oob: bool = false")
        rt_emit_line(&src, "    while i < n {")
        rt_emit_line(&src, "        let r = &rec[i]")
        rt_emit_line(&src, "        let base = r.ptr")
        rt_emit_line(&src, "        let rsz = r.sz")
        rt_emit_line(&src, "        var span: u64 = rsz as u64")
        rt_emit_line(&src, "        if span == (0 as u64) { span = 64 as u64 }")
        rt_emit_line(&src, "        let st = r.st")
        rt_emit_line(&src, "        if p >= base && p < base + span {")
        rt_emit_line(&src, "            if st == (1 as i32) {")
        rt_emit_line(&src, "                if rsz > 0 && p + (asz as u64) > base + (rsz as u64) { return 6 }")
        rt_emit_line(&src, "                if rsz > 0 { __ficsh_rt_lc[lci] = i as i32 }")
        rt_emit_line(&src, "                if !held && rsz > 0 { __ficsh_rt_mru_base = base; __ficsh_rt_mru_size = rsz as u64 }")
        rt_emit_line(&src, "                return 0")
        rt_emit_line(&src, "            }")
        rt_emit_line(&src, "            if st == (2 as i32) { saw_freed = true }")
        rt_emit_line(&src, "        } else if st == (1 as i32) && rsz > 0 && p >= base + (rsz as u64) && p < base + (rsz as u64) + 256 {")
        rt_emit_line(&src, "            saw_oob = true")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        i += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    if saw_freed { return 5 }")
        rt_emit_line(&src, "    if saw_oob   { return 6 }")
        rt_emit_line(&src, "    return 0")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_check_access(ptr: *u8, asz: i64, line: i64) {")
        rt_emit_line(&src, "    let p = ptr as u64")
        rt_emit_line(&src, "    let mx = atomic_load_ord(&__ficsh_rt_max_addr, 1)")
        rt_emit_line(&src, "    if mx == (0 as u64) || p >= mx || p < atomic_load_ord(&__ficsh_rt_min_addr, 1) { return }")
        rt_emit_line(&src, "    let held = __ficsh_rt_lock_acq()")
        rt_emit_line(&src, "    let trap_k = __ficsh_rt_check_access_locked(p, asz, line, held)")
        rt_emit_line(&src, "    __ficsh_rt_lock_rel(held)")
        rt_emit_line(&src, "    if trap_k != 0 { __ficsh_rt_trap(trap_k, line) }")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_check_prov_locked(bp: u64, dp: u64, asz: i64, line: i64, held: bool) -> i64 {")
        rt_emit_line(&src, "    let htp = __ficsh_rt_ht_ptr")
        rt_emit_line(&src, "    if htp == null { return 0 }")
        rt_emit_line(&src, "    let htr = __ficsh_rt_ht_rec")
        rt_emit_line(&src, "    let rec = __ficsh_rt_rec")
        rt_emit_line(&src, "    let mask = __ficsh_rt_ht_mask")
        rt_emit_line(&src, "    let cap = __ficsh_rt_ht_cap")
        // Fast O(1) base-pointer hash lookup first
        rt_emit_line(&src, "    let x = (bp >> 4) ^ (bp >> 17)")
        rt_emit_line(&src, "    var slot = ((x * (2654435761 as u64)) as i64) & mask")
        rt_emit_line(&src, "    var saw_freed: bool = false")
        rt_emit_line(&src, "    var pr: i64 = 0")
        rt_emit_line(&src, "    while pr < cap {")
        rt_emit_line(&src, "        let cur = htp[slot]")
        rt_emit_line(&src, "        if cur == (0 as u64) { break }")
        rt_emit_line(&src, "        if cur == bp {")
        rt_emit_line(&src, "            let ri: i64 = htr[slot] as i64")
        rt_emit_line(&src, "            let r = &rec[ri]")
        rt_emit_line(&src, "            if r.st == (2 as i32) { saw_freed = true; break }")
        rt_emit_line(&src, "            if r.st == (3 as i32) { break }")
        rt_emit_line(&src, "            let rsz = r.sz")
        if g_mem_mode == 2 {
            rt_emit_line(&src, "            if rsz > 0 && (dp < bp || dp + (asz as u64) > bp + (rsz as u64)) { return 6 }")
        } else {
            rt_emit_line(&src, "            if rsz > 0 && (dp < bp || dp + (asz as u64) > bp + (rsz as u64)) { return 7 }")
        }
        rt_emit_line(&src, "            if !held && r.st == (1 as i32) && rsz > 0 { __ficsh_rt_mru_base = bp; __ficsh_rt_mru_size = rsz as u64 }")
        rt_emit_line(&src, "            return 0")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        slot = (slot + 1) & mask")
        rt_emit_line(&src, "        pr += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    var n = __ficsh_rt_rec_cnt")
        rt_emit_line(&src, "    if n > __ficsh_rt_rec_cap { n = __ficsh_rt_rec_cap }")
        rt_emit_line(&src, "    var i: i64 = 0")
        rt_emit_line(&src, "    while i < n {")
        rt_emit_line(&src, "        let r = &rec[i]")
        rt_emit_line(&src, "        let ab = r.ptr")
        rt_emit_line(&src, "        let rsz = r.sz")
        rt_emit_line(&src, "        var span: u64 = rsz as u64")
        rt_emit_line(&src, "        if span == (0 as u64) { span = 64 as u64 }")
        rt_emit_line(&src, "        if bp >= ab && bp < ab + span {")
        rt_emit_line(&src, "            if r.st == (1 as i32) {")
        if g_mem_mode == 2 {
            rt_emit_line(&src, "                if rsz > 0 && (dp < ab || dp + (asz as u64) > ab + (rsz as u64)) { return 6 }")
        } else {
            rt_emit_line(&src, "                if rsz > 0 && (dp < ab || dp + (asz as u64) > ab + (rsz as u64)) { return 7 }")
        }
        rt_emit_line(&src, "                if !held && rsz > 0 { __ficsh_rt_mru_base = ab; __ficsh_rt_mru_size = rsz as u64 }")
        rt_emit_line(&src, "                return 0")
        rt_emit_line(&src, "            }")
        rt_emit_line(&src, "            if r.st == (2 as i32) { saw_freed = true }")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        i += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    if saw_freed { return 5 }")
        rt_emit_line(&src, "    return __ficsh_rt_check_access_locked(dp, asz, line, held)")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_check_prov(base_p: *u8, der_p: *u8, asz: i64, line: i64) {")
        rt_emit_line(&src, "    let mx = atomic_load_ord(&__ficsh_rt_max_addr, 1)")
        rt_emit_line(&src, "    if mx == (0 as u64) { return }")
        rt_emit_line(&src, "    let bp = base_p as u64")
        rt_emit_line(&src, "    let dp = der_p as u64")
        rt_emit_line(&src, "    let held = __ficsh_rt_lock_acq()")
        rt_emit_line(&src, "    let trap_k = __ficsh_rt_check_prov_locked(bp, dp, asz, line, held)")
        rt_emit_line(&src, "    __ficsh_rt_lock_rel(held)")
        rt_emit_line(&src, "    if trap_k != 0 { __ficsh_rt_trap(trap_k, line) }")
        rt_emit_line(&src, "}")
    }

    lex_source(src.data, src.len, "<ficsh_rt>")
}

fn mem_rt_resolve_symbols() {
    g_rt_fn_trap         = func_find(fnv1a_cstr("__ficsh_rt_trap"))
    g_rt_fn_on_alloc     = func_find(fnv1a_cstr("__ficsh_rt_on_alloc"))
    g_rt_fn_on_free      = func_find(fnv1a_cstr("__ficsh_rt_on_free"))
    g_rt_fn_pre_realloc  = func_find(fnv1a_cstr("__ficsh_rt_pre_realloc"))
    g_rt_fn_on_realloc   = func_find(fnv1a_cstr("__ficsh_rt_on_realloc"))
    g_rt_fn_on_exit      = func_find(fnv1a_cstr("__ficsh_rt_on_exit"))
    g_rt_fn_check_access = func_find(fnv1a_cstr("__ficsh_rt_check_access"))
    g_rt_fn_check_prov   = func_find(fnv1a_cstr("__ficsh_rt_check_prov"))
    g_rt_gl_min_addr     = global_find(fnv1a_cstr("__ficsh_rt_min_addr"))
    g_rt_gl_max_addr     = global_find(fnv1a_cstr("__ficsh_rt_max_addr"))
    g_rt_gl_mru_base     = global_find(fnv1a_cstr("__ficsh_rt_mru_base"))
    g_rt_gl_mru_size     = global_find(fnv1a_cstr("__ficsh_rt_mru_size"))
}

fn mem_rt_instrument_fn(fi: i64) {
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    if cnt <= 0 { return }
    let is_alloc_impl = (g_funcs[fi].alloc_role != AllocRole.None) ||
                        str_eq_cstr(g_funcs[fi].name_ptr, g_funcs[fi].name_len, "heap_alloc_slow")
    var vc = g_funcs[fi].vreg_count
    let scnt = g_funcs[fi].slot_count

    mem_rt_ensure_vreg_cap(vc + 64)
    mem_rt_ensure_slot_cap(scnt)

    var v: i64 = 0
    while v < vc {
        g_rt_v_nonnull[v] = 0
        g_rt_v_static[v] = 0
        g_rt_v_pbase[v] = -1
        g_rt_v_slot[v] = -1
        v += 1
    }
    var si: i64 = 0
    while si < scnt {
        g_rt_s_static[si] = 0
        g_rt_s_nonnull[si] = 0
        g_rt_s_pbase[si] = -1
        si += 1
    }

    let new_start = g_ir_cnt
    var pend_cnt: i64 = 0

    var i: i64 = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        let op = inst.op

        if op == IROp.Label || op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ {
            // Reset per-BB non-null & intra-block provenance base on control-flow boundaries
            if op == IROp.Label {
                mem_rt_ensure_vreg_cap(vc)
                v = 0
                while v < vc {
                    if g_rt_v_static[v] == 0 { g_rt_v_nonnull[v] = 0 }
                    g_rt_v_pbase[v] = -1
                    v += 1
                }
                si = 0
                while si < scnt {
                    g_rt_s_nonnull[si] = g_rt_s_static[si]
                    g_rt_s_pbase[si] = -1
                    si += 1
                }
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].aux = inst.aux
            g_ir[ni].sret = inst.sret
            g_ir[ni].line = inst.line
            i += 1
            continue
        }

        if op == IROp.LeaLocal || op == IROp.LeaGlobal || op == IROp.LeaRodata || op == IROp.LeaFn {
            if inst.dst >= 0 {
                g_rt_v_nonnull[inst.dst] = 1
                g_rt_v_static[inst.dst] = 1
                g_rt_v_pbase[inst.dst] = -1
                g_rt_v_slot[inst.dst] = -1
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].line = inst.line
            i += 1
            continue
        }

        if op == IROp.SlotStore {
            if inst.imm >= 0 && inst.imm < scnt && inst.a >= 0 {
                g_rt_s_static[inst.imm] = g_rt_v_static[inst.a]
                g_rt_s_nonnull[inst.imm] = g_rt_v_nonnull[inst.a]
                g_rt_s_pbase[inst.imm] = g_rt_v_pbase[inst.a]
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].line = inst.line
            i += 1
            continue
        }
        if op == IROp.SlotLoad {
            if inst.dst >= 0 && inst.imm >= 0 && inst.imm < scnt {
                g_rt_v_static[inst.dst] = g_rt_s_static[inst.imm]
                g_rt_v_nonnull[inst.dst] = g_rt_s_nonnull[inst.imm]
                g_rt_v_pbase[inst.dst] = g_rt_s_pbase[inst.imm]
                g_rt_v_slot[inst.dst] = inst.imm
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].line = inst.line
            i += 1
            continue
        }
        if op == IROp.Mov || op == IROp.Cast || op == IROp.Add || op == IROp.Sub {
            if inst.dst >= 0 && inst.a >= 0 {
                g_rt_v_static[inst.dst] = g_rt_v_static[inst.a]
                if g_rt_v_static[inst.a] != 0 { g_rt_v_nonnull[inst.dst] = 1 }
                if op == IROp.Mov || op == IROp.Cast {
                    g_rt_v_nonnull[inst.dst] = g_rt_v_nonnull[inst.a]
                    g_rt_v_slot[inst.dst] = g_rt_v_slot[inst.a]
                }
                if g_rt_v_pbase[inst.a] >= 0 {
                    g_rt_v_pbase[inst.dst] = g_rt_v_pbase[inst.a]
                } else if (op == IROp.Add || op == IROp.Sub) && g_rt_v_static[inst.a] == 0 {
                    g_rt_v_pbase[inst.dst] = inst.a
                }
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].aux = inst.aux
            g_ir[ni].line = inst.line
            i += 1
            continue
        }

        // Memory loads, stores & atomic memory ops: emit NullTrap + MemCheck/ProvCheck
        if op == IROp.Load || op == IROp.Store || (op >= IROp.AtomicLoad && op <= IROp.AtomicFetchXor) {
            if inst.a >= 0 && g_rt_v_static[inst.a] == 0 {
                var null_chk_v = inst.a
                if g_rt_v_pbase[inst.a] >= 0 { null_chk_v = g_rt_v_pbase[inst.a] }
                let nslot = g_rt_v_slot[null_chk_v]
                if g_rt_v_nonnull[null_chk_v] == 0 && (nslot < 0 || g_rt_s_nonnull[nslot] == 0) {
                    let nt = ir_emit(IROp.NullTrap, -1, null_chk_v, -1, inst.line, TID_VOID)
                    g_ir[nt].line = inst.line
                    g_rt_v_nonnull[null_chk_v] = 1
                    if nslot >= 0 && nslot < scnt { g_rt_s_nonnull[nslot] = 1 }
                    g_stat_null_emitted += 1
                } else {
                    g_stat_null_elim += 1
                }
                if !is_alloc_impl {
                    if g_mem_mode == 2 {
                        let asz = type_sizeof(inst.tid)
                        let mc = ir_emit(IROp.MemCheck, -1, inst.a, -1, asz, TID_VOID)
                        g_ir[mc].aux = inst.line
                        g_ir[mc].line = inst.line
                        g_stat_memchk_emitted += 1
                    } else if g_mem_mode >= 3 {
                        let asz = type_sizeof(inst.tid)
                        let pb = g_rt_v_pbase[inst.a]
                        if pb >= 0 && pb != inst.a {
                            let pc = ir_emit(IROp.ProvCheck, -1, pb, inst.a, asz, TID_VOID)
                            g_ir[pc].aux = inst.line
                            g_ir[pc].line = inst.line
                        } else {
                            let mc = ir_emit(IROp.MemCheck, -1, inst.a, -1, asz, TID_VOID)
                            g_ir[mc].aux = inst.line
                            g_ir[mc].line = inst.line
                        }
                        g_stat_memchk_emitted += 1
                    }
                }
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].aux = inst.aux
            g_ir[ni].sret = inst.sret
            g_ir[ni].line = inst.line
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
            if role == AllocRole.Alloc || role == AllocRole.Free || role == AllocRole.Realloc {
                g_rt_program_has_allocs = 1
            }

            // Capture size arg & free ptr arg BEFORE flushing args
            var free_ptr_v: i64 = -1
            if (role == AllocRole.Free || role == AllocRole.Realloc) && role_arg >= 0 && role_arg < pend_cnt {
                free_ptr_v = g_ir[g_pass_arg_a[role_arg]].a
            }
            var alloc_sz_v: i64 = -1
            if role == AllocRole.Alloc && pend_cnt >= 1 {
                let a0 = &g_ir[g_pass_arg_a[0]]
                if type_is_int(a0.tid) { alloc_sz_v = a0.a }
            } else if role == AllocRole.Realloc && pend_cnt >= 2 {
                let a1 = &g_ir[g_pass_arg_a[1]]
                if type_is_int(a1.tid) { alloc_sz_v = a1.a }
            }

            // Pre-call hook for @free (checks + poisons) or @realloc (validates alive without poisoning)
            if role == AllocRole.Free && free_ptr_v >= 0 && g_rt_fn_on_free >= 0 {
                let line_v = vc; vc += 1
                ir_emit(IROp.ConstI, line_v, -1, -1, inst.line, TID_I64)
                ir_emit(IROp.Arg, -1, free_ptr_v, -1, 0, TID_PTR_U8)
                ir_emit(IROp.Arg, -1, line_v, -1, 1, TID_I64)
                let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_on_free, TID_VOID)
                g_ir[hc].aux = 2
            } else if role == AllocRole.Realloc && free_ptr_v >= 0 && g_rt_fn_pre_realloc >= 0 {
                let line_v = vc; vc += 1
                ir_emit(IROp.ConstI, line_v, -1, -1, inst.line, TID_I64)
                ir_emit(IROp.Arg, -1, free_ptr_v, -1, 0, TID_PTR_U8)
                ir_emit(IROp.Arg, -1, line_v, -1, 1, TID_I64)
                let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_pre_realloc, TID_VOID)
                g_ir[hc].aux = 2
            }

            // Emit original call args + call
            var pa: i64 = 0
            while pa < pend_cnt {
                let ai = &g_ir[g_pass_arg_a[pa]]
                let ni = ir_emit(ai.op, ai.dst, ai.a, ai.b, ai.imm, ai.tid)
                g_ir[ni].aux = ai.aux
                g_ir[ni].line = ai.line
                pa += 1
            }
            pend_cnt = 0

            let orig = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[orig].aux = inst.aux
            g_ir[orig].sret = inst.sret
            g_ir[orig].line = inst.line

            // Post-call hook for @alloc or @realloc (registers pointer, size & source line)
            if role == AllocRole.Alloc && inst.dst >= 0 && g_rt_fn_on_alloc >= 0 {
                var sz_v = alloc_sz_v
                if sz_v < 0 {
                    sz_v = vc; vc += 1
                    ir_emit(IROp.ConstI, sz_v, -1, -1, 0, TID_I64)
                }
                let line_v = vc; vc += 1
                ir_emit(IROp.ConstI, line_v, -1, -1, inst.line, TID_I64)
                ir_emit(IROp.Arg, -1, inst.dst, -1, 0, TID_PTR_U8)
                ir_emit(IROp.Arg, -1, sz_v, -1, 1, TID_I64)
                ir_emit(IROp.Arg, -1, line_v, -1, 2, TID_I64)
                let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_on_alloc, TID_VOID)
                g_ir[hc].aux = 3
                g_rt_v_pbase[inst.dst] = inst.dst
            } else if role == AllocRole.Realloc && inst.dst >= 0 && g_rt_fn_on_realloc >= 0 {
                var sz_v = alloc_sz_v
                if sz_v < 0 {
                    sz_v = vc; vc += 1
                    ir_emit(IROp.ConstI, sz_v, -1, -1, 0, TID_I64)
                }
                let line_v = vc; vc += 1
                ir_emit(IROp.ConstI, line_v, -1, -1, inst.line, TID_I64)
                if op == IROp.Call && g_rt_fn_on_alloc >= 0 {
                    // Internal FicshScript @realloc (e.g. heap_realloc) already freed old_ptr via hooked
                    // @free BEFORE returning it to the free list; only refresh new_ptr's line metadata
                    // so we never race with another thread reusing old_ptr
                    ir_emit(IROp.Arg, -1, inst.dst, -1, 0, TID_PTR_U8)
                    ir_emit(IROp.Arg, -1, sz_v, -1, 1, TID_I64)
                    ir_emit(IROp.Arg, -1, line_v, -1, 2, TID_I64)
                    let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_on_alloc, TID_VOID)
                    g_ir[hc].aux = 3
                } else {
                    var old_v = free_ptr_v
                    if old_v < 0 {
                        old_v = vc; vc += 1
                        ir_emit(IROp.ConstI, old_v, -1, -1, 0, TID_PTR_U8)
                    }
                    ir_emit(IROp.Arg, -1, old_v, -1, 0, TID_PTR_U8)
                    ir_emit(IROp.Arg, -1, inst.dst, -1, 1, TID_PTR_U8)
                    ir_emit(IROp.Arg, -1, sz_v, -1, 2, TID_I64)
                    ir_emit(IROp.Arg, -1, line_v, -1, 3, TID_I64)
                    let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_on_realloc, TID_VOID)
                    g_ir[hc].aux = 4
                }
                g_rt_v_pbase[inst.dst] = inst.dst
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

        let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
        g_ir[ni].aux = inst.aux
        g_ir[ni].sret = inst.sret
        g_ir[ni].line = inst.line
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
    var fi: i64 = 0
    while fi < g_func_cnt {
        if g_funcs[fi].defined != 0 && g_funcs[fi].is_runtime_fn == 0 {
            mem_rt_instrument_fn(fi)
            ir_reclaim_old()
        }
        fi += 1
    }
}
