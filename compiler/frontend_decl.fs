// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// FicshScript Compiler (ficshc) - Frontend Part 1:
//   Imports & Module Namespaces, @cfg, Attributes (@alloc/@free/@consume),
//   Parametric Generics Monomorphizer, Types, Global Aggregate Initializers

struct LoadedFile {
    path_hash: u64,
    path: *u8,
}

struct ModAlias {
    owner_mod_hash: u64,
    alias_hash: u64,
    mod_hash: u64,
}

// Generic struct/fn template recorded during prescan
struct GenTemplate {
    kind: i64,             // 0 = struct, 1 = fn
    name_hash: u64,
    mod_hash: u64,
    tok_pos: i64,          // token index of '[' starting type params
    tparam_hash: [4]u64,
    tparam_cnt: i64,
    is_packed: i64,
    align_val: i64,
    inline_hint: i64,
    abi: i64,
    alloc_role: i64,
    alloc_arg: i64,
    alloc_domain: u64,
    alloc_size_arg_p1: i64,
    alloc_flags: i64,
    res_kind: u64,
    res_fail: i64,
    res_arg: i64,
    contract_start: i64,
    contract_cnt: i64,
    no_bounds: i64,
    mem_suppress: i64,
}

// Instantiation cache entry (deduplicates monomorphized structs & functions)
struct GenInst {
    key_hash: u64,
    kind: i64,             // 0 = struct (result = TypeId), 1 = fn (result = func_idx)
    result_id: i64,
    tmpl_idx: i64,
    arg_tids: [4]i64,
    arg_cnt: i64,
    lowered: i64,          // for fn: 0 = pending lowering, 1 = lowered
}

// Growable frontend tables (no fixed caps)
var g_loaded_files: *LoadedFile = 0
var g_loaded_file_cap: i64 = 0
var g_loaded_file_cnt: i64 = 0

var g_mod_aliases: *ModAlias = 0
var g_mod_alias_cap: i64 = 0
var g_mod_alias_cnt: i64 = 0

var g_gen_tmpls: *GenTemplate = 0
var g_gen_tmpl_cap: i64 = 0
var g_gen_tmpl_cnt: i64 = 0

var g_gen_insts: *GenInst = 0
var g_gen_inst_cap: i64 = 0
var g_gen_inst_cnt: i64 = 0

// Growable active generic type-parameter binding stack during instantiation/lowering
var g_tbind_hash: *u64 = 0
var g_tbind_tid:  *i64 = 0
var g_tbind_cap:  i64 = 0
var g_tbind_cnt:  i64 = 0

// Growable recursive struct-field staging stack (no fields-per-struct limit)
var g_pfield_hash: *u64 = 0
var g_pfield_ptr:  **u8 = 0
var g_pfield_len:  *i64 = 0
var g_pfield_tid:  *i64 = 0
var g_pfield_off:  *i64 = 0
var g_pfield_cap:  i64 = 0
var g_pfield_top:  i64 = 0

// Parsed attributes attached to the next top-level declaration
struct AttrState {
    is_packed: i64,
    align_val: i64,
    inline_hint: i64,
    is_hot: i64,
    is_cold: i64,
    abi: i64,
    link_name: *u8,
    no_bounds: i64,
    cfg_ok: i64,           // 1 if @cfg matched (or no @cfg), 0 if skipped
    alloc_role: i64,       // AllocRole
    alloc_arg: i64,
    alloc_domain: u64,     // FNV-1a domain hash (0 = default)
    alloc_size_arg_p1: i64,// 0 = default, else 1-based size param index
    alloc_flags: i64,      // MF_* bitmask
    res_kind: u64,         // resource/lock kind hash
    res_fail: i64,         // 0=null/0, 1=<0, 2=false
    res_arg: i64,          // region/resource/lock param index
    contract_start: i64,
    contract_cnt: i64,
    is_exported: i64,      // 1 if @export
    mem_suppress: i64,     // MA_CAT_* | MA_SUPPRESS_WARN bitmask
}

var g_attr: AttrState

fn frontend_init() {
    g_loaded_file_cap = 256
    g_mod_alias_cap   = 1024
    g_gen_tmpl_cap    = 1024
    g_gen_inst_cap    = 4096
    g_tbind_cap       = 64
    g_pfield_cap      = 512

    g_loaded_files = mmap_alloc_buf(g_loaded_file_cap, sizeof(LoadedFile)) as *LoadedFile
    g_mod_aliases  = mmap_alloc_buf(g_mod_alias_cap, sizeof(ModAlias)) as *ModAlias
    g_gen_tmpls    = mmap_alloc_buf(g_gen_tmpl_cap, sizeof(GenTemplate)) as *GenTemplate
    g_gen_insts    = mmap_alloc_buf(g_gen_inst_cap, sizeof(GenInst)) as *GenInst
    g_tbind_hash   = mmap_alloc_buf(g_tbind_cap, sizeof(u64)) as *u64
    g_tbind_tid    = mmap_alloc_buf(g_tbind_cap, sizeof(i64)) as *i64
    g_pfield_hash  = mmap_alloc_buf(g_pfield_cap, sizeof(u64)) as *u64
    g_pfield_ptr   = mmap_alloc_buf(g_pfield_cap, sizeof(*u8)) as **u8
    g_pfield_len   = mmap_alloc_buf(g_pfield_cap, sizeof(i64)) as *i64
    g_pfield_tid   = mmap_alloc_buf(g_pfield_cap, sizeof(i64)) as *i64
    g_pfield_off   = mmap_alloc_buf(g_pfield_cap, sizeof(i64)) as *i64

    g_loaded_file_cnt = 0
    g_mod_alias_cnt = 0
    g_gen_tmpl_cnt = 0
    g_gen_inst_cnt = 0
    g_tbind_cnt = 0
    g_pfield_top = 0
    frontend_expr_init()
}

fn tbind_push(h: u64, tid: i64) {
    if g_tbind_cnt >= g_tbind_cap {
        let old_cap = g_tbind_cap
        var ncap = old_cap
        g_tbind_hash = mmap_grow_buf(g_tbind_hash as *u8, old_cap, sizeof(u64), g_tbind_cnt + 1, &ncap) as *u64
        g_tbind_tid  = mmap_grow_buf(g_tbind_tid as *u8, old_cap, sizeof(i64), g_tbind_cnt + 1, &g_tbind_cap) as *i64
    }
    g_tbind_hash[g_tbind_cnt] = h
    g_tbind_tid[g_tbind_cnt] = tid
    g_tbind_cnt += 1
}

fn pfield_push(fh: u64, fp: *u8, fl: i64, ftid: i64, foff: i64) {
    if g_pfield_top >= g_pfield_cap {
        let old_cap = g_pfield_cap
        var ncap = old_cap
        g_pfield_hash = mmap_grow_buf(g_pfield_hash as *u8, old_cap, sizeof(u64), g_pfield_top + 1, &ncap) as *u64
        g_pfield_ptr  = mmap_grow_buf(g_pfield_ptr as *u8, old_cap, sizeof(*u8), g_pfield_top + 1, &ncap) as **u8
        g_pfield_len  = mmap_grow_buf(g_pfield_len as *u8, old_cap, sizeof(i64), g_pfield_top + 1, &ncap) as *i64
        g_pfield_tid  = mmap_grow_buf(g_pfield_tid as *u8, old_cap, sizeof(i64), g_pfield_top + 1, &ncap) as *i64
        g_pfield_off  = mmap_grow_buf(g_pfield_off as *u8, old_cap, sizeof(i64), g_pfield_top + 1, &g_pfield_cap) as *i64
    }
    g_pfield_hash[g_pfield_top] = fh
    g_pfield_ptr[g_pfield_top] = fp
    g_pfield_len[g_pfield_top] = fl
    g_pfield_tid[g_pfield_top] = ftid
    g_pfield_off[g_pfield_top] = foff
    g_pfield_top += 1
}

fn gen_tmpls_ensure_cap(need: i64) {
    if need <= g_gen_tmpl_cap { return }
    g_gen_tmpls = mmap_grow_buf(g_gen_tmpls as *u8, g_gen_tmpl_cap, sizeof(GenTemplate), need, &g_gen_tmpl_cap) as *GenTemplate
}

fn gen_insts_ensure_cap(need: i64) {
    if need <= g_gen_inst_cap { return }
    g_gen_insts = mmap_grow_buf(g_gen_insts as *u8, g_gen_inst_cap, sizeof(GenInst), need, &g_gen_inst_cap) as *GenInst
}

fn attr_reset() {
    g_attr.is_packed = 0
    g_attr.align_val = 0
    g_attr.inline_hint = InlineHint.Normal
    g_attr.is_hot = 0
    g_attr.is_cold = 0
    g_attr.abi = AbiKind.Default
    g_attr.link_name = null as *u8
    g_attr.no_bounds = 0
    g_attr.cfg_ok = 1
    g_attr.alloc_role = AllocRole.None
    g_attr.alloc_arg = 0
    g_attr.alloc_domain = 0 as u64
    g_attr.alloc_size_arg_p1 = 0
    g_attr.alloc_flags = 0
    g_attr.res_kind = 0 as u64
    g_attr.res_fail = 0
    g_attr.res_arg = 0
    g_attr.contract_start = 0
    g_attr.contract_cnt = 0
    g_attr.is_exported = 0
    g_attr.mem_suppress = 0
}

// Compute canonical full-path module hash (normalizes '\' -> '/', strips leading "./" and trailing ".fs")
// Ensures "a/util.fs" and "b/util.fs" have distinct module identities
fn mod_hash_from_file(path: *u8) -> u64 {
    if path == null { return 0 as u64 }
    let len = cstr_len(path)
    var start: i64 = 0
    while start + 2 <= len && path[start] == '.' && (path[start + 1] == '/' || path[start + 1] == '\\') {
        start += 2
    }
    var end = len
    if end >= start + 3 && path[end - 3] == '.' && path[end - 2] == 'f' && path[end - 1] == 's' {
        end -= 3
    }
    if end <= start { return 0 as u64 }
    var h: u64 = 0xcbf29ce484222325 as u64
    let prime: u64 = 0x00000100000001b3 as u64
    var i = start
    while i < end {
        var ch = path[i]
        if ch == '\\' { ch = '/' as u8 }
        h = h ^ (ch as u64)
        h = h * prime
        i += 1
    }
    return h
}

fn cur_mod_hash() -> u64 {
    return mod_hash_from_file(cur_tok().file)
}

fn mod_alias_add(owner_mh: u64, alias_h: u64, mod_h: u64) {
    var i: i64 = 0
    while i < g_mod_alias_cnt {
        if g_mod_aliases[i].owner_mod_hash == owner_mh && g_mod_aliases[i].alias_hash == alias_h {
            g_mod_aliases[i].mod_hash = mod_h
            return
        }
        i += 1
    }
    if g_mod_alias_cnt >= g_mod_alias_cap {
        g_mod_aliases = mmap_grow_buf(g_mod_aliases as *u8, g_mod_alias_cap, sizeof(ModAlias), g_mod_alias_cnt + 1, &g_mod_alias_cap) as *ModAlias
    }
    g_mod_aliases[g_mod_alias_cnt].owner_mod_hash = owner_mh
    g_mod_aliases[g_mod_alias_cnt].alias_hash = alias_h
    g_mod_aliases[g_mod_alias_cnt].mod_hash = mod_h
    g_mod_alias_cnt += 1
}

fn mod_alias_find(alias_h: u64) -> u64 {
    let cur_mh = cur_mod_hash()
    var i: i64 = 0
    while i < g_mod_alias_cnt {
        if g_mod_aliases[i].owner_mod_hash == cur_mh && g_mod_aliases[i].alias_hash == alias_h {
            return g_mod_aliases[i].mod_hash
        }
        i += 1
    }
    return 0 as u64
}

// O(1) Qualified symbol lookups (probe same open-addressing hash tables)
fn func_find_mod(mh: u64, nh: u64) -> i64 {
    var slot = (nh as i64) & g_ht_func_mask
    while true {
        let idx = g_ht_func[slot]
        if idx < 0 { return -1 }
        if g_funcs[idx].mod_hash == mh && g_funcs[idx].name_hash == nh { return idx }
        slot = (slot + 1) & g_ht_func_mask
    }
    return -1
}

fn func_find_cur(mh: u64, nh: u64) -> i64 {
    let local = func_find_mod(mh, nh)
    if local >= 0 { return local }
    return func_find(nh)
}

fn extern_fn_find_mod(mh: u64, nh: u64) -> i64 {
    var slot = (nh as i64) & g_ht_extfn_mask
    while true {
        let idx = g_ht_extfn[slot]
        if idx < 0 { return -1 }
        if g_ext_fns[idx].mod_hash == mh && g_ext_fns[idx].name_hash == nh { return idx }
        slot = (slot + 1) & g_ht_extfn_mask
    }
    return -1
}

fn extern_fn_find_cur(mh: u64, nh: u64) -> i64 {
    let local = extern_fn_find_mod(mh, nh)
    if local >= 0 { return local }
    return extern_fn_find(nh)
}

fn const_find_mod(mh: u64, nh: u64) -> i64 {
    var slot = (nh as i64) & g_ht_const_mask
    while true {
        let idx = g_ht_const[slot]
        if idx < 0 { return -1 }
        if g_consts[idx].mod_hash == mh && g_consts[idx].name_hash == nh { return idx }
        slot = (slot + 1) & g_ht_const_mask
    }
    return -1
}

fn const_find_cur(mh: u64, nh: u64) -> i64 {
    let local = const_find_mod(mh, nh)
    if local >= 0 { return local }
    return const_find(nh)
}

fn global_find_mod(mh: u64, nh: u64) -> i64 {
    var slot = (nh as i64) & g_ht_global_mask
    while true {
        let idx = g_ht_global[slot]
        if idx < 0 { return -1 }
        if g_globals[idx].mod_hash == mh && g_globals[idx].name_hash == nh { return idx }
        slot = (slot + 1) & g_ht_global_mask
    }
    return -1
}

fn global_find_cur(mh: u64, nh: u64) -> i64 {
    let local = global_find_mod(mh, nh)
    if local >= 0 { return local }
    return global_find(nh)
}

// Files are identified like modules (mod_hash_from_file: leading "./" and '\\' vs '/' ignored), so a file
// reached through two spellings, e.g. `./a.fs` on the command line and `import a`, is lexed only once.
fn file_already_loaded(path: *u8) -> bool {
    let h = mod_hash_from_file(path)
    var i: i64 = 0
    while i < g_loaded_file_cnt {
        if g_loaded_files[i].path_hash == h {
            return true
        }
        i += 1
    }
    return false
}

fn mark_file_loaded(path: *u8) {
    if file_already_loaded(path) { return }
    if g_loaded_file_cnt >= g_loaded_file_cap {
        g_loaded_files = mmap_grow_buf(g_loaded_files as *u8, g_loaded_file_cap, sizeof(LoadedFile), g_loaded_file_cnt + 1, &g_loaded_file_cap) as *LoadedFile
    }
    let idx = g_loaded_file_cnt
    g_loaded_file_cnt += 1
    g_loaded_files[idx].path_hash = mod_hash_from_file(path)
    g_loaded_files[idx].path = path
}

fn resolve_import_path(rel_path: *u8, out_len: *i64) -> *u8 {
    if file_already_loaded(rel_path) {
        out_len[0] = -1
        return null as *u8
    }
    var src = read_file_into(rel_path, out_len)
    if src != null {
        mark_file_loaded(str_dup_cstr(rel_path, cstr_len(rel_path)))
        return src
    }
    var d: i64 = 0
    while d < g_inc_dir_cnt {
        let dir = g_inc_dirs[d]
        let dlen = cstr_len(dir)
        let rlen = cstr_len(rel_path)
        let full = arena_alloc(dlen + 1 + rlen + 1)
        mem_copy(full, dir, dlen)
        full[dlen] = '/' as u8
        mem_copy(full + dlen + 1, rel_path, rlen)
        full[dlen + 1 + rlen] = 0 as u8
        if file_already_loaded(full) {
            mark_file_loaded(str_dup_cstr(rel_path, rlen))
            out_len[0] = -1
            return null as *u8
        }
        src = read_file_into(full, out_len)
        if src != null {
            mark_file_loaded(full)
            mark_file_loaded(str_dup_cstr(rel_path, rlen))
            return src
        }
        d += 1
    }
    out_len[0] = 0
    return null as *u8
}

fn load_and_lex_file(path: *u8) {
    if file_already_loaded(path) { return }
    var flen: i64 = 0
    let src = read_file_into(path, &flen)
    if src == null {
        eprint_cstr("ficshc error: cannot open source file: ")
        eprint_cstr(path)
        eprint_cstr("\n")
        sys_exit(1)
    }
    mark_file_loaded(path)
    let start_tok = g_tok_cnt
    lex_source(src, flen, path)

    // Scan newly lexed tokens (and any transitively imported tokens appended to g_toks)
    var i = start_tok
    while i < g_tok_cnt {
        if g_toks[i].kind == TokKind.KwImport {
            let imp_file = g_toks[i].file
            let imp_line = g_toks[i].line
            let owner_mh = mod_hash_from_file(imp_file)
            i += 1
            var pbuf: [512]u8
            var plen: i64 = 0
            var last_p: *u8 = null as *u8
            var last_l: i64 = 0
            while i < g_tok_cnt && g_toks[i].kind == TokKind.Ident {
                if plen > 0 {
                    pbuf[plen] = '/' as u8
                    plen += 1
                }
                last_p = g_toks[i].ptr
                last_l = g_toks[i].len
                mem_copy(&pbuf[plen], last_p, last_l)
                plen += last_l
                i += 1
                if i < g_tok_cnt && g_toks[i].kind == TokKind.Dot {
                    i += 1
                } else {
                    break
                }
            }
            if plen == 0 || last_p == null {
                die_at(imp_file, imp_line, "expected module path after 'import'")
            }
            let mod_h = fnv1a(&pbuf[0], plen)
            var alias_h = fnv1a(last_p, last_l)
            if i + 1 < g_tok_cnt && g_toks[i].kind == TokKind.KwAs && g_toks[i + 1].kind == TokKind.Ident {
                alias_h = fnv1a(g_toks[i + 1].ptr, g_toks[i + 1].len)
                i += 2
            }
            mod_alias_add(owner_mh, alias_h, mod_h)

            pbuf[plen]     = '.' as u8
            pbuf[plen + 1] = 'f' as u8
            pbuf[plen + 2] = 's' as u8
            pbuf[plen + 3] = 0 as u8

            var ilen: i64 = 0
            let isrc = resolve_import_path(&pbuf[0], &ilen)
            if isrc == null && ilen != -1 {
                die_at_tok_text(imp_file, imp_line, "cannot find imported module", &pbuf[0], plen + 3)
            }
            if isrc != null {
                let dup_p = str_dup_cstr(&pbuf[0], plen + 3)
                lex_source(isrc, ilen, dup_p)
            }
            continue
        }
        i += 1
    }
}

// --- Compile-time @cfg(...) & `comptime if` condition evaluator (supports &&, ||, !, parens) ---
fn eval_cfg_atom() -> bool {
    if tok_kind() == TokKind.Bang {
        tok_adv()
        return !eval_cfg_atom()
    }
    if tok_kind() == TokKind.LParen {
        tok_adv()
        let v = eval_cfg_or()
        tok_expect(TokKind.RParen, "expected ')' in @cfg(...) / comptime if")
        return v
    }
    let kt = cur_tok()
    let kp = kt.ptr
    let kl = kt.len
    tok_adv()
    let is_eq = (tok_kind() == TokKind.Eq)
    if tok_kind() != TokKind.Eq && tok_kind() != TokKind.Ne {
        tok_die("expected '==' or '!=' in @cfg(...) / comptime if")
    }
    tok_adv()
    let vt = cur_tok()
    let vp = vt.ptr
    let vl = vt.len
    tok_adv()

    var matched: bool = false
    if str_eq_cstr(kp, kl, "os") {
        if g_target_os == OS_LINUX   && str_eq_cstr(vp, vl, "linux")   { matched = true }
        if g_target_os == OS_WINDOWS && str_eq_cstr(vp, vl, "windows") { matched = true }
        if g_target_os == OS_MACOS   && str_eq_cstr(vp, vl, "macos")   { matched = true }
        if g_target_os == OS_ANDROID && str_eq_cstr(vp, vl, "android") { matched = true }
    } else if str_eq_cstr(kp, kl, "arch") {
        if g_target_arch == ARCH_X86_64  && str_eq_cstr(vp, vl, "x86_64")  { matched = true }
        if g_target_arch == ARCH_AARCH64 && str_eq_cstr(vp, vl, "aarch64") { matched = true }
    } else if str_eq_cstr(kp, kl, "cpu") {
        if g_cpu_profile == CPU_BASELINE && str_eq_cstr(vp, vl, "baseline")  { matched = true }
        if g_cpu_profile == CPU_V2       && str_eq_cstr(vp, vl, "x86-64-v2") { matched = true }
        if g_cpu_profile == CPU_V3       && str_eq_cstr(vp, vl, "x86-64-v3") { matched = true }
        if g_cpu_profile == CPU_ARM_LSE  && (str_eq_cstr(vp, vl, "lse") || str_eq_cstr(vp, vl, "armv8.1-a")) { matched = true }
        if g_cpu_apple_m1 != 0           && str_eq_cstr(vp, vl, "apple-m1")  { matched = true }
        if g_cpu_profile == CPU_NATIVE   && str_eq_cstr(vp, vl, "native")    { matched = true }
    } else if str_eq_cstr(kp, kl, "feature") {
        if str_eq_cstr(vp, vl, "sse4_1") && cpu_has(CPU_FEAT_SSE4_1) { matched = true }
        if str_eq_cstr(vp, vl, "popcnt") && (g_target_arch == ARCH_AARCH64 || cpu_has(CPU_FEAT_POPCNT)) { matched = true }
        if str_eq_cstr(vp, vl, "avx2")   && target_has_vec256()      { matched = true }
        if str_eq_cstr(vp, vl, "fma")    && target_has_fma()         { matched = true }
        if str_eq_cstr(vp, vl, "bmi1")   && cpu_has(CPU_FEAT_BMI1)   { matched = true }
        if str_eq_cstr(vp, vl, "lzcnt")  && (g_target_arch == ARCH_AARCH64 || cpu_has(CPU_FEAT_LZCNT)) { matched = true }
        if str_eq_cstr(vp, vl, "neon")   && g_target_arch == ARCH_AARCH64 { matched = true }
        if str_eq_cstr(vp, vl, "lse")    && cpu_has(ARM_FEAT_LSE)    { matched = true }
    } else if str_eq_cstr(kp, kl, "threading") {
        if g_single_threaded != 0 && str_eq_cstr(vp, vl, "single") { matched = true }
        if g_single_threaded == 0 && str_eq_cstr(vp, vl, "multi")  { matched = true }
    } else if str_eq_cstr(kp, kl, "output") {
        if g_emit_shared != 0 && str_eq_cstr(vp, vl, "shared") { matched = true }
        if g_emit_shared == 0 && str_eq_cstr(vp, vl, "exe")    { matched = true }
    } else if str_eq_cstr(kp, kl, "memory") {
        if g_mem_mode == 0 && str_eq_cstr(vp, vl, "off")        { matched = true }
        if g_mem_mode == 1 && str_eq_cstr(vp, vl, "fast")       { matched = true }
        if g_mem_mode == 2 && str_eq_cstr(vp, vl, "strict")     { matched = true }
        if g_mem_mode == 3 && str_eq_cstr(vp, vl, "provenance") { matched = true }
        if g_mem_mode == 4 && str_eq_cstr(vp, vl, "tsan")       { matched = true }
        if g_mem_mode == 5 && str_eq_cstr(vp, vl, "full")       { matched = true }
    }
    if is_eq { return matched }
    return !matched
}

fn eval_cfg_and() -> bool {
    var lhs = eval_cfg_atom()
    while tok_kind() == TokKind.And {
        tok_adv()
        let rhs = eval_cfg_atom()
        if !rhs { lhs = false }
    }
    return lhs
}

fn eval_cfg_or() -> bool {
    var lhs = eval_cfg_and()
    while tok_kind() == TokKind.Or {
        tok_adv()
        let rhs = eval_cfg_and()
        if rhs { lhs = true }
    }
    return lhs
}

fn eval_cfg_cond() -> bool {
    return eval_cfg_or()
}

// Helper to append a MemContract to the active attribute list
fn attr_add_contract(kind: i64, ptr_arg: i64, len_arg: i64) {
    if g_attr.contract_cnt == 0 {
        g_attr.contract_start = g_mem_contract_cnt
    }
    mem_contract_push(kind, ptr_arg, len_arg)
    g_attr.contract_cnt += 1
}

// --- Attribute Parser ---
fn parse_attrs_mode(in_2a: bool) {
    attr_reset()
    while true {
        skip_semis()
        if tok_kind() == TokKind.KwPub {
            tok_adv()
            continue
        }
        if tok_kind() != TokKind.At {
            break
        }
        tok_adv() // '@'
        if tok_kind() != TokKind.Ident {
            tok_die("expected attribute name after '@'")
        }
        let t = cur_tok()
        let ap = t.ptr
        let al = t.len
        tok_adv()

        if str_eq_cstr(ap, al, "packed") {
            g_attr.is_packed = 1
        } else if str_eq_cstr(ap, al, "hot") {
            g_attr.is_hot = 1
        } else if str_eq_cstr(ap, al, "cold") {
            g_attr.is_cold = 1
        } else if str_eq_cstr(ap, al, "no_bounds_check") {
            g_attr.no_bounds = 1
        } else if str_eq_cstr(ap, al, "no_mem_audit") {
            g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_ALL | MA_SUPPRESS_WARN
        } else if str_eq_cstr(ap, al, "allow") {
            if tok_kind() == TokKind.LParen {
                tok_adv()
                while tok_kind() != TokKind.RParen && tok_kind() != TokKind.Eof {
                    if tok_kind() == TokKind.Comma { tok_adv(); continue }
                    let wt = cur_tok()
                    if str_eq_cstr(wt.ptr, wt.len, "mem_leak")            { g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_LEAK }
                    else if str_eq_cstr(wt.ptr, wt.len, "mem_uaf")        { g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_UAF }
                    else if str_eq_cstr(wt.ptr, wt.len, "mem_double_free") { g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_DFREE }
                    else if str_eq_cstr(wt.ptr, wt.len, "mem_escape")     { g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_ESCAPE }
                    else if str_eq_cstr(wt.ptr, wt.len, "mem_null")       { g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_NULL }
                    else if str_eq_cstr(wt.ptr, wt.len, "mem_oob")        { g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_OOB }
                    else if str_eq_cstr(wt.ptr, wt.len, "mem_unchecked_alloc") { g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_UNCHECKED }
                    else if str_eq_cstr(wt.ptr, wt.len, "mem_concurrent") { g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_CONCURRENT }
                    else if str_eq_cstr(wt.ptr, wt.len, "mem_race")       { g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_RACE }
                    else if str_eq_cstr(wt.ptr, wt.len, "mem_uninit")     { g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_UNINIT }
                    else if str_eq_cstr(wt.ptr, wt.len, "mem_alloc_overflow") { g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_ALLOC_OVF }
                    else if str_eq_cstr(wt.ptr, wt.len, "mem_interior_free") { g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_INTERIOR }
                    else if str_eq_cstr(wt.ptr, wt.len, "mem_ptr_int_cast") { g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_PTR_INT }
                    else if str_eq_cstr(wt.ptr, wt.len, "mem_indirect_call") { g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_INDIRECT }
                    else if str_eq_cstr(wt.ptr, wt.len, "mem_alloc_mismatch") { g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_MISMATCH }
                    else if str_eq_cstr(wt.ptr, wt.len, "mem_ffi")        { g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_FFI }
                    else if str_eq_cstr(wt.ptr, wt.len, "mem_resource")   { g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_RESOURCE }
                    else if str_eq_cstr(wt.ptr, wt.len, "mem_lock")       { g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_LOCK }
                    else if str_eq_cstr(wt.ptr, wt.len, "mem_warn")       { g_attr.mem_suppress = g_attr.mem_suppress | MA_SUPPRESS_WARN }
                    else if str_eq_cstr(wt.ptr, wt.len, "mem_all")        { g_attr.mem_suppress = g_attr.mem_suppress | MA_CAT_ALL | MA_SUPPRESS_WARN }
                    tok_adv()
                }
                if tok_kind() == TokKind.RParen { tok_adv() }
            }
        } else if str_eq_cstr(ap, al, "alloc") {
            g_attr.alloc_role = AllocRole.Alloc
            if tok_kind() == TokKind.LParen {
                if in_2a {
                    skip_balanced_parens()
                } else {
                    tok_adv()
                    var pos_i: i64 = 0
                    while tok_kind() != TokKind.RParen && tok_kind() != TokKind.Eof {
                        if tok_kind() == TokKind.Comma { tok_adv(); continue }
                        if tok_kind() == TokKind.Ident && peek_kind(1) == TokKind.Assign {
                            let kt = cur_tok()
                            tok_adv(); tok_adv() // key '='
                            if str_eq_cstr(kt.ptr, kt.len, "domain") {
                                let sv = cur_tok()
                                g_attr.alloc_domain = fnv1a(sv.ptr, sv.len)
                                tok_adv()
                            } else if str_eq_cstr(kt.ptr, kt.len, "size") {
                                g_attr.alloc_size_arg_p1 = eval_const_expr() + 1
                            } else if str_eq_cstr(kt.ptr, kt.len, "zeroed") {
                                if tok_kind() == TokKind.KwTrue { g_attr.alloc_flags = g_attr.alloc_flags | MF_ZEROED; tok_adv() }
                                else if tok_kind() == TokKind.KwFalse { g_attr.alloc_flags = g_attr.alloc_flags & (~MF_ZEROED); tok_adv() }
                                else { if eval_const_expr() != 0 { g_attr.alloc_flags = g_attr.alloc_flags | MF_ZEROED } }
                            } else {
                                tok_adv()
                            }
                        } else if tok_kind() == TokKind.Str {
                            let sv = cur_tok()
                            g_attr.alloc_domain = fnv1a(sv.ptr, sv.len)
                            tok_adv()
                        } else {
                            let v = eval_const_expr()
                            if pos_i == 0 { g_attr.alloc_size_arg_p1 = v + 1 }
                            pos_i += 1
                        }
                    }
                    tok_expect(TokKind.RParen, "expected ')' after @alloc(...)")
                }
            }
        } else if str_eq_cstr(ap, al, "free") {
            g_attr.alloc_role = AllocRole.Free
            g_attr.alloc_arg = 0
            if tok_kind() == TokKind.LParen {
                if in_2a && !(peek_kind(1) == TokKind.Int && peek_kind(2) == TokKind.RParen) {
                    skip_balanced_parens()
                } else {
                    tok_adv()
                    var pos_i: i64 = 0
                    while tok_kind() != TokKind.RParen && tok_kind() != TokKind.Eof {
                        if tok_kind() == TokKind.Comma { tok_adv(); continue }
                        if tok_kind() == TokKind.Ident && peek_kind(1) == TokKind.Assign {
                            let kt = cur_tok()
                            tok_adv(); tok_adv()
                            if str_eq_cstr(kt.ptr, kt.len, "domain") {
                                let sv = cur_tok()
                                g_attr.alloc_domain = fnv1a(sv.ptr, sv.len)
                                tok_adv()
                            } else if str_eq_cstr(kt.ptr, kt.len, "ptr") || str_eq_cstr(kt.ptr, kt.len, "arg") {
                                g_attr.alloc_arg = eval_const_expr()
                            } else {
                                tok_adv()
                            }
                        } else if tok_kind() == TokKind.Str {
                            let sv = cur_tok()
                            g_attr.alloc_domain = fnv1a(sv.ptr, sv.len)
                            tok_adv()
                        } else {
                            let v = eval_const_expr()
                            if pos_i == 0 { g_attr.alloc_arg = v }
                            pos_i += 1
                        }
                    }
                    tok_expect(TokKind.RParen, "expected ')' after @free(...)")
                }
            }
        } else if str_eq_cstr(ap, al, "consume") {
            g_attr.alloc_role = AllocRole.Consume
            g_attr.alloc_arg = 0
            if tok_kind() == TokKind.LParen {
                if in_2a && !(peek_kind(1) == TokKind.Int && peek_kind(2) == TokKind.RParen) {
                    skip_balanced_parens()
                } else {
                    tok_adv()
                    if tok_kind() == TokKind.Ident && peek_kind(1) == TokKind.Assign {
                        tok_adv(); tok_adv()
                    }
                    g_attr.alloc_arg = eval_const_expr()
                    tok_expect(TokKind.RParen, "expected ')' after @consume(idx)")
                }
            }
        } else if str_eq_cstr(ap, al, "realloc") {
            g_attr.alloc_role = AllocRole.Realloc
            g_attr.alloc_arg = 0
            if tok_kind() == TokKind.LParen {
                if in_2a && !(peek_kind(1) == TokKind.Int && peek_kind(2) == TokKind.RParen) {
                    skip_balanced_parens()
                } else {
                    tok_adv()
                    var pos_i: i64 = 0
                    while tok_kind() != TokKind.RParen && tok_kind() != TokKind.Eof {
                        if tok_kind() == TokKind.Comma { tok_adv(); continue }
                        if tok_kind() == TokKind.Ident && peek_kind(1) == TokKind.Assign {
                            let kt = cur_tok()
                            tok_adv(); tok_adv()
                            if str_eq_cstr(kt.ptr, kt.len, "domain") {
                                let sv = cur_tok()
                                g_attr.alloc_domain = fnv1a(sv.ptr, sv.len)
                                tok_adv()
                            } else if str_eq_cstr(kt.ptr, kt.len, "ptr") || str_eq_cstr(kt.ptr, kt.len, "arg") {
                                g_attr.alloc_arg = eval_const_expr()
                            } else if str_eq_cstr(kt.ptr, kt.len, "size") {
                                g_attr.alloc_size_arg_p1 = eval_const_expr() + 1
                            } else {
                                tok_adv()
                            }
                        } else if tok_kind() == TokKind.Str {
                            let sv = cur_tok()
                            g_attr.alloc_domain = fnv1a(sv.ptr, sv.len)
                            tok_adv()
                        } else {
                            let v = eval_const_expr()
                            if pos_i == 0      { g_attr.alloc_arg = v }
                            else if pos_i == 1 { g_attr.alloc_size_arg_p1 = v + 1 }
                            pos_i += 1
                        }
                    }
                    tok_expect(TokKind.RParen, "expected ')' after @realloc(...)")
                }
            }
        } else if str_eq_cstr(ap, al, "region_init") || str_eq_cstr(ap, al, "region_alloc") ||
                  str_eq_cstr(ap, al, "region_reset") || str_eq_cstr(ap, al, "region_destroy") {
            if str_eq_cstr(ap, al, "region_init")         { g_attr.alloc_flags = g_attr.alloc_flags | MF_REGION_INIT }
            else if str_eq_cstr(ap, al, "region_alloc")   { g_attr.alloc_flags = g_attr.alloc_flags | MF_REGION_ALLOC }
            else if str_eq_cstr(ap, al, "region_reset")   { g_attr.alloc_flags = g_attr.alloc_flags | MF_REGION_RESET }
            else                                          { g_attr.alloc_flags = g_attr.alloc_flags | MF_REGION_DESTROY }
            g_attr.res_arg = 0
            if tok_kind() == TokKind.LParen {
                if in_2a {
                    skip_balanced_parens()
                } else {
                    tok_adv()
                    var pos_i: i64 = 0
                    while tok_kind() != TokKind.RParen && tok_kind() != TokKind.Eof {
                        if tok_kind() == TokKind.Comma { tok_adv(); continue }
                        if tok_kind() == TokKind.Ident && peek_kind(1) == TokKind.Assign {
                            let kt = cur_tok()
                            tok_adv(); tok_adv()
                            if str_eq_cstr(kt.ptr, kt.len, "region") || str_eq_cstr(kt.ptr, kt.len, "arg") {
                                g_attr.res_arg = eval_const_expr()
                            } else if str_eq_cstr(kt.ptr, kt.len, "size") {
                                g_attr.alloc_size_arg_p1 = eval_const_expr() + 1
                            } else {
                                tok_adv()
                            }
                        } else {
                            let v = eval_const_expr()
                            if pos_i == 0      { g_attr.res_arg = v }
                            else if pos_i == 1 { g_attr.alloc_size_arg_p1 = v + 1 }
                            pos_i += 1
                        }
                    }
                    tok_expect(TokKind.RParen, "expected ')' after @region_*(...)")
                }
            }
        } else if str_eq_cstr(ap, al, "reads") || str_eq_cstr(ap, al, "writes") || str_eq_cstr(ap, al, "inout") ||
                  str_eq_cstr(ap, al, "reads_cstr") || str_eq_cstr(ap, al, "writes_cstr") ||
                  str_eq_cstr(ap, al, "nonnull") || str_eq_cstr(ap, al, "escapes") {
            var ck: i64 = MC_READS
            if str_eq_cstr(ap, al, "writes")           { ck = MC_WRITES }
            else if str_eq_cstr(ap, al, "inout")       { ck = MC_INOUT }
            else if str_eq_cstr(ap, al, "reads_cstr")  { ck = MC_READS_CSTR }
            else if str_eq_cstr(ap, al, "writes_cstr") { ck = MC_WRITES_CSTR }
            else if str_eq_cstr(ap, al, "nonnull")     { ck = MC_NONNULL }
            else if str_eq_cstr(ap, al, "escapes")     { ck = MC_ESCAPES }
            if tok_kind() == TokKind.LParen {
                if in_2a {
                    skip_balanced_parens()
                } else {
                    tok_adv()
                    var c_ptr: i64 = 0
                    var c_len: i64 = -1
                    var pos_i: i64 = 0
                    while tok_kind() != TokKind.RParen && tok_kind() != TokKind.Eof {
                        if tok_kind() == TokKind.Comma { tok_adv(); continue }
                        if tok_kind() == TokKind.Ident && peek_kind(1) == TokKind.Assign {
                            let kt = cur_tok()
                            tok_adv(); tok_adv()
                            if str_eq_cstr(kt.ptr, kt.len, "ptr") || str_eq_cstr(kt.ptr, kt.len, "arg") {
                                c_ptr = eval_const_expr()
                            } else if str_eq_cstr(kt.ptr, kt.len, "len") || str_eq_cstr(kt.ptr, kt.len, "size") {
                                c_len = eval_const_expr()
                            } else {
                                tok_adv()
                            }
                        } else {
                            let v = eval_const_expr()
                            if pos_i == 0      { c_ptr = v }
                            else if pos_i == 1 { c_len = v }
                            pos_i += 1
                        }
                    }
                    tok_expect(TokKind.RParen, "expected ')' after memory contract attribute")
                    attr_add_contract(ck, c_ptr, c_len)
                }
            }
        } else if str_eq_cstr(ap, al, "resource_acquire") || str_eq_cstr(ap, al, "resource_release") || str_eq_cstr(ap, al, "resource_use") {
            if str_eq_cstr(ap, al, "resource_acquire")      { g_attr.alloc_flags = g_attr.alloc_flags | MF_RES_ACQUIRE }
            else if str_eq_cstr(ap, al, "resource_release") { g_attr.alloc_flags = g_attr.alloc_flags | MF_RES_RELEASE }
            else                                            { g_attr.alloc_flags = g_attr.alloc_flags | MF_RES_USE }
            if tok_kind() == TokKind.LParen {
                if in_2a {
                    skip_balanced_parens()
                } else {
                    tok_adv()
                    while tok_kind() != TokKind.RParen && tok_kind() != TokKind.Eof {
                        if tok_kind() == TokKind.Comma { tok_adv(); continue }
                        if tok_kind() == TokKind.Ident && peek_kind(1) == TokKind.Assign {
                            let kt = cur_tok()
                            tok_adv(); tok_adv()
                            if str_eq_cstr(kt.ptr, kt.len, "kind") {
                                let sv = cur_tok()
                                g_attr.res_kind = fnv1a(sv.ptr, sv.len)
                                tok_adv()
                            } else if str_eq_cstr(kt.ptr, kt.len, "fail") {
                                let sv = cur_tok()
                                if str_eq_cstr(sv.ptr, sv.len, "<0")        { g_attr.res_fail = 1 }
                                else if str_eq_cstr(sv.ptr, sv.len, "false") { g_attr.res_fail = 2 }
                                else                                         { g_attr.res_fail = 0 }
                                tok_adv()
                            } else if str_eq_cstr(kt.ptr, kt.len, "arg") || str_eq_cstr(kt.ptr, kt.len, "handle") {
                                g_attr.res_arg = eval_const_expr()
                            } else {
                                tok_adv()
                            }
                        } else if tok_kind() == TokKind.Str {
                            let sv = cur_tok()
                            g_attr.res_kind = fnv1a(sv.ptr, sv.len)
                            tok_adv()
                        } else {
                            g_attr.res_arg = eval_const_expr()
                        }
                    }
                    tok_expect(TokKind.RParen, "expected ')' after @resource_*(...)")
                }
            }
        } else if str_eq_cstr(ap, al, "lock_acquire") || str_eq_cstr(ap, al, "lock_try_acquire") || str_eq_cstr(ap, al, "lock_release") {
            if str_eq_cstr(ap, al, "lock_acquire")          { g_attr.alloc_flags = g_attr.alloc_flags | MF_LOCK_ACQ }
            else if str_eq_cstr(ap, al, "lock_try_acquire") { g_attr.alloc_flags = g_attr.alloc_flags | MF_LOCK_TRY; g_attr.res_fail = 2 }
            else                                            { g_attr.alloc_flags = g_attr.alloc_flags | MF_LOCK_REL }
            if tok_kind() == TokKind.LParen {
                if in_2a {
                    skip_balanced_parens()
                } else {
                    tok_adv()
                    while tok_kind() != TokKind.RParen && tok_kind() != TokKind.Eof {
                        if tok_kind() == TokKind.Comma { tok_adv(); continue }
                        if tok_kind() == TokKind.Ident && peek_kind(1) == TokKind.Assign {
                            let kt = cur_tok()
                            tok_adv(); tok_adv()
                            if str_eq_cstr(kt.ptr, kt.len, "kind") {
                                let sv = cur_tok()
                                g_attr.res_kind = fnv1a(sv.ptr, sv.len)
                                if str_eq_cstr(sv.ptr, sv.len, "rwlock_rd") { g_attr.alloc_flags = g_attr.alloc_flags | MF_RWLOCK_RD }
                                else if str_eq_cstr(sv.ptr, sv.len, "rwlock_wr") { g_attr.alloc_flags = g_attr.alloc_flags | MF_RWLOCK_WR }
                                tok_adv()
                            } else if str_eq_cstr(kt.ptr, kt.len, "arg") || str_eq_cstr(kt.ptr, kt.len, "lock") {
                                g_attr.res_arg = eval_const_expr()
                            } else {
                                tok_adv()
                            }
                        } else if tok_kind() == TokKind.Str {
                            let sv = cur_tok()
                            g_attr.res_kind = fnv1a(sv.ptr, sv.len)
                            if str_eq_cstr(sv.ptr, sv.len, "rwlock_rd") { g_attr.alloc_flags = g_attr.alloc_flags | MF_RWLOCK_RD }
                            else if str_eq_cstr(sv.ptr, sv.len, "rwlock_wr") { g_attr.alloc_flags = g_attr.alloc_flags | MF_RWLOCK_WR }
                            tok_adv()
                        } else {
                            g_attr.res_arg = eval_const_expr()
                        }
                    }
                    tok_expect(TokKind.RParen, "expected ')' after @lock_*(...)")
                }
            }
        } else if str_eq_cstr(ap, al, "thread_spawn") || str_eq_cstr(ap, al, "thread_join") || str_eq_cstr(ap, al, "thread_detach") {
            if str_eq_cstr(ap, al, "thread_spawn")     { g_attr.alloc_flags = g_attr.alloc_flags | MF_THREAD_SPAWN; g_attr.res_kind = fnv1a_cstr("thread") }
            else if str_eq_cstr(ap, al, "thread_join") { g_attr.alloc_flags = g_attr.alloc_flags | MF_THREAD_JOIN;  g_attr.res_kind = fnv1a_cstr("thread") }
            else                                       { g_attr.alloc_flags = g_attr.alloc_flags | MF_THREAD_DETACH; g_attr.res_kind = fnv1a_cstr("thread") }
            if tok_kind() == TokKind.LParen {
                if in_2a {
                    skip_balanced_parens()
                } else {
                    tok_adv()
                    var pos_i: i64 = 0
                    while tok_kind() != TokKind.RParen && tok_kind() != TokKind.Eof {
                        if tok_kind() == TokKind.Comma { tok_adv(); continue }
                        if tok_kind() == TokKind.Ident && peek_kind(1) == TokKind.Assign {
                            let kt = cur_tok()
                            tok_adv(); tok_adv()
                            if str_eq_cstr(kt.ptr, kt.len, "entry") { g_attr.alloc_arg = eval_const_expr() }
                            else if str_eq_cstr(kt.ptr, kt.len, "ctx") || str_eq_cstr(kt.ptr, kt.len, "handle") || str_eq_cstr(kt.ptr, kt.len, "arg") {
                                g_attr.res_arg = eval_const_expr()
                            } else { tok_adv() }
                        } else {
                            let v = eval_const_expr()
                            if str_eq_cstr(ap, al, "thread_spawn") {
                                if pos_i == 0 { g_attr.alloc_arg = v }
                                else if pos_i == 1 { g_attr.res_arg = v }
                            } else {
                                if pos_i == 0 { g_attr.res_arg = v }
                            }
                            pos_i += 1
                        }
                    }
                    tok_expect(TokKind.RParen, "expected ')' after @thread_*(...)")
                }
            }
        } else if str_eq_cstr(ap, al, "cfg") {
            tok_expect(TokKind.LParen, "expected '(' after @cfg")
            if !eval_cfg_cond() {
                g_attr.cfg_ok = 0
            }
            tok_expect(TokKind.RParen, "expected ')' after @cfg(...)")
        } else if str_eq_cstr(ap, al, "align") {
            if in_2a && tok_kind() == TokKind.LParen && !(peek_kind(1) == TokKind.Int && peek_kind(2) == TokKind.RParen) {
                skip_balanced_parens()
            } else {
                tok_expect(TokKind.LParen, "expected '(' after @align")
                g_attr.align_val = eval_const_expr()
                tok_expect(TokKind.RParen, "expected ')' after @align(N)")
            }
        } else if str_eq_cstr(ap, al, "inline") {
            g_attr.inline_hint = InlineHint.Always
            if tok_kind() == TokKind.LParen {
                tok_adv()
                let ht = cur_tok()
                if str_eq_cstr(ht.ptr, ht.len, "never") {
                    g_attr.inline_hint = InlineHint.Never
                } else {
                    g_attr.inline_hint = InlineHint.Always
                }
                tok_adv()
                tok_expect(TokKind.RParen, "expected ')' after @inline(...)")
            }
        } else if str_eq_cstr(ap, al, "export") {
            g_attr.is_exported = 1
        } else if str_eq_cstr(ap, al, "abi") {
            tok_expect(TokKind.LParen, "expected '(' after @abi")
            let st = cur_tok()
            if str_eq_cstr(st.ptr, st.len, "sysv") {
                g_attr.abi = AbiKind.SysV
            } else if str_eq_cstr(st.ptr, st.len, "win64") {
                g_attr.abi = AbiKind.Win64
            } else if str_eq_cstr(st.ptr, st.len, "aapcs64") {
                g_attr.abi = AbiKind.AAPCS64
            } else if str_eq_cstr(st.ptr, st.len, "darwin_arm64") {
                g_attr.abi = AbiKind.DarwinARM64
            } else {
                g_attr.abi = AbiKind.Default
            }
            tok_adv()
            tok_expect(TokKind.RParen, "expected ')' after @abi(...)")
        } else if str_eq_cstr(ap, al, "link_name") {
            tok_expect(TokKind.LParen, "expected '(' after @link_name")
            let st = cur_tok()
            g_attr.link_name = str_dup_cstr(st.ptr, st.len)
            tok_adv()
            tok_expect(TokKind.RParen, "expected ')' after @link_name(...)")
        } else {
            if tok_kind() == TokKind.LParen {
                tok_adv()
                var depth: i64 = 1
                while depth > 0 && tok_kind() != TokKind.Eof {
                    if tok_kind() == TokKind.LParen { depth += 1 }
                    else if tok_kind() == TokKind.RParen { depth -= 1 }
                    tok_adv()
                }
            }
        }
    }
}

fn parse_attrs() {
    parse_attrs_mode(false)
}

fn skip_balanced_braces() {
    tok_expect(TokKind.LBrace, "expected '{'")
    var depth: i64 = 1
    while depth > 0 && tok_kind() != TokKind.Eof {
        if tok_kind() == TokKind.LBrace { depth += 1 }
        else if tok_kind() == TokKind.RBrace { depth -= 1 }
        tok_adv()
    }
}

fn skip_balanced_parens() {
    tok_expect(TokKind.LParen, "expected '('")
    var depth: i64 = 1
    while depth > 0 && tok_kind() != TokKind.Eof {
        if tok_kind() == TokKind.LParen { depth += 1 }
        else if tok_kind() == TokKind.RParen { depth -= 1 }
        tok_adv()
    }
}

fn skip_balanced_brackets() {
    tok_expect(TokKind.LBrack, "expected '['")
    var depth: i64 = 1
    while depth > 0 && tok_kind() != TokKind.Eof {
        if tok_kind() == TokKind.LBrack { depth += 1 }
        else if tok_kind() == TokKind.RBrack { depth -= 1 }
        tok_adv()
    }
}

// Purely syntactic type skipper (for Pass 2a & @cfg(false) decl skipping without symbol lookups)
fn skip_type_syntax() {
    if tok_kind() == TokKind.LParen {
        skip_balanced_parens()
        return
    }
    if tok_kind() == TokKind.Star {
        tok_adv()
        while tok_kind() == TokKind.KwConst || tok_kind() == TokKind.KwNoalias {
            tok_adv()
        }
        skip_type_syntax()
        return
    }
    if tok_kind() == TokKind.LBrack {
        skip_balanced_brackets()
        skip_type_syntax()
        return
    }
    if tok_kind() == TokKind.At {
        // Effect-qualified fn pointer type: @alloc / @free(0) / @consume(0) / @realloc(0) fn(...)
        while tok_kind() == TokKind.At {
            tok_adv()
            if tok_kind() == TokKind.Ident { tok_adv() }
            if tok_kind() == TokKind.LParen { skip_balanced_parens() }
        }
    }
    if tok_kind() == TokKind.KwFn {
        tok_adv()
        if tok_kind() == TokKind.LParen { skip_balanced_parens() }
        if tok_kind() == TokKind.Arrow {
            tok_adv()
            skip_type_syntax()
        }
        return
    }
    if tok_kind() == TokKind.Ident {
        tok_adv()
        if tok_kind() == TokKind.Dot {
            tok_adv()
            if tok_kind() == TokKind.Ident { tok_adv() }
        }
        if tok_kind() == TokKind.LBrack {
            skip_balanced_brackets()
        }
        return
    }
    if tok_kind() != TokKind.Eof { tok_adv() }
}

// Skip a top-level const / global var initializer expression (respecting balanced delimiters & `as <Type>`)
fn skip_top_init_expr() {
    while tok_kind() != TokKind.Eof {
        let k = tok_kind()
        if k == TokKind.Semi {
            tok_adv()
            break
        }
        if k == TokKind.LParen {
            skip_balanced_parens()
            continue
        }
        if k == TokKind.LBrack {
            skip_balanced_brackets()
            continue
        }
        if k == TokKind.LBrace {
            skip_balanced_braces()
            continue
        }
        if k == TokKind.KwAs {
            tok_adv()
            skip_type_syntax()
            continue
        }
        if k == TokKind.KwFn || k == TokKind.KwStruct || k == TokKind.KwUnion ||
           k == TokKind.KwEnum || k == TokKind.KwConst || k == TokKind.KwVar ||
           k == TokKind.KwStatic || k == TokKind.KwExtern || k == TokKind.KwImport ||
           k == TokKind.KwType || k == TokKind.KwPub || k == TokKind.At {
            break
        }
        tok_adv()
    }
}

// Skip an entire top-level declaration (used when @cfg(...) evaluates to false)
fn skip_top_decl() {
    let k = tok_kind()
    if k == TokKind.KwFn {
        tok_adv()
        if tok_kind() == TokKind.Ident { tok_adv() }
        if tok_kind() == TokKind.LBrack { skip_balanced_brackets() }
        if tok_kind() == TokKind.LParen { skip_balanced_parens() }
        if tok_kind() == TokKind.Arrow { tok_adv(); skip_type_syntax() }
        if tok_kind() == TokKind.LBrace { skip_balanced_braces() }
        return
    }
    if k == TokKind.KwStruct || k == TokKind.KwUnion || k == TokKind.KwEnum {
        tok_adv()
        if tok_kind() == TokKind.Ident { tok_adv() }
        if tok_kind() == TokKind.LBrack { skip_balanced_brackets() }
        if tok_kind() == TokKind.LBrace { skip_balanced_braces() }
        return
    }
    if k == TokKind.KwExtern {
        tok_adv()
        if tok_kind() == TokKind.Str { tok_adv() }
        if tok_kind() == TokKind.KwFn { tok_adv() }
        if tok_kind() == TokKind.Ident { tok_adv() }
        if tok_kind() == TokKind.LParen { skip_balanced_parens() }
        if tok_kind() == TokKind.Arrow { tok_adv(); skip_type_syntax() }
        return
    }
    if k == TokKind.KwType {
        tok_adv()
        if tok_kind() == TokKind.Ident { tok_adv() }
        if tok_kind() == TokKind.Assign { tok_adv(); skip_type_syntax() }
        return
    }
    if k == TokKind.KwConst {
        tok_adv()
        if tok_kind() == TokKind.Ident { tok_adv() }
        if tok_kind() == TokKind.Colon { tok_adv(); skip_type_syntax() }
        if tok_kind() == TokKind.Assign { tok_adv(); skip_top_init_expr() }
        return
    }
    if k == TokKind.KwStatic || k == TokKind.KwVar {
        if k == TokKind.KwStatic { tok_adv() }
        if tok_kind() == TokKind.KwVar { tok_adv() }
        if tok_kind() == TokKind.Ident { tok_adv() }
        if tok_kind() == TokKind.Colon { tok_adv(); skip_type_syntax() }
        if tok_kind() == TokKind.Assign { tok_adv(); skip_top_init_expr() }
        return
    }
    if k == TokKind.KwImport {
        tok_adv()
        if tok_kind() == TokKind.Ident { tok_adv() }
        while tok_kind() == TokKind.Dot { tok_adv(); if tok_kind() == TokKind.Ident { tok_adv() } }
        if tok_kind() == TokKind.KwAs { tok_adv(); if tok_kind() == TokKind.Ident { tok_adv() } }
        return
    }
    if tok_kind() != TokKind.Eof { tok_adv() }
}

// Parametric Generics Template Registry & Monomorphizer
fn gen_tmpl_find(kind: i64, nh: u64) -> i64 {
    var i: i64 = 0
    while i < g_gen_tmpl_cnt {
        if g_gen_tmpls[i].kind == kind && g_gen_tmpls[i].name_hash == nh {
            return i
        }
        i += 1
    }
    return -1
}

fn gen_tmpl_find_mod(kind: i64, mh: u64, nh: u64) -> i64 {
    var i: i64 = 0
    while i < g_gen_tmpl_cnt {
        if g_gen_tmpls[i].kind == kind && g_gen_tmpls[i].mod_hash == mh && g_gen_tmpls[i].name_hash == nh {
            return i
        }
        i += 1
    }
    return -1
}

fn gen_tmpl_find_cur(kind: i64, mh: u64, nh: u64) -> i64 {
    let local = gen_tmpl_find_mod(kind, mh, nh)
    if local >= 0 { return local }
    return gen_tmpl_find(kind, nh)
}

fn gen_inst_key(tmpl_idx: i64, arg_tids: *i64, arg_cnt: i64) -> u64 {
    var h: u64 = (0xcbf29ce484222325 as u64) ^ (tmpl_idx as u64)
    let prime: u64 = 0x00000100000001b3 as u64
    h = h * prime
    var i: i64 = 0
    while i < arg_cnt {
        h = (h ^ (arg_tids[i] as u64)) * prime
        i += 1
    }
    return h
}

fn tbind_find(h: u64) -> i64 {
    var i = g_tbind_cnt - 1
    while i >= 0 {
        if g_tbind_hash[i] == h {
            return g_tbind_tid[i]
        }
        i -= 1
    }
    return -1
}

// Ensure any struct/union or fixed-array-of-struct type is laid out before querying size/align/fields
fn ensure_type_laid_out(tid: i64) {
    if tid < 0 { return }
    let k = g_types[tid].kind
    if k == TypeKind.Array {
        let inner = g_types[tid].inner
        ensure_type_laid_out(inner)
        g_types[tid].size = type_sizeof(inner) * g_types[tid].count
        g_types[tid].align = type_alignof(inner)
        return
    }
    if k == TypeKind.Struct || k == TypeKind.Union {
        let sid = g_types[tid].count
        if g_structs[sid].laid_out == 1 { return }
        if g_structs[sid].laid_out == 2 {
            tok_die("cyclic by-value struct/union definition")
        }
        if g_structs[sid].body_tok_pos >= 0 {
            let saved_pos = g_tok_pos
            g_tok_pos = g_structs[sid].body_tok_pos
            parse_struct_body(sid, g_structs[sid].is_union)
            g_tok_pos = saved_pos
        }
    }
}

// Layout fields of struct/union `sid` starting with current token at '{'
fn parse_struct_body(sid: i64, is_u: i64) {
    if g_structs[sid].laid_out == 1 {
        skip_balanced_braces()
        return
    }
    g_structs[sid].laid_out = 2
    tok_expect(TokKind.LBrace, "expected '{' in struct/union")
    let fbase = g_pfield_top
    var fcnt: i64 = 0
    var cur_off: i64 = 0
    var max_align: i64 = 1
    var max_size: i64 = 0
    let is_packed = g_structs[sid].is_packed

    while tok_kind() != TokKind.RBrace && tok_kind() != TokKind.Eof {
        skip_semis()
        if tok_kind() == TokKind.Comma { tok_adv(); continue }
        if tok_kind() == TokKind.RBrace { break }
        let ft = cur_tok()
        let fh = fnv1a(ft.ptr, ft.len)
        tok_adv()
        tok_expect(TokKind.Colon, "expected ':' after field name")
        // Note: parse_type/ensure_type_laid_out may recursively parse nested structs using g_pfield_top above ours!
        // Because nested structs push & pop back to the same top before returning, our slice [fbase .. fbase+fcnt) stays contiguous!
        let ftid = parse_type()
        ensure_type_laid_out(ftid)
        let fsz = type_sizeof(ftid)
        var fal = type_alignof(ftid)
        if is_packed != 0 { fal = 1 }
        if fal > max_align { max_align = fal }

        var foff: i64 = 0
        if is_u != 0 {
            foff = 0
            if fsz > max_size { max_size = fsz }
        } else {
            cur_off = align_up(cur_off, fal)
            foff = cur_off
            cur_off += fsz
        }
        pfield_push(fh, ft.ptr, ft.len, ftid, foff)
        fcnt += 1
    }
    tok_expect(TokKind.RBrace, "expected '}' closing struct/union")

    // Copy fields contiguously into g_fields after any nested recursive layouts finished
    fields_ensure_cap(g_field_cnt + fcnt)
    let fstart = g_field_cnt
    var ci: i64 = 0
    while ci < fcnt {
        let fi = g_field_cnt
        g_field_cnt += 1
        g_fields[fi].name_hash = g_pfield_hash[fbase + ci]
        g_fields[fi].name_ptr  = g_pfield_ptr[fbase + ci]
        g_fields[fi].name_len  = g_pfield_len[fbase + ci]
        g_fields[fi].type_id   = g_pfield_tid[fbase + ci]
        g_fields[fi].offset    = g_pfield_off[fbase + ci]
        ci += 1
    }
    g_pfield_top = fbase

    if g_structs[sid].explicit_align > max_align {
        max_align = g_structs[sid].explicit_align
    }
    var total_sz = cur_off
    if is_u != 0 { total_sz = max_size }
    if total_sz > 0 && is_packed == 0 {
        total_sz = align_up(total_sz, max_align)
    }
    g_structs[sid].field_start = fstart
    g_structs[sid].field_count = fcnt
    g_structs[sid].size = total_sz
    g_structs[sid].align = max_align
    g_structs[sid].laid_out = 1
    let tid = g_structs[sid].type_id
    g_types[tid].size = total_sz
    g_types[tid].align = max_align
}

// Instantiate generic struct `tmpl_idx` with concrete `arg_tids[0..arg_cnt]` -> TypeId
fn instantiate_gen_struct(tmpl_idx: i64, arg_tids: *i64, arg_cnt: i64) -> i64 {
    let key = gen_inst_key(tmpl_idx, arg_tids, arg_cnt)
    var i: i64 = 0
    while i < g_gen_inst_cnt {
        if g_gen_insts[i].kind == 0 && g_gen_insts[i].key_hash == key {
            return g_gen_insts[i].result_id
        }
        i += 1
    }
    if arg_cnt != g_gen_tmpls[tmpl_idx].tparam_cnt {
        tok_die("wrong number of generic type arguments for struct")
    }

    // Allocate fresh concrete StructInfo & TypeId immediately (allows self-referential *Vec[T]!)
    structs_ensure_cap(g_struct_cnt + 1)
    types_ensure_cap(g_type_cnt + 1)
    gen_insts_ensure_cap(g_gen_inst_cnt + 1)
    let sid = g_struct_cnt
    g_struct_cnt += 1
    let tid = g_type_cnt
    g_type_cnt += 1
    g_types[tid].kind = TypeKind.Struct
    g_types[tid].count = sid
    g_types[tid].size = 0
    g_types[tid].align = 1
    g_structs[sid].name_hash = key
    g_structs[sid].mod_hash = g_gen_tmpls[tmpl_idx].mod_hash
    g_structs[sid].name_ptr = "<generic_struct>"
    g_structs[sid].name_len = 16
    g_structs[sid].type_id = tid
    g_structs[sid].is_union = 0
    g_structs[sid].is_packed = g_gen_tmpls[tmpl_idx].is_packed
    g_structs[sid].explicit_align = g_gen_tmpls[tmpl_idx].align_val
    g_structs[sid].laid_out = 0
    g_structs[sid].body_tok_pos = -1
    struct_ht_put(key, sid)

    let gi = g_gen_inst_cnt
    g_gen_inst_cnt += 1
    g_gen_insts[gi].key_hash = key
    g_gen_insts[gi].kind = 0
    g_gen_insts[gi].result_id = tid
    g_gen_insts[gi].tmpl_idx = tmpl_idx
    g_gen_insts[gi].arg_cnt = arg_cnt
    i = 0
    while i < arg_cnt { g_gen_insts[gi].arg_tids[i] = arg_tids[i]; i += 1 }
    g_gen_insts[gi].lowered = 1

    // Save parser pos & bind type parameters
    let saved_pos = g_tok_pos
    let saved_tbind = g_tbind_cnt
    i = 0
    while i < arg_cnt {
        tbind_push(g_gen_tmpls[tmpl_idx].tparam_hash[i], arg_tids[i])
        i += 1
    }

    g_tok_pos = g_gen_tmpls[tmpl_idx].tok_pos
    skip_balanced_brackets() // skip `[T1, T2]`
    parse_struct_body(sid, 0)

    g_tbind_cnt = saved_tbind
    g_tok_pos = saved_pos
    return tid
}

// Instantiate generic fn `tmpl_idx` with concrete `arg_tids[0..arg_cnt]` -> func_idx
fn instantiate_gen_fn(tmpl_idx: i64, arg_tids: *i64, arg_cnt: i64) -> i64 {
    let key = gen_inst_key(tmpl_idx, arg_tids, arg_cnt)
    var i: i64 = 0
    while i < g_gen_inst_cnt {
        if g_gen_insts[i].kind == 1 && g_gen_insts[i].key_hash == key {
            return g_gen_insts[i].result_id
        }
        i += 1
    }
    if arg_cnt != g_gen_tmpls[tmpl_idx].tparam_cnt {
        tok_die("wrong number of generic type arguments for function")
    }

    funcs_ensure_cap(g_func_cnt + 1)
    gen_insts_ensure_cap(g_gen_inst_cnt + 1)
    let fi = g_func_cnt
    g_func_cnt += 1
    let gi = g_gen_inst_cnt
    g_gen_inst_cnt += 1
    g_gen_insts[gi].key_hash = key
    g_gen_insts[gi].kind = 1
    g_gen_insts[gi].result_id = fi
    g_gen_insts[gi].tmpl_idx = tmpl_idx
    g_gen_insts[gi].arg_cnt = arg_cnt
    i = 0
    while i < arg_cnt { g_gen_insts[gi].arg_tids[i] = arg_tids[i]; i += 1 }
    g_gen_insts[gi].lowered = 0

    // Parse parameter & return types under bound T -> register concrete FuncInfo
    let saved_pos = g_tok_pos
    let saved_tbind = g_tbind_cnt
    i = 0
    while i < arg_cnt {
        tbind_push(g_gen_tmpls[tmpl_idx].tparam_hash[i], arg_tids[i])
        i += 1
    }

    g_tok_pos = g_gen_tmpls[tmpl_idx].tok_pos
    let fn_name_ptr = g_toks[g_tok_pos - 1].ptr
    let fn_name_len = g_toks[g_tok_pos - 1].len
    skip_balanced_brackets() // skip `[T1, ...]`
    tok_expect(TokKind.LParen, "expected '(' in generic fn")
    let pstart = g_fn_param_cnt
    var pcnt: i64 = 0
    while tok_kind() != TokKind.RParen && tok_kind() != TokKind.Eof {
        if pcnt > 0 { tok_expect(TokKind.Comma, "expected ',' in generic fn params") }
        let pt = cur_tok()
        let ph = fnv1a(pt.ptr, pt.len)
        tok_adv()
        tok_expect(TokKind.Colon, "expected ':' after param name")
        let ptid = parse_type()
        fn_param_push(ph, ptid)
        pcnt += 1
    }
    tok_expect(TokKind.RParen, "expected ')' in generic fn")
    var rtid: i64 = TID_VOID
    if tok_kind() == TokKind.Arrow {
        tok_adv()
        rtid = parse_type()
    }

    g_funcs[fi].name_hash = key
    g_funcs[fi].mod_hash = g_gen_tmpls[tmpl_idx].mod_hash
    g_funcs[fi].name_ptr = fn_name_ptr
    g_funcs[fi].name_len = fn_name_len
    g_funcs[fi].ret_tid = rtid
    g_funcs[fi].param_start = pstart
    g_funcs[fi].param_cnt = pcnt
    g_funcs[fi].abi = g_gen_tmpls[tmpl_idx].abi
    g_funcs[fi].inline_hint = g_gen_tmpls[tmpl_idx].inline_hint
    g_funcs[fi].alloc_role = g_gen_tmpls[tmpl_idx].alloc_role
    g_funcs[fi].alloc_arg = g_gen_tmpls[tmpl_idx].alloc_arg
    g_funcs[fi].alloc_domain = g_gen_tmpls[tmpl_idx].alloc_domain
    g_funcs[fi].alloc_size_arg_p1 = g_gen_tmpls[tmpl_idx].alloc_size_arg_p1
    g_funcs[fi].alloc_flags = g_gen_tmpls[tmpl_idx].alloc_flags
    g_funcs[fi].res_kind = g_gen_tmpls[tmpl_idx].res_kind
    g_funcs[fi].res_fail = g_gen_tmpls[tmpl_idx].res_fail
    g_funcs[fi].res_arg = g_gen_tmpls[tmpl_idx].res_arg
    g_funcs[fi].contract_start = g_gen_tmpls[tmpl_idx].contract_start
    g_funcs[fi].contract_cnt = g_gen_tmpls[tmpl_idx].contract_cnt
    g_funcs[fi].no_bounds = g_gen_tmpls[tmpl_idx].no_bounds
    g_funcs[fi].mem_suppress = g_gen_tmpls[tmpl_idx].mem_suppress
    g_funcs[fi].defined = 1
    func_ht_put(key, fi)

    g_tbind_cnt = saved_tbind
    g_tok_pos = saved_pos
    return fi
}

// --- Full Type Parser (supports parenthesized types, generic instantiations `Vec[i64]` & bound `T`!) ---
fn parse_type() -> i64 {
    if tok_kind() == TokKind.LParen {
        tok_adv()
        let inner = parse_type()
        tok_expect(TokKind.RParen, "expected ')' closing parenthesized type")
        return inner
    }

    if tok_kind() == TokKind.Star {
        tok_adv()
        var flags: i64 = 0
        while true {
            if tok_kind() == TokKind.KwConst        { flags = flags | 1; tok_adv() }
            else if tok_kind() == TokKind.KwNoalias { flags = flags | 2; tok_adv() }
            else { break }
        }
        return type_make_ptr(parse_type(), flags)
    }

    if tok_kind() == TokKind.LBrack {
        tok_adv()
        if tok_kind() == TokKind.RBrack {
            tok_adv()
            return type_make_slice(parse_type())
        }
        let n = eval_const_expr()
        if n <= 0 {
            tok_die("array size must be a positive integer")
        }
        tok_expect(TokKind.RBrack, "expected ']' in array type")
        let etid = parse_type()
        ensure_type_laid_out(etid)
        return type_make_array(etid, n)
    }

    if tok_kind() == TokKind.At || tok_kind() == TokKind.KwFn {
        var eff_flags: i64 = 0
        while tok_kind() == TokKind.At {
            tok_adv()
            if tok_kind() != TokKind.Ident { tok_die("expected effect attribute before fn pointer type") }
            let et = cur_tok()
            var erole: i64 = AllocRole.None
            var earg: i64 = 0
            if str_eq_cstr(et.ptr, et.len, "alloc")        { erole = AllocRole.Alloc }
            else if str_eq_cstr(et.ptr, et.len, "free")    { erole = AllocRole.Free }
            else if str_eq_cstr(et.ptr, et.len, "consume") { erole = AllocRole.Consume }
            else if str_eq_cstr(et.ptr, et.len, "realloc") { erole = AllocRole.Realloc }
            tok_adv()
            if tok_kind() == TokKind.LParen {
                tok_adv()
                if tok_kind() != TokKind.RParen {
                    if tok_kind() == TokKind.Ident && peek_kind(1) == TokKind.Assign { tok_adv(); tok_adv() }
                    earg = eval_const_expr()
                }
                while tok_kind() != TokKind.RParen && tok_kind() != TokKind.Eof { tok_adv() }
                if tok_kind() == TokKind.RParen { tok_adv() }
            }
            if erole != AllocRole.None {
                eff_flags = (erole & 7) | ((earg & 15) << 4)
            }
        }
        tok_expect(TokKind.KwFn, "expected 'fn' after effect attribute in type")
        tok_expect(TokKind.LParen, "expected '(' in fn pointer type")
        let pstart = g_fnptr_param_cnt
        var pcnt: i64 = 0
        while tok_kind() != TokKind.RParen && tok_kind() != TokKind.Eof {
            if pcnt > 0 { tok_expect(TokKind.Comma, "expected ',' in fn pointer params") }
            fnptr_param_push(parse_type())
            pcnt += 1
        }
        tok_expect(TokKind.RParen, "expected ')' in fn pointer type")
        var ret_tid: i64 = TID_VOID
        if tok_kind() == TokKind.Arrow {
            tok_adv()
            ret_tid = parse_type()
        }
        return type_make_fnptr_eff(ret_tid, pstart, pcnt, eff_flags)
    }

    if tok_kind() != TokKind.Ident {
        tok_die("expected type name")
    }
    let t = cur_tok()
    let p = t.ptr
    let l = t.len
    tok_adv()

    if str_eq_cstr(p, l, "void")  { return TID_VOID }
    if str_eq_cstr(p, l, "bool")  { return TID_BOOL }
    if str_eq_cstr(p, l, "i8")    { return TID_I8 }
    if str_eq_cstr(p, l, "u8")    { return TID_U8 }
    if str_eq_cstr(p, l, "i16")   { return TID_I16 }
    if str_eq_cstr(p, l, "u16")   { return TID_U16 }
    if str_eq_cstr(p, l, "i32")   { return TID_I32 }
    if str_eq_cstr(p, l, "u32")   { return TID_U32 }
    if str_eq_cstr(p, l, "i64")   { return TID_I64 }
    if str_eq_cstr(p, l, "u64")   { return TID_U64 }
    if str_eq_cstr(p, l, "isize") { return TID_I64 }
    if str_eq_cstr(p, l, "usize") { return TID_U64 }
    if str_eq_cstr(p, l, "f32")   { return TID_F32 }
    if str_eq_cstr(p, l, "f64")   { return TID_F64 }
    if str_eq_cstr(p, l, "f32x4") { return TID_F32X4 }
    if str_eq_cstr(p, l, "f64x2") { return TID_F64X2 }
    if str_eq_cstr(p, l, "i32x4") { return TID_I32X4 }
    if str_eq_cstr(p, l, "u32x4") { return TID_U32X4 }
    if str_eq_cstr(p, l, "u8x16") { return TID_U8X16 }
    if str_eq_cstr(p, l, "f32x8") {
        if !target_has_vec256() {
            tok_die("256-bit SIMD type 'f32x8' requires x86-64 AVX2 (--cpu=x86-64-v3 or --cpu=native on an AVX2 host)")
        }
        return TID_F32X8
    }
    if str_eq_cstr(p, l, "i32x8") {
        if !target_has_vec256() {
            tok_die("256-bit SIMD type 'i32x8' requires x86-64 AVX2 (--cpu=x86-64-v3 or --cpu=native on an AVX2 host)")
        }
        return TID_I32X8
    }

    let h = fnv1a(p, l)
    // 1. Check active generic type-parameter binding (`T`)
    let bt = tbind_find(h)
    if bt >= 0 { return bt }

    // 1b. Qualified module type: `alias.TypeName` or `alias.Vec[T]`
    if tok_kind() == TokKind.Dot {
        let mh = mod_alias_find(h)
        if mh != 0 {
            tok_adv() // '.'
            if tok_kind() != TokKind.Ident {
                tok_die("expected type name after module prefix")
            }
            let mt = cur_tok()
            let mnh = fnv1a(mt.ptr, mt.len)
            tok_adv()
            if tok_kind() == TokKind.LBrack {
                let gti = gen_tmpl_find_mod(0, mh, mnh)
                if gti >= 0 {
                    tok_adv() // '['
                    var atids: [4]i64
                    var acnt: i64 = 0
                    while tok_kind() != TokKind.RBrack && tok_kind() != TokKind.Eof {
                        if acnt > 0 { tok_expect(TokKind.Comma, "expected ',' in generic type args") }
                        atids[acnt] = parse_type()
                        acnt += 1
                    }
                    tok_expect(TokKind.RBrack, "expected ']' closing generic type args")
                    return instantiate_gen_struct(gti, &atids[0], acnt)
                }
            }
            let sid_m = struct_find_mod(mh, mnh)
            if sid_m >= 0 { return g_structs[sid_m].type_id }
            let aid_m = alias_find_mod(mh, mnh)
            if aid_m >= 0 { return aid_m }
            if enum_type_exists_mod(mh, mnh) { return TID_I64 }
            tok_die("unknown type in imported module")
        }
    }

    let cmh = cur_mod_hash()
    // 2. Check generic struct instantiation `Vec[i64]`
    if tok_kind() == TokKind.LBrack {
        let gti = gen_tmpl_find_cur(0, cmh, h)
        if gti >= 0 {
            tok_adv() // '['
            var atids: [4]i64
            var acnt: i64 = 0
            while tok_kind() != TokKind.RBrack && tok_kind() != TokKind.Eof {
                if acnt > 0 { tok_expect(TokKind.Comma, "expected ',' in generic type args") }
                atids[acnt] = parse_type()
                acnt += 1
            }
            tok_expect(TokKind.RBrack, "expected ']' closing generic type args")
            return instantiate_gen_struct(gti, &atids[0], acnt)
        }
    }

    // 3. Check concrete struct / union / alias / enum (current module first, then global)
    let sid = struct_find_cur(cmh, h)
    if sid >= 0 { return g_structs[sid].type_id }
    let aid = alias_find_cur(cmh, h)
    if aid >= 0 { return aid }
    if enum_type_exists_cur(cmh, h) { return TID_I64 }

    tok_die("unknown type name")
    return TID_I64
}

// --- Compile-Time Constant Expression Evaluator (Integer + IEEE-754 f64 + `as` Cast Folding) ---
var g_const_is_float: i64 = 0
var g_const_expr_tid: i64 = -1

fn eval_const_expr() -> i64 {
    g_const_is_float = 0
    g_const_expr_tid = -1
    return eval_const_bitor()
}

fn eval_const_bitor() -> i64 {
    var v = eval_const_bitxor()
    let ltid = g_const_expr_tid
    while tok_kind() == TokKind.Pipe {
        tok_adv()
        g_const_expr_tid = -1
        v = v | eval_const_bitxor()
    }
    g_const_expr_tid = ltid
    return v
}

fn eval_const_bitxor() -> i64 {
    var v = eval_const_bitand()
    let ltid = g_const_expr_tid
    while tok_kind() == TokKind.Caret {
        tok_adv()
        g_const_expr_tid = -1
        v = v ^ eval_const_bitand()
    }
    g_const_expr_tid = ltid
    return v
}

fn eval_const_bitand() -> i64 {
    var v = eval_const_shift()
    let ltid = g_const_expr_tid
    while tok_kind() == TokKind.Amp {
        tok_adv()
        g_const_expr_tid = -1
        v = v & eval_const_shift()
    }
    g_const_expr_tid = ltid
    return v
}

fn eval_const_shift() -> i64 {
    var v = eval_const_add()
    let ltid = g_const_expr_tid
    while tok_kind() == TokKind.Shl || tok_kind() == TokKind.Shr {
        let k = tok_kind(); tok_adv()
        g_const_expr_tid = -1
        let r = eval_const_add()
        if k == TokKind.Shl { v = v << r } else { v = v >> r }
    }
    g_const_expr_tid = ltid
    return v
}

fn eval_const_add() -> i64 {
    var v = eval_const_mul()
    var lf = g_const_is_float
    var ltid = g_const_expr_tid
    while tok_kind() == TokKind.Plus || tok_kind() == TokKind.Minus {
        let k = tok_kind(); tok_adv()
        g_const_is_float = 0
        g_const_expr_tid = -1
        let r = eval_const_mul()
        let rf = g_const_is_float
        if lf != 0 || rf != 0 {
            var fa: u64 = v as u64
            var fb: u64 = r as u64
            if lf == 0 { fa = f64_bits_from_i64(v); ltid = -1 }
            if rf == 0 { fb = f64_bits_from_i64(r) }
            if k == TokKind.Plus { v = f64_bits_add(fa, fb) as i64 }
            else                 { v = f64_bits_sub(fa, fb) as i64 }
            lf = 1
        } else {
            if k == TokKind.Plus { v = v + r } else { v = v - r }
        }
    }
    g_const_is_float = lf
    g_const_expr_tid = ltid
    return v
}

fn eval_const_mul() -> i64 {
    var v = eval_const_cast()
    var lf = g_const_is_float
    var ltid = g_const_expr_tid
    while tok_kind() == TokKind.Star || tok_kind() == TokKind.Slash || tok_kind() == TokKind.Percent {
        let k = tok_kind(); tok_adv()
        g_const_is_float = 0
        g_const_expr_tid = -1
        let r = eval_const_cast()
        let rf = g_const_is_float
        if lf != 0 || rf != 0 {
            var fa: u64 = v as u64
            var fb: u64 = r as u64
            if lf == 0 { fa = f64_bits_from_i64(v); ltid = -1 }
            if rf == 0 { fb = f64_bits_from_i64(r) }
            if k == TokKind.Star       { v = f64_bits_mul(fa, fb) as i64 }
            else if k == TokKind.Slash { v = f64_bits_div(fa, fb) as i64 }
            else                       { tok_die("modulo '%' is invalid on float constants") }
            lf = 1
        } else {
            if k == TokKind.Star       { v = v * r }
            else if k == TokKind.Slash { v = v / r }
            else                       { v = v % r }
        }
    }
    g_const_is_float = lf
    g_const_expr_tid = ltid
    return v
}

fn eval_const_cast() -> i64 {
    var v = eval_const_unary()
    while tok_kind() == TokKind.KwAs {
        tok_adv()
        let saved_cf = g_const_is_float
        let dst_tid = parse_type()
        g_const_is_float = saved_cf
        let dk = g_types[dst_tid].kind
        if dk == TypeKind.F32 || dk == TypeKind.F64 {
            if g_const_is_float == 0 {
                v = f64_bits_from_i64(v) as i64
            }
            g_const_is_float = 1
            g_const_expr_tid = dst_tid
        } else {
            if g_const_is_float != 0 {
                v = f64_bits_to_i64(v as u64)
                g_const_is_float = 0
            }
            if dk == TypeKind.Bool {
                if v != 0 { v = 1 } else { v = 0 }
            } else if dk == TypeKind.I8 {
                v = ((v & 0xFF) << 56) >> 56
            } else if dk == TypeKind.U8 {
                v = v & 0xFF
            } else if dk == TypeKind.I16 {
                v = ((v & 0xFFFF) << 48) >> 48
            } else if dk == TypeKind.U16 {
                v = v & 0xFFFF
            } else if dk == TypeKind.I32 {
                v = ((v & 0xFFFFFFFF) << 32) >> 32
            } else if dk == TypeKind.U32 {
                v = v & 0xFFFFFFFF
            }
            g_const_expr_tid = dst_tid
        }
    }
    return v
}

fn eval_const_unary() -> i64 {
    if tok_kind() == TokKind.Minus {
        tok_adv()
        g_const_is_float = 0
        g_const_expr_tid = -1
        let v = eval_const_unary()
        if g_const_is_float != 0 {
            return (v as u64 ^ ((1 as u64) << 63)) as i64
        }
        return -v
    }
    if tok_kind() == TokKind.Tilde { tok_adv(); return ~eval_const_unary() }
    if tok_kind() == TokKind.Bang {
        tok_adv()
        if eval_const_unary() == 0 { return 1 }
        return 0
    }
    return eval_const_prim()
}

fn eval_const_prim() -> i64 {
    let k = tok_kind()
    if k == TokKind.Int   { let v = cur_tok().val; tok_adv(); return v }
    if k == TokKind.Float { let v = cur_tok().val; tok_adv(); g_const_is_float = 1; return v }
    if k == TokKind.KwTrue  { tok_adv(); return 1 }
    if k == TokKind.KwFalse { tok_adv(); return 0 }
    if k == TokKind.KwNull  { tok_adv(); return 0 }
    if k == TokKind.LParen {
        tok_adv()
        let v = eval_const_bitor()
        tok_expect(TokKind.RParen, "expected ')' in const expr")
        return v
    }
    if k == TokKind.KwSizeof {
        tok_adv()
        tok_expect(TokKind.LParen, "expected '(' after sizeof")
        let saved_cf = g_const_is_float
        let saved_ct = g_const_expr_tid
        let tid = parse_type()
        tok_expect(TokKind.RParen, "expected ')' after sizeof(T)")
        ensure_type_laid_out(tid)
        g_const_is_float = saved_cf
        g_const_expr_tid = saved_ct
        return type_sizeof(tid)
    }
    if k == TokKind.KwAlignof {
        tok_adv()
        tok_expect(TokKind.LParen, "expected '(' after alignof")
        let saved_cf = g_const_is_float
        let saved_ct = g_const_expr_tid
        let tid = parse_type()
        tok_expect(TokKind.RParen, "expected ')' after alignof(T)")
        ensure_type_laid_out(tid)
        g_const_is_float = saved_cf
        g_const_expr_tid = saved_ct
        return type_alignof(tid)
    }
    if k == TokKind.KwOffsetof {
        tok_adv()
        tok_expect(TokKind.LParen, "expected '(' after offsetof")
        let saved_cf = g_const_is_float
        let saved_ct = g_const_expr_tid
        let stid = parse_type()
        ensure_type_laid_out(stid)
        tok_expect(TokKind.Comma, "expected ',' in offsetof(Struct, field)")
        let ft = cur_tok()
        let fhash = fnv1a(ft.ptr, ft.len)
        tok_adv()
        tok_expect(TokKind.RParen, "expected ')' after offsetof")
        let sid = g_types[stid].count
        let fi = field_find(sid, fhash)
        if fi < 0 { tok_die("unknown field in offsetof") }
        g_const_is_float = saved_cf
        g_const_expr_tid = saved_ct
        return g_fields[fi].offset
    }
    if k == TokKind.Ident {
        let t = cur_tok()
        let h = fnv1a(t.ptr, t.len)
        let cmh = cur_mod_hash()
        tok_adv()
        if tok_kind() == TokKind.Dot {
            tok_adv()
            let vt = cur_tok()
            let vh = fnv1a(vt.ptr, vt.len)
            tok_adv()
            var ev: i64 = 0
            if enum_var_find_cur(cmh, h, vh, &ev) { return ev }
            let mh = mod_alias_find(h)
            if mh != 0 {
                if tok_kind() == TokKind.Dot && enum_type_exists_mod(mh, vh) {
                    tok_adv()
                    let ev_t = cur_tok()
                    let ev_h = fnv1a(ev_t.ptr, ev_t.len)
                    tok_adv()
                    if enum_var_find_mod(mh, vh, ev_h, &ev) { return ev }
                    tok_die("unknown enum variant in imported module")
                }
                let ci2 = const_find_mod(mh, vh)
                if ci2 >= 0 {
                    ensure_const_resolved(ci2)
                    if g_consts[ci2].is_float != 0 { g_const_is_float = 1 }
                    return g_consts[ci2].val
                }
            }
            tok_die("unknown enum variant or module const in const expr")
        }
        let ci = const_find_cur(cmh, h)
        if ci >= 0 {
            ensure_const_resolved(ci)
            if g_consts[ci].is_float != 0 { g_const_is_float = 1 }
            return g_consts[ci].val
        }
        tok_die("unknown constant identifier")
    }
    tok_die("expected constant expression")
    return 0
}

// Emit a compile-time constant scalar/array/struct initializer into `dst_buf`
fn emit_const_init_into(dst: *Buf, tid: i64) {
    let k = g_types[tid].kind
    if k == TypeKind.Array && tok_kind() == TokKind.LBrack {
        let etid = g_types[tid].inner
        let count = g_types[tid].count
        tok_adv() // '['
        var n: i64 = 0
        while tok_kind() != TokKind.RBrack && tok_kind() != TokKind.Eof {
            if n > 0 { tok_expect(TokKind.Comma, "expected ',' in array initializer") }
            if tok_kind() == TokKind.RBrack { break }
            emit_const_init_into(dst, etid)
            n += 1
        }
        tok_expect(TokKind.RBrack, "expected ']' closing array initializer")
        if n < count {
            buf_zeros(dst, (count - n) * type_sizeof(etid))
        }
        return
    }
    if k == TypeKind.Struct && tok_kind() == TokKind.Ident && peek_kind(1) == TokKind.LBrace {
        let sid = g_types[tid].count
        let sz = g_structs[sid].size
        let base_off = dst.len
        buf_zeros(dst, sz)
        tok_adv() // StructName
        tok_adv() // '{'
        while tok_kind() != TokKind.RBrace && tok_kind() != TokKind.Eof {
            if tok_kind() == TokKind.Comma { tok_adv(); continue }
            let ft = cur_tok()
            let fh = fnv1a(ft.ptr, ft.len)
            tok_adv()
            tok_expect(TokKind.Colon, "expected ':' in const struct initializer")
            let fi = field_find(sid, fh)
            if fi < 0 { tok_die("unknown field in global struct initializer") }
            let foff = g_fields[fi].offset
            let ftid = g_fields[fi].type_id
            let fsz = type_sizeof(ftid)
            var v = eval_const_expr()
            if ftid == TID_F32 { v = f64_bits_to_f32_bits(v as u64) as i64 }
            if fsz == 1      { dst.data[base_off + foff] = (v & 0xFF) as u8 }
            else if fsz == 2 { buf_patch16(dst, base_off + foff, v) }
            else if fsz == 4 { buf_patch32(dst, base_off + foff, v) }
            else             { buf_patch64(dst, base_off + foff, v) }
        }
        tok_expect(TokKind.RBrace, "expected '}' closing global struct initializer")
        return
    }
    // Scalar element
    let sz = type_sizeof(tid)
    var v = eval_const_expr()
    if tid == TID_F32 { v = f64_bits_to_f32_bits(v as u64) as i64 }
    if sz == 1      { buf_u8(dst, v) }
    else if sz == 2 { buf_u16(dst, v) }
    else if sz == 4 { buf_u32(dst, v) }
    else            { buf_u64(dst, v) }
}

// --- On-Demand Order-Independent Resolvers for Consts, Enums, and Type Aliases ---
fn ensure_alias_resolved(ai: i64) {
    if ai < 0 || ai >= g_alias_cnt { return }
    if g_aliases[ai].state == 1 { return }
    if g_aliases[ai].state == 2 {
        tok_die("cyclic type alias definition")
    }
    g_aliases[ai].state = 2
    let saved_pos = g_tok_pos
    let saved_cf  = g_const_is_float
    let saved_ct  = g_const_expr_tid

    g_tok_pos = g_aliases[ai].rhs_tok_pos
    g_aliases[ai].type_id = parse_type()
    g_aliases[ai].end_tok_pos = g_tok_pos
    g_aliases[ai].state = 1

    g_tok_pos = saved_pos
    g_const_is_float = saved_cf
    g_const_expr_tid = saved_ct
}

fn ensure_enum_resolved(ei: i64) {
    if ei < 0 || ei >= g_enum_cnt { return }
    if g_enums[ei].state == 1 { return }
    if g_enums[ei].state == 2 {
        tok_die("cyclic enum definition")
    }
    g_enums[ei].state = 2
    let saved_pos = g_tok_pos
    let saved_cf  = g_const_is_float
    let saved_ct  = g_const_expr_tid

    let mh = g_enums[ei].mod_hash
    let eh = g_enums[ei].name_hash
    g_tok_pos = g_enums[ei].body_tok_pos
    tok_expect(TokKind.LBrace, "expected '{' in enum")
    var next_val: i64 = 0
    while tok_kind() != TokKind.RBrace && tok_kind() != TokKind.Eof {
        if tok_kind() == TokKind.Comma { tok_adv(); continue }
        let vt = cur_tok()
        let vh = fnv1a(vt.ptr, vt.len)
        tok_adv()
        if tok_kind() == TokKind.Assign {
            tok_adv()
            next_val = eval_const_expr()
        }
        enum_var_add_mod(mh, eh, vh, next_val)
        next_val += 1
    }
    tok_expect(TokKind.RBrace, "expected '}' closing enum")
    g_enums[ei].end_tok_pos = g_tok_pos
    g_enums[ei].state = 1

    g_tok_pos = saved_pos
    g_const_is_float = saved_cf
    g_const_expr_tid = saved_ct
}

fn ensure_const_resolved(ci: i64) {
    if ci < 0 || ci >= g_const_cnt { return }
    if g_consts[ci].state == 1 { return }
    if g_consts[ci].state == 2 {
        tok_die("cyclic constant definition")
    }
    g_consts[ci].state = 2
    let saved_pos = g_tok_pos
    let saved_cf  = g_const_is_float
    let saved_ct  = g_const_expr_tid

    var ctid: i64 = -1
    if g_consts[ci].type_tok_pos >= 0 {
        g_tok_pos = g_consts[ci].type_tok_pos
        ctid = parse_type()
    }
    g_tok_pos = g_consts[ci].expr_tok_pos
    if ctid >= 0 && type_is_aggregate(ctid) {
        ensure_type_laid_out(ctid)
        g_consts[ci].type_id = ctid
        buf_align(&g_rodata, type_alignof(ctid))
        let ro_off = g_rodata.len
        emit_const_init_into(&g_rodata, ctid)
        g_consts[ci].val = ro_off
        g_consts[ci].is_float = 0
        g_consts[ci].is_rodata = 1
    } else {
        var val = eval_const_expr()
        var is_f = g_const_is_float
        let expr_tid = g_const_expr_tid
        if ctid < 0 {
            if expr_tid >= 0 {
                ctid = expr_tid
            } else if is_f != 0 {
                ctid = TID_F64
            } else {
                ctid = TID_I64
            }
        } else if type_is_float(ctid) {
            if is_f == 0 { val = f64_bits_from_i64(val) as i64 }
            is_f = 1
        }
        g_consts[ci].type_id = ctid
        g_consts[ci].val = val
        g_consts[ci].is_float = is_f
        g_consts[ci].is_rodata = 0
    }
    g_consts[ci].end_tok_pos = g_tok_pos
    g_consts[ci].state = 1

    g_tok_pos = saved_pos
    g_const_is_float = saved_cf
    g_const_expr_tid = saved_ct
}

// --- Top-Level Pre-Scanner (Pass 2a: decl shells & templates, Pass 2b: full resolution) ---
// --- Duplicate top-level declaration detection ---
// Pass 2a records every cfg-enabled top-level declaration by module, namespace and name, and rejects a
// second one. Without this, a repeated const/enum/type alias sent Pass 2b into an endless loop (it jumps
// back to the first declaration's end), and a repeated fn/struct/var was accepted with one copy silently
// shadowing the other.
const DECL_NS_TYPE: i64 = 1    // struct, union, enum, type alias, generic struct
const DECL_NS_VALUE: i64 = 2   // const, global var, fn, extern fn, generic fn

const DECL_KIND_CONST: i64 = 1
const DECL_KIND_VAR: i64 = 2
const DECL_KIND_FN: i64 = 3
const DECL_KIND_EXTERN_FN: i64 = 4
const DECL_KIND_GENERIC_FN: i64 = 5
const DECL_KIND_STRUCT: i64 = 6
const DECL_KIND_UNION: i64 = 7
const DECL_KIND_GENERIC_STRUCT: i64 = 8
const DECL_KIND_ENUM: i64 = 9
const DECL_KIND_TYPE_ALIAS: i64 = 10

struct DeclSeen {
    mod_hash: u64,
    name_hash: u64,
    ns: i64,        // 0 = empty slot
    kind: i64,
    tok_pos: i64,   // token index of the declared name
}

var g_decl_seen: *DeclSeen = 0
var g_decl_seen_mask: i64 = 0
var g_decl_seen_cnt: i64 = 0

fn decl_kind_name(kind: i64) -> *u8 {
    if kind == DECL_KIND_CONST { return "const" }
    if kind == DECL_KIND_VAR { return "global var" }
    if kind == DECL_KIND_FN { return "fn" }
    if kind == DECL_KIND_EXTERN_FN { return "extern fn" }
    if kind == DECL_KIND_GENERIC_FN { return "generic fn" }
    if kind == DECL_KIND_STRUCT { return "struct" }
    if kind == DECL_KIND_UNION { return "union" }
    if kind == DECL_KIND_GENERIC_STRUCT { return "generic struct" }
    if kind == DECL_KIND_ENUM { return "enum" }
    if kind == DECL_KIND_TYPE_ALIAS { return "type alias" }
    return "declaration"
}

// Slot holding (mh, nh, ns), or the empty slot where it belongs.
fn decl_seen_slot(mh: u64, nh: u64, ns: i64) -> i64 {
    let h = nh ^ (mh * (0x9E3779B97F4A7C15 as u64)) ^ (ns as u64)
    var slot = (h as i64) & g_decl_seen_mask
    while g_decl_seen[slot].ns != 0 {
        let e = &g_decl_seen[slot]
        if e.ns == ns && e.name_hash == nh && e.mod_hash == mh { return slot }
        slot = (slot + 1) & g_decl_seen_mask
    }
    return slot
}

fn decl_seen_grow() {
    let old = g_decl_seen
    let old_len = g_decl_seen_mask + 1
    var new_len: i64 = 1024
    if old != null { new_len = old_len * 2 }
    g_decl_seen = mmap_alloc_buf(new_len, sizeof(DeclSeen)) as *DeclSeen
    g_decl_seen_mask = new_len - 1
    if old == null { return }
    var i: i64 = 0
    while i < old_len {
        if old[i].ns != 0 {
            let s = decl_seen_slot(old[i].mod_hash, old[i].name_hash, old[i].ns)
            g_decl_seen[s].mod_hash = old[i].mod_hash
            g_decl_seen[s].name_hash = old[i].name_hash
            g_decl_seen[s].ns = old[i].ns
            g_decl_seen[s].kind = old[i].kind
            g_decl_seen[s].tok_pos = old[i].tok_pos
        }
        i += 1
    }
    sys_munmap(old as *u8, align_up(old_len * sizeof(DeclSeen), 4096))
}

fn decl_die_duplicate(kind: i64, pos: i64, prev_kind: i64, prev_pos: i64) {
    let t = &g_toks[pos]
    let p = &g_toks[prev_pos]
    eprint_cstr("ficshc error [")
    if t.file != null { eprint_cstr(t.file) } else { eprint_cstr("<input>") }
    eprint_cstr(":")
    eprint_i64(t.line)
    eprint_cstr("]: duplicate declaration of ")
    eprint_cstr(decl_kind_name(kind))
    eprint_cstr(" '")
    eprint_str(t.ptr, t.len)
    eprint_cstr("' (previous ")
    eprint_cstr(decl_kind_name(prev_kind))
    eprint_cstr(" declaration at ")
    if p.file != null { eprint_cstr(p.file) } else { eprint_cstr("<input>") }
    eprint_cstr(":")
    eprint_i64(p.line)
    eprint_cstr(")\n")
    sys_exit(1)
}

// Record the top-level declaration whose name token is at name_pos; die if its module already declares
// that name in the same namespace.
fn decl_note(mh: u64, ns: i64, kind: i64, name_pos: i64) {
    if name_pos < 0 || name_pos >= g_tok_cnt { return }
    let nt = &g_toks[name_pos]
    if nt.kind != TokKind.Ident { return }
    let nh = fnv1a(nt.ptr, nt.len)
    if g_decl_seen == null || (g_decl_seen_cnt + 1) * 2 > g_decl_seen_mask + 1 { decl_seen_grow() }
    let slot = decl_seen_slot(mh, nh, ns)
    if g_decl_seen[slot].ns != 0 {
        decl_die_duplicate(kind, name_pos, g_decl_seen[slot].kind, g_decl_seen[slot].tok_pos)
    }
    g_decl_seen[slot].mod_hash = mh
    g_decl_seen[slot].name_hash = nh
    g_decl_seen[slot].ns = ns
    g_decl_seen[slot].kind = kind
    g_decl_seen[slot].tok_pos = name_pos
    g_decl_seen_cnt += 1
}

fn prescan_program() {
    // Pass 2a: Pre-register all structs/unions, generic templates, enums, type aliases, and const shells
    // so cross-file and forward references resolve cleanly regardless of import order.
    g_tok_pos = 0
    while tok_kind() != TokKind.Eof {
        parse_attrs_mode(true)
        let k = tok_kind()
        if k == TokKind.Eof { break }
        if g_attr.cfg_ok == 0 {
            skip_top_decl()
            continue
        }
        let mh = cur_mod_hash()

        if k == TokKind.KwImport {
            tok_adv()
            if tok_kind() == TokKind.Ident { tok_adv() }
            while tok_kind() == TokKind.Dot { tok_adv(); if tok_kind() == TokKind.Ident { tok_adv() } }
            if tok_kind() == TokKind.KwAs { tok_adv(); if tok_kind() == TokKind.Ident { tok_adv() } }
            continue
        }

        if k == TokKind.KwType {
            tok_adv()
            if tok_kind() == TokKind.Ident {
                let nt = cur_tok()
                let nh = fnv1a(nt.ptr, nt.len)
                let name_pos = g_tok_pos
                tok_adv()
                if tok_kind() == TokKind.Assign {
                    decl_note(mh, DECL_NS_TYPE, DECL_KIND_TYPE_ALIAS, name_pos)
                    tok_adv()
                    let rhs_pos = g_tok_pos
                    if alias_find_idx_mod(mh, nh) < 0 {
                        alias_register_mod(mh, nh, rhs_pos)
                    }
                    skip_type_syntax()
                }
            }
            continue
        }

        if k == TokKind.KwConst {
            tok_adv()
            if tok_kind() == TokKind.Ident {
                let nt = cur_tok()
                let nh = fnv1a(nt.ptr, nt.len)
                let name_pos = g_tok_pos
                tok_adv()
                var type_pos: i64 = -1
                if tok_kind() == TokKind.Colon {
                    tok_adv()
                    type_pos = g_tok_pos
                    skip_type_syntax()
                }
                if tok_kind() == TokKind.Assign {
                    decl_note(mh, DECL_NS_VALUE, DECL_KIND_CONST, name_pos)
                    tok_adv()
                    let expr_pos = g_tok_pos
                    if const_find_mod(mh, nh) < 0 {
                        consts_ensure_cap(g_const_cnt + 1)
                        let ci = g_const_cnt
                        g_const_cnt += 1
                        g_consts[ci].name_hash = nh
                        g_consts[ci].mod_hash = mh
                        g_consts[ci].val = 0
                        g_consts[ci].type_id = TID_I64
                        g_consts[ci].is_float = 0
                        g_consts[ci].is_rodata = 0
                        g_consts[ci].type_tok_pos = type_pos
                        g_consts[ci].expr_tok_pos = expr_pos
                        g_consts[ci].end_tok_pos = -1
                        g_consts[ci].state = 0
                        const_ht_put(nh, ci)
                    }
                    skip_top_init_expr()
                }
            }
            continue
        }

        if k == TokKind.KwEnum {
            tok_adv()
            if tok_kind() == TokKind.Ident {
                let nt = cur_tok()
                let eh = fnv1a(nt.ptr, nt.len)
                let name_pos = g_tok_pos
                tok_adv()
                if tok_kind() == TokKind.LBrace {
                    decl_note(mh, DECL_NS_TYPE, DECL_KIND_ENUM, name_pos)
                    let body_pos = g_tok_pos
                    skip_balanced_braces()
                    if enum_find_info_mod(mh, eh) < 0 {
                        enum_register_mod(mh, eh, body_pos, g_tok_pos)
                    }
                }
            }
            continue
        }

        if k == TokKind.KwStruct || k == TokKind.KwUnion {
            let is_u: i64 = (k == TokKind.KwUnion) as i64
            tok_adv()
            if tok_kind() != TokKind.Ident { continue }
            let nt = cur_tok()
            let nh = fnv1a(nt.ptr, nt.len)
            let name_pos = g_tok_pos
            tok_adv()
            if tok_kind() == TokKind.LBrack {
                // Generic struct template: struct Vec[T] { ... }
                decl_note(mh, DECL_NS_TYPE, DECL_KIND_GENERIC_STRUCT, name_pos)
                gen_tmpls_ensure_cap(g_gen_tmpl_cnt + 1)
                let ti = g_gen_tmpl_cnt
                g_gen_tmpl_cnt += 1
                g_gen_tmpls[ti].kind = 0
                g_gen_tmpls[ti].name_hash = nh
                g_gen_tmpls[ti].mod_hash = mh
                g_gen_tmpls[ti].tok_pos = g_tok_pos
                g_gen_tmpls[ti].is_packed = g_attr.is_packed
                g_gen_tmpls[ti].align_val = g_attr.align_val
                tok_adv() // '['
                var tp: i64 = 0
                while tok_kind() != TokKind.RBrack && tok_kind() != TokKind.Eof {
                    if tp > 0 { tok_expect(TokKind.Comma, "expected ',' in generic params") }
                    g_gen_tmpls[ti].tparam_hash[tp] = fnv1a(cur_tok().ptr, cur_tok().len)
                    tp += 1
                    tok_adv()
                }
                g_gen_tmpls[ti].tparam_cnt = tp
                tok_expect(TokKind.RBrack, "expected ']'")
                skip_balanced_braces()
                continue
            }
            if tok_kind() == TokKind.LBrace {
                // Only bodies conflict; a bodiless forward declaration may precede its definition.
                var skind = DECL_KIND_STRUCT
                if is_u != 0 { skind = DECL_KIND_UNION }
                decl_note(mh, DECL_NS_TYPE, skind, name_pos)
            }
            let rsid = struct_register_mod(mh, nt.ptr, nt.len, is_u, g_attr.is_packed, g_attr.align_val)
            g_structs[rsid].body_tok_pos = g_tok_pos
            if tok_kind() == TokKind.LBrace { skip_balanced_braces() }
            continue
        }

        if k == TokKind.KwStatic || k == TokKind.KwVar {
            if k == TokKind.KwStatic { tok_adv() }
            if tok_kind() == TokKind.KwVar { tok_adv() }
            if tok_kind() == TokKind.Ident {
                decl_note(mh, DECL_NS_VALUE, DECL_KIND_VAR, g_tok_pos)
                tok_adv()
            }
            if tok_kind() == TokKind.Colon { tok_adv(); skip_type_syntax() }
            if tok_kind() == TokKind.Assign { tok_adv(); skip_top_init_expr() }
            continue
        }

        if k == TokKind.KwExtern {
            tok_adv()
            if tok_kind() == TokKind.Str { tok_adv() }
            if tok_kind() == TokKind.KwFn { tok_adv() }
            if tok_kind() == TokKind.Ident {
                decl_note(mh, DECL_NS_VALUE, DECL_KIND_EXTERN_FN, g_tok_pos)
                tok_adv()
            }
            if tok_kind() == TokKind.LParen { skip_balanced_parens() }
            if tok_kind() == TokKind.Arrow { tok_adv(); skip_type_syntax() }
            continue
        }

        if k == TokKind.KwFn {
            if peek_kind(2) == TokKind.LBrack {
                // Generic function template: fn swap[T](...) { ... }
                tok_adv() // 'fn'
                decl_note(mh, DECL_NS_VALUE, DECL_KIND_GENERIC_FN, g_tok_pos)
                let nt = cur_tok()
                let nh = fnv1a(nt.ptr, nt.len)
                tok_adv() // name
                gen_tmpls_ensure_cap(g_gen_tmpl_cnt + 1)
                let ti = g_gen_tmpl_cnt
                g_gen_tmpl_cnt += 1
                g_gen_tmpls[ti].kind = 1
                g_gen_tmpls[ti].name_hash = nh
                g_gen_tmpls[ti].mod_hash = mh
                g_gen_tmpls[ti].tok_pos = g_tok_pos
                g_gen_tmpls[ti].inline_hint = g_attr.inline_hint
                g_gen_tmpls[ti].abi = g_attr.abi
                g_gen_tmpls[ti].alloc_role = g_attr.alloc_role
                g_gen_tmpls[ti].alloc_arg = g_attr.alloc_arg
                g_gen_tmpls[ti].alloc_domain = g_attr.alloc_domain
                g_gen_tmpls[ti].alloc_size_arg_p1 = g_attr.alloc_size_arg_p1
                g_gen_tmpls[ti].alloc_flags = g_attr.alloc_flags
                g_gen_tmpls[ti].res_kind = g_attr.res_kind
                g_gen_tmpls[ti].res_fail = g_attr.res_fail
                g_gen_tmpls[ti].res_arg = g_attr.res_arg
                g_gen_tmpls[ti].contract_start = g_attr.contract_start
                g_gen_tmpls[ti].contract_cnt = g_attr.contract_cnt
                g_gen_tmpls[ti].no_bounds = g_attr.no_bounds
                g_gen_tmpls[ti].mem_suppress = g_attr.mem_suppress
                tok_adv() // '['
                var tp: i64 = 0
                while tok_kind() != TokKind.RBrack && tok_kind() != TokKind.Eof {
                    if tp > 0 { tok_expect(TokKind.Comma, "expected ',' in generic fn params") }
                    g_gen_tmpls[ti].tparam_hash[tp] = fnv1a(cur_tok().ptr, cur_tok().len)
                    tp += 1
                    tok_adv()
                }
                g_gen_tmpls[ti].tparam_cnt = tp
                tok_expect(TokKind.RBrack, "expected ']'")
                skip_balanced_parens()
                if tok_kind() == TokKind.Arrow {
                    tok_adv()
                    while tok_kind() != TokKind.LBrace && tok_kind() != TokKind.Eof { tok_adv() }
                }
                skip_balanced_braces()
                continue
            }
            tok_adv() // 'fn'
            if tok_kind() == TokKind.Ident {
                decl_note(mh, DECL_NS_VALUE, DECL_KIND_FN, g_tok_pos)
                tok_adv()
            }
            if tok_kind() == TokKind.LParen { skip_balanced_parens() }
            if tok_kind() == TokKind.Arrow { tok_adv(); skip_type_syntax() }
            if tok_kind() == TokKind.LBrace { skip_balanced_braces() }
            continue
        }

        if k == TokKind.LBrace {
            skip_balanced_braces()
            continue
        }
        tok_adv()
    }

    // Pass 2b: Resolve consts, enums, type aliases, struct layouts, globals, externs, fns
    g_tok_pos = 0
    while tok_kind() != TokKind.Eof {
        parse_attrs()
        let k = tok_kind()
        if k == TokKind.Eof { break }
        if g_attr.cfg_ok == 0 {
            skip_top_decl()
            continue
        }
        let mh = cur_mod_hash()

        if k == TokKind.KwImport {
            tok_adv()
            tok_adv()
            while tok_kind() == TokKind.Dot { tok_adv(); tok_adv() }
            if tok_kind() == TokKind.KwAs { tok_adv(); tok_adv() }
            continue
        }

        if k == TokKind.KwType {
            tok_adv()
            let nt = cur_tok()
            let nh = fnv1a(nt.ptr, nt.len)
            tok_adv()
            tok_expect(TokKind.Assign, "expected '=' in type alias")
            let ai = alias_find_idx_mod(mh, nh)
            if ai >= 0 {
                ensure_alias_resolved(ai)
                g_tok_pos = g_aliases[ai].end_tok_pos
            } else {
                alias_add_mod(mh, nh, parse_type())
            }
            continue
        }

        if k == TokKind.KwConst {
            tok_adv()
            let nt = cur_tok()
            let nh = fnv1a(nt.ptr, nt.len)
            tok_adv()
            var ctid: i64 = -1
            if tok_kind() == TokKind.Colon {
                tok_adv()
                ctid = parse_type()
            }
            tok_expect(TokKind.Assign, "expected '=' in const declaration")
            let ci = const_find_mod(mh, nh)
            if ci >= 0 {
                ensure_const_resolved(ci)
                g_tok_pos = g_consts[ci].end_tok_pos
            } else {
                consts_ensure_cap(g_const_cnt + 1)
                let nci = g_const_cnt
                g_const_cnt += 1
                g_consts[nci].name_hash = nh
                g_consts[nci].mod_hash = mh
                g_consts[nci].type_tok_pos = -1
                g_consts[nci].expr_tok_pos = g_tok_pos
                g_consts[nci].state = 0
                const_ht_put(nh, nci)
                if ctid >= 0 && type_is_aggregate(ctid) {
                    ensure_type_laid_out(ctid)
                    g_consts[nci].type_id = ctid
                    buf_align(&g_rodata, type_alignof(ctid))
                    let ro_off = g_rodata.len
                    emit_const_init_into(&g_rodata, ctid)
                    g_consts[nci].val = ro_off
                    g_consts[nci].is_float = 0
                    g_consts[nci].is_rodata = 1
                } else {
                    var val = eval_const_expr()
                    var is_f = g_const_is_float
                    let expr_tid = g_const_expr_tid
                    if ctid < 0 {
                        if expr_tid >= 0 { ctid = expr_tid }
                        else if is_f != 0 { ctid = TID_F64 }
                        else { ctid = TID_I64 }
                    } else if type_is_float(ctid) {
                        if is_f == 0 { val = f64_bits_from_i64(val) as i64 }
                        is_f = 1
                    }
                    g_consts[nci].type_id = ctid
                    g_consts[nci].val = val
                    g_consts[nci].is_float = is_f
                    g_consts[nci].is_rodata = 0
                }
                g_consts[nci].end_tok_pos = g_tok_pos
                g_consts[nci].state = 1
            }
            continue
        }

        if k == TokKind.KwEnum {
            tok_adv()
            let nt = cur_tok()
            let eh = fnv1a(nt.ptr, nt.len)
            tok_adv()
            let ei = enum_find_info_mod(mh, eh)
            if ei >= 0 {
                ensure_enum_resolved(ei)
                g_tok_pos = g_enums[ei].end_tok_pos
            } else {
                tok_expect(TokKind.LBrace, "expected '{' in enum")
                var next_val: i64 = 0
                while tok_kind() != TokKind.RBrace && tok_kind() != TokKind.Eof {
                    if tok_kind() == TokKind.Comma { tok_adv(); continue }
                    let vt = cur_tok()
                    let vh = fnv1a(vt.ptr, vt.len)
                    tok_adv()
                    if tok_kind() == TokKind.Assign {
                        tok_adv()
                        next_val = eval_const_expr()
                    }
                    enum_var_add_mod(mh, eh, vh, next_val)
                    next_val += 1
                }
                tok_expect(TokKind.RBrace, "expected '}' closing enum")
            }
            continue
        }

        if k == TokKind.KwStruct || k == TokKind.KwUnion {
            let is_u: i64 = (k == TokKind.KwUnion) as i64
            tok_adv()
            let nt = cur_tok()
            let nh = fnv1a(nt.ptr, nt.len)
            tok_adv()
            if tok_kind() == TokKind.LBrack {
                let gti = gen_tmpl_find_mod(0, mh, nh)
                if gti >= 0 && g_attr.align_val > g_gen_tmpls[gti].align_val {
                    g_gen_tmpls[gti].align_val = g_attr.align_val
                }
                skip_balanced_brackets()
                skip_balanced_braces()
                continue
            }
            let sid = struct_find_mod(mh, nh)
            if sid >= 0 && g_structs[sid].laid_out == 0 && g_attr.align_val > g_structs[sid].explicit_align {
                g_structs[sid].explicit_align = g_attr.align_val
            }
            parse_struct_body(sid, is_u)
            continue
        }

        if k == TokKind.KwStatic || k == TokKind.KwVar {
            if k == TokKind.KwStatic { tok_adv() }
            tok_expect(TokKind.KwVar, "expected 'var' after 'static'")
            let nt = cur_tok()
            let nh = fnv1a(nt.ptr, nt.len)
            tok_adv()
            tok_expect(TokKind.Colon, "expected ':' in global var")
            let gtid = parse_type()
            ensure_type_laid_out(gtid)
            let gsz = type_sizeof(gtid)
            var gal = type_alignof(gtid)
            if gal < 8 { gal = 8 }
            globals_ensure_cap(g_global_cnt + 1)
            let gi = g_global_cnt
            g_global_cnt += 1
            g_globals[gi].name_hash = nh
            g_globals[gi].mod_hash = mh
            global_ht_put(nh, gi)
            g_globals[gi].name_ptr = nt.ptr
            g_globals[gi].name_len = nt.len
            g_globals[gi].type_id = gtid

            if tok_kind() == TokKind.Assign {
                tok_adv()
                if type_is_aggregate(gtid) && (tok_kind() == TokKind.LBrack || (tok_kind() == TokKind.Ident && peek_kind(1) == TokKind.LBrace)) {
                    buf_align(&g_data_buf, gal)
                    g_globals[gi].data_off = g_data_buf.len
                    g_globals[gi].bss_off = 0
                    g_globals[gi].has_init = 1
                    emit_const_init_into(&g_data_buf, gtid)
                    continue
                }
                let init_v = eval_const_expr()
                g_globals[gi].init_val = init_v
                if init_v != 0 {
                    g_globals[gi].has_init = 1
                    buf_align(&g_data_buf, gal)
                    g_globals[gi].data_off = g_data_buf.len
                    g_globals[gi].bss_off = 0
                    var iv = init_v
                    if gtid == TID_F32 { iv = f64_bits_to_f32_bits(iv as u64) as i64 }
                    if gsz == 1      { buf_u8(&g_data_buf, iv) }
                    else if gsz == 2 { buf_u16(&g_data_buf, iv) }
                    else if gsz == 4 { buf_u32(&g_data_buf, iv) }
                    else             { buf_u64(&g_data_buf, iv) }
                    continue
                }
            }
            // Zero-initialized in .bss
            g_globals[gi].has_init = 0
            g_bss_size = align_up(g_bss_size, gal)
            g_globals[gi].bss_off = g_bss_size
            g_globals[gi].data_off = 0
            var alloc_sz = gsz
            if alloc_sz < 8 { alloc_sz = 8 }
            g_bss_size += alloc_sz
            continue
        }

        if k == TokKind.KwExtern {
            tok_adv()
            if tok_kind() != TokKind.Str {
                tok_die("expected library string after 'extern'")
            }
            let lib_tok = cur_tok()
            let lib_name = str_dup_cstr(lib_tok.ptr, lib_tok.len)
            tok_adv()
            tok_expect(TokKind.KwFn, "expected 'fn' in extern declaration")
            let nt = cur_tok()
            let nh = fnv1a(nt.ptr, nt.len)
            var sym_name = g_attr.link_name
            if sym_name == null { sym_name = str_dup_cstr(nt.ptr, nt.len) }
            tok_adv()
            tok_expect(TokKind.LParen, "expected '(' in extern fn")
            let pstart = g_fn_param_cnt
            var pcnt: i64 = 0
            var is_var: i64 = 0
            while tok_kind() != TokKind.RParen && tok_kind() != TokKind.Eof {
                if pcnt > 0 { tok_expect(TokKind.Comma, "expected ',' in extern params") }
                if tok_kind() == TokKind.Ellipsis {
                    is_var = 1
                    tok_adv()
                    break
                }
                var ptid: i64 = TID_I64
                if tok_kind() == TokKind.Ident && peek_kind(1) == TokKind.Colon {
                    tok_adv(); tok_adv()
                    ptid = parse_type()
                } else {
                    ptid = parse_type()
                }
                fn_param_push(0 as u64, ptid)
                pcnt += 1
            }
            tok_expect(TokKind.RParen, "expected ')' in extern fn")
            var rtid: i64 = TID_VOID
            if tok_kind() == TokKind.Arrow {
                tok_adv()
                rtid = parse_type()
            }
            let ei = extern_fn_add_mod(mh, nh, sym_name, lib_name, rtid, g_attr.abi)
            g_ext_fns[ei].mod_hash = mh
            g_ext_fns[ei].param_start = pstart
            g_ext_fns[ei].param_cnt = pcnt
            g_ext_fns[ei].is_variadic = is_var
            g_ext_fns[ei].alloc_role = g_attr.alloc_role
            g_ext_fns[ei].alloc_arg = g_attr.alloc_arg
            g_ext_fns[ei].alloc_domain = g_attr.alloc_domain
            g_ext_fns[ei].alloc_size_arg_p1 = g_attr.alloc_size_arg_p1
            g_ext_fns[ei].alloc_flags = g_attr.alloc_flags
            g_ext_fns[ei].res_kind = g_attr.res_kind
            g_ext_fns[ei].res_fail = g_attr.res_fail
            g_ext_fns[ei].res_arg = g_attr.res_arg
            g_ext_fns[ei].contract_start = g_attr.contract_start
            g_ext_fns[ei].contract_cnt = g_attr.contract_cnt
            continue
        }

        if k == TokKind.KwFn {
            tok_adv()
            let nt = cur_tok()
            let nh = fnv1a(nt.ptr, nt.len)
            tok_adv()
            if tok_kind() == TokKind.LBrack {
                // Generic fn template already recorded in Pass 2a; update const-evaluated attrs & contracts
                let gti = gen_tmpl_find_mod(1, mh, nh)
                if gti >= 0 {
                    g_gen_tmpls[gti].alloc_role = g_attr.alloc_role
                    g_gen_tmpls[gti].alloc_arg = g_attr.alloc_arg
                    g_gen_tmpls[gti].alloc_domain = g_attr.alloc_domain
                    g_gen_tmpls[gti].alloc_size_arg_p1 = g_attr.alloc_size_arg_p1
                    g_gen_tmpls[gti].alloc_flags = g_attr.alloc_flags
                    g_gen_tmpls[gti].res_kind = g_attr.res_kind
                    g_gen_tmpls[gti].res_fail = g_attr.res_fail
                    g_gen_tmpls[gti].res_arg = g_attr.res_arg
                    g_gen_tmpls[gti].contract_start = g_attr.contract_start
                    g_gen_tmpls[gti].contract_cnt = g_attr.contract_cnt
                }
                skip_balanced_brackets()
                skip_balanced_parens()
                if tok_kind() == TokKind.Arrow {
                    tok_adv()
                    while tok_kind() != TokKind.LBrace && tok_kind() != TokKind.Eof { tok_adv() }
                }
                skip_balanced_braces()
                continue
            }
            tok_expect(TokKind.LParen, "expected '(' after fn name")
            let pstart = g_fn_param_cnt
            var pcnt: i64 = 0
            while tok_kind() != TokKind.RParen && tok_kind() != TokKind.Eof {
                if pcnt > 0 { tok_expect(TokKind.Comma, "expected ',' in fn params") }
                let pt = cur_tok()
                let ph = fnv1a(pt.ptr, pt.len)
                tok_adv()
                tok_expect(TokKind.Colon, "expected ':' after param name")
                let ptid = parse_type()
                fn_param_push(ph, ptid)
                pcnt += 1
            }
            tok_expect(TokKind.RParen, "expected ')' after fn params")
            var rtid: i64 = TID_VOID
            if tok_kind() == TokKind.Arrow {
                tok_adv()
                rtid = parse_type()
            }
            funcs_ensure_cap(g_func_cnt + 1)
            let fi = g_func_cnt
            g_func_cnt += 1
            g_funcs[fi].name_hash = nh
            g_funcs[fi].mod_hash = mh
            func_ht_put(nh, fi)
            g_funcs[fi].name_ptr = nt.ptr
            g_funcs[fi].name_len = nt.len
            g_funcs[fi].ret_tid = rtid
            g_funcs[fi].param_start = pstart
            g_funcs[fi].param_cnt = pcnt
            g_funcs[fi].abi = g_attr.abi
            g_funcs[fi].inline_hint = g_attr.inline_hint
            g_funcs[fi].is_hot = g_attr.is_hot
            g_funcs[fi].is_cold = g_attr.is_cold
            g_funcs[fi].alloc_role = g_attr.alloc_role
            g_funcs[fi].alloc_arg = g_attr.alloc_arg
            g_funcs[fi].alloc_domain = g_attr.alloc_domain
            g_funcs[fi].alloc_size_arg_p1 = g_attr.alloc_size_arg_p1
            g_funcs[fi].alloc_flags = g_attr.alloc_flags
            g_funcs[fi].res_kind = g_attr.res_kind
            g_funcs[fi].res_fail = g_attr.res_fail
            g_funcs[fi].res_arg = g_attr.res_arg
            g_funcs[fi].contract_start = g_attr.contract_start
            g_funcs[fi].contract_cnt = g_attr.contract_cnt
            g_funcs[fi].is_exported = g_attr.is_exported
            g_funcs[fi].no_bounds = g_attr.no_bounds
            g_funcs[fi].mem_suppress = g_attr.mem_suppress
            g_funcs[fi].defined = 1
            if nt.file != null && cstr_eq(nt.file, "<ficsh_rt>") {
                g_funcs[fi].is_runtime_fn = 1
            }
            if str_eq_cstr(nt.ptr, nt.len, "main") {
                g_main_fn_idx = fi
            }
            skip_balanced_braces()
            continue
        }

        tok_die("unexpected top-level declaration")
    }
}
