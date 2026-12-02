# Compiler CLI, Memory Verification & Optimization Guide

This guide explains how to configure `ficshc` for day-to-day development, deep memory debugging, maximum native performance, minimum binary size, and cross-compilation.

---

## 1. Common Build Recipes

| Goal | Command |
|---|---|
| **Default (safe + fast, portable 2008+ x86-64)** | `./build/ficshc app.fs -o app` *(implies `-O2 --cpu=baseline --memory=fast`)* |
| **Fastest compile + unoptimized debugging** | `./build/ficshc -O0 app.fs -o app` |
| **Deep memory bug hunt (UAF + heap OOB)** | `./build/ficshc -O2 --memory=strict app.fs -o app` |
| **Pointer-arithmetic provenance hunt** | `./build/ficshc -O2 --memory=provenance app.fs -o app` |
| **Maximum host-native throughput** | `./build/ficshc -O3 --cpu=native --memory=fast app.fs -o app` |
| **Bare-metal zero-check throughput** | `./build/ficshc -O3 --cpu=native --memory=off app.fs -o app` |
| **Single-threaded (compile out heap/verifier locks)** | `./build/ficshc -O2 --single-threaded app.fs -o app` |
| **Smallest executable size (stripped)** | `./build/ficshc -Oz app.fs -o app` |
| **Cross-compile native Windows `.exe` from Linux** | `./build/ficshc --target=x86_64-windows -O2 app.fs -o app.exe` |
| **Inspect optimizer & check-elimination stats** | `./build/ficshc -O2 --opt-report --time-passes app.fs -o app` |

---

## 2. Static CFG Memory Auditor (`@alloc`, `@free`, `@consume`, `@realloc`)

Every compile runs a fast intra-procedural control-flow graph (CFG) allocation-flow auditor (< 2% of `-O2` compile time). It tracks allocations across branches, local pointer aliases, and `if p == null` null-guard paths without requiring lifetime annotations or borrow rules.

### Hard Compile Errors vs. Warnings

- **Hard compile error** (definite bug on *all* paths):
  - Unconditional memory leak (`heap_alloc` never freed or returned).
  - Definite double-free (`heap_free(p)` called twice).
  - Definite use-after-free (dereferencing or indexing `p` after `heap_free(p)`).
  - Returning the address of a local stack variable (`return &local`).
- **Compiler warning** (ambiguous path — e.g. freed only on one branch of an `if`):
  - Printed to stderr; promote warnings to errors in CI with `--mem-warnings-as-errors`.
  - Bypass the static auditor completely with `--no-mem-audit`.

### Annotating Custom Allocators & Ownership Wrappers

`std.mem` (`heap_alloc`, `heap_free`, `heap_realloc`) and standard C externs (`malloc`, `calloc`, `free`, `realloc`) are recognized automatically. For your own APIs, pick the annotation matching the function's role:

- **`@alloc`**, **`@free(i)`**, **`@realloc(i)`**: Use on **allocator primitives** (e.g., custom allocators built on `os_mmap`/`os_munmap` or third-party C FFI `extern` allocators). Both the static auditor *and* the runtime verifier hook calls to these functions.
- **`@consume(i)`**: Use on **ownership-taking wrappers** that receive an already-allocated pointer (e.g., from `heap_alloc`) and either store it or call `heap_free` internally. This satisfies the static auditor at the call site without double-hooking the runtime free tracker.

```ficsh
import std.os
import std.mem

// Custom OS-backed allocator primitive: tracked by both static auditor & runtime verifier
@alloc
fn page_alloc(bytes: i64) -> *u8 {
    return os_mmap(bytes)
}

@free(0)
fn page_free(p: *u8, bytes: i64) {
    os_munmap(p, bytes)
}

// Ownership-taking wrapper around heap_free: use @consume(0)
@consume(0)
fn release_buffer(p: *u8) {
    heap_free(p)
}
```

- Argument indices in `@free(i)`, `@consume(i)`, and `@realloc(i)` are **0-based**.
- Unannotated calls like `inspect(p)` are treated as **non-consuming reads** — you can pass raw pointers freely without fighting the compiler.

---

## 3. Tiered Runtime Memory Verification (`--memory=*`)

Runtime memory verification is orthogonal to optimization level (`-O0` through `-O3`/`-Os`/`-Oz`) and CPU profile. All runtime traps print a diagnostic message to stderr and abort with exit code **`134`**.

| Mode | Checks Performed | Typical Overhead | Recommended Use |
|---|---|---|---|
| `--memory=fast` *(default)* | Slice & subslice bounds traps, null-pointer dereference traps, O(1) double-free & invalid-free traps, and exit leak summary. Redundant null/bounds checks are hoisted or eliminated when provably safe. | **~0.2%–1.6%** on compute | Everyday development & production releases |
| `--memory=strict` | Everything in `fast`, plus compiler-emitted `MemCheck` on heap loads/stores, fast `[min, max)` bypass for external FFI/stack pointers, `0xDD` freed-memory poisoning, quarantine UAF traps, and heap buffer overflow traps. | ~15–20× on pointer-heavy churn | Test suites, fuzzing, hunting UAF / heap OOB |
| `--memory=provenance` | Everything in `strict`, plus spatial + temporal pointer-arithmetic provenance verification (`ProvCheck`), catching cross-object pointer escapes like `a + (b - a)`. | ~20–25× on pointer-heavy churn | Auditing raw pointer arithmetic & unsafe FFI boundaries |
| `--memory=off` | Zero checks, zero hooks, zero runtime verifier tables emitted. | **0%** | Explicit bare-metal opt-out after verification |

### Example Debugging Workflow

Suppose a complex pointer-heavy program misbehaves under `--memory=fast`:

```bash
# Step 1: Catch heap UAF and heap buffer overflows immediately
./build/ficshc -O2 --memory=strict my_app.fs -o my_app_strict
./my_app_strict

# Step 2: Catch cross-object pointer-arithmetic escapes
./build/ficshc -O2 --memory=provenance my_app.fs -o my_app_prov
./my_app_prov
```

When a trap fires, stderr reports the exact bug class (for example: `slice index out of bounds`, `double-free detected`, `strict use-after-free detected`, or `provenance out-of-bounds pointer escape`) and exits with code `134`.

---

## 4. Optimization Levels, CPU Profiles & `--fast-math`

### Optimization Levels (`-O*`)

| Flag | When to Use |
|---|---|
| `-O0` | Fastest compile time (~270K LOC/s), direct unoptimized codegen for step-by-step `gdb` debugging. |
| `-O1` | Fast baseline optimization (`mem2reg`, constant folding, CSE, DCE, copy-prop, linear-scan RA). |
| `-O2` *(default)* | Production balance: adds cost-aware inlining, SIB folding, loop inversion, guarded LICM & check hoisting, exact 64-bit constant division lowering, lightweight auto-vectorization (SSE2 or AVX2 with runtime alias guards), bounded `2×` unrolling, 32-byte loop alignment, and cold trap stubs. |
| `-O3` | Maximum throughput: widens inlining budget and bounded `4×` loop unrolling (including unrolled vectorized loops). |
| `-Os` | Size-conscious optimization (keeps LICM/inlining/SIB, disables code-expanding unrolling/autovec/loop padding). |
| `-Oz` | Minimum executable size: minimal size-preserving passes, 1-byte function packing, and stripped `.symtab`/COFF symbols. |

### CPU Target Profiles (`--cpu=*`)

| Flag | ISA Guarantee | Notes |
|---|---|---|
| `--cpu=baseline` *(default)* | x86-64 + SSE + SSE2 + SSE3 only | Guaranteed to run on 2008+ Intel/AMD 64-bit CPUs. Auto-vectorizes using SSE2. |
| `--cpu=x86-64-v2` | + SSSE3, SSE4.1, SSE4.2, POPCNT, CMPXCHG16B | Enables `popcnt` inline asm and `pmulld`. |
| `--cpu=x86-64-v3` | + AVX, AVX2, FMA3, BMI1/2, LZCNT, MOVBE, F16C | Enables 256-bit `f32x8`/`i32x8`, `f32x8.fma`, AVX2 auto-vectorization, `lzcnt`/`tzcnt`. |
| `--cpu=native` | Queries host `CPUID` + OS `XGETBV(0)` | Uses the highest profile supported by the build machine. |

- **Strict IEEE-754 by default:** `ficshc` never fuses `a * b + c` into FMA or reassociates floating-point math unless you pass `--fast-math` (and target a profile with FMA).
- **Single-threaded executables:** Pass `--single-threaded` to compile out all allocator and runtime-verifier locks (`@cfg(threading == "single")`). Do not spawn threads or call `mem_enable_mt()` in binaries built with `--single-threaded`.

---

## 5. Compiler Introspection & Debugging

### Optimization & Timing Reports

```bash
./build/ficshc -O2 --opt-report --time-passes my_app.fs -o my_app
```

`--opt-report` prints exact counts of pre/post-optimization IR instructions, `mem2reg` promotions, inlined calls, LICM hoists, auto-vectorized loops, eliminated/hoisted `NullTrap` and `BoundsTrap` checks, register assignments vs. spills, and emitted `.text` bytes.

### IR & Machine Code Dumps

- `--dump-ir` (or `--dump-ir=pre`, `--dump-ir=post`, `--dump-ir=all`) dumps FicshScript's architecture-independent SSA-style IR to stderr.
- `--dump-asm` prints per-function emitted machine-code sizes and bytes.

### Native Debug Symbols (`objdump` / `gdb`)

Linux ELF64 executables emitted by `ficshc` (except `-Oz`) include a full native `.symtab` / `.strtab` symbol table, so standard system tools work out of the box:

```bash
objdump -t my_app | grep main
objdump -d my_app | awk '/<main>:/,/^$/'
gdb ./my_app
```
