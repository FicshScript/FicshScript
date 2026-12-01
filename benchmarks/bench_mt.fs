// =============================================================================
// benchmarks/bench_mt.fs — Multithreading Scaling & Allocator Contention Benchmark
// Measures:
//   1. parallel_for compute scaling across 1, 2, 4, 8, 16 threads
//   2. Concurrent heap_alloc/heap_free throughput across 1, 2, 4, 8 threads
//   3. Single-threaded allocator baseline (compare --single-threaded vs default!)
// =============================================================================

import std.os
import std.mem
import std.sync
import std.io

// --- 1. CPU-Bound Compute Kernel (splitmix64 iterated hash) ---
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

// --- 2. Concurrent Heap Alloc/Free Throughput Kernel ---
struct AllocBenchCtx {
    tid: i64,
    ops: i64,
    sum: u64,
}

fn alloc_bench_worker(c: *AllocBenchCtx) {
    var acc: u64 = 0 as u64
    var ring: [32]*u8
    var i: i64 = 0
    while i < 32 { ring[i] = null as *u8; i += 1 }
    i = 0
    while i < c.ops {
        let slot = i & 31
        if ring[slot] != null {
            acc += (ring[slot][0] as u64)
            heap_free(ring[slot])
        }
        let sz = 32 + ((i * 17 + c.tid * 31) & 192)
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
    c.sum = acc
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

fn print_speedup(t1: i64, tn: i64) {
    if tn <= 0 { return }
    let x100 = (t1 * 100) / tn
    io_print_i64(x100 / 100)
    io_print(".")
    let rem = x100 % 100
    if rem < 10 { io_print("0") }
    io_print_i64(rem)
    io_print("x")
}

fn main() -> i64 {
    io_print("=== FicshScript Multithreading Benchmark (detected CPUs = ")
    io_print_i64(cpu_count())
    io_println(") ===")

    // 0. Single-threaded allocator baseline BEFORE spawning any threads (best of 5 runs)!
    var st_ctx = AllocBenchCtx { tid: 0, ops: 500000, sum: 0 as u64 }
    alloc_bench_worker(&st_ctx) // warmup
    var best_st_ns: i64 = 999999999999
    for rep in 0..5 {
        let st_t0 = os_clock_ns()
        alloc_bench_worker(&st_ctx)
        let d = os_clock_ns() - st_t0
        if d < best_st_ns { best_st_ns = d }
    }
    let st_mops10 = (500000 * 10000) / (best_st_ns + 1)
    io_print("  [Single-thread pre-MT] 500k alloc+free: ")
    print_ms(best_st_ns)
    io_print(" (")
    io_print_i64(st_mops10 / 10)
    io_print(".")
    io_print_i64(st_mops10 % 10)
    io_println(" Mops/s)")

    comptime if threading == "single" {
        return 0
    }

    // 1. Compute scaling across 1, 2, 4, 8, 16 threads via parallel_for
    let N: i64 = 131072
    let ROUNDS: i64 = 200
    let out = heap_alloc(N * sizeof(u64)) as *u64
    var cctx = ComputeCtx { out: out, rounds: ROUNDS }
    // Warm up CPU boost clock once
    compute_chunk(0, 4096, (&cctx) as *void)

    io_println("\n[1] parallel_for Compute Scaling (131,072 x 200 splitmix64 rounds):")
    var t1_ns: i64 = 0
    var tc_list: [5]i64
    tc_list[0] = 1; tc_list[1] = 2; tc_list[2] = 4; tc_list[3] = 8; tc_list[4] = 16
    var ci: i64 = 0
    while ci < 5 {
        let nt = tc_list[ci]
        var best_ns: i64 = 999999999999
        if nt == 1 {
            for rep in 0..3 {
                let t0 = os_clock_ns()
                compute_chunk(0, N, (&cctx) as *void)
                let d = os_clock_ns() - t0
                if d < best_ns { best_ns = d }
            }
            t1_ns = best_ns
        } else {
            var tp: ThreadPool
            tpool_init(&tp, nt - 1, 64)
            parallel_for(&tp, 256, 32, compute_chunk, (&cctx) as *void)
            for rep in 0..3 {
                let t0 = os_clock_ns()
                parallel_for(&tp, N, 512, compute_chunk, (&cctx) as *void)
                let d = os_clock_ns() - t0
                if d < best_ns { best_ns = d }
            }
            tpool_destroy(&tp)
        }
        var chk: u64 = out[0] ^ out[N / 2] ^ out[N - 1]
        io_print("  threads=")
        io_print_i64(nt)
        io_print(" : ")
        print_ms(best_ns)
        io_print("  speedup=")
        print_speedup(t1_ns, best_ns)
        io_print("  chk=")
        io_print_i64((chk & (0xFFFF as u64)) as i64)
        io_println("")
        ci += 1
    }
    heap_free(out as *u8)

    // 2. Concurrent Allocator Throughput across 1, 2, 4, 8 threads (500k ops EACH)
    io_println("\n[2] Concurrent Heap Allocator Scaling (500k alloc+free per thread):")
    var at_list: [4]i64
    at_list[0] = 1; at_list[1] = 2; at_list[2] = 4; at_list[3] = 8
    var ai: i64 = 0
    while ai < 4 {
        let nt = at_list[ai]
        var ctxs: [8]AllocBenchCtx
        var ths: [8]Thread
        for k in 0..nt {
            ctxs[k].tid = k; ctxs[k].ops = 500000; ctxs[k].sum = 0 as u64
        }
        let t0 = os_clock_ns()
        if nt == 1 {
            mem_enable_mt()
            alloc_bench_worker(&ctxs[0])
        } else {
            for k in 0..nt { ths[k] = thread_spawn[AllocBenchCtx](alloc_bench_worker, &ctxs[k]) }
            for k in 0..nt { thread_join(&ths[k]) }
        }
        let ns = os_clock_ns() - t0
        let total_ops = nt * 500000
        let mops_x10 = (total_ops * 10000) / (ns + 1)
        io_print("  threads=")
        io_print_i64(nt)
        io_print(" : ")
        print_ms(ns)
        io_print("  total=")
        io_print_i64(mops_x10 / 10)
        io_print(".")
        io_print_i64(mops_x10 % 10)
        io_println(" Mops/s")
        ai += 1
    }
    return 0
}
