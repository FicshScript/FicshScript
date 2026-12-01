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

    let stdout = GetStdHandle(-11 as i32)
    let msg = "ALL 10 WIN64 PHASE 1 ABI & GENERICS TESTS PASSED!\n"
    var written: u32 = 0 as u32
    WriteFile(stdout, msg, 50 as u32, &written, null)
    return 0
}
