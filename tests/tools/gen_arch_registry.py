#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Generate compiler/frontend/arch_registry.fsc: the list of compiler globals the archetype check rolls back.

The archetype check (compiler/frontend/archetype.fsc) lowers every generic template speculatively and then undoes
everything the lowering did. It needs to know every mutable global the lowering code can reach, so that it can
save and restore the scalars, truncate the tables and hash all of it under --debug-archetype-state. This script
finds those globals instead of keeping a hand-written list, so a new global cannot be forgotten:

  * Which modules count: the import closure of every `frontend.*` module. Lowering code lives in those modules and
    can only name, directly or through the functions it calls, the globals of the modules in that closure.
    Module-level names resolve through imports only (D2), so a global outside the closure is out of reach. The
    audit, optimizer, register allocator, runtime-memory and back-end state (~850 globals) is not touched.
  * What counts: every `var g_...` in those modules. A pointer needs an entry below that says which variable counts
    its elements (TABLES), which variable is its hash-table mask (HTABS), or why it is not state (EXCLUDE).
    A pointer with no entry is an error: the script refuses to run, which is the point.

Usage:
    gen_arch_registry.py            write compiler/frontend/arch_registry.fsc
    gen_arch_registry.py --check    exit 1 if the committed file is stale (used by tests/test_limits_and_fixes.sh)
    gen_arch_registry.py --list     print how every global in the closure is classified
"""

import os
import re
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
COMP = os.path.join(ROOT, "compiler")
OUT = os.path.join(COMP, "frontend", "arch_registry.fsc")

# Pointer-valued globals that are tables: name -> (count variable, element type, count bias).
# The first `count + bias` elements are hashed; the count variable is saved and restored as a scalar.
TABLES = {
    "g_toks": ("g_tok_cnt", "Tok", 0),
    "g_src_paths": ("g_src_path_cnt", "SrcPath", 0),
    "g_loaded_files": ("g_loaded_file_cnt", "LoadedFile", 0),
    "g_mod_aliases": ("g_mod_alias_cnt", "ModAlias", 0),
    "g_gen_tmpls": ("g_gen_tmpl_cnt", "GenTemplate", 0),
    "g_gen_insts": ("g_gen_inst_cnt", "GenInst", 0),
    "g_gen_ptpos": ("g_gen_ptpos_cnt", "i64", 0),
    "g_tbind_hash": ("g_tbind_cnt", "u64", 0),
    "g_tbind_tid": ("g_tbind_cnt", "i64", 0),
    "g_tbind_kind": ("g_tbind_cnt", "u8", 0),
    "g_tbind_val": ("g_tbind_cnt", "i64", 0),
    "g_pfield_hash": ("g_pfield_top", "u64", 0),
    "g_pfield_ptr": ("g_pfield_top", "*u8", 0),
    "g_pfield_len": ("g_pfield_top", "i64", 0),
    "g_pfield_tid": ("g_pfield_top", "i64", 0),
    "g_pfield_off": ("g_pfield_top", "i64", 0),
    "g_decl_seen": ("g_decl_seen_mask", "DeclSeen", 1),
    "g_imp_owner": ("g_imp_cnt", "u64", 0),
    "g_imp_target": ("g_imp_cnt", "u64", 0),
    "g_inc_dirs": ("g_inc_dir_cnt", "*u8", 0),
    "g_types": ("g_type_cnt", "TypeInfo", 0),
    "g_structs": ("g_struct_cnt", "StructInfo", 0),
    "g_fields": ("g_field_cnt", "FieldInfo", 0),
    "g_enums": ("g_enum_cnt", "EnumInfo", 0),
    "g_enum_vars": ("g_enum_var_cnt", "EnumVariant", 0),
    "g_sum_vars": ("g_sum_var_cnt", "SumVariant", 0),
    "g_fnptr_params": ("g_fnptr_param_cnt", "i64", 0),
    "g_aliases": ("g_alias_cnt", "TypeAlias", 0),
    "g_consts": ("g_const_cnt", "ConstSym", 0),
    "g_globals": ("g_global_cnt", "GlobalSym", 0),
    "g_ext_libs": ("g_ext_lib_cnt", "ExternLib", 0),
    "g_ext_fns": ("g_ext_fn_cnt", "ExternFn", 0),
    "g_funcs": ("g_func_cnt", "FuncInfo", 0),
    "g_fn_params": ("g_fn_param_cnt", "ParamInfo", 0),
    "g_all_slots": ("g_all_slot_cnt", "LocalSlot", 0),
    "g_mem_contracts": ("g_mem_contract_cnt", "MemContract", 0),
    "g_status_rngs": ("g_status_rng_cnt", "StatusRange", 0),
    "g_ir": ("g_ir_cnt", "IRInst", 0),
    "g_relocs": ("g_reloc_cnt", "Reloc", 0),
    "g_sw_tbls": ("g_sw_tbl_cnt", "SwitchTbl", 0),
    "g_sw_lbls": ("g_sw_lbl_cnt", "i64", 0),
    "g_sw_reloc_ro": ("g_sw_reloc_cnt", "i64", 0),
    "g_sw_reloc_span": ("g_sw_reloc_cnt", "i64", 0),
    # Frontend stacks: empty (count 0) between statements, so they hash as just their count.
    "g_scope_slot_mark": ("g_scope_depth", "i64", 0),
    "g_scope_defer_mark": ("g_scope_depth", "i64", 0),
    "g_defers": ("g_defer_cnt", "DeferEntry", 0),
    "g_dhide_hash": ("g_dhide_top", "u64", 0),
    "g_loop_cont_lbl": ("g_loop_depth", "i64", 0),
    "g_loop_brk_lbl": ("g_loop_depth", "i64", 0),
    "g_loop_defer_mark": ("g_loop_depth", "i64", 0),
    "g_arr_lit_e": ("g_arr_lit_top", "ExprVal", 0),
    "g_arr_lit_pos": ("g_arr_lit_top", "i64", 0),
    "g_igc_e": ("g_igc_top", "ExprVal", 0),
    "g_igc_pos": ("g_igc_top", "i64", 0),
    "g_call_arg_v": ("g_call_arg_top", "i64", 0),
    "g_call_arg_t": ("g_call_arg_top", "i64", 0),
    "g_fe_taint": ("g_fe_taint_cnt", "i64", 0),
}

# Fixed-size array globals that are tables: name -> (count variable, element type).
FARRS = {
    "g_ro_f64_bits": ("g_ro_f64_cnt", "i64"),
    "g_ro_f64_off": ("g_ro_f64_cnt", "i64"),
    "g_ro_f32_bits": ("g_ro_f32_cnt", "i64"),
    "g_ro_f32_off": ("g_ro_f32_cnt", "i64"),
}

# Open-addressing hash tables: name -> mask variable. The whole table (mask + 1 slots) and the mask are hashed.
HTABS = {
    "g_ht_struct": "g_ht_struct_mask",
    "g_ht_type": "g_ht_type_mask",
    "g_ht_const": "g_ht_const_mask",
    "g_ht_global": "g_ht_global_mask",
    "g_ht_func": "g_ht_func_mask",
    "g_ht_extfn": "g_ht_extfn_mask",
    "g_gen_ht": "g_gen_ht_mask",
}

# Buf globals (data, len, cap): the bytes up to len are hashed and len is saved and restored.
BUFS = ["g_data_buf", "g_rodata", "g_code"]

# Globals that are not state of the program being compiled, with the reason. Everything else is saved,
# restored and hashed. Names ending in `*` are prefixes.
EXCLUDE = {
    "g_source_*": "optional source metadata indexed by compiler IDs, written before use",
    "g_token_dir": "read-only driver option",
    "g_overlay*": "read-only driver options",
    # capacity bookkeeping: tables only ever grow, and a larger buffer is as good as a smaller one
    "*_cap": "capacity of a growable buffer; growing during the check is harmless",
    # diagnostics: the check exists to print these
    "g_sink*": "diagnostic sink: pending/printed errors are the check's output",
    "g_fe_max_errors": "option",
    "g_ib_*": "scratch for the instance names in diagnostics",
    "g_fe_poison_hits": "runaway guard of the diagnostic sink",
    "g_sink_code": "set right before a die call and cleared by the sink",
    # allocators and scratch with no meaning between uses
    "g_arena_*": "bump allocator; allocations made during the check are leaked on purpose (buffers may point in)",
    "g_read_scratch": "file-read scratch buffer",
    "g_ex": "details of the diagnostic being built; cleared after each one",
    "g_src_text*": "texts of the files read, for the source line under a diagnostic",
    "g_std_text*": "cache of standard library texts, for 'add import std.x'",
    "g_ib": "instance-name scratch text for diagnostics",
    "g_ib_limit": "scratch for g_ib",
    "g_ib_cut": "scratch for g_ib",
    "g_rm_buf": "scratch text for resolution diagnostics",
    "g_rm_len": "scratch for g_rm_buf",
    "g_ir_old_ptrs": "buffers waiting to be unmapped (the array holds stale slots beyond g_ir_old_cnt)",
    "g_ir_old_bytes": "see g_ir_old_ptrs",
    "g_ir_cmp_ord": "scratch of the IR compactor",
    "g_vreg_tid": "per-function scratch, rewritten from index 0 at the start of every function",
    "g_fe_lbl_reach": "per-function scratch of the reachability check",
    "g_pass_arg_a": "scratch of the passes after lowering",
    "g_pass_arg_b": "scratch of the passes after lowering",
    "g_dec_digits": "scratch of the float parser",
    "g_lex_bol": "lexer line-start pointer; the lexer is finished",
    # memo caches: derived from other state and validated by their own key before every use
    "g_impc": "import-list memo of resolve.fsc, reloaded whenever its module key changes",
    "g_impc_mh": "key of g_impc",
    "g_impc_valid": "flag of g_impc",
    "g_impc_edges": "key of g_impc",
    "g_impc_cnt": "length of g_impc",
    "g_rt_mh": "memo of a constant (module hash of the runtime sources)",
    # the check's own state
    "g_arch_*": "state of the archetype check itself",
    "g_ar_*": "registry of the archetype check itself",
}

SCALAR_SIZES = {
    "i64": 8, "u64": 8, "i32": 4, "u32": 4, "i16": 2, "u16": 2, "i8": 1, "u8": 1, "bool": 1, "f64": 8, "f32": 4,
}


def modules():
    mods = {}
    for dp, _dn, fn in os.walk(COMP):
        for f in fn:
            if f.endswith(".fsc"):
                p = os.path.join(dp, f)
                m = os.path.relpath(p, COMP)[:-4].replace(os.sep, ".")
                mods[m] = p
    return mods


def closure(mods):
    imps = {}
    for m, p in mods.items():
        with open(p) as fh:
            imps[m] = set(re.findall(r"^\s*import\s+([\w.]+)", fh.read(), re.M))
    seen = set()
    stack = [m for m in mods if m.startswith("frontend.")]
    while stack:
        m = stack.pop()
        if m in seen:
            continue
        seen.add(m)
        stack.extend(i for i in imps.get(m, ()) if i in mods)
    return sorted(seen)


def excluded(name):
    for t, mask in HTABS.items():
        if name == mask:
            return "hash-table size; the table itself is rolled back (see HTABS and archetype.fsc)"
    for pat, why in EXCLUDE.items():
        if pat.endswith("*"):
            if name.startswith(pat[:-1]):
                return why
        elif pat.startswith("*"):
            if name.endswith(pat[1:]):
                return why
        elif name == pat:
            return why
    return None


def scan(mods, names):
    """Yield (module, name, type) for every top-level `var g_...` of the given modules."""
    for m in names:
        with open(mods[m]) as fh:
            for ln in fh:
                mm = re.match(r"var (g_\w+)\s*:\s*([^=/]+?)\s*(=[^/]*)?(//.*)?$", ln.rstrip())
                if mm:
                    yield m, mm.group(1), mm.group(2).strip()


def elem_size(t):
    if t in SCALAR_SIZES:
        return str(SCALAR_SIZES[t])
    if t.startswith("*"):
        return "8"
    return "sizeof(%s)" % t


def classify(mods, names):
    ents = []  # (kind, module, name, args...)
    problems = []
    skipped = []
    for m, name, ty in scan(mods, names):
        if name == "g_arch_state_dummy":
            continue
        why = excluded(name)
        if why is not None:
            skipped.append((m, name, why))
            continue
        if name in HTABS:
            ents.append(("htab", m, name, HTABS[name]))
        elif name in TABLES:
            cnt, et, bias = TABLES[name]
            ents.append(("table", m, name, cnt, et, bias))
        elif name in FARRS:
            cnt, et = FARRS[name]
            ents.append(("farr", m, name, cnt, et))
        elif name in BUFS:
            ents.append(("buf", m, name))
        elif ty in SCALAR_SIZES:
            ents.append(("scalar", m, name, SCALAR_SIZES[ty]))
        elif ty.startswith("*"):
            # A pointer that is not a table: a plain pointer value (a path, a cached file name, ...).
            if name in ("g_soname", "g_sign_id", "g_out_path", "g_argv", "g_cur_mh_file", "g_legacy_ext_first",
                        "g_gpu_targets", "g_gpu_emit_dir", "g_cur_gpu_arch"):
                ents.append(("scalar", m, name, 8))
            else:
                problems.append("%s (%s: %s): pointer with no entry in TABLES, HTABS or EXCLUDE" % (name, m, ty))
        elif re.match(r"^[A-Z]\w*$", ty):
            ents.append(("sscalar", m, name, ty))
        else:
            problems.append("%s (%s: %s): unhandled type" % (name, m, ty))
    return ents, problems, skipped


def main():
    mods = modules()
    clo = closure(mods)
    gen_mod = "frontend.arch_registry"
    clo_nogen = [m for m in clo if m != gen_mod]
    ents, problems, skipped = classify(mods, clo_nogen)

    # Tables and counters must exist in the closure.
    have = {e[2] for e in ents} | {n for _m, n, _w in skipped}
    allnames = {n for _m, n, _t in scan(mods, clo_nogen)}
    for e in ents:
        if e[0] == "table" and e[3] not in allnames:
            problems.append("%s: count variable %s not found in the closure" % (e[2], e[3]))
        if e[0] == "farr" and e[3] not in allnames:
            problems.append("%s: count variable %s not found in the closure" % (e[2], e[3]))
        if e[0] == "htab" and e[3] not in allnames:
            problems.append("%s: mask variable %s not found in the closure" % (e[2], e[3]))
    for d in (TABLES, FARRS, HTABS):
        for n in d:
            if n not in allnames:
                problems.append("%s is listed in the generator but no longer declared" % n)
    for n in BUFS:
        if n not in allnames:
            problems.append("%s is listed in BUFS but no longer declared" % n)
    if problems:
        sys.stderr.write("gen_arch_registry.py: cannot classify:\n  " + "\n  ".join(problems) + "\n")
        return 2

    if "--list" in sys.argv:
        for e in ents:
            print("%-8s %-28s %s" % (e[0], e[2], " ".join(str(x) for x in e[3:])))
        for m, n, w in skipped:
            print("skip     %-28s %s" % (n, w))
        return 0

    used = sorted({e[1] for e in ents} | {"frontend.archetype"})
    lines = []
    w = lines.append
    w("// Copyright (c) 2026 Gavin")
    w("//")
    w("// This file is part of the FicshScript compiler and toolchain and is")
    w("// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).")
    w("// A copy of the License is in the LICENSE.md file at the root of this")
    w("// repository.")
    w("")
    w("// GENERATED by tests/tools/gen_arch_registry.py. Do not edit: run the script again.")
    w("//")
    w("// Every global the lowering code can reach, in the form the archetype check needs to save, restore and hash it.")
    w("// The script derives the list from the import closure of frontend/ (%d modules) and the `var g_...`" % len(clo))
    w("// declarations in it, so a new global shows up here or stops the script.")
    w("")
    for m in used:
        if m != gen_mod:
            w("import " + m)
    w("")
    w("fn arch_registry_init() {")
    for e in ents:
        k, name = e[0], e[2]
        if k == "scalar":
            w('    ar_scalar("%s", (&%s) as *u8, %d)' % (name, name, e[3]))
        elif k == "sscalar":
            w('    ar_scalar("%s", (&%s) as *u8, sizeof(%s))' % (name, name, e[3]))
        elif k == "table":
            w('    ar_table("%s", (&%s) as **u8, &%s, %s, %d)' % (name, name, e[3], elem_size(e[4]), e[5]))
        elif k == "farr":
            w('    ar_farr("%s", (&%s[0]) as *u8, &%s, %s)' % (name, name, e[3], elem_size(e[4])))
        elif k == "htab":
            w('    ar_htab("%s", (&%s) as **i64, &%s)' % (name, name, e[3]))
        elif k == "buf":
            w('    ar_scalar("%s.len", (&%s.len) as *u8, 8)' % (name, name))
            w('    ar_table("%s", (&%s.data) as **u8, &%s.len, 1, 0)' % (name, name, name))
    w("}")
    w("")
    text = "\n".join(lines)

    if "--check" in sys.argv:
        try:
            with open(OUT) as fh:
                cur = fh.read()
        except OSError:
            cur = ""
        if cur != text:
            sys.stderr.write("compiler/frontend/arch_registry.fsc is stale: run tests/tools/gen_arch_registry.py\n")
            return 1
        return 0
    with open(OUT, "w") as fh:
        fh.write(text)
    print("wrote %s: %d entries (%d modules in the closure, %d globals skipped)" % (OUT, len(ents), len(clo), len(skipped)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
