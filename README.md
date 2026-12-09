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

## Philosophy

FicshScript is a **memory-verified** systems language, not a **fully memory-safe** language:

- **Explicit, C-class control:** Raw pointers with unrestricted aliasing (`*T`, `*const T`, `*noalias T`), explicit manual memory management, `@packed`/`@align(N)` layouts, unions, built-in SIMD, hardware intrinsics, raw `asm`, and direct OS-thread concurrency—with no garbage collector, no borrow checker, and no hidden background runtime.
- **Verified by default, tiered by choice:** Every compile runs static CFG/interprocedural memory auditing alongside proof-elided runtime verification (`--memory=fast` by default). You can step up to spatial and live-state verification (`--memory=verified`), bounded quarantine + uninitialized-read + CFI checks (`--memory=strict`), pointer-arithmetic provenance (`--memory=provenance`), dynamic data-race detection (`--memory=tsan` / `full`), or composable `--sanitize=*` flags—or explicitly opt out with `--memory=off`.
- **Honest verification boundaries:** Static auditing and runtime tiers catch specific, documented classes of memory and concurrency bugs, but they do not make arbitrary raw pointers, `extern` C FFI, raw `asm`, or `@syscall` code formally memory-safe. See [CLI, Memory Verification & Optimization](docs/cli_and_memory.md) for exact per-tier guarantees and non-guarantees.

| Verification Mode | What It Verifies at Runtime (on top of Static Audit) | What It Does **Not** Cover |
|---|---|---|
| `--memory=fast` *(default)* | Slice/array bounds, null derefs, alloc-size overflow, double/invalid/interior/domain-mismatch frees, resource/lock misuse, exit leaks, zeroing of unproven `heap_alloc` | Heap UAF, raw-pointer heap/stack OOB, uninit reads on custom allocs, provenance escapes, data races |
| `--memory=verified` | Everything in `fast` + PageMap/BiBOP spatial bounds and live-state checks on tracked heap & stack accesses (catches overflows & UAF on *still-freed* slots) | UAF after slot reuse (no quarantine), uninit tracking, CFI, provenance escapes, data races |
| `--memory=strict` | Everything in `verified` + bounded quarantine (`0xDD` poison + FIFO / `PROT_NONE`), per-byte uninitialized heap-read tracking, closed-world indirect-call CFI | Reuse past quarantine capacity, `extern fn` / cross-DSO CFI, provenance escapes, data races |
| `--memory=provenance` | Everything in `strict` + pointer-arithmetic spatial/temporal provenance & unexposed-allocation forgery checks | Data races (unless combined with `--sanitize=tsan`) |
| `--memory=tsan` / `full` | FastTrack vector-clock data-race detection across OS threads (`tsan` on `fast` + quarantine; `full` on `provenance`) | Unexecuted interleavings, >64 active thread slots, unannotated C FFI / raw `asm` |
| `--memory=off` | No runtime checks, hooks, or verifier tables emitted | All runtime checks disabled (static audit still runs unless `--no-mem-audit`) |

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

FicshScript uses a 4-part calendar version (`YY.MAJOR.MINOR.PATCH`, currently `26.2.1.3`). Starting with `26.1.0.1`, `ficshc` compiles from the previous versioned release pinned in `PREV_RELEASE` and checks that `stage2` and `stage3` produce identical binaries.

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
- Ergonomics without a runtime: monomorphized generics with call-site type inference (`struct Vec[T]`, `fn swap[T]`), local array literals (`[1, 2, 3]`), `const` strings and `\xHH` escapes, `match`, `loop`, `for` over ranges (`lo..hi by step rev`) and slices/arrays, bounds-checked `[]T` and `[]const T` slices with `[..]` / `[lo..]` / `[..hi]` shorthands, unified `when ... else when` conditional compilation (including conditional `import`s and `memory`/`sanitize` predicates), qualified imports (`import a.b as alias`), pure-integer IEEE-754 constant folding, and variadic C FFI (`...`).
- Optimizing compiler (`-O0` through `-O3`, `-Os`, `-Oz`): SSA-style IR with SROA, `mem2reg`, constant folding, dominator-tree GVN/CSE, copy propagation, DCE, multi-def cleanup, Phase 1.5 and Phase 2 cost-aware inlining, self tail-recursion elimination, branchless if-conversion, 1-LEA jump tables, loop inversion, guarded LICM and invariant check hoisting, exact 64-bit constant division lowering, SIB folding, bounded unrolling, unroll-and-jam, outer-iteration loop interleaving (`--interleave`), loop auto-vectorization + `f64x2` and 4-lane SLP vectorization (SSE2, AVX2, or NEON with runtime alias guards and strict IEEE-754 semantics by default), internal register aggregate passing (up to 64 B on x86-64 Linux/macOS), call-graph DCE with demand runtime synthesis, loop-weighted linear-scan register allocation, and out-of-line cold trap stubs.
- Capability-based CPU profiles: `--cpu=baseline` is the default and stays strictly within x86-64 SSE/SSE2/SSE3 (2008+ CPUs) or ARMv8.0-A (Cortex-A53 errata safe, no LSE, `x18` reserved). Higher tiers (`x86-64-v2`, `x86-64-v3`, `lse`/`apple-m1`, `native`) are explicit opt-in.
- Static and tiered runtime memory verification on by default: a CFG and interprocedural static auditor checks `@alloc`/`@free`/`@consume`/`@realloc`, resource (`fd`/`socket`), lock, and concurrency flows, generates sparse Pentagon range proofs, and elides provably redundant checks (inspectable via `--mem-report`). At runtime, `--memory=fast` (default), `--memory=verified`, `--memory=strict`, `--memory=provenance`, `--memory=tsan`, `--memory=full`, composable `--sanitize=*` flags, and `--memory=off` let you choose the exact verification tier you need.
- Explicit OS-thread concurrency: polymorphic `@atomic_*` intrinsics with compile-time ordering validation, native OS threads (`pthread` on Linux/Android/macOS, `CreateThread` on Windows), `SpinLock`, 8-byte `Mutex` and `RWLock`, `CondVar`, `Semaphore`, `Barrier`, `Once`, cache-line-aligned adaptive spin-mutex `Channel[T]`, `ThreadPool`, and `parallel_for`. The PageMap slab allocator with OS-TLS `ThreadHeap` (owner-only reclamation, 64-shard fallback) and runtime verifier are thread-safe by default; `--single-threaded` compiles out their locks.
- Portable standard library (`std/`): `os`, `io`, `fmt`, `mem` (PageMap slab allocator, `Arena`, O(1) generational `Pool[T]`), `collections` (`Vec[T]`, `RingBuf[T]`, 16-way SIMD SwissTable `MapI64[V]`), `math`, `sync`, `net`, and `testing`, using direct syscalls on Linux and native platform libraries (`kernel32.dll`/`ws2_32.dll`, `libSystem.B.dylib`, Android `libc.so`) elsewhere.

## Repository Layout

```text
compiler/     Self-hosted ficshc sources (frontend, IR/optimizer, x86-64 & AArch64 backends, ELF/PE/Mach-O emitters)
std/          Standard library modules (os, io, fmt, mem, collections, math, sync, net, testing)
tests/        Regression suite (run_all.sh), memory/fuzz/cross-target tests, Win64 and macOS CI bundle builders
benchmarks/   24-workload / 6-toolchain & cross-version suite (run_evolution_suite.py, run_suite.py, suite/), toolchain/TSan suite, profiler (fsprof.fsc), MT scaling
scripts/      Multi-platform release packager (package_release.sh)
docs/         Guides, formal specs, benchmark methodology, and AI agent coding reference
assets/       Project logo (SVG, PNGs, favicon) and benchmark charts
build.sh      Self-hosting compiler build script (uses PREV_RELEASE)
AGENTS.md     Repository instructions for AI coding agents
```

## Benchmarks

Measured on an AMD Ryzen 7 7700X (`performance` governor, Linux `7.3.7` x86-64, pinned single-threaded `taskset -c 0` and 8-core MT `taskset -c 0..7`, separate compile phase + 7 interleaved execution rounds after warmup with verified checksums, median `IQR/median = 2.51%` across 932 timed cells and `2.63%` across `26.3.0.0`). Every FicshScript milestone (`v26.1.0.1`, `v26.1.2.2`, `v26.1.3.2`, `v26.2.0.0`, `v26.2.1.0`, `v26.2.1.3`, `v26.3.0.0`) and all five reference toolchains (`gcc 16.2`, `clang 23.1`, `rustc 1.100`, `go 1.27`, `V 0.5.2`) are compared across the same 24 workloads.

Full methodology, per-workload matrices, dispersion stats, extended toolchain/TSan/scaling/startup results, threat-model caveats, reproduction commands, and raw JSON/CSV datasets are in [docs/benchmark_methodology.md](docs/benchmark_methodology.md), [benchmarks/results/26.3.0.0_ryzen7700x_report.md](benchmarks/results/26.3.0.0_ryzen7700x_report.md), and [benchmarks/results/26.3.0.0_ryzen7700x_toolchain_report.md](benchmarks/results/26.3.0.0_ryzen7700x_toolchain_report.md).

![FicshScript Compiler Evolution & Multi-Language Benchmarks (v26.1.0.1 to v26.3.0.0)](assets/benchmark_26_3_0_0_evolution.png)

Grand geometric mean across all 6 domains (`Clang 23.1 -O3 = 1.00x`, equal category weight, lower is faster):

| Language / Compiler | Grand Geomean | Numeric | Int & Ctrl | Data Structs | Strings & Mem | Alloc & Dispatch | MT & Net | Mean Compile (24 srcs) | Median / Peak RSS |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `ficshc 26.1.0.1` `-O2 --memory=off` | 2.58x | 1.54x | 2.22x | 5.86x | 4.03x | 2.31x | 1.60x | 7.8 ms | 2.4 / 36.0 MB |
| `ficshc 26.1.0.1` `-O2 --memory=fast` | 2.75x | 1.54x | 2.29x | 7.14x | 4.02x | 2.62x | 1.62x | 11.3 ms | 2.5 / 36.0 MB |
| `ficshc 26.1.0.1` `-O2 --memory=strict` *(22/24)* | 12.59x | 40.64x | 7.24x | 9.48x | 30.97x | 12.97x | 3.55x | 12.3 ms | 2.1 / 36.0 MB |
| `ficshc 26.1.2.2` `-O2 --memory=off` | 1.71x | 1.51x | 2.16x | 1.50x | 2.14x | 2.07x | 1.16x | 10.2 ms | 2.2 / 36.0 MB |
| `ficshc 26.1.2.2` `-O2 --memory=fast` | 2.18x | 1.54x | 2.15x | 1.71x | 2.04x | 2.54x | 3.72x | 17.0 ms | 2.3 / 36.0 MB |
| `ficshc 26.1.2.2` `-O2 --memory=strict` *(23/24)* | 8.38x | 3.83x | 6.41x | 18.13x | 3.98x | 39.79x | 4.90x | 33.0 ms | 2.3 / 74.1 MB |
| `ficshc 26.1.3.2` `-O2 --memory=off` | 1.04x | 1.19x | 1.14x | 1.00x | 1.06x | 1.12x | 0.77x | 14.7 ms | 2.3 / 36.3 MB |
| `ficshc 26.1.3.2` `-O2 --memory=fast` | 1.08x | 1.19x | 1.16x | 1.09x | 1.06x | 1.27x | 0.76x | 23.3 ms | 2.4 / 36.3 MB |
| `ficshc 26.1.3.2` `-O2 --memory=strict` | 1.79x | 1.27x | 1.88x | 1.78x | 1.18x | 5.62x | 1.16x | 43.8 ms | 2.5 / 64.5 MB |
| `ficshc 26.2.0.0` `-O2 --memory=off` | 1.04x | 1.19x | 1.14x | 1.00x | 1.05x | 1.12x | 0.78x | 14.9 ms | 2.4 / 36.3 MB |
| `ficshc 26.2.0.0` `-O2 --memory=fast` | 1.08x | 1.20x | 1.16x | 1.11x | 1.07x | 1.25x | 0.77x | 22.4 ms | 2.4 / 36.3 MB |
| `ficshc 26.2.0.0` `-O2 --memory=strict` | 1.78x | 1.27x | 1.87x | 1.74x | 1.17x | 5.72x | 1.15x | 43.5 ms | 2.5 / 64.5 MB |
| `ficshc 26.2.1.0` `-O2 --memory=off` | 0.91x | 1.01x | 0.95x | 0.76x | 0.96x | 1.02x | 0.77x | 11.4 ms | 2.3 / 36.3 MB |
| `ficshc 26.2.1.0` `-O2 --memory=fast` | 0.90x | 1.01x | 0.98x | 0.71x | 0.96x | 1.02x | 0.76x | 17.9 ms | 2.4 / 36.3 MB |
| `ficshc 26.2.1.0` `-O2 --memory=strict` | 1.02x | 1.04x | 1.15x | 0.78x | 1.04x | 1.18x | 0.96x | 33.9 ms | 2.6 / 38.4 MB |
| `ficshc 26.2.1.3` `-O2 --memory=off` | 0.81x | 0.94x | 0.98x | 0.80x | 0.95x | 0.78x | 0.52x | 11.8 ms | 2.3 / 36.3 MB |
| `ficshc 26.2.1.3` `-O2 --memory=fast` | 0.80x | 0.94x | 0.97x | 0.72x | 0.96x | 0.81x | 0.51x | 18.6 ms | 2.4 / 36.3 MB |
| `ficshc 26.2.1.3` `-O2 --memory=strict` | 1.03x | 1.01x | 1.18x | 0.82x | 1.10x | 1.05x | 1.05x | 33.8 ms | 2.6 / 38.4 MB |
| **`ficshc 26.3.0.0` `-O2 --memory=fast` (default)** | **0.77x** | 0.93x | 0.84x | 0.69x | 0.93x | 0.82x | 0.51x | 17.6 ms | 2.4 / 36.3 MB |
| **`ficshc 26.3.0.0` `-O3 --memory=fast`** | **0.77x** | 0.93x | 0.83x | 0.69x | 0.92x | 0.82x | 0.52x | 17.5 ms | 2.4 / 36.3 MB |
| **`ficshc 26.3.0.0` `-O2 --memory=off`** | **0.78x** | 0.93x | 0.85x | 0.76x | 0.92x | 0.78x | 0.53x | 11.3 ms | 2.4 / 36.3 MB |
| **`ficshc 26.3.0.0` `-O2 --memory=verified`** | **0.95x** | 0.99x | 0.97x | 0.77x | 0.99x | 0.98x | 1.06x | 28.0 ms | 2.5 / 36.4 MB |
| **`ficshc 26.3.0.0` `-O2 --memory=strict`** | **1.00x** | 1.00x | 1.02x | 0.82x | 1.06x | 1.06x | 1.07x | 31.9 ms | 2.6 / 38.4 MB |
| **`ficshc 26.3.0.0` `-O2 --memory=provenance`** | **1.03x** | 1.04x | 0.99x | 0.79x | 1.06x | 1.09x | 1.28x | 32.0 ms | 2.6 / 38.4 MB |
| `clang 23.1 -O3` / `-O2` | 1.00x / 1.01x | 1.00x | 1.00x | 1.00x | 1.00x | 1.00x | 1.00x | 59.5 / 57.4 ms | 4.4 / 38.0 MB |
| `gcc 16.2 -O3` / `-O2` | 1.03x / 1.09x | 1.13x | 0.97x | 1.06x | 0.97x | 1.05x | 1.01x | 80.9 / 75.6 ms | 4.4 / 38.0 MB |
| `rustc 1.100 -O3` (safe) | 1.09x | 1.11x | 1.12x | 1.21x | 1.43x | 1.13x | 0.69x | 105.6 ms | 4.8 / 38.6 MB |
| `go 1.27` | 1.43x | 3.52x | 1.23x | 1.40x | 1.26x | 1.93x | 0.59x | 23.5 ms | 7.5 / 58.1 MB |
| `V 0.5.2 -prod` | 2.34x | 5.13x | 2.44x | 1.85x | 1.93x | 1.90x | 1.94x | 2,814.9 ms | 5.8 / 86.8 MB |
| `gcc 16.2 -O2` ASan+UBSan | 2.50x | 5.56x | 1.83x | 3.07x | 1.46x | 4.88x | 1.10x | 126.7 ms | 19.7 / 506.2 MB |
| `clang 23.1 -O2` ASan+UBSan | 2.79x | 7.04x | 2.24x | 3.76x | 1.55x | 4.65x | 1.11x | 142.0 ms | 17.8 / 507.1 MB |

From `v26.1.0.1` to `v26.3.0.0`, FicshScript improved by `3.30x` (`off`), `3.56x` (`fast`), `11.82x` (`strict`, 22-workload common subset), and `18.87x` (`provenance`, 23-workload common subset). From `v26.2.1.3` to `v26.3.0.0`, field-by-field SLF-friendly struct copies and partial struct-literal zeroing, multi-def IR cleanup (dead def removal, loop-entry vector hoisting, and back-edge copy coalescing), independent outer-loop interleaving (`--interleave`), internal register aggregate passing (up to 64 bytes), long-NOP loop-header alignment, and single-base-pointer IR/RA passes + indexed-token/first-byte lexing improved default `-O2 --memory=fast` from `0.80x` to `0.77x` Clang 23.1 `-O3` (`0.77x` `-O3 fast`, `0.78x` `off`, `0.95x` `verified`, `1.00x` `strict`, `1.03x` `provenance`) while keeping **all 6 domains below `1.00x`** in both `fast` and `off` — cutting `Int & Ctrl` from `0.97x` to `0.84x` (`19_chacha20_stream` down `42.6%` to `44.35 ms`, `0.55x` Clang `-O3`, ahead of GCC `-O3`'s `51.51 ms`), `Data Structs` from `0.72x` to `0.69x` (`11_ecs_pool` down `19.6%` to `24.26 ms`, `0.91x`, ahead of Clang and Rust), and `Strings & Mem` from `0.96x` to `0.93x` (`12_json_lex_parse` down `9.7%` to `11.67 ms`, `0.79x`), alongside lower mean compile time across every tier (`18.6 → 17.6 ms` `fast`, `33.8 → 31.9 ms` `strict`, `11.8 → 11.3 ms` `off`). In the extended `26.3.0.0` toolchain suite, `ficshc` self-hosts all 95 active compiler files (99 total, `93.0K` LOC) in `823.1 ms` (`113.0K LOC/s`; `301.2 ms` / `308.7K LOC/s` for `--check`), achieves `126.8 µs` cold startup (`114.2 µs` `--memory=off` in `5.3 KB` vs `282.9 µs` Clang, `283.8 µs` GCC, `395.9 µs` Rust), and runs data-race detection under `--memory=tsan` in `44.5 ms` (`18_mt_channel_pipeline`, `0.89x fs_fast`, `2.1 MB` RSS vs `1,074.7 ms` / `33.4 MB` Clang TSan) and `29.1 ms` (`23_mt_rwlock_atomic`, `1.01x fs_fast`, `2.2 MB` vs `428.5 ms` / `36.2 MB` Clang TSan). Note that `--memory=fast`, `--memory=verified`, `--memory=strict`, safe Rust, Go/V GC, and ASan+UBSan verify and enforce different memory and concurrency properties, and Go/V run scalar loops on explicit SIMD workloads `01`/`02`; see Section 5 of [docs/benchmark_methodology.md](docs/benchmark_methodology.md) for the full caveat list, per-workload matrix, and remaining gaps.

Multithreading scaling on `ficshc 26.2.1.0` (`./benchmarks/run_mt_benchmarks.sh`, Ryzen 7 7700X, pinned physical cores `0..7`, median of 5 trials):

| Threads | `parallel_for` (`--memory=fast`) | Pre-MT / Concurrent Allocator (`--memory=off`) | Pre-MT / Concurrent Allocator (`--memory=fast`) |
|---:|---:|---:|---:|
| 1 (pre-MT ST) | - | 7.24 ms (276.3 Mops/s) | 21.09 ms (94.8 Mops/s) |
| 1 (MT) | 112.33 ms (1.00x) | 18.27 ms (109.4 Mops/s) | 50.91 ms (39.2 Mops/s) |
| 2 | 61.20 ms (1.83x) | 18.63 ms (214.7 Mops/s, 1.96x) | 50.86 ms (78.6 Mops/s, 2.00x) |
| 4 | 30.98 ms (3.62x) | 18.79 ms (425.6 Mops/s, 3.89x) | 69.63 ms (114.8 Mops/s, 2.92x) |
| 8 | 15.16 ms (7.40x) | 19.12 ms (836.6 Mops/s, 7.64x) | 77.01 ms (207.7 Mops/s, 5.29x) |
| 16 (SMT, unpinned) | 7.73 ms (14.46x) | - | - |

*OS-TLS `ThreadHeap` with owner-only reclamation eliminates the prior 64-shard stack-hashing contention (`836.6 Mops/s` at 8 cores, `95%` scaling efficiency in `--memory=off`); see Section 6 of [docs/benchmark_methodology.md](docs/benchmark_methodology.md).*

Full tables, raw JSON/CSV data, and the Linux, native Windows, and Apple Silicon CI verification matrix are in [docs/benchmark_methodology.md](docs/benchmark_methodology.md).

## License

Copyright (c) 2026 Gavin

The FicshScript compiler, standard library, and toolchain are licensed under the **FicshScript Public License, Version 1.0 (FSPL-1.0)**. See [LICENSE.md](LICENSE.md) for the full text.

- Compiler and toolchain: distributed copies and modifications must keep source code available under FSPL-1.0 (Section 4).
- Compiled applications and Runtime Components: programs compiled with FicshScript, including incorporated Runtime Components (`std/` and `compiler/mem_rt/`), may be distributed under any license, including proprietary licenses, with no attribution or source disclosure requirement (Section 5).
- Independent implementations: separate implementations of the FicshScript language specification are not subject to FSPL-1.0 copyleft conditions (Section 6).

## Contributing

Pull requests require committing with sign-off (`git commit -s`) and agreeing to the [Contributor License Agreement](CLA.md), which affirms FSPL-1.0 Section 3.6 (you keep copyright while granting the public FSPL-1.0 license and the License Steward relicensing right). See [CONTRIBUTING.md](CONTRIBUTING.md) for details and verification commands.
