// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

#[inline(always)]
fn rotl32(v: u32, n: u32) -> u32 {
    (v << n) | (v >> (32 - n))
}

#[inline(always)]
fn xor_u32_le(dst: &mut [u8], off: usize, v: u32) {
    dst[off] ^= (v & 0xFF) as u8;
    dst[off + 1] ^= ((v >> 8) & 0xFF) as u8;
    dst[off + 2] ^= ((v >> 16) & 0xFF) as u8;
    dst[off + 3] ^= ((v >> 24) & 0xFF) as u8;
}

#[inline(never)]
fn chacha20_xor(buf: &mut [u8], blocks: usize, reps: usize, key: &[u32; 8], nonce: &[u32; 3]) {
    let (c0, c1, c2, c3): (u32, u32, u32, u32) = (0x61707865, 0x3320646e, 0x79622d32, 0x6b206574);
    let (k0, k1, k2, k3) = (key[0], key[1], key[2], key[3]);
    let (k4, k5, k6, k7) = (key[4], key[5], key[6], key[7]);
    let (n0, n1, n2) = (nonce[0], nonce[1], nonce[2]);

    let mut counter: u32 = 1;
    for _ in 0..reps {
        for blk in 0..blocks {
            let (mut x0, mut x1, mut x2, mut x3) = (c0, c1, c2, c3);
            let (mut x4, mut x5, mut x6, mut x7) = (k0, k1, k2, k3);
            let (mut x8, mut x9, mut x10, mut x11) = (k4, k5, k6, k7);
            let (mut x12, mut x13, mut x14, mut x15) = (counter, n0, n1, n2);

            for _ in 0..10 {
                x0 = x0.wrapping_add(x4); x12 = rotl32(x12 ^ x0, 16);
                x8 = x8.wrapping_add(x12); x4 = rotl32(x4 ^ x8, 12);
                x0 = x0.wrapping_add(x4); x12 = rotl32(x12 ^ x0, 8);
                x8 = x8.wrapping_add(x12); x4 = rotl32(x4 ^ x8, 7);

                x1 = x1.wrapping_add(x5); x13 = rotl32(x13 ^ x1, 16);
                x9 = x9.wrapping_add(x13); x5 = rotl32(x5 ^ x9, 12);
                x1 = x1.wrapping_add(x5); x13 = rotl32(x13 ^ x1, 8);
                x9 = x9.wrapping_add(x13); x5 = rotl32(x5 ^ x9, 7);

                x2 = x2.wrapping_add(x6); x14 = rotl32(x14 ^ x2, 16);
                x10 = x10.wrapping_add(x14); x6 = rotl32(x6 ^ x10, 12);
                x2 = x2.wrapping_add(x6); x14 = rotl32(x14 ^ x2, 8);
                x10 = x10.wrapping_add(x14); x6 = rotl32(x6 ^ x10, 7);

                x3 = x3.wrapping_add(x7); x15 = rotl32(x15 ^ x3, 16);
                x11 = x11.wrapping_add(x15); x7 = rotl32(x7 ^ x11, 12);
                x3 = x3.wrapping_add(x7); x15 = rotl32(x15 ^ x3, 8);
                x11 = x11.wrapping_add(x15); x7 = rotl32(x7 ^ x11, 7);

                x0 = x0.wrapping_add(x5); x15 = rotl32(x15 ^ x0, 16);
                x10 = x10.wrapping_add(x15); x5 = rotl32(x5 ^ x10, 12);
                x0 = x0.wrapping_add(x5); x15 = rotl32(x15 ^ x0, 8);
                x10 = x10.wrapping_add(x15); x5 = rotl32(x5 ^ x10, 7);

                x1 = x1.wrapping_add(x6); x12 = rotl32(x12 ^ x1, 16);
                x11 = x11.wrapping_add(x12); x6 = rotl32(x6 ^ x11, 12);
                x1 = x1.wrapping_add(x6); x12 = rotl32(x12 ^ x1, 8);
                x11 = x11.wrapping_add(x12); x6 = rotl32(x6 ^ x11, 7);

                x2 = x2.wrapping_add(x7); x13 = rotl32(x13 ^ x2, 16);
                x8 = x8.wrapping_add(x13); x7 = rotl32(x7 ^ x8, 12);
                x2 = x2.wrapping_add(x7); x13 = rotl32(x13 ^ x2, 8);
                x8 = x8.wrapping_add(x13); x7 = rotl32(x7 ^ x8, 7);

                x3 = x3.wrapping_add(x4); x14 = rotl32(x14 ^ x3, 16);
                x9 = x9.wrapping_add(x14); x4 = rotl32(x4 ^ x9, 12);
                x3 = x3.wrapping_add(x4); x14 = rotl32(x14 ^ x3, 8);
                x9 = x9.wrapping_add(x14); x4 = rotl32(x4 ^ x9, 7);
            }

            let off = blk * 64;
            let chunk = &mut buf[off..off + 64];
            xor_u32_le(chunk, 0,  x0.wrapping_add(c0));
            xor_u32_le(chunk, 4,  x1.wrapping_add(c1));
            xor_u32_le(chunk, 8,  x2.wrapping_add(c2));
            xor_u32_le(chunk, 12, x3.wrapping_add(c3));
            xor_u32_le(chunk, 16, x4.wrapping_add(k0));
            xor_u32_le(chunk, 20, x5.wrapping_add(k1));
            xor_u32_le(chunk, 24, x6.wrapping_add(k2));
            xor_u32_le(chunk, 28, x7.wrapping_add(k3));
            xor_u32_le(chunk, 32, x8.wrapping_add(k4));
            xor_u32_le(chunk, 36, x9.wrapping_add(k5));
            xor_u32_le(chunk, 40, x10.wrapping_add(k6));
            xor_u32_le(chunk, 44, x11.wrapping_add(k7));
            xor_u32_le(chunk, 48, x12.wrapping_add(counter));
            xor_u32_le(chunk, 52, x13.wrapping_add(n0));
            xor_u32_le(chunk, 56, x14.wrapping_add(n1));
            xor_u32_le(chunk, 60, x15.wrapping_add(n2));

            counter = counter.wrapping_add(1);
        }
    }
}

fn fnv1a(buf: &[u8]) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    for &b in buf {
        h ^= b as u64;
        h = h.wrapping_mul(0x00000100000001b3);
    }
    h
}

fn main() {
    let blocks: usize = 1024;
    let len = blocks * 64;
    let reps: usize = 1024;
    let mut buf = vec![0u8; len];
    for i in 0..len {
        buf[i] = ((i * 37 + 13) & 255) as u8;
    }

    let mut key = [0u32; 8];
    for i in 0..8 {
        key[i] = 0x03020100u32.wrapping_add((i as u32).wrapping_mul(0x04040404));
    }
    let nonce = [0x09000000u32, 0x4a000000u32, 0x00000000u32];

    let t0 = Instant::now();
    chacha20_xor(&mut buf, blocks, reps, &key, &nonce);
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let digest = fnv1a(&buf);
    let chk = (digest & 0x7FFFFFFFFFFFFFFF) as i64;
    println!("time_ms={:.3} checksum={}", dt_ms, chk);
}
