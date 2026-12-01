// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// FicshScript Dynamic Linux ELF64 FFI Test (ZERO external linker / ld!)
// Directly imports libc.so.6 and libm.so.6 via R_X86_64_GLOB_DAT + DT_BIND_NOW
// =============================================================================

@abi("c")
extern "libc.so.6" fn puts(s: *const u8) -> i32

@abi("c")
extern "libc.so.6" fn malloc(sz: usize) -> *u8

@abi("c")
extern "libc.so.6" fn free(p: *u8)

@abi("c")
extern "libm.so.6" fn sin(x: f64) -> f64

@abi("c")
extern "libm.so.6" fn cos(x: f64) -> f64

fn main() -> i64 {
    puts("Dynamic ELF64 FFI: hello directly from libc.so.6::puts (zero ld)!")

    // Test libc malloc + free
    let buf = malloc(64 as usize)
    if buf == null {
        puts("FAIL: malloc returned null")
        return 1
    }
    buf[0] = 'F' as u8
    buf[1] = 'S' as u8
    buf[2] = '!' as u8
    buf[3] = 0 as u8
    puts(buf)
    free(buf)

    // Test libm sin(x)^2 + cos(x)^2 == 1.0 (verifying System V XMM0 float ABI!)
    let x: f64 = 1.2345
    let s = sin(x)
    let c = cos(x)
    let sum = s * s + c * c
    if sum < 0.999999 || sum > 1.000001 {
        puts("FAIL: sin^2 + cos^2 != 1.0")
        return 2
    }

    puts("ALL DYNAMIC ELF64 FFI TESTS (libc.so.6 + libm.so.6) PASSED!")
    return 0
}
