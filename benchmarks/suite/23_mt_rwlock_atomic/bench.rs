// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::hint::spin_loop;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, RwLock};
use std::thread;
use std::time::Instant;

const TBL_LEN: usize = 1024;
const INV_SUM: u64 = 1_000_000;
const Q_CAP: u64 = 1024;
const Q_MASK: u64 = 1023;

#[derive(Clone, Copy)]
struct PairSlot {
    a: u64,
    b: u64,
}

#[repr(align(64))]
struct MpmcCell {
    seq: AtomicU64,
    val: AtomicU64,
}

#[repr(align(64))]
struct PaddedAtomic(AtomicU64);

struct MpmcQueue {
    enq_pos: PaddedAtomic,
    deq_pos: PaddedAtomic,
    cells: Vec<MpmcCell>,
}

impl MpmcQueue {
    fn new() -> Self {
        let mut cells = Vec::with_capacity(Q_CAP as usize);
        for i in 0..Q_CAP {
            cells.push(MpmcCell {
                seq: AtomicU64::new(i),
                val: AtomicU64::new(0),
            });
        }
        Self {
            enq_pos: PaddedAtomic(AtomicU64::new(0)),
            deq_pos: PaddedAtomic(AtomicU64::new(0)),
            cells,
        }
    }

    fn enq(&self, val: u64) {
        let mut pos = self.enq_pos.0.load(Ordering::Relaxed);
        loop {
            let cell = &self.cells[(pos & Q_MASK) as usize];
            let seq = cell.seq.load(Ordering::Acquire);
            let dif = (seq as i64).wrapping_sub(pos as i64);
            if dif == 0 {
                match self.enq_pos.0.compare_exchange_weak(
                    pos,
                    pos.wrapping_add(1),
                    Ordering::Relaxed,
                    Ordering::Relaxed,
                ) {
                    Ok(_) => {
                        cell.val.store(val, Ordering::Relaxed);
                        cell.seq.store(pos.wrapping_add(1), Ordering::Release);
                        return;
                    }
                    Err(cur) => pos = cur,
                }
            } else if dif < 0 {
                spin_loop();
                pos = self.enq_pos.0.load(Ordering::Relaxed);
            } else {
                pos = self.enq_pos.0.load(Ordering::Relaxed);
            }
        }
    }

    fn deq(&self) -> u64 {
        let mut pos = self.deq_pos.0.load(Ordering::Relaxed);
        loop {
            let cell = &self.cells[(pos & Q_MASK) as usize];
            let seq = cell.seq.load(Ordering::Acquire);
            let dif = (seq as i64).wrapping_sub(pos.wrapping_add(1) as i64);
            if dif == 0 {
                match self.deq_pos.0.compare_exchange_weak(
                    pos,
                    pos.wrapping_add(1),
                    Ordering::Relaxed,
                    Ordering::Relaxed,
                ) {
                    Ok(_) => {
                        let v = cell.val.load(Ordering::Relaxed);
                        cell.seq.store(pos.wrapping_add(Q_CAP), Ordering::Release);
                        return v;
                    }
                    Err(cur) => pos = cur,
                }
            } else if dif < 0 {
                spin_loop();
                pos = self.deq_pos.0.load(Ordering::Relaxed);
            } else {
                pos = self.deq_pos.0.load(Ordering::Relaxed);
            }
        }
    }
}

fn main() {
    let mut init_tbl = Vec::with_capacity(TBL_LEN);
    for i in 0..TBL_LEN {
        let a = (i * 13 + 7) as u64;
        init_tbl.push(PairSlot { a, b: INV_SUM - a });
    }
    let shared_tbl = Arc::new(RwLock::new(init_tbl));
    let q = Arc::new(MpmcQueue::new());

    let t0 = Instant::now();

    let mut rw_ths = Vec::with_capacity(8);
    for tid in 0..8i64 {
        let tbl_c = Arc::clone(&shared_tbl);
        rw_ths.push(thread::spawn(move || {
            let mut acc: u64 = 0;
            let mut st: u64 = ((tid + 1) as u64).wrapping_mul(0x9E3779B97F4A7C15);
            for i in 0..30000i64 {
                st = st.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
                let idx = ((st >> 32) & 1023) as usize;
                if (i % 10) == 0 {
                    let delta = ((tid + 1) * 17 + (i & 63)) as u64;
                    let mut g = tbl_c.write().unwrap();
                    g[idx].a = g[idx].a.wrapping_add(delta);
                    g[idx].b = g[idx].b.wrapping_sub(delta);
                } else {
                    let g = tbl_c.read().unwrap();
                    let s0 = g[idx].a.wrapping_add(g[idx].b);
                    let idx2 = (idx + 7) & 1023;
                    let s1 = g[idx2].a.wrapping_add(g[idx2].b);
                    acc = acc.wrapping_add(s0.wrapping_add(s1));
                }
            }
            acc
        }));
    }
    let mut phase_a_sum: u64 = 0;
    for th in rw_ths {
        phase_a_sum = phase_a_sum.wrapping_add(th.join().unwrap());
    }
    let tbl_sum_a: u64 = {
        let g = shared_tbl.read().unwrap();
        g.iter().fold(0u64, |s, e| s.wrapping_add(e.a))
    };

    let mut cths = Vec::with_capacity(4);
    for _ in 0..4 {
        let qc = Arc::clone(&q);
        cths.push(thread::spawn(move || {
            let mut acc: u64 = 0;
            for _ in 0..200000 {
                acc = acc.wrapping_add(qc.deq());
            }
            acc
        }));
    }
    let mut pths = Vec::with_capacity(4);
    for tid in 0..4u64 {
        let qp = Arc::clone(&q);
        pths.push(thread::spawn(move || {
            let base = (tid << 20) + 1;
            for i in 0..200000u64 {
                qp.enq(base + i);
            }
        }));
    }
    for th in pths {
        th.join().unwrap();
    }
    let mut phase_b_sum: u64 = 0;
    for th in cths {
        phase_b_sum = phase_b_sum.wrapping_add(th.join().unwrap());
    }

    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;
    let digest = phase_a_sum ^ tbl_sum_a.wrapping_mul(2654435761) ^ phase_b_sum;
    let chk = (digest & 0x7FFFFFFFFFFFFFFF) as i64;
    println!("time_ms={:.3} checksum={}", dt_ms, chk);
}
