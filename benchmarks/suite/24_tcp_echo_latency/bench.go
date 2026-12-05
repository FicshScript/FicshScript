// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package main

import (
	"fmt"
	"io"
	"net"
	"sort"
	"sync"
	"time"
)

const (
	msgLen     = 64
	warmupReqs = 100
	timedReqs  = 8000
)

func main() {
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		panic(err)
	}
	addr := ln.Addr().String()
	totalReqs := warmupReqs + timedReqs

	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		cli, err := ln.Accept()
		if err != nil {
			return
		}
		defer cli.Close()
		var buf [msgLen]byte
		for i := 0; i < totalReqs; i++ {
			if _, err := io.ReadFull(cli, buf[:]); err != nil {
				break
			}
			for k := 0; k < msgLen; k++ {
				buf[k] = byte((int(buf[k]^0x5A) + k) & 255)
			}
			if _, err := cli.Write(buf[:]); err != nil {
				break
			}
		}
	}()

	cfd, err := net.Dial("tcp", addr)
	if err != nil {
		panic(err)
	}
	lats := make([]int64, timedReqs)
	var req [msgLen]byte
	var resp [msgLen]byte

	for w := 0; w < warmupReqs; w++ {
		for k := 0; k < msgLen; k++ {
			req[k] = byte((w + k) & 255)
		}
		if _, err := cfd.Write(req[:]); err != nil {
			panic(err)
		}
		if _, err := io.ReadFull(cfd, resp[:]); err != nil {
			panic(err)
		}
	}

	var acc uint64 = 0xcbf29ce484222325
	tAll0 := time.Now()
	for r := 0; r < timedReqs; r++ {
		base := (r*31 + 7) & 255
		for k := 0; k < msgLen; k++ {
			req[k] = byte((base + k*3) & 255)
		}
		t0 := time.Now()
		if _, err := cfd.Write(req[:]); err != nil {
			panic(err)
		}
		if _, err := io.ReadFull(cfd, resp[:]); err != nil {
			panic(err)
		}
		lats[r] = time.Since(t0).Nanoseconds()
		acc = (acc ^ uint64(resp[0]) ^ (uint64(resp[31]) << 8) ^ (uint64(resp[63]) << 16)) * 0x00000100000001b3
	}
	dtMs := float64(time.Since(tAll0).Nanoseconds()) / 1e6

	cfd.Close()
	wg.Wait()
	ln.Close()

	sort.Slice(lats, func(i, j int) bool { return lats[i] < lats[j] })
	p50Us := float64(lats[timedReqs/2]) / 1000.0
	p99Us := float64(lats[(timedReqs*99)/100]) / 1000.0
	p999Us := float64(lats[(timedReqs*999)/1000]) / 1000.0
	chk := int64(acc & 0x7FFFFFFFFFFFFFFF)
	fmt.Printf("time_ms=%.3f checksum=%d p50_us=%.2f p99_us=%.2f p999_us=%.2f\n",
		dtMs, chk, p50Us, p99Us, p999Us)
}
