// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

#[inline(always)]
fn splitmix64(st: &mut u64) -> u64 {
    *st = st.wrapping_add(0x9E3779B97F4A7C15);
    let mut z = *st;
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
    z ^ (z >> 31)
}

#[inline(always)]
fn encode_cp(buf: &mut [u8], pos: usize, cp: u32) -> usize {
    if cp < 0x80 {
        buf[pos] = cp as u8;
        pos + 1
    } else if cp < 0x800 {
        buf[pos] = (0xC0 | (cp >> 6)) as u8;
        buf[pos + 1] = (0x80 | (cp & 0x3F)) as u8;
        pos + 2
    } else if cp < 0x10000 {
        buf[pos] = (0xE0 | (cp >> 12)) as u8;
        buf[pos + 1] = (0x80 | ((cp >> 6) & 0x3F)) as u8;
        buf[pos + 2] = (0x80 | (cp & 0x3F)) as u8;
        pos + 3
    } else {
        buf[pos] = (0xF0 | (cp >> 18)) as u8;
        buf[pos + 1] = (0x80 | ((cp >> 12) & 0x3F)) as u8;
        buf[pos + 2] = (0x80 | ((cp >> 6) & 0x3F)) as u8;
        buf[pos + 3] = (0x80 | (cp & 0x3F)) as u8;
        pos + 4
    }
}

fn generate_utf8_corpus(buf: &mut [u8], target_bytes: usize) -> usize {
    let mut st: u64 = 0x285554463850524F;
    let mut pos: usize = 0;
    let limit = target_bytes - 4;
    while pos < limit {
        let r = splitmix64(&mut st);
        let cat = r % 100;
        let r2 = r >> 8;
        let cp: u32 = if cat < 45 {
            let sub = r2 % 100;
            let v = r2 >> 8;
            if sub < 18 {
                let s = sub % 8;
                if s < 3 { 0x20 }
                else if s == 3 { 0x2C }
                else if s == 4 { 0x2E }
                else if s == 5 { 0x2D }
                else if s == 6 { 0x3A }
                else { 0x0A }
            } else if sub < 55 {
                0x41 + (v % 26) as u32
            } else if sub < 88 {
                0x61 + (v % 26) as u32
            } else {
                0x30 + (v % 10) as u32
            }
        } else if cat < 65 {
            let script = (r2 >> 4) % 6;
            let v = r2 >> 8;
            if script == 0 {
                0xC0 + (v % 23) as u32
            } else if script == 1 {
                0xE0 + (v % 23) as u32
            } else if script == 2 {
                let idx = (v % 26) as u32;
                if idx < 17 { 0x391 + idx } else { 0x3A3 + (idx - 17) }
            } else if script == 3 {
                let idx = (v % 26) as u32;
                if idx < 17 { 0x3B1 + idx } else { 0x3C3 + (idx - 17) }
            } else if script == 4 {
                0x410 + (v % 32) as u32
            } else {
                0x430 + (v % 32) as u32
            }
        } else if cat < 90 {
            let sel = r2 & 7;
            let v = r2 >> 8;
            if sel == 0 {
                0x2010 + (v % 24) as u32
            } else if sel == 1 {
                0x2190 + (v % 80) as u32
            } else {
                0x4E00 + (v % 20902) as u32
            }
        } else {
            let v = r2 >> 8;
            if (r2 & 1) == 0 {
                0x1F600 + (v % 80) as u32
            } else {
                0x1D400 + (v % 512) as u32
            }
        };
        pos = encode_cp(buf, pos, cp);
    }
    pos
}

fn hash_fnv1a(p: &[u8]) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    let prime: u64 = 0x00000100000001b3;
    for &b in p {
        h = (h ^ (b as u64)).wrapping_mul(prime);
    }
    h
}

#[inline(never)]
fn process_utf8(in_buf: &[u8], out_buf: &mut [u8]) -> u64 {
    let in_len = in_buf.len();
    let mut i: usize = 0;
    let mut o: usize = 0;
    let mut total_cp: u64 = 0;
    let mut words: u64 = 0;
    let mut c1: u64 = 0;
    let mut c2: u64 = 0;
    let mut c3: u64 = 0;
    let mut c4: u64 = 0;
    let mut in_word = false;

    while i < in_len {
        let b0 = in_buf[i] as u32;
        let mut cp: u32;
        if b0 < 0x80 {
            cp = b0;
            i += 1;
            c1 += 1;
        } else if (b0 & 0xE0) == 0xC0 {
            if i + 1 >= in_len || b0 < 0xC2 { return 0; }
            let b1 = in_buf[i + 1] as u32;
            if (b1 & 0xC0) != 0x80 { return 0; }
            cp = ((b0 & 0x1F) << 6) | (b1 & 0x3F);
            i += 2;
            c2 += 1;
        } else if (b0 & 0xF0) == 0xE0 {
            if i + 2 >= in_len { return 0; }
            let b1 = in_buf[i + 1] as u32;
            let b2 = in_buf[i + 2] as u32;
            if (b1 & 0xC0) != 0x80 || (b2 & 0xC0) != 0x80 { return 0; }
            if (b0 == 0xE0 && b1 < 0xA0) || (b0 == 0xED && b1 >= 0xA0) { return 0; }
            cp = ((b0 & 0x0F) << 12) | ((b1 & 0x3F) << 6) | (b2 & 0x3F);
            i += 3;
            c3 += 1;
        } else if (b0 & 0xF8) == 0xF0 {
            if i + 3 >= in_len || b0 > 0xF4 { return 0; }
            let b1 = in_buf[i + 1] as u32;
            let b2 = in_buf[i + 2] as u32;
            let b3 = in_buf[i + 3] as u32;
            if (b1 & 0xC0) != 0x80 || (b2 & 0xC0) != 0x80 || (b3 & 0xC0) != 0x80 { return 0; }
            if (b0 == 0xF0 && b1 < 0x90) || (b0 == 0xF4 && b1 > 0x8F) { return 0; }
            cp = ((b0 & 0x07) << 18) | ((b1 & 0x3F) << 12) | ((b2 & 0x3F) << 6) | (b3 & 0x3F);
            i += 4;
            c4 += 1;
        } else {
            return 0;
        }

        if cp >= 0x41 && cp <= 0x5A {
            cp += 32;
        } else if (cp >= 0xC0 && cp <= 0xD6) || (cp >= 0xD8 && cp <= 0xDE) {
            cp += 32;
        } else if (cp >= 0x391 && cp <= 0x3A1) || (cp >= 0x3A3 && cp <= 0x3AB) {
            cp += 32;
        } else if cp >= 0x410 && cp <= 0x42F {
            cp += 32;
        }

        total_cp += 1;
        let is_word = (cp >= 0x61 && cp <= 0x7A) || (cp >= 0x30 && cp <= 0x39) ||
            cp == 0x5F || (cp >= 0xC0 && cp <= 0x24F) ||
            (cp >= 0x370 && cp <= 0x4FF) || (cp >= 0x4E00 && cp <= 0x9FFF) ||
            cp >= 0x10000;
        if is_word && !in_word {
            words += 1;
        }
        in_word = is_word;

        o = encode_cp(out_buf, o, cp);
    }

    let h = hash_fnv1a(&out_buf[..o]);
    h ^ total_cp.wrapping_mul(0x9E3779B97F4A7C15) ^ (words << 17) ^
        (c1.wrapping_mul(31)
            .wrapping_add(c2.wrapping_mul(131))
            .wrapping_add(c3.wrapping_mul(1313))
            .wrapping_add(c4.wrapping_mul(13131)))
}

fn main() {
    let target: usize = 16 * 1024 * 1024;
    let mut in_buf = vec![0u8; target];
    let mut out_buf = vec![0u8; target + 64];
    let in_len = generate_utf8_corpus(&mut in_buf, target);
    let input = &in_buf[..in_len];

    let t0 = Instant::now();
    let mut chk: u64 = 0;
    for _ in 0..3 {
        let step = process_utf8(input, &mut out_buf);
        chk = ((chk << 5) | (chk >> 59)) ^ step;
    }
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let final_chk = (chk & 0x7FFFFFFFFFFFFFFF) as i64;
    println!("time_ms={:.3} checksum={}", dt_ms, final_chk);
}
