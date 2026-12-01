// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// benchmarks/bench_mt.fs — Reproducible Multithreading Scaling Benchmark
// Methodology:
//   - Warmup run before timed trials; reports MEDIAN (plus min..max) of 5 trials
//   - Barrier-synchronized steady-state timing for concurrent allocator loops
//   - Exact output checksums printed on every workload to prevent DCE
//   - Measures:
//       [0] Single-threaded pre-MT allocator baseline (2M alloc+free)
//       [1] parallel_for CPU-bound compute scaling (1, 2, 4, 8, 16 threads)
//       [2] Steady-state concurrent heap_alloc/heap_free scaling (1, 2, 4, 8 T)
//       [3] Cross-thread producer-alloc -> consumer-free throughput (2, 4, 8 T)
// =============================================================================

import std.os
import std.mem
import std.sync
import std.io

fn sort5(a: *i64) {
    var i: i64 = 1
    while i < 5 {
        let key = a[i]
        var j = i - 1
        while j >= 0 && a[j] > key {
            a[j + 1] = a[j]
            j -= 1
        }
        a[j + 1] = key
        i += 1
    }
}

fn print_ms(ns: i64) {
    let ms_int = ns / 1000000
    let ms_frac = (ns % 1000000) / 1000
    io_print_i64(ms_int)
    io_print(".")
    if ms_frac < 100 { io_print("0") }
    if ms_frac < 10 { io_print("0") }
    io_print_i64(ms_frac)
    io_print(" ms")
}

fn print_fixed2(val_x100: i64) {
    io_print_i64(val_x100 / 100)
    io_print(".")
    let rem = val_x100 % 100
    if rem < 10 { io_print("0") }
    io_print_i64(rem)
}

fn print_mops(total_ops: i64, ns: i64) {
    let mops10 = (total_ops * 10000) / (ns + 1)
    io_print_i64(mops10 / 10)
    io_print(".")
    io_print_i64(mops10 % 10)
    io_print(" Mops/s")
}

// --- [1] CPU-Bound Compute Kernel (splitmix64 iterated hash) ---
struct ComputeCtx {
    out: *u64,
    rounds: i64,
}

fn compute_chunk(s: i64, e: i64, raw: *void) {
    let ctx = raw as *ComputeCtx
    let out = ctx.out
    let rounds = ctx.rounds
    var i = s
    while i < e {
        var z: u64 = (i as u64) * (0x9E3779B97F4A7C15 as u64) + (1 as u64)
        var r: i64 = 0
        while r < rounds {
            z = (z ^ (z >> 30)) * (0xBF58476D1CE4E5B9 as u64)
            z = (z ^ (z >> 27)) * (0x94D049BB133111EB as u64)
            z = z ^ (z >> 31)
            r += 1
        }
        out[i] = z
        i += 1
    }
}

// --- [2] Barrier-Synchronized Steady-State Concurrent Allocator Kernel ---
struct AllocBenchCtx {
    tid: i64,
    ops: i64,
    trials: i64,
    bar_start: *Barrier,
    bar_end: *Barrier,
    sum: u64,
}

fn alloc_bench_loop(tid: i64, ops: i64) -> u64 {
    var acc: u64 = 0 as u64
    var ring: [32]*u8
    var i: i64 = 0
    while i < 32 { ring[i] = null as *u8; i += 1 }
    i = 0
    while i < ops {
        let slot = i & 31
        if ring[slot] != null {
            acc += (ring[slot][0] as u64)
            heap_free(ring[slot])
        }
        let sz = 32 + ((i * 17 + tid * 31) & 192)
        let p = heap_alloc(sz)
        p[0] = (i & 255) as u8
        ring[slot] = p
        i += 1
    }
    i = 0
    while i < 32 {
        if ring[i] != null {
            acc += (ring[i][0] as u64)
            heap_free(ring[i])
        }
        i += 1
    }
    return acc
}

fn alloc_bench_worker(c: *AllocBenchCtx) {
    // Warm up this thread's allocator shard & slab before timed trials
    var acc = alloc_bench_loop(c.tid, 20000)
    var t: i64 = 0
    while t < c.trials {
        barrier_wait(c.bar_start)
        acc += alloc_bench_loop(c.tid, c.ops)
        barrier_wait(c.bar_end)
        t += 1
    }
    c.sum = acc
}

// --- [3] Cross-Thread Producer-Alloc -> Consumer-Free Kernel ---
struct XferProdCtx {
    ch: *Channel[*u8],
    count: i64,
    tid: i64,
}
fn xfer_prod(c: *XferProdCtx) {
    var i: i64 = 0
    while i < c.count {
        let sz = 32 + ((i * 19 + c.tid * 13) & 192)
        let p = heap_alloc(sz)
        p[0] = ((i ^ c.tid) & 255) as u8
        chan_send[*u8](c.ch, p)
        i += 1
    }
}
struct XferConsCtx {
    ch: *Channel[*u8],
    sum: *AtomicU64,
}
fn xfer_cons(c: *XferConsCtx) {
    var acc: u64 = 0 as u64
    var p: *u8 = null as *u8
    while chan_recv[*u8](c.ch, &p) {
        acc += (p[0] as u64)
        heap_free(p)
    }
    au64_fetch_add(c.sum, acc)
}

fn main() -> i64 {
    io_print("=== FicshScript Multithreading Benchmark (detected CPUs = ")
    io_print_i64(cpu_count())
    io_println(", median of 5 trials) ===")

    // [0] Single-threaded allocator baseline BEFORE enabling MT mode (2M alloc+free)
    let ST_OPS: i64 = 2000000
    var st_acc = alloc_bench_loop(0, 50000) // warmup
    var st_times: [5]i64
    for rep in 0..5 {
        let t0 = os_clock_ns()
        st_acc += alloc_bench_loop(0, ST_OPS)
        st_times[rep] = os_clock_ns() - t0
    }
    sort5(&st_times[0])
    io_print("  [Single-thread pre-MT] 2M alloc+free: median=")
    print_ms(st_times[2])
    io_print(" (")
    print_mops(ST_OPS, st_times[2])
    io_print(", min=")
    print_ms(st_times[0])
    io_print(", max=")
    print_ms(st_times[4])
    io_print(", chk=")
    io_print_i64((st_acc & (0xFFFF as u64)) as i64)
    io_println(")")

    comptime if threading == "single" {
        return 0
    }

    // [1] Compute scaling across 1, 2, 4, 8, 16 threads via parallel_for
    let N: i64 = 262144
    let ROUNDS: i64 = 200
    let out = heap_alloc(N * sizeof(u64)) as *u64
    var cctx = ComputeCtx { out: out, rounds: ROUNDS }
    // Full-size warmup to stabilize CPU boost clocks before 1T baseline
    compute_chunk(0, N, (&cctx) as *void)

    io_println("\n[1] parallel_for Compute Scaling (262,144 x 200 splitmix64 rounds, median of 5):")
    var t1_med: i64 = 0
    var tc_list: [5]i64
    tc_list[0] = 1; tc_list[1] = 2; tc_list[2] = 4; tc_list[3] = 8; tc_list[4] = 16
    var ci: i64 = 0
    while ci < 5 {
        let nt = tc_list[ci]
        var times: [5]i64
        if nt == 1 {
            for rep in 0..5 {
                let t0 = os_clock_ns()
                compute_chunk(0, N, (&cctx) as *void)
                times[rep] = os_clock_ns() - t0
            }
            sort5(&times[0])
            t1_med = times[2]
        } else {
            var tp: ThreadPool
            tpool_init(&tp, nt - 1, 64)
            parallel_for(&tp, 4096, 256, compute_chunk, (&cctx) as *void)
            for rep in 0..5 {
                let t0 = os_clock_ns()
                parallel_for(&tp, N, 512, compute_chunk, (&cctx) as *void)
                times[rep] = os_clock_ns() - t0
            }
            tpool_destroy(&tp)
            sort5(&times[0])
        }
        let med = times[2]
        var spd100: i64 = 100
        if med > 0 { spd100 = (t1_med * 100) / med }
        let eff100 = spd100 / nt
        let chk = out[0] ^ out[N / 2] ^ out[N - 1]
        io_print("  threads=")
        io_print_i64(nt)
        io_print(" : median=")
        print_ms(med)
        io_print("  speedup=")
        print_fixed2(spd100)
        io_print("x  eff=")
        io_print_i64(eff100)
        io_print("%  chk=")
        io_print_i64((chk & (0xFFFF as u64)) as i64)
        io_println("")
        ci += 1
    }
    heap_free(out as *u8)

    // [2] Barrier-Synchronized Steady-State Concurrent Allocator Scaling (2M ops/thread)
    let AOPS: i64 = 2000000
    io_println("\n[2] Steady-State Concurrent Allocator Scaling (2M alloc+free per thread, barrier-synced, median of 5):")
    var at_list: [4]i64
    at_list[0] = 1; at_list[1] = 2; at_list[2] = 4; at_list[3] = 8
    var mops1_x10: i64 = 0
    var ai: i64 = 0
    while ai < 4 {
        let nt = at_list[ai]
        var times: [5]i64
        var total_chk: u64 = 0 as u64
        if nt == 1 {
            // Run 1T baseline through identical worker path so 1T vs 2/4/8T compare apples-to-apples
            var bar_s: Barrier; barrier_init(&bar_s, 2)
            var bar_e: Barrier; barrier_init(&bar_e, 2)
            var c0 = AllocBenchCtx { tid: 0, ops: AOPS, trials: 5, bar_start: &bar_s, bar_end: &bar_e, sum: 0 as u64 }
            var t0_th = thread_spawn[AllocBenchCtx](alloc_bench_worker, &c0)
            for rep in 0..5 {
                barrier_wait(&bar_s)
                let t0 = os_clock_ns()
                barrier_wait(&bar_e)
                times[rep] = os_clock_ns() - t0
            }
            thread_join(&t0_th)
            total_chk = c0.sum
        } else {
            var bar_s: Barrier; barrier_init(&bar_s, nt + 1)
            var bar_e: Barrier; barrier_init(&bar_e, nt + 1)
            var ctxs: [8]AllocBenchCtx
            var ths: [8]Thread
            for k in 0..nt {
                ctxs[k].tid = k; ctxs[k].ops = AOPS; ctxs[k].trials = 5
                ctxs[k].bar_start = &bar_s; ctxs[k].bar_end = &bar_e; ctxs[k].sum = 0 as u64
                ths[k] = thread_spawn[AllocBenchCtx](alloc_bench_worker, &ctxs[k])
            }
            for rep in 0..5 {
                barrier_wait(&bar_s)
                let t0 = os_clock_ns()
                barrier_wait(&bar_e)
                times[rep] = os_clock_ns() - t0
            }
            for k in 0..nt {
                thread_join(&ths[k])
                total_chk += ctxs[k].sum
            }
        }
        sort5(&times[0])
        let med = times[2]
        let total_ops = nt * AOPS
        var mops10: i64 = 0
        if med > 0 { mops10 = (total_ops * 10000) / med }
        if nt == 1 { mops1_x10 = mops10 }
        var scale100: i64 = 100
        if mops1_x10 > 0 { scale100 = (mops10 * 100) / mops1_x10 }
        let eff = scale100 / nt
        io_print("  threads=")
        io_print_i64(nt)
        io_print(" : median=")
        print_ms(med)
        io_print("  total=")
        print_mops(total_ops, med)
        io_print("  scale=")
        print_fixed2(scale100)
        io_print("x (")
        io_print_i64(eff)
        io_print("% eff)  chk=")
        io_print_i64((total_chk & (0xFFFF as u64)) as i64)
        io_println("")
        ai += 1
    }

    // [3] Cross-Thread Producer-Alloc -> Consumer-Free Throughput (100k msgs/pair)
    io_println("\n[3] Cross-Thread Alloc -> Channel -> Free Throughput (100k transfers/pair):")
    var xlist: [3]i64
    xlist[0] = 1; xlist[1] = 2; xlist[2] = 4
    var xi: i64 = 0
    while xi < 3 {
        let pairs = xlist[xi]
        var ch: Channel[*u8]; chan_init[*u8](&ch, 256)
        var xsum: AtomicU64; xsum.val = 0 as u64
        var pctx: [4]XferProdCtx
        var cctx = XferConsCtx { ch: &ch, sum: &xsum }
        var pth: [4]Thread
        var cth: [4]Thread
        let t0 = os_clock_ns()
        for k in 0..pairs { cth[k] = thread_spawn[XferConsCtx](xfer_cons, &cctx) }
        for k in 0..pairs {
            pctx[k].ch = &ch; pctx[k].count = 100000; pctx[k].tid = k
            pth[k] = thread_spawn[XferProdCtx](xfer_prod, &pctx[k])
        }
        for k in 0..pairs { thread_join(&pth[k]) }
        chan_close[*u8](&ch)
        for k in 0..pairs { thread_join(&cth[k]) }
        let ns = os_clock_ns() - t0
        chan_free[*u8](&ch)
        io_print("  pairs=")
        io_print_i64(pairs)
        io_print(" (")
        io_print_i64(pairs * 2)
        io_print("T) : ")
        print_ms(ns)
        io_print("  (")
        print_mops(pairs * 100000, ns)
        io_print(", chk=")
        io_print_i64((au64_load(&xsum) & (0xFFFF as u64)) as i64)
        io_println(")")
        xi += 1
    }
    return 0
}
