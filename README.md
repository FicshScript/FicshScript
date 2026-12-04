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

FicshScript uses a 4-part calendar version (`YY.MAJOR.MINOR.PATCH`, currently `26.1.2.2`). Starting with `26.1.0.1`, `ficshc` compiles from the previous versioned release pinned in `PREV_RELEASE` and checks that `stage2` and `stage3` produce identical binaries.

```bash
# Fetch the SHA-256-verified previous release and self-host stage2 == stage3
./build.sh --fetch

# Or pass a local ficshc binary explicitly
./build.sh /path/to/ficshc-26.1.0.0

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

To rebuild the compiler all the way from the original 252-byte hex0 seed without any prebuilt binary, start from tag [`v26.1.0.0`](https://github.com/FicshScript/FicshScript/releases/tag/v26.1.0.0) (the final from-scratch hex-bootstrapped release) and build forward:

```bash
git checkout v26.1.0.0 && ./bootstrap.sh && cp build/ficshc /tmp/ficshc-26.1.0.0
git checkout main && ./build.sh /tmp/ficshc-26.1.0.0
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
| [Benchmark Methodology](docs/benchmark_methodology.md) | Hardware testbed, pinning protocol, recorded numbers, and cross-platform CI verification matrix |

## Overview

Language and toolchain highlights:

- Explicit systems control: raw `*T`, `*const T`, and `*noalias T` pointers, `@packed` and `@align(N)` structs, unions, `sizeof`/`alignof`/`offsetof`, `defer`, direct `syscall(...)`, and inline `asm { ... }`.
- Ergonomics without a runtime: monomorphized generics (`struct Vec[T]`, `fn swap[T]`), `match`, `for i in lo..hi`, bounds-checked slices `[]T`, `@cfg(...)` and `comptime if`, qualified imports (`import a.b as alias`), pure-integer IEEE-754 constant folding, and variadic C FFI (`...`).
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
benchmarks/   Benchmarks against GCC/Clang/V (run_benchmarks.sh), PMU profiler (fsprof.fsc), MT scaling (run_mt_benchmarks.sh)
scripts/      Multi-platform release packager (package_release.sh)
docs/         Guides, formal specs, and AI agent coding reference
assets/       Project logo (SVG, PNGs, favicon)
build.sh      Self-hosting compiler build script (uses PREV_RELEASE)
AGENTS.md     Repository instructions for AI coding agents
```

## Benchmarks

Measured on an AMD Ryzen 7 7700X (`performance` governor, Linux `7.3.6` x86-64, interleaved medians over 7-15 trials with verified checksums). Full methodology, threat-model caveats, reproduction script (`benchmarks/run_cross_version_bench.py`), and all 189 raw configurations (`benchmarks/results/26.1.2.0_ryzen7700x.{csv,json}`) are in [docs/benchmark_methodology.md](docs/benchmark_methodology.md).

![FicshScript 26.1.2.0 Cross-Version and Native C Benchmarks](assets/benchmark_26_1_2_0.png)

Single-threaded runtime comparison (`-O2` / `-O3`, median ms, lower is faster):

| Workload | `26.1.1.0` `strict` | `26.1.2.0` `strict` | `26.1.2.0` `fast` | `26.1.2.0` `off` | `gcc -O2` / `-O3` | `clang -O2` / `-O3` | `gcc` / `clang` ASan (`-O2`) |
|---|---:|---:|---:|---:|---:|---:|---:|
| SIMD `f32x4` (SSE2, 204.8M ops) | 67.88 ms | 10.33 ms | 10.54 ms | 10.16 ms | 10.24 / 10.52 ms | 10.38 / 10.51 ms | 27.03 / 46.64 ms |
| SIMD `f32x8` (AVX2+FMA, `v3`) | 38.95 ms | 5.38 ms | 5.62 ms | 5.57 ms | 5.79 / 6.01 ms | 5.54 / 5.56 ms | 54.81 / 26.29 ms |
| Sieve (2M) + Quicksort (200K `i64`) | 18.76 ms | 16.26 ms | 10.92 ms | 10.97 ms | 10.47 / 10.10 ms | 10.91 / 11.26 ms | 13.12 / 12.26 ms |
| 512x512 `f32` MatMul (Baseline) | 218.73 ms | 7.28 ms | 7.17 ms | 6.85 ms | 27.51 / 7.84 ms | 7.68 / 7.76 ms | 101.94 / 38.00 ms |
| 512x512 `f32` MatMul (AVX2, `v3`) | 218.47 ms | 3.88 ms | 4.27 ms | 4.37 ms | 27.32 / 4.58 ms | 4.63 / 4.51 ms | 93.93 / 19.76 ms |
| FNV-1a + IEEE CRC32 (128 MB) | 220.11 ms | 195.69 ms | 195.37 ms | 194.91 ms | 192.34 / 193.04 ms | 197.51 / 198.21 ms | 194.03 / 192.85 ms |
| Alloc Churn (20K) + 4M Vec Scan | 12.59 ms | 0.407 ms | 0.385 ms | 0.381 ms | 0.595 / 0.594 ms | 0.366 / 0.368 ms | 4.829 / 4.044 ms |

Across these 7 workloads, `ficshc 26.1.2.0 -O2 --memory=strict` has a geometric-mean runtime of `1.06x` relative to `--memory=off` (`<= 1.07x` on 6 of 7 workloads; `1.48x` on random-access `bench_int`), `8.51x` faster than `26.1.1.0 --memory=strict`, `5.07x` faster than `gcc 16.2.1 -O2 -fsanitize=address`, and `3.31x` faster than `clang 23.1.5 -O2 -fsanitize=address` (note that ASan and `--memory=strict` cover overlapping but distinct bug classes; see Section 4 of [docs/benchmark_methodology.md](docs/benchmark_methodology.md)). Mean single-file compile time across the 6 sources at `-O2` is `8.2 ms` (`off`), `13.4 ms` (`fast`), and `27.0 ms` (`strict`), vs `61.3 ms` (`gcc -O2`) and `52.6 ms` (`clang -O2`).

Multithreading scaling on the same Ryzen 7 7700X (`./benchmarks/run_mt_benchmarks.sh`, pinned physical cores 0..7, median of 5 trials):

| Threads | `parallel_for` (`--memory=fast`) | Allocator (`--memory=off`, 2M ops/T) | Allocator (`--memory=fast`, 2M ops/T) |
|---:|---:|---:|---:|
| 1 | 128.72 ms (1.00x) | 12.44 ms (160.7 Mops/s) | 34.51 ms (57.9 Mops/s) |
| 2 | 62.73 ms (2.05x) | 12.68 ms (315.3 Mops/s) | 34.86 ms (114.7 Mops/s) |
| 4 | 29.57 ms (4.35x) | 14.24 ms (561.9 Mops/s) | 35.60 ms (224.6 Mops/s) |
| 8 | 14.15 ms (9.09x) | 17.94 ms (891.9 Mops/s) | 52.16 ms (306.7 Mops/s) |
| 16 (SMT) | 8.61 ms (15.14x) | - | - |

Full tables, caveats, raw JSON/CSV data, and the Linux, native Windows, and Apple Silicon CI verification matrix are in [docs/benchmark_methodology.md](docs/benchmark_methodology.md).

## License

Copyright (c) 2026 Gavin

The FicshScript compiler, standard library, and toolchain are licensed under the **FicshScript Public License, Version 1.0 (FSPL-1.0)**. See [LICENSE.md](LICENSE.md) for the full text.

- Compiler and toolchain: distributed copies and modifications must keep source code available under FSPL-1.0 (Section 4).
- Compiled applications and Runtime Components: programs compiled with FicshScript, including incorporated Runtime Components (`std/` and `compiler/mem_rt.fsc`), may be distributed under any license, including proprietary licenses, with no attribution or source disclosure requirement (Section 5).
- Independent implementations: separate implementations of the FicshScript language specification are not subject to FSPL-1.0 copyleft conditions (Section 6).

## Contributing

Pull requests require committing with sign-off (`git commit -s`) and agreeing to the [Contributor License Agreement](CLA.md), which affirms FSPL-1.0 Section 3.6 (you keep copyright while granting the public FSPL-1.0 license and the License Steward relicensing right). See [CONTRIBUTING.md](CONTRIBUTING.md) for details and verification commands.
