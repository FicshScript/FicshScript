# Benchmark Methodology and Verification Matrix

This document records how FicshScript benchmarks are run, the reference measurements from the x86-64 testbed, and the cross-platform verification scope.

## 1. Environment Recording

`benchmarks/run_mt_benchmarks.sh` and `benchmarks/run_benchmarks.sh` record:
- UTC timestamp, git commit SHA, and `ficshc --version`.
- Host OS/kernel (`uname -srm`), CPU model, physical vs logical core count (`lscpu -p=CPU,CORE`), and active frequency governor (`/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor`).
- Compiler flags (`-O2 --cpu=baseline` by default unless testing a specific `-O*` or `--cpu=*` tier).

Reference testbed for the recorded tables below:
- CPU: AMD Ryzen 7 7700X (8 physical cores / 16 logical CPUs, `performance` governor, ~5.57 GHz single-core / ~5.2 GHz all-core boost)
- OS: Linux 7.3.6-3-cachyos x86_64
- Comparison toolchains: `gcc 16.2.1`, `clang 23.1.5`, `V 0.5.2`

## 2. Measurement Protocol

1. Core pinning: single-threaded baselines pin to core 0 (`taskset -c 0`); 1-8 core scaling pins 1:1 to physical cores (`taskset -c 0,1,2,3,4,5,6,7`) so SMT siblings do not skew physical-core scaling; 16-thread SMT scaling runs unpinned.
2. Warmup and statistics: each benchmark runs a full warmup pass before timing, then executes 5 trials and reports the median (plus `min..max` spread for single-threaded baselines).
3. Steady-state concurrent timing: multithreaded allocator runs synchronize all workers on a `Barrier` before and after the timed loop (`2,000,000` alloc+free ops per thread) and route 1T..8T through the same worker entry path so thread creation cost is excluded.
4. Checksum verification: every workload computes and prints a deterministic checksum (`chk=...`) checked identical across compilers, optimization levels, and thread counts.

## 3. Single-Threaded and Compiler Benchmarks (`benchmarks/run_benchmarks.sh`)

### Runtime Comparison (median of 5 runs, lower is better)

| Workload | `ficshc -O2` (`fast`) | `ficshc -O3` (`fast`) | `ficshc -O2` (`off`) | `gcc -O2` / `-O3` | `clang -O2` / `-O3` | `v -prod` |
|---|---:|---:|---:|---:|---:|---:|
| A1. SIMD `f32x4` (204.8M floats, baseline SSE2) | 10.48 ms | 9.76 ms | 10.50 ms | 10.46 / 10.41 ms | 10.32 / 10.33 ms | 496.03 ms |
| A2. AVX2+FMA `f32x8` (204.8M floats, `x86-64-v3`) | 5.00 ms | 4.97 ms | 5.47 ms | - / 5.73 ms | - / 5.36 ms | - |
| B. Sieve (2M) + Quicksort (200K `i64`) | 10.81 ms | 10.52 ms | 10.74 ms | 10.01 / 10.46 ms | 10.76 / 11.39 ms | 28.65 ms |
| C1. 512x512 `f32` MatMul (`ikj`, SSE2 auto-vec) | 7.07 ms | 6.73 ms | 6.96 ms | 27.79 / 7.55 ms | 7.70 / 7.35 ms | 73.67 ms |
| C2. 512x512 `f32` MatMul (`ikj`, AVX2 auto-vec, `v3`) | 4.00 ms | 4.03 ms | - | - / 4.46 ms | - / 5.00 ms | - |
| D. FNV-1a + IEEE CRC32 (128 MB) | 201.90 ms | 201.47 ms | 201.44 ms | 201.35 / 201.96 ms | 206.07 / 205.38 ms | 253.81 ms |

Hardware PMU checks (`benchmarks/fsprof.fs`): `bench_simd_avx2` emits identical loop code at `-O2` and `-O3` (27.09M cycles, 5.23 IPC); `bench_matmul` SSE2 runs ~36.8M cycles at 6.41 IPC (`-O2`). Default `--memory=fast` adds 0.2%-1.6% across these compute workloads.

### Memory Verification Tier Overhead (`bench_mem_modes.fs`: 20K Heap Churn + 4M `Vec[i64]` Scan)

| Configuration | Heap Churn | 4M Slice Scan | Median Total | Relative to `off` |
|---|---:|---:|---:|---:|
| `ficshc -O2 --memory=off` | 0.137 ms | 0.471 ms | 0.642 ms | 1.00x |
| `ficshc -O2 --memory=fast` (default) | 0.177 ms | 0.405 ms | 0.717 ms | 1.12x |
| `ficshc -O2 --memory=strict` | 1.984 ms | 11.511 ms | 11.443 ms | 17.8x |
| `ficshc -O2 --memory=provenance` | 2.436 ms | 12.505 ms | 15.193 ms | 23.7x |
| Reference: `gcc -O2` / `clang -O2` / `v -prod` | 0.120 / 0.115 / 0.356 ms | 0.479 / 0.253 / 0.765 ms | 0.593 / 0.292 / 1.506 ms | - |

### Optimization Level Matrix (`bench_matmul.fs` and x86-64 Self-Compile Baseline)

Measured on the 16,343-LOC x86-64 compiler snapshot before the AArch64 and Mach-O backends were added:

| Level | `bench_matmul` (`baseline`, `fast`) | `bench_matmul` Size / IPC | Self-Compile | Peak RSS | `ficshc` Binary Size |
|---|---:|---:|---:|---:|---:|
| `-O0` | 157.99 ms | 15.0 KB / 5.07 IPC | 60.4 ms (271K LOC/s) | 71.9 MB | 593.3 KB |
| `-O1` | 57.80 ms | 15.0 KB / 5.76 IPC | 130.6 ms (125K LOC/s) | 77.8 MB | 478.6 KB |
| `-O2` (default) | 6.94 ms | 15.0 KB / 6.41 IPC | 254.8 ms (64.1K LOC/s) | 106.4 MB | 519.6 KB |
| `-O3` | 6.73 ms | 19.1 KB / 5.69 IPC | 296.7 ms (55.1K LOC/s) | 114.6 MB | 556.4 KB |
| `-Os` | 66.00 ms | 15.0 KB / 5.28 IPC | 167.9 ms (97.3K LOC/s) | 79.7 MB | 482.7 KB |
| `-Oz` | 55.85 ms | 12.3 KB / 6.01 IPC | 151.8 ms (108K LOC/s) | 77.3 MB | 446.6 KB (364.7 KB `off`) |

Single-file compile time across the benchmark kernels: `ficshc -O2` takes 6.4-9.9 ms vs 34-48 ms for `gcc -O2`, 43-54 ms for `clang -O2`, and ~2.8 s for `v -prod`. Output ELF64 sizes are 10.2 KB (`off`), 15.0 KB (`fast`), or 12.3 KB (`-Oz`) vs 16.3 KB (dynamic `gcc`/`clang`) and 247.5 KB (`v -prod`). The static memory auditor accounts for under 4 ms (< 2% of `-O2` self-compile time).

## 4. Multithreading Scaling (`benchmarks/run_mt_benchmarks.sh`)

### Single-Threaded Pre-MT Allocator Overhead (Pinned CPU 0, 2M ops, median of 5)

| Build Flags | Median | Throughput | Min .. Max | Relative to `--single-threaded` |
|---|---:|---:|---:|---:|
| `-O2 --single-threaded --memory=off` | 10.66 ms | 187.6 Mops/s | 10.46 .. 10.79 ms | 1.00x |
| `-O2 --memory=off` (MT-ready default) | 10.68 ms | 187.2 Mops/s | 10.67 .. 11.06 ms | 1.00x (+0.2%) |
| `-O2 --single-threaded --memory=fast` | 21.89 ms | 91.3 Mops/s | 21.23 .. 22.33 ms | 1.00x |
| `-O2 --memory=fast` (MT-ready default) | 30.56 ms | 65.4 Mops/s | 30.17 .. 30.71 ms | 1.40x (+39.6% on 100%-alloc churn; omitted by `--single-threaded`) |

### Physical-Core 1:1 Scaling (`taskset -c 0-7`, `-O2 --cpu=baseline`, median of 5)

| Threads | `parallel_for` Compute (`--memory=fast`) | Concurrent Allocator (`--memory=off`, 2M ops/T) | Concurrent Allocator + Verifier (`--memory=fast`, 2M ops/T) |
|---:|---:|---:|---:|
| 1 | 114.86 ms (1.00x, 100%) | 14.69 ms (136.1 Mops/s, 1.00x) | 33.74 ms (59.2 Mops/s, 1.00x) |
| 2 | 60.47 ms (1.89x, 94%) | 17.32 ms (231.0 Mops/s, 1.69x, 84%) | 35.38 ms (113.0 Mops/s, 1.90x, 95%) |
| 4 | 28.71 ms (4.00x, 100%) | 17.64 ms (453.4 Mops/s, 3.33x, 83%) | 35.31 ms (226.5 Mops/s, 3.82x, 95%) |
| 8 | 14.50 ms (7.92x, 99%) | 17.98 ms (889.8 Mops/s, 6.53x, 81%*) | 42.30 ms (378.2 Mops/s, 6.38x, 79%**) |
| 16 (SMT) | 7.88 ms (14.11x, 88%) | - | - |

\*On `--memory=off`, per-thread wall time stays nearly flat across 2, 4, and 8 cores (17.32 -> 17.64 -> 17.98 ms); the jump from 1T to 2T reflects Zen 4 single-core vs all-core boost clocks (~5.57 GHz vs ~5.2 GHz).
\*\*On `--memory=fast`, 8-core runs range from 378 to 467 Mops/s (6.38x-7.41x) depending on OS `mmap` placement across the 64 verifier shards.

Cross-thread producer-alloc -> `Channel[*u8]` -> consumer-free (100K transfers/pair): 1.3-1.5 Mops/s across 1, 2, and 4 pairs in both `--memory=off` and `--memory=fast`, bounded by the single shared channel mutex.

## 5. Cross-Platform Verification Matrix

Automated CI (`.github/workflows/ci.yml` and `.github/workflows/release.yml`) runs native verification on `ubuntu-latest` (Linux x86-64), `windows-latest` (Windows Server 2025 x86-64), and `macos-latest` (Apple Silicon AArch64):

| Verification Area | Suite / Tool | Linux x86-64 | Windows x86-64 (`windows-latest`) | macOS ARM64 (`macos-latest`) |
|---|---|---:|---:|---:|
| Self-hosting fixpoint (`stage2 == stage3` SHA-256) | `./build.sh` / CI | Verified (`fast` & `off`) | Verified (3-way identical) | Verified (3-way identical) |
| Baseline ISA audit (no post-SSE3; no ARM64 LSE/`x18`/A53 errata) | `run_all.sh`, `test_cross_targets.sh` | Verified | Verified (`ficshc.exe`) | Verified (`llvm-objdump`) |
| Core, ABI, generics, optimizer, auto-vec, stdlib | `test_core`, `test_abi_*`, `test_ir_opts`, `test_autovec`, `test_std_*` | Verified (all 4 mem modes) | Verified (9 `.exe` suites) | Verified (`test_autovec`, `test_std`) |
| Runtime memory traps (`oob`, `double-free`, `strict UAF`, `provenance`) | `test_mem_rt.sh`, `trap_*.exe` (exit 134) | Verified (15/15) | Verified (4/4) | - |
| Atomic widths, MP and `seq_cst` Store-Buffering litmus | `test_mt_litmus.fs` | Verified (32/32) | Verified (`fast` & `off`) | Verified |
| 8-thread sync and allocator stress | `test_mt_stress.fs` | Verified (all 4 modes) | Verified (all 4 modes) | Verified |
| Randomized allocator, 3-stage cross-thread frees, 1.5s soak | `test_mt_hardening.fs` | Verified (all 4 modes) | Verified (all 4 modes) | Verified |
| Shared libraries (`--shared`) and `dlopen`/`dlsym` | `test_cross_targets.sh`, CI | Verified (`.so`, MT pthread) | N/A (PE `.exe` only) | Verified (`.dylib` + `codesign`) |
| Mach-O ad-hoc SHA-256 code signatures | `codesign --verify --strict` | Verified (Python checker) | N/A | Verified (ARM64 & x86-64) |
| `aarch64-linux` (64 KB) & `aarch64-android` (16 KB Bionic JNI `.so`) | `test_cross_targets.sh` | Verified (`readelf` + `llvm-objdump`) | N/A | N/A |
| `--single-threaded` lock omission | `run_all.sh` (`objdump -d`) | Verified (0 lock/xchg/pause) | Shared x64 backend | Shared IR/mem layer |
