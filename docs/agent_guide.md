# FicshScript Guide for AI Coding Agents (`ficshc` 26.3.4.2)

Write new programs as `.fsc` (legacy `.fs` draws a warning). This reference describes the compiler and `std/` in [26.3.4.2](../CHANGELOG.md#26342-2026-12-29). For GPU code start with [section 9](#9-gpu-compute).

## 1. Hard Rules: Do Not Hallucinate

FicshScript looks superficially like a mix of Rust, Zig, and C, so agents commonly hallucinate features from those languages. Do NOT generate any of the following:

- **No methods, `impl` blocks, `self`, traits, interfaces, or operator overloading.** All operations on structs are free functions (`vec_push(&v, 10)`, never `v.push(10)`). Only built-in SIMD types have static methods (`f32x4.splat(...)`).
- **Call-site generic type inference works for functions; explicit `[T]` is still required on struct types/literals and return-only calls.** Generic functions infer `[T]` from arguments whenever every type parameter appears in the parameter list (`swap(&a, &b)`, `vec_push(&v, 10)`, `chan_send(&ch, i)`, `thread_spawn(work, &ctx)`). Always write explicit `[T]` on generic struct types/literals (`Vec[i64]`, `Pair[i64, f64] { ... }`) and return-only generic calls (`empty[i64]()`). Max 8 generic parameters (type and const parameters together) per declaration. Value parameters (`const N: u32`) are described under *Declarations and Control Flow* in section 2. Generic instantiations may nest at most 64 deep (an instance requested from another instance's signature or body, e.g. a generic calling itself with an ever-larger type such as `*T`); beyond that the compiler stops with `generic instantiation depth limit (64) exceeded: ...` naming the chain. An error inside a generic instance is followed by `note: in instantiation of name[Type] requested at file:line` lines, innermost first (`--diagnostics=json` adds an `instantiations` array). A generic template is also checked where it is written, even if nothing instantiates it: the compiler lowers it once with opaque placeholder types and reports what does not depend on `T` (undefined names, argument counts, concrete type mismatches, bodies that do not parse, depth-limit recursion) with `note: in generic template name[T], checked with placeholder types, declared at file:line` (JSON: the last `instantiations` entry has `"placeholder":true`). Code that depends on `T` (arithmetic, bitwise/shift ops, comparisons, literal adaptation, field access, indexing/slicing, dereference, calls through `T`, casts, `for` loops, compound assignments, and atomics) is accepted there with an absorbing unknown result type and checked concretely at each instantiation; no bounds syntax exists or is needed, and checking continues past those statements so later `T`-independent errors are still reported. A placeholder-dependent nonpositive array size such as `[8 - sizeof(T)]u8` leaves the shape unknown. Concrete instantiations still require positive bounds. Other unhandled `T`-dependent failures can end the placeholder check early. The check runs only when the rest of the program compiled without errors.
- **Local array literals work (`let a = [1, 2, 3]`, `var b: [3]u8 = [1, 2, 3]`), but no slice literals (`&[1, 2, 3]`).** Build slices explicitly with `[..]`, `[lo..]`, `[..hi]`, or `[lo..hi]` (`a[..]`, `b[1..]`, `ptr[0..n]`, `"hello"[..]`). Empty array literals `[]` are not allowed; typed local array literals require exact length.
- **No built-in `string` / `str` type, and no implicit string-to-slice coercion.** String literals have type `*const u8` (NUL-terminated in `.rodata`) and **never** implicitly coerce to `[]const u8`; slice explicitly with `"hello"[..]` (type `[]const u8`). Use `*const u8` for C-strings, `*u8` for mutable buffers, `[]u8` / `[]const u8` for byte slices, and `StrBuf` (`std.fmt`) for dynamic string building.
- **No `\u{...}` or octal escapes, and unknown escapes are a compile error.** Supported escapes in both string and char literals: `\n`, `\t`, `\r`, `\0`, `\\`, `\"`, `\'`, and `\xHH` (exact two hex digits, e.g. `"\x1B[31m"`, `'\x1B'`). Any other `\X` fails to compile.
- **No octal integer prefix (`0o755`) and no C-style literal suffixes (`u`, `U`, `L`, `UL`, `ULL`, `f`).** Only decimal, hex (`0xFF`), and binary (`0b1010`), with explicit bit-width suffixes (`i8`, `i16`, `i32`, `i64`, `u8`, `u16`, `u32`, `u64`, e.g. `0x7Fu32`, never `0x7Fu`).
- **No `var p: *T = 0` anywhere (local or global).** Use `null`, `null as *T`, or omit the initializer on `var` (`var p: *T` zero-initializes to `null`).
- **No `pub`, `static`, `isize`, or `usize`.** Use `i64`/`u64` directly; every top-level symbol is visible to the files that import its module. **Import every module you use a name from:** a name resolves in the file's own module, then in its direct imports, and a name that is declared only in a loaded module the file does not import is a compile error (`'helper' is declared in module 'c', which this file does not import; add 'import c'`). Imports are not transitive (`import std.io` does not give you `std.mem`'s names even though `std.io` imports it); mutual imports are fine.
- **No closures, lambdas, nested functions, tuples, destructuring (except the values of an enum variant in `match`), exceptions, `goto`, `do-while`, `switch`, `++`, `--`, `::`, `..=`, or ternary `?:`.**
- **No `if`-expressions or `match`-expressions.** Both `if` and `match` are statements only. Always declare `var out: T` before and assign inside branches/arms. Every `match` arm requires `{ ... }`.
- **No mutating `let` bindings or dropping `const`.** `let` always requires `= expr` and is immutable; `&let_var` has type `*const T` and cannot pass to a `*T` parameter. Use `var` when you need mutation or `&x` as `*T`.
- **No local `const`.** `const` is top-level only (supports scalars, string literals `const S = "hi"` and string constant aliases `const S2 = S`, and aggregate `.rodata` tables); use `let` inside functions.
- **Binary assets.** Use top-level `const DATA = @embed_bytes("assets/table.bin")` for a `[]const u8` with compile-time `DATA.len`, or declare `const DATA: [16]u8 = @embed_bytes("header.bin")` to require an exact size. Paths resolve relative to the declaring file, then explicit `-I` directories. No NUL is appended. See [embedding binary files](spec.md#embedding-binary-files).
- **Do not drop a `@must_use` result.** `thread_join(&t)`, `chan_send(&ch, v)`, `map_put(&m, k, v)`, `os_write(fd, p, n)`, `gpu_sync(&q)` and similar calls are a compile error as bare statements. Check the result, or write `let _ = thread_join(&t)` to ignore it. The full list is in [stdlib.md](stdlib.md#results-that-must-be-used).
- **No built-in `Result`, `Option`, `?`, `catch` or `throw`.** Errors are values: `Res[T, E]` from `std.result` with `let v = try f()`, or a code. For "no value" use a `null` pointer, `bool` or your own `enum Opt[T] { Some(T), None }`. Always write the enum's name: `Res.Ok(v)`, not `Ok(v)`.
- **Numbers are not enums, and `match` on an enum names every variant** (or has a `_` arm). Flags need an open enum: `enum Access { Read = 1, Write = 2, _ }`.

## 2. Syntax, Precedence, and Quirks

### Keywords (33)
`fn`, `let`, `var`, `const`, `struct`, `union`, `enum`, `type`, `if`, `else`, `while`, `loop`, `for`, `in`, `break`, `continue`, `return`, `defer`, `errdefer`, `try`, `true`, `false`, `null`, `as`, `sizeof`, `alignof`, `offsetof`, `import`, `extern`, `asm`, `noalias`, `match`, `when`. Naming anything after one of these is a compile error (JSON code `reserved_word`).

### Comments and Separators
- `// line comment` and non-nesting `/* block comment */`.
- Semicolons `;` are optional statement separators (use `;` for multiple statements on one line).
- Commas `,` are required between `struct`/`union`/`enum` fields/variants, struct literal fields, and array literal elements. Optional trailing commas are accepted in `struct`/`union`/`enum` definitions, struct literals, array literals, parameter lists, call arguments, and generic type lists.
- **Newline rules to respect:**
  1. Never start a wrapped expression line with binary `*` (`foo()\n*p = 1` splits into two statements). Put `*` at the end of the previous line.
  2. Bare `defer stmt` tracks balanced `()`, `[]`, and `{}` across lines; use `defer { ... }` for multi-statement defers.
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
14. Postfix: `.field` (struct/union, single-level `*Struct` auto-deref, slice `.ptr`/`.len`), `[idx]` (index / SIMD const lane extract), `[lo..hi]` / `[..]` / `[lo..]` / `[..hi]` (subslice), `(args...)`

**Literals, casts, and strict typing rules:**
- Integer literals accept optional explicit suffixes (`i8`, `i16`, `i32`, `i64`, `u8`, `u16`, `u32`, `u64`, e.g., `0u64`, `10u8`, `-128i8`). Unsuffixed integer and float literals adapt automatically to the expected target type in declarations, assignments, calls, returns, and binary operations (range-checked at compile time; unconstrained defaults are `i64` and `f64`).
- `a + b as i64` parses as `a + (b as i64)`. Always parenthesize compound expressions before `as`: `(a + b) as u32`, `(&x) as *void`.
- Assignments, calls, returns, and binary arithmetic/bitwise/comparison operators require matching operand types — there is no implicit int-to-int or float-to-float widening/narrowing between typed expressions (cast explicitly with `as`). Shift counts (`<<`, `>>`) accept any integer type without coercing the left operand.
- Float literals must begin with a digit (`0.5`, not `.5`). Integer-to-float and float-to-integer conversions require explicit `as`.

### Declarations and Control Flow
```ficsh
import std.io
import std.mem as mem          // qualified access: mem.heap_alloc(...)

const N = 16                   // scalar i64 (or f64 if float expr)
const TAG = "v1"               // string *const u8 in .rodata (sliceable as TAG[..])
const LUT: [4]i32 = [1, 2, 3, 4] // aggregate const requires explicit `: Type`
var g_count: i64 = 0           // global var requires explicit `: Type`
var g_arr: [4]i64 = [1, 2, 3, 4]
type Millis = i64

enum Mode { Idle = 0, Run, Stop = 10 } // distinct type, represented as i64
enum Color: u8 { Red, Green, Blue }    // one byte; a trailing `_` makes an enum open (any u8 value is legal)
enum Res[T] { Ok(T), Err(i64) }        // variants that carry values (tagged union); types only, no names

@packed struct Hdr { tag: u8, id: u32 }
@align(64) struct Pad { val: i64 }
@align(64) var g_counter: i64 = 0
union Bits { f: f32, u: u32 }
struct Pair[A, B] { first: A, second: B }
struct VecN[T, const N: u32] { data: [N]T }   // const generic: N is a compile-time u32

fn add(a: i64, b: i64) -> i64 { return a + b }
fn swap[T](a: *T, b: *T) { let t: T = a[0]; a[0] = b[0]; b[0] = t }
fn len_of[T, const N: u32](a: [N]T) -> u32 { return N }   // N inferred from the array length
```

- **Const generics (`const N: u32` in a generic list):**
  - The parameter type must be an integer type, an enum or `bool` (floats, pointers, and structs are `const generic parameter must have an integer, bool or enum type`). Const and type parameters mix in any order, share the limit of 8, and an explicit argument list must name all of them in declaration order (`VecN[i32, 4]`, `sum_n[i32, 4](&a)`; `VecN[i32]` is `wrong number of generic type arguments for struct`).
  - Inside the declaration `N` is a compile-time value of its declared type, usable as an expression (`while i < N`, `if B {`) and in array lengths (`[N]T`, `[N * 2]T`). It has exactly that type: `var i: i64` compared with a `u32` `N` is a type mismatch, and `return N` from an `i64` function needs `N as i64`.
  - Explicit arguments are constant expressions: literals, `sizeof(...)`, arithmetic, top-level `const` values. They must fit the parameter type (`VecN[i32, -1]` for `u32`: `integer constant out of range for target type`), a typed `const K: i64` does not fit a `u32` parameter (`const generic argument does not fit parameter type`), floats are `float constant cannot be used for const generic parameter`, and a local variable is `local variable is not a compile-time constant`.
  - Infer `N` from an array passed by value to `[N]T` or a generic struct argument (`fn first[T, const N: u32](v: *const VecN[T, N])` called as `first(&v)` with `v: VecN[i32, 4]`). Slice lengths are runtime values, and `&arr` is `*T` rather than `*[N]T`, so neither supplies `N`. Return-only calls need explicit arguments (`mk[i64, 5]()`); two arrays of different lengths for one `N` conflict.
  - Every distinct argument tuple is a different type (`VecN[i32, 4]` is not `VecN[i32, 5]`). A negative or zero array length from a const parameter is `array size must be a positive integer`.
- Ordinary local `var x: T` without initializer is **zero-initialized**. GPU `@shared var` needs explicit writes. `let` always requires `= expr`. A local binding (parameter, `let`, `var`, or `for` binding) shadows any module-level name in expression and call position until the end of its block (a shadowing local in a constant expression is a compile error; type annotations are unaffected).
- `if cond { ... } else if cond2 { ... } else { ... }` (braces required; parens around `cond` optional).
- `while cond { ... }` and `loop { ... }` (infinite loop; does not fall through without `break`).
- `for` loops:
  - Range: `for i in lo..hi [by step] [rev] { ... }` (`i: i64`, half-open `[lo, hi)`, positive `step`, `rev` visits the exact reverse sequence).
  - Collection (`[]T`, `[]const T`, or `[N]T`): `for x in seq [rev] { ... }`, `for &x in seq [rev] { ... }`, `for i, x in seq [rev] { ... }`, `for i, &x in seq [rev] { ... }`. On `[]const T` or immutable `let`/`const`/temporary arrays, `&x` binds `*const T`. To iterate a string literal, slice it explicitly: `for ch in "hi"[..] { ... }`.
- `match x { Enum.A => { ... } 2, 3 => { ... } _ => { ... } }`: the matched value is an integer, `bool`, enum or pointer (a pointer matches only `null`); patterns are constants of that type, braces are required on every arm, no fallthrough. Compile errors: two patterns with the same value, a pattern outside the value's type (`300` or `-1` for a `u8`), any arm after `_`, and a closed enum whose variants are not all covered when there is no `_` arm. If every arm of an exhaustive enum `match` returns, no `return` is needed after it.
- Enums are nominal: `let m: Mode = 1` is an error, write `1 as Mode` (a constant that is no variant is a compile error, a run-time value traps; `--memory=off` does not check). An enum converts implicitly to its representation type only (`let n: i64 = mode`); a variant constant also adapts to any integer type it fits. Different enums do not compare or assign. Arithmetic gives an integer, so write `m = (m + 1) as Mode`; `m += 1` is an error.
- Enums with values: build with `Res.Ok(3)`, `Shape.Rect(2.0, 3.0)`, `Opt.None`; read only with `match r { Res.Ok(v) => { ... } Res.Err(e) => { ... } }`. Name every value or write `_` for it. Names are immutable copies; to change a value in place, assign a whole new one (`s = Shape.Circle(r * 2.0)`). Type arguments come from the expected type or the values, else write `Opt[i64].None`. No nested patterns, no `==`, no `as`, no field access. An enum such as `enum Opt[T] { Some(T), None }` over a pointer is stored as that pointer, and `Opt.Some(null)` is an error. See [enums with values](spec.md#enums-with-values).
- `defer`: runs LIFO on block exit, `break`/`continue` (for defers in the loop body), and `return`. `return e` evaluates `e` first, copying an aggregate value (struct, union, array, slice) out before any defer runs, so `defer heap_free(p); return *p` returns the contents `*p` had at the `return`. `return`, and a `break`/`continue` aimed at a loop outside the defer body, are compile errors inside a `defer` (`control flow cannot leave a defer body`); a loop that starts inside the defer body may use its own `break`/`continue`.
- `errdefer stmt` / `errdefer { ... }`: like `defer`, but runs only when a `return` fails. The function must say which results succeed: `fn init(b: *Buf) -> @status(ok: 0) i64`, `@status(ok: >= 0) i64`, `@status(ok: true) bool`, `@status(ok: St.Done, St.Partial) St`, `@status(ok: != null) *T`. `@status` implies `@must_use`. See [`@status` and `errdefer`](spec.md#status-and-errdefer).
- `try`: for enums with exactly the variants `Ok` and `Err`, such as `Res[T, E]` from `std.result`. `let v = try f()`, `v = try f()`, or `try f()` when `Ok` has no value. On `Err` it runs `errdefer` and `defer`, then returns that error; this function's `Err` must carry the same types. Not inside a larger expression: write `let a = try f()` first, and `return f()` rather than `return try f()`. A dropped error result is a compile error. See [error results](spec.md#error-results-and-try).
- Non-void functions must return on all reachable CFG paths (compile error otherwise).

### Arrays, Slices, Pointers, Structs, and Function Pointers
- Local array literal: `let a = [1, 2, 3]` (`[3]i64`), `var b: [3]u8 = [1, 2, 3]` (adapts unsuffixed literals; exact length required when typed). `&arr` on `[N]T` yields `*T` (or `*const T`), NOT `*[N]T`. Pass `&arr[0]` or `&arr` when a `*T` is expected.
- Slice `[]T` is `{ ptr: *T, len: i64 }`, and `[]const T` is `{ ptr: *const T, len: i64 }`. `[]T` converts implicitly to `[]const T`; dropping `const` requires explicit `as []T`. Create slices via `base[lo..hi]`, `base[..]`, `base[lo..]`, or `base[..hi]` (raw pointers require explicit `ptr[lo..hi]`; string literals and `const` strings support `"hi"[..]` → `[]const u8`). Slicing `*const T`, `[]const T`, `let`/`const` arrays, temporary arrays, or string literals produces `[]const T`. Both `.ptr` and `.len` are readable (and assignable on mutable `var` slices).
- Struct literal: `Point { x: 1, y: 2 }` (commas required between fields, optional trailing comma; omitted fields are zero-initialized). Global `const`/`var` initializers support recursive nested structs and arrays.
- Pointer auto-deref: `p.field` works on `*Struct` (single level only, not `**Struct`). Indexing `p[0]` works on any `*T` (and is often cleaner than `*p`).
- Function pointer type: `fn(T1, T2) -> Ret` (omit `-> Ret` for `void`; no parameter names in the type; optional inline ownership effects `fn(i64) -> @alloc *u8`, `fn(@free *u8)`, `fn(@consume *u8)`, `fn(@realloc *u8, i64) -> *u8`). Assign any concrete defined `fn` by name (`let cb: fn(i64, i64) -> i64 = add`). Cannot take a function pointer to an `extern` or generic function directly (wrap it in a small concrete `fn`).
- Foreign function pointer type: `extern fn(T1, T2) -> Ret`, for functions looked up at run time (`dlsym`, `GetProcAddress`, `glXGetProcAddress`). A plain `fn(...)` pointer to such a function traps in `--memory=strict`. A `fn` converts to `extern fn` implicitly; the reverse needs an explicit `as`.

## 3. Attributes, Inline Contracts, and Conditional Compilation

### Declaration Attributes
Attach directly above a top-level declaration:

| Attribute | Applies To | Effect |
|---|---|---|
| `@packed` | `struct`, `union` (including generic) | 1-byte field alignment, no tail padding |
| `@align(N)` | `struct`, `union` (including generic), global `var` | Minimum alignment `N` |
| `@inline(always)`, `@inline(never)` | `fn`, generic `fn` | Controls inlining |
| `@hot`, `@cold` | `fn` (non-generic) | Hints inliner budget |
| `@abi("c" \| "sysv" \| "win64" \| "aapcs64" \| "darwin_arm64")` | `fn`, generic `fn`, `extern fn` | Calling convention override |
| `@link_name("c_sym")` | `extern fn` only | Foreign symbol name |
| `@export` | `fn` (non-generic) | Exports a shared library symbol (`--shared`) or defines an external COFF symbol (`--emit=obj`) |
| `@no_bounds_check` | `fn`, generic `fn` | Disables runtime slice/array bounds-check codegen in the function body |
| `@must_use` | `fn`, generic `fn`, `extern fn` | Dropping the result is a compile error; `let _ = f()` ignores it on purpose |
| `@allow(mem_...)` | `fn`, generic `fn` | Suppresses static memory-auditor diagnostic category (`mem_all`, `mem_leak`, etc.) |
| `@kernel`, `@kernel(workgroup = [64, 1, 1])` | `fn`, generic `fn` | Void GPU entry point; launch from the host |
| `@device`, `@host` | `fn` | Restrict a helper to one execution domain |

(Keep `@no_bounds_check` separate from `@allow(...)`: `@no_bounds_check` changes runtime codegen, while `@allow(...)` only suppresses static memory-auditor diagnostics.)

### Inline Parameter & Return Contracts
Contracts sit directly on the parameter or return type in `fn` and `extern fn` signatures (and `extern fn` parameters must be named):
- **Parameter contracts** (before `name: Type`): `@free` / `@free("dom")`, `@consume`, `@reads(len)`, `@writes(len)`, `@writes_all(len)`, `@inout(len)`, `@reads_cstr`, `@writes_cstr`, `@nonnull`, `@escapes`, `@region_init`, `@region_destroy`, `@region_reset`, `@use_res("kind")`, `@release_res("kind")`, `@acquire("kind")`, `@try_acquire("kind")`, `@release("kind")`, `@thread_entry`, `@thread_ctx`, `@thread_join`, `@thread_detach`.
- **Return contracts** (after `->`, before return type): `@alloc(["dom",] [sz_param,] [zeroed])`, `@realloc(["dom",] ptr_param [, sz_param])`, `@region_alloc(reg_param [, sz_param])`, `@acquire_res("kind" [, fail=null|false|"<0"|"0"])`.

```ficsh
fn page_alloc(bytes: i64) -> @alloc("page", bytes) *u8 { return os_mmap(bytes) }
fn page_free(@free("page") p: *u8, bytes: i64) { os_munmap(p, bytes) }
fn release_buf(@consume p: *u8) { heap_free(p) }
fn audio_lock(@acquire("mutex") a: *Audio) { mutex_lock(&a.mtx) }
fn audio_unlock(@release("mutex") a: *Audio) { mutex_unlock(&a.mtx) }
```

### Conditional Compilation (`when`)
`when cond { ... } [else when cond2 { ... }]* [else { ... }]` works at both top level (including conditional `import`s) and inside functions. Boolean operators: `||`, `&&`, `!`, `(...)`, `key == "val"`, `key != "val"`. Untaken branches are lexically skipped (imports are not loaded and code is not type-checked).

| Key | Valid String Values |
|---|---|
| `os` | `"linux"`, `"windows"`, `"macos"`, `"android"` |
| `arch` | `"x86_64"`, `"aarch64"` |
| `cpu` | `"baseline"`, `"x86-64-v2"`, `"x86-64-v3"`, `"lse"`, `"armv8.1-a"`, `"apple-m1"`, `"native"` |
| `feature` | `"sse4_1"`, `"popcnt"`, `"avx2"`, `"fma"`, `"bmi1"`, `"lzcnt"`, `"neon"`, `"lse"` |
| `threading` | `"multi"` (default), `"single"` (`--single-threaded`) |
| `output` | `"exe"` (default), `"shared"` (`--shared` or `--emit=obj`) |
| `memory` | `"off"`, `"fast"`, `"verified"`, `"strict"`, `"provenance"`, `"tsan"`, `"full"` |
| `sanitize` | `"quarantine"`, `"uninit"`, `"provenance"`, `"cfi"`, `"tsan"` |
| `gpu` | `"on"` or `"off"` (`--gpu=off`); build setting, not hardware detection |
| `exec_domain` | `"host"`, `"device"` (including plain helper copies) |
| `gpu_backend` | `"vulkan"`, `"amd"`, `"nvidia"` (SASS and PTX), `"metal"`, `"none"` on host |
| `gpu_arch` | `"spirv"` or a target spelling like `"gfx1101"` or `"sm_89"` |
| `gpu_feature` | e.g. `"fp64"`, `"atomic_i64_shared"`, `"coop_matrix"`; [full list](spec.md#conditional-compilation-when) |
| `vulkan_version` | `"1.0"` through `"1.4"` |

Use the last four keys **inside functions only**. Each device target gets a separate evaluation. Host `cpu` and `feature` predicates are invalid in device code.

## 4. Intrinsics, SIMD, Raw `asm`, and Atomics

### Builtins & `@intrinsics`
The CPU feature gates and system operations here describe **host code**. For device code use [section 9](#9-gpu-compute).

- Layout: `sizeof(T) -> i64`, `alignof(T) -> i64`, `offsetof(S, field) -> i64` (valid in `const` and runtime expressions).
- Math: `@sqrt(x) -> f32 | f64`, `@fma(a, b, c) -> f32 | f64` (requires AArch64 or x86-64 `--cpu=x86-64-v3`/`native` FMA).
- System: `@syscall(num [, a1..a6]) -> i64` (max 7 args; Linux/Android kernel ABI).
- Hardware ops:
  - Portable: `@nop()`, `@pause()`, `@mfence()`, `@lfence()`, `@sfence()`, `@trap()`, `@rdtsc() -> u64`, `@stack_ptr() -> u64`, `@umulhi(a: u64, b: u64) -> u64`, `@bswap64(x: u64) -> u64`, `@bswap32(x: u32) -> u32`.
  - Feature-gated on x86-64 (baseline on AArch64): `@popcnt(x: u64) -> u64` (`x86-64-v2+`), `@lzcnt(x: u64) -> u64` (`x86-64-v3+`), `@tzcnt(x: u64) -> u64` (`x86-64-v3+`).
  - x86-64 only: `@bsr(x: u64) -> u64`, `@bsf(x: u64) -> u64`, `@cpuid(leaf, subleaf, out_u32_4) -> i64`, `@xgetbv(xcr) -> u64`, `@rep_movsb(dst: *u8, src: *const u8, len: u64)`, `@rep_stosb(dst: *u8, val: u8, len: u64)`.
- Runtime verifier MT hook: `@rt_enable_mt()` (prefer `mem_enable_mt()` from `std.mem`, which enables both allocator and verifier).

### SIMD
- Baseline 128-bit (x86-64 SSE2 & AArch64 NEON): `f32x4`, `f64x2`, `i32x4`, `u32x4`, `u8x16`.
- Opt-in 256-bit (`--cpu=x86-64-v3` / AVX2 native only; compile error on baseline/v2/AArch64): `f32x8`, `i32x8`, `f64x4`.
- Construction: `T(e0, e1, ...)`, `T.splat(x)`, `T.load(ptr)` (unaligned-safe).
- Store: `T.store(ptr, vec)`.
- Ops: `+`, `-`, `*`, `/` (float vecs only for `/`; `u8x16` supports `+`, `-` on x64), `&`, `|`, `^`, `T.sqrt(v)` (float vecs), `T.fma(a, b, c)` (`f32x4`, `f64x2`, `f32x8`, `f64x4` with FMA), `T.hadd(v)` (avoid `u8x16.hadd` on x86-64), `u8x16.min(a, b) -> u8x16`, `u8x16.eq_mask(a, b) -> u32` (16-bit lane-equality bitmask, baseline SSE2/NEON), `u8x16.eq_mask4(a, b) -> u64`.
- Lane read: `v[const_idx]` (constant index only, read-only rvalue).
- Kernels on all four GPU paths support the five 128-bit types in arguments and private, shared or global memory. `u8x16` arithmetic wraps per byte; GPU `u8x16.hadd` sums modulo 256. Use `.eq_mask`/`.eq_mask4` for byte comparisons. Integer vector division, integer `.sqrt`, vector `==`/`!=`, unary `-`/`~` and `as` to/from a vector are GPU compile errors.

#### Host AVX2 codec and DSP intrinsics

Use `--cpu=x86-64-v3` or `--cpu=native` on an x86-64 host with AVX2. Fused operations also require FMA. Baseline, v2, AArch64 and GPU code reject the extensions below, including the new 128-bit byte helpers and fused variants. Existing 128-bit `.fma` keeps its original availability. Each 256-bit value has size and alignment 32 bytes. Loads and stores accept unaligned addresses.

The signatures use `const` to mark a required integer constant expression. Pass the expression directly, as in `i32x8.shr_imm(v, 12)`. Lane zero occupies the lowest address.

```text
f64x4(e0: f64, e1: f64, e2: f64, e3: f64) -> f64x4
f64x4.splat(x: f64) -> f64x4
f64x4.load(p: *const f64) -> f64x4
f64x4.store(p: *f64, v: f64x4) -> void
f64x4.sqrt(v: f64x4) -> f64x4
f64x4.hadd(v: f64x4) -> f64
f64x4.fma(a: f64x4, b: f64x4, c: f64x4) -> f64x4
f64x4.min(a: f64x4, b: f64x4) -> f64x4
f64x4.max(a: f64x4, b: f64x4) -> f64x4
f32x8.min(a: f32x8, b: f32x8) -> f32x8
f32x8.max(a: f32x8, b: f32x8) -> f32x8

f32x4.fnmadd(a: f32x4, b: f32x4, c: f32x4) -> f32x4
f32x4.fmsub(a: f32x4, b: f32x4, c: f32x4) -> f32x4
f64x2.fnmadd(a: f64x2, b: f64x2, c: f64x2) -> f64x2
f64x2.fmsub(a: f64x2, b: f64x2, c: f64x2) -> f64x2
f32x8.fnmadd(a: f32x8, b: f32x8, c: f32x8) -> f32x8
f32x8.fmsub(a: f32x8, b: f32x8, c: f32x8) -> f32x8
f64x4.fnmadd(a: f64x4, b: f64x4, c: f64x4) -> f64x4
f64x4.fmsub(a: f64x4, b: f64x4, c: f64x4) -> f64x4

f32x4.to_f64(v: f32x4) -> f64x4
f64x4.to_f32(v: f64x4) -> f32x4
f32x8.to_i32_trunc(v: f32x8) -> i32x8
f32x8.to_i32_round(v: f32x8) -> i32x8
i32x8.to_f32(v: i32x8) -> f32x8
f32x8.bitcast_i32(v: f32x8) -> i32x8
i32x8.bitcast_f32(v: i32x8) -> f32x8
```

- `f64x4` supports lane-wise `+ - * /`, bitwise `& | ^`, and read-only `v[i] -> f64` with constant `i` from 0 through 3. `hadd` computes `(v[0] + v[2]) + (v[1] + v[3])`.
- `fma`, `fnmadd` and `fmsub` compute `a*b+c`, `-(a*b)+c` and `a*b-c` with a single rounding. Floating `min` and `max` select the second operand on ties (including opposite signed zeros) or unordered comparisons (NaNs). Operand order matters.
- `f32x4.to_f64` widens four floats and `f64x4.to_f32` narrows four doubles in lane order. Narrowing uses the current MXCSR rounding mode. The conversions respect MXCSR subnormal handling. Both stay out of speculative motion and common-subexpression elimination.
- Bitcasts preserve all 256 bits. Integer conversions use signed i32 lanes. Truncation rounds toward zero. `to_i32_round` and `to_f32` use the current MXCSR rounding mode (normally nearest, ties to even). The compiler keeps these conversions out of common-subexpression elimination and loop-invariant motion across rounding-mode changes. Masked invalid float-to-int conversions, including NaN and overflow, produce `-2147483648`. For PCM, clamp first with `f32x8.min(f32x8.max(v, lo), hi)`.

```text
i32x8.shl_imm(v: i32x8, const imm: integer) -> i32x8
i32x8.shr_imm(v: i32x8, const imm: integer) -> i32x8
i32x8.sar_imm(v: i32x8, const imm: integer) -> i32x8
i32x8.shl64_imm(v: i32x8, const imm: integer) -> i32x8
i32x8.shr64_imm(v: i32x8, const imm: integer) -> i32x8
i32x8.shl_var(v: i32x8, counts: i32x8) -> i32x8
i32x8.shr_var(v: i32x8, counts: i32x8) -> i32x8
i32x8.sar_var(v: i32x8, counts: i32x8) -> i32x8
i32x8.shl64_var(v: i32x8, counts: i32x8) -> i32x8
i32x8.shr64_var(v: i32x8, counts: i32x8) -> i32x8
i32x8.cmpeq(a: i32x8, b: i32x8) -> i32x8
i32x8.cmpgt(a: i32x8, b: i32x8) -> i32x8
i32x8.movemask(v: i32x8) -> u32
i32x8.blend_imm(a: i32x8, b: i32x8, const imm8: integer) -> i32x8
i32x8.blendv(a: i32x8, b: i32x8, mask: i32x8) -> i32x8
i32x8.min(a: i32x8, b: i32x8) -> i32x8
i32x8.max(a: i32x8, b: i32x8) -> i32x8
i32x8.mul_epu32(a: i32x8, b: i32x8) -> i32x8
i32x8.pmulhuw(a: i32x8, b: i32x8) -> i32x8
i32x8.gather_i32(base: *const i32, idx: i32x8, const scale: integer) -> i32x8
```

- Shift and blend immediates range from 0 through 255. Shifts operate on eight 32-bit lanes or, for `64` forms, four little-endian 64-bit lanes. Variable shifts use one unsigned count of matching width per lane. Counts at least the lane width produce zero, or copies of the sign bit for arithmetic right shift (`sar`). `shr` always zero-fills.
- Comparisons return all ones for true and zero for false. `cmpgt`, `min` and `max` use signed ordering. `movemask` uses `vmovmskps` so bit `i` is bit 31 of lane `i` and bits 8 through 31 are zero. `blend_imm` selects lane `i` from `b` when bit `i` is set, otherwise from `a`. `blendv` selects **each byte** from `b` when the corresponding mask byte has bit 7 set.
- `mul_epu32` multiplies unsigned lanes 0, 2, 4 and 6. Each product occupies its original lane (low 32 bits) and the next lane (high 32 bits). `pmulhuw` returns the high 16 bits of each of sixteen unsigned 16-bit products.
- Gather reads eight 4-byte values at byte addresses `address(base) + sign_extend(idx[i]) * scale`. Scale must be 1, 2, 4 or 8 **bytes**. Negative indices are valid within the allocation. Every lane must be readable even if the caller uses only one result. Gather observes intervening writes. The selected memory mode applies to the individual reads.

```text
i32x8.cvtepi8(v: u8x16) -> i32x8
i32x8.cvtepu8(v: u8x16) -> i32x8
i32x8.unpacklo32(a: i32x8, b: i32x8) -> i32x8
i32x8.unpackhi32(a: i32x8, b: i32x8) -> i32x8
i32x8.pack_i16(lo: i32x8, hi: i32x8) -> i32x8
i32x8.pack_u16(lo: i32x8, hi: i32x8) -> i32x8
i32x8.cmpgt_i16(a: i32x8, b: i32x8) -> i32x8
i32x8.add_i16(a: i32x8, b: i32x8) -> i32x8
i32x8.sub_i16(a: i32x8, b: i32x8) -> i32x8
i32x8.cvtepu16(v: i32x4) -> i32x8
i32x8.permute64_imm(v: i32x8, const imm8: integer) -> i32x8
i32x8.permute32(v: i32x8, indices: i32x8) -> i32x8
i32x8.pshufb(v: i32x8, mask: i32x8) -> i32x8
u8x16.pack_u8(lo: i32x4, hi: i32x4) -> u8x16
u8x16.blendv(a: u8x16, b: u8x16, mask: u8x16) -> u8x16
u8x16.unpacklo(a: u8x16, b: u8x16) -> u8x16
u8x16.unpackhi(a: u8x16, b: u8x16) -> u8x16
u8x16.movemask(v: u8x16) -> u32
u8x16.pshufb(v: u8x16, mask: u8x16) -> u8x16
u8x16.shr_bytes_imm(v: u8x16, const imm: integer) -> u8x16
i32x8.lo128(v: i32x8) -> i32x4
i32x8.hi128(v: i32x8) -> i32x4
i32x8.insert128(v: i32x8, half: i32x4, const lane: integer) -> i32x8
f32x8.lo128(v: f32x8) -> f32x4
f32x8.hi128(v: f32x8) -> f32x4
f32x8.insert128(v: f32x8, half: f32x4, const lane: integer) -> f32x8
f64x4.lo128(v: f64x4) -> f64x2
f64x4.hi128(v: f64x4) -> f64x2
f64x4.insert128(v: f64x4, half: f64x2, const lane: integer) -> f64x4
```

- `u8x16.pack_u8` treats each input as eight signed 16-bit words. It clamps each word to 0 through 255, placing the eight bytes from `lo` before the eight from `hi`.
- `u8x16.blendv` selects byte `b[j]` when bit 7 of `mask[j]` is set and `a[j]` otherwise. Bit j of `u8x16.movemask` is bit 7 of byte j. The upper sixteen result bits are zero.
- `u8x16.unpacklo` interleaves bytes 0 through 7 in the order `a[0], b[0], …, a[7], b[7]`. `unpackhi` does the same for bytes 8 through 15.
- `cvtepi8` sign-extends the low eight bytes. To extend the high eight, use `i32x8.cvtepi8(u8x16.shr_bytes_imm(v, 8))`. Byte shifts move toward byte zero, fill with zeros and accept 0 through 255. Counts of 16 or more clear the vector.
- `cvtepu8` zero-extends the low eight bytes. To extend the high eight, use `i32x8.cvtepu8(u8x16.shr_bytes_imm(v, 8))`.
- Unpack, pack and byte shuffle work independently within each 128-bit half. Unpack interleaves the low or high pair of dwords from each input, starting with `a`. Both i32x8 pack methods saturate signed dwords to 16-bit values (signed for `pack_i16`, unsigned 0 through 65535 for `pack_u16`) in the order `lo[0..3], hi[0..3], lo[4..7], hi[4..7]`. Each shuffle mask byte selects a source byte by its low four bits or produces zero if bit 7 is set.
- `cmpgt_i16` treats both operands as sixteen signed words, producing 0xffff on true and 0 on false. `add_i16` and `sub_i16` wrap independently modulo 65536. `cvtepu16` zero-extends the eight unsigned words of the 128-bit input to eight dwords.
- Both permutations can cross the 128-bit boundary and repeat source lanes. For output qword `j`, `permute64_imm` selects input qword `(imm8 >> (2*j)) & 3` with an immediate in 0 through 255. For example, `i32x8.permute64_imm(i32x8.pack_u16(a,b),0xd8)` places all eight saturated words from `a` before those from `b`. Output dword `j` of `permute32` takes input dword `indices[j] & 7`.
- `lo128` and `hi128` extract the lower and upper halves. `insert128` replaces half 0 or 1 and preserves the other half.

### Raw Machine Code (`asm { ... }`, statement only)
Use `@intrinsics` for named hardware operations; `asm { ... }` is strictly for raw instruction encoding:
- x86-64: `asm { db 0x90, 0x90 }` (raw bytes).
- AArch64: `asm { dw 0xD503201F }` (raw 32-bit instruction words).

### Polymorphic `@atomic_*` Intrinsics
All 11 host atomic intrinsics take explicit contextual ordering tags: `relaxed`, `acquire`, `release`, `acq_rel`, `seq_cst`. (`@atomic_fetch_min` and `@atomic_fetch_max` exist only inside GPU kernels; see section 9.)
- Naturally aligned 8/16/32/64-bit ints, `bool`, and `*T` pointers (`@atomic_load` also accepts `*const T`):
  - `@atomic_load(p, ord) -> T` (`relaxed`, `acquire`, `seq_cst`)
  - `@atomic_store(p, v, ord)` (`relaxed`, `release`, `seq_cst`)
  - `@atomic_xchg(p, v, ord) -> T` (`relaxed`..`seq_cst`)
  - `@atomic_cas(p, exp_ptr: *T, des: T, succ, fail) -> bool` (strong CAS; updates `exp_ptr[0]` on failure; `fail` in `{relaxed, acquire, seq_cst}`, `fail <= succ`, `succ==release => fail==relaxed`, `succ==acq_rel => fail!=seq_cst`)
  - `@atomic_cas_val(p, exp: T, des: T, succ, fail) -> T` (returns previous value)
- Naturally aligned ints and `bool` only (NOT pointers):
  - `@atomic_fetch_add/sub/and/or/xor(p, v, ord) -> T` (`relaxed`..`seq_cst`)
- Fences:
  - `@atomic_fence(ord)` (`acquire`, `release`, `acq_rel`, `seq_cst`; `relaxed` is a compile error)

## 5. Standard Library Quick Reference (`std/`)

Use these signatures and the [standard library reference](stdlib.md). `std.gpu` is covered in section 9.

### `std.os`
- Constants: `OS_STDIN`, `OS_STDOUT`, `OS_STDERR`, `OS_O_RDONLY`, `OS_O_WRONLY`, `OS_O_RDWR`, `OS_O_CREAT`, `OS_O_TRUNC`, `OS_O_APPEND`, `OS_O_WRONLY_CREAT_TRUNC`, `OS_PROT_RW`, `OS_MAP_PRIV_ANON`, `OS_CLOCK_MONOTONIC`
- Functions:
  - `os_read(fd: i64, buf: *u8, len: i64) -> i64`
  - `os_write(fd: i64, buf: *const u8, len: i64) -> i64`
  - `os_open(path: *const u8, flags: i64, mode: i64) -> i64`
  - `os_close(fd: i64) -> i64`
  - `os_mmap(len: i64) -> *u8`, `os_munmap(ptr: *u8, len: i64) -> i64`
  - Low-level untracked VM helpers (allocator/runtime internals): `os_mprotect_none(ptr, len) -> i64`, `os_mprotect_rw(ptr, len) -> i64`, `os_mmap_aligned(size, align, out_raw: **u8) -> *u8`, `os_munmap_aligned(base, size, raw_base) -> i64`, `os_mremap(old_ptr, old_len, new_len) -> *u8` (Linux/Android only)
  - `os_exit(code: i64)`, `os_clock_ns() -> i64`, `os_sleep_ms(ms: i64)`, `os_rdtsc() -> u64`, `os_page_size() -> i64`

### `std.fs`
- Constants: `FS_SEEK_SET`, `FS_SEEK_CUR`, `FS_SEEK_END`; `FS_KIND_UNKNOWN`, `FS_KIND_FILE`, `FS_KIND_DIR`, `FS_KIND_SYMLINK`, `FS_KIND_OTHER`
- Structs: `FsStat { size, mode, kind, mtime_ns, atime_ns, ctime_ns, ino, nlink }`, `FsDirEntry { name: [260]u8, name_len, kind, ino }`, opaque `FsDir`
- Metadata/ops: `fs_stat(path, out) -> i64`, `fs_lstat(path, out) -> i64`, `fs_fstat(fd, out) -> i64`, `fs_exists(path) -> bool`, `fs_lseek(fd, offset, whence) -> i64`, `fs_fsync(fd) -> i64`, `fs_mkdir(path, mode) -> i64`, `fs_mkdir_p(path, mode) -> i64`, `fs_rename(old_path, new_path) -> i64`, `fs_unlink(path) -> i64`, `fs_rmdir(path) -> i64`
- Directories (`@acquire_res("dir", fail=null)`): `fs_dir_open(path) -> *FsDir`, `fs_dir_next(d, out: *FsDirEntry) -> bool` (skips `.` and `..`), `fs_dir_close(d)`
- Paths: `fs_cwd(buf: []u8) -> i64`, `fs_set_cwd(path) -> i64`, `fs_exe_path(buf: []u8) -> i64`, `fs_exe_dir(buf: []u8) -> i64`

### `std.dynlib`
- Constants: `DYNLIB_LAZY`, `DYNLIB_NOW`, `DYNLIB_LOCAL`, `DYNLIB_GLOBAL`, `DYNLIB_SYSTEM_ONLY`
- Owned (`@acquire_res("dynlib", fail=null)`): `dynlib_open(path, flags) -> *void`, `dynlib_sym(lib, name) -> *void`, `dynlib_close(lib) -> bool`
- Pinned/self/lookup: `dynlib_open_pinned(path, flags) -> *void`, `dynlib_close_pinned(lib) -> bool`, `dynlib_self() -> *void`, `dynlib_path_of_addr(addr: *const void, buf: []u8) -> i64`
- Cast resolved function symbols to `extern fn(...)` (not `fn(...)`) so `--memory=strict` CFI and foreign-buffer checks apply cleanly.

### `std.env`
- `env_get(name, buf: []u8) -> i64` (returns value length excluding NUL, `-1` if unset; if `buf` is too small, returns exact required length so caller can allocate `need + 1` and retry)
- `env_has(name) -> bool`, `env_set(name, val) -> i64`, `env_unset(name) -> i64`

### `std.process`
- Constants: `PROC_STDIO_INHERIT`, `PROC_STDIO_NULL`, `PROC_STDIO_PIPE`, `PROC_STDIO_FD`
- Structs: `ProcEnvPair { key, val }` (`val == null` removes key), `ProcOpts { cwd, env_overrides, clear_env, stdin_mode, stdout_mode, stderr_mode, stdin_fd, stdout_fd, stderr_fd }`, `ProcStatus { exited, exit_code, signal }`, opaque `Process`
- Functions (`@acquire_res("process", fail=null)`): `proc_spawn(argv: []const *const u8, opts: *const ProcOpts) -> *Process`, `proc_pid(p) -> i64`, `proc_write_stdin(p, buf, len) -> i64`, `proc_read_stdout(p, buf, len) -> i64`, `proc_read_stderr(p, buf, len) -> i64`, `proc_close_stdin(p)`, `proc_try_wait(p, out) -> i64`, `proc_kill(p) -> i64`, `proc_wait(p, out) -> i64`, `proc_close(p)`, `proc_run(argv, opts, out) -> i64`

### `std.io`
- `io_write_all(fd: i64, ptr: *const u8, len: i64) -> @status(ok: 0) i64` (check it, or `let _ =`)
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
- Heap: `heap_alloc(size: i64) -> @alloc("heap", size) *u8`, `heap_alloc_zeroed(size: i64) -> @alloc("heap", size, zeroed) *u8`, `heap_free(@free("heap") ptr: *u8)`, `heap_realloc(ptr: *u8, new_size: i64) -> @realloc("heap", ptr, new_size) *u8`, `mem_enable_mt()`, `mem_is_mt() -> bool`, `checked_mul_i64(a: i64, b: i64) -> i64`, `checked_add_i64(a: i64, b: i64) -> i64`
- Arena: `struct Arena { base: *u8, pos: i64, cap: i64 }`; `arena_init(@region_init a: *Arena, cap: i64)`, `arena_destroy(@region_destroy a: *Arena)`, `arena_reset(@region_reset a: *Arena)`, `arena_push(a: *Arena, size: i64, align: i64) -> @region_alloc(a, size) *u8`
- Generational Pool: `struct Handle[T] { idx: u32, gen: u32 }`, `struct Pool[T] { data: *T, gens: *u32, alive: *u8, cap: i64, count: i64, next_free: i64, bump: i64, free_head: i32, free_next: *i32 }`; `pool_init[T](p, cap)`, `pool_destroy[T](p)`, `pool_insert[T](p, val) -> Handle[T]`, `pool_get[T](p, h) -> *T`, `pool_remove[T](p, h) -> bool`
- Bytes/Strings: `mem_copy_bytes(dst: *u8, src: *const u8, len: i64)` (non-overlapping ranges only), `mem_move_bytes(dst: *u8, src: *const u8, len: i64)` (overlap-safe), `mem_set_bytes(dst: *u8, val: u8, len: i64)`, `mem_cmp_bytes(a: *const u8, b: *const u8, len: i64) -> i64`, `str_len(s: *const u8) -> i64`, `str_equal(a: *const u8, b: *const u8) -> bool`, `hash_fnv1a(p: *const u8, len: i64) -> u64`

### `std.collections`
- `struct Vec[T] { data: *T, len: i64, cap: i64 }`: `vec_init[T](v, cap)`, `vec_free[T](v)`, `vec_push[T](v, item)` (traps exit `134` on OOM), `vec_pop[T](v) -> T` (traps exit `134` if empty in checked modes), `vec_slice[T](v) -> []T`
- `struct RingBuf[T] { data: *T, cap: i64, head: i64, tail: i64, len: i64 }`: `ring_init[T](r, cap)`, `ring_free[T](r)`, `ring_push[T](r, item) -> bool`, `ring_pop[T](r, out: *T) -> bool`
- `struct MapKV[V] { key: i64, val: V }`, `struct MapI64[V] { kv: *MapKV[V], used: *u8, cap: i64, len: i64 }` (`used[i] == 0` empty, `0x80 | h2` non-zero occupied control tag for 16-way SIMD probing): `map_init[V](m, cap_pow2)`, `map_free[V](m)`, `map_put[V](m, key: i64, val: V) -> bool`, `map_get[V](m, key: i64, out: *V) -> bool`
- Overflow note: in checked modes, overflowing backing sizes in `vec_init`, `ring_init`, `map_init`, `pool_init`, `arena_init`, `arena_push`, `heap_alloc*`/`heap_realloc`, or `chan_init` trap with allocation-size overflow (exit `134`).

### `std.math`
- Constants: `MATH_PI`, `MATH_TAU`, `MATH_HALF_PI`, `MATH_INV_TAU`
- Functions: `min_i64`, `max_i64`, `abs_i64`, `abs_f64`, `abs_f32`, `clamp_f64`, `clamp_f32`, `floor_f64`, `sin_f64`, `cos_f64`, `dot_f32x4(a: f32x4, b: f32x4) -> f32`
- PRNG: `struct Rng64 { state: u64 }`; `rng_init(r: *Rng64, seed: u64)`, `rng_next(r: *Rng64) -> u64`

### `std.sync`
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
- Channel: `chan_init[T](ch, cap) -> bool`, `chan_free[T](ch)`, `chan_close[T](ch)`, `chan_send[T](ch, val) -> bool`, `chan_try_send[T](ch, val) -> bool`, `chan_recv[T](ch, out: *T) -> bool`, `chan_try_recv[T](ch, out: *T) -> bool`, `chan_len[T](ch) -> i64` (approximate under concurrency)
- Pool: `tpool_init(tp, num_workers, queue_cap) -> bool`, `tpool_submit(tp, func: fn(*void), arg: *void) -> bool`, `tpool_try_submit(tp, func, arg) -> bool`, `tpool_wait_idle(tp)`, `tpool_destroy(tp)`, `parallel_for(tp, count, chunk, work: fn(i64, i64, *void), ctx: *void)`

### `std.net`
- Constants & struct: `AF_INET`, `SOCK_STREAM`, `SOCK_DGRAM`, `SOL_SOCKET`, `SO_REUSEADDR`; `struct SockAddrIn` (platform-adjusted IPv4 address struct)
- `net_init()`, `net_htons(v: u16) -> u16`, `net_ipv4(a: u8, b: u8, c: u8, d: u8) -> u32`, `net_make_addr(ip: u32, port: u16) -> SockAddrIn`
- `net_tcp_socket() -> i64`, `net_tcp_listen(ip: u32, port: u16, backlog: i64) -> i64`, `net_tcp_accept(listen_fd: i64) -> i64`, `net_tcp_connect(ip: u32, port: u16) -> i64`
- `net_send(fd: i64, buf: *const u8, len: i64) -> i64`, `net_recv(fd: i64, buf: *u8, len: i64) -> i64`, `net_close(fd: i64)`

### `std.result`
- `enum Res[T, E] { Ok(T), Err(E) }`: the error result for new code that can fail; use it with `try` and `match`

### `std.testing`
- `test_expect(cond: bool, name: *const u8)`, `test_eq_i64(got: i64, want: i64, name: *const u8)`, `test_near_f64(got: f64, want: f64, eps: f64, name: *const u8)`, `test_finish() -> i64`

## 6. Working Cleanly with Memory Verification

FicshScript is a **memory-verified** language (not fully memory-safe): raw pointers, manual allocation, C FFI, and raw `asm` remain unrestricted, while both the static auditor and `--memory=fast` are ON by default (step up to `--memory=verified`, `strict`, `provenance`, `tsan`, `full`, or `--sanitize=*` for stronger runtime checks):

1. **Pair every allocation with `defer` right after the null check:**
   ```ficsh
   let p = heap_alloc(256)
   if p == null { return 1 }
   defer heap_free(p)
   ```
   The static auditor understands `if p == null { return ... }` and `defer`, so early returns won't leak or warn.
   In a function that hands the memory to its caller, use `errdefer heap_free(b.p)` with `@status(ok: ...)`: it frees on failing returns only. Leaving such memory allocated on a failing return is a compile error.
2. **Ownership-taking helpers need inline `@consume`:** Unannotated calls `helper(p)` are treated as non-consuming borrows. If `helper` frees `p` or takes ownership, annotate the parameter with `@consume` (`fn helper(@consume p: *u8)`) — do NOT use `@free` on wrappers that call `heap_free` internally, or `--memory=fast` will double-hook the free.
3. **Custom low-level allocators need inline `@alloc` / `@free` / `@realloc`:** `fn my_alloc(n: i64) -> @alloc("dom", n) *u8`, `fn my_free(@free("dom") p: *u8)`, `fn my_realloc(p: *u8, n: i64) -> @realloc("dom", p, n) *u8`.
4. **Lock wrappers need inline `@acquire` / `@try_acquire` / `@release`:** `fn my_lock(@acquire("mutex") m: *MyMtx)` (kinds: `"mutex"`, `"spinlock"`, `"rwlock_rd"`, `"rwlock_wr"`). Helpers that allocate into an out-parameter and return success or failure need no annotation: the auditor knows every allocation such a call made, and that the caller owns them only when it succeeded (`true`, the `ok` value of a `@status`, or `Ok`).
5. **Never leave heap allocations unfreed at exit.** Under `--memory=fast`, even a clean `return 0` becomes exit code `134` with a leak report if any `heap_alloc` block is still live at process exit.
6. **Pointer casts on `heap_alloc`:** `let arr = heap_alloc(n * sizeof(i64)) as *i64` -> free with `heap_free(arr as *u8)`.
7. **Take a slice again after its container may have grown.** `vec_push`, `strbuf_push_*` and any helper that frees or grows the container can move the buffer, and earlier slices and `v.data` copies still point to the old one. The auditor follows this through calls: using a view after a call that always frees or replaces the buffer is an error, after one that only may do so (`vec_push`) a warning.
   ```ficsh
   var s = vec_slice(&v)
   vec_push(&v, 1)
   s = vec_slice(&v)      // without this line: potential use of a stale slice or pointer
   ```
8. **External threads (C callbacks):** Call `mem_enable_mt()` during single-threaded init before any non-FicshScript thread calls into FicshScript code (`--shared` libraries pre-enable this automatically).

## 7. Build, Debug, and Verify Workflow

```bash
# Fast iterate (no optimizer passes, keeps static audit + --memory=fast)
ficshc -O0 app.fsc -o app && ./app

# Standard build (-O2 --cpu=baseline --memory=fast)
ficshc app.fsc -o app && ./app

# Hunt heap/stack overflows, UAF, provenance escapes, or data races
ficshc -O2 --memory=verified app.fsc -o app && ./app
ficshc -O2 --memory=strict app.fsc -o app && ./app
ficshc -O2 --memory=provenance app.fsc -o app && ./app
ficshc -O2 --memory=tsan app.fsc -o app && ./app
ficshc -O2 --memory=full app.fsc -o app && ./app
ficshc -O2 --memory=verified --sanitize=cfi,tsan app.fsc -o app && ./app

# Strict CI mode (promote branch-ambiguous memory warnings to errors)
ficshc -O2 --mem-warnings-as-errors app.fsc -o app

# Cross-compile targets
ficshc --target=x86_64-windows -O2 app.fsc -o app.exe
ficshc --target=x86_64-windows --emit=obj -O2 lib.fsc -o lib.obj
ficshc --target=aarch64-macos --cpu=apple-m1 -O2 app.fsc -o app_mac
ficshc --target=aarch64-linux -O2 app.fsc -o app_arm64
ficshc --target=aarch64-android --shared --soname libjni.so -O2 lib.fsc -o libjni.so

# Check syntax, types, generic templates, and memory audit without emitting a binary or needing main()
ficshc --check app.fsc
ficshc --check --diagnostics=json --max-errors=50 app.fsc

# See docs/source_tools.md for queries, rename previews and caching
ficshc --semantic-index app.fsc
ficshc -O0 -g app.fsc -o app

# Inspect optimizer decisions, surviving memory checks, audit stats, or IR when tuning
ficshc -O2 --opt-report --time-passes --audit-stats app.fsc -o app
ficshc -O2 --interleave=auto --opt-report app.fsc -o app
ficshc -O2 --memory=verified --mem-report=missed app.fsc -o app
ficshc -O2 --dump-ir=post app.fsc -o app 2>ir.txt
```

Fix errors from the JSON fields rather than from `message` alone: `expected` and `found` are the two types (left and right operand for an operator), `help` says what to write, `note` lists the declaration, fields or variants. Apply `fix` as it is (replace `line:col`..`endLine:endCol` with `text`); it never narrows a value. If there is only `help` with a narrowing cast, check that the value fits first. A failed statement can hide later ones in the same function, so check again after each round. `python3 tools/ficsh.py fix main.fsc --apply` does these rounds for all `fix` edits and prints the errors that are left; run it first after an upgrade.

| Message contains | Cause | Fix |
|---|---|---|
| `argument type mismatch in function call`, `type mismatch in variable initializer` | No implicit conversions | Apply `fix`, or the cast in `help` after checking that the value fits. A string for `[]const u8` needs `[..]`; a struct for a pointer needs `&` |
| `which this file does not import` | Imports are not transitive | Add the named `import` to this file |
| `is dropped; use it, or write` | `@must_use` or error result ignored | Handle it: `if f() != 0 { ... }`, `try f()`. Use `let _ =` only if failure does not matter |
| `does not cover` | `match` without all variants | Add the listed arms. Prefer them to `_` |
| `expected parameter name`, `expected a name after` | Keyword used as a name | Rename it |
| `expected expression` near `if` or `match` | They are statements | `var x: T` first, assign in the branches |
| `'try' must be` | `try` inside a larger expression | `let v = try f()` on its own line, then use `v` |
| `constant is not the value of any variant of this enum` | Cast of a number that no variant has | Correct number, or end the enum with `_` |
| `definite memory leak before return` | An early return skips the free | `defer heap_free(p)` after the null check; `errdefer` if the caller gets the memory on success |
| `definite use-after-free`, `potential use of a stale slice or pointer` | Pointer or slice kept across a free or `vec_push` | Take the slice again after the call |
| `definite null pointer dereference` | Pointer used where it is certainly null | Check it, or assign it first. An unchecked `heap_alloc` compiles and traps at run time if it fails: write `if p == null { return ... }` |

Never silence a memory error with `--no-mem-audit` or `@allow(...)`, and never fix a type error by casting until it compiles: both hide the bug the check found.

To choose how a new function reports failure: `Res[T, E]` with `try` for new code; `@status(ok: 0) i64` for thin wrappers over the OS, C or the GPU and for code that already returns codes; `bool` or a nullable pointer if "not there" is an ordinary answer. [porting.md](porting.md) has compiled before and after examples for older FicshScript, C, Rust and Zig.

Exit codes:
- `ficshc` returns `0` on success, `1` on compile/CLI error, `70` on an internal GPU compiler error (`gpu_ice`).
- Compiled binaries return `134` on any runtime trap (bounds, null deref, allocation-size overflow, double/invalid free, exit leak, strict UAF/OOB, provenance escape, `vec_pop` on empty `Vec`, or `vec_push` OOM) with the failure reason printed to stderr.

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
    vec_init(&items, 8)
    defer vec_free(&items)

    var lookup: MapI64[i64]
    map_init(&lookup, 32)
    defer map_free(&lookup)

    for i in 0..5 {
        vec_push(&items, Item { id: i + 100, weight: (i as f64) * 1.5 })
        let _ = map_put(&lookup, i + 100, i)
    }

    var idx: i64 = 0
    if map_get(&lookup, 103, &idx) {
        let sl = vec_slice(&items)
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
        let _ = chan_send(ctx.ch, i)
    }
    chan_close(ctx.ch)
}

fn main() -> i64 {
    var ch: Channel[i64]
    if !chan_init(&ch, 16) { return 1 }
    defer chan_free(&ch)

    var ctx = ProdCtx { ch: &ch, count: 100 }
    var th = thread_spawn(producer, &ctx)
    if !thread_valid(th) { return 1 }

    var sum: i64 = 0
    var val: i64 = 0
    while chan_recv(&ch, &val) {
        sum += val
    }
    let _ = thread_join(&th)

    io_print("sum = "); io_print_i64(sum); io_println("")
    return 0
}
```

## Vulkan graphics

Use [the Vulkan guide](vulkan_graphics.md), [`std.gfx`](stdlib.md#stdgfx)
and the [triangle](../tests/gpu/graphics/triangle_live.fsc). Build that
fixture with `-I tests/gpu/metal` for the shared shader module. Use
`gfx_init` (or explicit `gfx_init_ex` / `gfx_init_kind` / `gfx_init_drm` to
bypass `FICSH_GPU_BACKEND`) for drawing, `gfx_limits` for `max_image_2d` /
VRAM / slab stats, `@gfx_shader` for entry identities and `@gfx_args` for
snapshots of the bound stage. `@gpu_launch` is compute-only. Use
`gfx_begin_compute` for compute-only recordings and `gfx_begin` for mixed
passes. For 2D compositors and display servers, use `GFX_R8`, sampled
component swizzles (`gfx_image_create_swizzle`), `GfxPass.render_area`,
`gfx_upload_rect` / `gfx_copy_rect` / `gfx_blit_rect` / `gfx_clear_color` /
`gfx_read_rect` / `gfx_read_rects`, non-draining `gfx_destroy_deferred`,
`gpu_wait_timeout`, and (on Linux) `gfx_dmabuf_modifiers`,
`gfx_image_import_dmabuf`, `gfx_wait_sync_fd`, `gfx_submit_fence_fd`, and
external timeline semaphores. For optional ray features, check `gfx_caps`
before building a scene. See the [ray query and pipeline fixture](../tests/gpu/graphics/ray_live.fsc),
[2D dirty-region test](../tests/gpu/graphics/dirty2d_live.fsc),
[server lifetime test](../tests/gpu/graphics/server_mem_live.fsc), and
[DMA-BUF interop test](../tests/gpu/graphics/dmabuf_live.fsc).
Run `tests/gpu/test_vulkan_graphics.sh ./build/ficshc` for emission and
pixel checks. `--check` alone skips device generation. The [example
viewer](../examples/vulkan_scene.fsc) also works offscreen.

## 9. GPU Compute

Use [GPU compute](gpu.md) for target-specific details, [the spec](spec.md#gpu-kernels-and-launches) for the language rules and [`std.gpu`](stdlib.md#stdgpu) for exact signatures. The syntax below is FicshScript; do not generate CUDA launch syntax, shaders or driver bindings.

### Complete program: upload, launch, download, check

```ficsh
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn twice[T](data: []global T, n: u32) {
    let i = @global_id_x()
    if i < n { data[i] = data[i] + data[i] }
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 1 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var host: [100]u32
    for i in 0..100 { host[i] = i as u32 }
    var buf = gpu_alloc[u32](&dev, 100)
    defer gpu_free(&dev, &buf)
    if buf.count != 100 { return 2 }
    if gpu_upload(&q, &buf, host[..]) != GPU_OK { return 3 }

    let cfg = GpuLaunchCfg { grid: Dim3 { x: 2, y: 1, z: 1 } }
    if @gpu_launch(&q, cfg, twice, gpu_slice(&buf), 100u32) != GPU_OK { return 4 }
    if gpu_download(&q, host[..], &buf) != GPU_OK { return 5 }
    for i in 0..100 {
        if host[i] != (i * 2) as u32 { return 6 }
    }
    return 0
}
```

### Kernel rules

1. Import `std.gpu` directly where you launch. `@kernel` returns void. Use `@device` for device-only helpers, `@host` for host-only functions, or a plain function for both. No recursion, heap allocation, host globals, strings, I/O, FFI, indirect calls, `@syscall` or `asm` in device-reachable code.
2. Use `[]global T` for output and `[]const global T` for input, supplied by `gpu_slice(&buf)` and `gpu_const_slice(&buf)`. For `*global T`/`*const global T` use `gpu_ptr`/`gpu_const_ptr`. Never dereference them on the host (`gpu_host_access`). `gpu_alloc[T]` requires `T`; kernel calls can infer it even through global views. Spell out `kernel[f32, 16]` if a const tile size cannot be inferred.
3. `cfg` is passed **by value**, `&q` by pointer. `grid` counts groups, not threads. For positive `n: i64`, 64-wide groups need `((n + 63) / 64) as u32` groups. Guard the final partial group. IDs are `u32`; cast typed `i64` arguments explicitly. Leave fixed workgroup components zero or match them exactly. Dynamic zeros default to 64×1×1; zero grid components mean 1.
4. Declare `@shared var tile: [64]f32` only inside a kernel, without an initializer. Write before reading. Keep `@barrier_workgroup()` outside lane-dependent branches and early returns. Use `@barrier_workgroup_all()` for global visibility in the group. Split grid-wide dependencies into ordered launches. For `@coop_mma_16x16x16_f16_f32` all work-items pass the same arguments.
5. Use `@global_id_x()`, `@local_id_x()`, `@workgroup_id_x()`, `@workgroup_size_x()`, `@num_workgroups_x()` (also `_y`/`_z`) and `@local_linear_id()`. Query `@subgroup_size()` and `@subgroup_lane()` instead of assuming 32. `@subgroup_ballot(b)` returns **`u64`**. `@subgroup_add(v)` reduces participating lanes; `@subgroup_elect()` chooses one. Do not shuffle from an inactive lane.
6. Device atomics take `*global` or `*shared` 32/64-bit integers; include ordering tags. Vulkan 64-bit buffer atomics require device support; 64-bit shared atomics also require Vulkan 1.2+ and explicit workgroup layout. Device `@fma`, bit counts and byte swaps don't require host `--cpu` features. Use 128-bit SIMD, never host AVX2 vectors. See the [intrinsic tables](gpu.md#3-kernel-language).

Optional `@kernel(...)` settings: `max_threads` bounds group size, `min_blocks` needs `workgroup` or `max_threads`, `max_regs` is at least 32. `subgroup_size = 32` or `64` is a requirement, not a hint. `requires = [fp64, dp4a]` can exclude targets. See the [full list](gpu.md#dimensions-and-launch-bounds). Check `--gpu` choices if the compiler skips a kernel.

### Lifetime and errors

- Device and buffer handles are audited separately. `gpu_alloc` uses the device and acquires the buffer; `gpu_free` uses the device and releases the buffer. Register `gpu_shutdown` before any `gpu_free` defers. Free buffers even on early returns. For async work, register `defer let _ = gpu_sync(&q)` **after** buffer defers and check completion explicitly on the success path.
- Async form: `var t: u64` then `@gpu_launch_async(&q, &t, cfg, twice, gpu_slice(&buf), 100u32)`. Check submission, then `gpu_wait(&dev, t)`, `gpu_wait_timeout(&dev, t, timeout_ns)`, or `gpu_poll(&dev, t)` (`GPU_PENDING = 1`). `gpu_sync` is queue-local. For another queue use `gpu_queue_create(&dev)` and `gpu_queue_wait(&other, t)` before dependent work. Async copies take **byte counts**. Keep download destinations and buffers alive through observation.
- Submit from one host thread per device. The eight queues (including default) share 32 slots. A timeout (15 seconds per pending submission in `gpu_wait`, or caller-supplied in `gpu_wait_timeout`) is not cancellation; retry completion before cleanup. A checked in-flight `gpu_free` exits 134. Shutdown retains the device if draining fails (except after `GPU_ERR_DEVICE_LOST`).
- Handle `GPU_OK = 0`, `GPU_ERR_INIT = -1`, `GPU_ERR_ALLOC = -2`, `GPU_ERR_LAUNCH = -3`, `GPU_ERR_UNSUPPORTED = -4`, `GPU_ERR_COPY = -5`, `GPU_ERR_CONFIG = -6`, `GPU_ERR_DEVICE_LOST = -8`. A device trap exits 134, possibly at a later wait. `--gpu-trap=strict` adds allocation, shared initialization and partial barrier checks. It overrides host `--memory`, as do `fast` and `off`.

### Build and verify

```bash
ficshc --check --diagnostics=json app.fsc
ficshc app.fsc -o app                    # default/auto: Vulkan 1.4 only
ficshc --gpu=vulkan:1.4,vulkan:1.3,amd:gfx1101,nvidia:sm_89 app.fsc -o app
ficshc --gpu=nvidia:sm_89 --gpu-emit-only --gpu-emit-dir=art --debug-gpu=verify,report app.fsc
```

Use explicit `amd:gfx…` or `nvidia:sm_…` for native code, `nvidia-ptx:sm_…` for driver JIT. To test native NVIDIA execution, omit PTX and other backends. `FICSH_GPU_BACKEND` selects among runtime drivers, not compiler images. `gpu_device_count()` and `gpu_init(i)` share a zero-based order and deduplicate devices with complete PCI identities. Check `gpu_is_valid` after opening and `gpu_device_caps(&dev, &caps)` before relying on optional features. Report exactly which code was compiled, simulated or run on hardware. See [hardware coverage](gpu.md#6-hardware-coverage).
