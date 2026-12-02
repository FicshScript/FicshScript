// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// FicshScript Compiler (ficshc) — CLI Driver
// =============================================================================
// Usage:
//   ficshc [--target x86_64-linux|x86_64-windows] [-O0|-O1|-O2] [-I dir]
//          [-o output] file1.fs [file2.fs ...]
// =============================================================================

fn print_usage() {
    eprint_cstr("FicshScript Compiler (ficshc) 1.0.0 — Hex-Zero Native x86-64 Toolchain\n")
    eprint_cstr("Usage: ficshc [options] file1.fs [file2.fs ...]\n")
    eprint_cstr("  -o <path>                   Output executable path\n")
    eprint_cstr("  --target x86_64-linux       Emit native Linux ELF64 executable (default)\n")
    eprint_cstr("  --target x86_64-windows     Emit native Windows PE32+ .exe (cross-compile!)\n")
    eprint_cstr("  --cpu=baseline              x86-64 + SSE/SSE2/SSE3 (default, 2008+ CPUs)\n")
    eprint_cstr("  --cpu=x86-64-v2             Add SSSE3, SSE4.1, SSE4.2, POPCNT, CMPXCHG16B\n")
    eprint_cstr("  --cpu=x86-64-v3             Add AVX, AVX2, FMA, BMI1/BMI2, LZCNT, F16C\n")
    eprint_cstr("  --cpu=native                Detect host capabilities via CPUID + OS XGETBV\n")
    eprint_cstr("  -O0 / -O1 / -O2 / -O3       Optimization level (default: -O2)\n")
    eprint_cstr("  -Os / -Oz                   Optimize for executable size\n")
    eprint_cstr("  --fast-math                 Allow relaxed floating-point transformations\n")
    eprint_cstr("  --single-threaded           Compile out allocator & verifier thread locks\n")
    eprint_cstr("  --memory=fast|strict|provenance|off   Runtime verification mode (default: fast)\n")
    eprint_cstr("  --no-mem-audit              Disable compile-time static alloc/free auditor\n")
    eprint_cstr("  --mem-warnings-as-errors    Promote static memory warnings to errors\n")
    eprint_cstr("  --dump-ir[=pre|post|all]    Dump architecture-independent IR to stderr\n")
    eprint_cstr("  --dump-asm                  Dump per-function machine code bytes & sizes\n")
    eprint_cstr("  --time-passes               Print per-pass compilation timings\n")
    eprint_cstr("  --opt-report                Print optimization & register-allocation report\n")
    eprint_cstr("  -I <dir>                    Add module import search directory\n")
    eprint_cstr("  --version                   Print compiler version\n")
}

fn print_opt_report() {
    eprint_cstr("=== ficshc optimization report ===\n")
    eprint_cstr("  IR insts (pre -> post) : "); eprint_i64(g_stat_ir_pre); eprint_cstr(" -> "); eprint_i64(g_stat_ir_post); eprint_cstr("\n")
    eprint_cstr("  mem2reg promoted slots : "); eprint_i64(g_stat_mem2reg); eprint_cstr("\n")
    eprint_cstr("  const fold / CSE       : "); eprint_i64(g_stat_const_fold); eprint_cstr(" / "); eprint_i64(g_stat_cse); eprint_cstr("\n")
    eprint_cstr("  copy-prop / DCE kills  : "); eprint_i64(g_stat_copy_prop); eprint_cstr(" / "); eprint_i64(g_stat_dce); eprint_cstr("\n")
    eprint_cstr("  inlined calls / SIB    : "); eprint_i64(g_stat_inline); eprint_cstr(" / "); eprint_i64(g_stat_addr_fold); eprint_cstr("\n")
    eprint_cstr("  LICM / div-lower       : "); eprint_i64(g_stat_licm); eprint_cstr(" / "); eprint_i64(g_stat_div_lower); eprint_cstr("\n")
    eprint_cstr("  unrolled / autovec     : "); eprint_i64(g_stat_unroll); eprint_cstr(" / "); eprint_i64(g_stat_autovec); eprint_cstr("\n")
    eprint_cstr("  NullTrap emit/elim/hst : "); eprint_i64(g_stat_null_emitted); eprint_cstr(" / "); eprint_i64(g_stat_null_elim); eprint_cstr(" / "); eprint_i64(g_stat_null_hoist); eprint_cstr("\n")
    eprint_cstr("  BoundsTr emit/elim/hst : "); eprint_i64(g_stat_bounds_emitted); eprint_cstr(" / "); eprint_i64(g_stat_bounds_elim); eprint_cstr(" / "); eprint_i64(g_stat_bounds_hoist); eprint_cstr("\n")
    eprint_cstr("  MemCheck emit/combined : "); eprint_i64(g_stat_memchk_emitted); eprint_cstr(" / "); eprint_i64(g_stat_memchk_comb); eprint_cstr("\n")
    eprint_cstr("  RA GPR reg / spills    : "); eprint_i64(g_stat_gpr_assigned); eprint_cstr(" / "); eprint_i64(g_stat_gpr_spills); eprint_cstr("\n")
    eprint_cstr("  RA XMM reg / spills    : "); eprint_i64(g_stat_xmm_assigned); eprint_cstr(" / "); eprint_i64(g_stat_xmm_spills); eprint_cstr("\n")
    eprint_cstr("  RA coalesced moves     : "); eprint_i64(g_stat_coalesced); eprint_cstr("\n")
    eprint_cstr("  emitted .text bytes    : "); eprint_i64(g_code.len); eprint_cstr("\n")
}

fn add_inc_dir(dir: *u8) {
    if dir == null || g_inc_dir_cnt >= 24 { return }
    var k: i64 = 0
    while k < g_inc_dir_cnt {
        if cstr_eq(g_inc_dirs[k], dir) { return }
        k += 1
    }
    g_inc_dirs[g_inc_dir_cnt] = dir
    g_inc_dir_cnt += 1
}

fn is_path_sep(ch: u8) -> bool {
    return ch == ('/' as u8) || ch == ('\\' as u8)
}

fn add_default_inc_dirs(first_in: *u8) {
    // 1. Directory of the first input file (supports `ficshc path/to/proj/main.fs` from anywhere)
    if first_in != null {
        let ilen = cstr_len(first_in)
        var sl = ilen - 1
        while sl >= 0 && !is_path_sep(first_in[sl]) { sl -= 1 }
        if sl > 0 {
            add_inc_dir(str_dup_cstr(first_in, sl))
        }
    }
    // 2. Binary-relative toolchain directories (/proc/self/exe on Linux, GetModuleFileNameA on Windows)
    let exe_buf = arena_alloc(1024)
    let n = host_self_exe_path(exe_buf, 1023)
    if n > 0 {
        exe_buf[n] = 0 as u8
        var sl1 = n - 1
        while sl1 >= 0 && !is_path_sep(exe_buf[sl1]) { sl1 -= 1 }
        if sl1 > 0 {
            add_inc_dir(str_dup_cstr(exe_buf, sl1))
            var sl2 = sl1 - 1
            while sl2 >= 0 && !is_path_sep(exe_buf[sl2]) { sl2 -= 1 }
            if sl2 > 0 {
                add_inc_dir(str_dup_cstr(exe_buf, sl2))
                // Also support system-installed layout: <prefix>/bin/ficshc -> <prefix>/share/ficshscript
                let suf = "/share/ficshscript"
                let sufl = cstr_len(suf)
                let sh_dir = arena_alloc(sl2 + sufl + 1)
                mem_copy(sh_dir, exe_buf, sl2)
                mem_copy(sh_dir + sl2, suf, sufl)
                sh_dir[sl2 + sufl] = 0 as u8
                add_inc_dir(sh_dir)
            }
        }
    }
}

fn main(argc_raw: i64, argv_raw: **u8) -> i64 {
    arena_init()
    host_init_args(argc_raw, argv_raw)
    let argc = g_argc
    let argv = g_argv
    types_init()
    lexer_init()
    ir_init()
    ir_opt_init()
    audit_init()
    mem_rt_init()
    frontend_init()
    backend_init()

    g_target = host_default_target()
    g_cpu_profile = CPU_BASELINE
    g_opt_level = 2
    g_opt_size = 0
    g_fast_math = 0
    g_single_threaded = 0
    g_mem_mode = 1
    g_mem_audit = 1
    g_mem_werror = 0
    g_emit_debug = 1
    g_dump_ir = 0
    g_dump_asm = 0
    g_time_passes = 0
    g_opt_report = 0
    g_out_path = null as *u8
    g_inc_dir_cnt = 0
    stats_reset()

    var in_files: [128]*u8
    var in_cnt: i64 = 0

    var i: i64 = 1
    while i < argc {
        let arg = argv[i]
        if cstr_eq(arg, "-h") || cstr_eq(arg, "--help") {
            print_usage()
            return 0
        }
        if cstr_eq(arg, "-V") || cstr_eq(arg, "--version") {
            eprint_cstr("ficshc 1.0.0 (hex-zero native x86-64; default --cpu=baseline --memory=fast)\n")
            return 0
        }
        if cstr_eq(arg, "-o") {
            i += 1
            if i >= argc { die_msg("missing path after -o") }
            g_out_path = argv[i]
            i += 1
            continue
        }
        if cstr_eq(arg, "-I") {
            i += 1
            if i >= argc { die_msg("missing directory after -I") }
            if g_inc_dir_cnt < 16 {
                g_inc_dirs[g_inc_dir_cnt] = argv[i]
                g_inc_dir_cnt += 1
            }
            i += 1
            continue
        }
        if cstr_eq(arg, "--target=x86_64-linux") || cstr_eq(arg, "--target=linux") {
            g_target = TARGET_LINUX; i += 1; continue
        }
        if cstr_eq(arg, "--target=x86_64-windows") || cstr_eq(arg, "--target=windows") || cstr_eq(arg, "--target=win64") {
            g_target = TARGET_WINDOWS; i += 1; continue
        }
        if cstr_eq(arg, "--target") {
            i += 1
            if i >= argc { die_msg("missing target after --target") }
            if cstr_eq(argv[i], "x86_64-linux") || cstr_eq(argv[i], "linux") {
                g_target = TARGET_LINUX
            } else if cstr_eq(argv[i], "x86_64-windows") || cstr_eq(argv[i], "windows") || cstr_eq(argv[i], "win64") {
                g_target = TARGET_WINDOWS
            } else {
                die_msg("unknown target (expected x86_64-linux or x86_64-windows)")
            }
            i += 1
            continue
        }
        if cstr_eq(arg, "--cpu=baseline")   { g_cpu_profile = CPU_BASELINE; i += 1; continue }
        if cstr_eq(arg, "--cpu=x86-64-v2")  { g_cpu_profile = CPU_V2;       i += 1; continue }
        if cstr_eq(arg, "--cpu=x86-64-v3")  { g_cpu_profile = CPU_V3;       i += 1; continue }
        if cstr_eq(arg, "--cpu=native")     { g_cpu_profile = CPU_NATIVE;   i += 1; continue }
        if cstr_eq(arg, "--cpu=x86-64-v4") || cstr_eq(arg, "--cpu=avx512") {
            die_msg("x86-64-v4 / AVX-512 is reserved for future development")
        }
        if cstr_eq(arg, "--cpu") {
            i += 1
            if i >= argc { die_msg("missing profile after --cpu") }
            if cstr_eq(argv[i], "baseline")      { g_cpu_profile = CPU_BASELINE }
            else if cstr_eq(argv[i], "x86-64-v2"){ g_cpu_profile = CPU_V2 }
            else if cstr_eq(argv[i], "x86-64-v3"){ g_cpu_profile = CPU_V3 }
            else if cstr_eq(argv[i], "native")   { g_cpu_profile = CPU_NATIVE }
            else if cstr_eq(argv[i], "x86-64-v4"){ die_msg("x86-64-v4 / AVX-512 is reserved for future development") }
            else { die_msg("unknown --cpu profile (expected baseline, x86-64-v2, x86-64-v3, or native)") }
            i += 1
            continue
        }
        if cstr_eq(arg, "--memory=off")        { g_mem_mode = 0; i += 1; continue }
        if cstr_eq(arg, "--memory=fast")       { g_mem_mode = 1; i += 1; continue }
        if cstr_eq(arg, "--memory=strict")     { g_mem_mode = 2; i += 1; continue }
        if cstr_eq(arg, "--memory=provenance") { g_mem_mode = 3; i += 1; continue }
        if cstr_eq(arg, "--no-mem-audit")      { g_mem_audit = 0; i += 1; continue }
        if cstr_eq(arg, "--mem-warnings-as-errors") { g_mem_werror = 1; i += 1; continue }
        if cstr_eq(arg, "-O0") { g_opt_level = 0; g_opt_size = 0; g_emit_debug = 1; i += 1; continue }
        if cstr_eq(arg, "-O1") { g_opt_level = 1; g_opt_size = 0; g_emit_debug = 1; i += 1; continue }
        if cstr_eq(arg, "-O2") { g_opt_level = 2; g_opt_size = 0; g_emit_debug = 1; i += 1; continue }
        if cstr_eq(arg, "-O3") { g_opt_level = 3; g_opt_size = 0; g_emit_debug = 1; i += 1; continue }
        if cstr_eq(arg, "-Os") { g_opt_level = 2; g_opt_size = 1; g_emit_debug = 1; i += 1; continue }
        if cstr_eq(arg, "-Oz") { g_opt_level = 2; g_opt_size = 2; g_emit_debug = 0; i += 1; continue }
        if cstr_eq(arg, "--fast-math") { g_fast_math = 1; i += 1; continue }
        if cstr_eq(arg, "--single-threaded") { g_single_threaded = 1; i += 1; continue }
        if cstr_eq(arg, "--dump-ir") || cstr_eq(arg, "--dump-ir=post") { g_dump_ir = 1; i += 1; continue }
        if cstr_eq(arg, "--dump-ir=pre") { g_dump_ir = 2; i += 1; continue }
        if cstr_eq(arg, "--dump-ir=all") { g_dump_ir = 3; i += 1; continue }
        if cstr_eq(arg, "--dump-asm")    { g_dump_asm = 1; i += 1; continue }
        if cstr_eq(arg, "--time-passes") { g_time_passes = 1; i += 1; continue }
        if cstr_eq(arg, "--opt-report")  { g_opt_report = 1; i += 1; continue }
        if arg[0] == 45 {
            eprint_cstr("ficshc error: unknown option: ")
            eprint_cstr(arg)
            eprint_cstr("\n")
            sys_exit(1)
        }

        if in_cnt < 128 {
            in_files[in_cnt] = arg
            in_cnt += 1
        }
        i += 1
    }

    if in_cnt == 0 {
        print_usage()
        return 1
    }
    add_default_inc_dirs(in_files[0])
    cpu_init_profile()
    if g_out_path == null {
        if g_target == TARGET_WINDOWS {
            g_out_path = "a.exe"
        } else {
            g_out_path = "a.out"
        }
    }

    var t0: i64 = 0
    var t1: i64 = 0
    var t2: i64 = 0
    var t3: i64 = 0
    var t4: i64 = 0
    var t5: i64 = 0
    var t6: i64 = 0
    var t7: i64 = 0
    var t8: i64 = 0
    if g_time_passes != 0 { t0 = sys_clock_ns() }

    // 1. Load & lex all input files + transitive `import` modules (+ runtime verifier when --memory != off)
    i = 0
    while i < in_cnt {
        load_and_lex_file(in_files[i])
        i += 1
    }
    mem_rt_inject_source()
    lex_finish()
    if g_time_passes != 0 { t1 = sys_clock_ns() }

    // 2. Prescan types, structs, unions, enums, globals, externs, and functions
    prescan_program()
    if g_time_passes != 0 { t2 = sys_clock_ns() }

    // 3. Lower all function bodies into Three-Address IR
    lower_program()
    if g_time_passes != 0 { t3 = sys_clock_ns() }

    // 3b. Static CFG Allocation-Flow Memory Audit (enabled by default; --no-mem-audit to bypass)
    audit_program()
    if g_time_passes != 0 { t4 = sys_clock_ns() }

    // 3c. Tiered Runtime Memory Instrumentation (--memory=fast|strict|provenance|off)
    mem_rt_instrument_program()
    if g_time_passes != 0 { t5 = sys_clock_ns() }

    if g_opt_report != 0 { g_stat_ir_pre = ir_count_live_insts() }
    if g_dump_ir == 2 || g_dump_ir == 3 { ir_dump_program("pre-opt") }

    // 4. Optimize IR (mem2reg, constant folding, CSE, strength reduction, DCE, inlining)
    optimize_program()
    if g_time_passes != 0 { t6 = sys_clock_ns() }

    if g_opt_report != 0 { g_stat_ir_post = ir_count_live_insts() }
    if g_dump_ir == 1 || g_dump_ir == 3 { ir_dump_program("post-opt") }

    // 5. Dual-ABI x86-64 Linear-Scan RegAlloc & Machine Code Generation
    codegen_program()
    if g_time_passes != 0 { t7 = sys_clock_ns() }

    if g_dump_asm != 0 { asm_dump_program() }

    // 6. Emit final native executable directly (ZERO external linker!)
    if g_target == TARGET_WINDOWS {
        emit_pe64(g_out_path)
    } else {
        emit_elf64(g_out_path)
    }
    if g_time_passes != 0 {
        t8 = sys_clock_ns()
        eprint_cstr("=== ficshc pass timings ===\n")
        eprint_cstr("  lex + import : "); eprint_ms(t1 - t0); eprint_cstr("\n")
        eprint_cstr("  prescan/decl : "); eprint_ms(t2 - t1); eprint_cstr("\n")
        eprint_cstr("  lower IR     : "); eprint_ms(t3 - t2); eprint_cstr("\n")
        eprint_cstr("  mem audit    : "); eprint_ms(t4 - t3); eprint_cstr("\n")
        eprint_cstr("  mem rt inst  : "); eprint_ms(t5 - t4); eprint_cstr("\n")
        eprint_cstr("  IR optimize  : "); eprint_ms(t6 - t5); eprint_cstr("\n")
        eprint_cstr("  x64 codegen  : "); eprint_ms(t7 - t6); eprint_cstr("\n")
        eprint_cstr("  emit binary  : "); eprint_ms(t8 - t7); eprint_cstr("\n")
        eprint_cstr("  TOTAL        : "); eprint_ms(t8 - t0); eprint_cstr("\n")
    }
    if g_opt_report != 0 { print_opt_report() }
    return 0
}
