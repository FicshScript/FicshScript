<p align="center">
  <img src="assets/logo.svg" alt="FicshScript Logo" width="128" height="128" />
</p>

<h1 align="center">FicshScript</h1>

<p align="center">
  <a href="https://github.com/FicshScript/FicshScript/actions/workflows/ci.yml">
    <img src="https://github.com/FicshScript/FicshScript/actions/workflows/ci.yml/badge.svg" alt="FicshScript Clean-Room CI (Linux + Native Windows)" />
  </a>
  <a href="LICENSE.md">
    <img src="https://img.shields.io/badge/license-FSPL--1.0-0284C7" alt="License: FSPL-1.0" />
  </a>
</p>

> **Release: FicshScript 26.1.0.1** — Official first self-compiled release under the `YY.MAJOR.MINOR.PATCH` versioning schema, compiled directly from the final hex-zero bootstrapped release [`v26.1.0.0`](https://github.com/FicshScript/FicshScript/releases/tag/v26.1.0.0) via `./build.sh` with a bit-for-bit `stage2 == stage3` SHA-256 fixpoint across Linux, Windows, and macOS Apple Silicon.

A standalone, general-purpose, low-level native systems programming language with **zero** GCC, Clang, LLVM, V, NASM, `as`, `ld`, Python, or external compilers/linkers anywhere in the toolchain build.

Compiles directly to **native x86-64 and AArch64 machine code** across **Linux ELF64** (`x86_64-linux` & `aarch64-linux`, static/PIE & `--shared` `.so`), **Windows PE32+** (`x86_64-windows` + `ficshc.exe`), **macOS Mach-O 64-bit** (`aarch64-macos` Apple Silicon & `x86_64-macos` with built-in SHA-256 ad-hoc code signing and `--shared` `.dylib`), and **Android ARMv8-A** (`aarch64-android`, 16 KB page aligned PIE & JNI `.so`)!

## Versioning & Bootstrap Policy

FicshScript uses a 4-part calendar-anchored version schema **`YY.MAJOR.MINOR.PATCH`**:
- **`YY`** — 2-digit release year (`26` = 2026)
- **`MAJOR`** — major version indicator
- **`MINOR`** — minor version / feature release
- **`PATCH`** — fixes and small changes (e.g., `26.1.1.1`)

**`26.1.0.0` is the final from-scratch hex-zero bootstrapped release.** Every release starting with `26.1.0.1` compiles directly from the previous versioned `ficshc` release (pinned in `PREV_RELEASE`) via `./build.sh`, proving bit-for-bit `stage2 == stage3` self-hosting fixpoint without carrying forward `stage1/fs1` seed constraints. Anyone who wants to rebuild the entire chain from raw 252-byte hex bytes can check out tag `v26.1.0.0`, run `./bootstrap.sh`, and compile forward release-by-release using `./build.sh`.

## Quick Start

**Prebuilt binaries:** Download the archive for your platform from [Releases](https://github.com/FicshScript/FicshScript/releases), extract, and run `./ficshc my_app.fs -o my_app` (Linux/macOS) or `.\ficshc.exe my_app.fs -o my_app.exe` (Windows) — `std/` is resolved automatically next to the compiler binary.

**Building from source:**

```bash
# 1a. Fetch the SHA-256-verified previous release (v26.1.0.0) and self-host stage2 == stage3
./build.sh --fetch

# 1b. Or build using a local previous ficshc binary (including one bootstrapped from tag v26.1.0.0)
./build.sh /path/to/ficshc-26.1.0.0

# 2. Run the full 11-step clean-room regression & cross-target audit suite
./tests/run_all.sh

# 3. Compile a native binary (default: -O2 --cpu=baseline --memory=fast)
./build/ficshc my_app.fs -o my_app

# 4. Cross-compile for Windows, macOS (Apple Silicon / Intel), Linux ARM64, or Android ARMv8-A
./build/ficshc --target=x86_64-windows -O2 my_app.fs -o my_app.exe
./build/ficshc --target=aarch64-macos --cpu=apple-m1 -O2 my_app.fs -o my_app_mac
./build/ficshc --target=aarch64-android --shared -O2 lib.fs -o libmy_jni.so

# 5. Build native Windows & macOS CI verification bundles
./tests/build_win64_suite.sh build/win64_ci
./tests/build_macos_suite.sh build/macos_ci
```

## Documentation

| Guide | What It Covers |
|---|---|
| **[Getting Started & Language Guide](docs/getting_started.md)** | Zero-to-running tutorial: Hello World, types, structs/slices/generics, `defer`, memory management, C FFI, SIMD, inline `asm`, multithreading, and Windows cross-compilation |
| **[Standard Library Reference](docs/stdlib.md)** | Complete API reference for all 9 zero-libc `std/` modules (`os`, `io`, `fmt`, `mem`, `collections`, `math`, `sync`, `net`, `testing`) |
| **[Compiler CLI, Memory Safety & Optimization](docs/cli_and_memory.md)** | Build recipes, `@alloc`/`@free`/`@consume`/`@realloc` annotations, `--memory=fast\|strict\|provenance\|off`, `--cpu=*`, `--opt-report`, and `gdb`/`objdump` debugging |
| **[Language Specification](docs/spec.md)** | Concise formal spec of the type system, Linux/Win64 dual ABI, 2008+ CPU profile contract, and compiler architecture |
| **[Concurrency Specification](docs/concurrency.md)** | Formal atomic IR memory model, ordering rules, lock-free/OS sync primitives, and external-thread FFI rules |
| **[Benchmark Methodology](docs/benchmark_methodology.md)** | Reproducible hardware/OS benchmark setup, pinning methodology, and verification scope |

## Repository Layout

| Path | Contents |
|---|---|
| `compiler/` | Self-hosted optimizing FicshScript compiler (`ficshc`, x86-64 + AArch64 backends, ELF64/PE32+/Mach-O 64-bit emitters, and Linux/Windows/macOS host shims) |
| `std/` | Cross-platform standard library (`os`, `mem`, `collections`, `fmt`, `io`, `math`, `sync`, `net`, `testing`) |
| `tests/` | 11-step clean-room regression suite (`run_all.sh`), static/runtime memory tests, MT litmus/stress/hardening, cross-target audit (`test_cross_targets.sh`), Win64/macOS bundle builders, and fuzzer |
| `scripts/` | Multi-platform release packager ([package_release.sh](scripts/package_release.sh)) |
| `build.sh` / `PREV_RELEASE` | Previous-release self-hosting compiler builder (SHA-256 verified `--fetch` + `stage2 == stage3` fixpoint) |
| `benchmarks/` | Cross-toolchain benchmarks vs GCC/Clang/V (`run_benchmarks.sh`), PMU profiler (`fsprof.fs`), and reproducible MT scaling suite (`run_mt_benchmarks.sh`) |
| `docs/` | Developer guides ([getting_started.md](docs/getting_started.md), [stdlib.md](docs/stdlib.md), [cli_and_memory.md](docs/cli_and_memory.md)) and formal specs ([spec.md](docs/spec.md), [concurrency.md](docs/concurrency.md), [benchmark_methodology.md](docs/benchmark_methodology.md)) |
| `assets/` | FicshScript logo vector ([logo.svg](assets/logo.svg)), transparent PNGs (`16`–`1024 px`), and `favicon.ico` |
| `.github/` | Automated clean-room Linux + native Windows + native macOS Apple Silicon CI ([ci.yml](.github/workflows/ci.yml)), multi-platform release pipeline ([release.yml](.github/workflows/release.yml)), and PR CLA template |
| `LICENSE.md` / `CLA.md` / `CONTRIBUTING.md` | FicshScript Public License v1.0 ([LICENSE.md](LICENSE.md)), Contributor License Agreement ([CLA.md](CLA.md)), and contributor guide ([CONTRIBUTING.md](CONTRIBUTING.md)) |

## Rebuilding Completely From Scratch (Hex-Zero Provenance)

FicshScript [`v26.1.0.0`](https://github.com/FicshScript/FicshScript/releases/tag/v26.1.0.0) preserves the complete auditable hex-zero purity tower (`stage0/hex0.hex0` 252 B -> `hex1` -> `m0` -> `stage1/fs1` -> `ficshc_s1` -> bit-for-bit identical `ficshc_s2 == ficshc_s3`) with zero external compilers, assemblers, or linkers:

```bash
# Optional full audit from raw 252-byte hex0 machine code up to the latest release:
git checkout v26.1.0.0 && ./bootstrap.sh && cp build/ficshc /tmp/ficshc-26.1.0.0
git checkout main && ./build.sh /tmp/ficshc-26.1.0.0
```

## Core Features (26.1.0.1)

- **Unrestricted C-style mechanical control**: Raw `*T` / `*const T` / `*noalias T` pointers with arbitrary aliasing, `@packed`, `@align(N)`, `@inline(always|never)`, `sizeof`/`alignof`/`offsetof`, `defer`, `syscall(...)`, and inline `asm { ... }`.
- **Modern systems ergonomics**: Parametric generics (`struct Vec[T]`, `fn swap[T]`), `match`, `for i in a..b`, slices `[]T`, `@cfg(...)` / `comptime if`, qualified `import a.b as alias`, pure-integer IEEE-754 constant folding, variadic C FFI (`...`).
- **Optimizing Native x86-64 Compiler (`-O0` / `-O1` / `-O2` / `-O3` / `-Os` / `-Oz`)**:
  - Architecture-independent SSA-style IR with `mem2reg`, constant folding, CSE, copy propagation, DCE, cost-aware function inlining, branchless if-conversion (`Select` -> `cmovcc`), memory-header loop inversion, guarded-preheader LICM, exact 64-bit constant division/modulo lowering (power-of-2 & Granlund-Montgomery), SIB displacement folding, intra-block dead-source 2-address coalescing, and width/pressure-aware bounded loop unrolling (`SLt` & `SLe`).
  - **Lightweight Automatic Vectorization**: Recognizes counted unit-stride `f32`/`f64`/`i32` loops and exact 2's-complement `i64`/`u64`/`i32`/`u32` sum reductions, emits SSE2 (`baseline`/`x86-64-v2`) or AVX2 (`x86-64-v3`/`native`) vector loops with streamlined 2-branch runtime pointer-aliasing guards and scalar remainder loops while preserving strict IEEE-754 semantics by default (FMA fusion opt-in via `--fast-math`).
  - **Loop-Weighted Linear-Scan Register Allocation**: Loop-depth-weighted spill priority, caller-saved leaf parameter allocation, 2-address coalescing preferences, direct register-to-register casts and call argument placement, multi-byte baseline NOP 32-byte loop alignment, and deduplicated cold out-of-line trap stubs.
  - **Compiler Introspection**: `--dump-ir[=pre|post|all]`, `--dump-asm`, `--time-passes`, and `--opt-report`.
- **2008+ CPU Profile Contract** (capability-based, never date-based):
  - `--cpu=baseline` *(default)*: x86-64 + SSE + SSE2 + SSE3 only (verified zero SSE4.1/4.2/POPCNT/BMI/AVX/FMA instructions in baseline binaries and the compiler host).
  - `--cpu=x86-64-v2`: + SSSE3, SSE4.1, SSE4.2, POPCNT, CMPXCHG16B, LAHF/SAHF.
  - `--cpu=x86-64-v3`: + AVX, AVX2 (`f32x8`, `i32x8`), FMA3 (`vfmadd231ps`/`vfmadd213ps`), BMI1/2, LZCNT, MOVBE, F16C.
  - `--cpu=native`: Host `CPUID` + OS `OSXSAVE`/`XGETBV(0)` verification.
  - `--cpu=x86-64-v4` / AVX-512: Reserved for future development.
- **Non-Rust Memory Verification (default ON even at `-O2` / `-O3`, orthogonal to `-O*` and `--cpu=*`)**:
  - **Static CFG Allocation-Flow Auditor**: Tracks `@alloc`, `@free(i)`, `@consume(i)`, `@realloc(i)` with intra-function aliasing and null-guard path refinement. Rejects *definite* leaks, double-frees, UAFs, and stack-address escapes; warns on branch-ambiguous paths (bypass: `--no-mem-audit`).
  - **Tiered Runtime Verification**: `--memory=fast` *(default: slice bounds, null deref, 1-cache-line AoS O(1) double/invalid-free, exit leak report — with CFG must-dominance non-null elimination, 0-trip-guarded loop hoisting, and cold trap stubs delivering **0%–2% overhead** on compute workloads)*, `--memory=strict` *(compiler-emitted `MemCheck` with contiguous check combining + MRU live-block cache + `[min,max)` FFI bypass + `0xDD` poison/quarantine UAF & overflow)*, `--memory=provenance` *(spatial+temporal pointer-arithmetic provenance)*, and `--memory=off` *(explicit zero-overhead bare-metal opt-out)*.
- **First-Class C-Like Multithreading** ([docs/concurrency.md](docs/concurrency.md)):
  - **Compiler Atomics**: Architecture-independent atomic IR (`AtomicLoad`, `AtomicStore`, `AtomicXchg`, `AtomicCas`, `AtomicFetchAdd/Sub/And/Or/Xor`, `AtomicFence`) across naturally aligned 8/16/32/64-bit ints, `bool`, and typed `*T` pointers, defaulting to `seq_cst` with explicit `relaxed`/`acquire`/`release`/`acq_rel`/`seq_cst` ordering validation and minimal 2008+ baseline x86-64 TSO lowering (future ARM64/RISC-V ready).
  - **Standard Library (`std/sync.fs`)**: Native OS threads (`Thread`, zero-alloc typed `thread_spawn[T]`, `thread_spawn_raw`, `thread_join`, `thread_detach`, `cpu_count`, `thread_id`, `thread_yield`), zero-init sync primitives (`Atomic*`, `AtomicPtr[T]`, `SpinLock`, `Mutex`, `RWLock`, `CondVar`, `Semaphore`, `Barrier`, `Once` via Linux direct kernel `futex` and Windows `SRWLOCK`/`CONDITION_VARIABLE`), bounded generic `Channel[T]`, explicit `ThreadPool`, and lock-free chunk-claiming `parallel_for` — zero mandatory scheduler, GC, borrow checker, or hidden background threads.
  - **Thread-Safe Sharded Allocator & Growable Verifier**: 64 128-byte-aligned thread-stack-sharded heap arenas in `std/mem.fs` and 64 128-byte-aligned slab-sharded dynamically growable `--memory=fast` tables (plus thread-safe growable `strict`/`provenance`), with explicit `mem_enable_mt()` for external/FFI threads and `--single-threaded` to compile out all locking instructions.
- **Cross-Platform Zero-Libc `std/`**: `std/os`, `std/mem` (64-shard 22-class O(1) `@alloc`/`@free`/`@realloc` slab heap, `Arena`, generational `Pool[T]` + `Handle[T]`), `std/collections` (`Vec[T]`, `RingBuf[T]`, `MapI64[V]`), `std/fmt` (`StrBuf`, `fmt_parse_i64`), `std/io`, `std/math`, `std/sync`, `std/net` (TCP sockets), `std/testing`.

## Measured Benchmarks vs GCC 16, Clang 23, and V 0.5.2

All benchmarks (`./benchmarks/run_benchmarks.sh`) run identical algorithms with identical verified checksums (median of 5 runs) on an **AMD Ryzen 7 7700X**, comparing `ficshc 1.0.0` (with **default `--memory=fast` verification enabled**) against `gcc 16.2.1`, `clang 23.1.5`, and `V 0.5.2`:

### Runtime Performance (lower is better)

| Workload | `ficshc -O2` (`--memory=fast`, default) | `ficshc -O3` (`--memory=fast`) | `ficshc -O2` (`--memory=off`) | `gcc -O2` / `-O3` | `clang -O2` / `-O3` | `v -prod` |
|---|---:|---:|---:|---:|---:|---:|
| **A1. SIMD `f32x4` (204.8M floats, baseline SSE2)** | **10.48 ms** | **9.76 ms** | 10.50 ms | 10.46 / 10.41 ms | 10.32 / 10.33 ms | 496.03 ms |
| **A2. AVX2+FMA `f32x8` (204.8M floats, `x86-64-v3`)** | **5.00 ms** *(41.0 GFLOPS/s)* | **4.97 ms**\* | 5.47 ms | — / 5.73 ms | — / 5.36 ms | — |
| **B. Sieve (2M) + Quicksort (200K `i64`)** | **10.81 ms** *(+0.6%)* | **10.52 ms** | 10.74 ms | 10.01 / 10.46 ms | 10.76 / 11.39 ms | 28.65 ms |
| **C1. 512×512 `f32` MatMul (`ikj`, scalar → SSE2 auto-vec)** | **7.07 ms** *(+1.6%)* | **6.73 ms**\* | 6.96 ms | 27.79 / 7.55 ms | 7.70 / 7.35 ms | 73.67 ms |
| **C2. 512×512 `f32` MatMul (`ikj`, scalar → AVX2 auto-vec, `v3`)** | **4.00 ms** *(67.1 GFLOPS/s)* | **4.03 ms**\* | — | — / 4.46 ms | — / 5.00 ms | — |
| **D. FNV-1a + IEEE CRC32 (128 MB hashed)** | **201.90 ms** *(+0.2%)* | **201.47 ms** | 201.44 ms | 201.35 / 201.96 ms | 206.07 / 205.38 ms | 253.81 ms |

*\*Verified cycle-identical or faster at `-O3` via hardware PMU (`fsprof`: `bench_simd_avx2` `-O2` vs `-O3` emit identical loop code at `27.09M` cycles / `5.23 IPC`; `bench_matmul` SSE2 `-O2`/`-O3` run `36.8M`/`37.0M` cycles at `6.41`/`5.69 IPC`). Default `--memory=fast` adds 0.2%–1.6% across compute workloads without dropping any safety guarantees.*

### Measured Memory Verification Tier Overhead (20K Heap Churn + 4M `Vec[i64]` Scan)

| Configuration | Heap Churn (20K alloc/free) | 4M Slice Scan | Median Total | Relative to `off` |
|---|---:|---:|---:|---:|
| `ficshc -O2 --memory=off` | **0.137 ms** | **0.471 ms** | **0.642 ms** | 1.00× |
| `ficshc -O2 --memory=fast` *(default)* | **0.177 ms** | **0.405 ms** | **0.717 ms** | **1.12×** *(0.2–1.6% on compute)* |
| `ficshc -O2 --memory=strict` | 1.984 ms | 11.511 ms | **11.443 ms** | 17.8× *(full heap access verification)* |
| `ficshc -O2 --memory=provenance` | 2.436 ms | 12.505 ms | **15.193 ms** | 23.7× *(spatial+temporal provenance)* |
| *Reference: `gcc -O2` (glibc) / `clang -O2` / `v -prod` (GC)* | 0.120 / 0.115 / 0.356 ms | 0.479 / 0.253 / 0.765 ms | 0.593 / 0.292 / 1.506 ms | — |

### Optimization Level Matrix (`bench_matmul.fs` & 16,343-LOC Self-Compile)

| Level | `bench_matmul` Time (`--cpu=baseline --memory=fast`) | `bench_matmul` Size / IPC | Self-Compile 16,343 LOC | Self-Compile Peak RSS | `ficshc` Binary Size |
|---|---:|---:|---:|---:|---:|
| `-O0` | 157.99 ms | 15.0 KB / 5.07 IPC | **60.4 ms** (**271K LOC/s**) | 71.9 MB | 593.3 KB |
| `-O1` | 57.80 ms | 15.0 KB / 5.76 IPC | **130.6 ms** (**125K LOC/s**) | 77.8 MB | 478.6 KB |
| `-O2` *(default)* | **6.94 ms** *(SSE2 auto-vec + 2×)* | 15.0 KB / **6.41 IPC** | **254.8 ms** (**64.1K LOC/s**) | 106.4 MB | 519.6 KB |
| `-O3` | **6.73 ms** *(SSE2 auto-vec + 4×)* | 19.1 KB / 5.69 IPC | **296.7 ms** (**55.1K LOC/s**) | 114.6 MB | 556.4 KB |
| `-Os` | 66.00 ms | 15.0 KB / 5.28 IPC | **167.9 ms** (**97.3K LOC/s**) | 79.7 MB | 482.7 KB |
| `-Oz` | 55.85 ms | **12.3 KB** / 6.01 IPC | **151.8 ms** (**108K LOC/s**) | 77.3 MB | **446.6 KB** (`364.7 KB` w/ `off`) |

### Compiler Throughput & Binary Size vs Other Toolchains

| Metric | `ficshc 1.0.0` (`-O2`) | `gcc -O2` | `clang -O2` | `v -prod` |
|---|---|---|---|---|
| **Single benchmark compile time** | **6.4–9.9 ms** | 34–48 ms *(~5–7× slower)* | 43–54 ms *(~6–8× slower)* | 2,792–2,874 ms *(~400× slower)* |
| **Output ELF64 binary size** | **10.2 KB** (`off`) / **15.0 KB** (`fast`) / **12.3 KB** (`-Oz`) | 16.3 KB *(dynamic libc)* | 16.3 KB *(dynamic libc)* | 247.5 KB |
| **Self-compile 16,343 LOC (`-O2 --memory=off`)** | **214.9 ms** (**76.1K LOC/s**) | — | — | — |
| **Static memory audit compile overhead** | **< 4 ms (< 2% of `-O2` compile time)** | — | — | — |

### Multithreading Scaling & Single-Threaded Allocator Overhead (`./benchmarks/run_mt_benchmarks.sh`, Ryzen 7 7700X 8C/16T, pinned physical cores `0–7`, median of 5 trials)

| Threads | `parallel_for` Compute (`--memory=fast`) | Steady-State Concurrent Allocator (`--memory=off`, 2M ops/T) | Steady-State Allocator + Verifier (`--memory=fast`, 2M ops/T) |
|---:|---:|---:|---:|
| **1** | 114.86 ms (`1.00×`, 100% eff) | 14.69 ms (**136.1 Mops/s**, `1.00×`) | 33.74 ms (**59.2 Mops/s**, `1.00×`) |
| **2** | 60.47 ms (**`1.89×`**, 94% eff) | 17.32 ms (**231.0 Mops/s**, `1.69×`) | 35.38 ms (**113.0 Mops/s**, **`1.90×`**, 95% eff) |
| **4** | 28.71 ms (**`4.00×`**, 100% eff) | 17.64 ms (**453.4 Mops/s**, `3.33×`) | 35.31 ms (**226.5 Mops/s**, **`3.82×`**, 95% eff) |
| **8** | 14.50 ms (**`7.92×`**, **99% eff**) | 17.98 ms (**889.8 Mops/s**, `6.53×`) | 42.30 ms (**378.2 Mops/s**, **`6.38×`**) |
| **16** *(unpinned SMT)* | 7.88 ms (**`14.11×`**) | — | — |

- **Measured single-threaded pre-MT overhead** (pinned CPU 0, 2M alloc+free, median of 5): `--single-threaded --memory=off` `10.66 ms` vs MT-ready default `10.68 ms` (`+0.2%`); `--single-threaded --memory=fast` `21.89 ms` (`91.3 Mops/s`) vs MT-ready default `30.56 ms` (`65.4 Mops/s`, ~40% on 100%-alloc churn for the MT-readiness check, compiled out by `--single-threaded`).
- **Platform verification scope**: All core, Phase 1 ABI, stdlib, multithreading litmus (`tests/test_mt_litmus.fs`), 8-thread stress (`tests/test_mt_stress.fs`), hardening (`tests/test_mt_hardening.fs`: randomized 0B–98KB allocator, 3-stage cross-thread alloc/realloc/free, and sustained mixed soak), and runtime memory trap suites pass natively on both **Linux x86-64** and **Windows Server 2025 x86-64** (GitHub Actions `windows-latest`, including native `ficshc.exe` 3-way bit-for-bit SHA-256 self-hosting; see [docs/benchmark_methodology.md](docs/benchmark_methodology.md)).

See [docs/spec.md](docs/spec.md), [docs/concurrency.md](docs/concurrency.md), and [docs/benchmark_methodology.md](docs/benchmark_methodology.md) for the complete language, concurrency, and benchmark specifications.

## License

Copyright (c) 2026 Gavin

The FicshScript compiler, bootstrap chain, standard library, and toolchain are licensed under the **FicshScript Public License, Version 1.0 (FSPL-1.0)**. See [LICENSE.md](LICENSE.md) for the full text.

- **Compiler & toolchain**: Distributed copies and modifications of the covered compiler and toolchain must remain available in source code form under FSPL-1.0 (Section 4).
- **Compiled applications & Runtime Components**: Programs compiled with FicshScript — including incorporated Runtime Components (`std/` and `compiler/mem_rt.fs`) — may be distributed under **any license**, including proprietary licenses, with no attribution or source disclosure requirement (Section 5).
- **Independent implementations**: Independent implementations of the FicshScript language specification are free of copyleft conditions and may use any license (Section 6).

## Contributing

Contributions to the official FicshScript project are welcome. Upstream pull requests and patches require signing off commits (`git commit -s`) and accepting the **[FicshScript Contributor License Agreement (CLA.md)](CLA.md)**, which affirms FSPL-1.0 Section 3.6 (you retain copyright in your contribution while granting both the public FSPL-1.0 license and the License Steward relicensing right). See [CONTRIBUTING.md](CONTRIBUTING.md) for full guidelines and required verification checks.
