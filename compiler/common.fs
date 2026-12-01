// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// FicshScript Compiler (ficshc) — Core Runtime, Buffers, Arena & Diagnostics
// =============================================================================
// Written 100% in FicshScript. Compiles with fs1 (stage0) AND with itself!
// =============================================================================

const TARGET_LINUX   = 0
const TARGET_WINDOWS = 1

// Standardized x86-64 CPU Profiles (2008+ baseline cutoff)
const CPU_BASELINE = 0   // x86-64 + SSE + SSE2 + SSE3 (default)
const CPU_V2       = 1   // x86-64-v2 (+ SSSE3, SSE4.1, SSE4.2, POPCNT, CMPXCHG16B, LAHF_SAHF)
const CPU_V3       = 2   // x86-64-v3 (+ AVX, AVX2, FMA, BMI1, BMI2, LZCNT, MOVBE, F16C)
const CPU_NATIVE   = 3   // Host CPUID + OS XGETBV state detection

// CPU Feature Bitmask (capability-based, never manufacturing-date-based)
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

// --- Global Compiler Options ---
var g_target: i64 = 0         // TARGET_LINUX or TARGET_WINDOWS
var g_cpu_profile: i64 = 0    // CPU_BASELINE (default), CPU_V2, CPU_V3, CPU_NATIVE
var g_cpu_feats: u64 = 0      // Active target ISA capability bitmask
var g_opt_level: i64 = 2      // 0=-O0, 1=-O1, 2=-O2 (default), 3=-O3
var g_opt_size: i64 = 0       // 0=normal, 1=-Os, 2=-Oz
var g_fast_math: i64 = 0      // 0=strict IEEE-754 (default), 1=--fast-math
var g_single_threaded: i64 = 0 // 0=MT-safe runtime (default), 1=--single-threaded (locks compiled out)
var g_mem_mode: i64 = 1       // 0=off, 1=fast (default), 2=strict, 3=provenance
var g_mem_audit: i64 = 1      // 1=static alloc/free audit enabled, 0=--no-mem-audit
var g_mem_werror: i64 = 0     // 1=--mem-warnings-as-errors
var g_emit_debug: i64 = 1     // 1=emit .symtab/.strtab (ELF) & COFF symbols (PE)
var g_dump_ir: i64 = 0        // 0=off, 1=post-opt, 2=pre-opt, 3=both
var g_dump_asm: i64 = 0       // 1=--dump-asm
var g_time_passes: i64 = 0    // 1=--time-passes
var g_opt_report: i64 = 0     // 1=--opt-report
var g_out_path: *u8 = 0
var g_inc_dirs: [24]*u8 = 0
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
    g_stat_licm = 0; g_stat_div_lower = 0; g_stat_unroll = 0; g_stat_autovec = 0
    g_stat_gpr_assigned = 0; g_stat_gpr_spills = 0
    g_stat_xmm_assigned = 0; g_stat_xmm_spills = 0; g_stat_coalesced = 0
}

fn cpu_has(feat: i64) -> bool {
    return (g_cpu_feats & (feat as u64)) != 0
}

// Detect actual host CPU + OS-enabled XSAVE capabilities via CPUID + XGETBV
fn cpu_detect_native() -> u64 {
    var regs: [4]u32
    var feats: u64 = 0 as u64

    __cpuid(0, 0, &regs[0])
    let max_std = regs[0] as u64

    var os_ymm_ok: bool = false
    if max_std >= 1 {
        __cpuid(1, 0, &regs[0])
        let ecx = regs[2] as u64
        let edx = regs[3] as u64

        if (edx & (1 << 25)) != 0 { feats = feats | (CPU_FEAT_SSE as u64) }
        if (edx & (1 << 26)) != 0 { feats = feats | (CPU_FEAT_SSE2 as u64) }
        if (ecx & (1 << 0))  != 0 { feats = feats | (CPU_FEAT_SSE3 as u64) }
        if (ecx & (1 << 9))  != 0 { feats = feats | (CPU_FEAT_SSSE3 as u64) }
        if (ecx & (1 << 13)) != 0 { feats = feats | (CPU_FEAT_CMPXCHG16B as u64) }
        if (ecx & (1 << 19)) != 0 { feats = feats | (CPU_FEAT_SSE4_1 as u64) }
        if (ecx & (1 << 20)) != 0 { feats = feats | (CPU_FEAT_SSE4_2 as u64) }
        if (ecx & (1 << 22)) != 0 { feats = feats | (CPU_FEAT_MOVBE as u64) }
        if (ecx & (1 << 23)) != 0 { feats = feats | (CPU_FEAT_POPCNT as u64) }

        // Only enable AVX/FMA/F16C/AVX2 if BOTH OSXSAVE (ECX bit 27) AND XCR0[2:1] == 0b11!
        if (ecx & (1 << 27)) != 0 {
            let xcr0 = __xgetbv(0)
            if (xcr0 & (6 as u64)) == (6 as u64) {
                os_ymm_ok = true
            }
        }
        if os_ymm_ok {
            if (ecx & (1 << 28)) != 0 { feats = feats | (CPU_FEAT_AVX as u64) }
            if (ecx & (1 << 12)) != 0 { feats = feats | (CPU_FEAT_FMA as u64) }
            if (ecx & (1 << 29)) != 0 { feats = feats | (CPU_FEAT_F16C as u64) }
        }
    }

    if max_std >= 7 {
        __cpuid(7, 0, &regs[0])
        let ebx = regs[1] as u64
        if (ebx & (1 << 3)) != 0 { feats = feats | (CPU_FEAT_BMI1 as u64) }
        if (ebx & (1 << 8)) != 0 { feats = feats | (CPU_FEAT_BMI2 as u64) }
        if os_ymm_ok && (ebx & (1 << 5)) != 0 {
            feats = feats | (CPU_FEAT_AVX2 as u64)
        }
    }

    __cpuid(0x80000000, 0, &regs[0])
    let max_ext = regs[0] as u64
    if max_ext >= (0x80000001 as u64) {
        __cpuid(0x80000001, 0, &regs[0])
        let eecx = regs[2] as u64
        if (eecx & (1 << 0)) != 0 { feats = feats | (CPU_FEAT_LAHF_SAHF as u64) }
        if (eecx & (1 << 5)) != 0 { feats = feats | (CPU_FEAT_LZCNT as u64) }
    }
    return feats
}

fn cpu_init_profile() {
    if g_cpu_profile == CPU_V2 {
        g_cpu_feats = CPU_MASK_V2 as u64
    } else if g_cpu_profile == CPU_V3 {
        g_cpu_feats = CPU_MASK_V3 as u64
    } else if g_cpu_profile == CPU_NATIVE {
        g_cpu_feats = cpu_detect_native()
    } else {
        g_cpu_feats = CPU_MASK_BASELINE as u64
    }
}

// --- Bump Arena (128 MB virtual reservation via anonymous mmap) ---
var g_arena_base: *u8 = 0
var g_arena_pos: i64 = 0
var g_arena_cap: i64 = 0

fn sys_read(fd: i64, buf: *u8, len: i64) -> i64 {
    return syscall(0, fd, buf, len)
}

fn sys_write(fd: i64, buf: *u8, len: i64) -> i64 {
    return syscall(1, fd, buf, len)
}

fn sys_open(path: *u8, flags: i64, mode: i64) -> i64 {
    return syscall(2, path, flags, mode)
}

fn sys_close(fd: i64) -> i64 {
    return syscall(3, fd)
}

fn sys_mmap(len: i64) -> *u8 {
    let p = syscall(9, 0, len, PROT_RW, MAP_PRIV_ANON, -1, 0)
    if p < 0 {
        eprint_cstr("ficshc fatal: mmap failed\n")
        sys_exit(1)
    }
    return p as *u8
}

fn sys_exit(code: i64) {
    syscall(60, code)
}

fn sys_readlink(path: *u8, buf: *u8, bufsz: i64) -> i64 {
    return syscall(89, path, buf, bufsz)
}

fn sys_clock_ns() -> i64 {
    var ts: [2]i64
    ts[0] = 0
    ts[1] = 0
    syscall(228, 1, &ts[0])
    return ts[0] * 1000000000 + ts[1]
}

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
    g_arena_cap = 256 * 1024 * 1024
    g_arena_base = sys_mmap(g_arena_cap)
    g_arena_pos = 0
}

fn arena_alloc(size: i64) -> *u8 {
    // 16-byte aligned bump allocation
    var pos = (g_arena_pos + 15) & (~15)
    if pos + size > g_arena_cap {
        eprint_cstr("ficshc fatal: compiler arena exhausted\n")
        sys_exit(1)
    }
    let ptr = g_arena_base + pos
    g_arena_pos = pos + size
    return ptr
}

fn mem_zero(dst: *u8, len: i64) {
    var i: i64 = 0
    while i < len {
        dst[i] = 0 as u8
        i += 1
    }
}

fn mem_copy(dst: *u8, src: *u8, len: i64) {
    var i: i64 = 0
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
    var n = v
    if n == 0 {
        eprint_cstr("0")
        return
    }
    if n < 0 {
        eprint_cstr("-")
        n = -n
    }
    var idx: i64 = 31
    while n > 0 {
        tmp[idx] = ((n % 10) + 48) as u8
        n = n / 10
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
    var ncap = b.cap * 2
    if ncap < b.len + extra {
        ncap = b.len + extra + 4096
    }
    let ndata = sys_mmap(ncap)
    mem_copy(ndata, b.data, b.len)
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
