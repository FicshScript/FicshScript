# Getting Started with FicshScript

FicshScript is a low-level, **memory-verified** native systems language that compiles directly to x86-64 and AArch64 binaries for Linux, Windows, macOS, and Android. It gives you unrestricted raw pointers, explicit allocation, SIMD, inline assembly, and OS threads—without a garbage collector or borrow checker—while running static memory auditing and tiered runtime verification by default.

This guide covers installing or building `ficshc` and walks through the language features you will use day to day.

## 1. Getting the Compiler

### Prebuilt binaries

Download the archive for your platform from [Releases](https://github.com/FicshScript/FicshScript/releases) and extract it. `std/` sits next to the compiler binary and is picked up automatically.

- Linux / macOS: `./ficshc hello.fsc -o hello`
- Windows: `.\ficshc.exe hello.fsc -o hello.exe` (defaults to `--target=x86_64-windows`)

### Building from source

`./build.sh` compiles `ficshc` from the previous versioned release pinned in `PREV_RELEASE` and verifies that `stage2` and `stage3` are byte-for-byte identical:

```bash
git clone https://github.com/FicshScript/FicshScript.git
cd FicshScript
./build.sh --fetch
```

If you already have a local previous `ficshc` binary, pass it directly (`./build.sh /path/to/ficshc`). The compiled binary lands at `./build/ficshc`.

To run the full 14-step regression, adversarial, proof-soundness, stress and GPU suite locally on Linux (on macOS, use `./build.sh --fetch` and `./tests/build_macos_suite.sh`):

```bash
./tests/run_all.sh
```

The last step runs offline GPU checks and live tests for available devices. For just the device-independent GPU tests, run `./tests/run_gpu_tests.sh --offline ./build/ficshc`.

Note on module resolution: `ficshc` searches the current directory, any `-I <dir>` flags, the directory of the first input `.fsc` file, the directory containing the `ficshc` executable, its parent directory, and `<parent>/share/ficshscript` (so `import std.io` works without extra flags in release bundles, repository checkouts, and system installs).

Note on file extensions: FicshScript source files use `.fsc`. The legacy `.fs` extension (which clashes with F#) is still accepted for existing code, both for files on the command line and for imported modules, but each build that loads one prints a single warning such as `ficshc warning: 12 source files use the legacy .fs extension (first: src/main.fs); rename to .fsc, the recommended extension`. When `m.fsc` and `m.fs` sit in the same directory, `import m` loads `m.fsc`.

## 2. Hello World and CLI Arguments

Create `hello.fsc`:

```ficsh
import std.io

fn main() -> i64 {
    io_println("Hello from FicshScript")
    return 0
}
```

Compile and run:

```bash
./build/ficshc hello.fsc -o hello
./hello
```

On Linux x86-64 and AArch64, programs that only use the direct-syscall modules (`std.os`, `std.fs`, `std.process`, `std.io`, `std.fmt`, `std.mem`, `std.collections`, `std.math`, `std.net`, `std.result`, `std.testing`) emit standalone ELF64 binaries with no `libc` dependency (defaults are `-O2 --cpu=baseline --memory=fast`); `std.sync`, `std.dynlib`, `std.env`, and `std.gpu` load system libraries on demand.

`main` can optionally take `(argc: i64, argv: **u8) -> i64`:

```ficsh
import std.io

fn main(argc: i64, argv: **u8) -> i64 {
    io_print("argc = ")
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

## 3. Variables, Constants, Types, and Casts

- `let` declares an immutable local binding.
- `var` declares a mutable local or global variable. Ordinary local `var x: T` without an initializer is zero-initialized. GPU `@shared var` storage requires explicit writes. Global `var` requires an explicit `: Type`.
- `const` declares a top-level compile-time constant (scalars with pure-integer IEEE-754 float folding, string literals `const TAG = "v1"`, read-only aggregate tables, and compile-time binary assets via `const DATA = @embed_bytes("assets/table.bin")`; see [embedding binary files](spec.md#embedding-binary-files)).
- Conversions between distinct integer widths or signedness, floats and integers, pointers and integers, or different pointer types use explicit `as`. Unsuffixed numeric literals adapt automatically to the expected numeric type in context (with compile-time range checking), while optional suffixes (`0u64`, `255u8`, `-128i8`, `3.5f32`) force an exact type.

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
    let flags: u64 = 1u64 << 4

    let ok: bool = (whole == 3) && (byte_val == 42) && (flags == 16)
    if ok {
        io_print("TAU = ")
        io_print_f64(TAU, 4)
        io_println("")
    }
    return 0
}
```

Unconstrained unsuffixed literals default to `i64` and `f64`. String literals are NUL-terminated `*const u8` pointers in `.rodata` (supporting `\n`, `\t`, `\r`, `\0`, `\\`, `\"`, `\'`, and `\xHH`; unknown escapes are a compile error) and do not implicitly coerce to `[]const u8`—slice explicitly with `"hello"[..]`.

### Core Types

| Category | Types |
|---|---|
| Signed integers | `i8`, `i16`, `i32`, `i64` |
| Unsigned integers | `u8`, `u16`, `u32`, `u64` |
| Floating-point | `f32` (`1.5f32`), `f64` (`1.5`) |
| Boolean and void | `bool` (`true`, `false`), `void` |
| Pointers | `*T`, `*const T`, `*noalias T` (`null`) |
| Arrays and slices | `[N]T`, `[]T` (`{ ptr: *T, len: i64 }`), `[]const T` (`{ ptr: *const T, len: i64 }`) |
| 128-bit SIMD (baseline) | `f32x4`, `f64x2`, `i32x4`, `u32x4`, `u8x16` |
| 256-bit SIMD (`x86-64-v3`) | `f32x8`, `f64x4`, `i32x8` |

## 4. Control Flow, `match`, and `defer`

FicshScript has `if / else if / else`, `while`, `loop { ... }`, `for` loops (`for i in lo..hi [by step] [rev]` and `for [i,] [&]x in slice_or_array [rev]`), statement-level `match` (with `{ ... }` on every arm), `break`, `continue`, `return`, block-scoped LIFO `defer`, and [`errdefer`](spec.md#status-and-errdefer) for cleanup that only a failing `return` runs. [`try`](spec.md#error-results-and-try) passes an error on to the caller.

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
        HttpStatus.ServerError => { msg = "server error" }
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

    var evens: i64 = 0
    for i in 0..10 by 2 rev {
        evens += i
    }
    var n: i64 = 0
    loop {
        n += 1
        if n == 3 { break }
    }
    io_print("evens="); io_print_i64(evens)
    io_print(" loop="); io_print_i64(n); io_println("")
    return 0
}
```

Bare `defer stmt` tracks balanced `()`, `[]`, and `{}` across lines; for multiple statements use `defer { ... }`. `return e` evaluates `e` (copying aggregate return values) before pending defers run, and `return` or an outer `break`/`continue` inside a `defer` body is a compile error. An enum is its own type, stored as an `i64` unless declared otherwise, and its variants may carry values (`enum Res[T] { Ok(T), Err(i64) }`), which `match` takes apart. `for` also iterates slices and arrays directly (`for x in slice`, `for i, &x in array rev`).

### Functions that can fail

Return `Res[T, E]` from [`std.result`](stdlib.md#stdresult). `try` takes the value out, or returns the error to the caller:

```ficsh
import std.io
import std.result

enum ParseErr { Empty, NotDigit }

fn digit(s: []const u8) -> Res[i64, ParseErr] {
    if s.len == 0 { return Res.Err(ParseErr.Empty) }
    if s[0] < '0' || s[0] > '9' { return Res.Err(ParseErr.NotDigit) }
    return Res.Ok((s[0] - '0') as i64)
}

fn add(a: []const u8, b: []const u8) -> Res[i64, ParseErr] {
    let x = try digit(a)
    let y = try digit(b)
    return Res.Ok(x + y)
}

fn main() -> i64 {
    match add("3"[..], "4"[..]) {
        Res.Ok(n) => { io_print_i64(n); io_println("") }
        Res.Err(e) => { io_eprintln("not a number"); return 1 }
    }
    return 0
}
```

Dropping an error result, or any result marked [`@must_use`](spec.md#must_use), is a compile error. `let _ = f()` ignores it on purpose. For wrappers that return codes and for cases like "not found", see [which error style](porting.md#which-error-style).

## 5. Structs, Unions, Slices, and Function Pointers

Memory layout can be controlled explicitly with `@packed`, `@align(N)`, `union`, `sizeof(T)`, `alignof(T)`, and `offsetof(T, field)`.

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

fn sum_slice(xs: []const i64) -> i64 {
    var total: i64 = 0
    for x in xs {
        total += x
    }
    return total
}

fn apply(a: i64, b: i64, op: fn(i64, i64) -> i64) -> i64 {
    return op(a, b)
}

fn add(a: i64, b: i64) -> i64 { return a + b }

fn main() -> i64 {
    io_print("sizeof(PacketHeader) = "); io_print_i64(sizeof(PacketHeader)); io_println("")
    io_print("offsetof(id) = "); io_print_i64(offsetof(PacketHeader, id)); io_println("")
    io_print("alignof(CacheLineCounter) = "); io_print_i64(alignof(CacheLineCounter)); io_println("")

    var fb: FloatBits
    fb.f = 1.5f32
    io_print("1.5f32 bits = "); io_print_hex(fb.u as u64); io_println("")

    let nums = [10, 20, 30, 40, 50, 60]
    let mid = nums[1..4]
    let all = nums[..]
    io_print("slice sum = "); io_print_i64(sum_slice(mid)); io_println("")
    io_print("full sum = "); io_print_i64(sum_slice(all)); io_println("")

    let f: fn(i64, i64) -> i64 = add
    io_print("apply(19, 23) = "); io_print_i64(apply(19, 23, f)); io_println("")
    return 0
}
```

## 6. Generics and Qualified Imports

Structs and functions support monomorphized type parameters with `[T]`. Generic function calls infer `[T]` automatically from their arguments whenever every type parameter appears in the parameter list; explicit `[T]` remains accepted and is required on generic struct types/literals (`Pair[A, B]`) and return-only generic calls. Generic templates are also checked once with placeholder types where they are written, even when uninstantiated. Imports are not transitive: each file must `import` every module whose names it uses directly.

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
    swap(&x, &y)

    let p = make_pair(x, 3.5)
    io.io_print("first="); io.io_print_i64(p.first)
    io.io_print(" second="); io.io_print_f64(p.second, 1); io.io_println("")
    return 0
}
```

A generic parameter list can also carry compile-time values of integer or `bool` type. For example, `const N: u32` declares an unsigned integer you can use as a value or an array length. Give it explicitly (`Buf[i32, 4]`) or let a call infer it from the length of an array argument. The [language specification](spec.md#const-generics) lists the rules and error messages.

```ficsh
import std.io

struct Buf[T, const N: u32] {
    data: [N]T,
}

fn len_of[T, const N: u32](a: [N]T) -> u32 {
    return N
}

fn main() -> i64 {
    var b: Buf[i32, 4]
    var raw: [7]u8
    io_print_i64(sizeof(Buf[i32, 4])); io_println("")    // 16
    io_print_i64(len_of(raw) as i64); io_println("")     // 7
    io_print_i64(len_of(b.data) as i64); io_println("")  // 4
    return 0
}
```

## 7. Memory Management and Verification

Manual allocation lives in `std.mem` (`heap_alloc`, `heap_alloc_zeroed`, `heap_free`, `heap_realloc`, `Arena`, `Pool[T]`) and `std.collections` (`Vec[T]`, `RingBuf[T]`, `MapI64[V]`). Pair allocations with `defer` to keep cleanup next to acquisition:

```ficsh
import std.io
import std.mem
import std.collections

fn main() -> i64 {
    var v: Vec[i64]
    vec_init(&v, 8)
    defer vec_free(&v)

    for i in 0..5 {
        vec_push(&v, i * i)
    }
    let sl = vec_slice(&v)
    io_print("Vec len="); io_print_i64(sl.len)
    io_print(" last="); io_print_i64(sl[sl.len - 1]); io_println("")

    let buf = heap_alloc(64)
    if buf == null { return 1 }
    defer heap_free(buf)
    buf[0] = 'O'
    buf[1] = 'K'
    buf[2] = 0
    io_println(buf)

    var arena: Arena
    arena_init(&arena, 4096)
    defer arena_destroy(&arena)
    let scratch = arena_push(&arena, 128, 16) as *i64
    scratch[0] = 777
    io_print("Arena value="); io_print_i64(scratch[0]); io_println("")
    return 0
}
```

FicshScript is **memory-verified**, not **fully memory-safe**: raw pointers, manual allocation, C FFI, and raw `asm` remain unrestricted, and each verification tier checks a concrete set of properties:

- At compile time, the static CFG/interprocedural auditor rejects definite leaks, double/interior/domain-mismatch frees, use-after-frees, returning the address of a local variable (`return &local`), definite null derefs, constant OOB, and definite resource/lock misuse.
- At runtime (`--memory=fast`, default), slice/array out-of-bounds accesses, null dereferences, allocation-size overflows, double/invalid/interior/domain-mismatch frees, resource/lock misuse, and leaked heap allocations on exit print a diagnostic to stderr and abort with exit code `134`.
- For deeper verification during development or CI, step up to `--memory=verified` (spatial bounds & live-slot checks without debug sanitizers), `--memory=strict` (adds bounded quarantine, uninitialized heap-read tracking, and closed-world CFI), `--memory=provenance` (pointer-arithmetic escapes), `--memory=tsan` / `--memory=full` (dynamic data-race detection), or mix flags with `--sanitize=*`. Use `--mem-report=missed` to inspect surviving runtime checks, or `--memory=off` if you explicitly want no runtime instrumentation.

See [docs/cli_and_memory.md](cli_and_memory.md) for custom allocator annotations (`@alloc`, `@free`, `@consume`, `@realloc`), debugging recipes, and exact per-tier guarantees vs. non-guarantees.

## 8. Conditional Compilation, Cross-Compilation, and Shared Libraries

Use `when cond { ... } else when cond2 { ... } else { ... }` at top level (including conditional `import`s) and inside functions to branch on `os`, `arch`, `cpu`, `feature`, `threading`, `output`, `memory`, or `sanitize`.

```ficsh
import std.io

when os == "linux" {
    fn os_name() -> *const u8 { return "Linux" }
} else when os == "windows" {
    fn os_name() -> *const u8 { return "Windows" }
} else when os == "macos" {
    fn os_name() -> *const u8 { return "macOS" }
} else when os == "android" {
    fn os_name() -> *const u8 { return "Android" }
}

fn main() -> i64 {
    io_print("OS: ")
    io_println(os_name())

    when arch == "aarch64" {
        io_println("Arch: AArch64")
    } else {
        io_println("Arch: x86-64")
    }
    return 0
}
```

Compile the same file for any supported target without external SDKs or linkers:

```bash
./build/ficshc platform.fsc -o platform
./build/ficshc --target=x86_64-windows platform.fsc -o platform.exe
./build/ficshc --target=aarch64-macos --cpu=apple-m1 platform.fsc -o platform_mac
./build/ficshc --target=aarch64-linux platform.fsc -o platform_arm64
./build/ficshc --target=aarch64-android platform.fsc -o platform_android
```

To build a C-callable shared library (`.so` on Linux/Android, `.dylib` on macOS), mark exported functions with `@export` and pass `--shared`:

```ficsh
@export
fn fs_add(a: i64, b: i64) -> i64 {
    return a + b
}
```

```bash
./build/ficshc --shared --soname libmath_fs.so.1 math_lib.fsc -o libmath_fs.so
./build/ficshc --target=aarch64-macos --shared --install-name @rpath/libmath_fs.dylib math_lib.fsc -o libmath_fs.dylib
```

For Windows x64, compile the same function to a relocatable COFF object and pass it to your application's linker. The host application supplies the entry point.

```bash
./build/ficshc --target=x86_64-windows --emit=obj math_lib.fsc -o math_lib.obj
```

## 9. C FFI

`ficshc` emits ELF64 dynamic tables (`.got` / `PT_DYNAMIC`), PE32+ `.idata` import tables, and Mach-O chained fixups directly.

```ficsh
when os == "linux" {
    extern "libc.so.6" fn puts(s: *const u8) -> i32
    extern "libm.so.6" fn sin(x: f64) -> f64
}

fn main() -> i64 {
    when os == "linux" {
        puts("Called directly from libc.so.6")
        let s = sin(1.5707963267948966)
        if s < 0.999 || s > 1.001 { return 1 }
    }
    return 0
}
```

On Windows or macOS, use `@link_name` when you want a different FicshScript identifier than the foreign symbol name:

```ficsh
when os == "windows" {
    @abi("win64")
    @link_name("GetTickCount64")
    extern "kernel32.dll" fn win_tick_count() -> u64
} else when os == "macos" {
    @link_name("puts")
    extern "libSystem.B.dylib" fn mac_puts(s: *const u8) -> i32
}
```

Variadic C functions use `...` in the parameter list (for example `extern "libc.so.6" fn snprintf(buf: *u8, sz: u64, fmt: *const u8, ...) -> i32`). `f32` variadic arguments are promoted to `f64` automatically.

## 10. SIMD, Hardware Intrinsics, and Raw `asm`

128-bit SIMD (`f32x4`, `f64x2`, `i32x4`, `u32x4`, `u8x16`) works under `--cpu=baseline` on both x86-64 (SSE2) and AArch64 (NEON):

```ficsh
import std.io

fn main() -> i64 {
    let a = f32x4(1.0f32, 2.0f32, 3.0f32, 4.0f32)
    let b = f32x4.splat(10.0f32)
    let c = a * b + f32x4.splat(1.0f32)
    let total = f32x4.hadd(c)
    io_print("SIMD sum = "); io_print_f64(total as f64, 1); io_println("")
    return 0
}
```

For 256-bit `f32x8`, `f64x4` and `i32x8`, use `--cpu=x86-64-v3` or `--cpu=native` on an x86-64 host with AVX2. Fused operations also require FMA. See the [codec and DSP intrinsics](agent_guide.md#host-avx2-codec-and-dsp-intrinsics) for signatures, lane ordering and conversion rules.

On AArch64, scalar `@fma` and 128-bit `f32x4.fma` / `f64x2.fma` are available at baseline. `u8x16.eq_mask(a, b) -> u32` returns a 16-bit lane-equality bitmask at baseline on both architectures.

Hardware operations use `@intrinsics`, while `asm { db ... }` / `asm { dw ... }` emits raw machine bytes/words:

```ficsh
import std.io

fn main() -> i64 {
    let t0 = @rdtsc()
    @pause()
    when arch == "x86_64" {
        asm { db 0x90, 0x90 }
    } else {
        asm { dw 0xD503201F }
    }
    let t1 = @rdtsc()

    let v: u64 = 0x0102030405060708u64
    let swapped = @bswap64(v)

    io_print("bswap64 = "); io_print_hex(swapped); io_println("")
    if t1 < t0 { return 1 }
    return 0
}
```

Portable intrinsics across x86-64 and AArch64: `@nop()`, `@pause()`, `@mfence()`, `@lfence()`, `@sfence()`, `@rdtsc()`, `@stack_ptr()`, `@umulhi(a, b)`, `@trap()`, `@bswap32(x)`, `@bswap64(x)`, `@popcnt(x)` (`x86-64-v2+` or baseline AArch64), `@lzcnt(x)` and `@tzcnt(x)` (`x86-64-v3+` or baseline AArch64), `@sqrt(x)`, `@fma(a, b, c)`. x86-64-only: `@cpuid`, `@xgetbv`, `@bsr`, `@bsf`, `@rep_movsb`, `@rep_stosb`, `asm { db ... }`. AArch64-only: `asm { dw ... }`.

## 11. Multithreading

`std.sync` provides OS threads, atomics, zero-init locks and condition variables, bounded `Channel[T]`, `ThreadPool`, and `parallel_for`. Low-level lock-free code can also call polymorphic `@atomic_*` intrinsics directly with contextual memory orderings (`relaxed`, `acquire`, `release`, `acq_rel`, `seq_cst`, e.g. `@atomic_fetch_add(&count, 1, relaxed)`):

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

    parallel_for(&tp, 10000, 1000, sum_chunk, &ctx as *void)

    io_print("Parallel sum(0..10000) = ")
    io_print_i64(ai64_load(&total))
    io_println("")
    return 0
}
```

## 12. Run a GPU kernel

Use the current source build for this walkthrough. The host allocates a buffer, the GPU fills it with squares, and the host downloads the result. Save as `squares.fsc`:

```ficsh
import std.gpu
import std.io

@kernel(workgroup = [64, 1, 1])
fn squares(out: []global u32) {
    let i = @global_id_x()
    if i < 100u32 { out[i] = i * i }
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) {
        io_eprintln("no compatible GPU device")
        return 1
    }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var buf = gpu_alloc[u32](&dev, 100)
    defer gpu_free(&dev, &buf)
    if buf.count != 100 { return 2 }

    let cfg = GpuLaunchCfg { grid: Dim3 { x: 2, y: 1, z: 1 } }
    if @gpu_launch(&q, cfg, squares, gpu_slice(&buf)) != GPU_OK { return 3 }
    var result: [100]u32
    if gpu_download(&q, result[..], &buf) != GPU_OK { return 4 }
    io_print_i64(result[99] as i64)
    io_println("")
    return 0
}
```

The grid counts workgroups. Two groups of 64 launch 128 work-items, so the guard keeps the final 28 from writing past the buffer. `gpu_slice` passes a device view; only `gpu_download` copies the squares to the host. The expected output is `9801`.

```bash
# Default build: Vulkan 1.4. Run with a compatible driver.
./build/ficshc squares.fsc -o squares
./squares

# Or select native code explicitly, substituting your device's architecture:
./build/ficshc --gpu=amd:gfx1101 squares.fsc -o squares_amd
./build/ficshc --gpu=nvidia:sm_89 squares.fsc -o squares_nv

# No device required: emit all three kinds of code for inspection.
./build/ficshc --gpu=vulkan,amd:gfx1101,nvidia:sm_89 --gpu-emit-only --gpu-emit-dir=art squares.fsc
```

For older Vulkan devices include an older image, e.g. `--gpu=vulkan:1.4,vulkan:1.3`. `FICSH_GPU_DEBUG=1 ./squares` shows driver selection. See the [GPU guide](gpu.md) for device discovery, passing inputs, shared memory, asynchronous work and [hardware coverage](gpu.md#6-hardware-coverage).

## 13. Next Steps

- [Porting and Upgrading](porting.md) for older FicshScript programs and code from C, Rust or Zig.
- [Language Specification](spec.md) for types, attributes, ABIs, CPU profiles, and compiler flags.
- [Standard Library Reference](stdlib.md) for every module and function in `std/`.
- [Compiler CLI, Memory Verification & Optimization](cli_and_memory.md) for build recipes and debugging workflows.
- [Concurrency Specification](concurrency.md) for the atomic memory model and FFI thread rules.
- [AI Agent Coding Guide](agent_guide.md) if you are using an AI coding agent to write FicshScript.
