# Benchmark Methodology, Results, and Verification Matrix

This document covers how the FicshScript benchmark suite is structured and run, the recorded before- and after-optimization measurements on the x86-64 reference machine, trial dispersion statistics, measurement caveats, and the cross-platform CI verification matrix.

Raw measurements (all 252 workload/configuration cells, per-trial timings, interquartile ranges, standard deviations, compile times, binary sizes, peak RSS, and verified output checksums) are checked into the repository:

- Before optimizations (baseline `v26.1.3.1`, commit `314f9cc`): [26.1.3.1_ryzen7700x_before.json](../benchmarks/results/26.1.3.1_ryzen7700x_before.json) | [26.1.3.1_ryzen7700x_before.csv](../benchmarks/results/26.1.3.1_ryzen7700x_before.csv)
- After optimizations (`26.1.3.1` current tree): [26.1.3.1_ryzen7700x_full.json](../benchmarks/results/26.1.3.1_ryzen7700x_full.json) | [26.1.3.1_ryzen7700x_full.csv](../benchmarks/results/26.1.3.1_ryzen7700x_full.csv) | [26.1.3.1_ryzen7700x_report.md](../benchmarks/results/26.1.3.1_ryzen7700x_report.md)
- Historical `26.1.0.1` / `26.1.1.0` / `26.1.2.0` 7-workload archive: [26.1.2.0_ryzen7700x.json](../benchmarks/results/26.1.2.0_ryzen7700x.json) | [26.1.2.0_ryzen7700x.csv](../benchmarks/results/26.1.2.0_ryzen7700x.csv) | [benchmark_26_1_2_0.png](../assets/benchmark_26_1_2_0.png)

## Before and After Optimization Charts (`26.1.3.1`)

Both runs executed the exact same 18 benchmark sources across all 6 languages (`git diff 314f9cc -- benchmarks/suite/` is empty) on the same host, kernel, and reference toolchains.

### Before Optimizations

![FicshScript 26.1.3.1 Benchmarks — Before Optimizations](../assets/benchmark_26_1_3_1_before.png)

### After Optimizations

![FicshScript 26.1.3.1 Benchmarks — After Optimizations](../assets/benchmark_26_1_3_1_comprehensive.png)

## 1. Environment and Reproducibility

Reference machine used for both `26.1.3.1` runs:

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

To rebuild `ficshc` and reproduce the full 18-workload suite, Markdown report, and chart:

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
```

Smaller standalone scripts are also kept in `benchmarks/`:

```bash
./benchmarks/run_benchmarks.sh       # Quick single-threaded C vs FicshScript check
./benchmarks/run_mt_benchmarks.sh    # 1..16 thread scaling and cross-thread channel throughput
```

## 2. Suite Design and Measurement Protocol

### Workloads (`benchmarks/suite/manifest.json`)

The suite spans 18 workloads grouped into 6 categories (3 workloads in most domains, 4 in Numeric and Data Structures, 2 in Allocator/Indirect and Multithreading):

| Category | ID | Workload | ISA Profile | Threads |
|---|---|---|---|---|
| Numeric, FP & SIMD | `01_simd_f32x4` | SIMD `f32x4` vector transform (SSE2, 409.6M ops) | `baseline` | 1 |
| Numeric, FP & SIMD | `02_simd_f32x8` | SIMD `f32x8` vector transform (AVX2+FMA, 819.2M ops) | `x86-64-v3` | 1 |
| Numeric, FP & SIMD | `03_matmul_f32` | `512x512` `f32` matrix multiply x4 (`ikj`, auto-vectorized) | `baseline` | 1 |
| Numeric, FP & SIMD | `04_nbody_f64` | 5-body orbital integrator (2M steps, scalar `f64` + `sqrt`) | `baseline` | 1 |
| Integer, Branching & Control | `05_sieve_qsort` | Sieve of Eratosthenes (4M) + Quicksort (500K `i64`) | `baseline` | 1 |
| Integer, Branching & Control | `06_bytecode_vm` | 19-opcode stack bytecode VM (3M loop iterations) | `baseline` | 1 |
| Integer, Branching & Control | `07_lz77_codec` | LZ77 compress + decompress (4 MB x2 structured text) | `baseline` | 1 |
| Data Structures & Graphs | `08_binary_trees` | Binary trees heap alloc + traversal (depths 4..16) | `baseline` | 1 |
| Data Structures & Graphs | `09_graph_dijkstra` | Dijkstra shortest paths (65K vertices, 393K edges, x4) | `baseline` | 1 |
| Data Structures & Graphs | `10_hashmap_i64` | HashMap `i64` (500K inserts + 2M lookups x3) | `baseline` | 1 |
| Data Structures & Graphs | `11_ecs_pool` | Generational handle pool ECS simulation (40K entities, 80 ticks) | `baseline` | 1 |
| Strings, Parsing & Bulk Mem | `12_json_lex_parse` | JSON lex/parse + string-builder summary (120K records x3) | `baseline` | 1 |
| Strings, Parsing & Bulk Mem | `13_mem_bulk_ops` | Bulk `memcpy`/`memset`/`memcmp`/`strlen` (64 B..1 MB) | `baseline` | 1 |
| Strings, Parsing & Bulk Mem | `14_hash_crc32` | FNV-1a + table-driven IEEE CRC32 (128 MB) | `baseline` | 1 |
| Allocator & Indirect Dispatch | `15_alloc_mixed_churn` | Mixed-size alloc churn (500K, 24 B..4 KB) + `Vec[Rec]` scan (16.4M) | `baseline` | 1 |
| Allocator & Indirect Dispatch | `16_indirect_dispatch` | Indirect function-pointer dispatch (19.66M calls) | `baseline` | 1 |
| Multithreading & Concurrency | `17_mt_parallel_compute` | 8-thread parallel SplitMix64 compute (512K x 200 x3) | `baseline` | 8 |
| Multithreading & Concurrency | `18_mt_channel_pipeline` | 4P1C bounded channel pipeline (1M `u64` messages, cap=256) | `baseline` | 5 |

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
5. **Deterministic checksum verification**: Every binary prints a workload checksum checked against the reference output across all 14 configurations (exact integer equality on all 14 integer/memory/MT workloads; bounded floating-point tolerance on `01`..`04`).

## 3. Statistical Methodology and Dispersion

Point estimates in tables and charts use the **median** of the 5 timed trials rather than the arithmetic mean, because single-trial OS scheduling interrupts skew small-sample means. Multi-workload aggregates use the **geometric mean** of ratios normalized to `clang -O3 = 1.00x`, so a 400 ms workload and a 15 ms workload contribute equally on a multiplicative scale.

Because the 6 categories do not all have the same number of workloads (4, 3, 4, 3, 2, 2), the headline grand geometric mean weights each **category geometric mean equally** (`1/6` per domain). Unweighted 18-workload geometric means are reported alongside it below so the weighting effect is visible:

| Configuration | Before (Cat-Weighted) | Before (Unweighted 18) | After (Cat-Weighted) | After (Unweighted 18) |
|---|---:|---:|---:|---:|
| `FS -O2 off` | 1.582x | 1.564x | **1.047x** | **1.056x** |
| `FS -O2 fast` (default) | 1.767x | 1.707x | **1.137x** | **1.127x** |
| `FS -O3 fast` | 1.745x | 1.687x | **1.131x** | **1.119x** |
| `FS -O2 strict` | 4.774x | 4.454x | **1.561x** | **1.535x** |
| `FS -O2 provenance` | 4.382x | 4.234x | **1.707x** | **1.638x** |
| `GCC -O2` | 1.080x | 1.109x | 1.100x | 1.137x |
| `GCC -O3` | 1.001x | 1.015x | 1.021x | 1.040x |
| `Clang -O2` | 1.015x | 1.020x | 1.021x | 1.030x |
| `Clang -O3` | 1.000x | 1.000x | 1.000x | 1.000x |
| `Rust -O3 (safe)` | 1.150x | 1.172x | 1.159x | 1.185x |
| `Go 1.27` | 1.512x | 1.661x | 1.516x | 1.669x |
| `GCC ASan+UBSan` | 2.608x | 2.836x | 2.607x | 2.845x |
| `V -prod` | 2.773x | 2.925x | 2.789x | 2.951x |
| `Clang ASan+UBSan` | 2.996x | 3.335x | 2.975x | 3.333x |

Notice that the reference toolchains stayed within ~1–2% between the two runs (`clang -O3` is the denominator, `gcc -O3` moved `1.001x -> 1.021x`, `rust -O3` `1.150x -> 1.159x`, `go` `1.512x -> 1.516x`, `gcc_asan` `2.608x -> 2.607x`), which bounds session-to-session measurement drift on the testbed.

### Trial-to-Trial Dispersion (`n = 5`, All 252 Cells)

Across the 252 workload/configuration cells in the post-optimization run:

- Relative interquartile range (`IQR / median`): median `0.98%`, 90th percentile `5.97%`; `183/252` cells (`72.6%`) are below `2%` and `218/252` (`86.5%`) are below `5%`.
- Coefficient of variation (`stddev / median`): median `1.32%`, 90th percentile `6.45%`.
- FicshScript cells only (`90` cells): median `IQR / median = 1.22%`, 90th percentile `6.31%`, median `CV = 1.55%`.
- Pre-optimization baseline (`252` cells): median `IQR / median = 2.74%`, 90th percentile `16.25%`, median `CV = 3.83%`.

The highest-variance cells in the post-optimization dataset are concentrated in two large random-access workloads across multiple languages:

| Workload | Config | Median (ms) | `IQR / median` | `stddev / median` |
|---|---|---:|---:|---:|
| `10_hashmap_i64` | `go` | 139.50 | 37.15% | 21.12% |
| `10_hashmap_i64` | `fs_strict` | 107.41 | 23.42% | 20.64% |
| `10_hashmap_i64` | `rust_o3` | 127.06 | 21.84% | 13.18% |
| `10_hashmap_i64` | `fs_prov` | 105.14 | 16.19% | 16.82% |
| `09_graph_dijkstra` | `fs_off` | 40.12 | 14.34% | 14.24% |
| `02_simd_f32x8` | `clang_o2` | 21.46 | 13.89% | 9.91% |
| `10_hashmap_i64` | `gcc_asan` | 107.72 | 13.88% | 12.05% |
| `09_graph_dijkstra` | `gcc_o3` | 35.12 | 13.47% | 15.74% |

Both `10_hashmap_i64` and `09_graph_dijkstra` thrash L2/L3 cache and TLB entries across fresh process invocations, making individual runs sensitive to ASLR and physical page placement (transparent huge-page promotion / cache-set conflicts). Small differences (`<10%`) on those two workloads should be treated as within run-to-run noise.

## 4. Before vs After Results (`26.1.3.1`)

### Category Geometric Means (Relative to `Clang -O3 = 1.00x`, Lower Is Faster)

| Category | `FS off` (B -> A) | `FS fast` (B -> A) | `FS strict` (B -> A) | `FS prov` (B -> A) | `Rust -O3` | `Go 1.27` | `GCC ASan` |
|---|---:|---:|---:|---:|---:|---:|---:|
| Numeric, FP & SIMD | 1.38x -> **1.06x** | 1.29x -> **1.07x** | 1.21x -> **1.06x** | 1.39x -> **1.08x** | 1.14x | 4.37x | 7.18x |
| Integer, Branching & Control | 1.57x -> **0.99x** | 1.57x -> **1.05x** | 5.98x -> **1.87x** | 5.99x -> **1.88x** | 1.16x | 1.24x | 2.03x |
| Data Structures & Graphs | 1.42x -> **1.06x** | 1.68x -> **1.15x** | 9.91x -> **2.02x** | 8.98x -> **2.03x** | 1.28x | 1.51x | 3.14x |
| Strings, Parsing & Bulk Mem | 2.13x -> **1.22x** | 2.21x -> **1.17x** | 3.96x -> **1.26x** | 4.10x -> **1.31x** | 1.45x | 1.27x | 1.47x |
| Allocator & Indirect Dispatch | 1.09x -> **0.97x** | 1.76x -> **1.41x** | 13.86x -> **2.11x** | 5.95x -> **2.12x** | 1.19x | 1.82x | 4.30x |
| Multithreading & Concurrency | 2.18x -> **1.00x** | 2.30x -> **1.01x** | 3.01x -> **1.36x** | 3.89x -> **2.17x** | 0.83x | 0.64x | 1.09x |
| **Grand Geomean** | 1.58x -> **1.05x** | 1.77x -> **1.14x** | 4.77x -> **1.56x** | 4.38x -> **1.71x** | **1.16x** | **1.52x** | **2.61x** |

### Per-Workload Before vs After Runtimes (Median ms, Speedup = Before / After)

| Workload | `FS off` (B -> A, speedup) | `FS fast` (B -> A, speedup) | `FS strict` (B -> A, speedup) | `FS prov` (B -> A, speedup) | `Clang -O3` | `Rust -O3` |
|---|---:|---:|---:|---:|---:|---:|
| `SIMD f32x4` | 21.84 -> 20.32 (`1.07x`) | 22.24 -> 20.29 (`1.10x`) | 22.50 -> 20.48 (`1.10x`) | 21.58 -> 20.47 (`1.05x`) | 20.04 | 20.69 |
| `SIMD f32x8 (AVX2)` | 32.85 -> 20.60 (`1.59x`) | 33.77 -> 20.80 (`1.62x`) | 21.83 -> 20.65 (`1.06x`) | 22.54 -> 20.67 (`1.09x`) | 20.77 | 29.65 |
| `MatMul 512 f32` | 44.65 -> 30.20 (`1.48x`) | 34.38 -> 30.57 (`1.12x`) | 33.53 -> 30.01 (`1.12x`) | 69.85 -> 32.26 (`2.17x`) | 30.25 | 29.70 |
| `N-Body f64` | 100.2 -> 61.67 (`1.62x`) | 94.42 -> 62.48 (`1.51x`) | 113.2 -> 61.83 (`1.83x`) | 96.84 -> 61.48 (`1.58x`) | 49.41 | 58.26 |
| `Sieve + Quicksort` | 32.41 -> 26.97 (`1.20x`) | 33.21 -> 27.16 (`1.22x`) | 58.70 -> 40.65 (`1.44x`) | 64.06 -> 40.52 (`1.58x`) | 26.04 | 26.16 |
| `Bytecode VM` | 287.9 -> 78.98 (`3.64x`) | 282.2 -> 94.65 (`2.98x`) | 2979 -> 177.8 (`16.75x`) | 3677 -> 177.5 (`20.72x`) | 100.4 | 129.5 |
| `LZ77 Codec` | 23.37 -> 19.91 (`1.17x`) | 23.16 -> 19.96 (`1.16x`) | 68.90 -> 39.67 (`1.74x`) | 51.23 -> 41.00 (`1.25x`) | 16.87 | 20.38 |
| `Binary Trees` | 137.4 -> 117.2 (`1.17x`) | 246.8 -> 172.0 (`1.43x`) | 1541 -> 417.1 (`3.69x`) | 1634 -> 416.8 (`3.92x`) | 219.1 | 253.4 |
| `Graph Dijkstra` | 57.39 -> 40.12 (`1.43x`) | 65.14 -> 37.62 (`1.73x`) | 333.8 -> 66.60 (`5.01x`) | 260.1 -> 71.61 (`3.63x`) | 25.86 | 28.70 |
| `HashMap i64` | 118.0 -> 63.96 (`1.84x`) | 112.1 -> 65.84 (`1.70x`) | 731.3 -> 107.4 (`6.81x`) | 299.7 -> 105.1 (`2.85x`) | 62.15 | 127.1 |
| `ECS Pool[T]` | 72.01 -> 37.45 (`1.92x`) | 72.93 -> 36.96 (`1.97x`) | 421.7 -> 49.28 (`8.56x`) | 837.0 -> 47.88 (`17.48x`) | 25.26 | 25.70 |
| `JSON Parse+Fmt` | 48.12 -> 17.77 (`2.71x`) | 48.11 -> 15.95 (`3.02x`) | 63.80 -> 17.08 (`3.74x`) | 64.59 -> 18.85 (`3.43x`) | 14.73 | 17.76 |
| `Bulk Mem/Strlen` | 39.02 -> 20.11 (`1.94x`) | 43.89 -> 19.59 (`2.24x`) | 190.8 -> 22.69 (`8.41x`) | 208.0 -> 23.22 (`8.96x`) | 13.11 | 33.91 |
| `FNV-1a + CRC32` | 193.2 -> 192.8 (`1.00x`) | 192.9 -> 193.2 (`1.00x`) | 192.8 -> 193.5 (`1.00x`) | 193.1 -> 192.7 (`1.00x`) | 195.1 | 192.3 |
| `Mixed Alloc+Vec` | 15.92 -> 12.93 (`1.23x`) | 40.65 -> 26.07 (`1.56x`) | 1482 -> 47.75 (`31.03x`) | 191.5 -> 47.84 (`4.00x`) | 13.86 | 19.44 |
| `Indirect Calls` | 100.6 -> 97.24 (`1.03x`) | 101.9 -> 102.3 (`1.00x`) | 174.0 -> 125.1 (`1.39x`) | 247.9 -> 125.5 (`1.98x`) | 96.49 | 96.92 |
| `MT Parallel For` | 85.16 -> 84.23 (`1.01x`) | 90.15 -> 83.95 (`1.07x`) | 92.72 -> 90.59 (`1.02x`) | 95.17 -> 89.69 (`1.06x`) | 84.03 | 85.52 |
| `MT Channel 4P1C` | 305.5 -> 64.62 (`4.73x`) | 320.5 -> 65.32 (`4.91x`) | 534.2 -> 110.6 (`4.83x`) | 866.5 -> 284.0 (`3.05x`) | 64.25 | 43.35 |

Across the 18 workloads, direct Before -> After speedups (geomean / median / range):

- `FS -O2 off`: `1.59x` geomean, `1.45x` median (`1.00x`..`4.73x`)
- `FS -O2 fast`: `1.62x` geomean, `1.54x` median (`1.00x`..`4.91x`)
- `FS -O2 strict`: `3.10x` geomean, `2.76x` median (`1.00x`..`31.03x`)
- `FS -O2 provenance`: `2.77x` geomean, `2.51x` median (`1.00x`..`20.72x`)

Runtime verification overhead relative to `FS -O2 off` (18-workload geomean / median):

- `FS -O2 fast`: `1.068x` geomean, `1.01x` median (before: `1.091x` / `1.02x`; max `2.02x` on `15_alloc_mixed_churn`)
- `FS -O2 strict`: `1.454x` geomean, `1.30x` median (before: `2.847x` / `1.78x`; max `3.69x` on `15_alloc_mixed_churn`)
- `FS -O2 provenance`: `1.552x` geomean, `1.28x` median (before: `2.706x` / `2.33x`; max `4.39x` on `18_mt_channel_pipeline`)

### Compile Time, Binary Size, and Peak RSS (Across All 18 Sources)

| Configuration | Mean Compile (ms) | Median Compile (ms) | Mean Binary (KB) | Median Peak RSS (MB) | Max Peak RSS (MB) |
|---|---:|---:|---:|---:|---:|
| `FS -O2 off` (B -> A) | 10.4 -> 10.5 | 9.7 -> 9.4 | 21.3 -> 22.3 | 3.0 -> 3.0 | 36.0 -> 36.1 |
| `FS -O2 fast` (B -> A) | 15.5 -> 18.1 | 14.3 -> 17.1 | 37.4 -> 53.0 | 3.0 -> 3.0 | 36.0 -> 36.1 |
| `FS -O2 strict` (B -> A) | 29.9 -> 34.8 | 28.7 -> 33.7 | 80.9 -> 125.7 | 3.0 -> 3.0 | 58.5 -> **38.2** |
| `FS -O2 prov` (B -> A) | 30.3 -> 35.1 | 29.6 -> 34.3 | 82.5 -> 126.1 | 3.0 -> 3.2 | 58.5 -> **38.2** |
| `GCC 16.2 -O2` / `-O3` | 58.0 / 61.0 | 42.8 / 45.5 | 16.2 / 16.5 | 5.2 / 5.2 | 38.0 / 38.0 |
| `Clang 23.1 -O2` / `-O3` | 53.4 / 55.0 | 50.9 / 50.3 | 16.0 / 16.5 | 5.3 / 5.1 | 37.9 / 38.0 |
| `Rust 1.100 -O3 (safe)` | 89.2 | 79.7 | 473.7 | 5.5 | 38.6 |
| `Go 1.27` | 21.5 | 21.2 | 2,378.0 | 7.6 | 60.1 |
| `GCC ASan+UBSan` | 100.3 | 92.1 | 42.4 | 20.3 | 506.2 |
| `Clang ASan+UBSan` | 127.5 | 119.1 | 3,281.0 | 18.6 | 507.3 |
| `V 0.5.2 -prod` | 2,561.3 | 2,537.5 | 244.5 | 6.4 | 86.8 |

Moving small/medium `strict` and `provenance` allocation metadata inline into BiBOP slabs cut peak verifier RSS from `58.5 MB` down to `38.2 MB` (matching `gcc`/`clang` at `38.0 MB`, vs `506–507 MB` for ASan+UBSan). The trade-off is larger embedded runtime code (`+44.8 KB` mean binary size and `+4.9 ms` mean compile time in `strict`). Self-hosting compile time on the full 21-file `ficshc` compiler (`-O2 --memory=fast`) is `~690 ms`.

### Summary of Optimizations Included in the After Run

1. **BiBOP-native verifier metadata and trampolines (`compiler/mem_rt.fsc`, `std/mem.fsc`)**: Small and medium heap classes store allocation state, initialization bitmaps, and provenance tags directly in BiBOP slab headers with a static BSS bitmask lookup instead of routing every check through the global hash table. Cold check calls use a custom-ABI trampoline that keeps caller registers live across the fast path. Added a 64-entry MRU with `init_pref` tracking, per-thread sharding of the strict stack-object registry, and redzone elision when no pointer crosses an opaque FFI call.
2. **IR optimizer and static proof elision (`compiler/ir_opt.fsc`, `compiler/mem_audit.fsc`, `compiler/frontend_expr.fsc`)**: Added speculative loop range-check versioning, inter-procedural bounds/alias proof propagation (`has_cal_proof`), dense `match` jump tables, aggregate/local-slot inlining, struct-literal copy elision, bounded full unrolling for small call-free loops (used in `04_nbody_f64`), `f64x2` SLP pairing, and cross-BB field-offset folding.
3. **Register allocation and codegen (`compiler/ra_core.fsc`, `compiler/backend_x64.fsc`, `compiler/backend_arm64.fsc`, `compiler/enc_x64.fsc`)**: Fixed two-pass RA eviction heuristics, enabled `ConstI`/`LeaLocal` rematerialization, widened scratch register usage (`r11`), improved copy coalescing, and lowered Linux `syscall(...)` directly.
4. **Standard library (`std/mem.fsc`, `std/collections.fsc`, `std/sync.fsc`)**: Aligned allocations to 32 bytes, vectorized `mem_copy`/`mem_set`/`mem_cmp` and page-safe `str_len` within baseline SSE2, switched `MapI64` to a compact SoA layout, and cache-line-padded `Channel` producer/consumer state to eliminate false sharing (which accounted for the `4.7x` speedup on `18_mt_channel_pipeline`).

## 5. Limitations, Threat-Model Differences, and Known Weaknesses

To keep the numbers grounded, note the following places where FicshScript still trails or where comparisons are not strictly identical:

1. **Remaining performance gaps**:
   - `15_alloc_mixed_churn`: `FS strict` and `FS prov` are `3.45x` Clang `-O3` (`47.8 ms` vs `13.86 ms`), and `FS fast` is `1.88x` (`26.07 ms`) even though `FS off` (`12.93 ms`, `0.93x`) is slightly ahead. Random-order frees across 24 B..4 KB classes still spend substantial time updating per-block metadata and uninit state.
   - `09_graph_dijkstra`: `FS off` is `1.55x` (`40.12 ms`) and `FS strict` is `2.58x` (`66.60 ms`) vs Clang `-O3` (`25.86 ms`). Indirect CSR indexing and binary-heap sift operations defeat static check hoisting and benefit heavily from LLVM's instruction scheduling and `cmov` lowering.
   - `18_mt_channel_pipeline`: `FS fast` (`65.32 ms`, `1.02x`) matches C pthreads (`64.25 ms`), and `FS strict` is `1.72x` (`110.6 ms`), but `FS prov` is `4.42x` (`284.0 ms`) due to stack-object/provenance checks on contended transfers. Meanwhile Go's userspace-scheduled `chan` completes in `26.49 ms` (`0.41x`) and Rust `mpsc::sync_channel` in `43.35 ms` (`0.67x`) because neither pays full OS futex/condvar wakeup overhead on every batch.
   - `11_ecs_pool`: `FS off` (`37.45 ms`, `1.48x`) and `FS strict` (`49.28 ms`, `1.95x`) trail Clang (`25.26 ms`) and Rust (`25.70 ms`) because generational handle lookups on AoS structs still generate redundant reload/addressing work.
   - `13_mem_bulk_ops`: `FS off` (`20.11 ms`, `1.53x`) and `FS fast` (`19.59 ms`, `1.49x`) trail C (`12.39–13.11 ms`) because `std.mem` stays strictly within `--cpu=baseline` SSE2, while glibc uses runtime IFUNC dispatch to AVX2/AVX-512/ERMS routines on Ryzen 7000.
   - `04_nbody_f64`: `FS off`/`strict` (`61.7 ms`, `1.25x`) beat GCC `-O3` (`78.97 ms`) after full loop unrolling and `f64x2` pairing, but still trail Clang `-O3` (`49.41 ms`) on `sqrtsd` pipeline scheduling.
2. **Safety modes are not equivalent threat models**:
   - `--memory=fast` (default) enforces static allocation-flow/escape auditing plus runtime slice/array bounds, null dereferences, double/invalid/interior frees, and leak detection, but does **not** catch heap UAF or raw-pointer heap overflows.
   - `--memory=strict` adds spatial/temporal heap checking, stack-array overflow checking, uninitialized heap read detection, and indirect-call CFI validation; `--memory=provenance` adds pointer-arithmetic provenance checks; `--memory=tsan` / `full` add data-race detection.
   - Safe Rust prevents spatial/temporal errors and data races statically at compile time via ownership/borrowing (with runtime slice bounds checks), at the cost of disallowing unrestricted raw-pointer aliasing outside `unsafe`.
   - Go and V rely on garbage collection (Boehm GC in V `-prod`) plus bounds checks. In `08_binary_trees`, Boehm GC skips per-node recursive `free()` calls, which is why `V -prod` finishes in `97.8 ms` (`0.45x` Clang `-O3`) while manual-free C/Rust/FicshScript walk and free every node.
   - GCC/Clang `-fsanitize=address,undefined` catches heap/stack/global spatial/temporal errors and C UB via 1/8th shadow memory and quarantine (causing `506–507 MB` peak RSS here), but does not detect uninitialized reads (that requires MSan) or provenance escapes.
3. **Go and V SIMD parity in `01_simd_f32x4` and `02_simd_f32x8`**: Go and V do not expose portable 128/256-bit x86 SIMD intrinsics, so both run unrolled scalar loops on `01` and `02`. That lifts their Numeric category geomeans to `4.37x` (Go) and `7.79x` (V) and inflates their grand geomeans relative to their non-SIMD performance.
4. **Compile-time `<immintrin.h>` asymmetry**: In `02_simd_f32x8`, GCC (`200.8 ms` at `-O3`) and Clang (`111.3 ms` at `-O3`) parse tens of thousands of lines of `<immintrin.h>` headers, while `f32x8` is a built-in type in FicshScript (`9.2 ms` `off`, `16.6 ms` `fast`, `32.7 ms` `strict`). Excluding both explicit SIMD workloads (`01` and `02`), mean compile times are `49.9 ms` (`gcc -O2`), `53.7 ms` (`gcc -O3`), `50.1 ms` (`clang -O2`), `51.7 ms` (`clang -O3`), `92.0 ms` (`rust -O3`), `21.4 ms` (`go`), vs `10.6 ms` (`fs off`), `18.3 ms` (`fs fast`), and `35.1 ms` (`fs strict`).
5. **Binary size and Linux RSS batching**: `ficshc` embeds its verifier statically (`~126 KB` in `strict`). On Linux, `gcc -fsanitize=address` dynamically links `libasan.so` (`42 KB` binary) whereas `clang -fsanitize=address` links `libclang_rt.asan` statically (`3.28 MB` binary). Under Linux `SPLIT_RSS_COUNTING`, static zero-libc binaries that fault fewer than 64 pages (`256 KB`) report `ru_maxrss = 0` (`6/18` workloads for `fs_off`/`fs_fast`, `4/18` for `fs_strict`/`fs_prov`).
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
