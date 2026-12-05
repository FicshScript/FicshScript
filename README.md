<p align="center">
  <img src="assets/logo.svg" alt="FicshScript Logo" width="128" height="128" />
</p>

<h1 align="center">FicshScript</h1>

<p align="center">
  <a href="https://github.com/FicshScript/FicshScript/actions/workflows/ci.yml">
    <img src="https://github.com/FicshScript/FicshScript/actions/workflows/ci.yml/badge.svg" alt="CI status" />
  </a>
  <a href="LICENSE.md">
    <img src="https://img.shields.io/badge/license-FSPL--1.0-0284C7" alt="License: FSPL-1.0" />
  </a>
</p>

FicshScript is a standalone, self-hosted systems programming language and native compiler (`ficshc`). It generates x86-64 and AArch64 machine code directly to native executables and shared libraries without GCC, Clang, LLVM, an external assembler, or an external linker.

The language keeps C-style low-level control: raw pointers with unrestricted aliasing, explicit manual memory management, packed/aligned structs, inline assembly, SIMD vectors, and OS-thread concurrency. On top of that, the compiler enables static allocation-flow checking and low-overhead runtime memory verification by default, without a garbage collector or borrow checker.

## Targets

Every `ficshc` binary can cross-compile to all six targets out of the box:

| Target | Format | Output |
|---|---|---|
| `x86_64-linux` | ELF64 | Static or dynamic executables, `--shared` `.so` |
| `aarch64-linux` | ELF64 (64 KB aligned) | PIE executables, `--shared` `.so` |
| `aarch64-android` | ELF64 (16 KB aligned, Bionic) | PIE executables, JNI `--shared` `.so` |
| `x86_64-windows` | PE32+ | Standalone `.exe` (with `.idata` imports) |
| `aarch64-macos` | Mach-O 64 (16 KB aligned, ad-hoc signed) | PIE executables, `--shared` `.dylib` |
| `x86_64-macos` | Mach-O 64 (4 KB aligned, ad-hoc signed) | PIE executables, `--shared` `.dylib` |

## Quick Start

### Prebuilt binaries

Download an archive for your platform from [Releases](https://github.com/FicshScript/FicshScript/releases) and extract it. `std/` sits next to the compiler binary and is found automatically:

```bash
# Linux / macOS
./ficshc hello.fsc -o hello
./hello

# Windows (PowerShell / cmd)
.\ficshc.exe hello.fsc -o hello.exe
.\hello.exe
```

FicshScript source files use the `.fsc` extension. The older `.fs` extension, which clashes with F#, is still accepted on the command line and in imports, but `ficshc` warns once per build when a source file uses it.

### Building from source

FicshScript uses a 4-part calendar version (`YY.MAJOR.MINOR.PATCH`, currently `26.2.0.0`). Starting with `26.1.0.1`, `ficshc` compiles from the previous versioned release pinned in `PREV_RELEASE` and checks that `stage2` and `stage3` produce identical binaries.

```bash
# Fetch the SHA-256-verified previous release and self-host stage2 == stage3
./build.sh --fetch

# Or pass a local ficshc binary explicitly
./build.sh /path/to/ficshc

# Run the regression suite
./tests/run_all.sh
```

Compile native binaries or cross-compile from any host:

```bash
# Default build (-O2 --cpu=baseline --memory=fast)
./build/ficshc app.fsc -o app

# Cross-compile for Windows, Apple Silicon macOS, Linux ARM64, or Android JNI
./build/ficshc --target=x86_64-windows -O2 app.fsc -o app.exe
./build/ficshc --target=aarch64-macos --cpu=apple-m1 -O2 app.fsc -o app_mac
./build/ficshc --target=aarch64-linux -O2 app.fsc -o app_arm64
./build/ficshc --target=aarch64-android --shared -O2 lib.fsc -o libmy_jni.so
```

To rebuild the compiler all the way from the original 252-byte hex0 seed without any prebuilt binary, start from tag [`v26.1.0.0`](https://github.com/FicshScript/FicshScript/releases/tag/v26.1.0.0) (the final from-scratch hex-bootstrapped release) and step forward along the `PREV_RELEASE` chain (including the `v26.1.3.2` syntax-transfer release):

```bash
git checkout v26.1.0.0 && ./bootstrap.sh && cp build/ficshc /tmp/ficshc-prev
# Step forward through each release tag referenced by PREV_RELEASE up to v26.1.3.2, then:
git checkout main && ./build.sh /tmp/ficshc-26.1.3.2
```

## Documentation

| Document | Contents |
|---|---|
| [Getting Started](docs/getting_started.md) | Walkthrough covering installation, syntax, types, generics, memory management, cross-compilation, C FFI, SIMD, inline asm, and threads |
| [Language Specification](docs/spec.md) | Formal reference for the type system, attributes, ABIs, CPU profiles, optimizer passes, and CLI flags |
| [Standard Library](docs/stdlib.md) | API reference for `std/os`, `io`, `fmt`, `mem`, `collections`, `math`, `sync`, `net`, and `testing` |
| [CLI, Memory Verification & Optimization](docs/cli_and_memory.md) | Build recipes, `@alloc`/`@free`/`@consume`/`@realloc`, `--memory=*` debugging, `--cpu=*`, and inspection tools |
| [Concurrency Specification](docs/concurrency.md) | Memory model, atomic intrinsics and orderings, x86-64/AArch64 lowering, `std.sync`, and thread-safe allocator rules |
| [AI Agent Coding Guide](docs/agent_guide.md) | Compact language, stdlib, and compiler-rule reference designed for AI coding agents writing FicshScript |
| [Benchmark Methodology](docs/benchmark_methodology.md) | 24-workload / 6-toolchain protocol, extended toolchain/TSan/startup suite, dispersion stats, caveats, and CI matrix |

## Overview

Language and toolchain highlights:

- Explicit systems control: raw `*T`, `*const T`, and `*noalias T` pointers, `@packed` and `@align(N)` structs, unions, `sizeof`/`alignof`/`offsetof`, `defer`, `@syscall(...)`, `@intrinsics`, and raw `asm { db/dw }`.
- Ergonomics without a runtime: monomorphized generics (`struct Vec[T]`, `fn swap[T]`), `match`, `loop`, `for` over ranges (`lo..hi by step rev`) and slices/arrays, bounds-checked slices `[]T`, unified `when ... else when` conditional compilation (including conditional `import`s), qualified imports (`import a.b as alias`), pure-integer IEEE-754 constant folding, and variadic C FFI (`...`).
- Optimizing compiler (`-O0` through `-O3`, `-Os`, `-Oz`): SSA-style IR with `mem2reg`, constant folding, CSE, copy propagation, DCE, cost-aware inlining, branchless if-conversion, loop inversion, guarded LICM and check hoisting, exact 64-bit constant division lowering, SIB folding, bounded loop unrolling, auto-vectorization (SSE2, AVX2, or NEON with runtime alias guards and strict IEEE-754 semantics by default), loop-weighted linear-scan register allocation, and out-of-line trap stubs.
- Capability-based CPU profiles: `--cpu=baseline` is the default and stays strictly within x86-64 SSE/SSE2/SSE3 (2008+ CPUs) or ARMv8.0-A (Cortex-A53 errata safe, no LSE, `x18` reserved). Higher tiers (`x86-64-v2`, `x86-64-v3`, `lse`/`apple-m1`, `native`) are explicit opt-in.
- Static and runtime memory verification on by default: an intra-procedural CFG auditor checks `@alloc`/`@free`/`@consume`/`@realloc` flows and stack escapes at compile time, while `--memory=fast` checks slice/array bounds, null dereferences, double/invalid frees, and exit leaks at runtime. `--memory=strict` adds heap UAF and overflow checks, `--memory=provenance` checks pointer-arithmetic escapes, and `--memory=off` disables all runtime instrumentation.
- Explicit OS-thread concurrency: polymorphic atomic intrinsics with compile-time ordering validation, native OS threads (`pthread` on Linux/Android/macOS, `CreateThread` on Windows), `SpinLock`, `Mutex`, `RWLock`, `CondVar`, `Semaphore`, `Barrier`, `Once`, bounded `Channel[T]`, `ThreadPool`, and `parallel_for`. The 64-shard heap allocator and verifier are thread-safe by default; `--single-threaded` compiles out their locks.
- Portable standard library (`std/`): `os`, `io`, `fmt`, `mem`, `collections`, `math`, `sync`, `net`, and `testing`, using direct syscalls on Linux and native platform libraries (`kernel32.dll`/`ws2_32.dll`, `libSystem.B.dylib`, Android `libc.so`) elsewhere.

## Repository Layout

```text
compiler/     Self-hosted ficshc sources (frontend, IR/optimizer, x86-64 & AArch64 backends, ELF/PE/Mach-O emitters)
std/          Standard library modules (os, io, fmt, mem, collections, math, sync, net, testing)
tests/        Regression suite (run_all.sh), memory/fuzz/cross-target tests, Win64 and macOS CI bundle builders
benchmarks/   24-workload / 6-toolchain suite (run_suite.py, suite/), toolchain/TSan suite (run_toolchain_bench.py), profiler (fsprof.fsc), MT scaling
scripts/      Multi-platform release packager (package_release.sh)
docs/         Guides, formal specs, benchmark methodology, and AI agent coding reference
assets/       Project logo (SVG, PNGs, favicon) and benchmark charts
build.sh      Self-hosting compiler build script (uses PREV_RELEASE)
AGENTS.md     Repository instructions for AI coding agents
```

## Benchmarks

Measured on an AMD Ryzen 7 7700X (`performance` governor, Linux `7.3.7` x86-64, pinned single-threaded `taskset -c 0` and 8-core MT `taskset -c 0..7`, interleaved medians over 5 trials after warmup with verified checksums across 24 workloads and 6 toolchains: `ficshc 26.1.3.1`, `gcc 16.2`, `clang 23.1`, `rustc 1.100`, `go 1.27`, and `V 0.5.2`).

The chart below shows the full 24-workload `26.1.3.1` suite after the optimizer, BiBOP/seqlock verifier, TSan, allocator, and stdlib passes (the original pre-optimization 18-workload `26.1.3.1` baseline chart is kept alongside it for reference). Full methodology, trial dispersion (`2.79%` median `IQR/median`), extended toolchain/TSan/scaling/startup results, threat-model caveats, reproduction commands, and raw JSON/CSV datasets are in [docs/benchmark_methodology.md](docs/benchmark_methodology.md), [benchmarks/results/26.1.3.1_ryzen7700x_report.md](benchmarks/results/26.1.3.1_ryzen7700x_report.md), and [benchmarks/results/26.1.3.1_ryzen7700x_toolchain_report.md](benchmarks/results/26.1.3.1_ryzen7700x_toolchain_report.md).

### After Optimizations (`26.1.3.1` — 24 Workloads)

![FicshScript 26.1.3.1 Benchmarks — After Optimizations](assets/benchmark_26_1_3_1_comprehensive.png)

### Before Optimizations (`26.1.3.1` Baseline — Initial 18 Workloads)

![FicshScript 26.1.3.1 Benchmarks — Before Optimizations](assets/benchmark_26_1_3_1_before.png)

Grand geometric mean across all 6 domains (`Clang -O3 = 1.00x`, equal category weight, lower is faster):

| Configuration | Before (18 wl) | After (24 wl) | Mean Compile (24 srcs) | Median / Peak RSS |
|---|---:|---:|---:|---:|
| `ficshc -O2 --memory=off` | 1.58x | **1.02x** | 14.6 ms | 2.3 / 36.3 MB |
| `ficshc -O3 --memory=fast` | 1.75x | **1.04x** | 23.0 ms | 2.3 / 36.3 MB |
| `ficshc -O2 --memory=fast` (default) | 1.77x | **1.06x** | 23.1 ms | 2.4 / 36.3 MB |
| `ficshc -O2 --memory=strict` | 4.77x | **1.74x** | 42.7 ms | 2.7 / 64.5 MB |
| `ficshc -O2 --memory=provenance` | 4.38x | **1.81x** | 43.6 ms | 2.7 / 64.5 MB |
| `gcc 16.2 -O3` / `clang 23.1 -O3` | 1.00x / 1.00x | 1.01x / 1.00x | 81.6 / 61.1 ms | 4.4 / 38.0 MB |
| `rustc 1.100 -O3` (safe) | 1.15x | 1.09x | 103.2 ms | 4.8 / 38.5 MB |
| `go 1.27` | 1.51x | 1.42x | 23.6 ms | 7.5 / 58.1 MB |
| `V 0.5.2 -prod` | 2.77x | 2.31x | 2,767.7 ms | 5.8 / 86.8 MB |
| `gcc` / `clang` `-O2` ASan+UBSan | 2.61x / 3.00x | 2.47x / 2.77x | 123.5 / 143.9 ms | 19.9 / 507.3 MB |

Across the common 18 baseline workloads, the `26.1.3.1` optimization passes improved `ficshc -O2` by `1.53x` (`off`), `1.55x` (`fast`), `2.99x` (`strict`), and `2.71x` (`provenance`) geometric mean, and across the full 24-workload suite `ficshc` also achieves `750 ms` (`74.9K LOC/s`) self-hosting compile time on the 56K LOC compiler, `123 µs` cold startup (vs `292 µs` for GCC/Clang and `395 µs` for Rust), and `198 ms` (`2.2 MB` RSS) on 4P1C channel data-race detection under `--memory=tsan` (vs `1,131 ms` / `32.8 MB` for Clang TSan). Note that `--memory=fast`, `--memory=strict`, safe Rust, Go/V GC, and ASan+UBSan enforce different safety properties, and Go/V run scalar loops on the two explicit SIMD benchmarks (`01`/`02`); see Section 5 of [docs/benchmark_methodology.md](docs/benchmark_methodology.md) for the full caveat list, per-workload table, and remaining gaps (such as `22_realloc_large_churn` quarantined `strict`/`provenance` frees, `21_arena_ast_eval`, and `19_chacha20_stream`).

Multithreading scaling on the same Ryzen 7 7700X (`./benchmarks/run_mt_benchmarks.sh`, pinned physical cores 0..7, median of 5 trials):

| Threads | `parallel_for` (`--memory=fast`) | Allocator (`--memory=off`, 2M ops/T) | Allocator (`--memory=fast`, 2M ops/T) |
|---:|---:|---:|---:|
| 1 | 128.72 ms (1.00x) | 12.44 ms (160.7 Mops/s) | 34.51 ms (57.9 Mops/s) |
| 2 | 62.73 ms (2.05x) | 12.68 ms (315.3 Mops/s) | 34.86 ms (114.7 Mops/s) |
| 4 | 29.57 ms (4.35x) | 14.24 ms (561.9 Mops/s) | 35.60 ms (224.6 Mops/s) |
| 8 | 14.15 ms (9.09x) | 17.94 ms (891.9 Mops/s) | 52.16 ms (306.7 Mops/s) |
| 16 (SMT) | 8.61 ms (15.14x) | - | - |

Full tables, raw JSON/CSV data, and the Linux, native Windows, and Apple Silicon CI verification matrix are in [docs/benchmark_methodology.md](docs/benchmark_methodology.md).

## License

Copyright (c) 2026 Gavin

The FicshScript compiler, standard library, and toolchain are licensed under the **FicshScript Public License, Version 1.0 (FSPL-1.0)**. See [LICENSE.md](LICENSE.md) for the full text.

- Compiler and toolchain: distributed copies and modifications must keep source code available under FSPL-1.0 (Section 4).
- Compiled applications and Runtime Components: programs compiled with FicshScript, including incorporated Runtime Components (`std/` and `compiler/mem_rt.fsc`), may be distributed under any license, including proprietary licenses, with no attribution or source disclosure requirement (Section 5).
- Independent implementations: separate implementations of the FicshScript language specification are not subject to FSPL-1.0 copyleft conditions (Section 6).

## Contributing

Pull requests require committing with sign-off (`git commit -s`) and agreeing to the [Contributor License Agreement](CLA.md), which affirms FSPL-1.0 Section 3.6 (you keep copyright while granting the public FSPL-1.0 license and the License Steward relicensing right). See [CONTRIBUTING.md](CONTRIBUTING.md) for details and verification commands.
