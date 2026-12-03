// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
//
// This file is a Runtime Component under Section 5.2 of the License.

// std/os.fs - Cross-Platform Low-Level OS Primitives
// Supports: Linux (x86-64/AArch64), Android (AArch64), Win64, macOS (x86-64/ARM64)

const OS_STDIN  = 0
const OS_STDOUT = 1
const OS_STDERR = 2

const OS_O_RDONLY = 0
const OS_O_WRONLY = 1
const OS_O_RDWR   = 2
const OS_PROT_RW  = 3

@cfg(os == "macos")
const OS_O_CREAT  = 0x200
@cfg(os == "macos")
const OS_O_TRUNC  = 0x400
@cfg(os == "macos")
const OS_O_APPEND = 0x8
@cfg(os == "macos")
const OS_O_WRONLY_CREAT_TRUNC = 0x601
@cfg(os == "macos")
const OS_MAP_PRIV_ANON = 0x1002
@cfg(os == "macos")
const OS_CLOCK_MONOTONIC = 6

@cfg(os != "macos")
const OS_O_CREAT  = 0x40
@cfg(os != "macos")
const OS_O_TRUNC  = 0x200
@cfg(os != "macos")
const OS_O_APPEND = 0x400
@cfg(os != "macos")
const OS_O_WRONLY_CREAT_TRUNC = 0x241
@cfg(os != "macos")
const OS_MAP_PRIV_ANON = 0x22
@cfg(os != "macos")
const OS_CLOCK_MONOTONIC = 1

struct Timespec {
    tv_sec: i64,
    tv_nsec: i64,
}

// --- Windows kernel32.dll externs ---
@cfg(os == "windows")
@link_name("GetStdHandle")
extern "kernel32.dll" fn win_GetStdHandle(nStdHandle: i32) -> *void

@cfg(os == "windows")
@link_name("CreateFileA")
extern "kernel32.dll" fn win_CreateFileA(
    path: *const u8,
    access: u32,
    share: u32,
    sec: *void,
    disp: u32,
    attrs: u32,
    tmpl: *void
) -> *void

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
@link_name("VirtualProtect")
extern "kernel32.dll" fn win_VirtualProtect(addr: *void, sz: u64, new_prot: u32, old_prot: *u32) -> i32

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

@cfg(os == "windows")
@link_name("GetSystemInfo")
extern "kernel32.dll" fn win_OsGetSystemInfo(info: *u8)

// --- Android Bionic libc.so page-size extern ---
@cfg(os == "android")
@link_name("getpagesize")
extern "libc.so" fn posix_getpagesize() -> i32

// --- macOS libSystem.B.dylib externs ---
@cfg(os == "macos")
@link_name("getpagesize")
extern "libSystem.B.dylib" fn posix_getpagesize() -> i32
@cfg(os == "macos")
@link_name("read")
extern "libSystem.B.dylib" fn mac_read(fd: i32, buf: *u8, n: u64) -> i64

@cfg(os == "macos")
@link_name("write")
extern "libSystem.B.dylib" fn mac_write(fd: i32, buf: *const u8, n: u64) -> i64

// Variadic declaration ensures `mode` is passed on the stack on Apple Silicon (DarwinARM64)
@cfg(os == "macos")
@link_name("open")
extern "libSystem.B.dylib" fn mac_open(path: *const u8, flags: i32, ...) -> i32

@cfg(os == "macos")
@link_name("close")
extern "libSystem.B.dylib" fn mac_close(fd: i32) -> i32

@cfg(os == "macos")
@link_name("mmap")
extern "libSystem.B.dylib" fn mac_mmap(addr: *void, len: u64, prot: i32, flags: i32, fd: i32, off: i64) -> *u8

@cfg(os == "macos")
@link_name("munmap")
extern "libSystem.B.dylib" fn mac_munmap(addr: *void, len: u64) -> i32

@cfg(os == "macos")
@link_name("mprotect")
extern "libSystem.B.dylib" fn mac_mprotect(addr: *void, len: u64, prot: i32) -> i32

@cfg(os == "macos")
@link_name("_exit")
extern "libSystem.B.dylib" fn mac_exit(code: i32)

@cfg(os == "macos")
@link_name("clock_gettime")
extern "libSystem.B.dylib" fn mac_clock_gettime(clk_id: i32, ts: *Timespec) -> i32

@cfg(os == "macos")
@link_name("nanosleep")
extern "libSystem.B.dylib" fn mac_nanosleep(req: *Timespec, rem: *Timespec) -> i32

@resource_use(kind="fd", arg=0)
@writes(ptr=1, len=2)
fn os_read(fd: i64, buf: *u8, len: i64) -> i64 {
    var n: i64 = 0
    comptime if os == "windows" {
        var h: *void = fd as *void
        if fd == OS_STDIN { h = win_GetStdHandle(-10 as i32) }
        var rd: u32 = 0 as u32
        if win_ReadFile(h, buf, len as u32, &rd, null) == 0 { return -1 }
        n = rd as i64
    } else if os == "macos" {
        n = mac_read(fd as i32, buf, len as u64)
    } else if arch == "aarch64" {
        n = syscall(63, fd, buf, len)
    } else {
        n = syscall(0, fd, buf, len)
    }
    comptime if memory != "off" && memory != "fast" {
        if n > 0 { rt_mark_init(buf, n) }
    }
    return n
}

@resource_use(kind="fd", arg=0)
@reads(ptr=1, len=2)
fn os_write(fd: i64, buf: *const u8, len: i64) -> i64 {
    comptime if os == "windows" {
        var h: *void = fd as *void
        if fd == OS_STDOUT { h = win_GetStdHandle(-11 as i32) }
        else if fd == OS_STDERR { h = win_GetStdHandle(-12 as i32) }
        var wr: u32 = 0 as u32
        if win_WriteFile(h, buf, len as u32, &wr, null) == 0 { return -1 }
        return wr as i64
    } else if os == "macos" {
        return mac_write(fd as i32, buf, len as u64)
    } else if arch == "aarch64" {
        return syscall(64, fd, buf, len)
    } else {
        return syscall(1, fd, buf, len)
    }
}

@resource_acquire(kind="fd", fail="<0")
@allow(mem_resource)
fn os_open(path: *const u8, flags: i64, mode: i64) -> i64 {
    comptime if os == "windows" {
        let acc_mode = flags & 3
        var access: u32 = 0x80000000 as u32 // GENERIC_READ
        if (flags & OS_O_APPEND) != 0 {
            if acc_mode == OS_O_RDWR {
                access = (0x80000000 | 0x00000004) as u32 // GENERIC_READ | FILE_APPEND_DATA
            } else {
                access = 0x00000004 as u32 // FILE_APPEND_DATA
            }
        } else if acc_mode == OS_O_WRONLY {
            access = 0x40000000 as u32 // GENERIC_WRITE
        } else if acc_mode == OS_O_RDWR {
            access = 0xC0000000 as u32 // GENERIC_READ | GENERIC_WRITE
        }
        let has_creat = (flags & OS_O_CREAT) != 0
        let has_trunc = (flags & OS_O_TRUNC) != 0
        var disp: u32 = 3 as u32 // OPEN_EXISTING
        if has_creat && has_trunc {
            disp = 2 as u32 // CREATE_ALWAYS
        } else if has_creat {
            disp = 4 as u32 // OPEN_ALWAYS
        } else if has_trunc {
            disp = 5 as u32 // TRUNCATE_EXISTING
        }
        let h = win_CreateFileA(path, access, 3 as u32, null, disp, 0x80 as u32, null)
        let hv = h as i64
        if hv == -1 || hv == 0 { return -1 }
        return hv
    } else if os == "macos" {
        return mac_open(path, flags as i32, mode as i32) as i64
    } else if arch == "aarch64" {
        return syscall(56, -100, path, flags, mode) // openat(AT_FDCWD, ...)
    } else {
        return syscall(2, path, flags, mode)
    }
}

@resource_release(kind="fd", arg=0)
fn os_close(fd: i64) -> i64 {
    comptime if os == "windows" {
        if win_CloseHandle(fd as *void) == 0 { return -1 }
        return 0
    } else if os == "macos" {
        return mac_close(fd as i32) as i64
    } else if arch == "aarch64" {
        return syscall(57, fd)
    } else {
        return syscall(3, fd)
    }
}

@alloc(domain="mmap", size=0, zeroed=true)
fn os_mmap(len: i64) -> *u8 {
    comptime if os == "windows" {
        // MEM_COMMIT | MEM_RESERVE = 0x3000, PAGE_READWRITE = 0x04
        return win_VirtualAlloc(null, len as u64, 0x3000 as u32, 0x04 as u32)
    } else if os == "macos" {
        let p = mac_mmap(null, len as u64, OS_PROT_RW as i32, OS_MAP_PRIV_ANON as i32, -1 as i32, 0)
        if (p as i64) == -1 { return null as *u8 }
        return p
    } else if arch == "aarch64" {
        let p = syscall(222, 0, len, OS_PROT_RW, OS_MAP_PRIV_ANON, -1, 0)
        if p < 0 { return null as *u8 }
        return p as *u8
    } else {
        let p = syscall(9, 0, len, OS_PROT_RW, OS_MAP_PRIV_ANON, -1, 0)
        if p < 0 { return null as *u8 }
        return p as *u8
    }
}

@free(ptr=0, domain="mmap")
fn os_munmap(ptr: *u8, len: i64) -> i64 {
    comptime if os == "windows" {
        // MEM_RELEASE = 0x8000
        return win_VirtualFree(ptr as *void, 0 as u64, 0x8000 as u32) as i64
    } else if os == "macos" {
        return mac_munmap(ptr as *void, len as u64) as i64
    } else if arch == "aarch64" {
        return syscall(215, ptr, len)
    } else {
        return syscall(11, ptr, len)
    }
}

fn os_mprotect_none(ptr: *u8, len: i64) -> i64 {
    comptime if os == "windows" {
        // PAGE_NOACCESS = 0x01
        var old: u32 = 0 as u32
        return win_VirtualProtect(ptr as *void, len as u64, 1 as u32, &old) as i64
    } else if os == "macos" {
        return mac_mprotect(ptr as *void, len as u64, 0 as i32) as i64
    } else if arch == "aarch64" {
        return syscall(226, ptr, len, 0)
    } else {
        return syscall(10, ptr, len, 0)
    }
}

fn os_exit(code: i64) {
    comptime if os == "windows" {
        win_ExitProcess(code as u32)
    } else if os == "macos" {
        mac_exit(code as i32)
    } else if arch == "aarch64" {
        syscall(94, code)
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
    } else if os == "macos" {
        var ts: Timespec
        mac_clock_gettime(OS_CLOCK_MONOTONIC as i32, &ts)
        return ts.tv_sec * 1000000000 + ts.tv_nsec
    } else if arch == "aarch64" {
        var ts: Timespec
        syscall(113, OS_CLOCK_MONOTONIC, &ts)
        return ts.tv_sec * 1000000000 + ts.tv_nsec
    } else {
        var ts: Timespec
        syscall(228, OS_CLOCK_MONOTONIC, &ts)
        return ts.tv_sec * 1000000000 + ts.tv_nsec
    }
}

fn os_sleep_ms(ms: i64) {
    comptime if os == "windows" {
        win_Sleep(ms as u32)
    } else if os == "macos" {
        var req: Timespec
        req.tv_sec = ms / 1000
        req.tv_nsec = (ms % 1000) * 1000000
        mac_nanosleep(&req, null as *Timespec)
    } else if arch == "aarch64" {
        var req: Timespec
        req.tv_sec = ms / 1000
        req.tv_nsec = (ms % 1000) * 1000000
        syscall(101, &req, null)
    } else {
        var req: Timespec
        req.tv_sec = ms / 1000
        req.tv_nsec = (ms % 1000) * 1000000
        syscall(35, &req, null) // SYS_nanosleep
    }
}

// High-resolution monotonic counter: x86-64 RDTSC (CPU ticks) / AArch64 CNTVCT_EL0 (fixed-freq virtual timer)
@inline(always)
fn os_rdtsc() -> u64 {
    var tsc: u64 = 0 as u64
    asm { "rdtsc" : "=a"(tsc) }
    return tsc
}

var g_os_cached_pagesz: i64 = 0

// Runtime OS virtual memory page size (4KB / 16KB / 64KB), cached on first call.
fn os_page_size() -> i64 {
    let cached = atomic_load_ord(&g_os_cached_pagesz, 0)
    if cached > 0 { return cached }
    var ps: i64 = 4096
    comptime if os == "windows" {
        var info: [64]u8
        var i: i64 = 0
        while i < 64 { info[i] = 0 as u8; i += 1 }
        win_OsGetSystemInfo(&info[0])
        let v = ((&info[4]) as *u32)[0] as i64
        if v >= 4096 && (v & (v - 1)) == 0 { ps = v }
    } else if os == "macos" || os == "android" {
        let v = posix_getpagesize() as i64
        if v >= 4096 && (v & (v - 1)) == 0 { ps = v }
    } else {
        // Zero-libc Linux runtime query via /proc/self/auxv (AT_PAGESZ == 6)
        let fd = os_open("/proc/self/auxv", OS_O_RDONLY, 0)
        if fd >= 0 {
            var aux: [128]u64
            let n = os_read(fd, (&aux[0]) as *u8, 1024)
            os_close(fd)
            var pairs = n / 16
            var i: i64 = 0
            while i < pairs {
                let tag = aux[i * 2]
                let val = aux[i * 2 + 1] as i64
                if tag == 0 { break }
                if tag == 6 {
                    if val >= 4096 && (val & (val - 1)) == 0 { ps = val }
                    break
                }
                i += 1
            }
        }
    }
    atomic_store_ord(&g_os_cached_pagesz, ps, 0)
    return ps
}
