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

    myio.io_println("ALL 28 PHASE 1 TESTS PASSED (ABI, GENERICS, MATCH, CFG, CONST FOLD, VARIADIC)!")
    return 0
}
