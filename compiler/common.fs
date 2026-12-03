// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// FicshScript Compiler (ficshc) - Core Runtime, Buffers, Arena & Diagnostics
// Compiler Versioning Schema: YY.MAJOR.MINOR.PATCH
//   YY    : 2-digit year (e.g. 26 = 2026)
//   MAJOR : Major version indicator
//   MINOR : Minor version
//   PATCH : Fixes / small changes
// Release 26.1.0.0 is the final release built via the from-scratch hex-zero
// bootstrap chain; subsequent releases compile from the previous release.

const FICSHC_VER_YEAR  = 26
const FICSHC_VER_MAJOR = 1
const FICSHC_VER_MINOR = 2
const FICSHC_VER_PATCH = 1

// Orthogonal target architecture & operating system identifiers
const ARCH_X86_64  = 0
const ARCH_AARCH64 = 1

const OS_LINUX   = 0
const OS_WINDOWS = 1
const OS_MACOS   = 2
const OS_ANDROID = 3

// Standardized CPU Profiles (capability-based, never manufacturing-date-based)
const CPU_BASELINE = 0   // x86-64: SSE/SSE2/SSE3 (2008+); AArch64: strict ARMv8.0-A (LL/SC + Cortex-A53 errata)
const CPU_V2       = 1   // x86-64-v2 (+ SSSE3, SSE4.1, SSE4.2, POPCNT, CMPXCHG16B, LAHF_SAHF)
const CPU_V3       = 2   // x86-64-v3 (+ AVX, AVX2, FMA, BMI1, BMI2, LZCNT, MOVBE, F16C)
const CPU_NATIVE   = 3   // Host native hardware detection
const CPU_ARM_LSE  = 4   // AArch64 + LSE atomics (--cpu=lse / armv8.1-a / apple-m1)

// Disjoint 64-bit CPU Feature Bitmask: bits 0..31 = x86-64, bits 32..63 = AArch64
const CPU_FEAT_SSE        = 1 << 0
const CPU_FEAT_SSE2       = 1 << 1
const CPU_FEAT_SSE3       = 1 << 2
const CPU_FEAT_SSSE3      = 1 << 3
const CPU_FEAT_SSE4_1     = 1 << 4
const CPU_FEAT_SSE4_2     = 1 << 5
const CPU_FEAT_POPCNT     = 1 << 6
const CPU_FEAT_CMPXCHG16B = 1 << 7
const CPU_FEAT_LAHF_SAHF  = 1 << 8
const CPU_FEAT_AVX        = 1 << 9
const CPU_FEAT_AVX2       = 1 << 10
const CPU_FEAT_FMA        = 1 << 11
const CPU_FEAT_BMI1       = 1 << 12
const CPU_FEAT_BMI2       = 1 << 13
const CPU_FEAT_LZCNT      = 1 << 14
const CPU_FEAT_MOVBE      = 1 << 15
const CPU_FEAT_F16C       = 1 << 16

const ARM_FEAT_LSE        = 0x100000000 // bit 32: ARMv8.1-A LSE atomics (cas*/swp*/ldadd*)

const CPU_MASK_BASELINE = CPU_FEAT_SSE | CPU_FEAT_SSE2 | CPU_FEAT_SSE3
const CPU_MASK_V2 = CPU_MASK_BASELINE | CPU_FEAT_SSSE3 | CPU_FEAT_SSE4_1 | CPU_FEAT_SSE4_2 | CPU_FEAT_POPCNT | CPU_FEAT_CMPXCHG16B | CPU_FEAT_LAHF_SAHF
const CPU_MASK_V3 = CPU_MASK_V2 | CPU_FEAT_AVX | CPU_FEAT_AVX2 | CPU_FEAT_FMA | CPU_FEAT_BMI1 | CPU_FEAT_BMI2 | CPU_FEAT_LZCNT | CPU_FEAT_MOVBE | CPU_FEAT_F16C

const O_RDONLY = 0
const O_WRONLY_CREAT_TRUNC = 0x241

const MODE_EXEC = 0x1ED   // 0755
const MODE_FILE = 0x1A4   // 0644

const PROT_RW = 3
const MAP_PRIV_ANON = 0x22

// Memory ordering constants (match docs/concurrency.md & std/sync.fs)
const ATOMIC_RELAXED = 0
const ATOMIC_ACQUIRE = 1
const ATOMIC_RELEASE = 2
const ATOMIC_ACQ_REL = 3
const ATOMIC_SEQ_CST = 4

// Static memory auditor diagnostic category bitmask (for @allow(...) & -Wno-mem-*)
const MA_CAT_LEAK       = 1 << 0
const MA_CAT_UAF        = 1 << 1
const MA_CAT_DFREE      = 1 << 2
const MA_CAT_ESCAPE     = 1 << 3
const MA_CAT_NULL       = 1 << 4
const MA_CAT_OOB        = 1 << 5
const MA_CAT_UNCHECKED  = 1 << 6
const MA_CAT_CONCURRENT = 1 << 7
const MA_CAT_RACE       = 1 << 8
const MA_CAT_UNINIT     = 1 << 9
const MA_CAT_ALLOC_OVF  = 1 << 10
const MA_CAT_INTERIOR   = 1 << 11
const MA_CAT_PTR_INT    = 1 << 12
const MA_CAT_INDIRECT   = 1 << 13
const MA_CAT_MISMATCH   = 1 << 14
const MA_CAT_FFI        = 1 << 15
const MA_SUPPRESS_WARN  = 1 << 16
const MA_CAT_RESOURCE   = 1 << 17
const MA_CAT_LOCK       = 1 << 18
const MA_CAT_ALL        = 0x6FFFF

// Proof-Carrying IR Certificate bitflags (stamped by mem_audit.fs, consumed by mem_rt.fs & ir_opt.fs)
const PRF_NONE            = 0
const PRF_NONNULL         = 1 << 0
const PRF_LIVE            = 1 << 1
const PRF_INBOUNDS        = 1 << 2
const PRF_SAME_OBJ        = 1 << 3
const PRF_INIT            = 1 << 4
const PRF_THREAD_LOCAL    = 1 << 5
const PRF_NO_OVERFLOW     = 1 << 6
const PRF_EXACT_BASE      = 1 << 7
const PRF_DOMAIN_MATCH    = 1 << 8
const PRF_LOCAL_LIFECYCLE = 1 << 9
const PRF_RES_BALANCED    = 1 << 10
const PRF_CFI_KNOWN       = 1 << 11
const PRF_ALLOC_FULL_INIT = 1 << 12

// Function / Extern memory-contract bitflags (alloc_flags)
const MF_ZEROED          = 1 << 0
const MF_REGION_INIT     = 1 << 1
const MF_REGION_ALLOC    = 1 << 2
const MF_REGION_RESET    = 1 << 3
const MF_REGION_DESTROY  = 1 << 4
const MF_RES_ACQUIRE     = 1 << 5
const MF_RES_RELEASE     = 1 << 6
const MF_RES_USE         = 1 << 7
const MF_LOCK_ACQ        = 1 << 8
const MF_LOCK_TRY        = 1 << 9
const MF_LOCK_REL        = 1 << 10
const MF_THREAD_SPAWN    = 1 << 11
const MF_THREAD_JOIN     = 1 << 12
const MF_THREAD_DETACH   = 1 << 13
const MF_RWLOCK_RD       = 1 << 14
const MF_RWLOCK_WR       = 1 << 15

// --- Global Compiler Options ---
var g_target_arch: i64 = 0    // ARCH_X86_64 or ARCH_AARCH64
var g_target_os: i64 = 0      // OS_LINUX, OS_WINDOWS, OS_MACOS, OS_ANDROID
var g_emit_shared: i64 = 0    // 0=executable, 1=--shared (.so / .dylib)
var g_soname: *u8 = 0         // optional --soname / --install-name override
var g_sign_id: *u8 = 0        // optional --sign-id override (default constant for reproducibility)
var g_cpu_profile: i64 = 0    // CPU_BASELINE, CPU_V2, CPU_V3, CPU_NATIVE, CPU_ARM_LSE
var g_cpu_apple_m1: i64 = 0   // 1 if --cpu=apple-m1 (uses isb spin-wait hint)
var g_cpu_feats: u64 = 0      // Active target ISA capability bitmask
var g_opt_level: i64 = 2      // 0=-O0, 1=-O1, 2=-O2 (default), 3=-O3
var g_opt_size: i64 = 0       // 0=normal, 1=-Os, 2=-Oz
var g_fast_math: i64 = 0      // 0=strict IEEE-754 (default), 1=--fast-math
var g_single_threaded: i64 = 0 // 0=MT-safe runtime (default), 1=--single-threaded (locks compiled out)
var g_mem_mode: i64 = 1       // 0=off, 1=fast (default), 2=strict, 3=provenance, 4=tsan, 5=full
var g_mem_audit: i64 = 1      // 1=static alloc/free audit enabled, 0=--no-mem-audit
var g_mem_werror: i64 = 0     // 1=--mem-warnings-as-errors
var g_mem_strict_static: i64 = 0 // 1=--mem-strict-static (promote unprovable hazards to errors)
var g_mem_no_proof_elision: i64 = 0 // 1=--no-proof-elision (force runtime checks even when statically proven)
var g_mem_no_warnings: i64 = 0 // 1=--no-mem-warnings
var g_mem_suppress_mask: i64 = 0 // bitmask of MA_CAT_* suppressed via CLI
var g_mem_warn_unchecked: i64 = 0 // 1=-Wmem-unchecked-alloc
var g_emit_debug: i64 = 1     // 1=emit .symtab/.strtab (ELF) & COFF symbols (PE)
var g_dump_ir: i64 = 0        // 0=off, 1=post-opt, 2=pre-opt, 3=both
var g_dump_asm: i64 = 0       // 1=--dump-asm
var g_time_passes: i64 = 0    // 1=--time-passes
var g_opt_report: i64 = 0     // 1=--opt-report
var g_out_path: *u8 = 0
var g_inc_dirs: **u8 = 0
var g_inc_dir_cap: i64 = 0
var g_inc_dir_cnt: i64 = 0

// --- Compiler Optimization & Diagnostic Statistics ---
var g_stat_ir_pre: i64 = 0
var g_stat_ir_post: i64 = 0
var g_stat_mem2reg: i64 = 0
var g_stat_const_fold: i64 = 0
var g_stat_cse: i64 = 0
var g_stat_copy_prop: i64 = 0
var g_stat_dce: i64 = 0
var g_stat_inline: i64 = 0
var g_stat_addr_fold: i64 = 0
var g_stat_null_emitted: i64 = 0
var g_stat_null_elim: i64 = 0
var g_stat_null_hoist: i64 = 0
var g_stat_bounds_emitted: i64 = 0
var g_stat_bounds_elim: i64 = 0
var g_stat_bounds_hoist: i64 = 0
var g_stat_memchk_emitted: i64 = 0
var g_stat_memchk_comb: i64 = 0
var g_stat_prf_null: i64 = 0
var g_stat_prf_bounds: i64 = 0
var g_stat_prf_memchk: i64 = 0
var g_stat_prf_alloc: i64 = 0
var g_stat_prf_ovf: i64 = 0
var g_stat_prf_uninit: i64 = 0
var g_stat_prf_race: i64 = 0
var g_stat_prf_cfi: i64 = 0
var g_stat_ovf_emitted: i64 = 0
var g_stat_licm: i64 = 0
var g_stat_div_lower: i64 = 0
var g_stat_unroll: i64 = 0
var g_stat_autovec: i64 = 0
var g_stat_gpr_assigned: i64 = 0
var g_stat_gpr_spills: i64 = 0
var g_stat_xmm_assigned: i64 = 0
var g_stat_xmm_spills: i64 = 0
var g_stat_coalesced: i64 = 0

fn stats_reset() {
    g_stat_ir_pre = 0; g_stat_ir_post = 0; g_stat_mem2reg = 0
    g_stat_const_fold = 0; g_stat_cse = 0; g_stat_copy_prop = 0
    g_stat_dce = 0; g_stat_inline = 0; g_stat_addr_fold = 0
    g_stat_null_emitted = 0; g_stat_null_elim = 0; g_stat_null_hoist = 0
    g_stat_bounds_emitted = 0; g_stat_bounds_elim = 0; g_stat_bounds_hoist = 0
    g_stat_memchk_emitted = 0; g_stat_memchk_comb = 0
    g_stat_prf_null = 0; g_stat_prf_bounds = 0; g_stat_prf_memchk = 0
    g_stat_prf_alloc = 0; g_stat_prf_ovf = 0; g_stat_prf_uninit = 0
    g_stat_prf_race = 0; g_stat_prf_cfi = 0; g_stat_ovf_emitted = 0
    g_stat_licm = 0; g_stat_div_lower = 0; g_stat_unroll = 0; g_stat_autovec = 0
    g_stat_gpr_assigned = 0; g_stat_gpr_spills = 0
    g_stat_xmm_assigned = 0; g_stat_xmm_spills = 0; g_stat_coalesced = 0
}

fn cpu_has(feat: i64) -> bool {
    return (g_cpu_feats & (feat as u64)) != 0
}

fn target_has_fma() -> bool {
    if g_target_arch == ARCH_AARCH64 { return true }
    return cpu_has(CPU_FEAT_FMA)
}

fn target_has_vec256() -> bool {
    return g_target_arch == ARCH_X86_64 && cpu_has(CPU_FEAT_AVX2)
}

fn cpu_init_profile() {
    if g_target_arch == ARCH_AARCH64 {
        if g_cpu_profile == CPU_V2 || g_cpu_profile == CPU_V3 {
            die_msg("x86-64 CPU profile (--cpu=x86-64-v2/v3) cannot be used with an aarch64 target")
        }
        if g_cpu_profile == CPU_NATIVE {
            if host_arch() != ARCH_AARCH64 {
                die_msg("--cpu=native cannot be used when cross-compiling from x86_64 to aarch64")
            }
            g_cpu_feats = host_detect_cpu_native()
        } else if g_cpu_profile == CPU_ARM_LSE {
            g_cpu_feats = ARM_FEAT_LSE as u64
        } else {
            g_cpu_feats = 0 as u64 // strict ARMv8.0-A baseline (FP + NEON + LL/SC + Cortex-A53 errata)
        }
        return
    }
    // ARCH_X86_64
    if g_cpu_profile == CPU_ARM_LSE {
        die_msg("AArch64 CPU profile (--cpu=lse/armv8.1-a/apple-m1) cannot be used with an x86_64 target")
    }
    if g_cpu_profile == CPU_V2 {
        g_cpu_feats = CPU_MASK_V2 as u64
    } else if g_cpu_profile == CPU_V3 {
        g_cpu_feats = CPU_MASK_V3 as u64
    } else if g_cpu_profile == CPU_NATIVE {
        if host_arch() != ARCH_X86_64 {
            die_msg("--cpu=native cannot be used when cross-compiling from aarch64 to x86_64")
        }
        g_cpu_feats = host_detect_cpu_native()
    } else {
        g_cpu_feats = CPU_MASK_BASELINE as u64
    }
}

// --- Host CLI Arguments (populated by host_linux.fs / host_win64.fs) ---
var g_argc: i64 = 0
var g_argv: **u8 = 0

// --- Chunked Growable Bump Arena (via sys_mmap; scales without fixed cap) ---
var g_arena_base: *u8 = 0
var g_arena_pos: i64 = 0
var g_arena_cap: i64 = 0
var g_arena_chunk_sz: i64 = 0

fn eprint_ms(ns: i64) {
    var v = ns
    if v < 0 { v = 0 }
    let us = v / 1000
    let ms_whole = us / 1000
    let ms_frac = (us % 1000) / 10
    eprint_i64(ms_whole)
    eprint_cstr(".")
    if ms_frac < 10 { eprint_cstr("0") }
    eprint_i64(ms_frac)
    eprint_cstr(" ms")
}

fn arena_init() {
    g_arena_chunk_sz = 32 * 1024 * 1024
    g_arena_cap = g_arena_chunk_sz
    g_arena_base = sys_mmap(g_arena_cap)
    g_arena_pos = 0
}

fn arena_alloc(size: i64) -> *u8 {
    var sz = size
    if sz <= 0 { sz = 16 }
    // 16-byte aligned bump allocation
    var pos = (g_arena_pos + 15) & (~15)
    if pos + sz > g_arena_cap {
        // Large single allocation gets a dedicated mapping so current chunk isn't wasted
        if sz > g_arena_chunk_sz / 2 {
            return sys_mmap(align_up(sz, 65536))
        }
        if g_arena_chunk_sz < 256 * 1024 * 1024 {
            g_arena_chunk_sz = g_arena_chunk_sz * 2
        }
        var ncap = g_arena_chunk_sz
        if sz > ncap { ncap = align_up(sz, 65536) }
        g_arena_base = sys_mmap(ncap)
        g_arena_cap = ncap
        g_arena_pos = 0
        pos = 0
    }
    let ptr = g_arena_base + pos
    g_arena_pos = pos + sz
    return ptr
}

// Allocate an mmap-backed typed buffer of `cap` elements of `elem_sz` bytes (page-rounded, zero-filled).
fn mmap_alloc_buf(cap: i64, elem_sz: i64) -> *u8 {
    return sys_mmap(align_up(cap * elem_sz, 4096))
}

// Grow an mmap-backed typed buffer to at least min_cap elements, unmapping the old backing buffer.
fn mmap_grow_buf(old_ptr: *u8, old_cap: i64, elem_sz: i64, min_cap: i64, out_cap: *i64) -> *u8 {
    var ncap = old_cap
    if ncap < 16 { ncap = 16 }
    while ncap < min_cap { ncap = ncap * 2 }
    let old_bytes = align_up(old_cap * elem_sz, 4096)
    let new_bytes = align_up(ncap * elem_sz, 4096)
    let np = sys_mmap(new_bytes)
    if old_ptr != null && old_cap > 0 {
        mem_copy(np, old_ptr, old_cap * elem_sz)
        sys_munmap(old_ptr, old_bytes)
    }
    out_cap[0] = ncap
    return np
}

fn mem_zero(dst: *u8, len: i64) {
    let wlen = len & (-8)
    let wd = dst as *u64
    var wi: i64 = 0
    let wcnt = wlen >> 3
    while wi < wcnt {
        wd[wi] = 0 as u64
        wi += 1
    }
    var i = wlen
    while i < len {
        dst[i] = 0 as u8
        i += 1
    }
}

fn mem_copy(dst: *u8, src: *u8, len: i64) {
    let wlen = len & (-8)
    let wd = dst as *u64
    let ws = src as *u64
    var wi: i64 = 0
    let wcnt = wlen >> 3
    while wi < wcnt {
        wd[wi] = ws[wi]
        wi += 1
    }
    var i = wlen
    while i < len {
        dst[i] = src[i]
        i += 1
    }
}

fn cstr_len(s: *u8) -> i64 {
    var n: i64 = 0
    while s[n] != 0 {
        n += 1
    }
    return n
}

fn str_eq(a: *u8, alen: i64, b: *u8, blen: i64) -> bool {
    if alen != blen {
        return false
    }
    var i: i64 = 0
    while i < alen {
        if a[i] != b[i] {
            return false
        }
        i += 1
    }
    return true
}

fn str_eq_cstr(a: *u8, alen: i64, cstr: *u8) -> bool {
    return str_eq(a, alen, cstr, cstr_len(cstr))
}

fn cstr_eq(a: *u8, b: *u8) -> bool {
    return str_eq(a, cstr_len(a), b, cstr_len(b))
}

fn str_dup_cstr(p: *u8, len: i64) -> *u8 {
    let out = arena_alloc(len + 1)
    mem_copy(out, p, len)
    out[len] = 0 as u8
    return out
}

fn fnv1a(p: *u8, len: i64) -> u64 {
    var h: u64 = 0xcbf29ce484222325 as u64
    let prime: u64 = 0x00000100000001b3 as u64
    var i: i64 = 0
    while i < len {
        h = h ^ (p[i] as u64)
        h = h * prime
        i += 1
    }
    return h
}

fn fnv1a_cstr(s: *u8) -> u64 {
    return fnv1a(s, cstr_len(s))
}

fn write_all(fd: i64, ptr: *u8, len: i64) {
    var off: i64 = 0
    while off < len {
        let n = sys_write(fd, ptr + off, len - off)
        if n <= 0 {
            break
        }
        off += n
    }
}

fn print_str(p: *u8, len: i64) {
    write_all(1, p, len)
}

fn print_cstr(s: *u8) {
    write_all(1, s, cstr_len(s))
}

fn eprint_str(p: *u8, len: i64) {
    write_all(2, p, len)
}

fn eprint_cstr(s: *u8) {
    write_all(2, s, cstr_len(s))
}

fn eprint_i64(v: i64) {
    var tmp: [32]u8
    if v == 0 {
        eprint_cstr("0")
        return
    }
    var u: u64 = v as u64
    if v < 0 {
        eprint_cstr("-")
        u = (0 as u64) - (v as u64)
    }
    var idx: i64 = 31
    while u > (0 as u64) {
        tmp[idx] = (((u % (10 as u64)) as i64) + 48) as u8
        u = u / (10 as u64)
        idx -= 1
    }
    eprint_str(&tmp[idx + 1], 31 - idx)
}

fn die_msg(msg: *u8) {
    eprint_cstr("ficshc error: ")
    eprint_cstr(msg)
    eprint_cstr("\n")
    sys_exit(1)
}

fn die_at(file: *u8, line: i64, msg: *u8) {
    eprint_cstr("ficshc error [")
    if file != null {
        eprint_cstr(file)
    } else {
        eprint_cstr("<input>")
    }
    eprint_cstr(":")
    eprint_i64(line)
    eprint_cstr("]: ")
    eprint_cstr(msg)
    eprint_cstr("\n")
    sys_exit(1)
}

fn die_at_tok_text(file: *u8, line: i64, msg: *u8, txt: *u8, tlen: i64) {
    eprint_cstr("ficshc error [")
    if file != null {
        eprint_cstr(file)
    } else {
        eprint_cstr("<input>")
    }
    eprint_cstr(":")
    eprint_i64(line)
    eprint_cstr("]: ")
    eprint_cstr(msg)
    if tlen > 0 && txt != null {
        eprint_cstr(" (near '")
        eprint_str(txt, tlen)
        eprint_cstr("')")
    }
    eprint_cstr("\n")
    sys_exit(1)
}

// --- Dynamic Byte Buffer (for machine code, rodata, ELF64, PE32+) ---
struct Buf {
    data: *u8,
    len: i64,
    cap: i64,
}

fn buf_init(b: *Buf, cap: i64) {
    b.data = sys_mmap(cap)
    b.len = 0
    b.cap = cap
}

fn buf_reserve(b: *Buf, extra: i64) {
    if b.len + extra <= b.cap {
        return
    }
    let old_data = b.data
    let old_cap = b.cap
    var ncap = old_cap * 2
    if ncap < b.len + extra {
        ncap = b.len + extra + 4096
    }
    let ndata = sys_mmap(ncap)
    mem_copy(ndata, old_data, b.len)
    sys_munmap(old_data, old_cap)
    b.data = ndata
    b.cap = ncap
}

fn buf_u8(b: *Buf, v: i64) {
    buf_reserve(b, 1)
    b.data[b.len] = (v & 0xFF) as u8
    b.len += 1
}

fn buf_u16(b: *Buf, v: i64) {
    buf_reserve(b, 2)
    b.data[b.len]     = (v & 0xFF) as u8
    b.data[b.len + 1] = ((v >> 8) & 0xFF) as u8
    b.len += 2
}

fn buf_u32(b: *Buf, v: i64) {
    buf_reserve(b, 4)
    let p = (b.data + b.len) as *u32
    p[0] = (v & 0xFFFFFFFF) as u32
    b.len += 4
}

fn buf_u64(b: *Buf, v: i64) {
    buf_reserve(b, 8)
    let p = (b.data + b.len) as *i64
    p[0] = v
    b.len += 8
}

fn buf_bytes(b: *Buf, src: *u8, len: i64) {
    buf_reserve(b, len)
    mem_copy(b.data + b.len, src, len)
    b.len += len
}

fn buf_cstr(b: *Buf, s: *u8) {
    let n = cstr_len(s)
    buf_bytes(b, s, n + 1)
}

fn buf_zeros(b: *Buf, count: i64) {
    buf_reserve(b, count)
    mem_zero(b.data + b.len, count)
    b.len += count
}

fn buf_align(b: *Buf, align: i64) {
    let rem = b.len % align
    if rem != 0 {
        buf_zeros(b, align - rem)
    }
}

fn buf_patch16(b: *Buf, off: i64, v: i64) {
    b.data[off]     = (v & 0xFF) as u8
    b.data[off + 1] = ((v >> 8) & 0xFF) as u8
}

fn buf_patch32(b: *Buf, off: i64, v: i64) {
    let p = (b.data + off) as *u32
    p[0] = (v & 0xFFFFFFFF) as u32
}

fn buf_patch64(b: *Buf, off: i64, v: i64) {
    let p = (b.data + off) as *i64
    p[0] = v
}

fn align_up(v: i64, a: i64) -> i64 {
    if a <= 1 {
        return v
    }
    if (a & (a - 1)) == 0 {
        return (v + a - 1) & (-a)
    }
    return ((v + a - 1) / a) * a
}

// --- File Helpers ---
fn read_file_into(path: *u8, out_len: *i64) -> *u8 {
    let fd = sys_open(path, O_RDONLY, 0)
    if fd < 0 {
        return null as *u8
    }
    var cap: i64 = 256 * 1024
    var buf = sys_mmap(cap)
    var total: i64 = 0
    while true {
        if total + 65536 > cap {
            let ncap = cap * 2
            let nbuf = sys_mmap(ncap)
            mem_copy(nbuf, buf, total)
            sys_munmap(buf, cap)
            buf = nbuf
            cap = ncap
        }
        let n = sys_read(fd, buf + total, 65536)
        if n <= 0 {
            break
        }
        total += n
    }
    sys_close(fd)
    buf[total] = 0 as u8
    out_len[0] = total
    return buf
}

fn write_file_buf(path: *u8, b: *Buf, mode: i64) {
    let fd = sys_open(path, O_WRONLY_CREAT_TRUNC, mode)
    if fd < 0 {
        eprint_cstr("ficshc error: cannot write output file: ")
        eprint_cstr(path)
        eprint_cstr("\n")
        sys_exit(1)
    }
    write_all(fd, b.data, b.len)
    sys_close(fd)
}
