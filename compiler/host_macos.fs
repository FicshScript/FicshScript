// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// FicshScript Compiler (ficshc) - macOS Host OS Shim (libSystem.B.dylib)
// Shared across Apple Silicon (aarch64-macos) and Intel (x86_64-macos).
// Translates compiler POSIX flags (O_WRONLY_CREAT_TRUNC=0x241 -> Darwin 0x601)
// and uses variadic open() so `mode` goes on the stack on DarwinARM64

@link_name("read")
extern "libSystem.B.dylib" fn host_mac_read(fd: i32, buf: *u8, n: u64) -> i64

@link_name("write")
extern "libSystem.B.dylib" fn host_mac_write(fd: i32, buf: *u8, n: u64) -> i64

@link_name("open")
extern "libSystem.B.dylib" fn host_mac_open(path: *u8, flags: i32, ...) -> i32

@link_name("close")
extern "libSystem.B.dylib" fn host_mac_close(fd: i32) -> i32

@link_name("mmap")
extern "libSystem.B.dylib" fn host_mac_mmap(addr: *void, len: u64, prot: i32, flags: i32, fd: i32, off: i64) -> *u8

@link_name("munmap")
extern "libSystem.B.dylib" fn host_mac_munmap(addr: *void, len: u64) -> i32

@link_name("_exit")
extern "libSystem.B.dylib" fn host_mac_exit(code: i32)

@link_name("clock_gettime")
extern "libSystem.B.dylib" fn host_mac_clock_gettime(clk_id: i32, ts: *i64) -> i32

@link_name("_NSGetExecutablePath")
extern "libSystem.B.dylib" fn host_mac_ns_exe_path(buf: *u8, bufsz: *u32) -> i32

fn host_default_os() -> i64 {
    return OS_MACOS
}

fn host_init_args(argc_in: i64, argv_in: **u8) {
    g_argc = argc_in
    g_argv = argv_in
}

fn sys_read(fd: i64, buf: *u8, len: i64) -> i64 {
    return host_mac_read(fd as i32, buf, len as u64)
}

fn sys_write(fd: i64, buf: *u8, len: i64) -> i64 {
    return host_mac_write(fd as i32, buf, len as u64)
}

@no_mem_audit
fn sys_open(path: *u8, flags: i64, mode: i64) -> i64 {
    // Translate common.fs Linux flags to Darwin open(2) flags
    var dflags: i64 = flags & 3 // O_RDONLY(0) / O_WRONLY(1) / O_RDWR(2)
    if (flags & 0x40)  != 0 { dflags = dflags | 0x200 } // O_CREAT
    if (flags & 0x200) != 0 { dflags = dflags | 0x400 } // O_TRUNC
    if (flags & 0x400) != 0 { dflags = dflags | 0x008 } // O_APPEND
    return host_mac_open(path, dflags as i32, mode as i32) as i64
}

@no_mem_audit
fn sys_close(fd: i64) -> i64 {
    return host_mac_close(fd as i32) as i64
}

@no_mem_audit
fn sys_mmap(len: i64) -> *u8 {
    // PROT_READ|PROT_WRITE = 3, MAP_PRIVATE|MAP_ANON = 0x1002 on Darwin
    let p = host_mac_mmap(null, len as u64, 3 as i32, 0x1002 as i32, -1 as i32, 0)
    if (p as i64) == -1 || p == null {
        eprint_cstr("ficshc fatal: mmap failed\n")
        sys_exit(1)
    }
    return p
}

@no_mem_audit
fn sys_munmap(ptr: *u8, len: i64) {
    if ptr != null && len > 0 {
        host_mac_munmap(ptr as *void, len as u64)
    }
}

fn sys_exit(code: i64) {
    host_mac_exit(code as i32)
}

fn host_self_exe_path(buf: *u8, bufsz: i64) -> i64 {
    var sz: u32 = bufsz as u32
    if host_mac_ns_exe_path(buf, &sz) != 0 {
        return -1
    }
    return cstr_len(buf)
}

fn sys_clock_ns() -> i64 {
    var ts: [2]i64
    ts[0] = 0
    ts[1] = 0
    // CLOCK_MONOTONIC = 6 on Darwin
    host_mac_clock_gettime(6 as i32, &ts[0])
    return ts[0] * 1000000000 + ts[1]
}
