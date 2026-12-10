// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import time

const radix_n = 8388608
const radix_threads = 8
const radix_chunk = radix_n / radix_threads
const radix_rounds = 2

struct SharedRadix {
	orig []u64
mut:
	src     []u64
	dst     []u64
	hist    []u64
	offsets []u64
}

fn worker_loop(mut sh SharedRadix, tid int, go_ch chan int, done_ch chan int) {
	start := tid * radix_chunk
	end := start + radix_chunk
	hbase := tid * 256
	mut local_hist := [256]u64{}
	mut local_off := [256]u64{}

	for {
		cmd := <-go_ch
		if cmd < 0 {
			return
		}
		if cmd == 0 {
			for i := start; i < end; i++ {
				sh.src[i] = sh.orig[i]
			}
			done_ch <- 1
		} else if cmd >= 10 && cmd < 20 {
			shift := u64((cmd - 10) * 8)
			use_a := (cmd - 10) % 2 == 0
			for b := 0; b < 256; b++ {
				local_hist[b] = 0
			}
			if use_a {
				for i := start; i < end; i++ {
					v := sh.src[i]
					local_hist[int((v >> shift) & u64(0xFF))]++
				}
			} else {
				for i := start; i < end; i++ {
					v := sh.dst[i]
					local_hist[int((v >> shift) & u64(0xFF))]++
				}
			}
			for b := 0; b < 256; b++ {
				sh.hist[hbase + b] = local_hist[b]
			}
			done_ch <- 1
		} else if cmd >= 20 && cmd < 30 {
			shift := u64((cmd - 20) * 8)
			use_a := (cmd - 20) % 2 == 0
			for b := 0; b < 256; b++ {
				local_off[b] = sh.offsets[hbase + b]
			}
			if use_a {
				for i := start; i < end; i++ {
					v := sh.src[i]
					bucket := int((v >> shift) & u64(0xFF))
					dst_idx := local_off[bucket]
					local_off[bucket] = dst_idx + 1
					sh.dst[int(dst_idx)] = v
				}
			} else {
				for i := start; i < end; i++ {
					v := sh.dst[i]
					bucket := int((v >> shift) & u64(0xFF))
					dst_idx := local_off[bucket]
					local_off[bucket] = dst_idx + 1
					sh.src[int(dst_idx)] = v
				}
			}
			done_ch <- 1
		}
	}
}

fn dispatch_all(go_chs []chan int, cmd int) {
	for k in 0 .. 7 {
		go_chs[k] <- cmd
	}
}

fn wait_all(done_ch chan int) {
	for _ in 0 .. 7 {
		_ := <-done_ch
	}
}

fn main() {
	mut orig := []u64{len: radix_n}
	mut state := u64(0x123456789ABCDEF0)
	for i in 0 .. radix_n {
		state += u64(0x9E3779B97F4A7C15)
		mut z := state
		z = (z ^ (z >> 30)) * u64(0xBF58476D1CE4E5B9)
		z = (z ^ (z >> 27)) * u64(0x94D049BB133111EB)
		orig[i] = z ^ (z >> 31)
	}

	mut sh := &SharedRadix{
		orig: orig
		src: []u64{len: radix_n}
		dst: []u64{len: radix_n}
		hist: []u64{len: radix_threads * 256}
		offsets: []u64{len: radix_threads * 256}
	}

	mut go_chs := []chan int{cap: 7}
	for _ in 0 .. 7 {
		go_chs << chan int{cap: 1}
	}
	done_ch := chan int{cap: 7}

	mut ths := []thread{cap: 7}
	for k in 0 .. 7 {
		ths << spawn worker_loop(mut sh, k + 1, go_chs[k], done_ch)
	}

	mut local_hist := [256]u64{}
	mut local_off := [256]u64{}

	sw := time.new_stopwatch()
	for _ in 0 .. radix_rounds {
		dispatch_all(go_chs, 0)
		for i := 0; i < radix_chunk; i++ {
			sh.src[i] = sh.orig[i]
		}
		wait_all(done_ch)

		for pass in 0 .. 8 {
			shift := u64(pass * 8)
			use_a := pass % 2 == 0
			dispatch_all(go_chs, 10 + pass)
			for b := 0; b < 256; b++ {
				local_hist[b] = 0
			}
			if use_a {
				for i := 0; i < radix_chunk; i++ {
					v := sh.src[i]
					local_hist[int((v >> shift) & u64(0xFF))]++
				}
			} else {
				for i := 0; i < radix_chunk; i++ {
					v := sh.dst[i]
					local_hist[int((v >> shift) & u64(0xFF))]++
				}
			}
			for b := 0; b < 256; b++ {
				sh.hist[b] = local_hist[b]
			}
			wait_all(done_ch)

			mut pos := u64(0)
			for b := 0; b < 256; b++ {
				for t := 0; t < radix_threads; t++ {
					idx := t * 256 + b
					c := sh.hist[idx]
					sh.offsets[idx] = pos
					pos += c
				}
			}

			dispatch_all(go_chs, 20 + pass)
			for b := 0; b < 256; b++ {
				local_off[b] = sh.offsets[b]
			}
			if use_a {
				for i := 0; i < radix_chunk; i++ {
					v := sh.src[i]
					bucket := int((v >> shift) & u64(0xFF))
					dst_idx := local_off[bucket]
					local_off[bucket] = dst_idx + 1
					sh.dst[int(dst_idx)] = v
				}
			} else {
				for i := 0; i < radix_chunk; i++ {
					v := sh.dst[i]
					bucket := int((v >> shift) & u64(0xFF))
					dst_idx := local_off[bucket]
					local_off[bucket] = dst_idx + 1
					sh.src[int(dst_idx)] = v
				}
			}
			wait_all(done_ch)
		}
	}
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	dispatch_all(go_chs, -1)
	ths.wait()

	mut violations := u64(0)
	for i := 1; i < radix_n; i++ {
		if sh.src[i] < sh.src[i - 1] {
			violations++
		}
	}

	mut acc := violations * u64(0x9E3779B97F4A7C15)
	for k in 0 .. 7 {
		idx := (k * radix_n) / 7
		acc ^= sh.src[idx] * u64(k + 1)
		acc = (acc << 7) | (acc >> 57)
	}
	acc ^= sh.src[radix_n - 1] * u64(8)
	chk := i64(acc & u64(0x7FFFFFFFFFFFFFFF))
	println('time_ms=${ms:.3f} checksum=${chk}')
}
