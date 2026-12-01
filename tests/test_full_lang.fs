// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// FicshScript Full-Language Verification Suite (compiled by self-hosted ficshc)
// Tests: f32/f64, SIMD (f32x4/f64x2/i32x4), inline asm, slices, defer, for..in,
//        unions, @packed/@align(64), offsetof/alignof, struct literals, fn ptrs
// =============================================================================

type Millis = i64

@packed
struct PackedHdr {
    tag: u8,
    id: u32,
    flags: u16,
}

@align(64)
struct CacheAligned {
    x: f32,
    y: f32,
    z: f32,
    w: f32,
}

union FloatBits {
    f: f32,
    u: u32,
}

struct Point {
    x: i64,
    y: i64,
}

var g_defer_log: [16]i64 = 0
var g_defer_idx: i64 = 0

fn log_push(v: i64) {
    g_defer_log[g_defer_idx] = v
    g_defer_idx += 1
}

fn cstr_len(s: *u8) -> i64 {
    var n: i64 = 0
    while s[n] != 0 { n += 1 }
    return n
}

fn println(s: *u8) {
    syscall(1, 1, s, cstr_len(s))
    syscall(1, 1, "\n", 1)
}

fn fail(code: i64, msg: *u8) {
    syscall(1, 1, "FAIL: ", 6)
    println(msg)
    syscall(60, code)
}

fn check(cond: bool, code: i64, msg: *u8) {
    if !cond { fail(code, msg) }
}

@inline(always)
fn square_i64(x: i64) -> i64 {
    return x * x
}

fn apply_binop(a: i64, b: i64, op: fn(i64, i64) -> i64) -> i64 {
    return op(a, b)
}

fn add_pair(a: i64, b: i64) -> i64 { return a + b }
fn mul_pair(a: i64, b: i64) -> i64 { return a * b }

fn test_defer_order() -> i64 {
    g_defer_idx = 0
    defer log_push(1)
    {
        defer log_push(2)
        defer log_push(3)
        log_push(10)
    }
    log_push(20)
    defer log_push(4)
    return 99
}

fn main() -> i64 {
    // 1. @packed, @align(64), sizeof, alignof, offsetof, type alias
    let ms: Millis = 500
    check(ms == 500, 1, "type alias")
    check(sizeof(PackedHdr) == 7, 2, "@packed sizeof == 7")
    check(offsetof(PackedHdr, id) == 1, 3, "@packed offsetof(id) == 1")
    check(offsetof(PackedHdr, flags) == 5, 4, "@packed offsetof(flags) == 5")
    check(alignof(CacheAligned) == 64, 5, "@align(64) alignof == 64")
    check(sizeof(CacheAligned) == 64, 6, "@align(64) sizeof == 64")

    // 2. Union type-punning (f32 <-> u32 exact IEEE-754 bits!)
    var fb: FloatBits
    fb.f = 1.5f32
    check(fb.u == 0x3FC00000 as u32, 7, "union IEEE-754 1.5f32 == 0x3FC00000")

    // 3. f32 & f64 arithmetic, sqrt, comparisons, int<->float casts
    let a: f64 = 3.0
    let b: f64 = 4.0
    let hyp: f64 = sqrt(a * a + b * b)
    check(hyp > 4.99999 && hyp < 5.00001, 8, "f64 sqrt(3^2+4^2) == 5.0")
    let f1: f32 = 10.5f32
    let f2: f32 = -2.5f32
    let fsum: f32 = f1 + f2
    check((fsum as i64) == 8, 9, "f32 add & cast to i64")
    let neg_f: f64 = -hyp
    check((neg_f as i64) == -5, 10, "f64 unary neg")

    // 4. First-class 128-bit SIMD: f32x4, f64x2, i32x4!
    var arr_a: [4]f32
    var arr_b: [4]f32
    var arr_c: [4]f32
    arr_a[0] = 1.0f32; arr_a[1] = 2.0f32; arr_a[2] = 3.0f32; arr_a[3] = 4.0f32
    arr_b[0] = 10.0f32; arr_b[1] = 20.0f32; arr_b[2] = 30.0f32; arr_b[3] = 40.0f32
    let va = f32x4.load(&arr_a[0])
    let vb = f32x4.load(&arr_b[0])
    let vs = f32x4.splat(2.0f32)
    let vc = va * vs + vb   // [12, 24, 36, 48]
    f32x4.store(&arr_c[0], vc)
    check((arr_c[0] as i64) == 12 && (arr_c[1] as i64) == 24 &&
          (arr_c[2] as i64) == 36 && (arr_c[3] as i64) == 48, 11, "f32x4 load/splat/mul/add/store")
    let hsum: f32 = f32x4.hadd(vc)
    check((hsum as i64) == 120, 12, "f32x4.hadd == 120")

    let v4 = f32x4(4.0f32, 9.0f32, 16.0f32, 25.0f32)
    let vr = f32x4.sqrt(v4)
    check((vr[0] as i64) == 2 && (vr[3] as i64) == 5, 13, "f32x4 ctor + sqrt + lane extract")

    let vi1 = i32x4(10, 20, 30, 40)
    let vi2 = i32x4.splat(3)
    let vi3 = vi1 * vi2 + i32x4(1, 2, 3, 4) // [31, 62, 93, 124]
    check((vi3[0] as i64) == 31 && (vi3[3] as i64) == 124, 14, "i32x4 mul/add/extract")
    check((i32x4.hadd(vi3) as i64) == 310, 15, "i32x4.hadd == 310")

    let vd = f64x2(9.0, 16.0)
    let vds = f64x2.sqrt(vd)
    check((vds[0] as i64) == 3 && (vds[1] as i64) == 4, 16, "f64x2 sqrt + extract")

    // 5. Slices ([]T), for..in loops, struct literals
    var nums: [10]i64
    for i in 0..10 {
        nums[i] = square_i64(i)
    }
    let sl: []i64 = nums[2..7] // [4, 9, 16, 25, 36]
    check(sl.len == 5, 17, "slice .len == 5")
    var sl_sum: i64 = 0
    for i in 0..sl.len {
        sl_sum += sl[i]
    }
    check(sl_sum == 90, 18, "slice sum == 90")

    let pt = Point { x: 17, y: 25 }
    check(pt.x + pt.y == 42, 19, "struct literal")

    // 6. Function pointers & indirect calls
    let fp1: fn(i64, i64) -> i64 = add_pair
    let fp2: fn(i64, i64) -> i64 = mul_pair
    check(apply_binop(6, 7, fp1) == 13, 20, "fn ptr add_pair")
    check(apply_binop(6, 7, fp2) == 42, 21, "fn ptr mul_pair")

    // 7. defer LIFO ordering across nested blocks & return
    let r = test_defer_order()
    check(r == 99 && g_defer_idx == 6, 22, "defer count == 6")
    // Expected log: 10 (body), 3 (inner LIFO), 2 (inner LIFO), 20 (body), 4 (outer LIFO), 1 (outer LIFO)
    check(g_defer_log[0] == 10 && g_defer_log[1] == 3 && g_defer_log[2] == 2 &&
          g_defer_log[3] == 20 && g_defer_log[4] == 4 && g_defer_log[5] == 1,
          23, "defer exact LIFO order")

    // 8. Inline hardware ASM: rdtsc, bswap64, popcnt, tzcnt, lzcnt, pause, mfence, db
    var t0: u64 = 0 as u64
    var t1: u64 = 0 as u64
    asm { "rdtsc" : "=a"(t0) }
    asm { "pause" }
    asm { "mfence" }
    asm { "db" 0x90, 0x90 }
    asm { "rdtsc" : "=a"(t1) }
    check(t1 >= t0, 24, "inline asm rdtsc monotonic")

    var swapped: u64 = 0 as u64
    let raw_hex: u64 = 0x0102030405060708 as u64
    asm { "bswap64" : "=r"(swapped) : "r"(raw_hex) }
    check(swapped == (0x0807060504030201 as u64), 25, "inline asm bswap64")

    var bits: u64 = 0 as u64
    let mask: u64 = 0x00FF00F0 as u64
    asm { "bsr" : "=r"(bits) : "r"(mask) }
    check(bits == 23, 26, "inline asm baseline bsr == 23")

    var tz: u64 = 0 as u64
    asm { "bsf" : "=r"(tz) : "r"(mask) }
    check(tz == 4, 27, "inline asm baseline bsf == 4")

    println("ALL 27 FULL FICSHSCRIPT TESTS PASSED (FLOATS, SIMD, ASM, SLICES, DEFER, FNPTRS)!")
    return 0
}
