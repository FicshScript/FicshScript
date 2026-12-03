// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// CLI driver for ficshc.

fn eprint_version_num() {
    eprint_i64(FICSHC_VER_YEAR); eprint_cstr(".")
    eprint_i64(FICSHC_VER_MAJOR); eprint_cstr(".")
    eprint_i64(FICSHC_VER_MINOR); eprint_cstr(".")
    eprint_i64(FICSHC_VER_PATCH)
}

fn print_usage() {
    eprint_cstr("FicshScript Compiler (ficshc) ")
    eprint_version_num()
    eprint_cstr(" (native multi-target compiler)\n")
    eprint_cstr("Usage: ficshc [options] file1.fs [file2.fs ...]\n")
    eprint_cstr("  -o <path>                   Output binary path\n")
    eprint_cstr("  --target <triple>           x86_64-linux | x86_64-windows | x86_64-macos |\n")
    eprint_cstr("                              aarch64-linux | aarch64-android | aarch64-macos\n")
    eprint_cstr("  --shared                    Emit shared library (.so / .dylib) exporting @export fns\n")
    eprint_cstr("  --soname <name>             Set ELF DT_SONAME (default: output basename)\n")
    eprint_cstr("  --install-name <path>       Set Mach-O LC_ID_DYLIB (default: @loader_path/<name>)\n")
    eprint_cstr("  --sign-id <id>              Set Mach-O LC_CODE_SIGNATURE identifier\n")
    eprint_cstr("  --cpu=baseline              x86-64: SSE/SSE2/SSE3 (2008+); aarch64: ARMv8.0-A\n")
    eprint_cstr("  --cpu=x86-64-v2             x86-64 + SSSE3, SSE4.1, SSE4.2, POPCNT, CMPXCHG16B\n")
    eprint_cstr("  --cpu=x86-64-v3             x86-64 + AVX, AVX2, FMA, BMI1/BMI2, LZCNT, F16C\n")
    eprint_cstr("  --cpu=lse                   aarch64 + ARMv8.1-A LSE atomics (aliases: armv8.1-a, apple-m1)\n")
    eprint_cstr("  --cpu=native                Detect host CPU capabilities\n")
    eprint_cstr("  -O0 / -O1 / -O2 / -O3       Optimization level (default: -O2)\n")
    eprint_cstr("  -Os / -Oz                   Optimize for executable size\n")
    eprint_cstr("  --fast-math                 Allow relaxed floating-point transformations\n")
    eprint_cstr("  --single-threaded           Compile out allocator & verifier thread locks\n")
    eprint_cstr("  --memory=fast|strict|provenance|tsan|full|off   Runtime verification mode (default: fast)\n")
    eprint_cstr("  --no-mem-audit              Disable compile-time static alloc/free auditor\n")
    eprint_cstr("  --mem-warnings-as-errors    Promote static memory warnings to errors\n")
    eprint_cstr("  --mem-strict-static         Reject statically unprovable memory/race hazards\n")
    eprint_cstr("  --no-proof-elision          Force runtime checks even when statically proven safe\n")
    eprint_cstr("  --no-mem-warnings           Suppress non-fatal static memory warnings\n")
    eprint_cstr("  -Wno-mem-<cat>              Suppress category: leak|uaf|double-free|escape|null|oob|\n")
    eprint_cstr("                              concurrent|race|uninit|alloc-overflow|interior-free|\n")
    eprint_cstr("                              ptr-int-cast|indirect-call|alloc-mismatch|ffi|resource|lock|all\n")
    eprint_cstr("  -Wmem-unchecked-alloc       Warn when dereferencing @alloc/@realloc without null check\n")
    eprint_cstr("  --dump-ir[=pre|post|all]    Dump architecture-independent IR to stderr\n")
    eprint_cstr("  --dump-asm                  Dump per-function machine code bytes & sizes\n")
    eprint_cstr("  --time-passes               Print per-pass compilation timings\n")
    eprint_cstr("  --opt-report                Print optimization & register-allocation report\n")
    eprint_cstr("  -I <dir>                    Add module import search directory\n")
    eprint_cstr("  --version                   Print compiler version\n")
}

fn parse_target_triple(s: *u8) -> bool {
    if cstr_eq(s, "x86_64-linux") || cstr_eq(s, "linux") {
        g_target_arch = ARCH_X86_64; g_target_os = OS_LINUX; return true
    }
    if cstr_eq(s, "x86_64-windows") || cstr_eq(s, "windows") || cstr_eq(s, "win64") {
        g_target_arch = ARCH_X86_64; g_target_os = OS_WINDOWS; return true
    }
    if cstr_eq(s, "x86_64-macos") || cstr_eq(s, "macos-x64") {
        g_target_arch = ARCH_X86_64; g_target_os = OS_MACOS; return true
    }
    if cstr_eq(s, "aarch64-linux") || cstr_eq(s, "arm64-linux") {
        g_target_arch = ARCH_AARCH64; g_target_os = OS_LINUX; return true
    }
    if cstr_eq(s, "aarch64-android") || cstr_eq(s, "arm64-android") || cstr_eq(s, "android") {
        g_target_arch = ARCH_AARCH64; g_target_os = OS_ANDROID; return true
    }
    if cstr_eq(s, "aarch64-macos") || cstr_eq(s, "arm64-macos") || cstr_eq(s, "macos-arm64") {
        g_target_arch = ARCH_AARCH64; g_target_os = OS_MACOS; return true
    }
    return false
}

fn parse_cpu_profile(s: *u8) -> bool {
    g_cpu_apple_m1 = 0
    if cstr_eq(s, "baseline")   { g_cpu_profile = CPU_BASELINE; return true }
    if cstr_eq(s, "x86-64-v2")  { g_cpu_profile = CPU_V2;       return true }
    if cstr_eq(s, "x86-64-v3")  { g_cpu_profile = CPU_V3;       return true }
    if cstr_eq(s, "native")     { g_cpu_profile = CPU_NATIVE;   return true }
    if cstr_eq(s, "lse") || cstr_eq(s, "armv8.1-a") {
        g_cpu_profile = CPU_ARM_LSE; return true
    }
    if cstr_eq(s, "apple-m1") {
        g_cpu_profile = CPU_ARM_LSE; g_cpu_apple_m1 = 1; return true
    }
    if cstr_eq(s, "x86-64-v4") || cstr_eq(s, "avx512") {
        die_msg("x86-64-v4 / AVX-512 is reserved for future development")
    }
    return false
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
    eprint_cstr("  OvfTrap emit / prf-el  : "); eprint_i64(g_stat_ovf_emitted); eprint_cstr(" / "); eprint_i64(g_stat_prf_ovf); eprint_cstr("\n")
    eprint_cstr("  Proof-elide n/b/m/a/u/r: "); eprint_i64(g_stat_prf_null); eprint_cstr("/"); eprint_i64(g_stat_prf_bounds); eprint_cstr("/"); eprint_i64(g_stat_prf_memchk); eprint_cstr("/"); eprint_i64(g_stat_prf_alloc); eprint_cstr("/"); eprint_i64(g_stat_prf_uninit); eprint_cstr("/"); eprint_i64(g_stat_prf_race); eprint_cstr("\n")
    eprint_cstr("  RA GPR reg / spills    : "); eprint_i64(g_stat_gpr_assigned); eprint_cstr(" / "); eprint_i64(g_stat_gpr_spills); eprint_cstr("\n")
    eprint_cstr("  RA XMM reg / spills    : "); eprint_i64(g_stat_xmm_assigned); eprint_cstr(" / "); eprint_i64(g_stat_xmm_spills); eprint_cstr("\n")
    eprint_cstr("  RA coalesced moves     : "); eprint_i64(g_stat_coalesced); eprint_cstr("\n")
    eprint_cstr("  emitted .text bytes    : "); eprint_i64(g_code.len); eprint_cstr("\n")
}

fn add_inc_dir(dir: *u8) {
    if dir == null { return }
    var k: i64 = 0
    while k < g_inc_dir_cnt {
        if cstr_eq(g_inc_dirs[k], dir) { return }
        k += 1
    }
    if g_inc_dir_cnt >= g_inc_dir_cap {
        g_inc_dirs = mmap_grow_buf(g_inc_dirs as *u8, g_inc_dir_cap, sizeof(*u8), g_inc_dir_cnt + 1, &g_inc_dir_cap) as **u8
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

    g_target_arch = host_arch()
    g_target_os = host_default_os()
    g_emit_shared = 0
    g_soname = null as *u8
    g_sign_id = null as *u8
    g_cpu_profile = CPU_BASELINE
    g_cpu_apple_m1 = 0
    g_opt_level = 2
    g_opt_size = 0
    g_fast_math = 0
    g_single_threaded = 0
    g_mem_mode = 1
    g_mem_audit = 1
    g_mem_werror = 0
    g_mem_strict_static = 0
    g_mem_no_proof_elision = 0
    g_mem_no_warnings = 0
    g_mem_suppress_mask = 0
    g_mem_warn_unchecked = 0
    g_emit_debug = 1
    g_dump_ir = 0
    g_dump_asm = 0
    g_time_passes = 0
    g_opt_report = 0
    g_out_path = null as *u8
    g_inc_dir_cap = 32
    g_inc_dirs = mmap_alloc_buf(g_inc_dir_cap, sizeof(*u8)) as **u8
    g_inc_dir_cnt = 0
    stats_reset()

    var in_files_cap: i64 = 256
    var in_files = mmap_alloc_buf(in_files_cap, sizeof(*u8)) as **u8
    var in_cnt: i64 = 0

    var i: i64 = 1
    while i < argc {
        let arg = argv[i]
        if cstr_eq(arg, "-h") || cstr_eq(arg, "--help") {
            print_usage()
            return 0
        }
        if cstr_eq(arg, "-V") || cstr_eq(arg, "--version") {
            eprint_cstr("ficshc ")
            eprint_version_num()
            eprint_cstr(" (native ")
            if host_arch() == ARCH_AARCH64 { eprint_cstr("aarch64") } else { eprint_cstr("x86_64") }
            eprint_cstr("-")
            let hos = host_default_os()
            if hos == OS_WINDOWS      { eprint_cstr("windows") }
            else if hos == OS_MACOS   { eprint_cstr("macos") }
            else if hos == OS_ANDROID { eprint_cstr("android") }
            else                      { eprint_cstr("linux") }
            eprint_cstr("; default --cpu=baseline --memory=fast)\n")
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
            add_inc_dir(argv[i])
            i += 1
            continue
        }
        if cstr_eq(arg, "--shared") {
            g_emit_shared = 1; i += 1; continue
        }
        if cstr_eq(arg, "--soname") || cstr_eq(arg, "--install-name") {
            i += 1
            if i >= argc { die_msg("missing name after --soname / --install-name") }
            g_soname = argv[i]; i += 1; continue
        }
        if cstr_eq(arg, "--sign-id") {
            i += 1
            if i >= argc { die_msg("missing identifier after --sign-id") }
            g_sign_id = argv[i]; i += 1; continue
        }
        if cstr_len(arg) > 9 && str_eq(arg, 9, "--target=", 9) {
            if !parse_target_triple(arg + 9) {
                die_msg("unknown target triple (expected x86_64-linux|x86_64-windows|x86_64-macos|aarch64-linux|aarch64-android|aarch64-macos)")
            }
            i += 1; continue
        }
        if cstr_eq(arg, "--target") {
            i += 1
            if i >= argc { die_msg("missing target after --target") }
            if !parse_target_triple(argv[i]) {
                die_msg("unknown target triple (expected x86_64-linux|x86_64-windows|x86_64-macos|aarch64-linux|aarch64-android|aarch64-macos)")
            }
            i += 1; continue
        }
        if cstr_len(arg) > 6 && str_eq(arg, 6, "--cpu=", 6) {
            if !parse_cpu_profile(arg + 6) {
                die_msg("unknown --cpu profile (expected baseline, x86-64-v2, x86-64-v3, lse, armv8.1-a, apple-m1, or native)")
            }
            i += 1; continue
        }
        if cstr_eq(arg, "--cpu") {
            i += 1
            if i >= argc { die_msg("missing profile after --cpu") }
            if !parse_cpu_profile(argv[i]) {
                die_msg("unknown --cpu profile (expected baseline, x86-64-v2, x86-64-v3, lse, armv8.1-a, apple-m1, or native)")
            }
            i += 1; continue
        }
        if cstr_eq(arg, "--memory=off")        { g_mem_mode = 0; i += 1; continue }
        if cstr_eq(arg, "--memory=fast")       { g_mem_mode = 1; i += 1; continue }
        if cstr_eq(arg, "--memory=strict")     { g_mem_mode = 2; i += 1; continue }
        if cstr_eq(arg, "--memory=provenance") { g_mem_mode = 3; i += 1; continue }
        if cstr_eq(arg, "--memory=tsan")       { g_mem_mode = 4; i += 1; continue }
        if cstr_eq(arg, "--memory=full")       { g_mem_mode = 5; i += 1; continue }
        if cstr_eq(arg, "--no-mem-audit")      { g_mem_audit = 0; i += 1; continue }
        if cstr_eq(arg, "--mem-warnings-as-errors") { g_mem_werror = 1; i += 1; continue }
        if cstr_eq(arg, "--mem-strict-static") { g_mem_strict_static = 1; i += 1; continue }
        if cstr_eq(arg, "--no-proof-elision")  { g_mem_no_proof_elision = 1; i += 1; continue }
        if cstr_eq(arg, "--no-mem-warnings")   { g_mem_no_warnings = 1; i += 1; continue }
        if cstr_eq(arg, "-Wmem-unchecked-alloc") { g_mem_warn_unchecked = 1; i += 1; continue }
        if cstr_eq(arg, "-Wno-mem-leak")       { g_mem_suppress_mask = g_mem_suppress_mask | MA_CAT_LEAK; i += 1; continue }
        if cstr_eq(arg, "-Wno-mem-uaf")        { g_mem_suppress_mask = g_mem_suppress_mask | MA_CAT_UAF; i += 1; continue }
        if cstr_eq(arg, "-Wno-mem-double-free") { g_mem_suppress_mask = g_mem_suppress_mask | MA_CAT_DFREE; i += 1; continue }
        if cstr_eq(arg, "-Wno-mem-escape")     { g_mem_suppress_mask = g_mem_suppress_mask | MA_CAT_ESCAPE; i += 1; continue }
        if cstr_eq(arg, "-Wno-mem-null")       { g_mem_suppress_mask = g_mem_suppress_mask | MA_CAT_NULL; i += 1; continue }
        if cstr_eq(arg, "-Wno-mem-oob")        { g_mem_suppress_mask = g_mem_suppress_mask | MA_CAT_OOB; i += 1; continue }
        if cstr_eq(arg, "-Wno-mem-unchecked-alloc") { g_mem_suppress_mask = g_mem_suppress_mask | MA_CAT_UNCHECKED; i += 1; continue }
        if cstr_eq(arg, "-Wno-mem-concurrent") { g_mem_suppress_mask = g_mem_suppress_mask | MA_CAT_CONCURRENT; i += 1; continue }
        if cstr_eq(arg, "-Wno-mem-race")       { g_mem_suppress_mask = g_mem_suppress_mask | MA_CAT_RACE; i += 1; continue }
        if cstr_eq(arg, "-Wno-mem-uninit")     { g_mem_suppress_mask = g_mem_suppress_mask | MA_CAT_UNINIT; i += 1; continue }
        if cstr_eq(arg, "-Wno-mem-alloc-overflow") { g_mem_suppress_mask = g_mem_suppress_mask | MA_CAT_ALLOC_OVF; i += 1; continue }
        if cstr_eq(arg, "-Wno-mem-interior-free") { g_mem_suppress_mask = g_mem_suppress_mask | MA_CAT_INTERIOR; i += 1; continue }
        if cstr_eq(arg, "-Wno-mem-ptr-int-cast") { g_mem_suppress_mask = g_mem_suppress_mask | MA_CAT_PTR_INT; i += 1; continue }
        if cstr_eq(arg, "-Wno-mem-indirect-call") { g_mem_suppress_mask = g_mem_suppress_mask | MA_CAT_INDIRECT; i += 1; continue }
        if cstr_eq(arg, "-Wno-mem-alloc-mismatch") { g_mem_suppress_mask = g_mem_suppress_mask | MA_CAT_MISMATCH; i += 1; continue }
        if cstr_eq(arg, "-Wno-mem-ffi")        { g_mem_suppress_mask = g_mem_suppress_mask | MA_CAT_FFI; i += 1; continue }
        if cstr_eq(arg, "-Wno-mem-resource")   { g_mem_suppress_mask = g_mem_suppress_mask | MA_CAT_RESOURCE; i += 1; continue }
        if cstr_eq(arg, "-Wno-mem-lock")       { g_mem_suppress_mask = g_mem_suppress_mask | MA_CAT_LOCK; i += 1; continue }
        if cstr_eq(arg, "-Wno-mem-all")        { g_mem_suppress_mask = g_mem_suppress_mask | MA_CAT_ALL | MA_SUPPRESS_WARN; i += 1; continue }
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

        if in_cnt >= in_files_cap {
            in_files = mmap_grow_buf(in_files as *u8, in_files_cap, sizeof(*u8), in_cnt + 1, &in_files_cap) as **u8
        }
        in_files[in_cnt] = arg
        in_cnt += 1
        i += 1
    }

    if in_cnt == 0 {
        print_usage()
        return 1
    }
    add_default_inc_dirs(in_files[0])
    cpu_init_profile()
    if g_out_path == null {
        if g_target_os == OS_WINDOWS {
            g_out_path = "a.exe"
        } else if g_emit_shared != 0 && g_target_os == OS_MACOS {
            g_out_path = "libout.dylib"
        } else if g_emit_shared != 0 {
            g_out_path = "libout.so"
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

    // 5. Target-Specific Register Allocation & Native Machine Code Generation
    if g_target_arch == ARCH_AARCH64 {
        codegen_program_arm64()
    } else {
        codegen_program_x64()
    }
    if g_time_passes != 0 { t7 = sys_clock_ns() }

    if g_dump_asm != 0 { asm_dump_program() }

    // 6. Emit final native executable or shared library
    if g_target_os == OS_WINDOWS {
        emit_pe64(g_out_path)
    } else if g_target_os == OS_MACOS {
        emit_macho64(g_out_path)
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
        eprint_cstr("  codegen      : "); eprint_ms(t7 - t6); eprint_cstr("\n")
        eprint_cstr("  emit binary  : "); eprint_ms(t8 - t7); eprint_cstr("\n")
        eprint_cstr("  TOTAL        : "); eprint_ms(t8 - t0); eprint_cstr("\n")
    }
    if g_opt_report != 0 { print_opt_report() }
    return 0
}
