// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// FicshScript Compiler (ficshc) - Lexer & Pure-Integer IEEE-754 Float Parser

enum TokKind {
    Eof = 0,
    Ident = 1,
    Int = 2,
    Float = 3,      // f64 bits in Tok.val (or f32 if Tok.sub == 1)
    Str = 4,

    // Keywords
    KwFn = 10,
    KwLet = 11,
    KwVar = 12,
    KwConst = 13,
    KwStruct = 14,
    KwUnion = 15,
    KwEnum = 16,
    KwType = 17,
    KwIf = 18,
    KwElse = 19,
    KwWhile = 20,
    KwFor = 21,
    KwIn = 22,
    KwBreak = 23,
    KwContinue = 24,
    KwReturn = 25,
    KwDefer = 26,
    KwTrue = 27,
    KwFalse = 28,
    KwNull = 29,
    KwAs = 30,
    KwSizeof = 31,
    KwAlignof = 32,
    KwOffsetof = 33,
    KwSyscall = 34,
    KwImport = 35,
    KwExtern = 36,
    KwAsm = 37,
    KwStatic = 38,
    KwNoalias = 39,
    KwPub = 40,
    KwComptime = 41,
    KwMatch = 42,
    KwCpuid = 43,
    KwXgetbv = 44,

    // Punctuation & Operators
    LParen = 50,
    RParen = 51,
    LBrace = 52,
    RBrace = 53,
    LBrack = 54,
    RBrack = 55,
    Comma = 56,
    Colon = 57,
    Semi = 58,
    Dot = 59,
    DotDot = 60,    // ..
    Arrow = 61,     // ->
    At = 62,        // @
    Plus = 63,
    Minus = 64,
    Star = 65,
    Slash = 66,
    Percent = 67,
    Amp = 68,
    Pipe = 69,
    Caret = 70,
    Tilde = 71,
    Bang = 72,
    Assign = 73,
    Lt = 74,
    Gt = 75,
    Eq = 76,
    Ne = 77,
    Le = 78,
    Ge = 79,
    Shl = 80,
    Shr = 81,
    And = 82,
    Or = 83,
    PlusEq = 84,
    MinusEq = 85,
    StarEq = 86,
    SlashEq = 87,
    PercentEq = 88,
    OrEq = 89,
    AndEq = 90,
    CaretEq = 91,
    ShlEq = 92,
    ShrEq = 93,
    FatArrow = 94,  // =>
    Ellipsis = 95,  // ...
}

struct Tok {
    kind: i64,
    val: i64,       // int value OR IEEE-754 f64 bits
    ptr: *u8,       // source slice start
    len: i64,       // source slice length
    file: *u8,      // source filename
    line: i64,      // 1-based line
    sub: i64,       // for Float: 1 if explicit f32 suffix, 0 if f64
}

var g_toks: *Tok = 0
var g_tok_cap: i64 = 0
var g_tok_cnt: i64 = 0
var g_tok_pos: i64 = 0

fn lexer_init() {
    g_tok_cap = 131072
    g_toks = mmap_alloc_buf(g_tok_cap, sizeof(Tok)) as *Tok
    g_tok_cnt = 0
    g_tok_pos = 0
}

fn push_tok(kind: i64, val: i64, ptr: *u8, len: i64, file: *u8, line: i64) {
    if g_tok_cnt >= g_tok_cap {
        g_toks = mmap_grow_buf(g_toks as *u8, g_tok_cap, sizeof(Tok), g_tok_cnt + 1, &g_tok_cap) as *Tok
    }
    let idx = g_tok_cnt
    g_tok_cnt += 1
    g_toks[idx].kind = kind
    g_toks[idx].val = val
    g_toks[idx].ptr = ptr
    g_toks[idx].len = len
    g_toks[idx].file = file
    g_toks[idx].line = line
    g_toks[idx].sub = 0
}

// Pure-integer, correctly rounded decimal -> IEEE-754 f64 conversion (exact big-integer
// arithmetic, round half to even, subnormals and overflow to inf).

// A double's halfway point has at most 767 significant digits, so 800 kept digits plus a
// sticky flag for anything nonzero beyond them always round correctly.
const DEC_MAX_DIGITS: i64 = 800
// Base-2^32 limbs per big natural: 4096 bits covers 10^1125 shifted left by 120 bits.
const DEC_BIG_LIMBS: i64 = 128

// Significant digits of the float literal being scanned (see decimal_to_f64_bits).
var g_dec_digits: [DEC_MAX_DIGITS]u8


fn dec_u64_bitlen(v: u64) -> i64 {
    var n: i64 = 0
    var x = v
    while x != (0 as u64) {
        x = x >> 1
        n += 1
    }
    return n
}

// a = a * m + add over the low w limbs (m, add < 2^32).
fn dec_big_mul_add(a: *u64, w: i64, m: u64, add: u64) {
    var carry = add
    var i: i64 = 0
    while i < w {
        let t = a[i] * m + carry
        a[i] = t & (0xFFFFFFFF as u64)
        carry = t >> 32
        i += 1
    }
}

fn dec_big_mul_pow10(a: *u64, w: i64, k_in: i64) {
    var k = k_in
    while k >= 9 {
        dec_big_mul_add(a, w, 1000000000 as u64, 0 as u64)
        k -= 9
    }
    while k > 0 {
        dec_big_mul_add(a, w, 10 as u64, 0 as u64)
        k -= 1
    }
}

fn dec_big_shl(a: *u64, w: i64, sh: i64) {
    let ls = sh >> 5
    let bs = sh & 31
    var i = w - 1
    while i >= 0 {
        var v: u64 = 0 as u64
        let src = i - ls
        if src >= 0 {
            v = (a[src] << bs) & (0xFFFFFFFF as u64)
            if bs != 0 && src >= 1 { v = v | (a[src - 1] >> (32 - bs)) }
        }
        a[i] = v
        i -= 1
    }
}

fn dec_big_shr1(a: *u64, w: i64) {
    var i: i64 = 0
    while i < w {
        var v = a[i] >> 1
        if i + 1 < w { v = v | ((a[i + 1] & (1 as u64)) << 31) }
        a[i] = v
        i += 1
    }
}

fn dec_big_ge(a: *u64, b: *u64, w: i64) -> bool {
    var i = w - 1
    while i >= 0 {
        if a[i] != b[i] { return a[i] > b[i] }
        i -= 1
    }
    return true
}

fn dec_big_sub(a: *u64, b: *u64, w: i64) {
    var borrow: u64 = 0 as u64
    var i: i64 = 0
    while i < w {
        let sub = b[i] + borrow
        if a[i] >= sub {
            a[i] = a[i] - sub
            borrow = 0 as u64
        } else {
            a[i] = (a[i] + ((1 as u64) << 32)) - sub
            borrow = 1 as u64
        }
        i += 1
    }
}

fn dec_big_bitlen(a: *u64, w: i64) -> i64 {
    var i = w - 1
    while i >= 0 {
        if a[i] != (0 as u64) { return i * 32 + dec_u64_bitlen(a[i]) }
        i -= 1
    }
    return 0
}

fn dec_big_bit(a: *u64, k: i64) -> u64 {
    return (a[k >> 5] >> (k & 31)) & (1 as u64)
}

// a = the decimal digits dig[0..nd) (values 0..9), over the low w limbs.
fn dec_big_from_digits(a: *u64, w: i64, dig: *u8, nd: i64) {
    var i: i64 = 0
    while i < nd {
        var chunk: u64 = 0 as u64
        var mul: u64 = 1 as u64
        var j: i64 = 0
        while j < 9 && i < nd {
            chunk = chunk * (10 as u64) + (dig[i] as u64)
            mul = mul * (10 as u64)
            i += 1
            j += 1
        }
        dec_big_mul_add(a, w, mul, chunk)
    }
}

// Round q * 2^e (plus a nonzero fraction below 2^e when `sticky`) to the nearest f64, ties
// to even. When `sticky` is set, q must carry at least 55 significant bits.
fn dec_round_to_f64_bits(q: u64, e: i64, sticky: bool) -> u64 {
    let top = dec_u64_bitlen(q) - 1 + e
    if top > 1023 { return 0x7FF0000000000000 as u64 }
    var lsb = top - 52
    if lsb < -1074 { lsb = -1074 }
    let sh = lsb - e
    var m: u64 = 0 as u64
    if sh <= 0 {
        m = q << (0 - sh)
    } else if sh < 64 {
        m = q >> sh
        let rb = ((q >> (sh - 1)) & (1 as u64)) != (0 as u64)
        var st = sticky
        if sh > 1 && (q << (65 - sh)) != (0 as u64) { st = true }
        if rb && (st || (m & (1 as u64)) != (0 as u64)) { m += 1 as u64 }
    } else if sh == 64 {
        // Only the round bit of q survives: round up unless it is an exact tie with even 0.
        if (q >> 63) != (0 as u64) && (sticky || (q << 1) != (0 as u64)) { m = 1 as u64 }
    }
    if m == (0 as u64) { return 0 as u64 }
    if m >= ((1 as u64) << 53) {
        m = m >> 1
        lsb += 1
    }
    if m < ((1 as u64) << 52) { return m }  // subnormal (lsb == -1074)
    let biased = lsb + 52 + 1023
    if biased >= 2047 { return 0x7FF0000000000000 as u64 }
    return ((biased as u64) << 52) | (m & (0x000FFFFFFFFFFFFF as u64))
}

// Correctly rounded IEEE-754 f64 bits of the decimal dig[0..nd) * 10^exp10. dig holds the
// significant digits (no leading zeros); `sticky` marks nonzero digits dropped after them.
fn decimal_to_f64_bits(dig: *u8, nd: i64, exp10: i64, sticky: bool) -> u64 {
    if nd == 0 { return 0 as u64 }
    if nd + exp10 > 310 { return 0x7FF0000000000000 as u64 }   // >= 10^309
    if nd + exp10 < -324 { return 0 as u64 }                    // < 10^-324, under half of 2^-1074
    var n: [DEC_BIG_LIMBS]u64
    if exp10 >= 0 {
        let w = ((nd + exp10) * 3322) / 32000 + 4
        dec_big_from_digits(&n[0], w, dig, nd)
        dec_big_mul_pow10(&n[0], w, exp10)
        let len = dec_big_bitlen(&n[0], w)
        if len <= 64 {
            let q = n[0] | (n[1] << 32)
            return dec_round_to_f64_bits(q, 0, sticky)
        }
        let sh = len - 64
        var q: u64 = 0 as u64
        var k: i64 = 0
        while k < 64 {
            q = q | (dec_big_bit(&n[0], sh + k) << k)
            k += 1
        }
        var st = sticky
        var j: i64 = 0
        while j < sh && !st {
            if dec_big_bit(&n[0], j) != (0 as u64) { st = true }
            j += 1
        }
        return dec_round_to_f64_bits(q, sh, st)
    }
    // q = floor(N * 2^s / 10^k) lands in [2^55, 2^57); the remainder feeds sticky.
    let k = 0 - exp10
    let bn_est = (nd * 3322) / 1000 + 1
    var bd_est = (k * 3322) / 1000 + 1
    if bn_est > bd_est { bd_est = bn_est }
    let w = (bd_est + 56 + 64) / 32 + 2
    var d: [DEC_BIG_LIMBS]u64
    d[0] = 1 as u64
    dec_big_mul_pow10(&d[0], w, k)
    dec_big_from_digits(&n[0], w, dig, nd)
    let s = dec_big_bitlen(&d[0], w) - dec_big_bitlen(&n[0], w) + 56
    if s > 0 { dec_big_shl(&n[0], w, s) } else { dec_big_shl(&d[0], w, 0 - s) }
    dec_big_shl(&d[0], w, 56)
    var q: u64 = 0 as u64
    var i: i64 = 56
    while i >= 0 {
        if dec_big_ge(&n[0], &d[0], w) {
            dec_big_sub(&n[0], &d[0], w)
            q = q | ((1 as u64) << i)
        }
        dec_big_shr1(&d[0], w)
        i -= 1
    }
    return dec_round_to_f64_bits(q, 0 - s, sticky || dec_big_bitlen(&n[0], w) != 0)
}

fn f64_bits_to_f32_bits(b64: u64) -> u64 {
    let sign = (b64 >> 63) & (1 as u64)
    let exp64 = ((b64 >> 52) & 0x7FF as u64) as i64
    let frac64 = b64 & 0x000FFFFFFFFFFFFF as u64
    if exp64 == 0 {
        return sign << 31
    }
    if exp64 == 2047 {
        return (sign << 31) | (0xFF << 23) as u64
    }
    var exp32 = exp64 - 1023 + 127
    if exp32 <= 0 {
        return sign << 31
    }
    if exp32 >= 255 {
        return (sign << 31) | (0x7F800000 as u64)
    }
    let round_b = (frac64 >> 28) & (1 as u64)
    var frac32 = (frac64 >> 29) + round_b
    if frac32 >= ((1 as u64) << 23) {
        frac32 = 0 as u64
        exp32 += 1
    }
    return (sign << 31) | ((exp32 as u64) << 23) | (frac32 & 0x7FFFFF as u64)
}

// Pure-integer IEEE-754 f64 constant-folding arithmetic (no host float ops)
fn f64_bits_from_i64(n: i64) -> u64 {
    if n == 0 { return 0 as u64 }
    var sign: u64 = 0 as u64
    var mag: u64 = n as u64
    if n < 0 {
        sign = (1 as u64) << 63
        mag = (0 - n) as u64
    }
    var exp: i64 = 52
    let b52: u64 = (1 as u64) << 52
    let b53: u64 = (1 as u64) << 53
    while mag < b52 { mag = mag << 1; exp -= 1 }
    while mag >= b53 { mag = mag >> 1; exp += 1 }
    return sign | (((exp + 1023) as u64) << 52) | (mag & (0x000FFFFFFFFFFFFF as u64))
}

fn f64_bits_to_i64(b: u64) -> i64 {
    let sign = (b >> 63) & (1 as u64)
    let exp = (((b >> 52) & (0x7FF as u64)) as i64) - 1023
    if exp < 0 { return 0 }
    if exp >= 63 {
        if sign != 0 { return (-9223372036854775807) - 1 }
        return 9223372036854775807
    }
    let mant = (b & (0x000FFFFFFFFFFFFF as u64)) | ((1 as u64) << 52)
    var mag: u64 = 0 as u64
    if exp >= 52 { mag = mant << (exp - 52) }
    else         { mag = mant >> (52 - exp) }
    if sign != 0 { return 0 - (mag as i64) }
    return mag as i64
}

fn f64_bits_add(a: u64, b: u64) -> u64 {
    let abs_mask: u64 = 0x7FFFFFFFFFFFFFFF as u64
    if (a & abs_mask) == 0 { return b }
    if (b & abs_mask) == 0 { return a }
    let sa = (a >> 63) & (1 as u64)
    let sb = (b >> 63) & (1 as u64)
    let ea = ((a >> 52) & (0x7FF as u64)) as i64
    let eb = ((b >> 52) & (0x7FF as u64)) as i64
    var ma = (((1 as u64) << 52) | (a & (0x000FFFFFFFFFFFFF as u64))) << 3
    var mb = (((1 as u64) << 52) | (b & (0x000FFFFFFFFFFFFF as u64))) << 3
    var exp = ea
    if ea > eb {
        let d = ea - eb
        if d > 58 { return a }
        mb = mb >> d
    } else if eb > ea {
        let d = eb - ea
        if d > 58 { return b }
        ma = ma >> d
        exp = eb
    }
    var rs = sa
    var rm: u64 = 0 as u64
    if sa == sb {
        rm = ma + mb
    } else if ma >= mb {
        rm = ma - mb
        rs = sa
    } else {
        rm = mb - ma
        rs = sb
    }
    if rm == 0 { return 0 as u64 }
    let b55: u64 = (1 as u64) << 55
    let b56: u64 = (1 as u64) << 56
    while rm >= b56 { rm = rm >> 1; exp += 1 }
    while rm < b55  { rm = rm << 1; exp -= 1 }
    let rnd = (rm >> 2) & (1 as u64)
    var sig = (rm >> 3) + rnd
    if sig >= ((1 as u64) << 53) { sig = sig >> 1; exp += 1 }
    if exp <= 0 { return rs << 63 }
    if exp >= 2047 { return (rs << 63) | (0x7FF0000000000000 as u64) }
    return (rs << 63) | ((exp as u64) << 52) | (sig & (0x000FFFFFFFFFFFFF as u64))
}

fn f64_bits_sub(a: u64, b: u64) -> u64 {
    return f64_bits_add(a, b ^ ((1 as u64) << 63))
}

fn f64_bits_mul(a: u64, b: u64) -> u64 {
    let rs = ((a ^ b) >> 63) & (1 as u64)
    let abs_mask: u64 = 0x7FFFFFFFFFFFFFFF as u64
    if (a & abs_mask) == 0 || (b & abs_mask) == 0 { return rs << 63 }
    let ea = ((a >> 52) & (0x7FF as u64)) as i64
    let eb = ((b >> 52) & (0x7FF as u64)) as i64
    let ma = ((1 as u64) << 52) | (a & (0x000FFFFFFFFFFFFF as u64))
    let mb = ((1 as u64) << 52) | (b & (0x000FFFFFFFFFFFFF as u64))
    let mask26: u64 = 0x3FFFFFF as u64
    let a_hi = ma >> 26
    let a_lo = ma & mask26
    let b_hi = mb >> 26
    let b_lo = mb & mask26
    let p_hh = (a_hi * b_hi) << 2
    let p_mid = ((a_hi * b_lo) + (a_lo * b_hi)) >> 24
    let p_ll = (a_lo * b_lo) >> 50
    var prod = p_hh + p_mid + p_ll
    var exp = ea + eb - 1023
    if prod >= ((1 as u64) << 55) { prod = prod >> 1; exp += 1 }
    let rnd = (prod >> 1) & (1 as u64)
    var sig = (prod >> 2) + rnd
    if sig >= ((1 as u64) << 53) { sig = sig >> 1; exp += 1 }
    if exp <= 0 { return rs << 63 }
    if exp >= 2047 { return (rs << 63) | (0x7FF0000000000000 as u64) }
    return (rs << 63) | ((exp as u64) << 52) | (sig & (0x000FFFFFFFFFFFFF as u64))
}

fn f64_bits_div(a: u64, b: u64) -> u64 {
    let rs = ((a ^ b) >> 63) & (1 as u64)
    let abs_mask: u64 = 0x7FFFFFFFFFFFFFFF as u64
    if (a & abs_mask) == 0 { return rs << 63 }
    if (b & abs_mask) == 0 { return (rs << 63) | (0x7FF0000000000000 as u64) }
    let ea = ((a >> 52) & (0x7FF as u64)) as i64
    let eb = ((b >> 52) & (0x7FF as u64)) as i64
    var rem = ((1 as u64) << 52) | (a & (0x000FFFFFFFFFFFFF as u64))
    let mb  = ((1 as u64) << 52) | (b & (0x000FFFFFFFFFFFFF as u64))
    var exp = ea - eb + 1023
    if rem < mb { rem = rem << 1; exp -= 1 }
    var q: u64 = 0 as u64
    var step: i64 = 0
    while step < 54 {
        q = q << 1
        if rem >= mb {
            rem = rem - mb
            q = q | (1 as u64)
        }
        rem = rem << 1
        step += 1
    }
    let rnd = q & (1 as u64)
    var sig = (q >> 1) + rnd
    if sig >= ((1 as u64) << 53) { sig = sig >> 1; exp += 1 }
    if exp <= 0 { return rs << 63 }
    if exp >= 2047 { return (rs << 63) | (0x7FF0000000000000 as u64) }
    return (rs << 63) | ((exp as u64) << 52) | (sig & (0x000FFFFFFFFFFFFF as u64))
}

fn is_alpha(c: u8) -> bool {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_'
}

fn is_digit(c: u8) -> bool {
    return c >= '0' && c <= '9'
}

fn is_alnum(c: u8) -> bool {
    return is_alpha(c) || is_digit(c)
}

fn hex_val(c: u8) -> i64 {
    if c >= '0' && c <= '9' { return (c - '0') as i64 }
    if c >= 'a' && c <= 'f' { return (c - 'a' + 10) as i64 }
    if c >= 'A' && c <= 'F' { return (c - 'A' + 10) as i64 }
    return -1
}

fn lookup_kw(p: *u8, len: i64) -> i64 {
    if str_eq_cstr(p, len, "fn")       { return TokKind.KwFn }
    if str_eq_cstr(p, len, "let")      { return TokKind.KwLet }
    if str_eq_cstr(p, len, "var")      { return TokKind.KwVar }
    if str_eq_cstr(p, len, "const")    { return TokKind.KwConst }
    if str_eq_cstr(p, len, "struct")   { return TokKind.KwStruct }
    if str_eq_cstr(p, len, "union")    { return TokKind.KwUnion }
    if str_eq_cstr(p, len, "enum")     { return TokKind.KwEnum }
    if str_eq_cstr(p, len, "type")     { return TokKind.KwType }
    if str_eq_cstr(p, len, "if")       { return TokKind.KwIf }
    if str_eq_cstr(p, len, "else")     { return TokKind.KwElse }
    if str_eq_cstr(p, len, "while")    { return TokKind.KwWhile }
    if str_eq_cstr(p, len, "for")      { return TokKind.KwFor }
    if str_eq_cstr(p, len, "in")       { return TokKind.KwIn }
    if str_eq_cstr(p, len, "break")    { return TokKind.KwBreak }
    if str_eq_cstr(p, len, "continue") { return TokKind.KwContinue }
    if str_eq_cstr(p, len, "return")   { return TokKind.KwReturn }
    if str_eq_cstr(p, len, "defer")    { return TokKind.KwDefer }
    if str_eq_cstr(p, len, "true")     { return TokKind.KwTrue }
    if str_eq_cstr(p, len, "false")    { return TokKind.KwFalse }
    if str_eq_cstr(p, len, "null")     { return TokKind.KwNull }
    if str_eq_cstr(p, len, "as")       { return TokKind.KwAs }
    if str_eq_cstr(p, len, "sizeof")   { return TokKind.KwSizeof }
    if str_eq_cstr(p, len, "alignof")  { return TokKind.KwAlignof }
    if str_eq_cstr(p, len, "offsetof") { return TokKind.KwOffsetof }
    if str_eq_cstr(p, len, "syscall")  { return TokKind.KwSyscall }
    if str_eq_cstr(p, len, "import")   { return TokKind.KwImport }
    if str_eq_cstr(p, len, "extern")   { return TokKind.KwExtern }
    if str_eq_cstr(p, len, "asm")      { return TokKind.KwAsm }
    if str_eq_cstr(p, len, "static")   { return TokKind.KwStatic }
    if str_eq_cstr(p, len, "noalias")  { return TokKind.KwNoalias }
    if str_eq_cstr(p, len, "pub")      { return TokKind.KwPub }
    if str_eq_cstr(p, len, "comptime") { return TokKind.KwComptime }
    if str_eq_cstr(p, len, "match")    { return TokKind.KwMatch }
    if str_eq_cstr(p, len, "__cpuid")  { return TokKind.KwCpuid }
    if str_eq_cstr(p, len, "__xgetbv") { return TokKind.KwXgetbv }
    return TokKind.Ident
}

fn lex_source(src: *u8, len: i64, file: *u8) {
    var i: i64 = 0
    var line: i64 = 1
    while i < len {
        let c = src[i]
        if c == '\n' {
            line += 1
            i += 1
            continue
        }
        if c <= ' ' {
            i += 1
            continue
        }
        // Comments
        if c == '/' && i + 1 < len {
            if src[i + 1] == '/' {
                i += 2
                while i < len && src[i] != '\n' {
                    i += 1
                }
                continue
            }
            if src[i + 1] == '*' {
                i += 2
                while i + 1 < len && !(src[i] == '*' && src[i + 1] == '/') {
                    if src[i] == '\n' { line += 1 }
                    i += 1
                }
                i += 2
                continue
            }
        }
        // Ident / Keyword
        if is_alpha(c) {
            let start = i
            while i < len && is_alnum(src[i]) {
                i += 1
            }
            let kw = lookup_kw(src + start, i - start)
            push_tok(kw, 0, src + start, i - start, file, line)
            continue
        }
        // Number literal (int or float)
        if is_digit(c) {
            let start = i
            // Hex 0x or Bin 0b
            if c == '0' && i + 1 < len && (src[i + 1] == 'x' || src[i + 1] == 'X') {
                i += 2
                var val: u64 = 0 as u64
                var hdigits: i64 = 0
                while i < len {
                    if src[i] == '_' { i += 1; continue }
                    let hv = hex_val(src[i])
                    if hv < 0 { break }
                    val = (val << 4) | (hv as u64)
                    hdigits += 1
                    i += 1
                }
                if hdigits == 0 {
                    die_at(file, line, "invalid hex literal: expected at least one hex digit")
                }
                push_tok(TokKind.Int, val as i64, src + start, i - start, file, line)
                continue
            }
            if c == '0' && i + 1 < len && (src[i + 1] == 'b' || src[i + 1] == 'B') {
                i += 2
                var val: u64 = 0 as u64
                var bdigits: i64 = 0
                while i < len {
                    if src[i] == '_' { i += 1; continue }
                    if src[i] != '0' && src[i] != '1' { break }
                    val = (val << 1) | ((src[i] - '0') as u64)
                    bdigits += 1
                    i += 1
                }
                if bdigits == 0 {
                    die_at(file, line, "invalid binary literal: expected at least one binary digit")
                }
                push_tok(TokKind.Int, val as i64, src + start, i - start, file, line)
                continue
            }
            // Decimal int or float: full 64-bit int_val, plus the float's significant digits
            // (leading zeros skipped) in g_dec_digits for exact conversion.
            var int_val: u64 = 0 as u64
            var nd: i64 = 0
            var exp10: i64 = 0
            var dropped_nonzero: bool = false
            var is_float: bool = false
            while i < len && (is_digit(src[i]) || src[i] == '_') {
                if src[i] != '_' {
                    let d = (src[i] - '0') as u64
                    int_val = int_val * (10 as u64) + d
                    if nd == 0 && d == (0 as u64) {
                        // leading zero
                    } else if nd < DEC_MAX_DIGITS {
                        g_dec_digits[nd] = d as u8
                        nd += 1
                    } else {
                        exp10 += 1
                        if d != (0 as u64) { dropped_nonzero = true }
                    }
                }
                i += 1
            }
            // Fractional part (avoid '..' range operator)
            if i + 1 < len && src[i] == '.' && is_digit(src[i + 1]) {
                is_float = true
                i += 1
                while i < len && (is_digit(src[i]) || src[i] == '_') {
                    if src[i] != '_' {
                        let d = (src[i] - '0') as u64
                        if nd == 0 && d == (0 as u64) {
                            exp10 -= 1
                        } else if nd < DEC_MAX_DIGITS {
                            g_dec_digits[nd] = d as u8
                            nd += 1
                            exp10 -= 1
                        } else if d != (0 as u64) {
                            dropped_nonzero = true
                        }
                    }
                    i += 1
                }
            }
            // Exponent part e/E (magnitude saturates; anything past 10^100000 is inf or 0 anyway)
            if i < len && (src[i] == 'e' || src[i] == 'E') {
                is_float = true
                i += 1
                var esign: i64 = 1
                if i < len && src[i] == '-' { esign = -1; i += 1 }
                else if i < len && src[i] == '+' { i += 1 }
                var ev: i64 = 0
                while i < len && is_digit(src[i]) {
                    if ev < 100000 { ev = ev * 10 + ((src[i] - '0') as i64) }
                    i += 1
                }
                exp10 += esign * ev
            }
            // Optional f32 / f64 suffix
            var is_f32: i64 = 0
            if i + 2 < len && src[i] == 'f' && src[i + 1] == '3' && src[i + 2] == '2' {
                is_float = true
                is_f32 = 1
                i += 3
            } else if i + 2 < len && src[i] == 'f' && src[i + 1] == '6' && src[i + 2] == '4' {
                is_float = true
                i += 3
            }
            if is_float {
                let bits = decimal_to_f64_bits(&g_dec_digits[0], nd, exp10, dropped_nonzero)
                push_tok(TokKind.Float, bits as i64, src + start, i - start, file, line)
                g_toks[g_tok_cnt - 1].sub = is_f32
            } else {
                push_tok(TokKind.Int, int_val as i64, src + start, i - start, file, line)
            }
            continue
        }
        // String literal
        if c == '"' {
            i += 1
            let start = i
            while i < len && src[i] != '"' {
                if src[i] == '\\' && i + 1 < len {
                    i += 2
                    continue
                }
                if src[i] == '\n' { line += 1 }
                i += 1
            }
            if i >= len {
                die_at(file, line, "unterminated string literal")
            }
            push_tok(TokKind.Str, 0, src + start, i - start, file, line)
            i += 1
            continue
        }
        // Char literal
        if c == '\'' {
            let start = i
            i += 1
            if i >= len { die_at(file, line, "unterminated char literal") }
            var ch: i64 = src[i] as i64
            i += 1
            if ch == '\\' {
                if i >= len { die_at(file, line, "unterminated char escape") }
                let e = src[i]
                i += 1
                if e == 'n' { ch = 10 }
                else if e == 't' { ch = 9 }
                else if e == 'r' { ch = 13 }
                else if e == '0' { ch = 0 }
                else { ch = e as i64 }
            }
            if i >= len || src[i] != '\'' {
                die_at(file, line, "expected closing quote on char literal")
            }
            i += 1
            push_tok(TokKind.Int, ch, src + start, i - start, file, line)
            continue
        }

        // 3-char & 2-char operators
        var c1: u8 = 0 as u8
        var c2: u8 = 0 as u8
        if i + 1 < len { c1 = src[i + 1] }
        if i + 2 < len { c2 = src[i + 2] }

        if c == '<' && c1 == '<' && c2 == '=' { push_tok(TokKind.ShlEq, 0, src + i, 3, file, line); i += 3; continue }
        if c == '>' && c1 == '>' && c2 == '=' { push_tok(TokKind.ShrEq, 0, src + i, 3, file, line); i += 3; continue }
        if c == '.' && c1 == '.' && c2 == '.' { push_tok(TokKind.Ellipsis, 0, src + i, 3, file, line); i += 3; continue }

        if c == '.' && c1 == '.' { push_tok(TokKind.DotDot, 0, src + i, 2, file, line); i += 2; continue }
        if c == '-' && c1 == '>' { push_tok(TokKind.Arrow,  0, src + i, 2, file, line); i += 2; continue }
        if c == '=' && c1 == '>' { push_tok(TokKind.FatArrow, 0, src + i, 2, file, line); i += 2; continue }
        if c == '=' && c1 == '=' { push_tok(TokKind.Eq,     0, src + i, 2, file, line); i += 2; continue }
        if c == '!' && c1 == '=' { push_tok(TokKind.Ne,     0, src + i, 2, file, line); i += 2; continue }
        if c == '<' && c1 == '=' { push_tok(TokKind.Le,     0, src + i, 2, file, line); i += 2; continue }
        if c == '>' && c1 == '=' { push_tok(TokKind.Ge,     0, src + i, 2, file, line); i += 2; continue }
        if c == '<' && c1 == '<' { push_tok(TokKind.Shl,    0, src + i, 2, file, line); i += 2; continue }
        if c == '>' && c1 == '>' { push_tok(TokKind.Shr,    0, src + i, 2, file, line); i += 2; continue }
        if c == '&' && c1 == '&' { push_tok(TokKind.And,    0, src + i, 2, file, line); i += 2; continue }
        if c == '|' && c1 == '|' { push_tok(TokKind.Or,     0, src + i, 2, file, line); i += 2; continue }
        if c == '+' && c1 == '=' { push_tok(TokKind.PlusEq, 0, src + i, 2, file, line); i += 2; continue }
        if c == '-' && c1 == '=' { push_tok(TokKind.MinusEq,0, src + i, 2, file, line); i += 2; continue }
        if c == '*' && c1 == '=' { push_tok(TokKind.StarEq, 0, src + i, 2, file, line); i += 2; continue }
        if c == '/' && c1 == '=' { push_tok(TokKind.SlashEq,0, src + i, 2, file, line); i += 2; continue }
        if c == '%' && c1 == '=' { push_tok(TokKind.PercentEq,0, src + i, 2, file, line); i += 2; continue }
        if c == '|' && c1 == '=' { push_tok(TokKind.OrEq,   0, src + i, 2, file, line); i += 2; continue }
        if c == '&' && c1 == '=' { push_tok(TokKind.AndEq,  0, src + i, 2, file, line); i += 2; continue }
        if c == '^' && c1 == '=' { push_tok(TokKind.CaretEq,0, src + i, 2, file, line); i += 2; continue }

        // Single-char tokens
        var tk: i64 = -1
        if c == '(' { tk = TokKind.LParen }
        else if c == ')' { tk = TokKind.RParen }
        else if c == '{' { tk = TokKind.LBrace }
        else if c == '}' { tk = TokKind.RBrace }
        else if c == '[' { tk = TokKind.LBrack }
        else if c == ']' { tk = TokKind.RBrack }
        else if c == ',' { tk = TokKind.Comma }
        else if c == ':' { tk = TokKind.Colon }
        else if c == ';' { tk = TokKind.Semi }
        else if c == '.' { tk = TokKind.Dot }
        else if c == '@' { tk = TokKind.At }
        else if c == '+' { tk = TokKind.Plus }
        else if c == '-' { tk = TokKind.Minus }
        else if c == '*' { tk = TokKind.Star }
        else if c == '/' { tk = TokKind.Slash }
        else if c == '%' { tk = TokKind.Percent }
        else if c == '&' { tk = TokKind.Amp }
        else if c == '|' { tk = TokKind.Pipe }
        else if c == '^' { tk = TokKind.Caret }
        else if c == '~' { tk = TokKind.Tilde }
        else if c == '!' { tk = TokKind.Bang }
        else if c == '=' { tk = TokKind.Assign }
        else if c == '<' { tk = TokKind.Lt }
        else if c == '>' { tk = TokKind.Gt }

        if tk < 0 {
            die_at_tok_text(file, line, "unexpected character", src + i, 1)
        }
        push_tok(tk, 0, src + i, 1, file, line)
        i += 1
    }
}

fn lex_finish() {
    push_tok(TokKind.Eof, 0, null as *u8, 0, null as *u8, 0)
}

fn cur_tok() -> *Tok {
    return &g_toks[g_tok_pos]
}

fn tok_kind() -> i64 {
    return g_toks[g_tok_pos].kind
}

fn peek_kind(delta: i64) -> i64 {
    let idx = g_tok_pos + delta
    if idx >= g_tok_cnt {
        return TokKind.Eof
    }
    return g_toks[idx].kind
}

fn tok_adv() {
    if g_tok_pos + 1 < g_tok_cnt {
        g_tok_pos += 1
    }
}

fn tok_die(msg: *u8) {
    let t = cur_tok()
    die_at_tok_text(t.file, t.line, msg, t.ptr, t.len)
}

fn tok_expect(k: i64, msg: *u8) {
    if tok_kind() != k {
        tok_die(msg)
    }
    tok_adv()
}

fn skip_semis() {
    while tok_kind() == TokKind.Semi {
        tok_adv()
    }
}
