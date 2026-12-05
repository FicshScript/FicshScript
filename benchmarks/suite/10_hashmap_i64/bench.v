// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

@[noinline]
fn run_hashmap_round(ins_keys []i64, qry_keys []i64) i64 {
	mut m := map[i64]i64{}
	for i, k in ins_keys {
		m[k] = i64(i) * 31 + 7
	}
	mut sum := i64(0)
	mut hits := i64(0)
	for qk in qry_keys {
		if val := m[qk] {
			sum += val
			hits++
		}
	}
	return sum + hits
}

fn main() {
	n_ins := 500000
	n_qry := 2000000
	mut ins_keys := []i64{len: n_ins}
	mut qry_keys := []i64{len: n_qry}

	mut st := u64(0x123456789ABCDEF0)
	for i in 0 .. n_ins {
		st ^= st << 13; st ^= st >> 7; st ^= st << 17
		ins_keys[i] = i64(st)
	}
	mut st2 := u64(0xFEDCBA9876543210)
	for q in 0 .. n_qry {
		st2 ^= st2 << 13; st2 ^= st2 >> 7; st2 ^= st2 << 17
		if (q & 1) == 0 {
			idx := int((st2 >> 8) % u64(n_ins))
			qry_keys[q] = ins_keys[idx]
		} else {
			qry_keys[q] = i64(st2 ^ u64(0x5555555555555555))
		}
	}

	sw := time.new_stopwatch()
	mut acc := i64(0)
	for _ in 0 .. 3 {
		acc += run_hashmap_round(ins_keys, qry_keys)
	}
	ms := f64(sw.elapsed().nanoseconds()) / 1e6
	println('time_ms=${ms:.3f} checksum=${acc}')
}
