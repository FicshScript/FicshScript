// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import net
import time

const msg_len = 64
const warmup_reqs = 100
const timed_reqs = 8000

fn read_exact(mut conn net.TcpConn, mut buf []u8) bool {
	mut got := 0
	for got < buf.len {
		n := conn.read(mut buf[got..]) or { return false }
		if n <= 0 {
			return false
		}
		got += n
	}
	return true
}

fn write_exact(mut conn net.TcpConn, buf []u8) bool {
	mut sent := 0
	for sent < buf.len {
		n := conn.write(buf[sent..]) or { return false }
		if n <= 0 {
			return false
		}
		sent += n
	}
	return true
}

fn server_worker(mut ln net.TcpListener, total_reqs int) {
	mut cli := ln.accept() or { return }
	defer {
		cli.close() or {}
	}
	mut buf := []u8{len: msg_len}
	for _ in 0 .. total_reqs {
		if !read_exact(mut cli, mut buf) {
			break
		}
		for k in 0 .. msg_len {
			buf[k] = u8((int(buf[k] ^ u8(0x5A)) + k) & 255)
		}
		if !write_exact(mut cli, buf) {
			break
		}
	}
}

fn main() {
	mut ln := net.listen_tcp(.ip, '127.0.0.1:0') or { panic(err) }
	addr := ln.addr() or { panic(err) }
	addr_str := addr.str()
	total_reqs := warmup_reqs + timed_reqs

	sth := spawn server_worker(mut ln, total_reqs)

	mut cfd := net.dial_tcp(addr_str) or { panic(err) }
	mut lats := []i64{len: timed_reqs}
	mut req := []u8{len: msg_len}
	mut resp := []u8{len: msg_len}

	for w in 0 .. warmup_reqs {
		for k in 0 .. msg_len {
			req[k] = u8((w + k) & 255)
		}
		write_exact(mut cfd, req)
		read_exact(mut cfd, mut resp)
	}

	mut acc := u64(0xcbf29ce484222325)
	sw_all := time.new_stopwatch()
	for r in 0 .. timed_reqs {
		base := (r * 31 + 7) & 255
		for k in 0 .. msg_len {
			req[k] = u8((base + k * 3) & 255)
		}
		sw := time.new_stopwatch()
		write_exact(mut cfd, req)
		read_exact(mut cfd, mut resp)
		lats[r] = sw.elapsed().nanoseconds()
		acc = (acc ^ u64(resp[0]) ^ (u64(resp[31]) << 8) ^ (u64(resp[63]) << 16)) * u64(0x00000100000001b3)
	}
	ms := f64(sw_all.elapsed().nanoseconds()) / 1e6

	cfd.close() or {}
	sth.wait()
	ln.close() or {}

	lats.sort()
	p50_us := f64(lats[timed_reqs / 2]) / 1000.0
	p99_us := f64(lats[(timed_reqs * 99) / 100]) / 1000.0
	p999_us := f64(lats[(timed_reqs * 999) / 1000]) / 1000.0
	chk := i64(acc & u64(0x7FFFFFFFFFFFFFFF))
	println('time_ms=${ms:.3f} checksum=${chk} p50_us=${p50_us:.2f} p99_us=${p99_us:.2f} p999_us=${p999_us:.2f}')
}
