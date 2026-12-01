// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// FicshScript Core Verification Test Suite (compiled by Rung 3: fs1)
// =============================================================================

import std.test_noop

const MAGIC = (10 + 11) * 2
const ARR_N = 8

enum Color {
    Red = 1,
    Green,
    Blue = 10,
}

struct Vec2 {
    x: i64,
    y: i64,
}

struct Box {
    pos: Vec2,
    tag: u8,
    vals: [ARR_N]i32,
}

var g_counter: i64 = 0
static var g_buf: [64]u8 = 0

fn write_str(s: *u8, len: i64) {
    syscall(1, 1, s, len)
}

fn cstr_len(s: *u8) -> i64 {
    var n: i64 = 0
    while s[n] != 0 {
        n += 1
    }
    return n
}

fn println(s: *u8) {
    write_str(s, cstr_len(s))
    write_str("\n", 1)
}

fn fail(code: i64, msg: *u8) {
    write_str("FAIL: ", 6)
    println(msg)
    syscall(60, code)
}

fn assert_eq(got: i64, want: i64, code: i64, msg: *u8) {
    if got != want {
        fail(code, msg)
    }
}

fn fib(n: i64) -> i64 {
    if n <= 1 {
        return n
    }
    return fib(n - 1) + fib(n - 2)
}

fn bump_global(delta: i64) -> i64 {
    g_counter += delta
    return g_counter
}

fn sum6(a: i64, b: i64, c: i64, d: i64, e: i64, f: i64) -> i64 {
    return a + b * 2 + c * 3 + d * 4 + e * 5 + f * 6
}

fn mutate_box(b: *Box) {
    b.pos.x += 100
    b.pos.y *= 3
    b.tag = 0xAB as u8
    var i: i64 = 0
    while i < ARR_N {
        b.vals[i] = (i * i) as i32
        i += 1
    }
}

@inline(always)
fn main(argc: i64, argv: **u8) -> i64 {
    // 1. Constants, enums & arithmetic precedence
    assert_eq(MAGIC, 42, 1, "MAGIC const")
    assert_eq(Color.Red + Color.Green + Color.Blue, 13, 2, "enum values")
    assert_eq(2 + 3 * 4 - 10 / 2, 9, 3, "precedence")
    assert_eq(-17 % 5, -2, 4, "signed modulo")
    assert_eq((1 << 10) >> 3, 128, 5, "bit shifts")
    assert_eq((0xF0 & 0x3C) | (0x0F ^ 0x05), 0x3A, 6, "bitwise ops")

    // 2. Recursion & 6-arg calling convention
    assert_eq(fib(10), 55, 7, "fib(10)")
    assert_eq(sum6(1, 2, 3, 4, 5, 6), 91, 8, "6-arg call")

    // 3. Loops, break, continue, short-circuit && / ||
    var acc: i64 = 0
    var i: i64 = 0
    while i < 20 {
        i += 1
        if i % 2 == 0 {
            continue
        }
        if i > 11 {
            break
        }
        acc += i
    }
    assert_eq(acc, 36, 9, "while/break/continue (1+3+5+7+9+11)")

    // Short-circuit safety: RHS must not run!
    var p_null: *i64 = null as *i64
    if p_null != null && *p_null == 123 {
        fail(10, "short-circuit && failed")
    }
    if true || *p_null == 123 {
        // ok
    } else {
        fail(11, "short-circuit || failed")
    }

    // 4. Globals & block scoping
    assert_eq(bump_global(7), 7, 12, "global 1")
    assert_eq(bump_global(5), 12, 13, "global 2")
    let shadowed: i64 = 10
    {
        let shadowed: i64 = 99
        assert_eq(shadowed, 99, 14, "inner shadow")
    }
    assert_eq(shadowed, 10, 15, "outer shadow preserved")

    // 5. Structs, nested fields, pointers, arrays, sizeof, struct copy
    var b1: Box
    b1.pos.x = 5
    b1.pos.y = 7
    mutate_box(&b1)
    assert_eq(b1.pos.x, 105, 16, "struct ptr mutate x")
    assert_eq(b1.pos.y, 21, 17, "struct ptr mutate y")
    assert_eq(b1.tag as i64, 0xAB, 18, "u8 field zero-ext")
    assert_eq(b1.vals[7] as i64, 49, 19, "struct array field")

    var b2: Box = b1
    b2.pos.x = 999
    assert_eq(b1.pos.x, 105, 20, "struct copy independent")
    assert_eq(b2.vals[6] as i64, 36, 21, "struct copy preserved array")

    // 6. Pointer arithmetic & narrowing casts
    let p0: *i32 = &b1.vals[0]
    let p5: *i32 = p0 + 5
    assert_eq(*p5 as i64, 25, 22, "ptr + 5 scaling")
    assert_eq(p5 - p0, 5, 23, "ptr - ptr scaling")
    assert_eq((255 as i8) as i64, -1, 24, "i8 sign extension")
    assert_eq((255 as u8) as i64, 255, 25, "u8 zero extension")

    // 7. mmap syscall + argv check
    let mem: *u8 = syscall(9, 0, 4096, 3, 0x22, -1, 0) as *u8
    mem[0] = 'O' as u8
    mem[1] = 'K' as u8
    mem[2] = 0 as u8
    assert_eq(mem[0] as i64, 79, 26, "mmap write/read")
    assert_eq(argc >= 1, 1, 27, "argc >= 1")
    assert_eq(cstr_len(argv[0]) > 0, 1, 28, "argv[0] non-empty")

    println("ALL FS1 CORE COMPILER TESTS PASSED!")
    return 0
}
