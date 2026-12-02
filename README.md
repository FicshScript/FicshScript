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
./ficshc hello.fs -o hello
./hello

# Windows (PowerShell / cmd)
.\ficshc.exe hello.fs -o hello.exe
.\hello.exe
```

### Building from source

FicshScript uses a 4-part calendar version (`YY.MAJOR.MINOR.PATCH`, currently `26.1.1.0`). Starting with `26.1.0.1`, `ficshc` compiles from the previous versioned release pinned in `PREV_RELEASE` and checks that `stage2` and `stage3` produce identical binaries.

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
./build/ficshc app.fs -o app

# Cross-compile for Windows, Apple Silicon macOS, Linux ARM64, or Android JNI
./build/ficshc --target=x86_64-windows -O2 app.fs -o app.exe
./build/ficshc --target=aarch64-macos --cpu=apple-m1 -O2 app.fs -o app_mac
./build/ficshc --target=aarch64-linux -O2 app.fs -o app_arm64
./build/ficshc --target=aarch64-android --shared -O2 lib.fs -o libmy_jni.so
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
benchmarks/   Benchmarks against GCC/Clang/V (run_benchmarks.sh), PMU profiler (fsprof.fs), MT scaling (run_mt_benchmarks.sh)
scripts/      Multi-platform release packager (package_release.sh)
docs/         Guides, formal specs, and AI agent coding reference
assets/       Project logo (SVG, PNGs, favicon)
build.sh      Self-hosting compiler build script (uses PREV_RELEASE)
AGENTS.md     Repository instructions for AI coding agents
```

## Benchmarks

Recorded on an AMD Ryzen 7 7700X (Linux x86-64, median of 5 runs with identical verified checksums; see [docs/benchmark_methodology.md](docs/benchmark_methodology.md) for setup and pinning details). Single-thread comparisons below were captured on the x86-64 benchmark suite (`./benchmarks/run_benchmarks.sh`) comparing `ficshc` with default `--memory=fast` against `gcc 16.2.1`, `clang 23.1.5`, and `V 0.5.2`:

| Workload | `ficshc -O2` (`fast`) | `ficshc -O3` (`fast`) | `ficshc -O2` (`off`) | `gcc -O2` / `-O3` | `clang -O2` / `-O3` | `v -prod` |
|---|---:|---:|---:|---:|---:|---:|
| SIMD `f32x4` (204.8M floats, SSE2) | 10.48 ms | 9.76 ms | 10.50 ms | 10.46 / 10.41 ms | 10.32 / 10.33 ms | 496.03 ms |
| AVX2+FMA `f32x8` (204.8M floats, `v3`) | 5.00 ms | 4.97 ms | 5.47 ms | - / 5.73 ms | - / 5.36 ms | - |
| Sieve (2M) + Quicksort (200K `i64`) | 10.81 ms | 10.52 ms | 10.74 ms | 10.01 / 10.46 ms | 10.76 / 11.39 ms | 28.65 ms |
| 512x512 `f32` MatMul (SSE2 auto-vec) | 7.07 ms | 6.73 ms | 6.96 ms | 27.79 / 7.55 ms | 7.70 / 7.35 ms | 73.67 ms |
| 512x512 `f32` MatMul (AVX2 auto-vec, `v3`) | 4.00 ms | 4.03 ms | - | - / 4.46 ms | - / 5.00 ms | - |
| FNV-1a + IEEE CRC32 (128 MB) | 201.90 ms | 201.47 ms | 201.44 ms | 201.35 / 201.96 ms | 206.07 / 205.38 ms | 253.81 ms |

On the 20K heap churn + 4M slice scan benchmark (`bench_mem_modes.fs`), default `--memory=fast` runs in 0.717 ms vs 0.642 ms for `--memory=off` (1.12x), while `--memory=strict` runs in 11.443 ms and `--memory=provenance` in 15.193 ms. On single-file benchmarks, `ficshc -O2` compiles in 6.4 to 9.9 ms (vs 34 to 48 ms for `gcc -O2` and 43 to 54 ms for `clang -O2`).

Multithreading scaling on the same Ryzen 7 7700X (`./benchmarks/run_mt_benchmarks.sh`, pinned physical cores 0..7, median of 5 trials):

| Threads | `parallel_for` (`--memory=fast`) | Allocator (`--memory=off`, 2M ops/T) | Allocator (`--memory=fast`, 2M ops/T) |
|---:|---:|---:|---:|
| 1 | 114.86 ms (1.00x) | 14.69 ms (136.1 Mops/s) | 33.74 ms (59.2 Mops/s) |
| 2 | 60.47 ms (1.89x) | 17.32 ms (231.0 Mops/s) | 35.38 ms (113.0 Mops/s) |
| 4 | 28.71 ms (4.00x) | 17.64 ms (453.4 Mops/s) | 35.31 ms (226.5 Mops/s) |
| 8 | 14.50 ms (7.92x) | 17.98 ms (889.8 Mops/s) | 42.30 ms (378.2 Mops/s) |
| 16 (SMT) | 7.88 ms (14.11x) | - | - |

Full tables (including `-O0`..`-Oz` sizes/compile speeds and the Linux, native Windows, and Apple Silicon CI matrix) are in [docs/benchmark_methodology.md](docs/benchmark_methodology.md).

## License

Copyright (c) 2026 Gavin

The FicshScript compiler, standard library, and toolchain are licensed under the **FicshScript Public License, Version 1.0 (FSPL-1.0)**. See [LICENSE.md](LICENSE.md) for the full text.

- Compiler and toolchain: distributed copies and modifications must keep source code available under FSPL-1.0 (Section 4).
- Compiled applications and Runtime Components: programs compiled with FicshScript, including incorporated Runtime Components (`std/` and `compiler/mem_rt.fs`), may be distributed under any license, including proprietary licenses, with no attribution or source disclosure requirement (Section 5).
- Independent implementations: separate implementations of the FicshScript language specification are not subject to FSPL-1.0 copyleft conditions (Section 6).

## Contributing

Pull requests require committing with sign-off (`git commit -s`) and agreeing to the [Contributor License Agreement](CLA.md), which affirms FSPL-1.0 Section 3.6 (you keep copyright while granting the public FSPL-1.0 license and the License Steward relicensing right). See [CONTRIBUTING.md](CONTRIBUTING.md) for details and verification commands.
