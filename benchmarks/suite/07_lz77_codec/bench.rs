// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

#[inline(never)]
fn lz77_compress(src: &[u8], dst: &mut [u8], head: &mut [i32]) -> usize {
    let n = src.len();
    head.fill(-1);
    let mut pos: usize = 0;
    let mut out_pos: usize = 0;
    while pos < n {
        let flag_pos = out_pos;
        out_pos += 1;
        let mut flags: u32 = 0;
        let mut bit: usize = 0;
        while bit < 8 && pos < n {
            let mut matched = false;
            if pos + 3 <= n {
                let b0 = src[pos] as u32;
                let b1 = src[pos + 1] as u32;
                let b2 = src[pos + 2] as u32;
                let h = (((b0 << 10) ^ (b1 << 5) ^ b2) & 4095) as usize;
                let cand = head[h] as isize;
                head[h] = pos as i32;
                if cand >= 0 {
                    let cand_u = cand as usize;
                    let dist = pos - cand_u;
                    if dist >= 1 && dist <= 4096 {
                        let max_len = (n - pos).min(18);
                        let mut mlen = 0;
                        while mlen < max_len && src[cand_u + mlen] == src[pos + mlen] {
                            mlen += 1;
                        }
                        if mlen >= 3 {
                            let tok = (((dist - 1) << 4) | (mlen - 3)) as u32;
                            dst[out_pos] = (tok & 255) as u8;
                            dst[out_pos + 1] = ((tok >> 8) & 255) as u8;
                            out_pos += 2;
                            flags |= 1u32 << (bit as u32);
                            pos += mlen;
                            matched = true;
                        }
                    }
                }
            }
            if !matched {
                dst[out_pos] = src[pos];
                out_pos += 1;
                pos += 1;
            }
            bit += 1;
        }
        dst[flag_pos] = flags as u8;
    }
    out_pos
}

#[inline(never)]
fn lz77_decompress(comp: &[u8], out: &mut [u8]) {
    let n = out.len();
    let mut ip: usize = 0;
    let mut op: usize = 0;
    while op < n {
        let flags = comp[ip] as u32;
        ip += 1;
        let mut bit: usize = 0;
        while bit < 8 && op < n {
            if (flags & (1u32 << (bit as u32))) == 0 {
                out[op] = comp[ip];
                op += 1;
                ip += 1;
            } else {
                let tok = (comp[ip] as usize) | ((comp[ip + 1] as usize) << 8);
                ip += 2;
                let dist = (tok >> 4) + 1;
                let mlen = (tok & 15) + 3;
                let base = op - dist;
                for k in 0..mlen {
                    out[op + k] = out[base + k];
                }
                op += mlen;
            }
            bit += 1;
        }
    }
}

fn fnv1a(p: &[u8]) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    let prime: u64 = 0x00000100000001b3;
    for &b in p {
        h = (h ^ (b as u64)).wrapping_mul(prime);
    }
    h
}

fn main() {
    let n: usize = 4_194_304;
    let dst_cap = n + (n / 4) + 256;
    let mut src = vec![0u8; n];
    let mut comp = vec![0u8; dst_cap];
    let mut out = vec![0u8; n];
    let mut head = vec![-1i32; 4096];

    let mut dict = [0u8; 256];
    let mut st: u64 = 0x9E3779B97F4A7C15;
    for slot in dict.iter_mut() {
        st ^= st << 13; st ^= st >> 7; st ^= st << 17;
        *slot = (32 + (st & 63)) as u8;
    }
    let mut p = 0;
    while p < n {
        st ^= st << 13; st ^= st >> 7; st ^= st << 17;
        if (st & 3) != 0 {
            let slot = (((st >> 4) & 15) as usize) * 16;
            for k in 0..16 {
                if p >= n { break; }
                src[p] = dict[slot + k];
                p += 1;
            }
        } else {
            for _ in 0..16 {
                if p >= n { break; }
                st ^= st << 13; st ^= st >> 7; st ^= st << 17;
                src[p] = (65 + (st % 26)) as u8;
                p += 1;
            }
        }
    }

    let t0 = Instant::now();
    let mut comp_len: usize = 0;
    for _ in 0..2 {
        comp_len = lz77_compress(&src, &mut comp, &mut head);
        lz77_decompress(&comp, &mut out);
    }
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let h = fnv1a(&out);
    let chk = ((h ^ (comp_len as u64)) & 0x7FFFFFFFFFFFFFFF) as i64;
    println!("time_ms={:.3} comp_bytes={} checksum={}", dt_ms, comp_len, chk);
}
