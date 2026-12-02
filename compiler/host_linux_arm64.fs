// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// FicshScript Compiler (ficshc) — Linux AArch64 Host OS Shim
// =============================================================================
// Zero-libc direct generic Linux AArch64 syscall layer for native ARM64 Linux
// self-hosting (4K / 16K / 64K kernels).
// =============================================================================

fn host_default_os() -> i64 {
    return OS_LINUX
}

fn host_init_args(argc_in: i64, argv_in: **u8) {
    g_argc = argc_in
    g_argv = argv_in
}

fn sys_read(fd: i64, buf: *u8, len: i64) -> i64 {
    return syscall(63, fd, buf, len)
}

fn sys_write(fd: i64, buf: *u8, len: i64) -> i64 {
    return syscall(64, fd, buf, len)
}

fn sys_open(path: *u8, flags: i64, mode: i64) -> i64 {
    return syscall(56, -100, path, flags, mode) // openat(AT_FDCWD, ...)
}

fn sys_close(fd: i64) -> i64 {
    return syscall(57, fd)
}

fn sys_mmap(len: i64) -> *u8 {
    let p = syscall(222, 0, len, PROT_RW, MAP_PRIV_ANON, -1, 0)
    if p < 0 {
        eprint_cstr("ficshc fatal: mmap failed\n")
        sys_exit(1)
    }
    return p as *u8
}

fn sys_exit(code: i64) {
    syscall(94, code) // exit_group
}

fn host_self_exe_path(buf: *u8, bufsz: i64) -> i64 {
    return syscall(78, -100, "/proc/self/exe", buf, bufsz) // readlinkat(AT_FDCWD, ...)
}

fn sys_clock_ns() -> i64 {
    var ts: [2]i64
    ts[0] = 0
    ts[1] = 0
    syscall(113, 1, &ts[0]) // clock_gettime(CLOCK_MONOTONIC)
    return ts[0] * 1000000000 + ts[1]
}
