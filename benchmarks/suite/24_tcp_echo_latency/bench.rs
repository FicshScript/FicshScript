// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::thread;
use std::time::Instant;

const MSG_LEN: usize = 64;
const WARMUP_REQS: usize = 100;
const TIMED_REQS: usize = 8000;

fn main() {
    let listener = TcpListener::bind("127.0.0.1:0").expect("bind failed");
    let addr = listener.local_addr().expect("local_addr failed");
    let total_reqs = WARMUP_REQS + TIMED_REQS;

    let sth = thread::spawn(move || {
        let (mut cli, _) = listener.accept().expect("accept failed");
        let mut buf = [0u8; MSG_LEN];
        for _ in 0..total_reqs {
            if cli.read_exact(&mut buf).is_err() {
                break;
            }
            for k in 0..MSG_LEN {
                buf[k] = ((buf[k] ^ 0x5A).wrapping_add(k as u8)) & 255;
            }
            if cli.write_all(&buf).is_err() {
                break;
            }
        }
    });

    let mut cfd = TcpStream::connect(addr).expect("connect failed");
    let mut lats = vec![0u64; TIMED_REQS];
    let mut req = [0u8; MSG_LEN];
    let mut resp = [0u8; MSG_LEN];

    for w in 0..WARMUP_REQS {
        for k in 0..MSG_LEN {
            req[k] = ((w + k) & 255) as u8;
        }
        cfd.write_all(&req).unwrap();
        cfd.read_exact(&mut resp).unwrap();
    }

    let mut acc: u64 = 0xcbf29ce484222325;
    let t_all0 = Instant::now();
    for r in 0..TIMED_REQS {
        let base = (r * 31 + 7) & 255;
        for k in 0..MSG_LEN {
            req[k] = ((base + k * 3) & 255) as u8;
        }
        let t0 = Instant::now();
        cfd.write_all(&req).unwrap();
        cfd.read_exact(&mut resp).unwrap();
        lats[r] = t0.elapsed().as_nanos() as u64;
        acc = (acc
            ^ (resp[0] as u64)
            ^ ((resp[31] as u64) << 8)
            ^ ((resp[63] as u64) << 16))
            .wrapping_mul(0x00000100000001b3);
    }
    let dt_ms = t_all0.elapsed().as_secs_f64() * 1000.0;

    drop(cfd);
    sth.join().unwrap();

    lats.sort_unstable();
    let p50_us = lats[TIMED_REQS / 2] as f64 / 1000.0;
    let p99_us = lats[(TIMED_REQS * 99) / 100] as f64 / 1000.0;
    let p999_us = lats[(TIMED_REQS * 999) / 1000] as f64 / 1000.0;
    let chk = (acc & 0x7FFFFFFFFFFFFFFF) as i64;
    println!(
        "time_ms={:.3} checksum={} p50_us={:.2} p99_us={:.2} p999_us={:.2}",
        dt_ms, chk, p50_us, p99_us, p999_us
    );
}
