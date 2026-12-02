# FicshScript Reproducible Benchmark & Pre-Release Verification Methodology

This document defines the exact, reproducible methodology for benchmarking FicshScript's compiler, memory verification runtime, and multithreading scaling, alongside the current pre-release verification matrix.

---

## 1. Testbed & Environment Recording

Every benchmark run executed via [benchmarks/run_mt_benchmarks.sh](../benchmarks/run_mt_benchmarks.sh) (or [benchmarks/run_benchmarks.sh](../benchmarks/run_benchmarks.sh)) records:
- UTC timestamp, git commit SHA, and `ficshc --version` output.
- Host OS/kernel (`uname -srm`), CPU model, physical core vs logical CPU counts (`lscpu -p=CPU,CORE`), and active frequency governor (`/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor`).
- Exact compiler flags (`-O2 --cpu=baseline` default unless testing a specific `-O*` or `--cpu=*` profile).

**Reference Testbed Used Below:**
- **CPU**: AMD Ryzen 7 7700X (8 physical cores / 16 logical CPUs, `performance` governor, boost up to 5.57 GHz single-core / ~5.2 GHz all-core)
- **OS / Kernel**: Linux 7.3.6-3-cachyos x86_64
- **Toolchain**: Self-hosted `ficshc 26.1.0.0` (final hex-zero bootstrapped release; `stage2 == stage3` SHA-256 verified)

---

## 2. Measurement Protocol

1. **Core Pinning (Physical 1:1 vs SMT)**:
   - Single-threaded baselines are pinned to a single physical core (`taskset -c 0`).
   - 1–8 core scaling runs are pinned to one logical CPU per distinct physical core (`taskset -c 0,1,2,3,4,5,6,7`) so Linux scheduling onto SMT siblings never distorts physical-core efficiency.
   - 16-thread SMT scaling is run unpinned across all logical CPUs.
2. **Warmup & Trial Statistics**:
   - Every workload executes a full-size warmup pass before timing (warming allocator slabs, instruction caches, and CPU boost clocks).
   - Every timed measurement runs **5 independent trials** and reports the **median** (plus `min` and `max` spread for single-threaded baselines).
3. **Steady-State Concurrent Timing**:
   - Multi-threaded allocator benchmarks synchronize all workers on a `Barrier` before `t0 = os_clock_ns()` and after completion, measuring true steady-state concurrency (`2,000,000` alloc+free ops per thread) rather than OS `pthread_create` startup latency.
   - All thread counts (`1, 2, 4, 8`) execute through the same worker thread entry path so 1T vs NT comparisons are strictly apples-to-apples.
4. **Dead-Code Elimination Prevention**:
   - Every kernel computes and prints a deterministic output checksum (`chk=...`) verified identical across thread counts and compiler modes.

---

## 3. Recorded Multithreading Results (`./benchmarks/run_mt_benchmarks.sh`)

### 3.1 Single-Threaded Pre-MT Allocator Overhead (Pinned CPU 0, 2M ops, median of 5)

| Build Flags | Median Time | Throughput | Min .. Max | Relative to `--single-threaded` |
|---|---:|---:|---:|---:|
| `-O2 --single-threaded --memory=off` | 10.66 ms | 187.6 Mops/s | 10.46 .. 10.79 ms | 1.00× |
| `-O2 --memory=off` *(MT-ready default)* | 10.68 ms | 187.2 Mops/s | 10.67 .. 11.06 ms | 1.00× (+0.2%) |
| `-O2 --single-threaded --memory=fast` | 21.89 ms | 91.3 Mops/s | 21.23 .. 22.33 ms | 1.00× |
| `-O2 --memory=fast` *(MT-ready default)* | 30.56 ms | 65.4 Mops/s | 30.17 .. 30.71 ms | 1.40× (+39.6% on 100%-alloc churn; eliminated by `--single-threaded`) |

### 3.2 Physical-Core 1:1 Scaling (`taskset -c 0-7`, `-O2 --cpu=baseline`, median of 5)

| Threads | `parallel_for` Compute (`--memory=fast`) | Concurrent Allocator (`--memory=off`, 2M ops/T) | Concurrent Allocator + Verifier (`--memory=fast`, 2M ops/T) |
|---:|---:|---:|---:|
| **1** | 114.86 ms (`1.00×`, 100% eff) | 14.69 ms (`136.1 Mops/s`, `1.00×`) | 33.74 ms (`59.2 Mops/s`, `1.00×`) |
| **2** | 60.47 ms (`1.89×`, 94% eff) | 17.32 ms (`231.0 Mops/s`, `1.69×`, 84% eff) | 35.38 ms (`113.0 Mops/s`, `1.90×`, 95% eff) |
| **4** | 28.71 ms (`4.00×`, 100% eff) | 17.64 ms (`453.4 Mops/s`, `3.33×`, 83% eff) | 35.31 ms (`226.5 Mops/s`, `3.82×`, 95% eff) |
| **8** | 14.50 ms (`7.92×`, **99% eff**) | 17.98 ms (**`889.8 Mops/s`**, `6.53×`, 81% eff\*) | 42.30 ms (**`378.2 Mops/s`**, `6.38×`, 79% eff\*\*) |
| **16** *(unpinned SMT)* | 7.88 ms (**`14.11×`**, 88% of 16T) | — | — |

*\*On `--memory=off`, per-thread elapsed time stays flat from 2→4→8 cores (`17.32 -> 17.64 -> 17.98 ms`, 96% incremental scaling across 2–8 cores); the 1T→2T step reflects Zen 4 single-core vs multi-core boost frequency (~5.57 GHz vs ~5.2 GHz).*
*\*\*On `--memory=fast`, 8-core runs range between `378` and `467 Mops/s` (`6.38×`–`7.41×`, 79%–92% efficiency) depending on OS `mmap` slab placement across the 64 verifier shards.*

### 3.3 Cross-Thread Producer-Alloc → Channel → Consumer-Free (100K transfers/pair)
- Single shared bounded `Channel[*u8]`: `1.3–1.5 Mops/s` across 1, 2, and 4 producer/consumer pairs (`--memory=off` and `--memory=fast`), bounded by shared channel mutex contention as expected for a single MPMC channel.

---

## 4. Stability & Platform Verification Matrix

| Verification Area | Suite / Command | Linux x86-64 | Win64 PE32+ (Wine) | Native Windows Server 2025 CI (`windows-latest`) |
|---|---|---:|---:|---:|
| Hex-zero bootstrap (`stage2 == stage3` SHA-256, `fast` & `off`) | `./tests/run_all.sh` | **Verified** | N/A | N/A *(Linux bootstrap host)* |
| Native Windows compiler self-hosting (`Linux->Win64 == s2 == s3` SHA-256) | `ficshc.exe` | N/A | **Verified (3-way identical)** | **Verified (3-way identical, 464 ms)** |
| 2008+ baseline ISA purity (zero post-SSE3 insns) | `./tests/run_all.sh` + `build_win64_suite.sh` | **Verified** | **Verified** | **Verified (`ficshc.exe` audited)** |
| Core, Phase 1 ABI, Stdlib (`fast`/`strict`/`provenance`/`off`/`-O3`/`-Oz`) | `test_win64`, `test_phase1_win64`, `test_std_win64` | **Verified (82/82 × 4)** | **Verified** | **Verified (9/9 `.exe` suites)** |
| Runtime memory traps (`oob`, `double-free`, `strict UAF`, `provenance`) | `trap_*.exe` (exit `134` + stderr) | **Verified (15/15)** | **Verified (4/4)** | **Verified (4/4)** |
| Atomic widths (`8/16/32/64` + `*T`), MP & `seq_cst` Store-Buffering litmus | `tests/test_mt_litmus.fs` | **Verified (32/32)** | **Verified (32/32)** | **Verified (32/32, `fast` & `off`)** |
| 8-thread sync & allocator stress (all 4 `--memory=*` modes) | `tests/test_mt_stress.fs` | **Verified (all 4 modes)** | **Verified (`fast`, `strict`)** | **Verified (all 4 modes, 33/33)** |
| Randomized allocator (0B..98KB + realloc), 3-stage cross-thread alloc/realloc/free, 1.5s mixed soak | `tests/test_mt_hardening.fs` | **Verified (all 4 modes, ~12 MB Peak RSS)** | **Verified (`fast`, `strict`)** | **Verified (all 4 modes, 19/19)** |
| Native Windows MT scaling (`bench_mt_fast.exe`, AMD EPYC 9V45 2C/4T) | `bench_mt_fast.exe` | **Verified (8C Ryzen 7 7700X)** | **Verified** | **Verified (`1.99×` 2C / `3.03×` 4T compute; `102.9 Mops/s` alloc)** |
| 10-second sustained 12-thread concurrent soak (`--memory=fast`) | `tests/test_mt_hardening.fs` (`10s`) | **Verified (12.33M iters, flat 12.2 MB Peak RSS)** | — | — *(1.5s soak runs on every CI push)* |
| `--single-threaded` lock elimination (`objdump -d` audit) | `./tests/run_all.sh` | **Verified (0 lock/xchg/pause)** | Shared x64 backend | Shared x64 backend |

> **Verification Transparency**: Native Windows results above were executed automatically on GitHub Actions `windows-latest` (**Microsoft Windows Server 2025 Datacenter 10.0.26100**, AMD EPYC 9V45 2 physical cores / 4 logical CPUs) in [.github/workflows/ci.yml](../.github/workflows/ci.yml). Physical-core 8-core scaling numbers in Section 3 were measured on bare-metal Linux (AMD Ryzen 7 7700X 8C/16T).
