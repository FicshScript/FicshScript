# Benchmark Methodology, Evolution Results, and Verification Matrix

This document covers how the FicshScript benchmark suite is structured and run, the unified cross-version (`v26.1.0.1` → `v26.1.2.2` → `v26.1.3.2` → `v26.2.0.0` → `v26.2.1.0` → `v26.2.1.3` → `v26.3.0.0` → `v26.3.1.0`) and 6-language measurements on the x86-64 reference machine, trial dispersion statistics, extended toolchain/TSan/scaling/startup benchmarks, measurement caveats, and the cross-platform CI verification matrix.

Raw measurements (all 1,428 completed workload/configuration cells across 36 workloads, 8 FicshScript releases, and 5 reference toolchains, with per-trial timings, interquartile ranges, standard deviations, compile times, binary sizes, peak RSS, tail latencies, and verified output checksums) are checked into the repository:

- Unified 8-version evolution & 6-language suite (`26.3.1.0`): [26.3.1.0_ryzen7700x_evolution.json](../benchmarks/results/26.3.1.0_ryzen7700x_evolution.json) | [26.3.1.0_ryzen7700x_evolution.csv](../benchmarks/results/26.3.1.0_ryzen7700x_evolution.csv) | [26.3.1.0_ryzen7700x_report.md](../benchmarks/results/26.3.1.0_ryzen7700x_report.md)
- Extended toolchain, scaling, size-frontier, TSan, ablation, and cold-startup suite (`26.3.0.0`): [26.3.0.0_ryzen7700x_toolchain.json](../benchmarks/results/26.3.0.0_ryzen7700x_toolchain.json) | [26.3.0.0_ryzen7700x_toolchain_report.md](../benchmarks/results/26.3.0.0_ryzen7700x_toolchain_report.md)

## Compiler Evolution & Multi-Language Chart (`v26.1.0.1` → `v26.3.1.0`)

![FicshScript Compiler Evolution & Multi-Language Benchmarks (v26.1.0.1 to v26.3.1.0)](../assets/benchmark_26_3_1_0_evolution.png)

## 1. Environment and Reproducibility

Reference machine used for all runs:

- CPU: AMD Ryzen 7 7700X (8 physical cores / 16 logical CPUs, `performance` scaling governor)
- OS: `Linux 7.3.7-2-cachyos-eac` (`x86_64`)
- Core pinning: single-threaded workloads pinned to `taskset -c 0`; multithreaded workloads pinned 1:1 across physical cores `taskset -c 0,1,2,3,4,5,6,7`
- Toolchains:
  - `ficshc`: SHA-256-verified GitHub Release binaries for `26.1.0.1`, `26.1.2.2`, `26.1.3.2`, `26.2.0.0`, `26.2.1.0`, `26.2.1.3`, `26.3.0.0`, and `26.3.1.0` (native `x86_64-linux`, each compiling against its own bundled `std/`)
  - `gcc`: `gcc (GCC) 16.2.1 20261122`
  - `clang`: `clang version 23.1.5`
  - `rustc`: `rustc 1.100.1 (20ddd0171 2026-11-25)`
  - `go`: `go1.27.4` (`linux/amd64`)
  - `v`: `V 0.5.2`

To reproduce the unified 8-version + 6-language evolution suite (or incrementally benchmark only the latest FicshScript build merged onto saved baselines), Markdown report, chart, and extended toolchain benchmarks:

```bash
# Full run: fetch SHA-256-verified releases, compile all configs x 36 workloads, validate checksums
python3 benchmarks/run_evolution_suite.py \
    --trials 5 --compile-reps 3 --timeout 20 \
    --out-prefix build/bench_out/phase1

# Or FicshScript-only incremental update merged onto existing baselines:
python3 benchmarks/run_evolution_suite.py \
    --local-version 26.3.1.0=./build/ficshc \
    --merge-from benchmarks/results/26.3.1.0_ryzen7700x_evolution.json \
    --only-versions 26.3.1.0 \
    --trials 1 --compile-reps 3 --timeout 20 \
    --out-prefix build/bench_out/phase1

# Phase 2: compile-free 7-trial interleaved execution pass over the compiled binaries
python3 benchmarks/run_evolution_suite.py \
    --local-version 26.3.1.0=./build/ficshc \
    --merge-from benchmarks/results/26.3.1.0_ryzen7700x_evolution.json \
    --only-versions 26.3.1.0 \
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

The suite spans 36 workloads grouped into 6 categories (8 in Numeric, 5 in Integer/Control, 5 in Data Structures, 8 in Strings/Bulk Mem, 5 in Allocator/Dispatch, and 5 in Concurrency/Net I/O):

| Category | ID | Workload | ISA Profile | Threads |
|---|---|---|---|---:|
| Numeric, FP & SIMD | `01_simd_f32x4` | SIMD f32x4 Vector Transform (SSE2, 409.6M ops) | `baseline` | 1 |
| Numeric, FP & SIMD | `02_simd_f32x8` | SIMD f32x8 Vector Transform (AVX2+FMA, 819.2M ops) | `x86-64-v3` | 1 |
| Numeric, FP & SIMD | `03_matmul_f32` | 512x512 f32 Matrix Multiply x4 (ikj, auto-vectorized) | `baseline` | 1 |
| Numeric, FP & SIMD | `04_nbody_f64` | 5-Body Orbital Integrator (2M steps, scalar f64 + sqrt) | `baseline` | 1 |
| Numeric, FP & SIMD | `20_bvh_raytracer` | BVH Sphere Raytracer (640x480, 256 Spheres, std.math trig) | `baseline` | 1 |
| Numeric, FP & SIMD | `26_fft_radix2_f64` | Radix-2 Cooley-Tukey FFT (N=262144 f64, 3x fwd+inv + fwd) | `baseline` | 1 |
| Numeric, FP & SIMD | `27_spmv_csr_f64` | CSR Sparse Matrix-Vector Multiply (131K rows, 2.1M nnz, 25 iters) | `baseline` | 1 |
| Numeric, FP & SIMD | `30_slice_stencil_2d` | Idiomatic Slice 2D 5-Point Stencil Blur (1024x1024 f32, 20 iters) | `baseline` | 1 |
| Numeric, FP & SIMD | `35_cholesky_lu_f64` | Dense SPD Cholesky Decomposition & Solve (1024x1024 f64 x2) | `baseline` | 1 |
| Integer, Branching & Control | `05_sieve_qsort` | Sieve of Eratosthenes (4M) + Quicksort (500K i64) | `baseline` | 1 |
| Integer, Branching & Control | `06_bytecode_vm` | 19-Opcode Stack Bytecode VM (3M loop iterations) | `baseline` | 1 |
| Integer, Branching & Control | `07_lz77_codec` | LZ77 Compress + Decompress (4 MB x2 structured text) | `baseline` | 1 |
| Integer, Branching & Control | `19_chacha20_stream` | ChaCha20 Stream Cipher (64 MB, 16x u32 ARX + Rotates) | `baseline` | 1 |
| Integer, Branching & Control | `34_columnar_bitpack` | Columnar LEB128/ZigZag + Bit-Packed Filter & Aggregate (8.39M rows x3) | `baseline` | 1 |
| Data Structures & Graphs | `08_binary_trees` | Binary Trees Heap Alloc + Traversal (depths 4..16) | `baseline` | 1 |
| Data Structures & Graphs | `09_graph_dijkstra` | Dijkstra Shortest Paths (65K vertices, 393K edges, x4) | `baseline` | 1 |
| Data Structures & Graphs | `10_hashmap_i64` | HashMap i64 (500K inserts + 2M lookups x3) | `baseline` | 1 |
| Data Structures & Graphs | `11_ecs_pool` | Generational Handle Pool ECS Sim (40K entities, 80 ticks) | `baseline` | 1 |
| Data Structures & Graphs | `31_btree_steady_churn` | Steady-State Order-16 B-Tree Churn (150K init + 600K mixed ops) | `baseline` | 1 |
| Strings, Parsing & Bulk Mem | `12_json_lex_parse` | JSON Lex/Parse + StrBuf Summary (120K records x3) | `baseline` | 1 |
| Strings, Parsing & Bulk Mem | `13_mem_bulk_ops` | Bulk Memory (memcpy/memset/memcmp/strlen, 64B..1MB) | `baseline` | 1 |
| Strings, Parsing & Bulk Mem | `14_hash_crc32` | FNV-1a + Table-Driven IEEE CRC32 (128 MB) | `baseline` | 1 |
| Strings, Parsing & Bulk Mem | `25_multimod_analytics` | 6-Module Log Analytics Engine (120K lines x3, Lex/Intern/Filter/Agg/Report) | `baseline` | 1 |
| Strings, Parsing & Bulk Mem | `28_unicode_utf8_proc` | UTF-8 Validate, Decode, Case-Fold & Word Count (16 MB x3) | `baseline` | 1 |
| Strings, Parsing & Bulk Mem | `29_external_sort_io` | 16-Way External Merge Sort (2.1M 16B records, 32 MB buffered file I/O) | `baseline` | 1 |
| Strings, Parsing & Bulk Mem | `32_regex_dfa_strmap` | Table-Driven DFA Tokenizer + String-Keyed Frequency Map (12 MB) | `baseline` | 1 |
| Allocator & Indirect Dispatch | `15_alloc_mixed_churn` | Mixed-Size Alloc Churn (500K) + Vec[Rec] Scan (16.4M) | `baseline` | 1 |
| Allocator & Indirect Dispatch | `16_indirect_dispatch` | Indirect Function-Pointer Dispatch (19.66M calls) | `baseline` | 1 |
| Allocator & Indirect Dispatch | `21_arena_ast_eval` | Arena Bump Allocator + Recursive-Descent AST Eval | `baseline` | 1 |
| Allocator & Indirect Dispatch | `22_realloc_large_churn` | Large Buffer Alloc + heap_realloc Growth/Shrink Churn (2KB..128KB) | `baseline` | 1 |
| Allocator & Indirect Dispatch | `36_generic_monomorph` | Generic Container, Min-Heap, Sort & Fold (4 types x 131K elems x2) | `baseline` | 1 |
| Concurrency, Sync & Net I/O | `17_mt_parallel_compute` | 8-Thread Parallel SplitMix64 Compute (512K x 200 x3) | `baseline` | 8 |
| Concurrency, Sync & Net I/O | `18_mt_channel_pipeline` | 4P1C Bounded Channel Pipeline (1M u64 msgs, cap=256) | `baseline` | 5 |
| Concurrency, Sync & Net I/O | `23_mt_rwlock_atomic` | 8T Contended RWLock (90R/10W) + 4P4C Lock-Free MPMC Ring | `baseline` | 8 |
| Concurrency, Sync & Net I/O | `24_tcp_echo_latency` | Loopback TCP Request/Response Micro-Server (8K RTTs + Tail Latency) | `baseline` | 2 |
| Concurrency, Sync & Net I/O | `33_mt_parallel_radix` | 8-Thread Parallel 8-Pass LSB Radix Sort (8.39M u64 keys x2) | `baseline` | 8 |

### Configurations and Compiler Flags

Every workload is built across 43 configurations (where `ARCH` is `baseline` / `x86-64` / `v1`, except `02_simd_f32x8` which uses `x86-64-v3` / `v3`):

- FicshScript `26.1.0.1`, `26.1.2.2`, `26.1.3.2`, `26.2.0.0`, `26.2.1.0`, `26.2.1.3`, `26.3.0.0` (`4` modes each): `-O2 --cpu=ARCH --memory={off,fast,strict,provenance}`.
- FicshScript `26.3.1.0` (`6` configs): `-O2 --cpu=ARCH --memory={off,fast,verified,strict,provenance}` and `-O3 --cpu=ARCH --memory=fast`.
- GCC 16.2 (`3`): `-O2`, `-O3`, and `-O2 -fsanitize=address,undefined` with `-march=ARCH -lm -pthread`.
- Clang 23.1 (`3`): `-O2`, `-O3`, and `-O2 -fsanitize=address,undefined` with `-march=ARCH -lm -pthread`.
- Rust 1.100 (`1`): `rustc --edition 2021 -C opt-level=3 -C panic=abort -C target-cpu=ARCH`.
- Go 1.27 (`1`): `GOAMD64={v1,v3} go build`.
- V 0.5.2 (`1`): `v -prod -cc gcc -cflags -march=ARCH`.

### Parity, Timing, and Historical-Release Rules

1. **Identical algorithms across FicshScript releases**: `26.3.0.0` and `26.3.1.0` compile all `36` `.fsc` sources unmodified with default static memory auditing enabled. Pre-`26.3` releases (`26.1.3.2`, `26.2.0.0`, `26.2.1.0`, `26.2.1.3`) compile identical-algorithm sources for `01`–`24` unmodified and use purely syntactic shims for `25`–`36` (`[]const` → `[]` and explicit array element stores in `25_multimod_analytics`), reaching `34/36` (`26.1.3.2`–`26.2.1.0`) and `35/36` (`26.2.1.3`, where `32_regex_dfa_strmap` requires `26.3.0.0`'s top-level `const` string literals). Pre-`26.2` releases (`26.1.0.1` and `26.1.2.2`) compile commit `afd68ac` `.fs` sources on `01`–`24` (passing `--no-mem-audit` solely to bypass static-auditor false positives without altering runtime `--memory=*` instrumentation) plus syntactic pre-`26.2` conversions on `25`–`36` (`25/36` on `26.1.0.1`, `26/36` on `26.1.2.2` where newer workloads rely on post-`26.1.2.2` syntax/intrinsics such as `loop`, `@consume`, `@sqrt`, `when memory`, or `for ... by`). Each release resolves its own bundled `std/`.
2. **Standard library only**: No external crates, packages, or third-party C libraries are used in any language. Safe Rust implementations contain zero `unsafe` blocks except the explicit x86 SSE2/AVX2 intrinsics in `01_simd_f32x4` and `02_simd_f32x8`. Go and V use portable scalar loops in `01`/`02` (noted in Section 5).
3. **Separate compile & execution phases**: Compile latency is measured in Phase 1 (median wall-clock time of 3 clean builds per configuration; binary size is the exact ELF64 byte size). Phase 2 runs an untimed warmup followed by `n = 7` timed interleaved alternating rounds across the already-compiled binaries so compilation heat does not perturb CPU boost clocks during execution trials.
4. **Timeout guard for legacy pre-BiBOP verifiers**: Individual binary runs enforce a 20-second process-group timeout. `26.3.0.0`, `26.3.1.0`, and all 5 reference toolchains complete `36/36` in every mode, while legacy pre-BiBOP verifiers exceeded 20 seconds on `08_binary_trees` (`26.1.0.1` & `26.1.2.2` `strict`), `11_ecs_pool` (`26.1.0.1` `strict` & `provenance`), and `33_mt_parallel_radix` (`26.1.2.2` `strict` & `provenance`). Both full-available and apples-to-apples common-subset speedups (`25/36` `fast`/`off`, `23/36` `strict`/`provenance`) are reported.
5. **Timing, peak RSS (`benchmarks/fsprof.fsc`), and checksums**: Execution is wrapped out-of-process with `fsprof` (`CLOCK_MONOTONIC` wall clock and `wait4` `ru_maxrss`), and every binary's output checksum is verified against `clang -O3` (exact integer equality on integer/memory/MT/net workloads; bounded floating-point tolerance on FP workloads).

## 3. Statistical Methodology and Dispersion

Point estimates use the **median** of the 7 timed trials; multi-workload aggregates use the **geometric mean** of ratios normalized to `clang 23.1 -O3 = 1.00x`. The headline grand geometric mean weights all **6 categories equally** (`1/6` per domain); unweighted geometric means across completed workloads are listed alongside it:

| Configuration | Completed | Cat-Weighted Geomean | Unweighted Geomean | Mean Compile (ms) | Median / Peak RSS |
|---|---:|---:|---:|---:|---:|
| `ficshc 26.1.0.1` `-O2 off` | 25/36 | 2.473x | 2.430x | 6.8 | 2.4 / 36.0 MB |
| `ficshc 26.1.0.1` `-O2 fast` | 25/36 | 2.609x | 2.558x | 9.9 | 2.5 / 36.0 MB |
| `ficshc 26.1.0.1` `-O2 strict` | 23/36 | 12.602x | 13.766x | 10.8 | 2.1 / 36.1 MB |
| `ficshc 26.1.0.1` `-O2 prov` | 23/36 | 15.802x | 18.421x | 11.0 | 3.0 / 36.0 MB |
| `ficshc 26.1.2.2` `-O2 off` | 26/36 | 1.665x | 1.635x | 9.0 | 2.7 / 193.7 MB |
| `ficshc 26.1.2.2` `-O2 fast` | 26/36 | 2.003x | 1.999x | 15.0 | 2.9 / 193.7 MB |
| `ficshc 26.1.2.2` `-O2 strict` | 24/36 | 7.734x | 7.283x | 29.6 | 2.4 / 74.1 MB |
| `ficshc 26.1.2.2` `-O2 prov` | 24/36 | 5.891x | 5.989x | 29.8 | 3.0 / 74.1 MB |
| `ficshc 26.1.3.2` `-O2 off` | 34/36 | 1.088x | 1.108x | 14.1 | 5.4 / 193.6 MB |
| `ficshc 26.1.3.2` `-O2 fast` | 34/36 | 1.126x | 1.145x | 21.9 | 5.5 / 193.8 MB |
| `ficshc 26.1.3.2` `-O2 strict` | 34/36 | 2.101x | 2.089x | 40.9 | 5.5 / 194.0 MB |
| `ficshc 26.1.3.2` `-O2 prov` | 34/36 | 2.167x | 2.158x | 41.1 | 5.5 / 194.1 MB |
| `ficshc 26.2.0.0` `-O2 off` | 34/36 | 1.086x | 1.107x | 13.6 | 5.4 / 193.8 MB |
| `ficshc 26.2.0.0` `-O2 fast` | 34/36 | 1.127x | 1.146x | 21.3 | 5.5 / 193.8 MB |
| `ficshc 26.2.0.0` `-O2 strict` | 34/36 | 2.104x | 2.092x | 39.5 | 5.4 / 194.0 MB |
| `ficshc 26.2.0.0` `-O2 prov` | 34/36 | 2.166x | 2.156x | 39.5 | 5.4 / 194.1 MB |
| `ficshc 26.2.1.0` `-O2 off` | 34/36 | 1.015x | 1.041x | 11.8 | 5.5 / 193.7 MB |
| `ficshc 26.2.1.0` `-O2 fast` | 34/36 | 1.009x | 1.041x | 18.4 | 4.4 / 193.8 MB |
| `ficshc 26.2.1.0` `-O2 strict` | 34/36 | 1.329x | 1.384x | 35.3 | 4.5 / 194.1 MB |
| `ficshc 26.2.1.0` `-O2 prov` | 34/36 | 1.375x | 1.429x | 35.1 | 4.5 / 194.1 MB |
| `ficshc 26.2.1.3` `-O2 off` | 35/36 | 0.919x | 0.943x | 11.6 | 5.9 / 193.8 MB |
| `ficshc 26.2.1.3` `-O2 fast` | 35/36 | 0.910x | 0.938x | 18.1 | 4.9 / 193.7 MB |
| `ficshc 26.2.1.3` `-O2 strict` | 35/36 | 1.352x | 1.380x | 34.2 | 4.9 / 194.1 MB |
| `ficshc 26.2.1.3` `-O2 prov` | 35/36 | 1.397x | 1.422x | 34.1 | 4.9 / 194.1 MB |
| `ficshc 26.3.0.0` `-O2 off` | 36/36 | 0.882x | 0.912x | 11.0 | 6.3 / 193.7 MB |
| `ficshc 26.3.0.0` `-O2 fast` | 36/36 | 0.877x | 0.910x | 17.1 | 5.4 / 193.7 MB |
| `ficshc 26.3.0.0` `-O2 strict` | 36/36 | 1.302x | 1.336x | 32.2 | 5.5 / 194.2 MB |
| `ficshc 26.3.0.0` `-O2 prov` | 36/36 | 1.352x | 1.381x | 32.1 | 5.5 / 194.2 MB |
| **`ficshc 26.3.1.0` `-O2 fast (default)`** | **36/36** | **0.854x** | **0.876x** | **23.2** | **5.4 / 193.7 MB** |
| **`ficshc 26.3.1.0` `-O3 fast`** | **36/36** | **0.853x** | **0.874x** | **23.1** | **5.4 / 193.8 MB** |
| **`ficshc 26.3.1.0` `-O2 off`** | **36/36** | **0.859x** | **0.880x** | **15.8** | **6.5 / 193.6 MB** |
| **`ficshc 26.3.1.0` `-O2 verified`** | **36/36** | **1.135x** | **1.147x** | **35.4** | **5.5 / 194.2 MB** |
| **`ficshc 26.3.1.0` `-O2 strict`** | **36/36** | **1.195x** | **1.220x** | **41.1** | **5.5 / 194.2 MB** |
| **`ficshc 26.3.1.0` `-O2 prov`** | **36/36** | **1.255x** | **1.273x** | **41.1** | **5.5 / 194.3 MB** |
| `Clang 23.1 -O3` / `-O2` | 36/36 | 1.000x / 1.009x | 1.000x / 1.014x | 59.7 / 57.5 | 6.4 / 193.9 MB |
| `GCC 16.2 -O3` / `-O2` | 36/36 | 1.026x / 1.063x | 1.028x / 1.076x | 86.0 / 74.6 | 6.4 / 194.0 MB |
| `Rust 1.100 -O3` (safe) | 36/36 | 1.042x | 1.055x | 102.6 | 6.8 / 194.4 MB |
| `Go 1.27` | 36/36 | 1.347x | 1.447x | 20.3 | 10.0 / 198.1 MB |
| `V 0.5.2 -prod` | 36/36 | 2.071x | 2.228x | 2,542.6 | 9.7 / 195.1 MB |
| `GCC 16.2 -O2` ASan+UBSan | 36/36 | 2.291x | 2.424x | 142.6 | 23.5 / 506.2 MB |
| `Clang 23.1 -O2` ASan+UBSan | 36/36 | 2.506x | 2.665x | 142.6 | 21.2 / 505.7 MB |

### Trial-to-Trial Dispersion (`n = 7`, All 1,428 Completed Cells)

- Relative interquartile range (`IQR / median`): median `0.70%`, 90th percentile `3.61%`; `1,133/1,428` cells (`79.3%`) are below `2%` and `1,350/1,428` (`94.5%`) are below `5%`.
- Coefficient of variation (`stddev / median`): median `0.54%`, 90th percentile `2.58%`.
- `ficshc 26.3.1.0` cells only (`216` cells): median `IQR / median = 0.73%`, 90th percentile `3.98%`, median `CV = 0.57%`.

## 4. Evolution & Multi-Language Results (`v26.1.0.1` → `v26.3.1.0`)

### Per-Workload Evolution (`--memory=fast` Default Across All 8 Releases + `26.3.1.0` `off`/`strict` vs Clang & Rust, Median ms)

| Workload | `26.1.0.1` fast | `26.1.2.2` fast | `26.1.3.2` fast | `26.2.0.0` fast | `26.2.1.0` fast | `26.2.1.3` fast | `26.3.0.0` fast | **`26.3.1.0` fast** | `26.3.1.0` off | `26.3.1.0` strict | `Clang -O3` | `Rust -O3` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `SIMD f32x4` | 19.66 | 19.75 | 19.97 | 19.98 | 20.00 | 20.02 | 19.80 | **19.77** (0.99x) | 20.51 | 19.77 | 19.47 | 19.53 |
| `SIMD f32x8 (AVX2)` | 30.98 | 31.02 | 20.16 | 20.18 | 19.98 | 20.09 | 20.00 | **19.97** (1.55x) | 20.18 | 20.09 | 19.93 | 29.09 |
| `MatMul 512 f32` | 29.40 | 29.35 | 28.94 | 29.18 | 25.25 | 25.28 | 25.33 | **25.52** (1.15x) | 25.52 | 25.43 | 28.96 | 29.01 |
| `N-Body f64` | 87.77 | 87.80 | 61.05 | 60.97 | 62.21 | 54.05 | 54.06 | **54.06** (1.62x) | 54.05 | 54.05 | 48.73 | 57.17 |
| `BVH Raytracer` | 83.31 | 82.06 | 42.46 | 43.16 | 32.99 | 24.00 | 24.02 | **24.07** (3.46x) | 23.42 | 33.48 | 23.38 | 21.51 |
| `FFT 256K f64` | N/A | N/A | 60.56 | 59.96 | 60.70 | 59.95 | 59.88 | **59.59** | 59.39 | 72.01 | 60.17 | 61.08 |
| `SpMV CSR f64` | N/A | N/A | 25.18 | 25.24 | 25.03 | 24.99 | 25.06 | **25.10** | 25.14 | 58.86 | 23.82 | 31.87 |
| `Slice Stencil 2D` | N/A | N/A | 13.58 | 13.57 | 11.63 | 11.59 | 11.61 | **3.22** | 3.22 | 14.41 | 3.42 | 3.33 |
| `Cholesky 1024 f64` | N/A | N/A | 187.7 | 188.0 | 188.1 | 188.6 | 187.8 | **188.1** | 188.7 | 189.3 | 190.0 | 187.4 |
| `Sieve + Quicksort` | 27.19 | 26.17 | 26.48 | 26.50 | 26.50 | 26.51 | 26.45 | **26.44** (1.03x) | 26.30 | 28.80 | 25.89 | 26.57 |
| `Bytecode VM` | 388.4 | 274.6 | 90.02 | 89.91 | 92.14 | 83.31 | 82.51 | **81.62** (4.76x) | 87.43 | 100.00 | 98.76 | 126.5 |
| `LZ77 Codec` | 26.90 | 22.64 | 18.83 | 18.86 | 18.55 | 17.42 | 17.56 | **17.40** (1.55x) | 17.55 | 29.17 | 16.77 | 20.50 |
| `ChaCha20 64MB` | 302.4 | 410.9 | 131.3 | 131.3 | 76.84 | 76.38 | 41.02 | **41.03** (7.37x) | 41.01 | 41.00 | 74.57 | 74.32 |
| `Columnar Bitpack` | N/A | N/A | 180.2 | 180.2 | 175.7 | 164.9 | 161.9 | **161.9** | 162.0 | 184.8 | 121.5 | 136.1 |
| `Binary Trees` | 249.3 | 231.1 | 156.4 | 156.3 | 65.93 | 67.11 | 66.78 | **67.38** (3.70x) | 101.4 | 66.17 | 216.9 | 251.5 |
| `Graph Dijkstra` | 86.11 | 46.89 | 33.38 | 33.33 | 32.14 | 30.52 | 28.59 | **28.64** (3.01x) | 28.71 | 37.28 | 25.30 | 27.18 |
| `HashMap i64` | 72.77 | 72.40 | 56.02 | 57.15 | 34.96 | 35.32 | 34.89 | **35.65** (2.04x) | 34.10 | 39.35 | 53.90 | 67.78 |
| `ECS Pool[T]` | 9730 | 69.51 | 35.98 | 36.06 | 31.29 | 29.60 | 23.99 | **24.03** (404.92x) | 23.21 | 28.44 | 24.97 | 25.53 |
| `B-Tree Churn` | N/A | N/A | N/A | N/A | N/A | 63.32 | 63.09 | **63.24** | 63.22 | 105.4 | 58.66 | 59.50 |
| `JSON Parse+Fmt` | 48.71 | 45.26 | 13.29 | 13.22 | 11.52 | 11.45 | 11.37 | **11.35** (4.29x) | 11.38 | 12.71 | 13.84 | 17.07 |
| `Bulk Mem/Strlen` | 241.6 | 33.86 | 15.48 | 15.49 | 15.20 | 13.13 | 13.14 | **13.15** (18.38x) | 13.10 | 14.71 | 12.80 | 33.45 |
| `FNV-1a + CRC32` | 192.6 | 192.6 | 194.7 | 194.9 | 194.7 | 194.8 | 194.7 | **194.8** (0.99x) | 194.7 | 194.6 | 194.6 | 191.7 |
| `Multi-Mod Engine` | N/A | N/A | 15.48 | 15.43 | 15.29 | 14.64 | 14.64 | **14.65** | 14.67 | 30.61 | 15.13 | 14.54 |
| `Unicode UTF-8` | 365.4 | 322.2 | 264.2 | 264.2 | 261.4 | 261.8 | 258.2 | **256.9** (1.42x) | 257.3 | 284.7 | 217.7 | 243.3 |
| `External Sort` | N/A | N/A | 169.5 | 169.3 | 154.5 | 150.2 | 150.6 | **150.3** | 149.6 | 274.6 | 135.7 | 140.4 |
| `DFA + StrMap` | N/A | N/A | N/A | N/A | N/A | N/A | 31.40 | **31.46** | 30.71 | 43.63 | 37.92 | 38.57 |
| `Mixed Alloc+Vec` | 27.17 | 34.78 | 24.00 | 23.88 | 15.18 | 11.17 | 11.21 | **11.22** (2.42x) | 12.07 | 11.24 | 13.56 | 19.26 |
| `Indirect Calls` | 100.6 | 100.5 | 100.2 | 100.2 | 99.61 | 99.60 | 99.60 | **99.60** (1.01x) | 96.23 | 116.2 | 96.17 | 99.70 |
| `Arena AST Eval` | 10.67 | 10.39 | 15.79 | 15.76 | 17.94 | 9.41 | 9.61 | **9.57** (1.12x) | 8.44 | 14.27 | 10.21 | 10.37 |
| `Realloc >4KB` | 260.0 | 160.2 | 10.33 | 10.19 | 10.30 | 9.08 | 9.12 | **9.11** (28.54x) | 8.37 | 14.44 | 10.17 | 10.33 |
| `Generic Monomorph` | N/A | N/A | 82.28 | 82.44 | 74.54 | 72.45 | 72.72 | **62.24** | 59.33 | 70.47 | 51.39 | 53.00 |
| `MT Parallel For` | 84.41 | 84.23 | 83.57 | 83.76 | 84.16 | 26.79 | 26.69 | **26.67** (3.17x) | 26.81 | 84.33 | 83.78 | 94.01 |
| `MT Channel 4P1C` | 995.4 | 1957 | 68.56 | 69.16 | 78.10 | 51.01 | 50.88 | **51.46** (19.34x) | 52.22 | 105.1 | 60.44 | 43.74 |
| `MT RWLock+MPMC` | 30.81 | 213.3 | 31.07 | 30.78 | 29.79 | 29.43 | 28.35 | **29.17** (1.06x) | 28.69 | 64.93 | 118.0 | 28.71 |
| `TCP Echo RTT` | 121.8 | 122.1 | 121.1 | 122.1 | 121.3 | 122.0 | 121.5 | **122.7** (0.99x) | 123.3 | 123.8 | 117.4 | 119.5 |
| `MT Parallel Radix` | N/A | 106.8 | 84.20 | 84.67 | 84.58 | 83.63 | 84.48 | **84.36** | 83.89 | 309.1 | 84.00 | 84.10 |

### Aggregate Speedup Summary (`v26.1.0.1` → `v26.3.1.0`)

- **Equal-category-weighted common-subset speedups (`v26.1.0.1` → `v26.3.1.0`)**:
  - `--memory=off` (`25/36` common subset): `3.04× faster` (`26.3.1.0` `36/36`: `0.859x`)
  - `--memory=fast` (`25/36` common subset, default): `3.24× faster` (`26.3.1.0` `36/36`: `0.854x`; `-O3 fast`: `0.853x`)
  - `--memory=strict` (`23/36` common subset): `11.82× faster` (`26.3.1.0` `36/36`: `1.195x`)
  - `--memory=provenance` (`23/36` common subset): `14.38× faster` (`26.3.1.0` `36/36`: `1.255x`)
- **Runtime verification overhead in `26.3.1.0` relative to `26.3.1.0 --memory=off` (36 workloads)**:
  - `--memory=fast`: `0.995x` geomean, `1.00x` median (max `1.13x` on `21_arena_ast_eval`)
  - `--memory=verified`: `1.303x` geomean, `1.19x` median (max `3.26x` on `33_mt_parallel_radix`)
  - `--memory=strict`: `1.387x` geomean, `1.20x` median (max `4.47x` on `30_slice_stencil_2d`)
  - `--memory=provenance`: `1.447x` geomean, `1.20x` median (max `4.46x` on `30_slice_stencil_2d`)

### Extended Toolchain, Scaling, Data-Race (`--memory=tsan`), and Startup Highlights (`26.3.0.0`)

Full tables are in [26.3.0.0_ryzen7700x_toolchain_report.md](../benchmarks/results/26.3.0.0_ryzen7700x_toolchain_report.md):

- **Self-hosting throughput (95 active `compiler/**/*.fsc` files out of 99 total, 92,968 LOC)**: `--check` completes in `301.2 ms` (`308.7K LOC/s`), `-O2 --memory=off` in `607.3 ms` (`153.1K LOC/s`), `-O2 --memory=fast` in `823.1 ms` (`113.0K LOC/s`, `2.83 MB` binary), `-O2 --memory=verified` in `1,004.9 ms` (`92.5K LOC/s`), and `-Oz --memory=fast` in `594.3 ms` (`156.4K LOC/s`, `2.33 MB`).
- **Multi-module & generics scaling (2K → 40K LOC)**: `40K LOC` (27 files) compiles in `92.0 ms` (`--check`), `123.8 ms` (`-O2 fast`, `311.5K LOC/s`), and `142.0 ms` (`-O2 strict`), with sub-linear empirical scaling exponents (`0.57`–`0.74`).
- **Optimization & code-size frontier (6 workloads vs `Clang -O2 = 1.00x`)**: `fs_O2_fast` reaches `0.91x` (`48.0 KB` mean binary, `16.9 ms` compile), `fs_O3_fast` `0.90x` (`48.0 KB`, `16.5 ms`), `fs_Os_fast` `1.34x` (`40.3 KB`), and `fs_Oz_off` `1.59x` (`14.7 KB` — smaller than `gcc -Oz` `16.7 KB` and `clang -Oz` `16.8 KB`).
- **Data-race detection (`--memory=tsan` / `--memory=full`)**:
  - `18_mt_channel_pipeline`: `fs_tsan` `44.5 ms` (`0.89x fs_fast`, `2.1 MB` RSS) and `fs_full` `201.8 ms` (`2.1 MB`) vs `gcc -fsanitize=thread` `1,170.7 ms` (`32.9 MB`) and `clang -fsanitize=thread` `1,074.7 ms` (`33.4 MB`).
  - `23_mt_rwlock_atomic`: `fs_tsan` `29.1 ms` (`1.01x fs_fast`, `2.2 MB` RSS) and `fs_full` `80.0 ms` (`2.2 MB`) vs `gcc_tsan` `409.3 ms` (`38.5 MB`) and `clang_tsan` `428.5 ms` (`36.2 MB`).
  - `17_mt_parallel_compute`: `fs_tsan` `102.3 ms` (`22.7 MB`) vs `clang_tsan` `85.7 ms` (`48.0 MB`).
  - `24_tcp_echo_latency`: `fs_tsan` `136.3 ms` (`1.01x fs_fast`, `2.4 MB`) vs `clang_tsan` `137.6 ms` (`31.0 MB`).
- **Cold process startup latency (200 sequential spawns, pinned core 0)**: `114.2 µs` (`-O2 off`, `5.3 KB`), `113.9 µs` (`-Oz off`, `4.0 KB`), `126.8 µs` (`-O2 fast`, `11.1 KB`), `127.5 µs` / `125.4 µs` (`-O2 verified`/`strict`, `22.4`/`35.5 KB`) vs `282.9 µs` (`clang -O2`), `283.8 µs` (`gcc -O2`), `395.9 µs` (`rust -O3`), `446.5 µs` (`v -prod`), and `493.7 µs` (`go`).

### Key Engineering Milestones Across Releases

1. **`v26.1.0.1` → `v26.1.2.2`**: Added static proof-carrying check elision, loop range-check hoisting, SIMD `mem_copy`/`mem_set`/`mem_cmp`, generational pool & allocator refinements, and `--memory=tsan`/`full`, cutting `--memory=off` from `2.58x` to `1.71x`, `strict` from `12.59x` to `8.38x`, and `provenance` from `19.14x` to `6.83x`.
2. **`v26.1.2.2` → `v26.1.3.2`**: Overhauled the verifier with BiBOP-native slab metadata, seqlock/lock-free read fast paths, and GPR-only slow trampolines; added dense `match` jump tables, native `Rol`/`Ror`, `f64x2` SLP, speculative loop versioning, bounded unrolling, density-weighted RA + memory-operand folding, 14-bin large-extent caching, 128B SIMD bulk memory ops, SoA `MapI64`, and cache-line-padded `Channel` — driving `off` to `1.04x`, `fast` to `1.08x`, `strict` to `1.79x` (`24/24`), and `provenance` to `1.85x` (`24/24`).
3. **`v26.1.3.2` → `v26.2.0.0`**: Completed the two-release syntax overhaul (strict typing, integer literal suffixes + single-pass adaptation, `*const u8` strings, inline contracts, `when` blocks, `@intrinsics`, polymorphic `@atomic_*`, `loop` & extended `for`, removal of legacy keywords) with zero runtime regression (`1.037x → 1.036x` `off`, `1.078x → 1.081x` `fast`, `1.787x → 1.784x` `strict`) and faster mean compile times (`23.3 ms → 22.4 ms`).
4. **`v26.2.0.0` → `v26.2.1.0`**: Added Phase 1.5/P2 inliners, SROA, DomTree GVN, self-TRE, unroll-and-jam, 4-lane SLP, x86-64/AArch64 SIMD lowering, 1-LEA jump tables, sparse Pentagon proofs, concurrency SCC analysis, closed-world CFI, demand runtime synthesis + call-graph DCE, PageMap slab allocator with OS-TLS `ThreadHeap`, SIMD SwissTable `MapI64`, 8-byte `Mutex`/`RWLock`, Vyukov MPMC `Channel`, `--memory=verified`, and modular compiler architecture (`compiler/ficshc.fsc`) — driving `fast` to `0.90x`, `off` to `0.91x`, `verified` to `0.99x`, `strict` to `1.02x` (with peak RSS down from `64.5 MB` to `38.4 MB`), `provenance` to `1.04x`, mean compile time down `20–24%`, cold startup down to `110–124 µs` (`4–11 KB` binaries), and self-hosting throughput up to `110.6K LOC/s` (`325.3K LOC/s` `--check`).
5. **`v26.2.1.0` → `v26.2.1.3`**: Added scalar unroll-and-jam, multi-use & leaf-reuse `f64x2` SLP with `unpckhpd`/`trn2` lane folding, loop-site single-caller inlining, Kind-11 LICM base-offset reassociation, Form-C switch-leaf shrink-wrapping, spilled load rematerialization, commutative spill-fold operand swap, adjacent-instruction XMM0 spill caching, `u8` `cmpb` load folding, 32-bit `BypassSlowDivision`, `u8x16.min` `str_len` + CPUID-gated ERMS `@rep_movsb`/`@rep_stosb`, and adaptive spin-mutex `Channel[T]` — bringing **every single category below `1.00x` Clang 23.1 `-O3`** (`0.80x` `fast`, `0.81x` `off`, `0.99x` `verified`, `1.03x` `strict`, `1.06x` `provenance`) and cutting `MT & Net` to `0.51x` (surpassing Go 1.27's `0.59x`).
6. **`v26.2.1.3` → `v26.3.0.0`**: Added SLF-friendly field-by-field aggregate copies and partial struct-literal zeroing, multi-def IR cleanup (dead definition removal, loop-entry vector hoisting, back-edge copy coalescing), independent outer-loop interleaving (`--interleave`), internal register aggregate passing (up to 64 bytes), long-NOP loop-header alignment, indexed-token/first-byte lexing, hash-indexed generic instances, archetype generic checking, single-base-pointer IR/RA passes, and stack-object/pointer-join/wrap-aware audit soundness hardening — driving `fast` to **`0.77x`** (`0.77x` `-O3 fast`), `off` to **`0.78x`**, `verified` to **`0.95x`**, `strict` to **`1.00x`**, and `provenance` to **`1.03x`**, cutting `19_chacha20_stream` by `42.6%` (`77.25 → 44.35 ms`, ahead of GCC `-O3`), `11_ecs_pool` by `19.6%` (`30.16 → 24.26 ms`, ahead of Clang and Rust), and `12_json_lex_parse` by `9.7%` (`12.93 → 11.67 ms`), while raising self-hosting throughput to `113.0K LOC/s` across 95 active compiler files (`93.0K` LOC) and lowering mean benchmark compile times across every tier.
7. **`v26.3.0.0` → `v26.3.1.0`**: Added constant function-pointer specialization (`fnptr-spec`), counted-loop counter preservation in local CSE + bounds-check hoisting (`iv + c` and stride-wide checks) + offset-load vectorization, multithreaded range-versioned loop retention after `thread_spawn`, byte-exact large-heap `strict` uninit tracking, and `M-12` bottom-tested loop soundness fix — improving 36-workload `-O2 --memory=fast` from `0.88x` to **`0.85x`** (`0.85x` `-O3 fast`), `strict` from `1.30x` to **`1.20x`**, and `provenance` from `1.35x` to **`1.25x`** while keeping all 6 domains `<= 1.00x` (`30_slice_stencil_2d` `-72.3%` `11.61 → 3.22 ms`, `33_mt_parallel_radix` `strict` `-61.7%` `807.15 → 309.15 ms`, `36_generic_monomorph` `-14.4%` `72.72 → 62.24 ms` / `strict` `-39.0%` `115.50 → 70.47 ms`).

## 5. Limitations, Threat-Model Differences, and Known Weaknesses

1. **Remaining performance gaps**:
   - `18_mt_channel_pipeline` (`strict`/`prov`): `FS fast` (`48.54 ms`, `0.76x`) beats C pthreads (`64.01 ms`) and `FS tsan` runs in `44.5 ms` (`24.2×` faster than Clang TSan's `1,074.7 ms`), while `strict` (`123.5 ms`) and `provenance` (`202.3 ms`, reflecting `26.3.0.0`'s stack-object address-store registration) incur per-op stack-object spatial checks on stack-allocated `Channel[T]` under MT mode (the `26.3.1.0` build used no MRU cache in multithreaded mode; later builds add a seqlock+epoch MT MRU cache), and Go's userspace-scheduled `chan` (`27.61 ms`) still leads on pure 4P1C channel throughput.
   - `07_lz77_codec` (`strict`/`prov`): `FS fast` (`17.85 ms`, `1.04x`) closely tracks Clang (`17.17 ms`), while `strict` (`30.34 ms`, `1.77x`) and `prov` (`27.21 ms`, `1.58x`) retain per-match bounds/provenance checks on variable-offset window lookups.
   - `09_graph_dijkstra`: `FS fast` (`30.51 ms`, `1.08x`) narrowed the gap vs Clang (`28.26 ms`) and `strict` (`44.89 ms`, `1.59x`) still trails on indirect graph heap/adjacency traversal (whereas `11_ecs_pool` now beats Clang and Rust at `24.26 ms`, `0.91x` in `fast` and `28.75 ms`, `1.08x` in `strict`).
   - `17_mt_parallel_compute` (`verified`/`strict`/`prov`): `FS fast` (`27.45 ms`, `0.32x`) and `FS off` (`27.68 ms`) benefit from 4-way scalar unroll-and-jam on the inner SplitMix64 loop, while `verified`/`strict`/`prov` (`88.2–89.0 ms`) stay scalar when `S_post` carries a `MemCheck`.
   - `19_chacha20_stream`: Closed in `26.3.0.0` — independent outer-loop interleaving (`--interleave`) and multi-def cleanup cut `FS fast`/`strict`/`prov` from `77.25 ms` to `43.82–44.52 ms` (`0.55x` Clang `-O3`), surpassing GCC `-O3` (`51.51 ms`), Clang `-O3` (`80.33 ms`), and Rust `-O3` (`82.29 ms`).
2. **Verification tiers and language safety models are not equivalent**:
   - FicshScript is a memory-verified systems language rather than a fully memory-safe language; each `--memory=*` tier checks a specific set of properties on top of unrestricted raw pointers, manual allocation, C FFI, and raw `asm`:
   - `--memory=fast` (default) enforces static allocation-flow/escape/resource/lock auditing plus runtime slice/array bounds, null dereferences, allocation-size overflows, double/invalid/interior/domain-mismatch frees, resource/lock protocol checks, deterministic zeroing of unproven `heap_alloc` calls, and exit leak detection—but does **not** catch heap UAF, raw-pointer heap/stack overflows, provenance escapes, or data races.
   - `--memory=verified` adds runtime spatial bounds and live-state checks on tracked heap and stack accesses via PageMap/BiBOP metadata (catching buffer overflows and UAF on *still-freed* slots), without quarantine, uninit-read, CFI, provenance, or data-race instrumentation. Because freed slots are not quarantined, dangling pointers dereferenced after slot reuse do not trap.
   - `--memory=strict` adds bounded quarantine (`SAN_QUARANTINE`: 64-slot small-slab FIFO + 16-entry `PROT_NONE` large/arena ring + `0xDD` poisoning), per-byte uninitialized heap-read tracking (`SAN_UNINIT`), and closed-world indirect-call CFI (`SAN_CFI`); `--memory=provenance` adds pointer-arithmetic provenance and forgery checks; `--memory=tsan` / `full` add dynamic FastTrack vector-clock data-race detection on observed thread interleavings (up to 64 active thread slots).
   - Safe Rust prevents spatial/temporal errors and data races statically at compile time via ownership/borrowing (with runtime slice bounds checks), at the cost of disallowing unrestricted raw-pointer aliasing outside `unsafe`.
   - Go and V rely on garbage collection (Boehm GC in V `-prod`) plus bounds checks. In `08_binary_trees`, Boehm GC skips per-node recursive `free()` calls, whereas manual-free C/Rust/FicshScript walk and free every node (with `26.2.1.0`'s OS-TLS `ThreadHeap`, FicshScript `fast` reaches `66.03 ms`, outpacing even Boehm GC's `102.3 ms`).
   - GCC/Clang `-fsanitize=address,undefined` catches heap/stack/global spatial/temporal errors and C UB via 1/8th shadow memory and quarantine (causing `506–507 MB` peak RSS here), but does not detect uninitialized reads (that requires MSan) or provenance escapes.
3. **Go and V SIMD parity in `01_simd_f32x4` and `02_simd_f32x8`**: Go and V do not expose portable 128/256-bit x86 SIMD intrinsics, so both run unrolled scalar loops on `01` and `02`. That lifts their Numeric category geomeans to `3.52x` (Go) and `5.13x` (V) and inflates their grand geomeans relative to their non-SIMD performance.
4. **Compile-time `<immintrin.h>` asymmetry**: In `02_simd_f32x8`, GCC (`194.3 ms` at `-O3`) and Clang (`113.2 ms`) parse tens of thousands of lines of `<immintrin.h>` headers, while `f32x8` is a built-in type in FicshScript (`9.0 ms` `off`, `15.5 ms` `fast`, `26.3 ms` `strict`). Excluding both explicit SIMD workloads (`01` and `02`), mean compile times across the remaining 22 sources are `71.7 ms` (`gcc -O2`), `77.7 ms` (`gcc -O3`), `55.0 ms` (`clang -O2`), `57.5 ms` (`clang -O3`), `109.2 ms` (`rust -O3`), `23.7 ms` (`go`), vs `11.5 ms` (`fs 26.3.0.0 off`), `17.7 ms` (`fs 26.3.0.0 fast`), `28.3 ms` (`fs 26.3.0.0 verified`), and `32.3 ms` (`fs 26.3.0.0 strict`).
5. **Binary size and Linux RSS batching**: `ficshc` embeds only demand-synthesized runtime helpers statically (`~11 KB` hello world in `fast`, `~35 KB` in `strict`). On Linux, `gcc -fsanitize=address` dynamically links `libasan.so` (`52 KB` mean binary) whereas `clang -fsanitize=address` links `libclang_rt.asan` statically (`3.28 MB` mean binary). Under Linux `SPLIT_RSS_COUNTING`, static zero-libc binaries that fault fewer than 64 pages (`256 KB`) report `ru_maxrss = 0`.
6. **`gcc -O2` vs `gcc -O3` on `03_matmul_f32`**: GCC keeps the `ikj` loop scalar at `-O2` and auto-vectorizes it at `-O3`, so tables and charts normalize against `clang -O3` and compare against `gcc -O3`.

## 6. Multithreading Scaling (`benchmarks/run_mt_benchmarks.sh`, `ficshc 26.2.1.0`)

Dedicated thread-scaling measurements from the same Ryzen 7 7700X (`-O2 --cpu=baseline`, `performance` governor, median of 5 trials after warmup; single-threaded pinned to core `0`, 1–8 threads pinned 1:1 to physical cores `0..7`, 16 threads unpinned SMT; workers synchronize on a `Barrier` around `2,000,000` alloc+free ops/thread):

| Threads | `parallel_for` Compute (`--memory=fast`) | Concurrent Allocator (`--memory=off`, 2M ops/T) | Concurrent Allocator + Verifier (`--memory=fast`, 2M ops/T) |
|---:|---:|---:|---:|
| 1 (pre-MT ST) | - | 7.24 ms (276.3 Mops/s) | 21.09 ms (94.8 Mops/s) |
| 1 (MT) | 112.33 ms (1.00x) | 18.27 ms (109.4 Mops/s, 1.00x) | 50.91 ms (39.2 Mops/s, 1.00x) |
| 2 | 61.20 ms (1.83x) | 18.63 ms (214.7 Mops/s, 1.96x) | 50.86 ms (78.6 Mops/s, 2.00x) |
| 4 | 30.98 ms (3.62x) | 18.79 ms (425.6 Mops/s, 3.89x) | 69.63 ms (114.8 Mops/s, 2.92x) |
| 8 | 15.16 ms (7.40x) | 19.12 ms (836.6 Mops/s, 7.64x) | 77.01 ms (207.7 Mops/s, 5.29x) |
| 16 (SMT, unpinned) | 7.73 ms (14.46x) | - | - |

In `26.2.1.0`, `std.mem`'s PageMap slab allocator and OS-TLS `ThreadHeap` with owner-only reclamation completely eliminated the prior 64-shard stack-hashing contention (`836.6 Mops/s` at 8 cores with `95%` scaling efficiency in `--memory=off`, and `207.7 Mops/s` / `5.29x` scaling in `--memory=fast`).

Cross-thread producer-alloc → `Channel[*u8]` → consumer-free (`100K` transfers/pair): `14.8 / 13.2 Mops/s` at 1 pair (2T), `12.8 / 12.3 Mops/s` at 2 pairs (4T), and `8.6 / 8.6 Mops/s` at 4 pairs (8T) (`off` / `fast`).

## GPU benchmarks

GPU measurements are separate from the 36-workload CPU geomean. On a Radeon RX 7800 XT with ROCr and Vulkan, run:

```bash
python3 benchmarks/run_gpu_benchmarks.py --ficshc ./build/ficshc --json-out=build/gpu-results.json
```

The [runner](../benchmarks/run_gpu_benchmarks.py) builds each workload at `-O2 --gpu-watchdog=50000000` for `amd:gfx1101`, `vulkan:1.4` and `vulkan:1.3` separately. `--quick` runs just SAXPY and cooperative matrix GEMM on `gfx1101` and Vulkan 1.4. The watchdog applies only to native code. Each program warms up, times synchronous launches with `os_clock_ns`, then downloads and checks output. Per-iteration time is elapsed host time divided by the timed iteration count. It includes launch and wait overhead, excluding compilation, initialization and the initial and final transfers.

| [Workload](../benchmarks/gpu/) | Input | Warmups / timed launches | Throughput numerator per launch |
|---|---|---|---|
| SAXPY | 8,388,608 floats per array | 3 / 20 | 12 bytes per element (two reads, one write) |
| Tiled SGEMM | 512 × 512 square matrices | 2 / 10 | `2 × M × N × K` floating-point operations |
| Cooperative matrix GEMM | 512 × 512 square matrices | 2 / 20 | `2 × M × N × K` floating-point operations |
| Reduction and histogram | 8,388,608 `u32` inputs | 2 / 16 | 4 bytes per input element |

The bandwidth figures count logical data, not physical memory-bus traffic. Record the device, driver, target, compiler revision, dimensions and timing method when comparing runs. The [original L4 results](attestations/rx7800xt_phase4_l4.json) and [later native SGEMM kernel timings](gpu.md#8-inspection-and-performance) use different protocols. The [NVIDIA retest](attestations/nvidia_vast_2026-12-12.json) establishes execution and correctness only.

## 7. Cross-Platform Verification Matrix

Automated CI (`.github/workflows/ci.yml` and `.github/workflows/release.yml`) runs native verification on `ubuntu-latest` (Linux x86-64), `windows-latest` (Windows Server x86-64), and `macos-latest` (Apple Silicon AArch64):

| Verification Area | Suite / Tool | Linux x86-64 | Windows x86-64 (`windows-latest`) | macOS ARM64 (`macos-latest`) |
|---|---|---:|---:|---:|
| Self-hosting fixpoint (`stage2 == stage3` SHA-256) | `./build.sh` / CI | Verified (`fast` & `off`) | Verified (3-way identical) | Verified (3-way identical) |
| Baseline ISA audit (no post-SSE3; no ARM64 LSE/`x18`/A53 errata on baseline ELF; no `x18` on Mach-O) | `run_all.sh`, `test_cross_targets.sh` | Verified (`objdump` + `llvm-objdump`) | Verified (`ficshc.exe`) | Cross-audited on Linux (`llvm-objdump`, `apple-m1` LSE allowed, no `x18`) |
| Core, ABI, generics, optimizer, auto-vec, diagnostics, stdlib | `test_core`, `test_abi_*`, `test_ir_opts`, `test_autovec`, `opt_multidef`, `opt_interleave_*`, `run_archetype.sh`, `run_name_resolution.sh`, `test_diagnostics.sh`, `test_std_*` | Verified (all 4 mem modes) | Verified (CI `.exe` bundle) | Verified (`test_std` all 6 modes, `test_autovec`, `test_ir_opts`, `test_ra_*`, `test_internal_abi`, `test_net`, + Rosetta x64) |
| Static auditor & runtime memory traps | `test_mem_audit.sh`, `test_mem_rt.sh`, `test_audit_scaling.sh`, `test_strict_check_cost.sh`, `trap_*.exe`, `trap_*_arm64` | Verified | Verified (`trap_*.exe`) | Verified (7 `trap_*_arm64` runtime traps) |
| 14-blindspot adversarial memory suite (5 oracles incl. audit-on) | `tests/mem_adversary/run_adversary.sh` | Verified (384/384) | Shared compiler/IR | Shared compiler/IR |
| Proof-soundness probes (one probe set per `PRF_*` proof kind; proofs on vs `--no-proof-elision`) | `tests/proof_soundness/run_proof_probes.py` | Verified (181 probes) | Shared compiler/IR | Shared compiler/IR |
| Tier-refinement oracle & wraparound-interval fuzzer | `tests/proof_soundness/tier_refinement.py`, `fuzz_audit_wrap.py` | Verified (7 tiers x 3 opt levels; 600 wrap seeds) | Shared compiler/IR | Shared compiler/IR |
| S1-S6 torture, 16T fault injection, differential fuzzer, opt adversary, strict dogfood, overhead gates | `tests/mem_stress/run_stress.sh` | Verified (S1-S6) | Shared compiler/IR | Shared compiler/IR |
| Red-Team PR suite (C11 diff, EMI, `ficshc_strict` chaos, C-ABI, QEMU ARM64, math ULP) & internal-cap boundary suite | `tests/run_tests.sh --tier=pr`, `tests/test_mem_boundaries.sh` | Verified | Shared compiler/IR | Shared compiler/IR |
| Atomic widths, MP, IRIW and `seq_cst` Store-Buffering litmus | `test_mt_litmus.fsc`, `tests/concurrency/test_atomics_and_iriw_litmus.fsc` | Verified (32/32) | Verified (`fast` & `off`) | Verified |
| 8-thread sync and allocator stress | `test_mt_stress.fsc` | Verified (all 6 modes) | Verified (all 6 modes) | Verified (all 6 modes) |
| Randomized allocator, 3-stage cross-thread frees, 1.5s soak | `test_mt_hardening.fsc` | Verified (all 4 modes) | Verified (all 4 modes) | Verified |
| Shared libraries (`--shared`) and `dlopen`/`dlsym` | `test_cross_targets.sh`, CI | Verified (`.so`, MT pthread) | N/A (PE `.exe` only) | Verified (`.dylib` + `codesign`) |
| Mach-O ad-hoc SHA-256 code signatures | `codesign --verify --strict` | Verified (Python checker) | N/A | Verified (ARM64 & x86-64) |
| `aarch64-linux` (64 KB) & `aarch64-android` (16 KB Bionic JNI `.so`) | `test_cross_targets.sh` | Verified (`readelf` + `llvm-objdump`) | N/A | N/A |
| `--single-threaded` lock omission | `run_all.sh` (`objdump -d`) | Verified (0 lock/xchg/pause) | Shared x64 backend | Shared IR/mem layer |

### Oracles that test the proof elision and the memory tiers

Three checkers in `tests/proof_soundness/` run in `run_all.sh` step 12, next to the adversarial suite and the elision-count goldens: `run_proof_probes.py`, `tier_refinement.py`, and `fuzz_audit_wrap.py` (600 wraparound-interval seeds checking wrapped index sums, counters, and narrow operands against `-O0`). Together they attack the static auditor's proofs (`PRF_*` bits stamped on IR instructions, which delete runtime checks) from multiple sides.

**Proof probes (`run_proof_probes.py`).** `tests/proof_soundness/probes/<KIND>/` holds small programs with one deliberate memory bug each, grouped across 18 directories by the proof kind they try to make wrong (`NONNULL`, `LIVE`, `INBOUNDS`, `SAME_OBJ`, `INIT`, `THREAD_LOCAL`, `NO_OVERFLOW`, `EXACT_BASE`, `LOCAL_LIFECYCLE`, `RES_BALANCED`, `CFI_KNOWN`, `ALLOC_FULL_INIT`, `UNALIASED_REALLOC`, `UNIQUE_FREE`, `REGION_LOCAL`, `CLOSED_OWNERSHIP`, `OVF_FEED`, and `OPT` for check combining and hoisting). Many probes join pointers to unlike objects, carry a pointer around a loop, or hide the bug behind a call, because a straight-line bug is caught by the auditor itself. Each probe is built twice per tier and optimization level named in its header, with the default flags and with `--no-proof-elision`, and each build ends as `STATIC` (the auditor rejected it), `TRAP` (exit 134) or `MISS` (anything else). A probe passes when both builds are `STATIC` or `TRAP`. The reference build trapping while the default build misses means a proof removed a check it should have kept (`PROOF-ESCAPE`). The reference build missing too means the probe does not exercise its check, or the reference build has a hole of its own (`PROBE-INVALID`). A probe with `// PROBE: XFAIL=<name>` is a known hole: the name is the planned fix, or `FINDING-Fn` for a hole found by the probes that has no fix yet (`FINDING-F6`, a size that wraps in a loop-carried sum or in a callee, is by design under `D1`: `NO_OVERFLOW/10` and `/11` check that the access past the wrapped block is still bounds-checked against the real size). An XFAIL probe must keep failing; when it stops, the run reports `XPASS` so the marker is removed with the fix. The header format is in the script's docstring.

**Tier-refinement oracle (`tier_refinement.py`).** The tiers differ only in which runtime checks run, so a program without a bug must behave the same in all of them: any two runs that do not trap must print the same output and exit with the same code, and a trap in a clean program is a false positive. The script builds every program of the corpus in all seven tiers (`--memory=off|fast|verified|strict|provenance|tsan|full`) at each requested `-O` level, runs them with stdin closed, and reports `TIER-DIVERGENCE` when two non-trapping runs differ. The corpus is the clean controls of `tests/mem_adversary`, `tests/mem_clean_corpus`, the `tests/` programs that need no input (`--full`) and the benchmark suite (`--bench`).

The comparison normalizes elapsed times, TCP latency percentiles and the timed soak's iteration count, retaining checksums and test results. A timeout fails the check (30 seconds per run, 300 seconds for `tsan` and `full` benchmarks). A program whose output still differs between two runs of the reference tier is skipped with a note. Known by-design differences are listed with their reason in `tier_refinement_xfail.txt`. `run_all.sh` uses `--full --bench --opts=-O0,-O2,-O3`; `--opts=-O0,-O1,-O2,-O3,-Os,-Oz` is the exhaustive form.

## Comparing compiler time and peak memory

On Linux x86-64, keep both binaries outside the temporary output directory and use the same checkout for both inputs.

```sh
python3 benchmarks/compare_frontend.py /path/to/baseline ./build/ficshc --cpu 4 > build/frontend.json 2> build/frontend.log
```

Choose an available logical CPU or omit `--cpu`. The script alternates compiler order, discards two warmups per compiler and records ten measured rounds by default. It runs a native `-O2` self-build, `--check` of the same compiler source, and compilation of the suite workloads. No result cache, debug data or semantic index is enabled. Suite time is the sum of compiler subprocess wall times in a round. Suite peak memory is the largest individual compiler RSS in that round, measured by `wait4`. The JSON includes samples, medians, binary hashes and any suite outputs that differ in `fast`, `verified` or `off`. Inspect differences separately from the timings. This comparison does not run the generated benchmarks.
