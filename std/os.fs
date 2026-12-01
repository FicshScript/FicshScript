// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
//
// This file is a Runtime Component under Section 5.2 of the License.

// =============================================================================
// std/os.fs — Cross-Platform Low-Level OS Primitives (Linux x86-64 & Win64)
// =============================================================================

const OS_STDIN  = 0
const OS_STDOUT = 1
const OS_STDERR = 2

const OS_O_RDONLY = 0
const OS_O_WRONLY_CREAT_TRUNC = 0x241
const OS_PROT_RW = 3
const OS_MAP_PRIV_ANON = 0x22
const OS_CLOCK_MONOTONIC = 1

struct Timespec {
    tv_sec: i64,
    tv_nsec: i64,
}

@cfg(os == "windows")
@link_name("GetStdHandle")
extern "kernel32.dll" fn win_GetStdHandle(nStdHandle: i32) -> *void

@cfg(os == "windows")
@link_name("ReadFile")
extern "kernel32.dll" fn win_ReadFile(h: *void, buf: *u8, n: u32, rd: *u32, ov: *void) -> i32

@cfg(os == "windows")
@link_name("WriteFile")
extern "kernel32.dll" fn win_WriteFile(h: *void, buf: *const u8, n: u32, wr: *u32, ov: *void) -> i32

@cfg(os == "windows")
@link_name("CloseHandle")
extern "kernel32.dll" fn win_CloseHandle(h: *void) -> i32

@cfg(os == "windows")
@link_name("VirtualAlloc")
extern "kernel32.dll" fn win_VirtualAlloc(addr: *void, sz: u64, alloc_type: u32, prot: u32) -> *u8

@cfg(os == "windows")
@link_name("VirtualFree")
extern "kernel32.dll" fn win_VirtualFree(addr: *void, sz: u64, free_type: u32) -> i32

@cfg(os == "windows")
@link_name("ExitProcess")
extern "kernel32.dll" fn win_ExitProcess(code: u32)

@cfg(os == "windows")
@link_name("QueryPerformanceCounter")
extern "kernel32.dll" fn win_QPC(out: *i64) -> i32

@cfg(os == "windows")
@link_name("QueryPerformanceFrequency")
extern "kernel32.dll" fn win_QPF(out: *i64) -> i32

@cfg(os == "windows")
@link_name("Sleep")
extern "kernel32.dll" fn win_Sleep(ms: u32)

fn os_read(fd: i64, buf: *u8, len: i64) -> i64 {
    comptime if os == "windows" {
        var h: *void = fd as *void
        if fd == OS_STDIN { h = win_GetStdHandle(-10 as i32) }
        var rd: u32 = 0 as u32
        if win_ReadFile(h, buf, len as u32, &rd, null) == 0 { return -1 }
        return rd as i64
    } else {
        return syscall(0, fd, buf, len)
    }
}

fn os_write(fd: i64, buf: *const u8, len: i64) -> i64 {
    comptime if os == "windows" {
        var h: *void = fd as *void
        if fd == OS_STDOUT { h = win_GetStdHandle(-11 as i32) }
        else if fd == OS_STDERR { h = win_GetStdHandle(-12 as i32) }
        var wr: u32 = 0 as u32
        if win_WriteFile(h, buf, len as u32, &wr, null) == 0 { return -1 }
        return wr as i64
    } else {
        return syscall(1, fd, buf, len)
    }
}

fn os_open(path: *const u8, flags: i64, mode: i64) -> i64 {
    comptime if os == "windows" {
        return -1
    } else {
        return syscall(2, path, flags, mode)
    }
}

fn os_close(fd: i64) -> i64 {
    comptime if os == "windows" {
        return win_CloseHandle(fd as *void) as i64
    } else {
        return syscall(3, fd)
    }
}

fn os_mmap(len: i64) -> *u8 {
    comptime if os == "windows" {
        // MEM_COMMIT | MEM_RESERVE = 0x3000, PAGE_READWRITE = 0x04
        return win_VirtualAlloc(null, len as u64, 0x3000 as u32, 0x04 as u32)
    } else {
        let p = syscall(9, 0, len, OS_PROT_RW, OS_MAP_PRIV_ANON, -1, 0)
        if p < 0 { return null as *u8 }
        return p as *u8
    }
}

fn os_munmap(ptr: *u8, len: i64) -> i64 {
    comptime if os == "windows" {
        // MEM_RELEASE = 0x8000
        return win_VirtualFree(ptr as *void, 0 as u64, 0x8000 as u32) as i64
    } else {
        return syscall(11, ptr, len)
    }
}

fn os_exit(code: i64) {
    comptime if os == "windows" {
        win_ExitProcess(code as u32)
    } else {
        syscall(231, code)
    }
}

fn os_clock_ns() -> i64 {
    comptime if os == "windows" {
        var cnt: i64 = 0
        var freq: i64 = 1
        win_QPC(&cnt)
        win_QPF(&freq)
        if freq <= 0 { return 0 }
        return (cnt * 1000000) / (freq / 1000)
    } else {
        var ts: Timespec
        syscall(228, OS_CLOCK_MONOTONIC, &ts)
        return ts.tv_sec * 1000000000 + ts.tv_nsec
    }
}

fn os_sleep_ms(ms: i64) {
    comptime if os == "windows" {
        win_Sleep(ms as u32)
    } else {
        var req: Timespec
        req.tv_sec = ms / 1000
        req.tv_nsec = (ms % 1000) * 1000000
        syscall(35, &req, null) // SYS_nanosleep
    }
}

@inline(always)
fn os_rdtsc() -> u64 {
    var tsc: u64 = 0 as u64
    asm { "rdtsc" : "=a"(tsc) }
    return tsc
}
