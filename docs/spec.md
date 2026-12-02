# FicshScript 26.1.0.1 Language & Toolchain Specification

FicshScript uses the `YY.MAJOR.MINOR.PATCH` release schema (`26.1.0.0` was the final release forged via the from-scratch hex-zero bootstrap chain; `26.1.0.1` and subsequent releases self-host directly from the previous versioned `ficshc` release via `./build.sh`).

FicshScript is a standalone, general-purpose, low-level native systems programming language compiled directly to native x86-64 and AArch64 machine code (Linux ELF64, Windows PE32+, macOS Mach-O 64-bit, and Android ARMv8-A ELF64) with zero external compilers, assemblers, linkers, or runtimes.

**Philosophy:** Unrestricted C-style mechanical control and raw pointer aliasing paired with intelligent static diagnostics and default-enabled tiered runtime verification — without Rust-style borrow checking, lifetime annotations, or `unsafe {}` cages.

---

## 1. Type System

| Category | Types |
|---|---|
| Signed integers | `i8`, `i16`, `i32`, `i64`, `isize` (64-bit) |
| Unsigned integers | `u8`, `u16`, `u32`, `u64`, `usize` (64-bit) |
| Floating-point | `f32` (IEEE-754 single, suffix `f32`), `f64` (IEEE-754 double, default float literal) |
| Boolean & Void | `bool` (`true`, `false`), `void` |
| 128-bit SIMD (Baseline SSE2+) | `f32x4`, `f64x2`, `i32x4`, `u32x4`, `u8x16` (16-byte aligned) |
| 256-bit SIMD (`x86-64-v3` / `native` AVX2) | `f32x8`, `i32x8` (32-byte aligned, opt-in) |
| Pointers | `*T`, `*const T`, `*noalias T` (`null`) — unrestricted raw pointers & aliasing |
| Slices & Arrays | `[]T` (`{ ptr: *T, len: i64 }`), `[N]T` (positive constant `N`) |
| Aggregates | `struct`, `union`, `enum`, `type Alias = T` |
| Parametric Generics | `struct Name[T, U] { ... }`, `fn func[T](x: T) -> T` (monomorphized) |
| Function Pointers | `fn(T1, T2) -> Ret` (structural type checking) |

---

## 2. Declarations, Modules & Conditional Compilation

- **Imports:** `import std.os`, `import std.mem as mem` (supports qualified `alias.symbol` access).
- **Compile-time Constants:** `const PAGE_SIZE = 4096`, `const TAU: f64 = 2.0 * 3.141592653589793` (pure-integer IEEE-754 constant folding).
- **Globals:** `var g_buf: [64]u8`, `var g_tbl: [4]i64 = [1, 2, 3, 4]`, `var g_pt: Point = Point { x: 1, y: 2 }`.
- **Conditional Compilation:**
  - Top-level attribute: `@cfg(os == "linux")`, `@cfg(os == "windows")`, `@cfg(arch == "x86_64")`, `@cfg(cpu == "baseline" | "x86-64-v2" | "x86-64-v3" | "native")`, `@cfg(feature == "sse4_1" | "popcnt" | "avx2" | "fma" | ...)`.
  - Statement-level: `comptime if os == "windows" { ... } else { ... }`.
- **Control Flow:** `let`, `var`, `if / else if / else`, `while`, `for i in lo..hi`, `match expr { pat => { ... }, _ => { ... } }`, `break`, `continue`, `return`, LIFO `defer`.
- **Strict Compiler Correctness:**
  - Full argument count & structural type checks on direct, extern, variadic (`...` with C `f32 -> f64` promotion), and indirect `fn(...)` calls.
  - Sound CFG reachability check ensuring every control path in non-void functions returns a value.
  - Strict validation of hex/binary literals, positive array sizes, and CLI options.

---

## 3. Dual-ABI Calling Conventions

FicshScript natively lowers by-value aggregate parameters and returns for both platforms with zero external linkers:

- **System V AMD64 (`--target x86_64-linux`):**
  - 1–16 byte structs classified per eightbyte (`INTEGER` in `rdi/rsi/rdx/rcx/r8/r9` or `rax/rdx`, `SSE` in `xmm0..xmm7` / `xmm0..xmm1`, including mixed GPR+SSE structs and `[]T` slices).
  - Aggregates > 16 bytes passed on the stack / returned via hidden `sret` pointer in `rdi`.
  - Emits static syscall ELF64 (zero `libc`) or linker-free dynamic ELF64 (`PT_INTERP`, `PT_DYNAMIC`, `DT_BIND_NOW`, `.got` `R_X86_64_GLOB_DAT`) plus full ELF64 `.symtab` / `.strtab` debug symbols (`objdump -t`, `gdb`).
- **Microsoft x64 (`--target x86_64-windows`):**
  - 1, 2, 4, 8 byte structs passed/returned by value in `rcx/rdx/r8/r9` / `rax`; all other aggregate sizes (3, 5–7, > 8 bytes) passed by hidden pointer copy / returned via hidden `sret` pointer in `rcx`.
  - Mandatory 32-byte shadow space, callee-saved `xmm6..xmm15`, and `__chkstk` page probing for frames > 4 KB.
  - Emits linker-free PE32+ `.exe` with `.idata` Import Directory Table + IAT and COFF symbol table.

---

## 4. 2008+ CPU Target Profile Contract

Hardware compatibility is determined strictly by **instruction-set capabilities**, never CPU manufacturing dates. The official cutoff is 2008+ 64-bit Intel and AMD CPUs (no 32-bit x86, MMX, or 3DNow! support).

| Flag | Guaranteed ISA | Host Requirements |
|---|---|---|
| `--cpu=baseline` *(default)* | x86-64, SSE, SSE2, SSE3 **only** | 2008+ x86-64 (compiler host always stays baseline!) |
| `--cpu=x86-64-v2` | + SSSE3, SSE4.1, SSE4.2, POPCNT, CMPXCHG16B, LAHF/SAHF | Target CPU with v2 capabilities |
| `--cpu=x86-64-v3` | + AVX, AVX2, FMA, BMI1, BMI2, LZCNT, MOVBE, F16C | Target CPU + OS XSAVE/AVX state |
| `--cpu=native` | Runtime `CPUID` + OS `OSXSAVE` & `XGETBV(0)` `(xcr0 & 0x6) == 0x6` | Matches host capabilities |
| `--cpu=x86-64-v4` / AVX-512 | *Reserved for future development* (rejected cleanly) | — |

- Baseline binaries **never** emit `pmulld`, `popcnt`, `lzcnt`, `tzcnt`, BMI1/2, AVX, AVX2, or FMA instructions.
- Baseline `i32x4 * i32x4` uses an exact SSE2 fallback (`pmuludq`/`pshufd`/`shufps`).
- Explicitly requesting an unsupported intrinsic (`popcnt`, `lzcnt`, `tzcnt`, `f32x8`, `i32x8`, `*.fma`) under an insufficient `--cpu` profile is rejected at compile time with a clear diagnostic.

---

## 5. Non-Rust Memory Verification Architecture

Raw pointers `*T` and arbitrary pointer aliasing remain completely unrestricted. Memory safety is delivered by **two orthogonal layers**, both **enabled by default** (including at `-O2`):

### Layer 1: Static CFG Allocation-Flow Auditor
Functions may declare lifecycle roles via attributes (and standard `malloc`/`calloc`/`free`/`realloc` externs are recognized automatically):

- `@alloc` — returns a newly allocated pointer.
- `@free(arg_idx)` — releases the allocation passed in parameter `arg_idx`.
- `@consume(arg_idx)` — transfers ownership of parameter `arg_idx` to the callee.
- `@realloc(arg_idx)` — releases parameter `arg_idx` and returns a new allocation.

**Rules:**
- Tracks 3-bit powerset states (`ALIVE | FREED | OTHER`) per allocation across the function's CFG with intra-function pointer aliasing and `if p == null` path refinement.
- **Unannotated calls `foo(p)` are non-consuming reads** (never treated as ownership transfers).
- **Hard compile error** on *definite* bugs only: unconditional leak, definite double-free, definite use-after-free, and returning the address of a local stack variable (`return &local`).
- **Compiler warning** on branch-ambiguous paths (promoted to errors with `--mem-warnings-as-errors`; bypassed with `--no-mem-audit`).

### Layer 2: Tiered Runtime Memory Verification (`--memory=*`)

| Mode | Default? | Guarantees |
|---|---|---|
| `--memory=fast` | **Yes (even at `-O2`)** | Slice & subslice bounds traps, null-pointer dereference traps, O(1) alloc/free double-free & invalid-free traps, and exit leak report (non-zero exit `134` with source lines). |
| `--memory=strict` | Opt-in | Adds compiler-emitted `MemCheck` on heap accesses with fast `[min, max)` external FFI bypass, `0xDD` freed-memory poisoning, quarantine use-after-free traps, and heap buffer overflow traps. |
| `--memory=provenance` | Opt-in | Adds spatial + temporal pointer-arithmetic provenance verification (`ProvCheck`), catching cross-object pointer escapes (e.g. `a + (b - a)`). |
| `--memory=off` | Opt-out | Zero checks, zero hooks, zero runtime overhead (bare-metal speed). |

---

## 6. Standard Library (`std/`)

Zero-libc cross-platform modules targeting both Linux x86-64 and Windows x86-64:

- `std/os.fs` — `os_read/write/open/close/mmap/munmap/exit/clock_ns/sleep_ms/rdtsc` (Linux syscalls / `kernel32.dll`).
- `std/mem.fs` — Thread-safe 64-shard 128-byte-aligned 22-class O(1) `@alloc`/`@free`/`@realloc` slab heap (`heap_alloc`, `heap_free`, `heap_realloc`, `mem_enable_mt`, `mem_is_mt`), `Arena`, generic generational `Handle[T]` + `Pool[T]`, byte/string/FNV-1a helpers. All locking compiles out under `--single-threaded`.
- `std/collections.fs` — Generic `Vec[T]`, `RingBuf[T]`, and `MapI64[V]`.
- `std/fmt.fs` — `StrBuf` string builder and `fmt_parse_i64`.
- `std/io.fs` — Zero-libc stdout/stderr printing (`io_print`, `io_println`, `io_print_i64`, `io_print_f64`, `io_print_hex`).
- `std/math.fs` — Pure-FicshScript trig (`sin_f64`, `cos_f64`), SIMD `dot_f32x4`, `Rng64`.
- `std/sync.fs` — First-class C-like concurrency (see [docs/concurrency.md](concurrency.md)): memory ordering constants (`ORDER_RELAXED..ORDER_SEQ_CST`), zero-cost atomic wrappers (`AtomicBool`, `AtomicI32`, `AtomicU32`, `AtomicI64`, `AtomicU64`, `AtomicPtr[T]`), native OS threads (`Thread`, `thread_spawn[T]`, `thread_spawn_raw`, `thread_join`, `thread_detach`, `cpu_count`, `thread_id`, `thread_yield`), zero-init sync primitives (`SpinLock`, `Mutex`, `RWLock`, `CondVar`, `Semaphore`, `Barrier`, `Once`), bounded generic `Channel[T]`, explicit `ThreadPool`, and lock-free chunk-claiming `parallel_for`.
- `std/net.fs` — Cross-platform TCP sockets (`net_init`, `net_tcp_listen`, `net_tcp_accept`, `net_tcp_connect`, `net_send`, `net_recv`, `net_close` via Linux syscalls / `ws2_32.dll`).
- `std/testing.fs` — Minimal assertion framework (`test_expect`, `test_eq_i64`, `test_near_f64`, `test_finish`).

---

## 7. Optimization Levels & Floating-Point Semantics

Optimization levels are strictly orthogonal to `--memory=*` and `--cpu=*`. Memory verification guarantees are preserved across all optimization levels (redundant checks are eliminated or hoisted out of loops only when provably safe, including 0-trip guards).

| Flag | Intended Use | Passes Enabled |
|---|---|---|
| `-O0` | Fastest compile, direct debugging | No IR optimization passes, no register allocation, minimal lowering. |
| `-O1` | Inexpensive baseline optimization | `mem2reg`, constant folding, copy propagation, DCE, CSE, local redundant memory-check elimination, linear-scan register allocation. |
| `-O2` *(default)* | Balanced native performance | All `-O1` passes + cost-aware function inlining, SIB folding, loop inversion, guarded-preheader LICM + invariant check hoisting, exact 64-bit constant div/mod lowering, lightweight auto-vectorization (SSE2 on `baseline`/`v2`, AVX2 on `v3`/`native` with runtime alias guards & scalar remainder), bounded `2×` loop unrolling, loop-weighted RA with coalescing, 32-byte loop alignment, cold out-of-line trap stubs. |
| `-O3` | Aggressive throughput optimization | All `-O2` passes + expanded inlining budget and bounded `4×` loop unrolling (including unrolled vectorized loops). |
| `-Os` | Balanced size optimization | All `-O1` passes + guarded LICM/hoisting + small-callee inlining + SIB folding; disables code-expanding unrolling, auto-vectorization, and 32-byte loop padding. |
| `-Oz` | Minimum executable size | Minimal size-preserving passes (`mem2reg`, const-fold, copy/DCE, CSE, local check elimination, `@inline(always)` only); 1-byte function packing and stripped `.symtab`/COFF debug symbols. |

- **Strict IEEE-754 Default:** Auto-vectorization preserves strict floating-point rounding and never fuses `mul + add` into FMA or reassociates reductions unless `--fast-math` is explicitly specified (and the target `--cpu` supports FMA).
- **Architecture-Independent IR:** All IR optimizations (including check hoisting, LICM, constant division lowering via `UMulHi`/`SMulHi`, unrolling, and auto-vectorization) operate on architecture-independent IR opcodes to keep future ARM64 and RISC-V backends cleanly separated from x86-64 codegen.

---

## 8. Compiler CLI (`ficshc`)

```text
ficshc [options] file1.fs [file2.fs ...]
  -o <path>                             Output executable path
  --target x86_64-linux|x86_64-windows  Target OS/format (or --target=...)
  --cpu=baseline|x86-64-v2|x86-64-v3|native  Target CPU profile (default: baseline)
  -O0 / -O1 / -O2 / -O3                 Optimization level (default: -O2)
  -Os / -Oz                             Optimize for executable size
  --fast-math                           Allow relaxed floating-point transformations (e.g. FMA fusion)
  --single-threaded                     Compile out allocator & runtime verifier locks (@cfg(threading == "single"))
  --memory=fast|strict|provenance|off   Runtime verification tier (default: fast)
  --no-mem-audit                        Disable static alloc/free auditor
  --mem-warnings-as-errors              Promote static audit warnings to errors
  --dump-ir[=pre|post|all]              Dump architecture-independent IR to stderr
  --dump-asm                            Dump per-function machine code bytes & sizes
  --time-passes                         Print per-pass compilation timings
  --opt-report                          Print optimization & register-allocation report
  -I <dir>                              Add module import search directory
  --version / -h                        Print version / usage
```
