// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// FicshScript Phase 1 Verification Suite (Windows x86-64 PE32+ Cross-Compile)
// Tests Win64 ABI by-value aggregates (1B, 3B, 8B, 12B, 16B, 24B, 64B),
// hidden sret in RCX, generics, match, @cfg(os == "windows"), global inits!
// =============================================================================

extern "kernel32.dll" fn GetStdHandle(nStdHandle: i32) -> *void
extern "kernel32.dll" fn WriteFile(hFile: *void, buf: *u8, nBytes: u32, written: *u32, overlapped: *void) -> i32
extern "kernel32.dll" fn lstrcmpA(a: *const u8, b: *const u8) -> i32
extern "kernel32.dll" fn GetModuleHandleA(name: *const u8) -> *void
extern "kernel32.dll" fn GetProcAddress(hMod: *void, name: *const u8) -> *void
extern "ws2_32.dll" fn recv(s: i64, buf: *u8, len: i32, flags: i32) -> i32
extern "ws2_32.dll" fn recvfrom(s: i64, buf: *u8, len: i32, flags: i32, from: *void, fromlen: *i32) -> i32

struct ByteBox { v: u8 }

@packed
struct RGB { r: u8, g: u8, b: u8 }

struct Vec2 { x: f32, y: f32 }

struct Big24 { a: i64, b: i64, c: i64 }

@align(64)
struct Block64 { data: [8]i64 }

struct Pair[A, B] { first: A, second: B }

const WIN_TAU = 3.141592653589793 * 2.0
const WIN_LUT: [4]i32 = [11, 22, 33, 44]

@cfg(os == "linux")
fn os_code() -> i64 { return 1 }

@cfg(os == "windows")
fn os_code() -> i64 { return 2 }

fn bounce_byte(b: ByteBox) -> ByteBox { return ByteBox { v: (b.v + 3) as u8 } }
fn mix_rgb(c: RGB) -> RGB { return RGB { r: (c.r + 1) as u8, g: (c.g + 2) as u8, b: (c.b + 3) as u8 } }

fn add_vec2(a: Vec2, b: Vec2) -> Vec2 {
    a.x = a.x + b.x
    a.y = a.y + b.y
    return a
}

fn sum_big24(a: Big24, b: Big24) -> Big24 {
    a.a += 500
    return Big24 { a: (a.a - 500) + b.a, b: a.b + b.b, c: a.c + b.c }
}

fn bump_block64(blk: Block64, d: i64) -> Block64 {
    var out = blk
    for i in 0..8 { out.data[i] = out.data[i] + d }
    return out
}

fn make_pair[A, B](a: A, b: B) -> Pair[A, B] {
    return Pair[A, B] { first: a, second: b }
}

fn push_quad_22(
    a0: i64, a1: i32, a2: f32, a3: f32, a4: f32, a5: f32,
    a6: i64, a7: i32, a8: f32, a9: f32, a10: f64, a11: i64,
    a12: i32, a13: f32, a14: f32, a15: i64, a16: i32, a17: f32,
    a18: f64, a19: i64, a20: i32, a21: i64
) -> i64 {
    let isum = a0 + (a1 as i64) + a6 + (a7 as i64) + a11 + (a12 as i64) +
               a15 + (a16 as i64) + a19 + (a20 as i64) + a21
    let fsum = ((a2 + a3 + a4 + a5 + a8 + a9 + a13 + a14 + a17) as i64) +
               ((a10 + a18) as i64)
    return isum + fsum
}

fn sum_80(
    p0: i64, p1: i64, p2: i64, p3: i64, p4: i64, p5: i64, p6: i64, p7: i64,
    p8: i64, p9: i64, p10: i64, p11: i64, p12: i64, p13: i64, p14: i64, p15: i64,
    p16: i64, p17: i64, p18: i64, p19: i64, p20: i64, p21: i64, p22: i64, p23: i64,
    p24: i64, p25: i64, p26: i64, p27: i64, p28: i64, p29: i64, p30: i64, p31: i64,
    p32: i64, p33: i64, p34: i64, p35: i64, p36: i64, p37: i64, p38: i64, p39: i64,
    p40: i64, p41: i64, p42: i64, p43: i64, p44: i64, p45: i64, p46: i64, p47: i64,
    p48: i64, p49: i64, p50: i64, p51: i64, p52: i64, p53: i64, p54: i64, p55: i64,
    p56: i64, p57: i64, p58: i64, p59: i64, p60: i64, p61: i64, p62: i64, p63: i64,
    p64: i64, p65: i64, p66: i64, p67: i64, p68: i64, p69: i64, p70: i64, p71: i64,
    p72: i64, p73: i64, p74: i64, p75: i64, p76: i64, p77: i64, p78: i64, p79: i64
) -> i64 {
    let s0 = p0+p1+p2+p3+p4+p5+p6+p7+p8+p9+p10+p11+p12+p13+p14+p15
    let s1 = p16+p17+p18+p19+p20+p21+p22+p23+p24+p25+p26+p27+p28+p29+p30+p31
    let s2 = p32+p33+p34+p35+p36+p37+p38+p39+p40+p41+p42+p43+p44+p45+p46+p47
    let s3 = p48+p49+p50+p51+p52+p53+p54+p55+p56+p57+p58+p59+p60+p61+p62+p63
    let s4 = p64+p65+p66+p67+p68+p69+p70+p71+p72+p73+p74+p75+p76+p77+p78+p79
    return s0 + s1 + s2 + s3 + s4
}

fn main() -> i64 {
    if os_code() != 2 { return 1 }
    if ((WIN_TAU * 100.0) as i64) != 628 { return 2 }
    if WIN_LUT[0] != 11 || WIN_LUT[3] != 44 { return 3 }

    let bb = bounce_byte(ByteBox { v: 39 as u8 })
    if bb.v != 42 { return 4 }

    let rgb = mix_rgb(RGB { r: 10 as u8, g: 20 as u8, b: 30 as u8 })
    if rgb.r != 11 || rgb.g != 22 || rgb.b != 33 { return 5 }

    var v1 = Vec2 { x: 2.0f32, y: 3.0f32 }
    let v2 = add_vec2(v1, Vec2 { x: 5.0f32, y: 7.0f32 })
    if (v2.x as i64) != 7 || (v2.y as i64) != 10 || (v1.x as i64) != 2 { return 6 }

    var b1 = Big24 { a: 1, b: 2, c: 3 }
    let b2 = sum_big24(b1, Big24 { a: 10, b: 20, c: 30 })
    if b2.a != 11 || b2.b != 22 || b2.c != 33 || b1.a != 1 { return 7 }

    var blk: Block64
    for i in 0..8 { blk.data[i] = i * 3 }
    let blk2 = bump_block64(blk, 10)
    if blk2.data[0] != 10 || blk2.data[7] != 31 || blk.data[0] != 0 { return 8 }

    let p = make_pair[i64, i64](123, 456)
    if p.first != 123 || p.second != 456 { return 9 }

    var mres: i64 = 0
    match p.first {
        100, 123 => mres = 77
        _ => mres = 0
    }
    if mres != 77 { return 10 }

    // 11..13: >16-arg Win64 ABI calls (22-arg mixed direct, 22-arg indirect, 64-arg boundary)
    let q22 = push_quad_22(
        1, -2 as i32, 3.0f32, 4.0f32, 5.0f32, 6.0f32,
        7, -8 as i32, 9.0f32, 10.0f32, 11.0, 12,
        -13 as i32, 14.0f32, 15.0f32, 16, -17 as i32, 18.0f32,
        19.0, 20, -21 as i32, 22
    )
    if q22 != 131 { return 11 }

    let fn_q22: fn(i64, i32, f32, f32, f32, f32, i64, i32, f32, f32, f64, i64, i32, f32, f32, i64, i32, f32, f64, i64, i32, i64) -> i64 = push_quad_22
    let q22_ind = fn_q22(
        1, -2 as i32, 3.0f32, 4.0f32, 5.0f32, 6.0f32,
        7, -8 as i32, 9.0f32, 10.0f32, 11.0, 12,
        -13 as i32, 14.0f32, 15.0f32, 16, -17 as i32, 18.0f32,
        19.0, 20, -21 as i32, 22
    )
    if q22_ind != 131 { return 12 }

    let s80 = sum_80(
        1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16,
        17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32,
        33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48,
        49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63, 64,
        65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79,
        push_quad_22(
            1, -2 as i32, 3.0f32, 4.0f32, 5.0f32, 6.0f32,
            7, -8 as i32, 9.0f32, 10.0f32, 11.0, 12,
            -13 as i32, 14.0f32, 15.0f32, 16, -17 as i32, 18.0f32,
            19.0, 20, -21 as i32, 22
        ) - 51
    )
    if s80 != 3240 { return 13 }

    // 14..17: Win64 extern & indirect i32 negative return sign-extension (fast path + general path + CallInd)
    var rbuf: [16]u8
    let rf = recvfrom(-1, &rbuf[0], 16 as i32, 0 as i32, null, null)
    if !(rf < 0 && rf == -1 && (rf as i64) == -1) { return 14 }

    let rv = recv(-1, &rbuf[0], 16 as i32, 0 as i32)
    if !(rv < 0 && rv == -1 && (rv as i64) == -1) { return 15 }

    let cmp_neg = lstrcmpA("abc", "abd")
    if !(cmp_neg < 0 && (cmp_neg as i64) < 0) { return 16 }

    let hws2 = GetModuleHandleA("ws2_32.dll")
    if hws2 == null { return 17 }
    let p_rf = GetProcAddress(hws2, "recvfrom")
    if p_rf == null { return 18 }
    let fn_rf = p_rf as fn(i64, *u8, i32, i32, *void, *i32) -> i32
    let rf_ind = fn_rf(-1, &rbuf[0], 16 as i32, 0 as i32, null, null)
    if !(rf_ind < 0 && rf_ind == -1 && (rf_ind as i64) == -1) { return 19 }

    let stdout = GetStdHandle(-11 as i32)
    let msg = "ALL 17 WIN64 PHASE 1 ABI, >16-ARG & EXTERN I32 SEXT TESTS PASSED!\n"
    var written: u32 = 0 as u32
    WriteFile(stdout, msg, 66 as u32, &written, null)
    return 0
}
