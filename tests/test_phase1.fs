// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// FicshScript Phase 1 Verification Suite (Linux x86-64)
// Tests: Dual-ABI By-Value Structs/Slices (1B..64B), Generics (Struct + Fn),
//        match, @cfg / comptime if, Const Float Folding, Global Array/Struct
//        Initializers, Qualified Imports, Variadic C FFI, Value Isolation.
// =============================================================================

import std.io as myio

extern "libc.so.6" fn snprintf(buf: *u8, sz: u64, fmt: *u8, ...) -> i32
extern "libc.so.6" fn strcmp(a: *const u8, b: *const u8) -> i32
extern "libc.so.6" fn atoi(s: *const u8) -> i32
extern "libc.so.6" fn open(path: *const u8, flags: i32) -> i32

// --- Compile-Time Float Folding & Global Array/Struct Initializers ---
const P1_PI  = 3.141592653589793
const P1_TAU = P1_PI * 2.0
const P1_HALF_PI = P1_PI / 2.0
const P1_EXPR = (1.5 + 2.25) - 0.75 // 3.0
const P1_NEG  = -P1_EXPR            // -3.0

const G_LUT: [6]i32 = [10, 20, 30, 40, 50, 60]

struct ByteBox { v: u8 }

@packed
struct RGB { r: u8, g: u8, b: u8 }

struct Vec2 { x: f32, y: f32 }

struct Vec3 { x: f32, y: f32, z: f32 }

struct Mixed16 { tag: i64, val: f64 }

struct Big24 { a: i64, b: i64, c: i64 }

@align(64)
struct Block64 { data: [8]i64 }

var G_ORIGIN: Vec2 = Vec2 { x: 3.0, y: 4.0 }
var G_INIT_ARR: [4]i64 = [100, 200, 300, 400]

enum Color {
    Red = 1,
    Green = 2,
    Blue = 3,
    Yellow = 4,
}

// --- @cfg conditional compilation ---
@cfg(os == "linux")
fn platform_tag() -> i64 { return 1001 }

@cfg(os == "windows")
fn platform_tag() -> i64 { return 2002 }

// --- By-Value Aggregate Parameter Passing & Returning (1B, 3B, 8B SSE, 12B SSE, 16B mixed, 16B slice, 24B sret, 64B sret) ---
fn bounce_byte(b: ByteBox) -> ByteBox {
    return ByteBox { v: (b.v + 5) as u8 }
}

fn mix_rgb(c: RGB) -> RGB {
    return RGB { r: (c.r + 1) as u8, g: (c.g + 2) as u8, b: (c.b + 3) as u8 }
}

fn add_vec2(a: Vec2, b: Vec2) -> Vec2 {
    // Mutate local by-value parameter to prove caller value isolation!
    a.x = a.x + b.x
    a.y = a.y + b.y
    return a
}

fn scale_vec3(v: Vec3, s: f32) -> Vec3 {
    return Vec3 { x: v.x * s, y: v.y * s, z: v.z * s }
}

fn flip_mixed(m: Mixed16) -> Mixed16 {
    return Mixed16 { tag: m.tag + 10, val: m.val * 2.0 }
}

fn subslice_head(s: []i64, n: i64) -> []i64 {
    return s[0..n]
}

fn sum_big24(a: Big24, b: Big24) -> Big24 {
    a.a += 999 // must NOT mutate caller's a!
    return Big24 { a: (a.a - 999) + b.a, b: a.b + b.b, c: a.c + b.c }
}

fn transform_block64(blk: Block64, delta: i64) -> Block64 {
    var out = blk
    for i in 0..8 {
        out.data[i] = out.data[i] + delta
    }
    return out
}

// --- Parametric Generics (Structs & Functions, including returning Generic Struct by value!) ---
struct Pair[A, B] {
    first: A,
    second: B,
}

struct Box[T] {
    item: T,
}

fn swap[T](a: *T, b: *T) {
    let tmp: T = a[0]
    a[0] = b[0]
    b[0] = tmp
}

fn max_val[T](a: T, b: T) -> T {
    if a > b { return a }
    return b
}

fn make_pair[A, B](a: A, b: B) -> Pair[A, B] {
    return Pair[A, B] { first: a, second: b }
}

// --- match statement ---
fn classify_code(x: i64) -> i64 {
    var res: i64 = 0
    match x {
        Color.Red => { res = 10 }
        2, 3 => { res = 25 }
        4 => res = 40
        _ => { res = -1 }
    }
    return res
}

fn check(cond: bool, id: i64, msg: *u8) {
    if !cond {
        myio.io_eprint("FAIL #")
        myio.io_println(msg)
        syscall(60, id)
    }
}

// >16-argument calls: 22-arg mixed int/float helper (like r_push_quad), @inline(always) 20-arg, and 64-arg boundary!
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

@inline(always)
fn inline_sum_20(
    x0: i64, x1: i64, x2: i64, x3: i64, x4: i64,
    x5: i64, x6: i64, x7: i64, x8: i64, x9: i64,
    x10: i64, x11: i64, x12: i64, x13: i64, x14: i64,
    x15: i64, x16: i64, x17: i64, x18: i64, x19: i64
) -> i64 {
    return x0 + x1 + x2 + x3 + x4 + x5 + x6 + x7 + x8 + x9 +
           x10 + x11 + x12 + x13 + x14 + x15 + x16 + x17 + x18 + x19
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
    // 1. Compile-time float folding
    check(((P1_TAU * 1000.0) as i64) == 6283, 1, "const TAU float folding")
    check(((P1_HALF_PI * 1000.0) as i64) == 1570, 2, "const HALF_PI float folding")
    check(((P1_EXPR * 10.0) as i64) == 30, 3, "const float add/sub folding")
    check(((P1_NEG * 10.0) as i64) == -30, 4, "const float unary neg folding")

    // 2. Global const/var array & struct initializers
    check(G_LUT[0] == 10 && G_LUT[3] == 40 && G_LUT[5] == 60, 5, "const global array LUT")
    check((G_ORIGIN.x as i64) == 3 && (G_ORIGIN.y as i64) == 4, 6, "global struct init")
    check(G_INIT_ARR[0] == 100 && G_INIT_ARR[3] == 400, 7, "global var array init")
    G_INIT_ARR[1] = 777
    check(G_INIT_ARR[1] == 777, 8, "global var array mutability")

    // 3. @cfg and comptime if
    check(platform_tag() == 1001, 9, "@cfg(os == linux)")
    var ct_val: i64 = 0
    comptime if os == "linux" {
        ct_val = 42
    } else {
        ct_val = 99
    }
    check(ct_val == 42, 10, "comptime if os == linux")

    // 4. By-value aggregates across all SysV ABI classes
    let bb = bounce_byte(ByteBox { v: 37 as u8 })
    check(bb.v == 42, 11, "1B by-value struct")

    let rgb = mix_rgb(RGB { r: 10 as u8, g: 20 as u8, b: 30 as u8 })
    check(sizeof(RGB) == 3 && rgb.r == 11 && rgb.g == 22 && rgb.b == 33, 12, "3B packed by-value struct")

    var va = Vec2 { x: 1.5f32, y: 2.5f32 }
    let vb = Vec2 { x: 4.5f32, y: 7.5f32 }
    let vc = add_vec2(va, vb)
    check(((vc.x * 10.0f32) as i64) == 60 && ((vc.y * 10.0f32) as i64) == 100, 13, "8B SSE by-value Vec2")
    check(((va.x * 10.0f32) as i64) == 15, 14, "by-value Vec2 caller value isolation")

    let v3 = scale_vec3(Vec3 { x: 1.0f32, y: 2.0f32, z: 3.0f32 }, 4.0f32)
    check((v3.x as i64) == 4 && (v3.y as i64) == 8 && (v3.z as i64) == 12, 15, "12B 2-SSE by-value Vec3")

    let mx = flip_mixed(Mixed16 { tag: 7, val: 12.5 })
    check(mx.tag == 17 && (mx.val as i64) == 25, 16, "16B GPR+SSE Mixed16")

    var arr: [5]i64
    for i in 0..5 { arr[i] = (i + 1) * 10 }
    let sl = subslice_head(arr[0..5], 3)
    check(sl.len == 3 && sl[0] == 10 && sl[2] == 30, 17, "16B []i64 slice param & return")

    var b1 = Big24 { a: 1, b: 2, c: 3 }
    let b2 = Big24 { a: 10, b: 20, c: 30 }
    let b3 = sum_big24(b1, b2)
    check(b3.a == 11 && b3.b == 22 && b3.c == 33 && b1.a == 1, 18, "24B sret + stack Big24")

    var blk: Block64
    for i in 0..8 { blk.data[i] = i * 10 }
    let blk2 = transform_block64(blk, 5)
    check(blk2.data[0] == 5 && blk2.data[7] == 75 && blk.data[0] == 0, 19, "64B @align(64) sret + stack Block64")

    // Indirect function pointer returning aggregate by value
    let fn_v2: fn(Vec2, Vec2) -> Vec2 = add_vec2
    let vc_ind = fn_v2(Vec2 { x: 10.0f32, y: 20.0f32 }, Vec2 { x: 5.0f32, y: 6.0f32 })
    check((vc_ind.x as i64) == 15 && (vc_ind.y as i64) == 26, 20, "indirect fn ptr returning Vec2")

    // 5. match statement
    check(classify_code(1) == 10 && classify_code(2) == 25 && classify_code(3) == 25 &&
          classify_code(4) == 40 && classify_code(99) == -1, 21, "match statement arms")

    // 6. Parametric Generics
    var sx: i64 = 11
    var sy: i64 = 99
    swap[i64](&sx, &sy)
    check(sx == 99 && sy == 11, 22, "generic swap[i64]")

    var fa: f64 = 1.25
    var fb: f64 = 9.75
    swap[f64](&fa, &fb)
    check(((fa * 100.0) as i64) == 975 && ((fb * 100.0) as i64) == 125, 23, "generic swap[f64]")

    check(max_val[i64](15, 42) == 42, 24, "generic max_val[i64]")
    check(((max_val[f64](3.5, 2.5) * 10.0) as i64) == 35, 25, "generic max_val[f64]")

    let pr = make_pair[i64, f64](77, 3.5)
    check(pr.first == 77 && ((pr.second * 10.0) as i64) == 35, 26, "generic Pair[i64, f64] by-val return")

    let bx = Box[Vec2] { item: Vec2 { x: 8.0f32, y: 9.0f32 } }
    check((bx.item.x as i64) == 8 && (bx.item.y as i64) == 9, 27, "generic Box[Vec2] struct literal")

    // 7. Variadic C FFI with f32 -> f64 promotion
    var fmt_buf: [64]u8
    let f_val: f32 = 2.5f32
    let n = snprintf(&fmt_buf[0], 64 as u64, "k=%ld f=%.1f", 42, f_val)
    check(n == 10 && fmt_buf[0] == 'k' && fmt_buf[2] == '4' && fmt_buf[7] == '2' && fmt_buf[9] == '5', 28, "variadic libc snprintf + f32 promotion")

    // 8. >16-argument direct, indirect, @inline(always), variadic, and 64-arg calls
    let q22 = push_quad_22(
        1, -2 as i32, 3.0f32, 4.0f32, 5.0f32, 6.0f32,
        7, -8 as i32, 9.0f32, 10.0f32, 11.0, 12,
        -13 as i32, 14.0f32, 15.0f32, 16, -17 as i32, 18.0f32,
        19.0, 20, -21 as i32, 22
    )
    // Sum of 1..22 with signs flipped on 2,8,13,17,21: 253 - 2*(2+8+13+17+21) = 253 - 122 = 131
    check(q22 == 131, 29, "22-arg mixed int/float direct call")

    let fn_q22: fn(i64, i32, f32, f32, f32, f32, i64, i32, f32, f32, f64, i64, i32, f32, f32, i64, i32, f32, f64, i64, i32, i64) -> i64 = push_quad_22
    let q22_ind = fn_q22(
        1, -2 as i32, 3.0f32, 4.0f32, 5.0f32, 6.0f32,
        7, -8 as i32, 9.0f32, 10.0f32, 11.0, 12,
        -13 as i32, 14.0f32, 15.0f32, 16, -17 as i32, 18.0f32,
        19.0, 20, -21 as i32, 22
    )
    check(q22_ind == 131, 30, "22-arg mixed int/float indirect call")

    let in20 = inline_sum_20(1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20)
    check(in20 == 210, 31, "20-arg @inline(always) call")

    let s80 = sum_80(
        1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16,
        17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32,
        33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48,
        49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63, 64,
        65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79,
        inline_sum_20(1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20) - 130
    )
    check(s80 == 3240, 32, "80-arg nested uncapped direct call")

    var vbuf: [128]u8
    let vn = snprintf(
        &vbuf[0], 128 as u64,
        "%ld,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%ld",
        1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16
    )
    check(vn == 38 && vbuf[0] == '1' && vbuf[36] == '1' && vbuf[37] == '6', 33, "19-arg variadic extern snprintf")

    // 9. Extern i32 negative return sign-extension (fast path & general path)
    let cmp_neg = strcmp("abc", "abd")
    check(cmp_neg < 0 && (cmp_neg as i64) < 0, 34, "extern strcmp negative i32 sign-extension")
    let a_neg = atoi("-42")
    check(a_neg < 0 && a_neg == -42 && (a_neg as i64) == -42, 35, "extern atoi(-42) i32 sign-extension")
    let fd_err = open("/nonexistent_ficsh_path_9f8e7d", 0 as i32)
    check(fd_err < 0 && fd_err == -1 && (fd_err as i64) == -1, 36, "extern open() -1 i32 sign-extension")

    myio.io_println("ALL 36 PHASE 1 TESTS PASSED (ABI, >16 ARGS, EXTERN I32 SEXT, GENERICS, MATCH, CFG, VARIADIC)!")
    return 0
}
