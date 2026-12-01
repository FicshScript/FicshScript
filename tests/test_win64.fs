// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// FicshScript Windows x86-64 PE32+ Cross-Compilation Test (from Linux, zero MinGW!)
// Uses native Microsoft x64 ABI, kernel32.dll IAT, __chkstk (>4KB frame), & SIMD
// =============================================================================

const STD_OUTPUT_HANDLE = -11

@abi("win64")
extern "kernel32.dll" fn GetStdHandle(nStdHandle: i32) -> *void

@abi("win64")
extern "kernel32.dll" fn WriteFile(
    hFile: *void,
    lpBuffer: *const u8,
    nNumberOfBytesToWrite: u32,
    lpNumberOfBytesWritten: *u32,
    lpOverlapped: *void
) -> i32

fn cstr_len(s: *const u8) -> u32 {
    var n: u32 = 0 as u32
    while s[n as i64] != 0 {
        n += 1 as u32
    }
    return n
}

// Exercises Win64 __chkstk stack probe (> 4096 byte local stack frame) + SIMD
fn compute_win64_simd() -> i32 {
    var big_buf: [8192]u8
    big_buf[0] = 7 as u8
    big_buf[8191] = 35 as u8
    let v = f32x4(10.0f32, 20.0f32, 30.0f32, 40.0f32)
    let s = f32x4.hadd(v)
    return (s as i32) + (big_buf[0] as i32) + (big_buf[8191] as i32) - 100 // 42
}

fn main() -> i32 {
    let h = GetStdHandle(STD_OUTPUT_HANDLE as i32)
    let msg = "Hello from cross-compiled FicshScript Windows x64 PE32+ .exe!\r\n"
    var written: u32 = 0 as u32
    WriteFile(h, msg, cstr_len(msg), &written, null)
    let ans = compute_win64_simd()
    if ans == 42 {
        return 0
    }
    return 1
}
