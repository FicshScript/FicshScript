# Benchmark Methodology, Evolution Results, and Verification Matrix

This document covers how the FicshScript benchmark suite is structured and run, the unified cross-version (`v26.1.0.1` → `v26.1.2.2` → `v26.1.3.2` → `v26.2.0.0`) and 6-language measurements on the x86-64 reference machine, trial dispersion statistics, extended toolchain/TSan/scaling/startup benchmarks, measurement caveats, and the cross-platform CI verification matrix.

Raw measurements (all 624 workload/configuration cells across 24 workloads, 4 FicshScript releases, and 5 reference toolchains, with per-trial timings, interquartile ranges, standard deviations, compile times, binary sizes, peak RSS, tail latencies, and verified output checksums) are checked into the repository:

- Unified 4-version evolution & 6-language suite (`26.2.0.0`): [26.2.0.0_ryzen7700x_evolution.json](../benchmarks/results/26.2.0.0_ryzen7700x_evolution.json) | [26.2.0.0_ryzen7700x_evolution.csv](../benchmarks/results/26.2.0.0_ryzen7700x_evolution.csv) | [26.2.0.0_ryzen7700x_report.md](../benchmarks/results/26.2.0.0_ryzen7700x_report.md)
- Extended toolchain, scaling, size-frontier, TSan, ablation, and cold-startup suite (`26.2.0.0`): [26.2.0.0_ryzen7700x_toolchain.json](../benchmarks/results/26.2.0.0_ryzen7700x_toolchain.json) | [26.2.0.0_ryzen7700x_toolchain_report.md](../benchmarks/results/26.2.0.0_ryzen7700x_toolchain_report.md)

## Compiler Evolution & Multi-Language Chart (`v26.1.0.1` → `v26.2.0.0`)

![FicshScript Compiler Evolution & Multi-Language Benchmarks (v26.1.0.1 to v26.2.0.0)](../assets/benchmark_26_2_0_0_evolution.png)

## 1. Environment and Reproducibility

Reference machine used for all `26.2.0.0` runs:

- CPU: AMD Ryzen 7 7700X (8 physical cores / 16 logical CPUs, `performance` scaling governor)
- OS: `Linux 7.3.7-2-cachyos-eac` (`x86_64`)
- Core pinning: single-threaded workloads pinned to `taskset -c 0`; multithreaded workloads pinned 1:1 across physical cores `taskset -c 0,1,2,3,4,5,6,7`
- Toolchains:
  - `ficshc`: SHA-256-verified GitHub Release binaries for `26.1.0.1`, `26.1.2.2`, `26.1.3.2`, and `26.2.0.0` (native `x86_64-linux`, each compiling against its own bundled `std/` in an isolated working directory)
  - `gcc`: `gcc (GCC) 16.2.1 20261122`
  - `clang`: `clang version 23.1.5`
  - `rustc`: `rustc 1.100.1 (20ddd0171 2026-11-25)`
  - `go`: `go1.27.4` (`linux/amd64`)
  - `v`: `V 0.5.2`

To reproduce the unified 4-version + 6-language evolution suite, Markdown report, chart, and extended toolchain benchmarks:

```bash
# Phase 1: fetch SHA-256-verified releases, compile all 26 configs x 24 workloads, validate checksums
python3 benchmarks/run_evolution_suite.py \
    --trials 5 --compile-reps 3 --timeout 20 \
    --out-prefix build/bench_out/phase1

# Phase 2: compile-free 7-trial interleaved execution pass over the compiled binaries
python3 benchmarks/run_evolution_suite.py \
    --trials 7 --compile-reps 3 --timeout 20 \
    --retime-json build/bench_out/phase1.json \
    --out-prefix build/bench_out/evolution

python3 benchmarks/report_evolution.py \
    --input build/bench_out/evolution.json \
    --output build/bench_out/report.md
python3 benchmarks/plot_evolution.py \
    --input build/bench_out/evolution.json \
    --output build/bench_out/evolution.png

# Extended toolchain, scaling, size-frontier, TSan, ablation, and cold-startup suite
./build.sh --fetch
python3 benchmarks/run_toolchain_bench.py \
    --ficshc ./build/ficshc \
    --out-prefix build/bench_out/toolchain
```

Single-version and standalone scripts are also kept in `benchmarks/`:

```bash
python3 benchmarks/run_suite.py --ficshc ./build/ficshc --trials 5 --out-prefix build/bench_out/single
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

Every workload is built across 26 configurations (where `ARCH` is `baseline` / `x86-64` / `v1`, except `02_simd_f32x8` which uses `x86-64-v3` / `v3`):

- FicshScript `26.1.0.1`, `26.1.2.2`, `26.1.3.2` (`4` modes each): `-O2 --cpu=ARCH --memory={off,fast,strict,provenance}`.
- FicshScript `26.2.0.0` (`5` configs): `-O2 --cpu=ARCH --memory={off,fast,strict,provenance}` and `-O3 --cpu=ARCH --memory=fast`.
- GCC 16.2 (`3`): `-O2`, `-O3`, and `-O2 -fsanitize=address,undefined` with `-march=ARCH -lm -pthread`.
- Clang 23.1 (`3`): `-O2`, `-O3`, and `-O2 -fsanitize=address,undefined` with `-march=ARCH -lm -pthread`.
- Rust 1.100 (`1`): `rustc --edition 2021 -C opt-level=3 -C panic=abort -C target-cpu=ARCH`.
- Go 1.27 (`1`): `GOAMD64={v1,v3} go build`.
- V 0.5.2 (`1`): `v -prod -cc gcc -cflags -march=ARCH`.

### Parity, Timing, and Historical-Release Rules

1. **Identical algorithms across FicshScript releases**: `26.1.3.2` and `26.2.0.0` compile the current `26.2` `.fsc` sources directly with default static memory auditing enabled. Pre-`26.2` releases (`26.1.0.1` and `26.1.2.2`, which predate `.fsc` and the `26.2` syntax overhaul) compile the identical-algorithm pre-migration sources from commit `afd68ac` as `.fs` files (stripping `as u64` on 3 top-level `const` lines in `23_mt_rwlock_atomic.fs` for `26.1.0.1`, and passing `--no-mem-audit` solely to bypass static-auditor false positives in those older releases without altering any runtime `--memory=*` instrumentation). Each release runs in an isolated working directory so it resolves its own bundled `std/`.
2. **Standard library only**: No external crates, packages, or third-party C libraries are used in any language. Safe Rust implementations contain zero `unsafe` blocks except the explicit x86 SSE2/AVX2 intrinsics in `01_simd_f32x4` and `02_simd_f32x8`. Go and V use portable scalar loops in `01`/`02` (noted in Section 5).
3. **Separate compile & execution phases**: Compile latency is measured in Phase 1 (median wall-clock time of 3 clean builds per configuration; binary size is the exact ELF64 byte size). Phase 2 runs an untimed warmup followed by `n = 7` timed interleaved alternating rounds across the already-compiled binaries so multi-second compilation heat (such as `v -prod`) does not perturb CPU boost clocks during execution trials.
4. **Timeout guard for legacy pre-BiBOP verifiers**: Individual binary runs enforce a 20-second process-group timeout. All 4 FicshScript releases complete `24/24` workloads in `off` and `fast`; `26.1.3.2` and `26.2.0.0` complete `24/24` in all modes, while legacy pre-BiBOP verifiers exceeded 20 seconds on `08_binary_trees` (`26.1.0.1` & `26.1.2.2` `strict`) and `11_ecs_pool` (`26.1.0.1` `strict` & `provenance`). Both full-available and strict common-subset (`22/24` strict, `23/24` provenance) geomeans are reported.
5. **Timing, peak RSS (`benchmarks/fsprof.fsc`), and checksums**: Execution is wrapped out-of-process with `fsprof` (`CLOCK_MONOTONIC` wall clock and `wait4` `ru_maxrss`), and every binary's output checksum is verified against `clang -O3` (exact integer equality on all 19 integer/memory/MT/net workloads; bounded floating-point tolerance on `01`..`04` and `20`).

## 3. Statistical Methodology and Dispersion

Point estimates use the **median** of the 7 timed trials; multi-workload aggregates use the **geometric mean** of ratios normalized to `clang 23.1 -O3 = 1.00x`. The headline grand geometric mean weights all **6 categories equally** (`1/6` per domain); unweighted 24-workload geometric means are listed alongside it:

| Configuration | Completed | Cat-Weighted Geomean | Unweighted Geomean | Mean Compile (ms) | Median / Peak RSS |
|---|---:|---:|---:|---:|---:|
| `ficshc 26.1.0.1` `-O2 off` | 24/24 | 2.584x | 2.482x | 7.8 | 2.4 / 36.0 MB |
| `ficshc 26.1.0.1` `-O2 fast` | 24/24 | 2.749x | 2.641x | 11.3 | 2.5 / 36.0 MB |
| `ficshc 26.1.0.1` `-O2 strict` | 22/24 | 12.591x | 13.080x | 12.3 | 2.1 / 36.0 MB |
| `ficshc 26.1.0.1` `-O2 prov` | 23/24 | 19.136x | 20.065x | 12.0 | 2.1 / 36.0 MB |
| `ficshc 26.1.2.2` `-O2 off` | 24/24 | 1.711x | 1.687x | 10.2 | 2.2 / 36.0 MB |
| `ficshc 26.1.2.2` `-O2 fast` | 24/24 | 2.185x | 2.159x | 17.0 | 2.3 / 36.0 MB |
| `ficshc 26.1.2.2` `-O2 strict` | 23/24 | 8.379x | 8.089x | 33.0 | 2.3 / 74.1 MB |
| `ficshc 26.1.2.2` `-O2 prov` | 24/24 | 6.826x | 6.876x | 33.4 | 2.7 / 74.1 MB |
| `ficshc 26.1.3.2` `-O2 off` | 24/24 | 1.037x | 1.042x | 14.7 | 2.3 / 36.3 MB |
| `ficshc 26.1.3.2` `-O2 fast` | 24/24 | 1.078x | 1.083x | 23.3 | 2.4 / 36.3 MB |
| `ficshc 26.1.3.2` `-O2 strict` | 24/24 | 1.787x | 1.793x | 43.8 | 2.5 / 64.5 MB |
| `ficshc 26.1.3.2` `-O2 prov` | 24/24 | 1.847x | 1.856x | 44.7 | 2.5 / 64.5 MB |
| **`ficshc 26.2.0.0` `-O2 off`** | **24/24** | **1.036x** | **1.042x** | **14.9** | **2.4 / 36.3 MB** |
| **`ficshc 26.2.0.0` `-O3 fast`** | **24/24** | **1.073x** | **1.077x** | **22.6** | **2.4 / 36.3 MB** |
| **`ficshc 26.2.0.0` `-O2 fast` (default)** | **24/24** | **1.081x** | **1.087x** | **22.4** | **2.4 / 36.3 MB** |
| **`ficshc 26.2.0.0` `-O2 strict`** | **24/24** | **1.784x** | **1.790x** | **43.5** | **2.5 / 64.5 MB** |
| **`ficshc 26.2.0.0` `-O2 prov`** | **24/24** | **1.873x** | **1.882x** | **43.6** | **2.5 / 64.5 MB** |
| `Clang 23.1 -O3` / `-O2` | 24/24 | 1.000x / 1.012x | 1.000x / 1.018x | 59.5 / 57.4 | 4.4 / 38.0 MB |
| `GCC 16.2 -O3` / `-O2` | 24/24 | 1.032x / 1.085x | 1.039x / 1.105x | 80.9 / 75.6 | 4.4 / 38.0 MB |
| `Rust 1.100 -O3` (safe) | 24/24 | 1.090x | 1.078x | 105.6 | 4.8 / 38.6 MB |
| `Go 1.27` | 24/24 | 1.432x | 1.495x | 23.5 | 7.5 / 58.1 MB |
| `V 0.5.2 -prod` | 24/24 | 2.340x | 2.438x | 2,814.9 | 5.8 / 86.8 MB |
| `GCC 16.2 -O2` ASan+UBSan | 24/24 | 2.503x | 2.647x | 126.7 | 19.7 / 506.2 MB |
| `Clang 23.1 -O2` ASan+UBSan | 24/24 | 2.793x | 2.975x | 142.0 | 17.8 / 507.1 MB |

### Trial-to-Trial Dispersion (`n = 7`, All 620 Completed Cells)

- Relative interquartile range (`IQR / median`): median `3.10%`, 90th percentile `21.44%`; `227/620` cells (`36.6%`) are below `2%` and `393/620` (`63.4%`) are below `5%`.
- Coefficient of variation (`stddev / median`): median `2.62%`, 90th percentile `17.92%`.
- `ficshc 26.2.0.0` cells only (`120` cells): median `IQR / median = 3.37%`, 90th percentile `17.81%`, median `CV = 2.78%`.

## 4. Evolution & Multi-Language Results (`v26.1.0.1` → `v26.2.0.0`)

### Per-Workload Evolution (`--memory=fast` Default Across All 4 Releases + `26.2.0.0` `off`/`strict` vs Clang & Rust, Median ms)

| Workload | `26.1.0.1` fast | `26.1.2.2` fast | `26.1.3.2` fast | **`26.2.0.0` fast (vs `26.1.0.1`)** | `26.2.0.0` off | `26.2.0.0` strict | `Clang -O3` | `Rust -O3` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `SIMD f32x4` | 20.41 | 20.42 | 20.77 | **20.64** (0.99x) | 20.50 | 20.73 | 20.16 | 21.16 |
| `SIMD f32x8 (AVX2)` | 31.39 | 31.60 | 20.76 | **20.88** (1.50x) | 20.84 | 20.84 | 20.42 | 29.65 |
| `MatMul 512 f32` | 31.94 | 31.20 | 31.43 | **31.53** (1.01x) | 31.60 | 31.59 | 30.74 | 31.16 |
| `N-Body f64` | 89.90 | 90.33 | 75.11 | **75.64** (1.19x) | 75.61 | 75.58 | 60.11 | 70.77 |
| `BVH Raytracer` | 94.48 | 94.35 | 47.44 | **48.61** (1.94x) | 46.43 | 65.07 | 26.20 | 24.14 |
| `Sieve + Quicksort` | 27.92 | 26.84 | 26.94 | **27.03** (1.03x) | 26.91 | 41.57 | 26.64 | 26.72 |
| `Bytecode VM` | 401.3 | 282.1 | 90.77 | **89.42** (4.49x) | 81.64 | 179.9 | 101.5 | 129.5 |
| `LZ77 Codec` | 27.52 | 23.42 | 19.53 | **19.40** (1.42x) | 19.47 | 39.68 | 17.17 | 20.64 |
| `ChaCha20 64MB` | 332.9 | 449.5 | 142.5 | **145.7** (2.28x) | 146.4 | 154.3 | 80.33 | 82.29 |
| `Binary Trees` | 273.0 | 243.1 | 163.3 | **163.7** (1.67x) | 118.6 | 417.0 | 225.9 | 258.3 |
| `Graph Dijkstra` | 104.3 | 56.77 | 37.14 | **38.53** (2.71x) | 36.96 | 71.13 | 28.26 | 30.34 |
| `HashMap i64` | 87.82 | 85.33 | 62.36 | **65.30** (1.34x) | 59.03 | 64.28 | 59.04 | 101.0 |
| `ECS Pool[T]` | 10452.7 | 72.60 | 37.98 | **37.47** (279.00x) | 38.19 | 48.25 | 26.63 | 27.18 |
| `JSON Parse+Fmt` | 51.27 | 48.14 | 14.68 | **14.86** (3.45x) | 14.16 | 18.34 | 14.87 | 16.86 |
| `Bulk Mem/Strlen` | 248.8 | 34.71 | 15.90 | **15.96** (15.60x) | 15.85 | 17.19 | 13.14 | 34.29 |
| `FNV-1a + CRC32` | 194.9 | 194.8 | 196.7 | **196.8** (0.99x) | 196.7 | 197.3 | 196.6 | 193.8 |
| `Mixed Alloc+Vec` | 27.66 | 35.53 | 24.69 | **24.70** (1.12x) | 12.55 | 47.54 | 13.93 | 19.66 |
| `Indirect Calls` | 101.6 | 101.8 | 101.3 | **101.2** (1.00x) | 97.92 | 124.9 | 97.16 | 97.50 |
| `Arena AST Eval` | 13.47 | 11.88 | 18.20 | **17.40** (0.77x) | 27.65 | 127.5 | 13.63 | 15.29 |
| `Realloc >4KB` | 313.8 | 241.1 | 14.44 | **13.97** (22.45x) | 11.47 | 354.9 | 13.60 | 14.18 |
| `MT Parallel For` | 87.30 | 84.92 | 84.85 | **85.35** (1.02x) | 84.92 | 88.49 | 84.77 | 100.5 |
| `MT Channel 4P1C` | 1129.5 | 2477.1 | 66.35 | **68.70** (16.44x) | 69.47 | 130.3 | 64.01 | 42.74 |
| `MT RWLock+MPMC` | 39.87 | 513.9 | 34.47 | **34.40** (1.16x) | 36.14 | 85.98 | 109.7 | 30.34 |
| `TCP Echo RTT` | 139.9 | 140.7 | 139.6 | **138.7** (1.01x) | 141.1 | 142.3 | 133.2 | 135.9 |

### Aggregate Speedup Summary (`v26.1.0.1` → `v26.2.0.0`)

- **Equal-category-weighted grand geomean speedups**:
  - `--memory=off` (`24/24`): `2.58x → 1.04x` (**2.49× faster**)
  - `--memory=fast` (`24/24`, default): `2.75x → 1.08x` (**2.54× faster**; `-O3 fast`: `1.07x`)
  - `--memory=strict` (`22/24` common subset): `12.59x → 1.77x` (**7.12× faster**, while eliminating all pre-BiBOP timeouts to finish `24/24` at `1.78x`)
  - `--memory=provenance` (`23/24` common subset): `19.14x → 1.87x` (**10.23× faster**, finishing `24/24` at `1.87x`)
- **Runtime verification overhead in `26.2.0.0` relative to `26.2.0.0 --memory=off` (24 workloads)**:
  - `--memory=fast`: `1.043x` geomean, `1.00x` median (max `1.97x` on `15_alloc_mixed_churn`)
  - `--memory=strict`: `1.718x` geomean, `1.29x` median (max `30.93x` on `22_realloc_large_churn`, where `strict` quarantines large frees with `PROT_NONE` and always moves on `realloc`)
  - `--memory=provenance`: `1.806x` geomean, `1.29x` median (max `26.40x` on `22_realloc_large_churn`)

### Extended Toolchain, Scaling, Data-Race (`--memory=tsan`), and Startup Highlights (`26.2.0.0`)

Full tables are in [26.2.0.0_ryzen7700x_toolchain_report.md](../benchmarks/results/26.2.0.0_ryzen7700x_toolchain_report.md):

- **Self-hosting throughput (21 `compiler/*.fsc` files, 57,352 LOC)**: `--check` completes in `312.4 ms` (`183.6K LOC/s`), `-O2 --memory=off` in `640.1 ms` (`89.6K LOC/s`), `-O2 --memory=fast` in `797.2 ms` (`71.9K LOC/s`, `1.93 MB` binary), and `-Oz --memory=fast` in `576.9 ms` (`99.4K LOC/s`, `1.61 MB`).
- **Multi-module & generics scaling (2K → 40K LOC)**: `40K LOC` (27 files) compiles in `193.8 ms` (`--check`), `329.6 ms` (`-O2 fast`, `117.0K LOC/s`), and `387.4 ms` (`-O2 strict`), with sub-linear empirical scaling exponents (`0.64`–`0.82`).
- **Data-race detection (`--memory=tsan` / `--memory=full`)**:
  - `18_mt_channel_pipeline`: `fs_tsan` `256.6 ms` (`2.1 MB` RSS) and `fs_full` `600.2 ms` (`2.3 MB`) vs `gcc -fsanitize=thread` `1,633.2 ms` (`34.8 MB`) and `clang -fsanitize=thread` `1,600.1 ms` (`32.7 MB`).
  - `23_mt_rwlock_atomic`: `fs_tsan` `609.4 ms` (`3.4 MB` RSS) and `fs_full` `669.6 ms` (`3.4 MB`) vs `gcc_tsan` `487.7 ms` (`38.2 MB`) and `clang_tsan` `498.5 ms` (`36.3 MB`).
  - `17_mt_parallel_compute`: `fs_tsan` `117.4 ms` (`1.14x fs_fast`, `22.0 MB`) vs `clang_tsan` `126.2 ms` (`47.8 MB`).
  - `24_tcp_echo_latency`: `fs_tsan` `154.0 ms` (`1.09x fs_fast`, `2.4 MB`) vs `clang_tsan` `141.3 ms` (`31.0 MB`).
- **Cold process startup latency (200 sequential spawns, pinned core 0)**: `148.6 µs` (`-O2 off`), `160.2 µs` (`-O2 fast`), `159.9 µs` (`-O2 strict`) vs `313.3 µs` (`clang -O2`), `384.7 µs` (`gcc -O2`), `443.9 µs` (`rust -O3`), `518.0 µs` (`v -prod`), and `753.8 µs` (`go`).

### Key Engineering Milestones Across Releases

1. **`v26.1.0.1` → `v26.1.2.2`**: Added static proof-carrying check elision, loop range-check hoisting, SIMD `mem_copy`/`mem_set`/`mem_cmp`, generational pool & allocator refinements, and `--memory=tsan`/`full`, cutting `--memory=off` from `2.58x` to `1.71x`, `strict` from `12.59x` to `8.38x`, and `provenance` from `19.14x` to `6.83x`.
2. **`v26.1.2.2` → `v26.1.3.2`**: Overhauled the verifier with BiBOP-native slab metadata, seqlock/lock-free read fast paths, and GPR-only slow trampolines; added dense `match` jump tables, native `Rol`/`Ror`, `f64x2` SLP, speculative loop versioning, bounded unrolling, density-weighted RA + memory-operand folding, 14-bin large-extent caching, 128B SIMD bulk memory ops, SoA `MapI64`, and cache-line-padded `Channel` — driving `off` to `1.04x`, `fast` to `1.08x`, `strict` to `1.79x` (`24/24`), and `provenance` to `1.85x` (`24/24`).
3. **`v26.1.3.2` → `v26.2.0.0`**: Completed the two-release syntax overhaul (strict typing, integer literal suffixes + single-pass adaptation, `*const u8` strings, inline contracts, `when` blocks, `@intrinsics`, polymorphic `@atomic_*`, `loop` & extended `for`, removal of legacy keywords) with zero runtime regression (`1.037x → 1.036x` `off`, `1.078x → 1.081x` `fast`, `1.787x → 1.784x` `strict`) and faster mean compile times (`23.3 ms → 22.4 ms`).

## 5. Limitations, Threat-Model Differences, and Known Weaknesses

1. **Remaining performance gaps**:
   - `22_realloc_large_churn` (`strict`/`provenance`): `FS off` (`0.84x`) and `FS fast` (`1.03x`) match Clang `-O3` (`13.60 ms`) via the 14-bin large-extent cache, while `FS strict` (`26.1x`) and `FS prov` (`22.3x`) intentionally bypass extent reuse, always move on `realloc`, and `PROT_NONE`-quarantine large frees so stale pointers fault deterministically.
   - `21_arena_ast_eval`: `26.1.0.1` (`13.47 ms`) predated Arena region-lifetime tracking; `26.2.0.0` tracks arena regions across resets (`17.40 ms` `fast`, `127.5 ms` `strict` vs Clang `13.63 ms`), where recursive AST traversal still pays per-call arena validation in `strict`/`prov`.
   - `20_bvh_raytracer`: `FS fast` (`1.86x`) and `FS strict`/`prov` (`2.48x`/`2.72x`) trail Clang (`26.20 ms`) and Rust (`24.14 ms`) because `Vec3`/`Ray` stack structs are not yet decomposed by full SROA.
   - `19_chacha20_stream`: `FS fast` (`1.81x`, `145.7 ms`) trails Clang (`80.33 ms`) and GCC `-O3` (`51.7 ms`) because GCC/Clang auto-vectorize 4 independent 64-byte ChaCha20 blocks across SSE2/AVX2 lanes, whereas FicshScript runs the scalar 16-word quarter-round schedule.
   - `15_alloc_mixed_churn`: `FS off` (`0.90x`) beats Clang `-O3` (`13.93 ms`), while `FS fast` (`1.77x`) pays deterministic zeroing on unproven `heap_alloc` calls and `FS strict`/`prov` (`3.41x`/`3.39x`) pay per-block uninit/metadata updates on random-order frees.
   - `18_mt_channel_pipeline`: `FS fast` (`1.07x`, `68.70 ms`) tracks C pthreads (`64.01 ms`), while Go's userspace-scheduled `chan` (`0.43x`) and Rust `mpsc::sync_channel` (`0.67x`) avoid full OS futex/condvar wakeups on every batch.
2. **Safety modes are not equivalent threat models**:
   - `--memory=fast` (default) enforces static allocation-flow/escape auditing plus runtime slice/array bounds, null dereferences, double/invalid/interior frees, deterministic zeroing of unproven heap allocations, and leak detection, but does **not** catch heap UAF or raw-pointer heap overflows.
   - `--memory=strict` adds spatial/temporal heap checking, stack-array overflow checking, uninitialized heap read detection, and indirect-call CFI validation; `--memory=provenance` adds pointer-arithmetic provenance checks; `--memory=tsan` / `full` add data-race detection.
   - Safe Rust prevents spatial/temporal errors and data races statically at compile time via ownership/borrowing (with runtime slice bounds checks), at the cost of disallowing unrestricted raw-pointer aliasing outside `unsafe`.
   - Go and V rely on garbage collection (Boehm GC in V `-prod`) plus bounds checks. In `08_binary_trees`, Boehm GC skips per-node recursive `free()` calls, which is why `V -prod` finishes in `0.45x` Clang `-O3` while manual-free C/Rust/FicshScript walk and free every node.
   - GCC/Clang `-fsanitize=address,undefined` catches heap/stack/global spatial/temporal errors and C UB via 1/8th shadow memory and quarantine (causing `506–507 MB` peak RSS here), but does not detect uninitialized reads (that requires MSan) or provenance escapes.
3. **Go and V SIMD parity in `01_simd_f32x4` and `02_simd_f32x8`**: Go and V do not expose portable 128/256-bit x86 SIMD intrinsics, so both run unrolled scalar loops on `01` and `02`. That lifts their Numeric category geomeans to `3.52x` (Go) and `5.13x` (V) and inflates their grand geomeans relative to their non-SIMD performance.
4. **Compile-time `<immintrin.h>` asymmetry**: In `02_simd_f32x8`, GCC (`194.3 ms` at `-O3`) and Clang parse tens of thousands of lines of `<immintrin.h>` headers, while `f32x8` is a built-in type in FicshScript (`11.3 ms` `off`, `19.7 ms` `fast`, `37.6 ms` `strict`). Excluding both explicit SIMD workloads (`01` and `02`), mean compile times across the remaining 22 sources are `71.7 ms` (`gcc -O2`), `77.7 ms` (`gcc -O3`), `55.0 ms` (`clang -O2`), `57.5 ms` (`clang -O3`), `109.2 ms` (`rust -O3`), `23.7 ms` (`go`), vs `15.2 ms` (`fs 26.2.0.0 off`), `22.7 ms` (`fs 26.2.0.0 fast`), and `43.9 ms` (`fs 26.2.0.0 strict`).
5. **Binary size and Linux RSS batching**: `ficshc` embeds its verifier statically (`~150 KB` mean in `strict`). On Linux, `gcc -fsanitize=address` dynamically links `libasan.so` (`52 KB` mean binary) whereas `clang -fsanitize=address` links `libclang_rt.asan` statically (`3.28 MB` mean binary). Under Linux `SPLIT_RSS_COUNTING`, static zero-libc binaries that fault fewer than 64 pages (`256 KB`) report `ru_maxrss = 0`.
6. **`gcc -O2` vs `gcc -O3` on `03_matmul_f32`**: GCC keeps the `ikj` loop scalar at `-O2` and auto-vectorizes it at `-O3`, so tables and charts normalize against `clang -O3` and compare against `gcc -O3`.

## 6. Multithreading Scaling (`benchmarks/run_mt_benchmarks.sh`, `ficshc 26.2.0.0`)

Dedicated thread-scaling measurements from the same Ryzen 7 7700X (`-O2 --cpu=baseline`, `performance` governor, median of 5 trials after warmup; single-threaded pinned to core `0`, 1–8 threads pinned 1:1 to physical cores `0..7`, 16 threads unpinned SMT; workers synchronize on a `Barrier` around `2,000,000` alloc+free ops/thread):

| Threads | `parallel_for` Compute (`--memory=fast`) | Concurrent Allocator (`--memory=off`, 2M ops/T) | Concurrent Allocator + Verifier (`--memory=fast`, 2M ops/T) |
|---:|---:|---:|---:|
| 1 (pre-MT ST) | - | 6.70 ms (298.3 Mops/s) | 21.04 ms (95.0 Mops/s) |
| 1 (MT) | 115.35 ms (1.00x) | 12.17 ms (164.3 Mops/s, 1.00x) | 44.49 ms (44.9 Mops/s, 1.00x) |
| 2 | 57.10 ms (2.02x) | 11.60 ms (344.8 Mops/s, 2.09x) | 46.28 ms (86.4 Mops/s, 1.92x) |
| 4 | 29.02 ms (3.97x) | 11.88 ms (673.5 Mops/s, 4.09x) | 210.38 ms (38.0 Mops/s)* |
| 8 | 14.14 ms (8.15x) | 159.64 ms (100.2 Mops/s)* | 187.09 ms (85.5 Mops/s)* |
| 16 (SMT, unpinned) | 8.45 ms (13.16x) | - | - |

*\*Because `std.mem` hashes thread stack addresses into 64 shards without thread-local shard assignment yet, 4–8 concurrent worker threads have a ~9–36% chance of two threads hashing onto the same shard and contending on its spinlock (visible as bimodal throughput across runs; true thread-local shard assignment is planned alongside `@thread_local`).*

Cross-thread producer-alloc → `Channel[*u8]` → consumer-free (`100K` transfers/pair): `7.2 / 7.8 Mops/s` at 1 pair (2T), `6.4 / 5.7 Mops/s` at 2 pairs (4T), and `5.0 / 4.5 Mops/s` at 4 pairs (8T) (`off` / `fast`).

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
