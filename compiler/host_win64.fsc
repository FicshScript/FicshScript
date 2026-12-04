// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// FicshScript Compiler (ficshc) - Native Windows x86-64 Host OS Shim
// Direct Win32 kernel32.dll host interface allowing ficshc.exe to run and
// self-host natively on Windows x86-64 (zero MinGW, zero MSVC, zero libc).

@abi("win64")
@link_name("GetStdHandle")
extern "kernel32.dll" fn __ficsh_host_stdh(nStdHandle: i32) -> *void

@abi("win64")
@link_name("CreateFileA")
extern "kernel32.dll" fn __ficsh_host_create_file(
    lpFileName: *u8,
    dwDesiredAccess: u32,
    dwShareMode: u32,
    lpSecurityAttributes: *void,
    dwCreationDisposition: u32,
    dwFlagsAndAttributes: u32,
    hTemplateFile: *void
) -> *void

@abi("win64")
@link_name("ReadFile")
extern "kernel32.dll" fn __ficsh_host_read_file(
    hFile: *void,
    lpBuffer: *u8,
    nNumberOfBytesToRead: u32,
    lpNumberOfBytesRead: *u32,
    lpOverlapped: *void
) -> i32

@abi("win64")
@link_name("WriteFile")
extern "kernel32.dll" fn __ficsh_host_write_file(
    hFile: *void,
    lpBuffer: *u8,
    nNumberOfBytesToWrite: u32,
    lpNumberOfBytesWritten: *u32,
    lpOverlapped: *void
) -> i32

@abi("win64")
@link_name("CloseHandle")
extern "kernel32.dll" fn __ficsh_host_close_handle(hObject: *void) -> i32

@abi("win64")
@link_name("VirtualAlloc")
extern "kernel32.dll" fn __ficsh_host_valloc(
    lpAddress: *void,
    dwSize: u64,
    flAllocationType: u32,
    flProtect: u32
) -> *u8

@abi("win64")
@link_name("VirtualFree")
extern "kernel32.dll" fn __ficsh_host_vfree(
    lpAddress: *void,
    dwSize: u64,
    dwFreeType: u32
) -> i32

@abi("win64")
@link_name("ExitProcess")
extern "kernel32.dll" fn __ficsh_host_exit(uExitCode: u32)

@abi("win64")
@link_name("GetCommandLineA")
extern "kernel32.dll" fn __ficsh_host_cmdline() -> *u8

@abi("win64")
@link_name("GetModuleFileNameA")
extern "kernel32.dll" fn __ficsh_host_modfile(
    hModule: *void,
    lpFilename: *u8,
    nSize: u32
) -> u32

@abi("win64")
@link_name("QueryPerformanceCounter")
extern "kernel32.dll" fn __ficsh_host_qpc(lpPerformanceCount: *i64) -> i32

@abi("win64")
@link_name("QueryPerformanceFrequency")
extern "kernel32.dll" fn __ficsh_host_qpf(lpFrequency: *i64) -> i32

fn host_default_os() -> i64 {
    return OS_WINDOWS
}

fn host_init_args(argc_in: i64, argv_in: **u8) {
    let cmd = __ficsh_host_cmdline()
    var cap: i64 = 512
    var arr = arena_alloc(cap * sizeof(*u8)) as **u8
    var cnt: i64 = 0
    if cmd == null {
        g_argc = 0
        g_argv = arr
        return
    }
    let clen = cstr_len(cmd)
    var pos: i64 = 0
    while pos < clen {
        while pos < clen && (cmd[pos] == (' ' as u8) || cmd[pos] == ('\t' as u8)) {
            pos += 1
        }
        if pos >= clen { break }
        if cnt >= cap {
            let ncap = cap * 2
            let narr = arena_alloc(ncap * sizeof(*u8)) as **u8
            mem_copy(narr as *u8, arr as *u8, cnt * sizeof(*u8))
            arr = narr
            cap = ncap
        }
        let arg_buf = arena_alloc((clen - pos) + 1)
        var out_len: i64 = 0
        var in_quote: i64 = 0
        while pos < clen {
            let ch = cmd[pos]
            if in_quote == 0 && (ch == (' ' as u8) || ch == ('\t' as u8)) {
                break
            }
            if ch == ('"' as u8) {
                in_quote = 1 - in_quote
                pos += 1
                continue
            }
            if ch == ('\\' as u8) && pos + 1 < clen && cmd[pos + 1] == ('"' as u8) {
                arg_buf[out_len] = '"' as u8
                out_len += 1
                pos += 2
                continue
            }
            arg_buf[out_len] = ch
            out_len += 1
            pos += 1
        }
        arg_buf[out_len] = 0 as u8
        arr[cnt] = arg_buf
        cnt += 1
    }
    g_argc = cnt
    g_argv = arr
}

fn sys_read(fd: i64, buf: *u8, len: i64) -> i64 {
    if len <= 0 { return 0 }
    var h: *void = fd as *void
    if fd == 0 { h = __ficsh_host_stdh(-10 as i32) }
    if h == null || (h as i64) == -1 { return -1 }
    var req: i64 = len
    if req > 0x40000000 { req = 0x40000000 }
    var nread: u32 = 0 as u32
    let ok = __ficsh_host_read_file(h, buf, req as u32, &nread, null as *void)
    if ok == 0 { return -1 }
    return nread as i64
}

fn sys_write(fd: i64, buf: *u8, len: i64) -> i64 {
    if len <= 0 { return 0 }
    var h: *void = fd as *void
    if fd == 1 { h = __ficsh_host_stdh(-11 as i32) }
    else if fd == 2 { h = __ficsh_host_stdh(-12 as i32) }
    if h == null || (h as i64) == -1 { return -1 }
    var req: i64 = len
    if req > 0x40000000 { req = 0x40000000 }
    var nwritten: u32 = 0 as u32
    let ok = __ficsh_host_write_file(h, buf, req as u32, &nwritten, null as *void)
    if ok == 0 { return -1 }
    return nwritten as i64
}

@no_mem_audit
fn sys_open(path: *u8, flags: i64, mode: i64) -> i64 {
    var access: u32 = 0x80000000 as u32 // GENERIC_READ
    var share: u32  = 1 as u32          // FILE_SHARE_READ
    var disp: u32   = 3 as u32          // OPEN_EXISTING
    if flags == O_WRONLY_CREAT_TRUNC {
        access = 0x40000000 as u32      // GENERIC_WRITE
        share  = 0 as u32
        disp   = 2 as u32               // CREATE_ALWAYS
    }
    let h = __ficsh_host_create_file(path, access, share, null as *void, disp, 0x80 as u32, null as *void)
    let hv = h as i64
    if hv == -1 || hv == 0 { return -1 }
    return hv
}

@no_mem_audit
fn sys_close(fd: i64) -> i64 {
    if fd <= 2 { return 0 }
    let ok = __ficsh_host_close_handle(fd as *void)
    if ok == 0 { return -1 }
    return 0
}

@no_mem_audit
fn sys_mmap(len: i64) -> *u8 {
    // MEM_COMMIT (0x1000) | MEM_RESERVE (0x2000) = 0x3000, PAGE_READWRITE = 0x04
    let p = __ficsh_host_valloc(null as *void, len as u64, 0x3000 as u32, 0x04 as u32)
    if p == null {
        eprint_cstr("ficshc fatal: VirtualAlloc failed\n")
        sys_exit(1)
    }
    return p
}

@no_mem_audit
fn sys_munmap(ptr: *u8, len: i64) {
    if ptr != null && len > 0 {
        // MEM_RELEASE = 0x8000 (dwSize must be 0)
        __ficsh_host_vfree(ptr as *void, 0 as u64, 0x8000 as u32)
    }
}

fn sys_exit(code: i64) {
    __ficsh_host_exit(code as u32)
}

fn host_self_exe_path(buf: *u8, bufsz: i64) -> i64 {
    if bufsz <= 1 { return 0 }
    return __ficsh_host_modfile(null as *void, buf, (bufsz - 1) as u32) as i64
}

fn sys_clock_ns() -> i64 {
    var cnt: i64 = 0
    var freq: i64 = 0
    __ficsh_host_qpc(&cnt)
    __ficsh_host_qpf(&freq)
    if freq <= 0 { return 0 }
    let sec = cnt / freq
    let rem = cnt - sec * freq
    return sec * 1000000000 + (rem * 1000000000) / freq
}
