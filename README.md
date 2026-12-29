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

Write [GPU kernels](docs/gpu.md) alongside host code in the same `.fsc` program. `ficshc` emits native **AMD RDNA/CDNA** and **NVIDIA SASS** machine code, Vulkan SPIR-V, NVIDIA PTX, and Metal AIR bitcode directly. `std.gpu` loads the system driver at runtime.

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

Every `ficshc` binary can cross-compile to all six host targets out of the box:

| Target | Format | Output |
|---|---|---|
| `x86_64-linux` | ELF64 | Static or dynamic executables, `--shared` `.so` |
| `aarch64-linux` | ELF64 (64 KB aligned) | PIE executables, `--shared` `.so` |
| `aarch64-android` | ELF64 (16 KB aligned, Bionic) | PIE executables, JNI `--shared` `.so` |
| `x86_64-windows` | PE32+, COFF64 | Standalone `.exe` (with `.idata` imports), relocatable `--emit=obj` `.obj` |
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

FicshScript uses a 4-part calendar version (`YY.MAJOR.MINOR.PATCH`, currently `26.3.4.1`). Starting with `26.1.0.1`, `ficshc` compiles from the previous versioned release pinned in `PREV_RELEASE` and checks that `stage2` and `stage3` produce identical binaries.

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

# Export AVX2/FMA routines for a Windows x64 host with x86-64-v3 support
./build/ficshc --target=x86_64-windows --cpu=x86-64-v3 --emit=obj -O2 kernels.fsc -o kernels.obj
```

Mark public functions with `@export` and link the object with the host application's linker. Object builds can omit `main`. See the [agent guide](docs/agent_guide.md) for SIMD signatures and calling conventions.

To rebuild the compiler all the way from the original 252-byte hex0 seed without any prebuilt binary, start from tag [`v26.1.0.0`](https://github.com/FicshScript/FicshScript/releases/tag/v26.1.0.0) (the final from-scratch hex-bootstrapped release) and step forward along the `PREV_RELEASE` chain (including the `v26.1.3.2` syntax-transfer release):

```bash
git checkout v26.1.0.0 && ./bootstrap.sh && cp build/ficshc /tmp/ficshc-prev
# Step forward through each release tag referenced by PREV_RELEASE up to v26.1.3.2, then:
git checkout main && ./build.sh /tmp/ficshc-26.1.3.2
```

### GPU compute

`--target` selects the host and `--gpu` selects the device images. [Starting in 26.3.2.0](CHANGELOG.md#gpu-migration-from-26310), the default and `--gpu=auto` include **Vulkan 1.4 only**. Request native code, older Vulkan versions or a PTX fallback explicitly. Try [your first kernel](docs/getting_started.md#12-run-a-gpu-kernel), or use this [two-queue example](tests/gpu/j1_smoke.fsc) from the checkout:

```bash
# This test checks two invalid workgroup sizes, then prints "async ok" on success.
./build/ficshc --gpu=vulkan:1.4,vulkan:1.3,amd:gfx1101,nvidia:sm_89 tests/gpu/j1_smoke.fsc -o build/queues
./build/queues

# Emit a native NVIDIA cubin without needing a GPU or CUDA toolkit.
./build/ficshc --gpu=nvidia:sm_89 --gpu-emit-only --gpu-emit-dir=build/art tests/gpu/j1_smoke.fsc
```

**Hardware results:** Native AMD and Vulkan ran on a Radeon RX 7800 XT. On Vast.ai, **12 NVIDIA SM targets** from Pascal to Blackwell each passed 15 workloads as native SASS with no PTX in the executable and the same 15 in separate PTX builds. See the [hardware results and limits](docs/gpu.md#6-hardware-coverage) and [per-target support matrix](docs/gpu_support_matrix.json).

### Vulkan graphics

Build the [example scene](examples/vulkan_scene.fsc) to render a compute-generated
material, a shadow map and four instances. The offscreen program writes a PPM.
On Linux with X11, use the arrow keys to orbit and M to toggle mesh drawing
on supported devices.

```bash
./build/ficshc -O2 examples/vulkan_scene.fsc -o build/scene
./build/scene > build/scene.ppm
FICSH_SCENE_WINDOW=1 ./build/scene
```

See [Vulkan graphics](docs/vulkan_graphics.md) for the triangle, texture
uploads, [ray queries and pipelines](docs/vulkan_graphics.md#ray-tracing),
`std.gfx` commands, Vulkan versions and live driver coverage.

## Documentation

| Document | Contents |
|---|---|
| [Getting Started](docs/getting_started.md) | Installation, syntax, generics, memory, cross-compilation, C FFI, SIMD, inline asm, threads and a first GPU kernel |
| [Porting and Upgrading](docs/porting.md) | Changes since 26.3.3.1, code from C, Rust and Zig, choosing an error style |
| [Vulkan Graphics](docs/vulkan_graphics.md) | Shader stages, render passes, textures, mesh drawing, presentation and working examples |
| [GPU Compute](docs/gpu.md) | Complete examples, kernel intrinsics, async queues, target selection, hardware coverage, traps and verification tools |
| [Language Specification](docs/spec.md) | Type system, const generics, kernel attributes, execution domains, ABIs, CPU profiles, optimizer passes and CLI flags |
| [Standard Library](docs/stdlib.md) | API reference for `std.os`, `fs`, `dynlib`, `env`, `process`, `io`, `fmt`, `mem`, `collections`, `math`, `sync`, `net`, `result`, `testing`, [`gfx`](docs/stdlib.md#stdgfx) and [`gpu`](docs/stdlib.md#stdgpu) |
| [CLI, Memory Verification & Optimization](docs/cli_and_memory.md) | Build recipes, ownership contracts, `--memory=*`, `--cpu=*`, `--gpu=*` and inspection tools |
| [Source tools](docs/source_tools.md) | Semantic queries, checked rename, repairs, incremental builds and native source debugging |
| [Concurrency Specification](docs/concurrency.md) | Memory model, atomics, thread-safe allocation, GPU barriers and queue ordering |
| [AI Agent Coding Guide](docs/agent_guide.md) | Compact language, stdlib, and compiler-rule reference designed for AI coding agents writing FicshScript |
| [Benchmark Methodology](docs/benchmark_methodology.md) | 36-workload / 6-toolchain protocol, extended toolchain/TSan/startup suite, dispersion stats, caveats, and CI matrix |

## Overview

Language and toolchain highlights:

- Explicit systems control: raw `*T`, `*const T`, and `*noalias T` pointers, `@packed` and `@align(N)` structs, unions, `sizeof`/`alignof`/`offsetof`, `defer`, `@syscall(...)`, `@intrinsics`, and raw `asm { db/dw }`.
- Ergonomics without a runtime: monomorphized generics with call-site type inference (`struct Vec[T]`, `fn swap[T]`), local array literals (`[1, 2, 3]`), `const` strings and `\xHH` escapes, compile-time binary embeds (`@embed_bytes`), `match`, `loop`, `for` over ranges (`lo..hi by step rev`) and slices/arrays, bounds-checked `[]T` and `[]const T` slices with `[..]` / `[lo..]` / `[..hi]` shorthands, unified `when ... else when` conditional compilation (including conditional `import`s and `memory`/`sanitize` predicates), qualified imports (`import a.b as alias`), pure-integer IEEE-754 constant folding, and variadic C FFI (`...`).
- Optimizing compiler (`-O0` through `-O3`, `-Os`, `-Oz`): SSA-style IR with SROA, `mem2reg`, constant folding, dominator-tree GVN/CSE, copy propagation, DCE, multi-def cleanup, Phase 1.5 and Phase 2 cost-aware inlining, self tail-recursion elimination, branchless if-conversion, 1-LEA jump tables, loop inversion, guarded LICM and invariant check hoisting, exact 64-bit constant division lowering, SIB folding, bounded unrolling, unroll-and-jam, outer-iteration loop interleaving (`--interleave`), loop auto-vectorization + `f64x2` and 4-lane SLP vectorization (SSE2, AVX2, or NEON with runtime alias guards and strict IEEE-754 semantics by default), internal register aggregate passing (up to 64 B on x86-64 Linux/macOS), call-graph DCE with demand runtime synthesis, loop-weighted linear-scan register allocation, and out-of-line cold trap stubs.
- Capability-based CPU profiles: `--cpu=baseline` is the default and stays strictly within x86-64 SSE/SSE2/SSE3 (2008+ CPUs) or ARMv8.0-A (Cortex-A53 errata safe, no LSE, `x18` reserved). Higher tiers (`x86-64-v2`, `x86-64-v3`, `lse`/`apple-m1`, `native`) are explicit opt-in.
- Static and tiered runtime memory verification on by default: a CFG and interprocedural static auditor checks `@alloc`/`@free`/`@consume`/`@realloc`, resource (`fd`/`socket`), lock, and concurrency flows, generates sparse Pentagon range proofs, and elides provably redundant checks (inspectable via `--mem-report`). At runtime, `--memory=fast` (default), `--memory=verified`, `--memory=strict`, `--memory=provenance`, `--memory=tsan`, `--memory=full`, composable `--sanitize=*` flags, and `--memory=off` let you choose the exact verification tier you need.
- Explicit OS-thread concurrency: polymorphic `@atomic_*` intrinsics with compile-time ordering validation, native OS threads (`pthread` on Linux/Android/macOS, `CreateThread` on Windows), `SpinLock`, 8-byte `Mutex` and `RWLock`, `CondVar`, `Semaphore`, `Barrier`, `Once`, cache-line-aligned adaptive spin-mutex `Channel[T]`, `ThreadPool`, and `parallel_for`. The PageMap slab allocator with OS-TLS `ThreadHeap` (owner-only reclamation, 64-shard fallback) and runtime verifier are thread-safe by default; `--single-threaded` compiles out their locks.
- Portable standard library (`std/`): `os`, `fs`, `dynlib`, `env`, `process`, `io`, `fmt`, `mem` (PageMap slab allocator, `Arena`, O(1) generational `Pool[T]`), `collections` (`Vec[T]`, `RingBuf[T]`, 16-way SIMD SwissTable `MapI64[V]`), `math`, `sync`, `net`, `result`, `testing`, `gfx` and `gpu`. On Linux, `os`, `fs`, `process`, `io`, `fmt`, `mem`, `collections`, `math`, `net`, and `testing` use direct syscalls with no `libc` dependency; `sync`, `dynlib`, `env`, and `gpu` load system libraries on demand.

## Repository Layout

```text
compiler/     Self-hosted ficshc sources (frontend, IR/optimizers, CPU and GPU backends, native emitters)
std/          Standard library modules including the GPU runtime (gpu.fsc)
tests/        Regression, memory, fuzz, cross-target and GPU tests; host and GPU CI bundle builders
benchmarks/   36-workload / 6-toolchain & cross-version suite, toolchain/TSan suite, profiler, MT scaling and GPU workloads
tools/        GPU object verifiers, instruction simulators and ISA data
scripts/      Multi-platform release packager (package_release.sh)
docs/         Guides, formal specs, benchmark methodology, and AI agent coding reference
assets/       Project logo (SVG, PNGs, favicon) and benchmark charts
build.sh      Self-hosting compiler build script (uses PREV_RELEASE)
AGENTS.md     Repository instructions for AI coding agents
```

## Benchmarks

Measured on an AMD Ryzen 7 7700X (`performance` governor, Linux `7.3.7` x86-64, pinned single-threaded `taskset -c 0` and 8-core MT `taskset -c 0..7`, separate compile phase + 7 interleaved execution rounds after warmup with verified checksums, median `IQR/median = 0.70%` across 1,428 timed cells and `0.73%` across `26.3.1.0`). Every FicshScript milestone (`v26.1.0.1`, `v26.1.2.2`, `v26.1.3.2`, `v26.2.0.0`, `v26.2.1.0`, `v26.2.1.3`, `v26.3.0.0`, `v26.3.1.0`) and all five reference toolchains (`gcc 16.2`, `clang 23.1`, `rustc 1.100`, `go 1.27`, `V 0.5.2`) are compared across all 36 workloads.

Full methodology, per-workload matrices, dispersion stats, extended toolchain/TSan/scaling/startup results, threat-model caveats, reproduction commands, and raw JSON/CSV datasets are in [docs/benchmark_methodology.md](docs/benchmark_methodology.md), [benchmarks/results/26.3.1.0_ryzen7700x_report.md](benchmarks/results/26.3.1.0_ryzen7700x_report.md), and [benchmarks/results/26.3.0.0_ryzen7700x_toolchain_report.md](benchmarks/results/26.3.0.0_ryzen7700x_toolchain_report.md).

![FicshScript Compiler Evolution & Multi-Language Benchmarks (v26.1.0.1 to v26.3.1.0)](assets/benchmark_26_3_1_0_evolution.png)

Grand geometric mean across all 6 domains (`Clang 23.1 -O3 = 1.00x`, equal category weight, lower is faster):

| Language / Compiler | Grand Geomean | Numeric | Int & Ctrl | Data Structs | Strings & Mem | Alloc & Dispatch | MT & Net | Mean Compile (36 srcs) | Median / Peak RSS |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `ficshc 26.1.0.1` `-O2 --memory=off` *(25/36)* | 2.47x | 1.59x | 2.21x | 5.64x | 3.24x | 2.47x | 1.44x | 6.8 ms | 2.4 / 36.0 MB |
| `ficshc 26.1.0.1` `-O2 --memory=fast` *(25/36)* | 2.61x | 1.59x | 2.28x | 6.74x | 3.24x | 2.74x | 1.46x | 9.9 ms | 2.5 / 36.0 MB |
| `ficshc 26.1.0.1` `-O2 --memory=strict` *(23/36)* | 12.60x | 41.94x | 7.03x | 8.32x | 18.55x | 21.18x | 4.16x | 10.8 ms | 2.1 / 36.1 MB |
| `ficshc 26.1.2.2` `-O2 --memory=off` *(26/36)* | 1.66x | 1.56x | 2.15x | 1.41x | 1.94x | 2.09x | 1.11x | 9.0 ms | 2.7 / 193.7 MB |
| `ficshc 26.1.2.2` `-O2 --memory=fast` *(26/36)* | 2.00x | 1.59x | 2.14x | 1.65x | 1.89x | 2.56x | 2.39x | 15.0 ms | 2.9 / 193.7 MB |
| `ficshc 26.1.2.2` `-O2 --memory=strict` *(24/36)* | 7.73x | 3.90x | 6.36x | 16.47x | 3.19x | 35.44x | 4.64x | 29.6 ms | 2.4 / 74.1 MB |
| `ficshc 26.1.3.2` `-O2 --memory=off` *(34/36)* | 1.09x | 1.24x | 1.20x | 1.01x | 1.10x | 1.26x | 0.79x | 14.1 ms | 5.4 / 193.6 MB |
| `ficshc 26.1.3.2` `-O2 --memory=fast` *(34/36)* | 1.13x | 1.29x | 1.22x | 1.09x | 1.10x | 1.36x | 0.79x | 21.9 ms | 5.5 / 193.8 MB |
| `ficshc 26.1.3.2` `-O2 --memory=strict` *(34/36)* | 2.10x | 2.01x | 1.88x | 1.71x | 1.69x | 4.89x | 1.61x | 40.9 ms | 5.5 / 194.0 MB |
| `ficshc 26.2.0.0` `-O2 --memory=off` *(34/36)* | 1.09x | 1.24x | 1.20x | 1.01x | 1.10x | 1.27x | 0.79x | 13.6 ms | 5.4 / 193.8 MB |
| `ficshc 26.2.0.0` `-O2 --memory=fast` *(34/36)* | 1.13x | 1.29x | 1.22x | 1.10x | 1.10x | 1.35x | 0.79x | 21.3 ms | 5.5 / 193.8 MB |
| `ficshc 26.2.0.0` `-O2 --memory=strict` *(34/36)* | 2.10x | 2.01x | 1.88x | 1.72x | 1.69x | 4.90x | 1.61x | 39.5 ms | 5.4 / 194.0 MB |
| `ficshc 26.2.1.0` `-O2 --memory=off` *(34/36)* | 1.01x | 1.19x | 1.07x | 0.82x | 1.05x | 1.22x | 0.81x | 11.8 ms | 5.5 / 193.7 MB |
| `ficshc 26.2.1.0` `-O2 --memory=fast` *(34/36)* | 1.01x | 1.22x | 1.10x | 0.75x | 1.05x | 1.25x | 0.81x | 18.4 ms | 4.4 / 193.8 MB |
| `ficshc 26.2.1.0` `-O2 --memory=strict` *(34/36)* | 1.33x | 1.65x | 1.26x | 0.82x | 1.38x | 1.52x | 1.53x | 35.3 ms | 4.5 / 194.1 MB |
| `ficshc 26.2.1.3` `-O2 --memory=off` *(35/36)* | 0.92x | 1.13x | 1.06x | 0.87x | 1.01x | 0.96x | 0.59x | 11.6 ms | 5.9 / 193.8 MB |
| `ficshc 26.2.1.3` `-O2 --memory=fast` *(35/36)* | 0.91x | 1.15x | 1.05x | 0.79x | 1.01x | 1.00x | 0.59x | 18.1 ms | 4.9 / 193.7 MB |
| `ficshc 26.2.1.3` `-O2 --memory=strict` *(35/36)* | 1.35x | 1.60x | 1.26x | 0.97x | 1.42x | 1.37x | 1.60x | 34.2 ms | 4.9 / 194.1 MB |
| `ficshc 26.3.0.0` `-O2 --memory=off` | 0.88x | 1.13x | 0.93x | 0.81x | 0.98x | 0.97x | 0.59x | 11.0 ms | 6.3 / 193.7 MB |
| `ficshc 26.3.0.0` `-O2 --memory=fast` | 0.88x | 1.15x | 0.92x | 0.75x | 0.98x | 1.00x | 0.58x | 17.1 ms | 5.4 / 193.7 MB |
| `ficshc 26.3.0.0` `-O2 --memory=strict` | 1.30x | 1.61x | 1.11x | 0.92x | 1.37x | 1.35x | 1.60x | 32.2 ms | 5.5 / 194.2 MB |
| **`ficshc 26.3.1.0` `-O2 --memory=fast` (default)** | **0.85x** | 1.00x | 0.92x | 0.75x | 0.98x | 0.97x | 0.59x | **23.2 ms** | **5.4 / 193.7 MB** |
| **`ficshc 26.3.1.0` `-O3 --memory=fast`** | **0.85x** | 1.00x | 0.92x | 0.75x | 0.98x | 0.98x | 0.59x | **23.1 ms** | **5.4 / 193.8 MB** |
| **`ficshc 26.3.1.0` `-O2 --memory=off`** | **0.86x** | 1.00x | 0.93x | 0.80x | 0.98x | 0.93x | 0.59x | **15.8 ms** | **6.5 / 193.6 MB** |
| **`ficshc 26.3.1.0` `-O2 --memory=verified`** | **1.14x** | 1.17x | 1.06x | 0.90x | 1.28x | 1.16x | 1.29x | **35.4 ms** | **5.5 / 194.2 MB** |
| **`ficshc 26.3.1.0` `-O2 --memory=strict`** | **1.20x** | 1.38x | 1.10x | 0.92x | 1.31x | 1.22x | 1.30x | **41.1 ms** | **5.5 / 194.2 MB** |
| **`ficshc 26.3.1.0` `-O2 --memory=provenance`** | **1.25x** | 1.41x | 1.21x | 0.93x | 1.29x | 1.26x | 1.52x | **41.1 ms** | **5.5 / 194.3 MB** |
| `clang 23.1 -O3` / `-O2` | 1.00x / 1.01x | 1.00x | 1.00x | 1.00x | 1.00x | 1.00x | 1.00x | 59.7 / 57.5 ms | 6.4 / 193.9 MB |
| `gcc 16.2 -O3` / `-O2` | 1.03x / 1.06x | 1.07x | 1.00x | 1.05x | 0.98x | 1.06x | 0.99x | 86.0 / 74.6 ms | 6.4 / 194.0 MB |
| `rustc 1.100 -O3` (safe) | 1.04x | 1.08x | 1.12x | 1.10x | 1.20x | 1.09x | 0.73x | 102.6 ms | 6.8 / 194.4 MB |
| `go 1.27` | 1.35x | 2.77x | 1.28x | 1.23x | 1.15x | 1.86x | 0.64x | 20.3 ms | 10.0 / 198.1 MB |
| `V 0.5.2 -prod` | 2.07x | 4.61x | 2.19x | 1.61x | 1.56x | 1.84x | 1.69x | 2,542.6 ms | 9.7 / 195.1 MB |
| `gcc 16.2 -O2` ASan+UBSan | 2.29x | 4.61x | 1.83x | 2.56x | 1.56x | 3.96x | 1.09x | 142.6 ms | 23.5 / 506.2 MB |
| `clang 23.1 -O2` ASan+UBSan | 2.51x | 5.41x | 2.08x | 3.15x | 1.63x | 3.92x | 1.09x | 142.6 ms | 21.2 / 505.7 MB |

On the 36-workload suite, apples-to-apples common-subset speedups from `v26.1.0.1` to `v26.3.1.0` reach `3.04x` (`off`, 25/36), `3.24x` (`fast`, 25/36), `11.82x` (`strict`, 23/36), and `14.38x` (`provenance`, 23/36). From `v26.3.0.0` to `v26.3.1.0`, constant function-pointer specialization (`fnptr-spec`), loop-counter/stencil vectorization & check hoisting, and multithreaded range-versioned loop preservation improved default `-O2 --memory=fast` from `0.88x` to **`0.85x`** Clang 23.1 `-O3` (`0.85x` `-O3 fast`, `0.86x` `off`, `1.14x` `verified`, `1.20x` `strict` down from `1.30x`, `1.25x` `provenance` down from `1.35x`) while keeping **all 6 domains `<= 1.00x`** in both `fast` and `off` — cutting `30_slice_stencil_2d` by `72.3%` (`11.61 → 3.22 ms`, `0.94x` vs Clang `-O3`'s `3.42 ms`, and `strict` `54.77 → 14.41 ms`), `33_mt_parallel_radix` `strict` by `61.7%` (`807.15 → 309.15 ms`), and `36_generic_monomorph` by `14.4%` (`72.72 → 62.24 ms`, `strict` `115.50 → 70.47 ms`). In the `26.3.0.0` extended toolchain suite (24-workload / compiler suite), `ficshc` self-hosts all 95 active compiler files (99 total, `93.0K` LOC) in `823.1 ms` (`113.0K LOC/s`; `301.2 ms` / `308.7K LOC/s` for `--check`), achieves `126.8 µs` cold startup (`114.2 µs` `--memory=off` in `5.3 KB` vs `282.9 µs` Clang, `283.8 µs` GCC, `395.9 µs` Rust), and runs data-race detection under `--memory=tsan` in `44.5 ms` (`18_mt_channel_pipeline`, `0.89x fs_fast`, `2.1 MB` RSS vs `1,074.7 ms` / `33.4 MB` Clang TSan) and `29.1 ms` (`23_mt_rwlock_atomic`, `1.01x fs_fast`, `2.2 MB` vs `428.5 ms` / `36.2 MB` Clang TSan). Note that `--memory=fast`, `--memory=verified`, `--memory=strict`, safe Rust, Go/V GC, and ASan+UBSan verify and enforce different memory and concurrency properties, and Go/V run scalar loops on explicit SIMD workloads `01`/`02`; see Section 5 of [docs/benchmark_methodology.md](docs/benchmark_methodology.md) for the full caveat list, per-workload matrix, and remaining gaps.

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
