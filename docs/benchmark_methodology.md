# Benchmark Methodology, Results, and Verification Matrix

This document covers how the FicshScript benchmark suite is structured and run, the recorded before- and after-optimization measurements on the x86-64 reference machine, trial dispersion statistics, extended toolchain/TSan/scaling/startup benchmarks, measurement caveats, and the cross-platform CI verification matrix.

Raw measurements (all 336 workload/configuration cells across 24 workloads, per-trial timings, interquartile ranges, standard deviations, compile times, binary sizes, peak RSS, tail latencies, and verified output checksums) are checked into the repository:

- After optimizations (`26.1.3.1` full 24-workload suite): [26.1.3.1_ryzen7700x_full.json](../benchmarks/results/26.1.3.1_ryzen7700x_full.json) | [26.1.3.1_ryzen7700x_full.csv](../benchmarks/results/26.1.3.1_ryzen7700x_full.csv) | [26.1.3.1_ryzen7700x_report.md](../benchmarks/results/26.1.3.1_ryzen7700x_report.md)
- Extended toolchain, scaling, size-frontier, TSan, ablation, and cold-startup suite (`26.1.3.1`): [26.1.3.1_ryzen7700x_toolchain.json](../benchmarks/results/26.1.3.1_ryzen7700x_toolchain.json) | [26.1.3.1_ryzen7700x_toolchain_report.md](../benchmarks/results/26.1.3.1_ryzen7700x_toolchain_report.md)
- Pre-optimization baseline (`v26.1.3.1`, initial 18-workload suite, commit `314f9cc`): [26.1.3.1_ryzen7700x_before.json](../benchmarks/results/26.1.3.1_ryzen7700x_before.json) | [26.1.3.1_ryzen7700x_before.csv](../benchmarks/results/26.1.3.1_ryzen7700x_before.csv)
- Historical `26.1.0.1` / `26.1.1.0` / `26.1.2.0` 7-workload archive: [26.1.2.0_ryzen7700x.json](../benchmarks/results/26.1.2.0_ryzen7700x.json) | [26.1.2.0_ryzen7700x.csv](../benchmarks/results/26.1.2.0_ryzen7700x.csv) | [benchmark_26_1_2_0.png](../assets/benchmark_26_1_2_0.png)

## Before and After Optimization Charts (`26.1.3.1`)

The after-optimization chart covers the expanded 24-workload suite across all 6 languages on the same host, kernel, and reference toolchains as the original pre-optimization 18-workload baseline (`314f9cc`, whose 18 workload sources remain unchanged).

### After Optimizations (24 Workloads)

![FicshScript 26.1.3.1 Benchmarks — After Optimizations](../assets/benchmark_26_1_3_1_comprehensive.png)

### Before Optimizations (Initial 18-Workload Baseline)

![FicshScript 26.1.3.1 Benchmarks — Before Optimizations](../assets/benchmark_26_1_3_1_before.png)

## 1. Environment and Reproducibility

Reference machine used for all `26.1.3.1` runs:

- CPU: AMD Ryzen 7 7700X (8 physical cores / 16 logical CPUs, `performance` scaling governor)
- OS: `Linux 7.3.7-2-cachyos-eac` (`x86_64`)
- Core pinning: single-threaded workloads pinned to `taskset -c 0`; multithreaded workloads pinned 1:1 across physical cores `taskset -c 0,1,2,3,4,5,6,7`
- Toolchains:
  - `ficshc`: `26.1.3.1` (native `x86_64-linux`, built via `./build.sh`)
  - `gcc`: `gcc (GCC) 16.2.1 20261122`
  - `clang`: `clang version 23.1.5`
  - `rustc`: `rustc 1.100.1 (20ddd0171 2026-11-25)`
  - `go`: `go1.27.4` (`linux/amd64`)
  - `v`: `V 0.5.2`

To rebuild `ficshc` and reproduce the full 24-workload suite, Markdown report, chart, and extended toolchain benchmarks:

```bash
./build.sh --fetch
python3 benchmarks/run_suite.py \
    --ficshc ./build/ficshc \
    --trials 5 \
    --compile-reps 3 \
    --out-prefix build/bench_out/results
python3 benchmarks/report_md.py \
    --input build/bench_out/results.json \
    --output build/bench_out/report.md
python3 benchmarks/plot_suite.py \
    --input build/bench_out/results.json \
    --output build/bench_out/benchmark.png
python3 benchmarks/run_toolchain_bench.py \
    --ficshc ./build/ficshc \
    --out-prefix build/bench_out/toolchain
```

Smaller standalone scripts are also kept in `benchmarks/`:

```bash
./benchmarks/run_benchmarks.sh       # Quick single-threaded C vs FicshScript check
./benchmarks/run_mt_benchmarks.sh    # 1..16 thread scaling and cross-thread channel throughput
```

## 2. Suite Design and Measurement Protocol

### Workloads (`benchmarks/suite/manifest.json`)

The suite spans 24 workloads grouped into 6 categories (5 in Numeric, 4 each in Integer/Control, Data Structures, Allocator/Dispatch, and Concurrency/Net I/O, and 3 in Strings/Bulk Mem):

| Category | ID | Workload | ISA Profile | Threads |
|---|---|---|---|---|
| Numeric, FP & SIMD | `01_simd_f32x4` | SIMD `f32x4` vector transform (SSE2, 409.6M ops) | `baseline` | 1 |
| Numeric, FP & SIMD | `02_simd_f32x8` | SIMD `f32x8` vector transform (AVX2+FMA, 819.2M ops) | `x86-64-v3` | 1 |
| Numeric, FP & SIMD | `03_matmul_f32` | `512x512` `f32` matrix multiply x4 (`ikj`, auto-vectorized) | `baseline` | 1 |
| Numeric, FP & SIMD | `04_nbody_f64` | 5-body orbital integrator (2M steps, scalar `f64` + `sqrt`) | `baseline` | 1 |
| Numeric, FP & SIMD | `20_bvh_raytracer` | BVH sphere raytracer (`640x480`, 256 spheres, `std.math` trig) | `baseline` | 1 |
| Integer, Branching & Control | `05_sieve_qsort` | Sieve of Eratosthenes (4M) + Quicksort (500K `i64`) | `baseline` | 1 |
| Integer, Branching & Control | `06_bytecode_vm` | 19-opcode stack bytecode VM (3M loop iterations) | `baseline` | 1 |
| Integer, Branching & Control | `07_lz77_codec` | LZ77 compress + decompress (4 MB x2 structured text) | `baseline` | 1 |
| Integer, Branching & Control | `19_chacha20_stream` | ChaCha20 stream cipher (64 MB, 16x `u32` ARX + rotates) | `baseline` | 1 |
| Data Structures & Graphs | `08_binary_trees` | Binary trees heap alloc + traversal (depths 4..16) | `baseline` | 1 |
| Data Structures & Graphs | `09_graph_dijkstra` | Dijkstra shortest paths (65K vertices, 393K edges, x4) | `baseline` | 1 |
| Data Structures & Graphs | `10_hashmap_i64` | HashMap `i64` (500K inserts + 2M lookups x3) | `baseline` | 1 |
| Data Structures & Graphs | `11_ecs_pool` | Generational handle pool ECS simulation (40K entities, 80 ticks) | `baseline` | 1 |
| Strings, Parsing & Bulk Mem | `12_json_lex_parse` | JSON lex/parse + string-builder summary (120K records x3) | `baseline` | 1 |
| Strings, Parsing & Bulk Mem | `13_mem_bulk_ops` | Bulk `memcpy`/`memset`/`memcmp`/`strlen` (64 B..1 MB) | `baseline` | 1 |
| Strings, Parsing & Bulk Mem | `14_hash_crc32` | FNV-1a + table-driven IEEE CRC32 (128 MB) | `baseline` | 1 |
| Allocator & Indirect Dispatch | `15_alloc_mixed_churn` | Mixed-size alloc churn (500K, 24 B..4 KB) + `Vec[Rec]` scan (16.4M) | `baseline` | 1 |
| Allocator & Indirect Dispatch | `16_indirect_dispatch` | Indirect function-pointer dispatch (19.66M calls) | `baseline` | 1 |
| Allocator & Indirect Dispatch | `21_arena_ast_eval` | Arena bump allocator + recursive-descent AST evaluation | `baseline` | 1 |
| Allocator & Indirect Dispatch | `22_realloc_large_churn` | Large buffer alloc + `heap_realloc` growth/shrink churn (2 KB..128 KB) | `baseline` | 1 |
| Concurrency, Sync & Net I/O | `17_mt_parallel_compute` | 8-thread parallel SplitMix64 compute (512K x 200 x3) | `baseline` | 8 |
| Concurrency, Sync & Net I/O | `18_mt_channel_pipeline` | 4P1C bounded channel pipeline (1M `u64` messages, cap=256) | `baseline` | 5 |
| Concurrency, Sync & Net I/O | `23_mt_rwlock_atomic` | 8T contended `RWLock` (90R/10W) + 4P4C lock-free MPMC ring | `baseline` | 8 |
| Concurrency, Sync & Net I/O | `24_tcp_echo_latency` | Loopback TCP request/response micro-server (8K RTTs + p50/p99/p99.9) | `baseline` | 2 |

### Configurations and Compiler Flags

Every workload is built across 14 configurations (where `ARCH` is `baseline` / `x86-64` / `v1`, except `02_simd_f32x8` which uses `x86-64-v3` / `v3`):

- FicshScript (`5`): `-O2 --cpu=ARCH --memory={off,fast,strict,provenance}` and `-O3 --cpu=ARCH --memory=fast`.
- GCC 16.2 (`3`): `-O2`, `-O3`, and `-O2 -fsanitize=address,undefined` with `-march=ARCH -lm -pthread`.
- Clang 23.1 (`3`): `-O2`, `-O3`, and `-O2 -fsanitize=address,undefined` with `-march=ARCH -lm -pthread`.
- Rust 1.100 (`1`): `rustc --edition 2021 -C opt-level=3 -C panic=abort -C target-cpu=ARCH`.
- Go 1.27 (`1`): `GOAMD64={v1,v3} go build`.
- V 0.5.2 (`1`): `v -prod -cc gcc -cflags -march=ARCH`.

### Parity, Timing, and Validation Rules

1. **Standard library only**: No external crates, packages, or third-party C libraries are used in any language. Safe Rust implementations contain zero `unsafe` blocks except the explicit x86 SSE2/AVX2 intrinsics in `01_simd_f32x4` and `02_simd_f32x8`. Go and V use portable scalar loops in `01`/`02` (noted in Section 5).
2. **Warmup and interleaved rounds**: Each binary runs one untimed warmup pass, followed by `n = 5` timed rounds. Within each workload, configurations run in interleaved round-robin order, reversing order on alternate rounds so thermal drift or frequency boost decay does not bias one toolchain over another.
3. **Timing and peak RSS (`benchmarks/fsprof.fsc`)**: Runtime and memory are measured out-of-process with `fsprof`, which wraps execution with `CLOCK_MONOTONIC` wall-clock timestamps and child `wait4` `ru_maxrss`.
4. **Compile time and binary size**: Compile latency is the median wall-clock time of 3 clean builds per configuration; binary size is the exact output ELF64 file size in bytes.
5. **Deterministic checksum verification**: Every binary prints a workload checksum checked against the reference output across all 14 configurations (exact integer equality on all 19 integer/memory/MT/net workloads; bounded floating-point tolerance on `01`..`04` and `20`).

## 3. Statistical Methodology and Dispersion

Point estimates in tables and charts use the **median** of the 5 timed trials rather than the arithmetic mean, because single-trial OS scheduling interrupts skew small-sample means. Multi-workload aggregates use the **geometric mean** of ratios normalized to `clang -O3 = 1.00x`, so a 400 ms workload and a 15 ms workload contribute equally on a multiplicative scale.

Because the 6 categories do not all have the same number of workloads (5, 4, 4, 3, 4, 4), the headline grand geometric mean weights each **category geometric mean equally** (`1/6` per domain). Unweighted 24-workload geometric means are reported alongside it below so the weighting effect is visible:

| Configuration | Before (18wl Cat-Weighted) | Before (Unweighted 18) | After (24wl Cat-Weighted) | After (Unweighted 24) |
|---|---:|---:|---:|---:|
| `FS -O2 off` | 1.582x | 1.564x | **1.021x** | **1.029x** |
| `FS -O3 fast` | 1.745x | 1.687x | **1.040x** | **1.048x** |
| `FS -O2 fast` (default) | 1.767x | 1.707x | **1.059x** | **1.070x** |
| `FS -O2 strict` | 4.774x | 4.454x | **1.742x** | **1.755x** |
| `FS -O2 provenance` | 4.382x | 4.234x | **1.811x** | **1.827x** |
| `GCC -O2` | 1.080x | 1.109x | 1.075x | 1.099x |
| `GCC -O3` | 1.001x | 1.015x | 1.011x | 1.022x |
| `Clang -O2` | 1.015x | 1.020x | 1.011x | 1.018x |
| `Clang -O3` | 1.000x | 1.000x | 1.000x | 1.000x |
| `Rust -O3 (safe)` | 1.150x | 1.172x | 1.093x | 1.084x |
| `Go 1.27` | 1.512x | 1.661x | 1.418x | 1.486x |
| `V -prod` | 2.773x | 2.925x | 2.309x | 2.414x |
| `GCC ASan+UBSan` | 2.608x | 2.836x | 2.465x | 2.618x |
| `Clang ASan+UBSan` | 2.996x | 3.335x | 2.775x | 2.951x |

### Trial-to-Trial Dispersion (`n = 5`, All 336 Cells)

Across the 336 workload/configuration cells in the 24-workload post-optimization run:

- Relative interquartile range (`IQR / median`): median `2.79%`, 90th percentile `17.14%`; `129/336` cells (`38.4%`) are below `2%` and `232/336` (`69.0%`) are below `5%`.
- Coefficient of variation (`stddev / median`): median `3.14%`, 90th percentile `18.26%`.
- FicshScript cells only (`120` cells): median `IQR / median = 2.67%`, 90th percentile `13.50%`, median `CV = 2.87%`.
- Pre-optimization baseline (`252` cells): median `IQR / median = 2.74%`, 90th percentile `16.25%`, median `CV = 3.83%`.

The highest-variance cells in this capture occurred during transient host background activity on core `0` affecting all toolchains together (most visibly `12_json_lex_parse` across FicshScript, GCC, Go, and V, plus `10_hashmap_i64` and `09_graph_dijkstra` where large random-access tables are sensitive to ASLR and cache-set/THP placement). Small differences (`<10%`) on those cache-sensitive workloads fall within run-to-run variance.

## 4. Before vs After Results (`26.1.3.1`)

### Category Geometric Means (24 Workloads Relative to `Clang -O3 = 1.00x`, Lower Is Faster)

| Category | `FS off` | `FS fast` | `FS -O3 fast` | `FS strict` | `FS prov` | `GCC -O3` | `Rust -O3` | `Go 1.27` | `GCC ASan` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Numeric, FP & SIMD | 1.17x | 1.21x | 1.13x | 1.26x | 1.32x | 1.15x | 1.13x | 3.55x | 5.62x |
| Integer, Branching & Control | 1.12x | 1.12x | 1.12x | 1.83x | 1.85x | 0.95x | 1.08x | 1.20x | 1.80x |
| Data Structures & Graphs | 1.00x | 1.18x | 1.11x | 1.79x | 1.78x | 1.05x | 1.37x | 1.54x | 3.20x |
| Strings, Parsing & Bulk Mem | 0.97x | 0.94x | 0.94x | 1.04x | 1.06x | 0.89x | 1.37x | 1.14x | 1.33x |
| Allocator & Indirect Dispatch | 1.20x | 1.29x | 1.30x | 5.94x | 5.86x | 1.05x | 1.12x | 1.95x | 4.79x |
| Concurrency, Sync & Net I/O | 0.74x | 0.74x | 0.74x | 1.09x | 1.30x | 1.00x | 0.66x | 0.55x | 1.09x |
| **Grand Geomean (24 wl)** | **1.02x** | **1.06x** | **1.04x** | **1.74x** | **1.81x** | **1.01x** | **1.09x** | **1.42x** | **2.47x** |

### Per-Workload Runtimes (Median ms; Initial 18 Show `Before -> After (Speedup)`, New 6 Show `ms (vs Clang -O3)`)

| Workload | `FS off` | `FS fast` | `FS strict` | `FS prov` | `Clang -O3` | `Rust -O3` |
|---|---:|---:|---:|---:|---:|---:|
| `SIMD f32x4` | 21.84 -> 21.56 (`1.01x`) | 22.24 -> 22.00 (`1.01x`) | 22.50 -> 21.78 (`1.03x`) | 21.58 -> 21.99 (`0.98x`) | 22.58 | 23.12 |
| `SIMD f32x8 (AVX2)` | 32.85 -> 22.29 (`1.47x`) | 33.77 -> 25.29 (`1.34x`) | 21.83 -> 23.23 (`0.94x`) | 22.54 -> 23.70 (`0.95x`) | 21.19 | 33.27 |
| `MatMul 512 f32` | 44.65 -> 31.10 (`1.44x`) | 34.38 -> 32.61 (`1.05x`) | 33.53 -> 31.87 (`1.05x`) | 69.85 -> 34.50 (`2.02x`) | 31.97 | 32.21 |
| `N-Body f64` | 100.21 -> 72.30 (`1.39x`) | 94.42 -> 70.15 (`1.35x`) | 113.19 -> 69.41 (`1.63x`) | 96.84 -> 71.43 (`1.36x`) | 58.74 | 68.71 |
| `BVH Raytracer` *(new)* | 45.72 (`1.85x`) | 44.83 (`1.82x`) | 62.36 (`2.52x`) | 69.34 (`2.81x`) | 24.70 | 24.00 |
| `Sieve + Quicksort` | 32.41 -> 27.04 (`1.20x`) | 33.21 -> 26.83 (`1.24x`) | 58.70 -> 41.45 (`1.42x`) | 64.06 -> 41.37 (`1.55x`) | 26.85 | 26.58 |
| `Bytecode VM` | 287.87 -> 82.34 (`3.50x`) | 282.21 -> 86.09 (`3.28x`) | 2979.19 -> 182.81 (`16.30x`) | 3676.87 -> 183.63 (`20.02x`) | 107.77 | 127.38 |
| `LZ77 Codec` | 23.37 -> 20.32 (`1.15x`) | 23.16 -> 19.64 (`1.18x`) | 68.90 -> 40.19 (`1.71x`) | 51.23 -> 41.60 (`1.23x`) | 17.60 | 20.94 |
| `ChaCha20 64MB` *(new)* | 136.20 (`1.77x`) | 134.55 (`1.75x`) | 145.41 (`1.89x`) | 146.00 (`1.89x`) | 77.06 | 76.20 |
| `Binary Trees` | 137.35 -> 124.73 (`1.10x`) | 246.76 -> 174.21 (`1.42x`) | 1540.87 -> 434.78 (`3.54x`) | 1634.25 -> 451.24 (`3.62x`) | 245.85 | 275.41 |
| `Graph Dijkstra` | 57.39 -> 47.24 (`1.21x`) | 65.14 -> 52.52 (`1.24x`) | 333.80 -> 92.62 (`3.60x`) | 260.08 -> 91.49 (`2.84x`) | 41.72 | 51.59 |
| `HashMap i64` | 117.98 -> 76.89 (`1.53x`) | 112.12 -> 95.00 (`1.18x`) | 731.30 -> 88.78 (`8.24x`) | 299.69 -> 88.44 (`3.39x`) | 62.39 | 157.93 |
| `ECS Pool[T]` | 72.01 -> 37.21 (`1.94x`) | 72.93 -> 37.13 (`1.96x`) | 421.73 -> 48.11 (`8.77x`) | 836.99 -> 46.08 (`18.17x`) | 26.37 | 26.74 |
| `JSON Parse+Fmt` | 48.12 -> 17.15 (`2.81x`) | 48.11 -> 15.53 (`3.10x`) | 63.80 -> 19.53 (`3.27x`) | 64.59 -> 20.93 (`3.09x`) | 21.39 | 22.48 |
| `Bulk Mem/Strlen` | 39.02 -> 16.60 (`2.35x`) | 43.89 -> 16.36 (`2.68x`) | 190.81 -> 17.92 (`10.65x`) | 208.03 -> 17.71 (`11.74x`) | 14.37 | 35.95 |
| `FNV-1a + CRC32` | 193.15 -> 197.28 (`0.98x`) | 192.94 -> 196.60 (`0.98x`) | 192.83 -> 196.84 (`0.98x`) | 193.14 -> 196.50 (`0.98x`) | 197.41 | 194.29 |
| `Mixed Alloc+Vec` | 15.92 -> 12.71 (`1.25x`) | 40.65 -> 24.77 (`1.64x`) | 1481.74 -> 47.80 (`31.00x`) | 191.51 -> 47.76 (`4.01x`) | 14.15 | 20.29 |
| `Indirect Calls` | 100.57 -> 98.19 (`1.02x`) | 101.91 -> 101.86 (`1.00x`) | 173.97 -> 127.10 (`1.37x`) | 247.86 -> 127.18 (`1.95x`) | 98.35 | 98.33 |
| `Arena AST Eval` *(new)* | 25.90 (`2.43x`) | 16.11 (`1.51x`) | 115.38 (`10.81x`) | 117.92 (`11.05x`) | 10.68 | 10.76 |
| `Realloc >4KB` *(new)* | 11.42 (`0.97x`) | 11.86 (`1.01x`) | 310.41 (`26.34x`) | 289.24 (`24.55x`) | 11.78 | 12.84 |
| `MT Parallel For` | 85.16 -> 87.26 (`0.98x`) | 90.15 -> 85.97 (`1.05x`) | 92.72 -> 91.42 (`1.01x`) | 95.17 -> 90.55 (`1.05x`) | 86.18 | 104.24 |
| `MT Channel 4P1C` | 305.54 -> 67.72 (`4.51x`) | 320.48 -> 66.71 (`4.80x`) | 534.23 -> 128.45 (`4.16x`) | 866.46 -> 250.27 (`3.46x`) | 66.25 | 42.30 |
| `MT RWLock+MPMC` *(new)* | 31.35 (`0.28x`) | 31.54 (`0.28x`) | 73.84 (`0.67x`) | 75.54 (`0.68x`) | 110.89 | 26.08 |
| `TCP Echo RTT` *(new)* | 130.40 (`1.01x`) | 133.82 (`1.03x`) | 135.52 (`1.05x`) | 137.25 (`1.06x`) | 129.59 | 133.76 |

Across the common 18 baseline workloads, direct Before -> After speedups (geomean / median / range):

- `FS -O2 off`: `1.53x` geomean, `1.32x` median (`0.98x`..`4.51x`)
- `FS -O2 fast`: `1.55x` geomean, `1.29x` median (`0.98x`..`4.80x`)
- `FS -O2 strict`: `2.99x` geomean, `2.49x` median (`0.94x`..`31.00x`)
- `FS -O2 provenance`: `2.71x` geomean, `2.43x` median (`0.95x`..`20.02x`)

Runtime verification overhead relative to `FS -O2 off` across all 24 workloads (geomean / median):

- `FS -O2 fast`: `1.040x` geomean, `1.00x` median (max `1.95x` on `15_alloc_mixed_churn`)
- `FS -O2 strict`: `1.705x` geomean, `1.29x` median (max `27.19x` on `22_realloc_large_churn`, where `strict` quarantines large frees with `PROT_NONE` and always moves on `realloc`)
- `FS -O2 provenance`: `1.775x` geomean, `1.27x` median (max `25.33x` on `22_realloc_large_churn`)

### Compile Time, Binary Size, and Peak RSS (Across All 24 Sources)

| Configuration | Mean Compile (ms) | Median Compile (ms) | Mean Binary (KB) | Median Peak RSS (MB) | Max Peak RSS (MB) |
|---|---:|---:|---:|---:|---:|
| `FS -O2 off` | 14.6 | 13.3 | 31.6 | 2.3 | 36.3 |
| `FS -O2 fast` (default) | 23.1 | 21.6 | 62.4 | 2.4 | 36.3 |
| `FS -O3 fast` | 23.0 | 21.6 | 62.6 | 2.3 | 36.3 |
| `FS -O2 strict` | 42.7 | 41.5 | 150.2 | 2.7 | 64.5 |
| `FS -O2 prov` | 43.6 | 42.5 | 150.7 | 2.7 | 64.5 |
| `GCC 16.2 -O2` / `-O3` | 75.8 / 81.6 | 57.5 / 56.8 | 17.9 / 18.2 | 4.4 / 4.4 | 37.9 / 38.0 |
| `Clang 23.1 -O2` / `-O3` | 60.2 / 61.1 | 54.7 / 54.8 | 16.4 / 16.7 | 4.4 / 4.4 | 37.9 / 38.0 |
| `Rust 1.100 -O3 (safe)` | 103.2 | 90.8 | 476.7 | 4.8 | 38.5 |
| `Go 1.27` | 23.6 | 22.8 | 2,425.1 | 7.5 | 58.1 |
| `GCC ASan+UBSan` | 123.5 | 107.4 | 52.4 | 19.9 | 506.2 |
| `Clang ASan+UBSan` | 143.9 | 135.9 | 3,283.2 | 18.8 | 507.3 |
| `V 0.5.2 -prod` | 2,767.7 | 2,763.0 | 247.6 | 5.8 | 86.8 |

### Extended Toolchain, Scaling, Data-Race (`--memory=tsan`), and Startup Highlights

Full tables are in [26.1.3.1_ryzen7700x_toolchain_report.md](../benchmarks/results/26.1.3.1_ryzen7700x_toolchain_report.md):

- **Self-hosting throughput (21 `compiler/*.fsc` files, 56,226 LOC)**: `--check` completes in `289.1 ms` (`194.5K LOC/s`), `-O2 --memory=off` in `616.6 ms` (`91.2K LOC/s`), `-O2 --memory=fast` in `750.3 ms` (`74.9K LOC/s`, `1.88 MB` binary), and `-Oz --memory=fast` in `552.2 ms` (`101.8K LOC/s`, `1.59 MB`).
- **Multi-module & generics scaling (2K -> 40K LOC)**: `40K LOC` (27 files) compiles in `166.2 ms` (`--check`), `294.5 ms` (`-O2 fast`, `130.9K LOC/s`), and `340.4 ms` (`-O2 strict`), with sub-linear empirical scaling exponents (`0.61`–`0.81`).
- **Data-race detection (`--memory=tsan` / `--memory=full`)**:
  - `18_mt_channel_pipeline`: `fs_tsan` `198.4 ms` (`2.2 MB` RSS) and `fs_full` `401.8 ms` (`2.2 MB`) vs `gcc -fsanitize=thread` `1,237.9 ms` (`34.9 MB`) and `clang -fsanitize=thread` `1,131.4 ms` (`32.8 MB`).
  - `23_mt_rwlock_atomic`: `fs_tsan` `472.2 ms` (`3.5 MB` RSS) and `fs_full` `524.5 ms` (`3.6 MB`) vs `gcc_tsan` `422.1 ms` (`38.3 MB`) and `clang_tsan` `429.3 ms` (`36.9 MB`).
  - `17_mt_parallel_compute`: `fs_tsan` `90.2 ms` (`1.06x fs_fast`, `22.1 MB`) vs `clang_tsan` `87.0 ms` (`46.8 MB`).
  - `24_tcp_echo_latency`: `fs_tsan` `146.6 ms` (`1.04x fs_fast`, `2.4 MB`) vs `clang_tsan` `138.6 ms` (`30.1 MB`).
- **Cold process startup latency (200 sequential spawns, pinned core 0)**: `115.0 µs` (`-O2 off`), `123.3 µs` (`-O2 fast`), `126.5 µs` (`-O2 strict`) vs `291.9 µs` (`gcc -O2`), `292.3 µs` (`clang -O2`), `394.5 µs` (`rust -O3`), `453.4 µs` (`v -prod`), and `504.0 µs` (`go`).

### Summary of Optimizations Included in `26.1.3.1`

1. **BiBOP-native & lock-free verifier runtime (`compiler/mem_rt.fsc`, `compiler/mem_audit.fsc`, `compiler/backend_x64.fsc`, `compiler/backend_arm64.fsc`)**: Small/medium heap classes store state, initialization bitmaps, 16-bit `init_pref` watermarks, and provenance tags directly in BiBOP slab headers. Large/hash-table lookups use immutable 2-level record chunks (`rec_chunks`), immutable release-published table descriptors, and cache-line-padded seqlocks for lock-free read-only fast paths. Stack checks use per-bucket seqlocks with `[bmin, bmax)` ranges, base-hinted `PRF_PB_HINT` / `pc_hint` fast entries, single-threaded stack MRU caching with exact page invalidation, and GPR-only slow trampoline entry for integer-only functions. Arena `region_reset` uses SIMD zeroing, inline `0xDD` scrubbing, O(1) hash-table invalidation, and MUST-region static SCC tracking. TSan uses cache-line-padded word/sync locks, sound read-first 4-cell seqlock checks, split table/sync locking, and unrolled branchless vector-clock merges.
2. **IR optimizer and static proof elision (`compiler/ir.fsc`, `compiler/ir_opt.fsc`, `compiler/mem_audit.fsc`, `compiler/frontend_expr.fsc`)**: Added native `Rol`/`Ror` and strict IEEE-754 `FMin`/`FMax` IR ops, guarded little-endian 4-byte load/store/XOR combining, speculative loop range-check versioning with dynamic non-negative starts and multi-BB masked checks, inter-procedural bounds/alias proof propagation, dense `match` jump tables, aggregate/local-slot inlining, struct-literal copy elision, bounded loop unrolling, `f64x2` SLP pairing, and incremental O(N) CFG/DCE updates to preserve sub-800 ms self-host compile time.
3. **Register allocation and codegen (`compiler/ra_core.fsc`, `compiler/enc_x64.fsc`, `compiler/backend_x64.fsc`, `compiler/enc_arm64.fsc`, `compiler/backend_arm64.fsc`, `compiler/emit_elf64.fsc`, `compiler/emit_macho64.fsc`)**: Added density-weighted GPR eviction, `ConstI`/`LeaLocal` rematerialization, single-use `Load`/`LoadIdx` memory-operand folding into scalar integer and SSE2 instructions, spilled ALU/shift memory-operand lowering, direct-register SysV `<= 16 B` struct-return calls, unrolled `Memcpy <= 128 B`, RIP-relative `FNeg`, `0xCC` inter-function padding with 32B/64B alignment, and direct Linux `syscall(...)` lowering.
4. **Standard library (`std/mem.fsc`, `std/math.fsc`, `std/collections.fsc`, `std/sync.fsc`)**: Added a 14-bin `(32 KB, 4 MB]` cross-platform large-extent cache and in-place shrink (`off`/`fast`), 64B SIMD `heap_realloc` copies, straight-line single-threaded allocator fast paths, 128B baseline-SSE2 `mem_copy`/`mem_set`/`mem_cmp` and page-safe SIMD `str_len`, bitwise `abs_f64`/`abs_f32` and 3-part Cody-Waite + Estrin minimax `sin_f64`/`cos_f64` (`<= 2 ULP` for `|x| < 2^19`), SoA `MapI64`, and cache-line-padded `Channel` state.

## 5. Limitations, Threat-Model Differences, and Known Weaknesses

To keep the numbers grounded, note the following places where FicshScript still trails or where comparisons are not strictly identical:

1. **Remaining performance gaps**:
   - `22_realloc_large_churn` (`strict`/`provenance`): `FS off` (`0.97x`) and `FS fast` (`1.01x`) match Clang `-O3` (`11.78 ms`) via the 14-bin large-extent cache, but `FS strict` (`26.34x`) and `FS prov` (`24.55x`) intentionally bypass extent reuse, always move on `realloc`, and `PROT_NONE`-quarantine large frees so stale pointers fault deterministically.
   - `21_arena_ast_eval`: `FS off` (`2.43x`), `FS fast` (`1.51x`), and `FS strict`/`prov` (`10.81x`/`11.05x`) still trail Clang `-O3` (`10.68 ms`) on recursive-descent AST evaluation because `strict`/`prov` still validate arena dereferences across recursive calls and `Arena` pointer-chasing benefits from LLVM tail/inlining heuristics.
   - `20_bvh_raytracer`: `FS fast` (`1.82x`, `-O3`: `1.56x`) and `FS strict`/`prov` (`2.52x`/`2.81x`) trail Clang (`24.70 ms`) and Rust (`24.00 ms`) because `Vec3`/`Ray` stack structs are not yet decomposed by full SROA.
   - `19_chacha20_stream`: `FS fast` (`1.75x`, `134.55 ms`) trails Clang (`77.06 ms`, GCC `-O3` `48.2 ms`) because GCC/Clang auto-vectorize 4 independent 64-byte ChaCha20 blocks across SSE2/AVX2 lanes, whereas FicshScript executes the scalar 16-word quarter-round schedule.
   - `15_alloc_mixed_churn`: `FS off` (`0.90x`) beats Clang `-O3` (`14.15 ms`), while `FS fast` (`1.75x`) pays deterministic zeroing on unproven `heap_alloc` calls and `FS strict`/`prov` (`3.38x`/`3.37x`) pay per-block uninit/metadata updates on random-order frees.
   - `18_mt_channel_pipeline`: `FS fast` (`1.01x`, `66.71 ms`) matches C pthreads (`66.25 ms`), while `FS prov` (`3.78x`) pays contended provenance checks; Go's userspace-scheduled `chan` (`0.40x`) and Rust `mpsc::sync_channel` (`0.64x`) avoid full OS futex/condvar wakeups on every batch.
2. **Safety modes are not equivalent threat models**:
   - `--memory=fast` (default) enforces static allocation-flow/escape auditing plus runtime slice/array bounds, null dereferences, double/invalid/interior frees, deterministic zeroing of unproven heap allocations, and leak detection, but does **not** catch heap UAF or raw-pointer heap overflows.
   - `--memory=strict` adds spatial/temporal heap checking, stack-array overflow checking, uninitialized heap read detection, and indirect-call CFI validation; `--memory=provenance` adds pointer-arithmetic provenance checks; `--memory=tsan` / `full` add data-race detection.
   - Safe Rust prevents spatial/temporal errors and data races statically at compile time via ownership/borrowing (with runtime slice bounds checks), at the cost of disallowing unrestricted raw-pointer aliasing outside `unsafe`.
   - Go and V rely on garbage collection (Boehm GC in V `-prod`) plus bounds checks. In `08_binary_trees`, Boehm GC skips per-node recursive `free()` calls, which is why `V -prod` finishes in `0.45x` Clang `-O3` while manual-free C/Rust/FicshScript walk and free every node.
   - GCC/Clang `-fsanitize=address,undefined` catches heap/stack/global spatial/temporal errors and C UB via 1/8th shadow memory and quarantine (causing `506–507 MB` peak RSS here), but does not detect uninitialized reads (that requires MSan) or provenance escapes.
3. **Go and V SIMD parity in `01_simd_f32x4` and `02_simd_f32x8`**: Go and V do not expose portable 128/256-bit x86 SIMD intrinsics, so both run unrolled scalar loops on `01` and `02`. That lifts their Numeric category geomeans to `3.55x` (Go) and `5.16x` (V) and inflates their grand geomeans relative to their non-SIMD performance.
4. **Compile-time `<immintrin.h>` asymmetry**: In `02_simd_f32x8`, GCC (`220.0 ms` at `-O3`) and Clang (`134.4 ms` at `-O3`) parse tens of thousands of lines of `<immintrin.h>` headers, while `f32x8` is a built-in type in FicshScript (`11.3 ms` `off`, `19.3 ms` `fast`, `40.9 ms` `strict`). Excluding both explicit SIMD workloads (`01` and `02`), mean compile times across the remaining 22 sources are `70.8 ms` (`gcc -O2`), `77.0 ms` (`gcc -O3`), `57.4 ms` (`clang -O2`), `58.2 ms` (`clang -O3`), `105.9 ms` (`rust -O3`), `23.7 ms` (`go`), vs `14.8 ms` (`fs off`), `23.4 ms` (`fs fast`), and `42.9 ms` (`fs strict`).
5. **Binary size and Linux RSS batching**: `ficshc` embeds its verifier statically (`~150 KB` mean in `strict`). On Linux, `gcc -fsanitize=address` dynamically links `libasan.so` (`52 KB` mean binary) whereas `clang -fsanitize=address` links `libclang_rt.asan` statically (`3.28 MB` mean binary). Under Linux `SPLIT_RSS_COUNTING`, static zero-libc binaries that fault fewer than 64 pages (`256 KB`) report `ru_maxrss = 0` (`8/24` workloads for `fs_off`/`fs_fast`, `2/24` for `fs_strict`/`fs_prov`).
6. **`gcc -O2` vs `gcc -O3` on `03_matmul_f32`**: GCC keeps the `ikj` loop scalar at `-O2` and auto-vectorizes it at `-O3`, so tables and charts normalize against `clang -O3` and compare against `gcc -O3`.

## 6. Multithreading Scaling (`benchmarks/run_mt_benchmarks.sh`)

Dedicated thread-scaling measurements from the same Ryzen 7 7700X (`-O2 --cpu=baseline`, `performance` governor, median of 5 trials after warmup; single-threaded pinned to core `0`, 1–8 threads pinned 1:1 to physical cores `0..7`, 16 threads unpinned SMT; workers synchronize on a `Barrier` around `2,000,000` alloc+free ops/thread):

| Threads | `parallel_for` Compute (`--memory=fast`) | Concurrent Allocator (`--memory=off`, 2M ops/T) | Concurrent Allocator + Verifier (`--memory=fast`, 2M ops/T) |
|---:|---:|---:|---:|
| 1 | 128.72 ms (1.00x) | 12.44 ms (160.7 Mops/s, 1.00x) | 34.51 ms (57.9 Mops/s, 1.00x) |
| 2 | 62.73 ms (2.05x) | 12.68 ms (315.3 Mops/s, 1.96x) | 34.86 ms (114.7 Mops/s, 1.98x) |
| 4 | 29.57 ms (4.35x) | 14.24 ms (561.9 Mops/s, 3.49x) | 35.60 ms (224.6 Mops/s, 3.87x) |
| 8 | 14.15 ms (9.09x) | 17.94 ms (891.9 Mops/s, 5.55x) | 52.16 ms (306.7 Mops/s, 5.29x) |
| 16 (SMT, unpinned) | 8.61 ms (15.14x) | - | - |

Cross-thread producer-alloc -> `Channel[*u8]` -> consumer-free (`100K` transfers/pair): `5.0 / 6.1 Mops/s` at 1 pair (2T), `4.2 / 4.2 Mops/s` at 2 pairs (4T), and `4.2 / 3.8 Mops/s` at 4 pairs (8T) (`off` / `fast`).

## 7. Cross-Platform Verification Matrix

Automated CI (`.github/workflows/ci.yml` and `.github/workflows/release.yml`) runs native verification on `ubuntu-latest` (Linux x86-64), `windows-latest` (Windows Server x86-64), and `macos-latest` (Apple Silicon AArch64):

| Verification Area | Suite / Tool | Linux x86-64 | Windows x86-64 (`windows-latest`) | macOS ARM64 (`macos-latest`) |
|---|---|---:|---:|---:|
| Self-hosting fixpoint (`stage2 == stage3` SHA-256) | `./build.sh` / CI | Verified (`fast` & `off`) | Verified (3-way identical) | Verified (3-way identical) |
| Baseline ISA audit (no post-SSE3; no ARM64 LSE/`x18`/A53 errata) | `run_all.sh`, `test_cross_targets.sh` | Verified | Verified (`ficshc.exe`) | Verified (`llvm-objdump`) |
| Core, ABI, generics, optimizer, auto-vec, diagnostics, stdlib | `test_core`, `test_abi_*`, `test_ir_opts`, `test_autovec`, `test_diagnostics.sh`, `test_std_*` | Verified (all 4 mem modes) | Verified (CI `.exe` bundle) | Verified (`test_autovec`, `test_std`) |
| Static auditor & runtime memory traps | `test_mem_audit.sh`, `test_mem_rt.sh`, `test_strict_check_cost.sh`, `trap_*.exe` | Verified | Verified (`trap_*.exe`) | Shared compiler/IR |
| 14-blindspot adversarial memory suite (4 oracles) | `tests/mem_adversary/run_adversary.sh` | Verified (235/235) | Shared compiler/IR | Shared compiler/IR |
| S1-S6 torture, 16T fault injection, differential fuzzer, opt adversary, strict dogfood, overhead gates | `tests/mem_stress/run_stress.sh` | Verified (S1-S6) | Shared compiler/IR | Shared compiler/IR |
| Atomic widths, MP and `seq_cst` Store-Buffering litmus | `test_mt_litmus.fsc` | Verified (32/32) | Verified (`fast` & `off`) | Verified |
| 8-thread sync and allocator stress | `test_mt_stress.fsc` | Verified (all 6 modes) | Verified (all 4 modes) | Verified |
| Randomized allocator, 3-stage cross-thread frees, 1.5s soak | `test_mt_hardening.fsc` | Verified (all 4 modes) | Verified (all 4 modes) | Verified |
| Shared libraries (`--shared`) and `dlopen`/`dlsym` | `test_cross_targets.sh`, CI | Verified (`.so`, MT pthread) | N/A (PE `.exe` only) | Verified (`.dylib` + `codesign`) |
| Mach-O ad-hoc SHA-256 code signatures | `codesign --verify --strict` | Verified (Python checker) | N/A | Verified (ARM64 & x86-64) |
| `aarch64-linux` (64 KB) & `aarch64-android` (16 KB Bionic JNI `.so`) | `test_cross_targets.sh` | Verified (`readelf` + `llvm-objdump`) | N/A | N/A |
| `--single-threaded` lock omission | `run_all.sh` (`objdump -d`) | Verified (0 lock/xchg/pause) | Shared x64 backend | Shared IR/mem layer |
