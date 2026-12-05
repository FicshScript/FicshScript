// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::sync::mpsc::sync_channel;
use std::thread;
use std::time::Instant;

fn main() {
    let per_prod: usize = 250_000;
    let (tx, rx) = sync_channel::<u64>(256);

    let t0 = Instant::now();
    let c_handle = thread::spawn(move || -> u64 {
        let mut acc: u64 = 0;
        for v in rx {
            acc = acc.wrapping_add(v);
        }
        acc
    });

    let mut p_handles = Vec::with_capacity(4);
    for tid in 0..4u64 {
        let tx_c = tx.clone();
        p_handles.push(thread::spawn(move || {
            let base = (tid << 20) + 1;
            for i in 0..per_prod {
                let _ = tx_c.send(base + (i as u64));
            }
        }));
    }
    drop(tx);

    for h in p_handles {
        let _ = h.join();
    }
    let sum = c_handle.join().unwrap();
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let chk = (sum & 0x7FFFFFFFFFFFFFFF) as i64;
    println!("time_ms={:.3} checksum={}", dt_ms, chk);
}
