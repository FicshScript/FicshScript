// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

const COL_N: usize = 8_388_608;
const COL_CHUNK: usize = 1024;
const COL_REGIONS: usize = 64;
const COL_PASSES: usize = 3;

#[derive(Clone, Copy)]
struct RegionAgg {
    count: i64,
    sum: i64,
    min: i64,
    max: i64,
}

#[inline(never)]
fn run_columnar(
    ts_stream: &[u8],
    val_stream: &[u8],
    meta_col: &[u16],
    agg: &mut [RegionAgg; COL_REGIONS],
) {
    let mut ts_buf = [0u64; COL_CHUNK];
    let mut val_buf = [0i64; COL_CHUNK];

    for _pass in 0..COL_PASSES {
        let mut ts_pos: usize = 0;
        let mut val_pos: usize = 0;
        let mut ts_acc: u64 = 0;
        let mut val_acc: i64 = 0;

        let mut base: usize = 0;
        while base < COL_N {
            for j in 0..COL_CHUNK {
                let mut v: u64 = 0;
                let mut sh: u32 = 0;
                loop {
                    let b = ts_stream[ts_pos];
                    ts_pos += 1;
                    v |= ((b & 0x7F) as u64) << sh;
                    if (b & 0x80) == 0 {
                        break;
                    }
                    sh += 7;
                }
                ts_acc = ts_acc.wrapping_add(v);
                ts_buf[j] = ts_acc;
            }

            for j in 0..COL_CHUNK {
                let mut zz: u64 = 0;
                let mut sh: u32 = 0;
                loop {
                    let b = val_stream[val_pos];
                    val_pos += 1;
                    zz |= ((b & 0x7F) as u64) << sh;
                    if (b & 0x80) == 0 {
                        break;
                    }
                    sh += 7;
                }
                let d = ((zz >> 1) ^ 0u64.wrapping_sub(zz & 1)) as i64;
                val_acc = val_acc.wrapping_add(d);
                val_buf[j] = val_acc;
            }

            for j in 0..COL_CHUNK {
                let m = meta_col[base + j] as u64;
                let flags = m & 0xF;
                let cat = (m >> 4) & 0x3F;
                let region = ((m >> 10) & 0x3F) as usize;
                let val = val_buf[j];
                let ts = ts_buf[j];

                let p_flags = ((flags & 5) == 1) as i64;
                let p_cat = ((cat >= 8) as i64) & ((cat <= 42) as i64);
                let p_val = ((val > -500) as i64) & ((val < 5000) as i64);
                let p_ts = ((ts & 3) != 0) as i64;
                let pass_row = p_flags & p_cat & p_val & p_ts;
                let mask = -pass_row;

                agg[region].count += pass_row;
                agg[region].sum += val & mask;
                let cur_min = agg[region].min;
                let cur_max = agg[region].max;
                let cmin = (val & mask) | (cur_min & !mask);
                let cmax = (val & mask) | (cur_max & !mask);
                if cmin < cur_min {
                    agg[region].min = cmin;
                }
                if cmax > cur_max {
                    agg[region].max = cmax;
                }
            }

            base += COL_CHUNK;
        }
    }
}

fn main() {
    let mut ts_stream = Vec::with_capacity(COL_N * 2);
    let mut val_stream = Vec::with_capacity(COL_N * 2);
    let mut meta_col = Vec::with_capacity(COL_N);

    let mut state: u64 = 0x243F6A8885A308D3;
    let mut prev_val: i64 = 1000;

    for _ in 0..COL_N {
        state = state.wrapping_add(0x9E3779B97F4A7C15);
        let mut z = state;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
        let r = z ^ (z >> 31);

        let sel = r & 15;
        let ts_delta: u64 = if sel == 0 {
            16384 + ((r >> 8) & 0x7FFF)
        } else if (sel & 3) == 0 {
            128 + ((r >> 8) & 0x3FFF)
        } else {
            1 + ((r >> 8) & 0x7E)
        };

        let mut tv = ts_delta;
        loop {
            let b = (tv & 0x7F) as u8;
            tv >>= 7;
            if tv == 0 {
                ts_stream.push(b);
                break;
            }
            ts_stream.push(b | 0x80);
        }

        let mut cur_val: i64 = if ((r >> 20) & 7) == 0 {
            ((r >> 23) % 16000) as i64 - 1500
        } else {
            prev_val + ((r >> 23) % 120) as i64 - 60
        };
        if cur_val < -2000 || cur_val > 15000 {
            cur_val = ((r >> 32) % 6000) as i64 - 1000;
        }
        let vdelta = cur_val - prev_val;
        prev_val = cur_val;

        let uv = vdelta as u64;
        let neg = 0u64.wrapping_sub((vdelta < 0) as u64);
        let mut zz = (uv << 1) ^ neg;
        loop {
            let b = (zz & 0x7F) as u8;
            zz >>= 7;
            if zz == 0 {
                val_stream.push(b);
                break;
            }
            val_stream.push(b | 0x80);
        }

        let flags = ((r >> 40) & 0xF) as u16;
        let cat = ((r >> 44) & 0x3F) as u16;
        let region = ((r >> 50) & 0x3F) as u16;
        meta_col.push((flags & 0xF) | ((cat & 0x3F) << 4) | ((region & 0x3F) << 10));
    }

    let mut agg = [RegionAgg {
        count: 0,
        sum: 0,
        min: i64::MAX,
        max: i64::MIN,
    }; COL_REGIONS];

    let t0 = Instant::now();
    run_columnar(&ts_stream, &val_stream, &meta_col, &mut agg);
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let mut chk_acc: u64 = 0x9E3779B97F4A7C15;
    for r in 0..COL_REGIONS {
        chk_acc ^= (agg[r].count as u64).wrapping_mul(0xBF58476D1CE4E5B9);
        chk_acc = chk_acc.rotate_left(11);
        chk_acc ^= (agg[r].sum as u64).wrapping_mul(0x94D049BB133111EB);
        chk_acc = chk_acc.rotate_left(7);
        chk_acc ^= agg[r].min as u64;
        chk_acc ^= (agg[r].max as u64) << 13;
    }
    let chk = (chk_acc & 0x7FFFFFFFFFFFFFFF) as i64;

    println!("time_ms={:.3} checksum={}", dt_ms, chk);
}
