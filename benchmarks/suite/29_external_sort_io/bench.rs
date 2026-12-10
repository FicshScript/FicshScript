// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::fs::{self, File, OpenOptions};
use std::io::{ErrorKind, Read, Write};
use std::time::Instant;

const K_RUNS: usize = 16;
const RUN_RECS: usize = 131072;
const TOTAL_RECS: usize = 2097152;
const WRITE_CHUNK_RECS: usize = 4096;
const READ_BUF_RECS: usize = 2048;
const REC_BYTES: usize = 16;

#[derive(Clone, Copy, Default)]
struct Rec {
    key: u64,
    val: u64,
}

#[derive(Clone, Copy, Default)]
struct HeapItem {
    key: u64,
    val: u64,
    run_idx: usize,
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
fn rec_lt(a: Rec, b: Rec) -> bool {
    a.key < b.key || (a.key == b.key && a.val < b.val)
}

#[inline(always)]
fn heap_lt(a: HeapItem, b: HeapItem) -> bool {
    a.key < b.key || (a.key == b.key && a.val < b.val)
}

fn sort_recs(arr: &mut [Rec], lo: usize, hi: usize) {
    let mut l = lo;
    let mut r = hi;
    while l < r {
        let pivot = arr[(l + r) >> 1];
        let mut i = l;
        let mut j = r;
        while i <= j {
            while rec_lt(arr[i], pivot) {
                i += 1;
            }
            while rec_lt(pivot, arr[j]) {
                j -= 1;
            }
            if i <= j {
                arr.swap(i, j);
                i += 1;
                if j == 0 {
                    break;
                }
                j -= 1;
            }
        }
        if j >= l && (j - l) < (r.saturating_sub(i)) {
            if l < j {
                sort_recs(arr, l, j);
            }
            l = i;
        } else {
            if i < r {
                sort_recs(arr, i, r);
            }
            if j <= l {
                break;
            }
            r = j;
        }
    }
}

fn sift_down(heap: &mut [HeapItem], n: usize, idx: usize) {
    let mut i = idx;
    let item = heap[i];
    loop {
        let left = (i << 1) + 1;
        if left >= n {
            break;
        }
        let mut best = left;
        let right = left + 1;
        if right < n && heap_lt(heap[right], heap[left]) {
            best = right;
        }
        if !heap_lt(heap[best], item) {
            break;
        }
        heap[i] = heap[best];
        i = best;
    }
    heap[i] = item;
}

fn write_all_file(f: &mut File, buf: &[u8]) -> std::io::Result<()> {
    let mut off = 0;
    while off < buf.len() {
        match f.write(&buf[off..]) {
            Ok(0) => {
                return Err(std::io::Error::new(ErrorKind::WriteZero, "write zero"));
            }
            Ok(n) => off += n,
            Err(ref e) if e.kind() == ErrorKind::Interrupted => continue,
            Err(e) => return Err(e),
        }
    }
    Ok(())
}

fn read_full_chunk(f: &mut File, buf: &mut [u8]) -> std::io::Result<usize> {
    let mut off = 0;
    while off < buf.len() {
        match f.read(&mut buf[off..]) {
            Ok(0) => break,
            Ok(n) => off += n,
            Err(ref e) if e.kind() == ErrorKind::Interrupted => continue,
            Err(e) => return Err(e),
        }
    }
    Ok(off)
}

fn pack_recs(recs: &[Rec], raw: &mut [u8]) {
    for (idx, r) in recs.iter().enumerate() {
        let o = idx * REC_BYTES;
        raw[o..o + 8].copy_from_slice(&r.key.to_le_bytes());
        raw[o + 8..o + 16].copy_from_slice(&r.val.to_le_bytes());
    }
}

fn unpack_recs(raw: &[u8], recs: &mut [Rec], count: usize) {
    for idx in 0..count {
        let o = idx * REC_BYTES;
        let k = u64::from_le_bytes(raw[o..o + 8].try_into().unwrap());
        let v = u64::from_le_bytes(raw[o + 8..o + 16].try_into().unwrap());
        recs[idx] = Rec { key: k, val: v };
    }
}

fn run_path(r: usize) -> String {
    format!("/tmp/fsbench_extsort_r{:02}.bin", r)
}

fn main() {
    let mut run_buf = vec![Rec::default(); RUN_RECS];
    let mut read_bufs = vec![Rec::default(); K_RUNS * READ_BUF_RECS];
    let mut raw_read = vec![0u8; READ_BUF_RECS * REC_BYTES];
    let mut out_recs = vec![Rec::default(); WRITE_CHUNK_RECS];
    let mut raw_write = vec![0u8; WRITE_CHUNK_RECS * REC_BYTES];

    let out_path = "/tmp/fsbench_extsort_out.bin";
    let mut rng: u64 = 0x123456789ABCDEF0;

    let t0 = Instant::now();

    // Phase 1: generate, sort, and write 16 runs in 64 KB chunks
    for r in 0..K_RUNS {
        for rec in run_buf.iter_mut() {
            rec.key = splitmix64(&mut rng);
            rec.val = splitmix64(&mut rng);
        }
        sort_recs(&mut run_buf, 0, RUN_RECS - 1);
        let p = run_path(r);
        let mut f = OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(true)
            .open(&p)
            .unwrap();
        let mut off = 0;
        while off < RUN_RECS {
            pack_recs(&run_buf[off..off + WRITE_CHUNK_RECS], &mut raw_write);
            write_all_file(&mut f, &raw_write).unwrap();
            off += WRITE_CHUNK_RECS;
        }
    }

    // Phase 2: 16-way binary min-heap merge with 32 KB read buffers and 64 KB write chunks
    let mut files: Vec<File> = Vec::with_capacity(K_RUNS);
    let mut rpos = [0usize; K_RUNS];
    let mut rlen = [0usize; K_RUNS];
    let mut heap = [HeapItem::default(); K_RUNS];
    let mut heap_sz = 0usize;

    for r in 0..K_RUNS {
        let p = run_path(r);
        let mut f = File::open(&p).unwrap();
        let got = read_full_chunk(&mut f, &mut raw_read).unwrap();
        let cnt = got / REC_BYTES;
        unpack_recs(
            &raw_read[..cnt * REC_BYTES],
            &mut read_bufs[r * READ_BUF_RECS..(r + 1) * READ_BUF_RECS],
            cnt,
        );
        rlen[r] = cnt;
        files.push(f);
        if cnt > 0 {
            let first = read_bufs[r * READ_BUF_RECS];
            heap[heap_sz] = HeapItem {
                key: first.key,
                val: first.val,
                run_idx: r,
            };
            heap_sz += 1;
        }
    }
    let mut hi = (heap_sz >> 1) as isize - 1;
    while hi >= 0 {
        sift_down(&mut heap, heap_sz, hi as usize);
        hi -= 1;
    }

    let mut out_f = OpenOptions::new()
        .write(true)
        .create(true)
        .truncate(true)
        .open(out_path)
        .unwrap();

    let mut out_len = 0usize;
    let mut merged_cnt = 0usize;
    let mut prev_key = 0u64;
    let mut has_prev = false;
    let mut chk = 0u64;

    while heap_sz > 0 {
        let top = heap[0];
        if has_prev && top.key < prev_key {
            std::process::exit(7);
        }
        prev_key = top.key;
        has_prev = true;
        chk = chk.wrapping_mul(31).wrapping_add(top.key ^ top.val);

        out_recs[out_len] = Rec {
            key: top.key,
            val: top.val,
        };
        out_len += 1;
        merged_cnt += 1;

        if out_len == WRITE_CHUNK_RECS {
            pack_recs(&out_recs, &mut raw_write);
            write_all_file(&mut out_f, &raw_write).unwrap();
            out_len = 0;
        }

        let r = top.run_idx;
        rpos[r] += 1;
        if rpos[r] == rlen[r] {
            let got = read_full_chunk(&mut files[r], &mut raw_read).unwrap();
            let cnt = got / REC_BYTES;
            unpack_recs(
                &raw_read[..cnt * REC_BYTES],
                &mut read_bufs[r * READ_BUF_RECS..(r + 1) * READ_BUF_RECS],
                cnt,
            );
            rlen[r] = cnt;
            rpos[r] = 0;
        }
        if rpos[r] < rlen[r] {
            let nxt = read_bufs[r * READ_BUF_RECS + rpos[r]];
            heap[0] = HeapItem {
                key: nxt.key,
                val: nxt.val,
                run_idx: r,
            };
            sift_down(&mut heap, heap_sz, 0);
        } else {
            heap_sz -= 1;
            if heap_sz > 0 {
                heap[0] = heap[heap_sz];
                sift_down(&mut heap, heap_sz, 0);
            }
        }
    }

    if out_len > 0 {
        pack_recs(&out_recs[..out_len], &mut raw_write[..out_len * REC_BYTES]);
        write_all_file(&mut out_f, &raw_write[..out_len * REC_BYTES]).unwrap();
    }

    drop(out_f);
    drop(files);

    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    for r in 0..K_RUNS {
        let _ = fs::remove_file(run_path(r));
    }
    let _ = fs::remove_file(out_path);

    if merged_cnt != TOTAL_RECS {
        std::process::exit(11);
    }

    let chk_i = (chk & 0x7FFFFFFFFFFFFFFF) as i64;
    println!("time_ms={:.3} checksum={}", dt_ms, chk_i);
}
