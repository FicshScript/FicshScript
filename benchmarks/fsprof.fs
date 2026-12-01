// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// benchmarks/fsprof.fs — Zero-Dependency Hardware Performance Counter & RSS Profiler
// Uses direct Linux x86-64 syscalls: perf_event_open(298), fork(57), execve(59),
// wait4(61) for rusage.ru_maxrss (Peak RSS), and clock_gettime(228).
// =============================================================================

import std.os
import std.mem
import std.io

// Linux struct perf_event_attr (136 bytes, ABI v8)
// Offsets: 0:type(u32), 4:size(u32), 8:config(u64), 40:flags(u64)
// flags bits: bit0=disabled(1), bit1=inherit(2), bit5=exclude_kernel(32),
//             bit6=exclude_hv(64), bit12=enable_on_exec(4096)
fn open_hw_counter(pid: i64, hw_config: u64) -> i64 {
    var attr: [136]u8
    mem_set_bytes(&attr[0], 0 as u8, 136)
    let p32 = (&attr[0]) as *u32
    let p64 = (&attr[0]) as *u64
    p32[0] = 0 as u32         // PERF_TYPE_HARDWARE = 0
    p32[1] = 136 as u32       // size
    p64[1] = hw_config        // config (offset 8)
    // disabled(1) | inherit(2) | exclude_kernel(32) | exclude_hv(64) | enable_on_exec(4096) = 4195
    p64[5] = 4195 as u64      // flags (offset 40)
    return syscall(298, &attr[0], pid, -1, -1, 0)
}

fn read_counter(fd: i64) -> i64 {
    if fd < 0 { return -1 }
    var val: i64 = 0
    let n = os_read(fd, (&val) as *u8, 8)
    os_close(fd)
    if n != 8 { return -1 }
    return val
}

fn main(argc: i64, argv: **u8) -> i64 {
    if argc < 2 {
        io_eprintln("usage: fsprof <cmd> [args...]")
        return 1
    }

    // Create sync pipe so parent attaches perf_event_open BEFORE child execve!
    var pipefd: [2]i32
    if syscall(22, &pipefd[0]) < 0 {
        io_eprintln("fsprof: pipe failed")
        return 1
    }

    let t0 = os_clock_ns()
    let pid = syscall(57) // SYS_fork
    if pid == 0 {
        // Child: wait for parent go-byte, then execve
        os_close(pipefd[1] as i64)
        var b: u8 = 0 as u8
        os_read(pipefd[0] as i64, &b, 1)
        os_close(pipefd[0] as i64)
        var empty_env: [1]*u8
        empty_env[0] = null as *u8
        // Redirect stdout to /dev/null? No, let caller redirect or keep stderr clean
        syscall(59, argv[1], argv + 1, &empty_env[0]) // SYS_execve
        os_exit(127)
    }

    // Parent: attach hardware PMU counters to child before exec!
    os_close(pipefd[0] as i64)
    let fd_cyc   = open_hw_counter(pid, 0 as u64) // PERF_COUNT_HW_CPU_CYCLES
    let fd_ins   = open_hw_counter(pid, 1 as u64) // PERF_COUNT_HW_INSTRUCTIONS
    let fd_cref  = open_hw_counter(pid, 2 as u64) // PERF_COUNT_HW_CACHE_REFERENCES
    let fd_cmiss = open_hw_counter(pid, 3 as u64) // PERF_COUNT_HW_CACHE_MISSES
    let fd_br    = open_hw_counter(pid, 4 as u64) // PERF_COUNT_HW_BRANCH_INSTRUCTIONS
    let fd_bmiss = open_hw_counter(pid, 5 as u64) // PERF_COUNT_HW_BRANCH_MISSES

    // Release child
    var go: u8 = 1 as u8
    os_write(pipefd[1] as i64, &go, 1)
    os_close(pipefd[1] as i64)

    // wait4(pid, &wstatus, 0, &rusage) -> Linux struct rusage is 144 bytes, ru_maxrss at offset 32 (qword[4])
    var wstatus: i32 = 0 as i32
    var rusage: [18]i64
    for i in 0..18 { rusage[i] = 0 }
    let wr = syscall(61, pid, &wstatus, 0, &rusage[0])
    let dt_ns = os_clock_ns() - t0

    let cyc   = read_counter(fd_cyc)
    let ins   = read_counter(fd_ins)
    let cref  = read_counter(fd_cref)
    let cmiss = read_counter(fd_cmiss)
    let br    = read_counter(fd_br)
    let bmiss = read_counter(fd_bmiss)
    let rss_kb = rusage[4]

    io_print("PROF wall_ms="); io_print_f64((dt_ns as f64) / 1000000.0, 2)
    io_print(" rss_kb="); io_print_i64(rss_kb)
    if wr < 0 { io_print(" wait4_err="); io_print_i64(wr) }
    if cyc > 0 && ins > 0 {
        io_print(" cyc="); io_print_i64(cyc)
        io_print(" ins="); io_print_i64(ins)
        io_print(" ipc="); io_print_f64((ins as f64) / (cyc as f64), 2)
        io_print(" br="); io_print_i64(br)
        io_print(" bmiss="); io_print_i64(bmiss)
        if cref >= 0 {
            io_print(" cmiss="); io_print_i64(cmiss)
        }
    }
    io_println("")
    return ((wstatus as i64) >> 8) & 255
}
