# Getting Started with FicshScript

FicshScript is a standalone, C-like native x86-64 systems programming language with unrestricted raw pointers, explicit manual memory management, first-class SIMD and multithreading, and built-in static + tiered runtime memory verification (enabled by default, without a borrow checker or garbage collector).

This guide walks you from building the compiler to writing real Linux and Windows programs.

---

## 1. Installing or Building the Compiler

### Option A: Prebuilt Release Binaries

Download the archive for your OS from the [FicshScript Releases](https://github.com/FicshScript/FicshScript/releases) page (`ficshscript-26.1.0.1-<os>-<arch>.*`) and extract it. Bundles include `std/` right next to the compiler binary:

- **Linux / macOS:** `./ficshc hello.fs -o hello`
- **Windows (PowerShell / cmd):** `.\ficshc.exe hello.fs -o hello.exe` *(defaults to `--target=x86_64-windows`; pass `--target=...` to cross-compile for Linux, macOS, or Android)*

### Option B: Build from Source

Starting with **`26.1.0.1`**, FicshScript compiles directly from the previous versioned `ficshc` release (pinned in `PREV_RELEASE`, verified by SHA-256) via `./build.sh`:

```bash
git clone https://github.com/FicshScript/FicshScript.git
cd FicshScript
./build.sh --fetch                     # Downloads verified previous release & proves stage2 == stage3
# Or pass an explicit local compiler: ./build.sh /path/to/ficshc-26.1.0.0
# (To rebuild completely from raw 252-byte hex bytes, start at tag v26.1.0.0 via ./bootstrap.sh)
```

This builds the self-hosted optimizing compiler at `./build/ficshc` (and proves `stage2 == stage3` bit-for-bit). To cross-compile the native Windows compiler (`build/win64_ci/ficshc.exe`) plus the full 25-binary Win64 suite from Linux, run `./tests/build_win64_suite.sh build/win64_ci`.

To verify everything on your machine (optional, takes ~20–30s):

```bash
./tests/run_all.sh
```

> **Note on imports:** `ficshc` automatically searches the directory of your input `.fs` file, the current working directory, and the `std/` tree next to the compiler binary. Add extra search roots with `-I <dir>`.

---

## 2. Hello, World! & CLI Arguments

Create `hello.fs`:

```ficsh
import std.io

fn main() -> i64 {
    io_println("Hello from FicshScript!")
    return 0
}
```

Compile and run:

```bash
./build/ficshc hello.fs -o hello
./hello
```

`ficshc` emits a standalone native Linux x86-64 ELF64 binary with **zero `libc` dependency** by default (`-O2 --cpu=baseline --memory=fast`).

### Reading Command-Line Arguments

`main` may optionally accept `(argc: i64, argv: **u8) -> i64`:

```ficsh
import std.io

fn main(argc: i64, argv: **u8) -> i64 {
    io_print("Argument count: ")
    io_print_i64(argc)
    io_println("")
    for i in 0..argc {
        io_print("  argv[")
        io_print_i64(i)
        io_print("] = ")
        io_println(argv[i])
    }
    return 0
}
```

---

## 3. Variables, Constants, Types & Casts

- `let` declares an immutable local binding (type can be inferred from the initializer).
- `var` declares a mutable local or global variable.
- `const` declares a compile-time constant (supports pure-integer IEEE-754 float folding).
- Numeric conversions are **explicit** using `as`.

```ficsh
import std.io

const TAU: f64 = 2.0 * 3.141592653589793
type Millis = i64

fn main() -> i64 {
    let x: i64 = 42
    var counter: i64 = 0
    counter += x

    let ratio: f32 = 3.5f32
    let whole: i64 = ratio as i64
    let byte_val: u8 = (counter & 0xFF) as u8

    let ok: bool = (whole == 3) && (byte_val == 42)
    if ok {
        io_print("TAU ≈ ")
        io_print_f64(TAU, 4)
        io_println("")
    }
    return 0
}
```

### Primitive Types

| Category | Types |
|---|---|
| Signed integers | `i8`, `i16`, `i32`, `i64`, `isize` |
| Unsigned integers | `u8`, `u16`, `u32`, `u64`, `usize` |
| Floating-point | `f32` (`1.5f32`), `f64` (`1.5`, default float literal) |
| Boolean & Void | `bool` (`true`, `false`), `void` |
| Raw pointers | `*T`, `*const T`, `*noalias T` (`null`) |
| Arrays & Slices | `[N]T`, `[]T` (`{ ptr: *T, len: i64 }`) |
| 128-bit SIMD (baseline) | `f32x4`, `f64x2`, `i32x4`, `u32x4`, `u8x16` |
| 256-bit SIMD (`x86-64-v3`) | `f32x8`, `i32x8` |

---

## 4. Control Flow, `match` & `defer`

FicshScript supports `if / else if / else`, `while`, half-open `for i in lo..hi` ranges, `match`, `break`, `continue`, `return`, and block-scoped LIFO `defer`:

```ficsh
import std.io

enum HttpStatus {
    Ok = 200,
    NotFound = 404,
    ServerError = 500,
}

fn describe(code: i64) -> *const u8 {
    var msg: *const u8 = "unknown"
    match code {
        HttpStatus.Ok => { msg = "ok" }
        400, 404 => { msg = "client error" }
        HttpStatus.ServerError => msg = "server error"
        _ => { msg = "other" }
    }
    return msg
}

fn main() -> i64 {
    defer io_println("3. runs on function exit (LIFO)")
    {
        defer io_println("1. runs when inner block exits")
        io_println("0. inside inner block")
    }
    io_print("2. status 404 -> ")
    io_println(describe(404))
    return 0
}
```

---

## 5. Structs, Unions, Layout Control, Slices & Function Pointers

You have full mechanical control over memory layout with `@packed`, `@align(N)`, `union`, `sizeof(T)`, `alignof(T)`, and `offsetof(T, field)`:

```ficsh
import std.io

@packed
struct PacketHeader {
    version: u8,
    id: u32,
    flags: u16,
}

@align(64)
struct CacheLineCounter {
    value: i64,
}

union FloatBits {
    f: f32,
    u: u32,
}

fn sum_slice(xs: []i64) -> i64 {
    var total: i64 = 0
    for i in 0..xs.len {
        total += xs[i]
    }
    return total
}

fn apply(a: i64, b: i64, op: fn(i64, i64) -> i64) -> i64 {
    return op(a, b)
}

fn add(a: i64, b: i64) -> i64 { return a + b }

fn main() -> i64 {
    // Layout introspection
    io_print("sizeof(PacketHeader) = "); io_print_i64(sizeof(PacketHeader)); io_println("")
    io_print("offsetof(id) = "); io_print_i64(offsetof(PacketHeader, id)); io_println("")
    io_print("alignof(CacheLineCounter) = "); io_print_i64(alignof(CacheLineCounter)); io_println("")

    // Union type-punning (exact IEEE-754 bits)
    var fb: FloatBits
    fb.f = 1.5f32
    io_print("1.5f32 bits = "); io_print_hex(fb.u as u64); io_println("")

    // Arrays & bounds-checked slices
    var nums: [6]i64
    for i in 0..6 { nums[i] = (i + 1) * 10 }
    let mid: []i64 = nums[1..4] // [20, 30, 40]
    io_print("slice sum = "); io_print_i64(sum_slice(mid)); io_println("")

    // Function pointers
    let f: fn(i64, i64) -> i64 = add
    io_print("apply(19, 23) = "); io_print_i64(apply(19, 23, f)); io_println("")
    return 0
}
```

---

## 6. Generics & Qualified Imports

Structs and functions support monomorphized parametric generics (`[T]`, `[A, B]`):

```ficsh
import std.io as io

struct Pair[A, B] {
    first: A,
    second: B,
}

fn swap[T](a: *T, b: *T) {
    let tmp: T = a[0]
    a[0] = b[0]
    b[0] = tmp
}

fn make_pair[A, B](a: A, b: B) -> Pair[A, B] {
    return Pair[A, B] { first: a, second: b }
}

fn main() -> i64 {
    var x: i64 = 10
    var y: i64 = 20
    swap[i64](&x, &y)

    let p = make_pair[i64, f64](x, 3.5)
    io.io_print("first="); io.io_print_i64(p.first)
    io.io_print(" second="); io.io_print_f64(p.second, 1); io.io_println("")
    return 0
}
```

---

## 7. Memory Management & Built-In Safety

FicshScript gives you manual C-style memory management via `std.mem` (`heap_alloc`/`heap_free`/`heap_realloc`, bump `Arena`, and generational `Pool[T]`) plus `std.collections` (`Vec[T]`, `RingBuf[T]`, `MapI64[V]`) — **while automatically checking for leaks, double-frees, null dereferences, and slice out-of-bounds bugs by default**.

```ficsh
import std.io
import std.mem
import std.collections

fn main() -> i64 {
    // 1. Dynamic Vec[i64] with defer cleanup
    var v: Vec[i64]
    vec_init[i64](&v, 8)
    defer vec_free[i64](&v)

    for i in 0..5 {
        vec_push[i64](&v, i * i)
    }
    let sl = vec_slice[i64](&v)
    io_print("Vec len="); io_print_i64(sl.len)
    io_print(" last="); io_print_i64(sl[sl.len - 1]); io_println("")

    // 2. Manual heap allocation (tracked by static auditor & runtime verifier)
    let buf = heap_alloc(64)
    if buf == null { return 1 }
    defer heap_free(buf)
    buf[0] = 'O' as u8
    buf[1] = 'K' as u8
    buf[2] = 0 as u8
    io_println(buf)

    // 3. Fast Arena bump allocator (O(1) reset, zero per-object frees)
    var arena: Arena
    arena_init(&arena, 4096)
    defer arena_destroy(&arena)
    let scratch = arena_push(&arena, 128, 16) as *i64
    scratch[0] = 777
    io_print("Arena value="); io_print_i64(scratch[0]); io_println("")
    return 0
}
```

If you forget `heap_free(buf)`, double-free a pointer, or index past `sl.len`:
- **At compile time**: the static CFG auditor rejects definite leaks, double-frees, use-after-frees, and stack-address escapes.
- **At runtime (`--memory=fast`, default)**: slice bounds, null dereferences, double/invalid frees, and exit leaks trap immediately with exit code `134` and source locations.
- **Deep debugging**: compile with `--memory=strict` (heap UAF + buffer overflow) or `--memory=provenance` (cross-object pointer escape detection).
- **Bare-metal opt-out**: compile with `--memory=off` when you explicitly want zero runtime checks.

See [docs/cli_and_memory.md](cli_and_memory.md) for the complete memory verification workflow.

---

## 8. Conditional Compilation & Cross-Compiling to Windows

Use `@cfg(...)` on declarations and `comptime if` inside functions to branch on OS, CPU profile, ISA feature, or threading mode:

```ficsh
import std.io

@cfg(os == "linux")
fn os_name() -> *const u8 { return "Linux x86-64" }

@cfg(os == "windows")
fn os_name() -> *const u8 { return "Windows x86-64" }

fn main() -> i64 {
    io_print("Running on: ")
    io_println(os_name())

    comptime if threading == "single" {
        io_println("Build mode: single-threaded (allocator locks compiled out)")
    } else {
        io_println("Build mode: multithreading-ready")
    }
    return 0
}
```

Compile the exact same source file for **both Linux and Windows straight from Linux** (no MinGW or Wine needed to build):

```bash
# Native Linux ELF64
./build/ficshc platform.fs -o platform

# Native Windows PE32+ .exe (cross-compiled directly from Linux!)
./build/ficshc --target=x86_64-windows platform.fs -o platform.exe
```

---

## 9. C FFI (Zero External Linker)

FicshScript emits dynamic ELF64 `.got` / `PT_DYNAMIC` tables on Linux and PE32+ `.idata` Import Address Tables on Windows directly — no `ld`, `gcc`, or import `.lib` files needed.

### Linux Dynamic Shared Libraries

```ficsh
@abi("c")
extern "libc.so.6" fn puts(s: *const u8) -> i32

@abi("c")
extern "libm.so.6" fn sin(x: f64) -> f64

fn main() -> i64 {
    puts("Hello directly from libc.so.6!")
    let s = sin(1.5707963267948966)
    if s < 0.999 || s > 1.001 { return 1 }
    return 0
}
```

### Windows DLL Imports

```ficsh
@cfg(os == "windows")
@abi("win64")
@link_name("GetTickCount64")
extern "kernel32.dll" fn win_tick_count() -> u64
```

Variadic C functions are declared with `...` (e.g. `extern "libc.so.6" fn snprintf(buf: *u8, sz: u64, fmt: *u8, ...) -> i32`); `f32` variadic arguments are automatically promoted to `f64` per the C ABI.

---

## 10. SIMD & Inline Assembly

### 128-bit Baseline SIMD (`--cpu=baseline`, works on all 2008+ x86-64 CPUs)

```ficsh
import std.io

fn main() -> i64 {
    let a = f32x4(1.0f32, 2.0f32, 3.0f32, 4.0f32)
    let b = f32x4.splat(10.0f32)
    let c = a * b + f32x4.splat(1.0f32) // [11, 21, 31, 41]
    let total = f32x4.hadd(c)           // 104.0
    io_print("SIMD sum = "); io_print_f64(total as f64, 1); io_println("")
    return 0
}
```

256-bit `f32x8` / `i32x8` and `f32x8.fma(a, b, c)` are available when compiling with `--cpu=x86-64-v3` or `--cpu=native`.

### Inline Hardware Assembly

```ficsh
import std.io

fn main() -> i64 {
    var t0: u64 = 0 as u64
    var t1: u64 = 0 as u64
    asm { "rdtsc" : "=a"(t0) }
    asm { "pause" }
    asm { "rdtsc" : "=a"(t1) }

    var rev: u64 = 0 as u64
    let v: u64 = 0x0102030405060708 as u64
    asm { "bswap64" : "=r"(rev) : "r"(v) }

    io_print("bswap64 = "); io_print_hex(rev); io_println("")
    if t1 < t0 { return 1 }
    return 0
}
```

Supported baseline mnemonics: `nop`, `pause`, `mfence`, `lfence`, `sfence`, `rdtsc`, `cpuid`, `int3`, `bswap32`, `bswap64`, `bsr`, `bsf`, and raw byte emission `asm { "db" 0x90, 0x90 }`. Profile-gated mnemonics: `popcnt` (`x86-64-v2+`), `lzcnt` / `tzcnt` (`x86-64-v3+`).

---

## 11. Multithreading Quickstart

`std.sync` provides explicit native OS threads, zero-init synchronization primitives (`Mutex`, `RWLock`, `CondVar`, `Semaphore`, `Barrier`, `Once`), typed `Channel[T]`, `ThreadPool`, and `parallel_for`:

```ficsh
import std.io
import std.sync

struct SumCtx {
    out: *AtomicI64,
}

fn sum_chunk(lo: i64, hi: i64, raw: *void) {
    let ctx = raw as *SumCtx
    var local: i64 = 0
    for i in lo..hi {
        local += i
    }
    ai64_fetch_add(ctx.out, local)
}

fn main() -> i64 {
    var tp: ThreadPool
    if !tpool_init(&tp, 4, 64) { return 1 }
    defer tpool_destroy(&tp)

    var total: AtomicI64
    ai64_store(&total, 0)
    var ctx = SumCtx { out: &total }

    // Sum 0..10000 in 1000-element chunks across 4 worker threads
    parallel_for(&tp, 10000, 1000, sum_chunk, &ctx as *void)

    io_print("Parallel sum(0..10000) = ")
    io_print_i64(ai64_load(&total))
    io_println("")
    return 0
}
```

See [docs/concurrency.md](concurrency.md) for the formal atomic memory model, ordering constants, and external-thread FFI rules (`mem_enable_mt()`).

---

## 12. Where to Go Next

- **[Standard Library Reference](stdlib.md)** — Every struct, constant, and function across all 9 `std/` modules.
- **[Compiler CLI, Memory Verification & Optimization Guide](cli_and_memory.md)** — Flags, `@alloc`/`@free`/`@consume`/`@realloc`, `--memory=*` debugging, `--cpu=*`, and `--opt-report`.
- **[Language Specification](spec.md)** — Concise formal spec of types, ABIs, CPU profiles, and compiler architecture.
- **[Concurrency Specification](concurrency.md)** — Atomic IR semantics, memory orderings, and thread-safe allocator design.
