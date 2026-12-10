// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

const CORPUS_BYTES: usize = 12 * 1024 * 1024;
const NUM_CLASSES: usize = 13;
const NUM_STATES: usize = 18;
const DFA_DEAD: u8 = 255;

const TOK_NONE: u8 = 0;
const TOK_IDENT: u8 = 1;
const TOK_HEX: u8 = 2;
const TOK_INT: u8 = 3;
const TOK_IPV4: u8 = 4;
const TOK_OP: u8 = 5;
const TOK_WS: u8 = 6;

struct DfaTables {
    cls: [u8; 256],
    accept: [u8; NUM_STATES],
    trans: [u8; NUM_STATES * NUM_CLASSES],
}

#[derive(Clone, Copy)]
struct StrEntry {
    hash: u64,
    off: u32,
    len: u32,
    count: u64,
}

struct StrMap {
    entries: Vec<StrEntry>,
    len: usize,
    arena: Vec<u8>,
}

#[inline(always)]
fn splitmix64(state: &mut u64) -> u64 {
    *state = state.wrapping_add(0x9E3779B97F4A7C15);
    let mut z = *state;
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
    z ^ (z >> 31)
}

#[inline(always)]
fn mix64(x: u64) -> u64 {
    let mut z = x.wrapping_add(0x9E3779B97F4A7C15);
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
    z ^ (z >> 31)
}

fn init_dfa() -> DfaTables {
    let mut t = DfaTables {
        cls: [12; 256],
        accept: [TOK_NONE; NUM_STATES],
        trans: [DFA_DEAD; NUM_STATES * NUM_CLASSES],
    };

    for i in 0..256u32 {
        let b = i as u8;
        let c = match b {
            b' ' | b'\t' | b'\n' | b'\r' => 0,
            b'0' => 1,
            b'1'..=b'9' => 2,
            b'a'..=b'f' | b'A'..=b'F' => 3,
            b'x' | b'X' => 4,
            b'g'..=b'z' | b'G'..=b'Z' | b'_' => 5,
            b'.' => 6,
            b'+' | b'-' => 7,
            b'=' => 8,
            b'!' | b'<' | b'>' => 9,
            b'&' => 10,
            b'|' => 11,
            _ => 12,
        };
        t.cls[i as usize] = c;
    }

    t.accept[1] = TOK_WS;
    t.accept[2] = TOK_INT;
    t.accept[3] = TOK_INT;
    t.accept[4] = TOK_IDENT;
    t.accept[5] = TOK_OP;
    t.accept[11] = TOK_HEX;
    t.accept[17] = TOK_IPV4;

    t.trans[0 * NUM_CLASSES + 0] = 1;
    t.trans[0 * NUM_CLASSES + 1] = 2;
    t.trans[0 * NUM_CLASSES + 2] = 3;
    t.trans[0 * NUM_CLASSES + 3] = 4;
    t.trans[0 * NUM_CLASSES + 4] = 4;
    t.trans[0 * NUM_CLASSES + 5] = 4;
    t.trans[0 * NUM_CLASSES + 7] = 5;
    t.trans[0 * NUM_CLASSES + 8] = 6;
    t.trans[0 * NUM_CLASSES + 9] = 7;
    t.trans[0 * NUM_CLASSES + 10] = 8;
    t.trans[0 * NUM_CLASSES + 11] = 9;

    t.trans[1 * NUM_CLASSES + 0] = 1;

    t.trans[2 * NUM_CLASSES + 1] = 3;
    t.trans[2 * NUM_CLASSES + 2] = 3;
    t.trans[2 * NUM_CLASSES + 4] = 10;
    t.trans[2 * NUM_CLASSES + 6] = 12;

    t.trans[3 * NUM_CLASSES + 1] = 3;
    t.trans[3 * NUM_CLASSES + 2] = 3;
    t.trans[3 * NUM_CLASSES + 6] = 12;

    t.trans[4 * NUM_CLASSES + 1] = 4;
    t.trans[4 * NUM_CLASSES + 2] = 4;
    t.trans[4 * NUM_CLASSES + 3] = 4;
    t.trans[4 * NUM_CLASSES + 4] = 4;
    t.trans[4 * NUM_CLASSES + 5] = 4;

    t.trans[6 * NUM_CLASSES + 8] = 5;
    t.trans[7 * NUM_CLASSES + 8] = 5;
    t.trans[8 * NUM_CLASSES + 10] = 5;
    t.trans[9 * NUM_CLASSES + 11] = 5;

    t.trans[10 * NUM_CLASSES + 1] = 11;
    t.trans[10 * NUM_CLASSES + 2] = 11;
    t.trans[10 * NUM_CLASSES + 3] = 11;
    t.trans[11 * NUM_CLASSES + 1] = 11;
    t.trans[11 * NUM_CLASSES + 2] = 11;
    t.trans[11 * NUM_CLASSES + 3] = 11;

    t.trans[12 * NUM_CLASSES + 1] = 13;
    t.trans[12 * NUM_CLASSES + 2] = 13;
    t.trans[13 * NUM_CLASSES + 1] = 13;
    t.trans[13 * NUM_CLASSES + 2] = 13;
    t.trans[13 * NUM_CLASSES + 6] = 14;
    t.trans[14 * NUM_CLASSES + 1] = 15;
    t.trans[14 * NUM_CLASSES + 2] = 15;
    t.trans[15 * NUM_CLASSES + 1] = 15;
    t.trans[15 * NUM_CLASSES + 2] = 15;
    t.trans[15 * NUM_CLASSES + 6] = 16;
    t.trans[16 * NUM_CLASSES + 1] = 17;
    t.trans[16 * NUM_CLASSES + 2] = 17;
    t.trans[17 * NUM_CLASSES + 1] = 17;
    t.trans[17 * NUM_CLASSES + 2] = 17;

    t
}

fn write_u64_dec(dst: &mut [u8], mut v: u64) -> usize {
    if v == 0 {
        dst[0] = b'0';
        return 1;
    }
    let mut tmp = [0u8; 24];
    let mut n = 0;
    while v > 0 {
        tmp[n] = b'0' + (v % 10) as u8;
        n += 1;
        v /= 10;
    }
    for i in 0..n {
        dst[i] = tmp[n - 1 - i];
    }
    n
}

fn write_ident(dst: &mut [u8], id: u64) -> usize {
    const FIRST: &[u8] = b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_";
    const CONT: &[u8] = b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_";
    let h = mix64(id.wrapping_add(1));
    let len = 5 + (h & 7) as usize;
    dst[0] = FIRST[((h >> 3) % 53) as usize];
    for i in 1..len {
        let h2 = mix64(h ^ (i as u64));
        dst[i] = CONT[(h2 % 63) as usize];
    }
    len
}

fn write_ipv4(dst: &mut [u8], id: u64) -> usize {
    let h = mix64(id.wrapping_add(0x9E3779B97F4A7C15));
    let mut p = 0;
    p += write_u64_dec(&mut dst[p..], h & 255);
    dst[p] = b'.';
    p += 1;
    p += write_u64_dec(&mut dst[p..], (h >> 8) & 255);
    dst[p] = b'.';
    p += 1;
    p += write_u64_dec(&mut dst[p..], (h >> 16) & 255);
    dst[p] = b'.';
    p += 1;
    p += write_u64_dec(&mut dst[p..], (h >> 24) & 255);
    p
}

fn write_hex(dst: &mut [u8], h: u64) -> usize {
    const HEX: &[u8] = b"0123456789abcdefABCDEF";
    dst[0] = b'0';
    dst[1] = b'x';
    let digits = 4 + (h & 7) as usize;
    let mut v = h >> 3;
    for i in 0..digits {
        if i == 6 {
            v = mix64(h);
        }
        dst[2 + i] = HEX[(v % 22) as usize];
        v = (v >> 4) ^ (v.wrapping_mul(5).wrapping_add(1));
    }
    2 + digits
}

fn write_op(dst: &mut [u8], op_id: u64) -> usize {
    const OPS: [&[u8]; 8] = [b"+", b"-", b"==", b"!=", b"<=", b">=", b"&&", b"||"];
    let s = OPS[(op_id & 7) as usize];
    dst[..s.len()].copy_from_slice(s);
    s.len()
}

fn generate_corpus(buf: &mut [u8]) {
    let total_len = buf.len();
    let mut rng: u64 = 0x5A17C0FFEE123456;
    let mut pos: usize = 0;
    let mut line_no: usize = 0;
    let mut scratch = [0u8; 128];

    while pos < total_len {
        let mut p = 0;
        let id1 = splitmix64(&mut rng) % 8192;
        p += write_ident(&mut scratch[p..], id1);
        scratch[p] = b' ';
        p += 1;
        let op1 = splitmix64(&mut rng);
        p += write_op(&mut scratch[p..], op1);
        scratch[p] = b' ';
        p += 1;
        let r1 = splitmix64(&mut rng);
        if (r1 & 1) == 0 {
            p += write_ipv4(&mut scratch[p..], (r1 >> 1) % 4096);
        } else {
            p += write_hex(&mut scratch[p..], r1);
        }
        scratch[p] = b' ';
        p += 1;
        let op2 = splitmix64(&mut rng);
        p += write_op(&mut scratch[p..], op2);
        scratch[p] = b' ';
        p += 1;
        let dec = splitmix64(&mut rng) % 100_000_000;
        p += write_u64_dec(&mut scratch[p..], dec);
        scratch[p] = b' ';
        p += 1;
        let id2 = splitmix64(&mut rng) % 8192;
        p += write_ident(&mut scratch[p..], id2);
        scratch[p] = if (line_no & 1) == 0 { b'\n' } else { b' ' };
        p += 1;
        line_no += 1;

        if pos + p <= total_len {
            buf[pos..pos + p].copy_from_slice(&scratch[..p]);
            pos += p;
        } else {
            while pos < total_len {
                buf[pos] = b' ';
                pos += 1;
            }
        }
    }
}

impl StrMap {
    fn new() -> Self {
        StrMap {
            entries: vec![
                StrEntry {
                    hash: 0,
                    off: 0,
                    len: 0,
                    count: 0,
                };
                1024
            ],
            len: 0,
            arena: Vec::with_capacity(262_144),
        }
    }

    fn rehash(&mut self) {
        let new_cap = self.entries.len() * 2;
        let mut new_entries = vec![
            StrEntry {
                hash: 0,
                off: 0,
                len: 0,
                count: 0,
            };
            new_cap
        ];
        let mask = (new_cap - 1) as u64;
        for e in self.entries.iter() {
            if e.len > 0 {
                let mut slot = e.hash & mask;
                while new_entries[slot as usize].len > 0 {
                    slot = (slot + 1) & mask;
                }
                new_entries[slot as usize] = *e;
            }
        }
        self.entries = new_entries;
    }

    #[inline(always)]
    fn inc(&mut self, slice: &[u8]) {
        let h = fnv1a(slice);
        if (self.len + 1) * 10 >= self.entries.len() * 7 {
            self.rehash();
        }
        let mask = (self.entries.len() - 1) as u64;
        let mut slot = (h & mask) as usize;
        loop {
            let e = &mut self.entries[slot];
            if e.len == 0 {
                let off = self.arena.len();
                self.arena.extend_from_slice(slice);
                e.hash = h;
                e.off = off as u32;
                e.len = slice.len() as u32;
                e.count = 1;
                self.len += 1;
                return;
            }
            let off = e.off as usize;
            let len = e.len as usize;
            if e.hash == h && len == slice.len() && &self.arena[off..off + len] == slice {
                e.count += 1;
                return;
            }
            slot = ((slot as u64 + 1) & mask) as usize;
        }
    }

    #[inline(always)]
    fn probe(&self, slice: &[u8]) -> u64 {
        let h = fnv1a(slice);
        let mask = (self.entries.len() - 1) as u64;
        let mut slot = (h & mask) as usize;
        loop {
            let e = &self.entries[slot];
            if e.len == 0 {
                return 0;
            }
            let off = e.off as usize;
            let len = e.len as usize;
            if e.hash == h && len == slice.len() && &self.arena[off..off + len] == slice {
                return e.count;
            }
            slot = ((slot as u64 + 1) & mask) as usize;
        }
    }
}

#[inline(always)]
fn fnv1a(p: &[u8]) -> u64 {
    let mut h: u64 = 14695981039346656037;
    for &b in p {
        h = (h ^ (b as u64)).wrapping_mul(1099511628211);
    }
    h
}

#[inline(never)]
fn run_dfa_strmap(dfa: &DfaTables, buf: &[u8]) -> i64 {
    let mut map = StrMap::new();
    let mut counts = [0u64; 7];
    let len = buf.len();
    let mut pos: usize = 0;

    while pos < len {
        let tok_start = pos;
        let mut state: usize = 0;
        let mut last_tok: u8 = TOK_NONE;
        let mut last_end: usize = pos;
        let mut cur: usize = pos;
        while cur < len {
            let c = dfa.cls[buf[cur] as usize] as usize;
            let ns = dfa.trans[state * NUM_CLASSES + c];
            if ns == DFA_DEAD {
                break;
            }
            state = ns as usize;
            cur += 1;
            let acc = dfa.accept[state];
            if acc != TOK_NONE {
                last_tok = acc;
                last_end = cur;
            }
        }
        if last_tok == TOK_NONE {
            pos += 1;
            continue;
        }
        pos = last_end;
        counts[last_tok as usize] += 1;
        if last_tok == TOK_IDENT || last_tok == TOK_IPV4 {
            map.inc(&buf[tok_start..last_end]);
        }
    }

    let mut freq_hash: u64 = 0xCBF29CE484222325;
    for e in map.entries.iter() {
        if e.len > 0 {
            let off = e.off as usize;
            let slen = e.len as usize;
            let freq = map.probe(&map.arena[off..off + slen]);
            freq_hash = freq_hash
                .wrapping_mul(0x9E3779B97F4A7C15)
                .wrapping_add(e.hash ^ (freq << 7) ^ ((e.len as u64) << 3));
        }
    }

    let mut chk = freq_hash ^ (map.len as u64) ^ (map.arena.len() as u64);
    for t in 1..=6 {
        chk = chk.wrapping_mul(131) ^ counts[t];
    }
    (chk & 0x7FFFFFFFFFFFFFFF) as i64
}

fn main() {
    let dfa = init_dfa();
    let mut corpus = vec![0u8; CORPUS_BYTES];
    generate_corpus(&mut corpus);

    let t0 = Instant::now();
    let chk = run_dfa_strmap(&dfa, &corpus);
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;
    println!("time_ms={:.3} checksum={}", dt_ms, chk);
}
