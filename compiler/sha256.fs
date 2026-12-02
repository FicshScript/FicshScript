// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// FicshScript Compiler (ficshc) — Pure FIPS 180-4 SHA-256 Implementation
// =============================================================================
// Zero external dependencies! Powers deterministic Mach-O LC_UUID and
// ad-hoc LC_CODE_SIGNATURE 4KB page hashing for macOS (x86-64 & Apple Silicon).
// =============================================================================

const SHA256_K: [64]u32 = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]

struct Sha256Ctx {
    h: [8]u32,
    buf: [64]u8,
    buf_len: i64,
    total_len: u64,
}

@inline(always)
fn sha256_rotr(x: u32, n: u32) -> u32 {
    return (x >> n) | (x << ((32 as u32) - n))
}

fn sha256_init(ctx: *Sha256Ctx) {
    ctx.h[0] = 0x6a09e667 as u32
    ctx.h[1] = 0xbb67ae85 as u32
    ctx.h[2] = 0x3c6ef372 as u32
    ctx.h[3] = 0xa54ff53a as u32
    ctx.h[4] = 0x510e527f as u32
    ctx.h[5] = 0x9b05688c as u32
    ctx.h[6] = 0x1f83d9ab as u32
    ctx.h[7] = 0x5be0cd19 as u32
    ctx.buf_len = 0
    ctx.total_len = 0 as u64
}

fn sha256_compress(ctx: *Sha256Ctx, block: *u8) {
    var w: [64]u32
    var i: i64 = 0
    while i < 16 {
        let j = i * 4
        w[i] = ((block[j] as u32) << (24 as u32)) |
               ((block[j + 1] as u32) << (16 as u32)) |
               ((block[j + 2] as u32) << (8 as u32)) |
               (block[j + 3] as u32)
        i += 1
    }
    while i < 64 {
        let s0 = sha256_rotr(w[i - 15], 7 as u32) ^ sha256_rotr(w[i - 15], 18 as u32) ^ (w[i - 15] >> (3 as u32))
        let s1 = sha256_rotr(w[i - 2], 17 as u32) ^ sha256_rotr(w[i - 2], 19 as u32) ^ (w[i - 2] >> (10 as u32))
        w[i] = w[i - 16] + s0 + w[i - 7] + s1
        i += 1
    }

    var a = ctx.h[0]
    var b = ctx.h[1]
    var c = ctx.h[2]
    var d = ctx.h[3]
    var e = ctx.h[4]
    var f = ctx.h[5]
    var g = ctx.h[6]
    var h = ctx.h[7]

    i = 0
    while i < 64 {
        let S1 = sha256_rotr(e, 6 as u32) ^ sha256_rotr(e, 11 as u32) ^ sha256_rotr(e, 25 as u32)
        let ch = (e & f) ^ ((~e) & g)
        let temp1 = h + S1 + ch + SHA256_K[i] + w[i]
        let S0 = sha256_rotr(a, 2 as u32) ^ sha256_rotr(a, 13 as u32) ^ sha256_rotr(a, 22 as u32)
        let maj = (a & b) ^ (a & c) ^ (b & c)
        let temp2 = S0 + maj

        h = g
        g = f
        f = e
        e = d + temp1
        d = c
        c = b
        b = a
        a = temp1 + temp2
        i += 1
    }

    ctx.h[0] = ctx.h[0] + a
    ctx.h[1] = ctx.h[1] + b
    ctx.h[2] = ctx.h[2] + c
    ctx.h[3] = ctx.h[3] + d
    ctx.h[4] = ctx.h[4] + e
    ctx.h[5] = ctx.h[5] + f
    ctx.h[6] = ctx.h[6] + g
    ctx.h[7] = ctx.h[7] + h
}

fn sha256_update(ctx: *Sha256Ctx, data: *u8, len: i64) {
    if len <= 0 { return }
    ctx.total_len = ctx.total_len + (len as u64)
    var pos: i64 = 0

    if ctx.buf_len > 0 {
        var need = 64 - ctx.buf_len
        if len < need {
            mem_copy(&ctx.buf[ctx.buf_len], data, len)
            ctx.buf_len += len
            return
        }
        mem_copy(&ctx.buf[ctx.buf_len], data, need)
        sha256_compress(ctx, &ctx.buf[0])
        ctx.buf_len = 0
        pos = need
    }

    while pos + 64 <= len {
        sha256_compress(ctx, data + pos)
        pos += 64
    }

    let rem = len - pos
    if rem > 0 {
        mem_copy(&ctx.buf[0], data + pos, rem)
        ctx.buf_len = rem
    }
}

fn sha256_final(ctx: *Sha256Ctx, out: *u8) {
    let total_bits: u64 = ctx.total_len << (3 as u64)
    ctx.buf[ctx.buf_len] = 0x80 as u8
    ctx.buf_len += 1

    if ctx.buf_len > 56 {
        while ctx.buf_len < 64 {
            ctx.buf[ctx.buf_len] = 0 as u8
            ctx.buf_len += 1
        }
        sha256_compress(ctx, &ctx.buf[0])
        ctx.buf_len = 0
    }

    while ctx.buf_len < 56 {
        ctx.buf[ctx.buf_len] = 0 as u8
        ctx.buf_len += 1
    }

    // 64-bit big-endian bit length
    ctx.buf[56] = ((total_bits >> (56 as u64)) & (0xFF as u64)) as u8
    ctx.buf[57] = ((total_bits >> (48 as u64)) & (0xFF as u64)) as u8
    ctx.buf[58] = ((total_bits >> (40 as u64)) & (0xFF as u64)) as u8
    ctx.buf[59] = ((total_bits >> (32 as u64)) & (0xFF as u64)) as u8
    ctx.buf[60] = ((total_bits >> (24 as u64)) & (0xFF as u64)) as u8
    ctx.buf[61] = ((total_bits >> (16 as u64)) & (0xFF as u64)) as u8
    ctx.buf[62] = ((total_bits >> (8 as u64)) & (0xFF as u64)) as u8
    ctx.buf[63] = (total_bits & (0xFF as u64)) as u8
    sha256_compress(ctx, &ctx.buf[0])

    var i: i64 = 0
    while i < 8 {
        let v = ctx.h[i]
        out[i * 4]     = ((v >> (24 as u32)) & (0xFF as u32)) as u8
        out[i * 4 + 1] = ((v >> (16 as u32)) & (0xFF as u32)) as u8
        out[i * 4 + 2] = ((v >> (8 as u32)) & (0xFF as u32)) as u8
        out[i * 4 + 3] = (v & (0xFF as u32)) as u8
        i += 1
    }
}

fn sha256_digest(data: *u8, len: i64, out: *u8) {
    var ctx: Sha256Ctx
    sha256_init(&ctx)
    sha256_update(&ctx, data, len)
    sha256_final(&ctx, out)
}
