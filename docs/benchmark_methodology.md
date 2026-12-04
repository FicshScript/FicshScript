# Benchmark Methodology and Verification Matrix

This document describes how FicshScript benchmarks are executed, the recorded measurements on the x86-64 reference machine (including cross-version comparisons against `v26.1.0.1` and `v26.1.1.0` and native C comparisons against GCC and Clang), known caveats, and the cross-platform CI verification matrix.

![FicshScript 26.1.2.0 Cross-Version and Native C Benchmarks](../assets/benchmark_26_1_2_0.png)

Raw per-sample measurements (all 189 configurations, including individual trial timings, standard deviations, compile times, binary sizes, and output checksums) are checked into the repository:
- [benchmarks/results/26.1.2.0_ryzen7700x.json](../benchmarks/results/26.1.2.0_ryzen7700x.json)
- [benchmarks/results/26.1.2.0_ryzen7700x.csv](../benchmarks/results/26.1.2.0_ryzen7700x.csv)

## 1. Environment and Reproducibility

Reference testbed used for the recorded tables below:
- CPU: AMD Ryzen 7 7700X (8 physical cores / 16 logical CPUs, `performance` governor)
- OS: Linux `7.3.6-3-cachyos` (`x86_64`, `glibc 2.44`)
- Compilers:
  - `ficshc 26.1.0.1` (GitHub Release `v26.1.0.1`, SHA-256 verified, bundled `std/`)
  - `ficshc 26.1.1.0` (GitHub Release `v26.1.1.0`, SHA-256 verified, bundled `std/`)
  - `ficshc 26.1.2.0` (current tree built via `./build.sh --fetch`)
  - `gcc (GCC) 16.2.1 20261122`
  - `clang version 23.1.5`

To reproduce the cross-version suite and regenerate the figure from scratch:

```bash
./build.sh --fetch
python3 benchmarks/run_cross_version_bench.py \
    --prev-versions 26.1.0.1 26.1.1.0 \
    --current ./build/ficshc \
    --current-ver 26.1.2.0 \
    --out-prefix build/bench_cross/results
python3 benchmarks/plot_benchmarks.py \
    --input build/bench_cross/results.json \
    --output build/bench_cross/benchmark.png
```

Single-threaded quick suite and multithreading scaling suite:

```bash
./benchmarks/run_benchmarks.sh
./benchmarks/run_mt_benchmarks.sh
```

## 2. Measurement Protocol

1. **Identical benchmark sources across versions**: The six `.fsc` benchmark kernels (`bench_simd`, `bench_simd_avx2`, `bench_int`, `bench_matmul`, `bench_hash`, `bench_mem_modes`) have had no functional code changes since `v26.1.0.1` (only header comment formatting). Each historical release runs from its own extracted release directory so `import std.*` resolves against that release's own bundled `std/`.
2. **Warmup and interleaved rounds**: Every compiled binary executes one untimed warmup pass before measurement. Timed rounds interleave all configurations of a workload in round-robin order, alternating forward and reverse order on successive rounds to cancel thermal or boost-clock drift. Compute workloads run `n = 7` timed trials; sub-millisecond `bench_mem_modes` runs `n = 15` timed trials (except legacy >10 ms strict/provenance configs, `n = 7`). Medians are reported below; min, max, mean, stddev, and raw per-trial samples are recorded in the JSON/CSV files.
3. **Compile time and binary size**: Primary `-O2` configurations measure median wall-clock compile time over 5 invocations and record exact output ELF64 file size in bytes.
4. **Checksum verification**: Every workload prints a deterministic output checksum verified across all compilers, versions, optimization levels, and memory modes.
5. **Core pinning for multithreading (`benchmarks/run_mt_benchmarks.sh`)**: Single-threaded baselines pin to core 0 (`taskset -c 0`); 1-8 core scaling pins 1:1 to physical cores (`taskset -c 0-7`); 16-thread SMT scaling runs unpinned. Workers synchronize on a `Barrier` before and after the timed loop (`2,000,000` alloc+free ops/thread) so thread startup cost is excluded.

## 3. Cross-Version and Native C Comparison (`26.1.2.0`)

### Runtime Comparison (`-O2` and `-O3`, Median ms — Lower Is Faster)

| Workload | `26.1.0.1` `-O2 strict` | `26.1.1.0` `-O2 strict` | `26.1.2.0` `-O2 strict` | `26.1.2.0` `-O2 prov` | `26.1.2.0` `-O2 fast` | `26.1.2.0` `-O2 off` | `gcc -O2` / `-O3` | `clang -O2` / `-O3` | `gcc -O2 ASan` | `clang -O2 ASan` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| SIMD `f32x4` (SSE2, 204.8M ops) | 68.29 | 67.88 | **10.33** | 10.32 | 10.54 | 10.16 | 10.24 / 10.52 | 10.38 / 10.51 | 27.03 | 46.64 |
| SIMD `f32x8` (AVX2+FMA, `v3`) | 39.74 | 38.95 | **5.38** | 5.36 | 5.62 | 5.57 | 5.79 / 6.01 | 5.54 / 5.56 | 54.81 | 26.29 |
| Sieve (2M) + Quicksort (200K `i64`) | 19.44 | 18.76 | **16.26** | 17.82 | 10.92 | 10.97 | 10.47 / 10.10 | 10.91 / 11.26 | 13.12 | 12.26 |
| 512x512 `f32` MatMul (Baseline) | 220.31 | 218.73 | **7.28** | 8.61 | 7.17 | 6.85 | 27.51 / 7.84 | 7.68 / 7.76 | 101.94 | 38.00 |
| 512x512 `f32` MatMul (AVX2 `v3`) | 219.18 | 218.47 | **3.88** | 5.56 | 4.27 | 4.37 | 27.32 / 4.58 | 4.63 / 4.51 | 93.93 | 19.76 |
| FNV-1a + IEEE CRC32 (128 MB) | 219.17 | 220.11 | **195.69** | 193.37 | 195.37 | 194.91 | 192.34 / 193.04 | 197.51 / 198.21 | 194.03 | 192.85 |
| Alloc Churn (20K) + 4M Vec Scan | 11.67 | 12.59 | **0.407** | 0.418 | 0.385 | 0.381 | 0.595 / 0.594 | 0.366 / 0.368 | 4.829 | 4.044 |

7-workload geometric means for `ficshc 26.1.2.0 -O2 --memory=strict`:
- `8.51x` faster than `26.1.1.0 -O2 --memory=strict` (range `1.12x` on `bench_hash` to `56.29x` on `bench_matmul_v3`)
- `8.50x` faster than `26.1.0.1 -O2 --memory=strict`
- `5.07x` faster than `gcc 16.2.1 -O2 -fsanitize=address` (range `0.81x` on `bench_int` to `24.20x` on `bench_matmul_v3`)
- `3.31x` faster than `clang 23.1.5 -O2 -fsanitize=address` (range `0.75x` on `bench_int` to `9.94x` on `bench_mem_modes`)
- `1.06x` relative to `26.1.2.0 -O2 --memory=off` (`<= 1.07x` on 6 of 7 workloads; `1.48x` on `bench_int`)
- `0.96x` relative to unchecked `gcc -O3` and `1.03x` relative to unchecked `clang -O3` (`26.1.2.0 --memory=off` is `0.91x` of `gcc -O3` and `0.97x` of `clang -O3`)

### Memory Verification Tier Breakdown (`bench_mem_modes`: 20K Heap Churn + 4M `Vec[i64]` Scan)

| Configuration | Heap Churn | 4M Slice Scan | Median Total | Relative to `26.1.2.0 off` |
|---|---:|---:|---:|---:|
| `ficshc 26.1.1.0 -O2 --memory=off` | 0.123 ms | 0.532 ms | 0.659 ms | 1.73x |
| `ficshc 26.1.1.0 -O2 --memory=strict` | 2.648 ms | 9.870 ms | 12.587 ms | 33.04x |
| `ficshc 26.1.2.0 -O2 --memory=off` | 0.090 ms | 0.287 ms | 0.381 ms | 1.00x |
| `ficshc 26.1.2.0 -O2 --memory=fast` (default) | 0.086 ms | 0.299 ms | 0.385 ms | 1.01x |
| `ficshc 26.1.2.0 -O2 --memory=strict` | 0.094 ms | 0.314 ms | 0.407 ms | 1.07x |
| `ficshc 26.1.2.0 -O2 --memory=provenance` | 0.096 ms | 0.319 ms | 0.418 ms | 1.10x |
| `gcc 16.2.1 -O2` / `clang 23.1.5 -O2` | 0.115 / 0.115 ms | 0.480 / 0.251 ms | 0.595 / 0.366 ms | 1.56x / 0.96x |
| `gcc -O2 ASan` / `clang -O2 ASan` | 2.990 / 3.162 ms | 1.844 / 0.839 ms | 4.829 / 4.044 ms | 12.67x / 10.61x |

### Compile Speed and Binary Size (Mean Across 6 Distinct Benchmark Sources, `-O2`)

| Configuration | Mean Compile Time | Geomean Compile Time | Mean ELF64 Size |
|---|---:|---:|---:|
| `ficshc 26.1.0.1 -O2 --memory=off` / `strict` | 5.8 ms / 9.5 ms | 5.8 ms / 9.5 ms | 14.3 KB / 29.6 KB |
| `ficshc 26.1.1.0 -O2 --memory=off` / `strict` | 5.0 ms / 8.8 ms | 5.0 ms / 8.8 ms | 14.3 KB / 29.6 KB |
| `ficshc 26.1.2.0 -O2 --memory=off` | 8.2 ms | 8.2 ms | 14.6 KB |
| `ficshc 26.1.2.0 -O2 --memory=fast` | 13.4 ms | 13.4 ms | 32.4 KB |
| `ficshc 26.1.2.0 -O2 --memory=strict` | 27.0 ms | 27.0 ms | 63.5 KB |
| `gcc 16.2.1 -O2` | 61.3 ms | 47.2 ms | 15.9 KB |
| `clang 23.1.5 -O2` | 52.6 ms | 48.8 ms | 15.9 KB |
| `gcc 16.2.1 -O2 -fsanitize=address` | 78.4 ms | 66.0 ms | 16.9 KB (dynamic `libasan`) |
| `clang 23.1.5 -O2 -fsanitize=address` | 115.7 ms | 113.2 ms | 3,270.7 KB (static `libclang_rt`) |

Self-hosting compile time on the full 21-file `ficshc 26.1.2.0` compiler (`-O2 --memory=fast`): `~725 ms` (best of 3 via `--time-passes`).

## 4. Limitations, Threat-Model Differences, and Measurement Caveats

To keep these comparisons transparent, note the following differences between compilers and configurations:

1. **Random-access / branch-heavy workloads still pay runtime checks in `strict`**: On `bench_int` (Sieve of Eratosthenes + recursive Quicksort), `26.1.2.0 --memory=strict` takes `16.26 ms` vs `10.97 ms` (`off`, `+48%`), slower than `gcc -O2 ASan` (`13.12 ms`) and `clang -O2 ASan` (`12.26 ms`). Quicksort's data-dependent pivot swaps and Sieve's variable-stride inner loop (`j += p`) cannot be hoisted statically, so per-access runtime checks remain inside the hot loop.
2. **`--memory=strict` vs `-fsanitize=address` are different verification mechanisms**:
   - AddressSanitizer checks heap, stack, and global spatial/temporal memory errors via 1/8th shadow-memory poisoning and quarantine; it does **not** detect uninitialized reads (MemorySanitizer does) or cross-object pointer provenance escapes.
   - FicshScript `--memory=strict` combines compile-time static allocation/bounds proof elision, loop range-check hoisting (with 0-trip guards and speculative fallback versioning), and runtime checks for heap spatial/temporal bounds, uninitialized heap reads, double/invalid/interior frees, and leaks. `--memory=provenance` adds pointer-arithmetic provenance checks; `--memory=tsan` / `--memory=full` add dynamic data-race checking.
   - Where static proofs or hoisted range checks cover a loop (e.g., `bench_matmul`, `bench_simd`, `bench_hash`, `bench_mem_modes`), FicshScript avoids per-element checks; ASan instruments each load/store individually (unless LLVM/GCC elides specific checks).
3. **Why `gcc -O2` is slower on `bench_matmul`**: GCC enables aggressive tree auto-vectorization for the `ikj` matrix loop at `-O3` (`7.84 ms` baseline / `4.58 ms` `v3`), whereas at `-O2` it keeps scalar loops (`27.51 ms` / `27.32 ms`). `ficshc` and `clang` auto-vectorize this loop at `-O2`. Compare against `gcc -O3` for an apples-to-apples vectorized C baseline.
4. **Compile-time and binary-size asymmetries**:
   - `ficshc` includes direct ELF64 emission with no external assembler/linker and embeds its verifier statically (`~64 KB` in `strict`). On Linux, `gcc -fsanitize=address` dynamically links `libasan.so` (`~17 KB` executable), while `clang -fsanitize=address` links `libclang_rt.asan` statically (`~3.35 MB`).
   - On `bench_simd_avx2`, GCC (`189 ms`) and Clang (`107 ms`) parse `<immintrin.h>` (tens of thousands of lines of headers), whereas FicshScript provides `f32x8` as a built-in type. Excluding `bench_simd_avx2`, GCC `-O2` averages `35.8 ms` and Clang `-O2` averages `41.7 ms` vs `ficshc 26.1.2.0` `8.3 ms` (`off`), `13.4 ms` (`fast`), and `27.2 ms` (`strict`).
5. **Floating-point checksum formatting in `bench_simd`**: FicshScript prints `4228133.52` (`io_print_f64(..., 2)` truncates) while C prints `4228133.53` (`printf("%.2f")` rounds half-to-even) for identical IEEE-754 sums.
6. **Single-sample outlier in `v26.1.1.0` raw data**: One of the 7 trials of `fs_26.1.1.0_O2_strict` on `bench_simd_avx2` experienced an OS scheduling stall (`max=335.26 ms`, inflating `stddev` to `111.996 ms`); the reported median (`38.954 ms`) is unaffected and consistent with `-O3` (`39.511 ms`) and `v26.1.0.1` (`39.741 ms`).

## 5. Multithreading Scaling (`benchmarks/run_mt_benchmarks.sh`, `26.1.2.0`)

Measured on the same Ryzen 7 7700X (`-O2 --cpu=baseline`, `performance` governor, median of 5 trials after warmup):

### Physical-Core 1:1 Scaling (`taskset -c 0-7`)

| Threads | `parallel_for` Compute (`--memory=fast`) | Concurrent Allocator (`--memory=off`, 2M ops/T) | Concurrent Allocator + Verifier (`--memory=fast`, 2M ops/T) |
|---:|---:|---:|---:|
| 1 | 128.72 ms (1.00x) | 12.44 ms (160.7 Mops/s, 1.00x) | 34.51 ms (57.9 Mops/s, 1.00x) |
| 2 | 62.73 ms (2.05x) | 12.68 ms (315.3 Mops/s, 1.96x) | 34.86 ms (114.7 Mops/s, 1.98x) |
| 4 | 29.57 ms (4.35x) | 14.24 ms (561.9 Mops/s, 3.49x) | 35.60 ms (224.6 Mops/s, 3.87x) |
| 8 | 14.15 ms (9.09x) | 17.94 ms (891.9 Mops/s, 5.55x) | 52.16 ms (306.7 Mops/s, 5.29x) |
| 16 (SMT, unpinned) | 8.61 ms (15.14x) | - | - |

Cross-thread producer-alloc -> `Channel[*u8]` -> consumer-free (`100K` transfers/pair):
- 1 pair (2T): `5.0 Mops/s` (`off`) / `6.1 Mops/s` (`fast`)
- 2 pairs (4T): `4.2 Mops/s` (`off`) / `4.2 Mops/s` (`fast`)
- 4 pairs (8T): `4.2 Mops/s` (`off`) / `3.8 Mops/s` (`fast`)

## 6. Cross-Platform Verification Matrix

Automated CI (`.github/workflows/ci.yml` and `.github/workflows/release.yml`) runs native verification on `ubuntu-latest` (Linux x86-64), `windows-latest` (Windows Server x86-64), and `macos-latest` (Apple Silicon AArch64):

| Verification Area | Suite / Tool | Linux x86-64 | Windows x86-64 (`windows-latest`) | macOS ARM64 (`macos-latest`) |
|---|---|---:|---:|---:|
| Self-hosting fixpoint (`stage2 == stage3` SHA-256) | `./build.sh` / CI | Verified (`fast` & `off`) | Verified (3-way identical) | Verified (3-way identical) |
| Baseline ISA audit (no post-SSE3; no ARM64 LSE/`x18`/A53 errata) | `run_all.sh`, `test_cross_targets.sh` | Verified | Verified (`ficshc.exe`) | Verified (`llvm-objdump`) |
| Core, ABI, generics, optimizer, auto-vec, stdlib | `test_core`, `test_abi_*`, `test_ir_opts`, `test_autovec`, `test_std_*` | Verified (all 4 mem modes) | Verified (9 `.exe` suites) | Verified (`test_autovec`, `test_std`) |
| Static auditor & runtime memory traps | `test_mem_audit.sh` (48), `test_mem_rt.sh` (22), `trap_*.exe` | Verified (70/70) | Verified (4/4) | - |
| 14-blindspot adversarial memory suite (4 oracles) | `tests/mem_adversary/run_adversary.sh` | Verified (221/221) | Shared compiler/IR | Shared compiler/IR |
| S1-S6 torture, 16T fault injection, differential fuzzer, opt adversary, strict dogfood, overhead gates | `tests/mem_stress/run_stress.sh` | Verified (S1-S6) | Shared compiler/IR | Shared compiler/IR |
| Atomic widths, MP and `seq_cst` Store-Buffering litmus | `test_mt_litmus.fsc` | Verified (32/32) | Verified (`fast` & `off`) | Verified |
| 8-thread sync and allocator stress | `test_mt_stress.fsc` | Verified (all 6 modes) | Verified (all 4 modes) | Verified |
| Randomized allocator, 3-stage cross-thread frees, 1.5s soak | `test_mt_hardening.fsc` | Verified (all 4 modes) | Verified (all 4 modes) | Verified |
| Shared libraries (`--shared`) and `dlopen`/`dlsym` | `test_cross_targets.sh`, CI | Verified (`.so`, MT pthread) | N/A (PE `.exe` only) | Verified (`.dylib` + `codesign`) |
| Mach-O ad-hoc SHA-256 code signatures | `codesign --verify --strict` | Verified (Python checker) | N/A | Verified (ARM64 & x86-64) |
| `aarch64-linux` (64 KB) & `aarch64-android` (16 KB Bionic JNI `.so`) | `test_cross_targets.sh` | Verified (`readelf` + `llvm-objdump`) | N/A | N/A |
| `--single-threaded` lock omission | `run_all.sh` (`objdump -d`) | Verified (0 lock/xchg/pause) | Shared x64 backend | Shared IR/mem layer |
