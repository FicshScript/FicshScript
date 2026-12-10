// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

#[path = "rs_mods/types.rs"]
mod types;
#[path = "rs_mods/lexer.rs"]
mod lexer;
#[path = "rs_mods/intern.rs"]
mod intern;
#[path = "rs_mods/filter.rs"]
mod filter;
#[path = "rs_mods/agg.rs"]
mod agg;
#[path = "rs_mods/report.rs"]
mod report;

use agg::{agg_new, agg_record, agg_reset};
use filter::filter_record;
use intern::{intern_name, intern_new, intern_reset, intern_str};
use lexer::lex_line;
use report::report_build;
use types::{
    push_i64, splitmix64, LogRecord, ARENA_CAP, INTERN_CAP, MAX_SVCS, NUM_LINES, NUM_PASSES,
};

fn generate_logs(buf: &mut Vec<u8>, n_lines: usize) {
    let mut st: u64 = 0x25A1109202612000;
    let codes = [200i64, 200, 200, 201, 204, 400, 404, 500];
    for i in 0..n_lines {
        let r1 = splitmix64(&mut st);
        let r2 = splitmix64(&mut st);
        let ts = 1700000000 + (i as i64) * 10 + (r1 & 7) as i64;

        let p = (r1 >> 4) & 1023;
        let svc_idx: usize = if p < 400 {
            (p & 3) as usize
        } else if p < 750 {
            4 + ((p >> 2) % 12) as usize
        } else {
            16 + ((r1 >> 16) % 48) as usize
        };

        let code = codes[((r2 >> 4) & 7) as usize];
        let lat: i64 = if (r2 & 31) == 0 {
            1000 + ((r2 >> 20) % 50000) as i64
        } else if (r2 & 7) == 0 {
            100 + ((r2 >> 20) % 900) as i64
        } else {
            5 + ((r2 >> 20) % 120) as i64
        };

        let bytes: i64 = if code != 204 {
            64 + ((r2 >> 36) % 16384) as i64
        } else {
            0
        };

        buf.extend_from_slice(b"ts=");
        push_i64(buf, ts);
        buf.extend_from_slice(b" svc=svc-");
        buf.push((48 + (svc_idx / 100) % 10) as u8);
        buf.push((48 + (svc_idx / 10) % 10) as u8);
        buf.push((48 + svc_idx % 10) as u8);
        buf.extend_from_slice(b" code=");
        push_i64(buf, code);
        buf.extend_from_slice(b" lat=");
        push_i64(buf, lat);
        buf.extend_from_slice(b" bytes=");
        push_i64(buf, bytes);
        buf.push(b'\n');
    }
}

fn main() {
    let mut log_buf = Vec::with_capacity(8 * 1024 * 1024);
    generate_logs(&mut log_buf, NUM_LINES);

    let mut tbl = intern_new(INTERN_CAP, ARENA_CAP, MAX_SVCS);
    let mut agg_tbl = agg_new(MAX_SVCS);
    let mut out_buf = Vec::with_capacity(16384);

    let t0 = Instant::now();
    let mut chk: u64 = 0;
    for _ in 0..NUM_PASSES {
        intern_reset(&mut tbl);
        agg_reset(&mut agg_tbl);
        let mut pos: usize = 0;
        let mut rec = LogRecord::default();
        while lex_line(&log_buf, &mut pos, &mut rec) {
            agg_tbl.total_lines += 1;
            let sid = intern_str(&mut tbl, &log_buf, rec.svc_off, rec.svc_len);
            if sid >= 0 {
                let sname = intern_name(&tbl, sid);
                if filter_record(&rec, sname) {
                    agg_tbl.kept_lines += 1;
                    agg_record(&mut agg_tbl, sid, &rec);
                }
            }
        }
        let pass_chk = report_build(&agg_tbl, &tbl, &mut out_buf);
        chk = ((chk << 7) | (chk >> 57)) ^ pass_chk;
    }
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let final_chk = (chk & 0x7FFFFFFFFFFFFFFF) as i64;
    println!("time_ms={:.3} checksum={}", dt_ms, final_chk);
}
