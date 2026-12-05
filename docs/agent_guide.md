# FicshScript Guide for AI Coding Agents (`ficshc` 26.1.3.1)

This is a self-contained reference for AI coding agents writing FicshScript (`.fsc`) programs (the legacy `.fs` extension still compiles but draws a warning; name new files `.fsc`). Every syntax rule, signature, attribute, and quirk below is verified directly against the `ficshc` 26.1.3.1 compiler and `std/` sources.

## 1. Hard Rules: Do Not Hallucinate

FicshScript looks superficially like a mix of Rust, Zig, and C, so agents commonly hallucinate features from those languages. Do NOT generate any of the following:

- **No methods, `impl` blocks, `self`, traits, interfaces, or operator overloading.** All operations on structs are free functions (`vec_push[i64](&v, 10)`, never `v.push(10)`). Only built-in SIMD types have static methods (`f32x4.splat(...)`).
- **No generic type inference.** Always supply explicit `[T]` arguments at every call, struct literal, and type annotation (`swap[i64](&a, &b)`, `Vec[i64]`, `Pair[i64, f64] { ... }`). Max 4 type parameters per generic declaration.
- **No integer literal suffixes.** Never write `0u64`, `10u8`, or `1i32` (they lex as two tokens and fail). Write `0 as u64`, `10 as u8`, `1 as i32`. Only float suffixes `f32` and `f64` exist (`1.5f32`, `2f64`).
- **No local array literals or slice literals.** `[1, 2, 3]` ONLY works in global `const`/`var` initializers, NOT inside functions. Inside functions, declare `var a: [3]i64` (zero-initialized) and assign `a[0] = 1; a[1] = 2; a[2] = 3`. Build slices via `a[0..3]` or `ptr[0..n]`.
- **No built-in `string` / `str` type.** String literals have type `*u8` (NUL-terminated in `.rodata`). Use `*const u8` / `*u8` for C-strings, `[]u8` for byte slices, and `StrBuf` (`std.fmt`) for dynamic string building.
- **No `const` with string literals.** `const S = "hi"` is a compile error (`eval_const_expr` only folds scalars/enums/layout queries). Use a helper `fn` returning `"hi"` or a local `let`.
- **No `\xHH`, `\u{...}`, or octal escapes.** Only `\n`, `\t`, `\r`, `\0`, `\\`, `\"`, `\'` work. `\x41` produces literal `"x41"`. Construct arbitrary bytes with `u8` values (`0x1B as u8`).
- **No octal integer prefix (`0o755`).** Only decimal, hex (`0xFF`), and binary (`0b1010`).
- **No `var p: *T = 0` inside functions.** Use `null` or `null as *T` (only globals accept `= 0` for pointers).
- **No closures, lambdas, nested functions, tuples, destructuring, tagged unions, exceptions, `goto`, `do-while`, `loop`, `switch`, `++`, `--`, `::`, `..=`, or ternary `?:`.**
- **No `if`-expressions or `match`-expressions.** Both `if` and `match` are statements only. Always declare `var out: T` before and assign inside branches/arms.
- **No `for x in collection`.** `for` ONLY supports `for i in lo..hi { ... }` (`i` is `i64`, half-open signed `<`, step `+1`, `hi` evaluated once).
- **No mutating `let` bindings or dropping `const`.** `let` is immutable; `&let_var` has type `*const T` and cannot pass to a `*T` parameter. Use `var` when you need mutation or `&x` as `*T`.
- **No `@cfg` on `import`.** Import scanning runs before `@cfg` evaluation, so `@cfg(os == "windows") import win_mod` still tries to open `win_mod.fsc` on Linux. Put `@cfg` on declarations inside the imported file instead.
- **No local `const`.** `const` is top-level only; use `let` inside functions.

## 2. Syntax, Precedence, and Quirks

### Keywords (35)
`fn`, `let`, `var`, `const`, `struct`, `union`, `enum`, `type`, `if`, `else`, `while`, `for`, `in`, `break`, `continue`, `return`, `defer`, `true`, `false`, `null`, `as`, `sizeof`, `alignof`, `offsetof`, `syscall`, `import`, `extern`, `asm`, `static`, `noalias`, `pub`, `comptime`, `match`, `__cpuid`, `__xgetbv`.

(`pub` and `static` are accepted no-ops; all top-level symbols in loaded files are visible across modules.)

### Comments and Separators
- `// line comment` and non-nesting `/* block comment */`.
- Semicolons `;` are optional statement separators (use `;` for multiple statements on one line).
- **Newline rules to respect:**
  1. Never start a wrapped expression line with binary `*` (`foo()\n*p = 1` splits into two statements). Put `*` at the end of the previous line.
  2. Bare `defer stmt` ends at the newline; use `defer { ... }` for multi-line defers.
  3. Put `(` on the same line as a callee.

### Operator Precedence (Lowest to Highest)
1. Statements only (not expressions): `=`, `+=`, `-=`, `*=`, `/=`, `%=`, `|=`, `&=`, `^=`, `<<=`, `>>=`
2. `||` (short-circuit `bool`)
3. `&&` (short-circuit `bool`)
4. `|` (int / SIMD)
5. `^` (int / SIMD)
6. `&` (int / SIMD)
7. `==`, `!=` (`bool`)
8. `<`, `<=`, `>`, `>=` (`bool`)
9. `<<`, `>>` (logical shift for unsigned, arithmetic shift for signed)
10. `+`, `-` (int, float, SIMD, `ptr +/- int`, `ptr - ptr`)
11. `*`, `/`, `%` (int, float, SIMD; no SIMD integer `/`)
12. **`as <Type>`** (binds **tighter** than `* / % + -` and **looser** than unary `- ! ~ & *`)
13. Prefix unary: `-`, `!`, `~`, `&`, `*`
14. Postfix: `.field` (struct/union, single-level `*Struct` auto-deref, slice `.ptr`/`.len`), `[idx]` (index / SIMD const lane extract), `[lo..hi]` (subslice), `(args...)`

**Critical cast and arithmetic traps:**
- `a + b as i64` parses as `a + (b as i64)`. Always parenthesize compound expressions before `as`: `(a + b) as u32`, `(&x) as *void`.
- Binary arithmetic inherits the **left operand's type** (no C integer promotion). `var b: u8 = 200 as u8; b + 100` stays `u8`; cast first: `(b as i64) + 100`.
- Comparisons (`<`, `<=`, `>`, `>=`) become **unsigned** if either operand is unsigned (`u8..u64`, `bool`, `*T`). Never compare a possibly negative `i64` against a `u64` without casting.
- Float literals must begin with a digit (`0.5`, not `.5`). Integer-to-float and float-to-integer assignments/calls/returns require explicit `as`.

### Declarations and Control Flow
```ficsh
import std.io
import std.mem as mem          // qualified access: mem.heap_alloc(...)

const N = 16                   // scalar i64 (or f64 if float expr)
const LUT: [4]i32 = [1, 2, 3, 4] // aggregate const requires explicit `: Type`
var g_count: i64 = 0           // global var requires explicit `: Type`
var g_arr: [4]i64 = [1, 2, 3, 4]
type Millis = i64

enum Mode { Idle = 0, Run, Stop = 10 } // Mode and Mode.Run are both i64

@packed struct Hdr { tag: u8, id: u32 }
@align(64) struct Pad { val: i64 }
union Bits { f: f32, u: u32 }
struct Pair[A, B] { first: A, second: B }

fn add(a: i64, b: i64) -> i64 { return a + b }
fn swap[T](a: *T, b: *T) { let t: T = a[0]; a[0] = b[0]; b[0] = t }
```

- Local `var x: T` without initializer is **always zero-initialized**.
- `if cond { ... } else if cond2 { ... } else { ... }` (braces required; parens around `cond` optional).
- `while cond { ... }` and `for i in lo..hi { ... }` (braces required).
- `match x { Enum.A => { ... } 2, 3 => { ... } 4 => y = 1 _ => { ... } }`: scalar `i64`/int equality only, constant patterns (`eval_const_expr`), evaluated top-to-bottom, no fallthrough, put `_` last.
- `defer`: runs LIFO on block exit, `break`/`continue` (for defers in the loop body), and `return` (after evaluating the return value).
- Non-void functions must return on all reachable CFG paths (compile error otherwise).

### Arrays, Slices, Pointers, Structs, and Function Pointers
- `&arr` on `[N]T` yields `*T` (or `*const T`), NOT `*[N]T`. Pass `&arr[0]` or `&arr` when a `*T` is expected.
- Slice `[]T` is `{ ptr: *T, len: i64 }`. Create from array, pointer, or slice via `base[lo..hi]`. Both `.ptr` and `.len` are readable and assignable.
- Struct literal: `Point { x: 1, y: 2 }` (omitted fields are zero-initialized).
- Global struct literal initializer quirk: fields inside global `var g: S = S { ... }` only accept scalar `eval_const_expr()` values (not nested arrays/structs), whereas global `[...]` array initializers recurse cleanly.
- Pointer auto-deref: `p.field` works on `*Struct` (single level only, not `**Struct`). Indexing `p[0]` works on any `*T` (and is often cleaner than `*p`).
- Function pointer type: `fn(T1, T2) -> Ret` (omit `-> Ret` for `void`; no parameter names in the type). Assign any concrete defined `fn` by name (`let cb: fn(i64, i64) -> i64 = add`). Cannot take a function pointer to an `extern` or generic function directly (wrap it in a small concrete `fn`).
- Foreign function pointer type: `extern fn(T1, T2) -> Ret`, for functions looked up at run time (`dlsym`, `GetProcAddress`, `glXGetProcAddress`). A plain `fn(...)` pointer to such a function traps in `--memory=strict`. A `fn` converts to `extern fn` implicitly; the reverse needs an explicit `as`.

## 3. Attributes and Conditional Compilation

### Attributes
Attach directly above a top-level declaration:

| Attribute | Applies To | Effect |
|---|---|---|
| `@packed` | `struct`, `union` | 1-byte field alignment, no tail padding |
| `@align(N)` | `struct`, `union` | Minimum alignment `N` |
| `@inline`, `@inline(always)`, `@inline(never)` | `fn`, generic `fn` | Controls inlining |
| `@hot`, `@cold` | `fn` (non-generic) | Hints inliner budget |
| `@abi("sysv" \| "win64" \| "aapcs64" \| "darwin_arm64")` | `fn`, `extern fn` | Calling convention override |
| `@link_name("c_sym")` | `extern fn` only | Foreign symbol name (ignored on defined `fn`s) |
| `@export` | `fn` (non-generic) | Exports symbol in `.so` / `.dylib` (`--shared`) |
| `@cfg(cond)` | Any top-level decl | Skips decl when false (multiple `@cfg` AND together) |
| `@alloc` | `fn`, `extern fn` | Tracks returned pointer (static + runtime; captures `arg[0]` size) |
| `@free(i)` | `fn`, `extern fn` | Marks 0-based param `i` (default `0`) freed (static + runtime) |
| `@consume(i)` | `fn`, `extern fn` | Marks param `i` ownership-consumed (static auditor only; no runtime hook) |
| `@realloc(i)` | `fn`, `extern fn` | Marks param `i` reallocated + return newly allocated (captures `arg[1]` size) |
| `@lock_acquire(kind="mutex", arg=0)`, `@lock_release(kind="mutex", arg=0)` | `fn`, `extern fn` | Function locks / unlocks for its caller; required on lock wrappers |

| `@no_bounds_check` | `fn`, generic `fn` | Disables runtime slice/array bounds-check codegen in the function body |

(Keep `@no_bounds_check` separate from `@allow(...)`: `@no_bounds_check` changes runtime codegen, while `@allow(...)` only suppresses static memory-auditor diagnostics.)

### `@cfg(...)` and `comptime if`
Boolean operators: `||`, `&&`, `!`, `(...)`, `key == "val"`, `key != "val"`. Untaken `comptime if` branches are not type-checked.

| Key | Valid String Values |
|---|---|
| `os` | `"linux"`, `"windows"`, `"macos"`, `"android"` |
| `arch` | `"x86_64"`, `"aarch64"` |
| `cpu` | `"baseline"`, `"x86-64-v2"`, `"x86-64-v3"`, `"lse"`, `"armv8.1-a"`, `"apple-m1"`, `"native"` |
| `feature` | `"sse4_1"`, `"popcnt"`, `"avx2"`, `"fma"`, `"bmi1"`, `"lzcnt"`, `"neon"`, `"lse"` |
| `threading` | `"multi"` (default), `"single"` (`--single-threaded`) |
| `output` | `"exe"` (default), `"shared"` (`--shared`) |

## 4. Builtins, SIMD, Inline Asm, and Atomics

### Builtins
- Layout: `sizeof(T) -> i64`, `alignof(T) -> i64`, `offsetof(S, field) -> i64` (valid in `const` and runtime expressions).
- Math: `sqrt(x) -> f32 | f64`, `fma(a, b, c) -> f32 | f64` (requires AArch64 or x86-64 `--cpu=x86-64-v3`/`native` FMA).
- System: `syscall(num [, a1..a6]) -> i64` (max 7 args; Linux/Android kernel ABI).
- x86-64 CPUID: `__cpuid(leaf, subleaf, out_u32_4) -> i64`, `__xgetbv(xcr) -> u64` (x86-64 only).
- Runtime verifier MT hook: `rt_enable_mt()` (prefer `mem_enable_mt()` from `std.mem`, which enables both allocator and verifier).

### SIMD
- Baseline 128-bit (x86-64 SSE2 & AArch64 NEON): `f32x4`, `f64x2`, `i32x4`, `u32x4`, `u8x16`.
- Opt-in 256-bit (`--cpu=x86-64-v3` / AVX2 native only; compile error on baseline/v2/AArch64): `f32x8`, `i32x8`.
- Construction: `T(e0, e1, ...)`, `T.splat(x)`, `T.load(ptr)` (unaligned-safe).
- Store: `T.store(ptr, vec)`.
- Ops: `+`, `-`, `*`, `/` (float vecs only for `/`; `u8x16` supports `+`, `-` on x64), `&`, `|`, `^`, `T.sqrt(v)` (float vecs), `T.fma(a, b, c)` (`f32x4`, `f64x2`, `f32x8` with FMA), `T.hadd(v)` (avoid `u8x16.hadd` on x86-64).
- Lane read: `v[const_idx]` (constant index only, read-only rvalue).

### Inline Assembly (`asm { ... }`, statement only)
Syntax: `asm { "mnemonic" [: "=r"(out_u64) [: "r"(in_val)]] }`, or raw encoding `asm { "db" 0x90, ... }` (x86-64) / `asm { "dw" 0xD503201F, ... }` (AArch64).
- Portable: `"nop"`, `"pause"`, `"mfence"`, `"lfence"`, `"sfence"`, `"int3"`, `"rdtsc"` (out `u64`), `"bswap64"` (out, in), `"bswap32"` (out, in).
- Feature-gated on x86-64 (baseline on AArch64): `"popcnt"` (`x86-64-v2+`), `"lzcnt"` (`x86-64-v3+`), `"tzcnt"` (`x86-64-v3+`).
- x86-64 only: `"cpuid"` (out, opt in leaf), `"bsr"` (out, in), `"bsf"` (out, in), `"db"`.
- AArch64 only: `"dw"`.

### Polymorphic Atomic Intrinsics
Orderings (compile-time constant `0..4`, or `ORDER_*` from `std.sync`): `0=RELAXED`, `1=ACQUIRE`, `2=RELEASE`, `3=ACQ_REL`, `4=SEQ_CST`. Shorthands without `_ord` default to `SEQ_CST`.
- Naturally aligned 8/16/32/64-bit ints, `bool`, and `*T` pointers:
  - `atomic_load(p) -> T` / `atomic_load_ord(p, ord)` (`0, 1, 4`)
  - `atomic_store(p, v)` / `atomic_store_ord(p, v, ord)` (`0, 2, 4`)
  - `atomic_xchg(p, v) -> T` / `atomic_xchg_ord(p, v, ord)` (`0..4`)
  - `atomic_cas(p, exp_ptr: *T, des: T) -> bool` / `atomic_cas_ord(p, exp_ptr, des, succ, fail)` (strong CAS; updates `exp_ptr[0]` on failure; `fail` in `{0,1,4}`, `fail <= succ`, `succ==2 => fail==0`, `succ==3 => fail!=4`)
  - `atomic_cas_val(p, exp: T, des: T) -> T` / `atomic_cas_val_ord(p, exp, des, succ, fail)` (returns previous value)
- Naturally aligned ints and `bool` only (NOT pointers):
  - `atomic_fetch_add/sub/and/or/xor(p, v) -> T` and `*_ord(p, v, ord)` (`0..4`)
- Fences:
  - `atomic_fence()` / `atomic_fence_ord(ord)` (`1, 2, 3, 4` only; `0` is a compile error)

## 5. Standard Library Quick Reference (`std/`)

Do not invent stdlib function names. Every public symbol in `std/` is listed below:

### `std.os`
- Constants: `OS_STDIN`, `OS_STDOUT`, `OS_STDERR`, `OS_O_RDONLY`, `OS_O_WRONLY`, `OS_O_RDWR`, `OS_O_CREAT`, `OS_O_TRUNC`, `OS_O_APPEND`, `OS_O_WRONLY_CREAT_TRUNC`, `OS_PROT_RW`, `OS_MAP_PRIV_ANON`, `OS_CLOCK_MONOTONIC`
- Functions:
  - `os_read(fd: i64, buf: *u8, len: i64) -> i64`
  - `os_write(fd: i64, buf: *const u8, len: i64) -> i64`
  - `os_open(path: *const u8, flags: i64, mode: i64) -> i64`
  - `os_close(fd: i64) -> i64`
  - `os_mmap(len: i64) -> *u8`, `os_munmap(ptr: *u8, len: i64) -> i64`
  - `os_exit(code: i64)`, `os_clock_ns() -> i64`, `os_sleep_ms(ms: i64)`, `os_rdtsc() -> u64`, `os_page_size() -> i64`

### `std.io`
- `io_write_all(fd: i64, ptr: *const u8, len: i64)`
- `io_print(s: *const u8)`, `io_println(s: *const u8)`
- `io_eprint(s: *const u8)`, `io_eprintln(s: *const u8)`
- `io_print_i64(v: i64)`, `io_print_hex(v: u64)`, `io_print_f64(v_in: f64, decimals: i64)`

### `std.fmt`
- `struct StrBuf { data: *u8, len: i64, cap: i64 }`
- `strbuf_init(sb: *StrBuf, initial_cap: i64)`, `strbuf_free(sb: *StrBuf)`, `strbuf_reserve(sb: *StrBuf, extra: i64)`
- `strbuf_push_byte(sb: *StrBuf, b: u8)`, `strbuf_push_cstr(sb: *StrBuf, s: *const u8)`, `strbuf_push_i64(sb: *StrBuf, v: i64)`
- `strbuf_cstr(sb: *StrBuf) -> *u8`
- `fmt_parse_i64(s: *const u8, out: *i64) -> bool`

### `std.mem`
- Heap: `heap_alloc(size: i64) -> *u8` (`@alloc`), `heap_free(ptr: *u8)` (`@free(0)`), `heap_realloc(ptr: *u8, new_size: i64) -> *u8` (`@realloc(0)`), `mem_enable_mt()`, `mem_is_mt() -> bool`
- Arena: `struct Arena { base: *u8, pos: i64, cap: i64 }`; `arena_init(a: *Arena, cap: i64)`, `arena_destroy(a: *Arena)`, `arena_reset(a: *Arena)`, `arena_push(a: *Arena, size: i64, align: i64) -> *u8`
- Generational Pool: `struct Handle[T] { idx: u32, gen: u32 }`, `struct Pool[T] { data: *T, gens: *u32, alive: *u8, cap: i64, count: i64 }`; `pool_init[T](p, cap)`, `pool_destroy[T](p)`, `pool_insert[T](p, val) -> Handle[T]`, `pool_get[T](p, h) -> *T`, `pool_remove[T](p, h) -> bool`
- Bytes/Strings: `mem_copy_bytes(dst: *u8, src: *const u8, len: i64)`, `mem_set_bytes(dst: *u8, val: u8, len: i64)`, `mem_cmp_bytes(a: *const u8, b: *const u8, len: i64) -> i64`, `str_len(s: *const u8) -> i64`, `str_equal(a: *const u8, b: *const u8) -> bool`, `hash_fnv1a(p: *const u8, len: i64) -> u64`

### `std.collections`
- `struct Vec[T] { data: *T, len: i64, cap: i64 }`: `vec_init[T](v, cap)`, `vec_free[T](v)`, `vec_push[T](v, item)`, `vec_pop[T](v) -> T`, `vec_slice[T](v) -> []T`
- `struct RingBuf[T] { data: *T, cap: i64, head: i64, tail: i64, len: i64 }`: `ring_init[T](r, cap)`, `ring_free[T](r)`, `ring_push[T](r, item) -> bool`, `ring_pop[T](r, out: *T) -> bool`
- `struct MapI64[V] { keys: *i64, vals: *V, used: *u8, cap: i64, len: i64 }`: `map_init[V](m, cap_pow2)`, `map_free[V](m)`, `map_put[V](m, key: i64, val: V) -> bool`, `map_get[V](m, key: i64, out: *V) -> bool`

### `std.math`
- Constants: `MATH_PI`, `MATH_TAU`, `MATH_HALF_PI`
- Functions: `min_i64`, `max_i64`, `abs_i64`, `abs_f64`, `abs_f32`, `clamp_f64`, `clamp_f32`, `floor_f64`, `sin_f64`, `cos_f64`, `dot_f32x4(a: f32x4, b: f32x4) -> f32`
- PRNG: `struct Rng64 { state: u64 }`; `rng_init(r: *Rng64, seed: u64)`, `rng_next(r: *Rng64) -> u64`

### `std.sync`
- Constants: `ORDER_RELAXED = 0`, `ORDER_ACQUIRE = 1`, `ORDER_RELEASE = 2`, `ORDER_ACQ_REL = 3`, `ORDER_SEQ_CST = 4`
- Fences: `sync_mfence()`, `sync_lfence()`, `sync_sfence()`, `sync_pause()`
- Atomics: `AtomicBool` (`abool_*`), `AtomicI32` (`ai32_*`), `AtomicU32` (`au32_*`), `AtomicI64` (`ai64_*`), `AtomicU64` (`au64_*`), `AtomicPtr[T]` (`aptr_*[T]`) with `_load`, `_load_relaxed`, `_load_acquire`, `_store`, `_store_relaxed`, `_store_release`, `_xchg`, `_cas`, plus `_fetch_add`, `_fetch_add_relaxed`, `_fetch_sub`, `_fetch_and`, `_fetch_or`, `_fetch_xor` on integer atomics.
- Threads: `struct Thread { handle: u64, valid: bool }`; `thread_spawn[T](work: fn(*T), ctx: *T) -> Thread`, `thread_spawn_raw(entry: fn(*void) -> *void, arg: *void) -> Thread`, `thread_valid(t) -> bool`, `thread_join(t: *Thread) -> bool`, `thread_detach(t: *Thread) -> bool`, `thread_yield()`, `thread_id() -> u64`, `cpu_count() -> i64`
- Sync (zero-init ready: `SpinLock`, `Mutex`, `RWLock`, `CondVar`, `Once`):
  - `spin_lock`, `spin_try_lock`, `spin_unlock`
  - `mutex_lock`, `mutex_try_lock`, `mutex_unlock`
  - `rwlock_rdlock`, `rwlock_try_rdlock`, `rwlock_rdunlock`, `rwlock_wrlock`, `rwlock_try_wrlock`, `rwlock_wrunlock`
  - `cond_wait(cv, m)`, `cond_notify_one(cv)`, `cond_notify_all(cv)`
  - `sem_init(s, initial)`, `sem_wait`, `sem_try_wait`, `sem_post`, `sem_post_n(s, n)`
  - `barrier_init(b, count)`, `barrier_wait(b) -> bool`
  - `once_run(o, f: fn())`
- Channel: `chan_init[T](ch, cap) -> bool`, `chan_free[T](ch)`, `chan_close[T](ch)`, `chan_send[T](ch, val) -> bool`, `chan_try_send[T](ch, val) -> bool`, `chan_recv[T](ch, out: *T) -> bool`, `chan_try_recv[T](ch, out: *T) -> bool`
- Pool: `tpool_init(tp, num_workers, queue_cap) -> bool`, `tpool_submit(tp, func: fn(*void), arg: *void) -> bool`, `tpool_try_submit(tp, func, arg) -> bool`, `tpool_wait_idle(tp)`, `tpool_destroy(tp)`, `parallel_for(tp, count, chunk, work: fn(i64, i64, *void), ctx: *void)`

### `std.net`
- `net_init()`, `net_htons(v: u16) -> u16`, `net_ipv4(a: u8, b: u8, c: u8, d: u8) -> u32`, `net_make_addr(ip: u32, port: u16) -> SockAddrIn`
- `net_tcp_socket() -> i64`, `net_tcp_listen(ip: u32, port: u16, backlog: i64) -> i64`, `net_tcp_accept(listen_fd: i64) -> i64`, `net_tcp_connect(ip: u32, port: u16) -> i64`
- `net_send(fd: i64, buf: *const u8, len: i64) -> i64`, `net_recv(fd: i64, buf: *u8, len: i64) -> i64`, `net_close(fd: i64)`

### `std.testing`
- `test_expect(cond: bool, name: *const u8)`, `test_eq_i64(got: i64, want: i64, name: *const u8)`, `test_near_f64(got: f64, want: f64, eps: f64, name: *const u8)`, `test_finish() -> i64`

## 6. Working Cleanly with Memory Verification

Both the static auditor and `--memory=fast` are ON by default:

1. **Pair every allocation with `defer` right after the null check:**
   ```ficsh
   let p = heap_alloc(256)
   if p == null { return 1 }
   defer heap_free(p)
   ```
   The static auditor understands `if p == null { return ... }` and `defer`, so early returns won't leak or warn.
2. **Ownership-taking helpers need `@consume(idx)`:** Unannotated calls `helper(p)` are treated as non-consuming borrows. If `helper` frees `p` or takes ownership, annotate it with `@consume(0)` (do NOT use `@free(0)` on wrappers that call `heap_free` internally, or `--memory=fast` will double-hook the free).
3. **Custom low-level allocators need `@alloc` / `@free(0)` / `@realloc(0)`.**
4. **Lock wrappers need `@lock_acquire(kind="mutex", arg=0)` / `@lock_release(kind="mutex", arg=0)`.** Helpers that allocate into an out-parameter and return success or failure need no annotation.
5. **Never leave heap allocations unfreed at exit.** Under `--memory=fast`, even a clean `return 0` becomes exit code `134` with a leak report if any `heap_alloc` block is still live at process exit.
6. **Pointer casts on `heap_alloc`:** `let arr = heap_alloc(n * sizeof(i64)) as *i64` -> free with `heap_free(arr as *u8)`.
7. **External threads (C callbacks):** Call `mem_enable_mt()` during single-threaded init before any non-FicshScript thread calls into FicshScript code (`--shared` libraries pre-enable this automatically).

## 7. Build, Debug, and Verify Workflow

```bash
# Fast iterate (no optimizer passes, keeps static audit + --memory=fast)
ficshc -O0 app.fsc -o app && ./app

# Standard build (-O2 --cpu=baseline --memory=fast)
ficshc app.fsc -o app && ./app

# Hunt heap UAF, buffer overflows, or pointer-arithmetic escapes
ficshc -O2 --memory=strict app.fsc -o app && ./app
ficshc -O2 --memory=provenance app.fsc -o app && ./app

# Strict CI mode (promote branch-ambiguous memory warnings to errors)
ficshc -O2 --mem-warnings-as-errors app.fsc -o app

# Cross-compile targets
ficshc --target=x86_64-windows -O2 app.fsc -o app.exe
ficshc --target=aarch64-macos --cpu=apple-m1 -O2 app.fsc -o app_mac
ficshc --target=aarch64-linux -O2 app.fsc -o app_arm64
ficshc --target=aarch64-android --shared --soname libjni.so -O2 lib.fsc -o libjni.so

# Check syntax, types, and memory audit without emitting a binary or needing main()
ficshc --check app.fsc
ficshc --check --diagnostics=json app.fsc

# Inspect optimizer decisions or IR when tuning
ficshc -O2 --opt-report --time-passes app.fsc -o app
ficshc -O2 --dump-ir=post app.fsc -o app 2>ir.txt
```

Exit codes:
- `ficshc` returns `0` on success, `1` on compile/CLI error.
- Compiled binaries return `134` on any runtime memory trap (bounds, null deref, double/invalid free, exit leak, strict UAF/OOB, provenance escape) with the failure reason printed to stderr.

## 8. Canonical Idioms

### Complete Program with `Vec[T]`, `MapI64[V]`, `StrBuf`, and `defer`
```ficsh
import std.io
import std.mem
import std.collections
import std.fmt

struct Item {
    id: i64,
    weight: f64,
}

fn main() -> i64 {
    var items: Vec[Item]
    vec_init[Item](&items, 8)
    defer vec_free[Item](&items)

    var lookup: MapI64[i64]
    map_init[i64](&lookup, 32)
    defer map_free[i64](&lookup)

    for i in 0..5 {
        vec_push[Item](&items, Item { id: i + 100, weight: (i as f64) * 1.5 })
        map_put[i64](&lookup, i + 100, i)
    }

    var idx: i64 = 0
    if map_get[i64](&lookup, 103, &idx) {
        let sl = vec_slice[Item](&items)
        var sb: StrBuf
        strbuf_init(&sb, 64)
        defer strbuf_free(&sb)
        strbuf_push_cstr(&sb, "found id=")
        strbuf_push_i64(&sb, sl[idx].id)
        io_println(strbuf_cstr(&sb))
    }
    return 0
}
```

### Shared Library Export (`--shared`)
```ficsh
import std.mem

@export
fn sum_range(n: i64) -> i64 {
    if n <= 0 { return 0 }
    let buf = heap_alloc(n * sizeof(i64)) as *i64
    if buf == null { return -1 }
    defer heap_free(buf as *u8)
    var total: i64 = 0
    for i in 0..n {
        buf[i] = i + 1
        total += buf[i]
    }
    return total
}
```

### Multithreaded Producer-Consumer (`Thread` + `Channel[T]`)
```ficsh
import std.io
import std.sync

struct ProdCtx {
    ch: *Channel[i64],
    count: i64,
}

fn producer(ctx: *ProdCtx) {
    for i in 1..(ctx.count + 1) {
        chan_send[i64](ctx.ch, i)
    }
    chan_close[i64](ctx.ch)
}

fn main() -> i64 {
    var ch: Channel[i64]
    if !chan_init[i64](&ch, 16) { return 1 }
    defer chan_free[i64](&ch)

    var ctx = ProdCtx { ch: &ch, count: 100 }
    var th = thread_spawn[ProdCtx](producer, &ctx)
    if !thread_valid(th) { return 1 }

    var sum: i64 = 0
    var val: i64 = 0
    while chan_recv[i64](&ch, &val) {
        sum += val
    }
    thread_join(&th)

    io_print("sum = "); io_print_i64(sum); io_println("")
    return 0
}
```
