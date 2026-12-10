# FicshScript Language & Toolchain Specification (26.3.1.0)

FicshScript is a low-level native systems programming language compiled by `ficshc` directly to x86-64 and AArch64 machine code (Linux ELF64, Android ARMv8-A ELF64, Windows PE32+, and macOS Mach-O 64) with no external compiler, assembler, or linker.

The design makes FicshScript a **memory-verified** systems language rather than a fully memory-safe language: it pairs unrestricted raw pointers and manual memory management with compile-time static auditing and default-on, proof-elided tiered runtime verification, avoiding both garbage collection and borrow-checker restrictions.

## 1. Lexical Structure

- Comments: `//` line comments and non-nesting `/* ... */` block comments.
- Keywords (31): `fn`, `let`, `var`, `const`, `struct`, `union`, `enum`, `type`, `if`, `else`, `while`, `loop`, `for`, `in`, `break`, `continue`, `return`, `defer`, `true`, `false`, `null`, `as`, `sizeof`, `alignof`, `offsetof`, `import`, `extern`, `asm`, `noalias`, `match`, `when`.
- Integer literals: decimal (`123`, `1_000`), hex (`0xFF`), binary (`0b1010`), with optional explicit type suffix (`i8`, `i16`, `i32`, `i64`, `u8`, `u16`, `u32`, `u64`, e.g., `0u64`, `255u8`, `-128i8`). Unsuffixed integer literals adapt to the expected integer type in declarations, assignments, calls, returns, and binary operations (with compile-time range checking), defaulting to `i64` when unconstrained.
- Float literals: decimal with optional exponent (`1.5`, `1e-3`, `2.0f32`, `3f64`). Unsuffixed float literals adapt to `f32` or `f64` from context and default to `f64`; suffixes `f32` and `f64` force an exact type. Literals are converted exactly with round-half-to-even (subnormals included; values past `f64` range become `inf`).
- Character literals: `'a'`, `'\n'`, `'\t'`, `'\r'`, `'\0'`, `'\''`, `'\"'`, `'\\'`, `'\xHH'` (two hex digits). Unknown escape sequences are a compile error. Unsuffixed byte value `0..255` adapting to integer contexts (default `i64`).
- String literals: `"..."`, NUL-terminated `*const u8` stored in `.rodata`. Escapes supported: `\n`, `\t`, `\r`, `\0`, `\\`, `\"`, `\'`, and `\xHH` (two hex digits); unknown or malformed escapes are a compile error. String literals do not implicitly coerce to `[]const u8`; slice explicitly with `"..."[..]`.
- Semicolons `;` are optional statement separators. Binary `*` at the start of a new line terminates the preceding expression so `*ptr = val` on the next line parses as a dereference assignment. Bare `defer stmt` tracks balanced `()`, `[]`, and `{}` across lines; use `defer { ... }` for multi-statement defers.
- Commas `,` are required between `struct`/`union`/`enum` fields/variants and struct/array literal elements, with optional trailing commas accepted in `struct`/`union`/`enum` definitions, struct and array literals, parameter lists, call arguments, and generic type lists.

## 2. Type System

| Category | Types | Size / Align |
|---|---|---|
| Void / Boolean | `void`, `bool` (`true`, `false`) | `0/1`, `1/1` |
| Signed integers | `i8`, `i16`, `i32`, `i64` | `1`, `2`, `4`, `8` |
| Unsigned integers | `u8`, `u16`, `u32`, `u64` | `1`, `2`, `4`, `8` |
| Floating-point | `f32` (IEEE-754 single), `f64` (IEEE-754 double) | `4/4`, `8/8` |
| 128-bit SIMD (baseline) | `f32x4`, `f64x2`, `i32x4`, `u32x4`, `u8x16` | `16/16` |
| 256-bit SIMD (`x86-64-v3`) | `f32x8`, `i32x8` (opt-in, x86-64 AVX2 only) | `32/32` |
| Pointers | `*T`, `*const T`, `*noalias T`, `*const noalias T` (`null`) | `8/8` |
| Arrays | `[N]T` (positive compile-time constant `N`) | `N*sizeof(T)` / `alignof(T)` |
| Slices | `[]T` (`{ ptr: *T, len: i64 }`), `[]const T` (`{ ptr: *const T, len: i64 }`) | `16/8` |
| Aggregates | `struct`, `union`, `enum` (resolves to `i64`), `type Alias = T` | natural C layout unless `@packed`/`@align(N)` |
| Parametric generics | `struct Name[T, U]`, `fn func[T](x: T) -> T` (monomorphized, up to 8 type params, max nesting depth 64) | instantiated per concrete type tuple; templates also checked once with placeholder types |
| Function pointers | `fn(T1, T2) -> Ret` (structural type checking; inline `@alloc`/`@free`/`@consume`/`@realloc` ownership effects) | `8/8` |
| Foreign function pointers | `extern fn(T1, T2) -> Ret` (functions looked up at run time; exempt from the strict-mode signature check, still null-checked) | `8/8` |

Pointer, slice, and conversion rules:
- `null` (type `*void`) assigns to any pointer or function pointer. `*void` converts implicitly with `*T`, and `*const void` with `*const T`. `*T` converts implicitly to `*const T`, and `[]T` converts implicitly to `[]const T`. None of these drop `const`: passing `*const T` as `*void`/`*T` or `[]const T` as `[]T` requires an explicit `as` cast.
- Converting between distinct integer widths or signedness, between `f32` and `f64`, between integers and floats, between distinct non-void pointer types, between pointers and integers, or dropping `const` requires an explicit `as` cast. Unsuffixed numeric literals adapt automatically when in range.
- `as` binds tighter than `* / % + -` and looser than unary `- ! ~ & *`.
- Binary arithmetic, bitwise, and comparison operators require matching operand types (with unsuffixed literals adapting to the typed peer); shift counts (`<<`, `>>`) accept any integer type without coercing the left operand.
- `let` bindings, elements of `[]const T`, and dereferences through `*const T` are immutable; `&arr` on `[N]T` yields `*T` (or `*const T`).
- Slicing supports `base[lo..hi]`, `base[..]` (`0..len`), `base[lo..]` (`lo..len`), and `base[..hi]` (`0..hi`) on fixed arrays, slices, and string literals/constants (raw pointers require explicit `ptr[lo..hi]`). Slicing a `*const T`, `[]const T`, `const`/`let` array, temporary array literal, or string literal yields `[]const T`. String literals (`*const u8`) never implicitly coerce to `[]const u8`; slice explicitly with `"..."[..]`.
- Local array literals `[e0, e1, ...]` allocate a stack `[N]T` array inside functions (zero-copy adopted by `let`/`var` bindings); element types adapt to an expected `[N]T` context (with exact length checking) or infer from the elements.

## 3. Declarations, Attributes, and Modules

### Declarations and Control Flow

- Top-level declarations: `import`, `const`, `var` (explicit `: Type` required, initializer strictly type-checked), `type`, `enum`, `struct`, `union`, `extern "<lib>" fn ...` (named parameters required), `fn`, and `when` blocks.
- A name may be declared once per module in each namespace: types (`struct`, `union`, `enum`, `type`) and values (`const`, `var`, `fn`, `extern fn`). A second declaration is a compile error naming both locations; declarations inside untaken `when` branches do not count, so per-platform variants may share a name.
- Names are lexically scoped: a local binding (parameter, `let`, `var`, or `for` binding) shadows any module-level name in expression position (`fn`, `extern fn`, generic `fn`, `const`, global `var`, struct/union literal head, enum name, or module alias) until the end of its block, in calls `name(...)` and value uses alike, and a `defer` body sees the names in scope at the `defer` (a shadowing local in a constant expression such as an array length or `match` pattern is an error; type annotations and qualified `mod.name` where `mod` is not shadowed are unaffected).
- Constants (`const`) support integer and pure-integer IEEE-754 `f64` constant folding, `sizeof`/`alignof`/`offsetof`, string literals (`const TAG = "v1"`, type `*const u8`, sliceable via `TAG[..]`) and string constant aliases, and read-only global array/struct tables (`const LUT: [4]i32 = [1, 2, 3, 4]`, including nested arrays and structs).
- Statements: `let` (initializer required), `var` (zero-initialized if no initializer), assignments (`=`, `+=`, `-=`, `*=`, `/=`, `%=`, `|=`, `&=`, `^=`, `<<=`, `>>=`), `if / else if / else`, `while`, `loop { ... }`, `for i in lo..hi [by step] [rev] { ... }`, `for [i,] [&]x in seq [rev] { ... }` (over slices `[]T` / `[]const T` and arrays `[N]T`, binding `*const T` for `&x` on `[]const T` and immutable `let`/`const`/temporary arrays), `match expr { pat => { ... }, _ => { ... } }` (braces required on every arm), `break`, `continue`, `return`, LIFO `defer`, `when ... else when ... else`, and raw `asm { db ... }` / `asm { dw ... }`.
- Non-void functions are checked for return reachability along all control-flow paths (a `loop` without `break` does not fall through).
- `defer` statements run last-in first-out when their scope ends, at a `break` / `continue` that leaves their scope, and at `return`. Two rules fix what a `return` and a deferred statement can see of each other:
  - **U6, the return value is captured first.** `return e` evaluates `e` before any pending `defer` runs. For a scalar that is its value. For an aggregate (struct, union, array or slice) it is a copy of the whole value, taken at the `return`. A deferred statement can therefore neither change the returned value nor invalidate it: after `defer heap_free(p); return *p` the caller gets the contents `*p` had when `return` ran. The pointee of an aggregate return is read (a use-after-free or out-of-bounds read there is an error like any other read), and only the pointers stored inside the value leave with it.
  - **U8, no control flow out of a defer body.** `return` is a compile error anywhere inside a `defer`. `break` and `continue` are compile errors unless they target a loop that starts inside the same `defer` body. The message is `control flow cannot leave a defer body: ...`. This is a static rejection in every tier, including `--memory=off`.
- Generic function calls infer `[T, ...]` automatically from call arguments whenever all type parameters appear in the parameter list (`swap(&a, &b)`, `vec_push(&v, item)`). Explicit `[T]` remains accepted on any generic call and is required on generic struct types/literals (`Vec[i64]`, `Pair[i64, f64] { ... }`) and return-only generic calls (`zero[i64]()`). Generic instantiations may nest at most 64 deep (`generic instantiation depth limit (64) exceeded`), and errors inside generic instances include `note: in instantiation of ...` chains. Every generic template is also checked once with opaque placeholder types after lowering (including under `--check`) to catch `T`-independent errors even when uninstantiated.

### Attributes & Inline Contracts

Declaration attributes:

| Attribute | Target | Effect |
|---|---|---|
| `@packed` | `struct`, `union` | Field alignment = 1, no trailing struct padding |
| `@align(N)` | `struct`, `union`, global `var` | Minimum alignment `N` (power-of-two constant) |
| `@inline(always)`, `@inline(never)` | `fn` | Overrides inliner heuristic |
| `@hot`, `@cold` | `fn` | Raises inliner budget (`@hot`) or inhibits inlining (`@cold`) |
| `@abi("c" \| "sysv" \| "win64" \| "aapcs64" \| "darwin_arm64")` | `fn`, `extern fn` | Explicit calling convention |
| `@link_name("sym")` | `extern fn` | Foreign symbol name in dynamic import table |
| `@export` | `fn` | Exports symbol in `.dynsym` (ELF) or `LC_DYLD_EXPORTS_TRIE` (Mach-O) |
| `@no_bounds_check` | `fn` | Disables runtime slice/array bounds-check codegen in the function body |
| `@allow(mem_...)` | `fn` | Suppresses static memory-auditor diagnostic category (`mem_all`, `mem_leak`, etc.) |

Inline parameter and return contracts (on `fn` and `extern fn` signatures):
- Parameter contracts (placed before `name: Type`): `@free` / `@free("dom")`, `@consume`, `@reads(len)`, `@writes(len)`, `@writes_all(len)`, `@inout(len)`, `@reads_cstr`, `@writes_cstr`, `@nonnull`, `@escapes`, `@region_init`, `@region_destroy`, `@region_reset`, `@use_res("kind")`, `@release_res("kind")`, `@acquire("kind")`, `@try_acquire("kind")`, `@release("kind")`, `@thread_entry`, `@thread_ctx`, `@thread_join`, `@thread_detach`.
- Return contracts (placed after `->`, before the return type): `@alloc(["dom",] [sz_param,] [zeroed])`, `@realloc(["dom",] ptr_param [, sz_param])`, `@region_alloc(reg_param [, sz_param])`, `@acquire_res("kind" [, fail=null|false|"<0"|"0"])`.
- Unnamed function-pointer types support only the four inline ownership effects: `fn(i64) -> @alloc *u8`, `fn(@free *u8)`, `fn(@consume *u8)`, and `fn(@realloc *u8, i64) -> *u8`.

### Conditional Compilation (`when`)

`when cond { ... } [else when cond2 { ... }]* [else { ... }]` works identically at top level (including conditional `import`s) and inside function bodies. Predicates combine `key == "val"`, `key != "val"`, `!`, `&&`, `||`, and parentheses:

- `os`: `"linux"`, `"windows"`, `"macos"`, `"android"`
- `arch`: `"x86_64"`, `"aarch64"`
- `cpu`: `"baseline"`, `"x86-64-v2"`, `"x86-64-v3"`, `"lse"`, `"armv8.1-a"`, `"apple-m1"`, `"native"`
- `feature`: `"sse4_1"`, `"popcnt"`, `"avx2"`, `"fma"`, `"bmi1"`, `"lzcnt"`, `"neon"`, `"lse"`
- `threading`: `"multi"` (default), `"single"` (`--single-threaded`)
- `output`: `"exe"` (default), `"shared"` (`--shared`)
- `memory`: `"off"`, `"fast"`, `"verified"`, `"strict"`, `"provenance"`, `"tsan"`, `"full"`
- `sanitize`: `"quarantine"`, `"uninit"`, `"provenance"`, `"cfi"`, `"tsan"` (matches active orthogonal sanitizer flags enabled by the `--memory=*` preset or `--sanitize=*`)

Untaken `when` branches are lexically skipped: imports inside them are not loaded, and declarations/statements inside them are not type-checked.

### Intrinsics (`@name(...)`) and Raw `asm`

- Hardware & system intrinsics: `@rdtsc()`, `@stack_ptr() -> u64`, `@umulhi(a: u64, b: u64) -> u64`, `@pause()`, `@nop()`, `@trap()`, `@mfence()`, `@lfence()`, `@sfence()`, `@bswap64(x: u64) -> u64`, `@bswap32(x: u32) -> u32`, `@popcnt(x: u64) -> u64`, `@lzcnt(x: u64) -> u64`, `@tzcnt(x: u64) -> u64`, `@bsr(x: u64) -> u64`, `@bsf(x: u64) -> u64`, `@cpuid(leaf, subleaf, out) -> i64`, `@xgetbv(xcr) -> u64`, `@rep_movsb(dst: *u8, src: *const u8, len: u64)` and `@rep_stosb(dst: *u8, val: u8, len: u64)` (x86-64 only, runtime-checked in checked modes), `@syscall(num, ...) -> i64`, `@sqrt(x)`, `@fma(a, b, c)`.
- Polymorphic atomics (11 intrinsics with explicit contextual ordering tags `relaxed`, `acquire`, `release`, `acq_rel`, `seq_cst`): `@atomic_load`, `@atomic_store`, `@atomic_xchg`, `@atomic_cas`, `@atomic_cas_val`, `@atomic_fetch_add`, `@atomic_fetch_sub`, `@atomic_fetch_and`, `@atomic_fetch_or`, `@atomic_fetch_xor`, `@atomic_fence`.
- Raw machine-code escape hatch: `asm { db 0x90, ... }` (x86-64 bytes) and `asm { dw 0xD503201F, ... }` (AArch64 32-bit instruction words).

### Modules and Imports

`import a.b` loads `a/b.fsc` and binds alias `b`; `import a.b as alias` binds `alias`. Source files use the `.fsc` extension; the legacy `.fs` extension is still accepted (`import a.b` falls back to `a/b.fs` at each search location, after `a/b.fsc`), and `ficshc` prints one warning per build that loads any `.fs` file. Search order:

1. Current working directory
2. `-I <dir>` directories in CLI order
3. Directory of the first input file
4. Directory containing the `ficshc` binary
5. Parent directory of the `ficshc` binary, plus `<parent>/share/ficshscript`

Each file has a canonical path hash (a leading `./`, the `.fsc` or `.fs` extension and `\` vs `/` are ignored, so one file is loaded once however it is reached), allowing same-basename modules (`a/util.fsc` and `b/util.fsc`) to coexist cleanly when accessed via qualified aliases (`au.Node`, `bu.Node`). Conditional imports are supported inside top-level `when` blocks.

**Name resolution.** An unqualified name that is not a local variable resolves to a module-level declaration by level, closest first: (1) the current module (a module alias bound by `import` counts as a declaration of the current module, and types and values are separate namespaces), (2) the modules it imports directly, (3) the compiler-provided runtime sources (`<ficsh_rt>` and `<ficsh_rt_decls>`, which declare the `__ficsh_rt_*` names that the generated checks and `std` call). Those sources are not modules a file can import, so every file sees them (the implicit runtime level). If two declarations of the name sit at the same level, the use is a compile error that names both declarations (`file:line`); the fix is to qualify the name with a module alias or to drop an import. A name that is declared only in a loaded module the file does not import is a compile error that names the module to import: `'helper' is declared in module 'c', which this file does not import; add 'import c'` (JSON diagnostics carry the code `unimported`). Imports are not transitive: a file imports every module it uses a name from, whatever the modules it imports import themselves. Mutual imports (a imports b, b imports a) are allowed. An import names the file it reaches, however that file was found: a file given on the command line as `proj/main.fsc` is the module another file imports as `main` (the first input's directory and each `-I` directory are searched after the working directory), and the `add 'import ...'` text in the error gives that stem, never the path as typed. Files are told apart by their path spelling (a leading `./`, the extension and `\` against `/` aside), so one file reached through two different spellings, say with and without a `..` component, counts as two modules. Because a module sees only what it imports, adding a declaration to another module can never change what a name in this file means. The result does not depend on the order of the `import` lines or on which module loaded first, and the body of a generic function or struct resolves its names in the module where the template is written. Enum variants are looked up only inside the enum the name resolved to. Binding one alias name to two different modules in one file is an error (use `import a.util as au`). The files of `compiler/` use a top-level `when` chain of `import host.os_*` / `import host.cpu_*` to import the host shim that matches `--target`; any file may use conditional imports like that.

## 4. Targets, ABIs, and Binary Formats

`ficshc` emits standalone executables and shared libraries without an external linker:

| Target (`--target`) | Format | ABI | Notes |
|---|---|---|---|
| `x86_64-linux` (`linux`) | ELF64 | SysV AMD64 | Static syscall binary when no `extern`s; dynamic `PT_DYNAMIC`/`DT_BIND_NOW`/`.got` when importing shared libs; `--shared` emits `ET_DYN` `.so` with `DT_SONAME` and SysV `.hash`. Full `.symtab`/`.strtab` unless `-Oz`. |
| `aarch64-linux` (`arm64-linux`) | ELF64 (`ET_DYN` PIE) | AAPCS64 | 64 KB segment alignment (loads on 4K/16K/64K kernels); supports `--shared` `.so`. |
| `aarch64-android` (`arm64-android`, `android`) | ELF64 (`ET_DYN` PIE) | AAPCS64 | 16 KB segment alignment (Android 15+), `/system/bin/linker64`, `libc.so`, section headers kept even at `-Oz` for Bionic. Supports `--shared` JNI `.so`. |
| `x86_64-windows` (`windows`, `win64`) | PE32+ (`.exe`) | Microsoft x64 | `.idata` Import Directory + IAT, COFF symbols (unless `-Oz`), inline `__chkstk` page probing for frames > 4 KB, automatic `GetCommandLineA` parsing when `main` takes `(argc, argv)`. |
| `aarch64-macos` (`arm64-macos`, `macos-arm64`) | Mach-O 64 | DarwinARM64 | 16 KB aligned PIE (`MH_EXECUTE`) or `--shared` (`MH_DYLIB`), links `/usr/lib/libSystem.B.dylib`, `LC_DYLD_CHAINED_FIXUPS`, `LC_DYLD_EXPORTS_TRIE`, deterministic `LC_UUID`, and built-in SHA-256 ad-hoc `LC_CODE_SIGNATURE`. |
| `x86_64-macos` (`macos-x64`) | Mach-O 64 | SysV AMD64 | 4 KB aligned PIE or `--shared` `.dylib` with chained fixups and built-in SHA-256 ad-hoc code signature. |

Calling convention details:
- SysV AMD64: integers in `rdi/rsi/rdx/rcx/r8/r9`, floats/SIMD in `xmm0..xmm7`. Aggregates <= 16 bytes are classified per eightbyte (GPR or SSE, including slices `[]T`); larger aggregates, and aggregates with a field that is not naturally aligned (`@packed` layouts), pass on the stack and return via hidden `sret` in `rdi`.
- Unions on SysV AMD64 follow the same rule: every member sits at offset 0, an eightbyte is SSE only when every member overlapping it is SSE, so a union of `f32`/`f64` members travels in `xmm` registers and any integer member makes the eightbyte integer.
- Internal functions (not marked `@export`, never named by a function pointer, no `@abi` override, not `main`) use a compiler-owned convention for aggregate parameters when every call to them is direct: on x86-64 Linux and macOS, aggregates of up to 64 bytes whose last eightbyte is 1, 2, 4 or 8 bytes are passed in `rdi/rsi/rdx/rcx/r8/r9` and `xmm0..xmm7` by eightbyte class instead of in memory. Extern functions, function pointers, `@export` functions and `--shared` entry points keep the C ABI exactly.
- Microsoft x64: first 4 positional slots in `rcx/rdx/r8/r9` or `xmm0..xmm3`, mandatory 32-byte shadow space, callee-saved `xmm6..xmm15` (low 128 bits). Aggregates of 1, 2, 4, or 8 bytes pass/return in GPR; all other sizes pass by hidden pointer copy and return via hidden `sret` in `rcx`.
- AAPCS64 and DarwinARM64: integers in `x0..x7`, FP/NEON in `v0..v7`, hidden `sret` in `x8`, `x18` strictly reserved (never allocated or touched). Homogeneous float/vector aggregates (1..4 elements; unions classified by their largest member) pass/return in `v0..v7`; non-HFA <= 16 bytes pass in GPRs; larger pass by pointer. On DarwinARM64, variadic arguments are passed on the stack (8-byte aligned, `f32` promoted to `f64`) and spilled fixed stack arguments are naturally packed.

## 5. CPU Profiles (`--cpu=*`)

Target compatibility is defined strictly by ISA capabilities, not manufacturing dates.

| Flag | Architecture | Guaranteed ISA |
|---|---|---|
| `--cpu=baseline` (default) | x86-64 | x86-64, SSE, SSE2, SSE3 only (2008+ Intel/AMD 64-bit; no SSE4.1/4.2, POPCNT, BMI, AVX, AVX2, or FMA). `i32x4 *` uses an SSE2 fallback. |
| `--cpu=baseline` (default) | AArch64 | Strict ARMv8.0-A + NEON (LL/SC atomics, no LSE, no `x18`, Cortex-A53 errata 843419 and 835769 mitigations active on Linux/Android). |
| `--cpu=x86-64-v2` | x86-64 | Adds SSSE3, SSE4.1 (`pmulld`), SSE4.2, POPCNT, CMPXCHG16B, LAHF/SAHF. |
| `--cpu=x86-64-v3` | x86-64 | Adds AVX, AVX2 (`f32x8`, `i32x8`), FMA3, BMI1/2, LZCNT, MOVBE, F16C. |
| `--cpu=lse` / `armv8.1-a` | AArch64 | Adds ARMv8.1-A LSE atomic instructions (`cas*`, `swp*`, `ldadd*`, `ldclr*`, `ldset*`, `ldeor*`). |
| `--cpu=apple-m1` | AArch64 | ARMv8.1-A LSE plus `isb` spin-wait hint for `@pause()`. |
| `--cpu=native` | Host | Queries host CPU (`CPUID` + `XGETBV(0)` on x86-64; `AT_HWCAP` / `sysctlbyname` on AArch64). |
| `--cpu=x86-64-v4` / `avx512` | x86-64 | Reserved; rejected cleanly at compile time. |

Using an intrinsic or vector type unavailable in the selected profile is a compile-time error.

## 6. Memory Verification

FicshScript provides two cooperating verification layers, both enabled by default across all `-O*` levels. Because the language preserves unrestricted raw pointers, manual allocation, C FFI, and raw `asm`, each layer verifies a concrete set of properties rather than providing a sound whole-program memory-safety guarantee (see [docs/cli_and_memory.md](cli_and_memory.md#what-verification-covers-vs-what-it-does-not-guarantee) for full boundaries):

1. Static CFG & Interprocedural Memory Auditor (`compiler/audit/`): tracks inline `@alloc`, `@free`, `@consume`, `@realloc`, region, resource (`fd`/`socket`), lock, and thread contracts (plus `extern` C `malloc`/`calloc`/`free`/`realloc`) using 3-bit powerset states (`ALIVE | FREED | OTHER`), local pointer aliasing, `if p == null` path refinement, interprocedural summaries (inferred returned allocation sizes, CFG-sensitive and return-conditional free/realloc wrappers), concurrency/CFG-lockset race checks, and sparse Pentagon range proofs (within finite per-function tracking caps). Unannotated non-freeing calls `foo(p)` are treated as non-consuming reads. Definite leaks, double/interior/domain-mismatch frees, UAFs, `return &local` stack escapes, definite null derefs, constant OOB, and definite lock/resource misuse are compile errors; branch-ambiguous cases emit warnings (upgrade with `--mem-warnings-as-errors`, reject unprovable hazards with `--mem-strict-static`, filter with `-Wno-mem-<cat>` / `--no-mem-warnings` / `@allow(...)`, disable with `--no-mem-audit`). Proven invariants stamp `PRF_*` IR certificates for runtime check elision, inspectable via `--mem-report`.
2. Tiered Runtime Verification (`--memory=*` and `--sanitize=*`, `compiler/mem_rt/`, demand-synthesized so only reachable helpers are emitted):
   - `--memory=fast` (default): slice and fixed-array bounds traps, null-pointer dereference traps, allocation-size overflow traps, PageMap/BiBOP + 64-shard fallback O(1) double/invalid/interior/domain-mismatch free traps, tracked resource/lock protocol checks, deterministic zeroing of unproven `heap_alloc` calls, and exit leak reporting (aborts with exit code `134` on trap or leak). Does not check heap UAF or raw-pointer heap/stack OOB.
   - `--memory=verified`: adds `MemCheck`/`SpatialCheck`/`FetchBounds` on tracked heap and stack accesses via the wait-free 3-level PageMap, BiBOP slab metadata, write-once 2-level record directory (up to `2^31` records), and MRU cache—catching spatial overflows and UAF on *still-freed* slots without quarantine, uninit-read, CFI, provenance, or TSan overhead.
   - `--memory=strict`: adds `SAN_QUARANTINE | SAN_UNINIT | SAN_CFI`—bounded quarantine (`0xDD` poisoning, 64-slot small-slab FIFO, 16-entry `PROT_NONE` large/arena quarantine), per-byte uninitialized heap-read tracking, and closed-world indirect-call CFI (`fn(...)` in executables).
   - `--memory=provenance`: adds `SAN_PROVENANCE` (`ProvCheck`, `ProvExpose`, `ProvFromInt`) spatial and temporal pointer-arithmetic provenance checks, catching cross-object escapes (`a + (b - a)`) and forged pointers into unexposed allocations.
   - `--memory=tsan`: combines `fast` with `SAN_QUARANTINE | SAN_TSAN` (proof-elided FastTrack vector-clock data-race detection across up to 64 active OS thread slots).
   - `--memory=full`: combines `provenance` and `tsan` (all sanitizers enabled).
   - `--sanitize=<list>`: orthogonally enables or clears `quarantine`, `uninit`, `provenance`, `cfi`, `tsan` (`all` / `none`) on top of any `--memory=*` preset.
   - `--memory=off`: disables all runtime checks, hooks, and verifier tables.

## 7. Optimization Levels

Optimization levels are independent of `--memory=*` and `--cpu=*`. Runtime checks are only removed or hoisted when provably redundant (with 0-trip guards on hoisted loop checks).

| Flag | Intended Use | Passes Enabled |
|---|---|---|
| `-O0` | Fast compile, direct debugging | No IR optimization passes, no register allocation. |
| `-O1` | Lightweight optimization | `mem2reg`, constant folding, copy propagation, DCE, CFG cleanup, SIB address folding, local check elimination, linear-scan RA. |
| `-O2` (default) | General performance | `-O1` plus SROA, Phase 1.5 and Phase 2 cost-aware inlining, CSE & dominator-tree GVN, load forwarding, self tail-recursion elimination, IPCP, branchless if-conversion (`Select`), 1-LEA dense `match` jump tables, loop inversion, guarded-preheader LICM and invariant/spatial check hoisting, speculative range versioning, exact 64-bit constant div/mod lowering, loop auto-vectorization + `f64x2` and 4-lane SLP vectorization (SSE2, AVX2, or NEON with runtime alias guards and scalar remainder), bounded unrolling, unroll-and-jam, outer-iteration loop interleaving (`--interleave`), multi-def cleanup, call-graph DCE with demand runtime synthesis, loop-weighted RA with coalescing, loop alignment, and out-of-line cold trap stubs. |
| `-O3` | Higher throughput | `-O2` plus larger inlining budget and bounded 4x loop unrolling. |
| `-Os` | Balanced binary size | `-O1` plus SROA, CSE & DomTree GVN, small-callee inlining, branchless if-conversion, and 1-LEA jump tables; skips IPCP, code-expanding loop inversion, LICM/speculative versioning, div lowering, unrolling, auto-vectorization, SLP, interleaving, and loop padding. |
| `-Oz` | Minimum binary size | Minimal size-preserving passes (`@inline(always)` only), 1-byte function packing, and stripped `.symtab`/COFF symbols (Android keeps section headers as required by Bionic). |

Floating-point optimizations preserve strict IEEE-754 rounding by default. FMA contraction and relaxed FP rewrites require `--fast-math` (and hardware FMA support on the target profile).

## 8. Compiler CLI (`ficshc`)

```text
ficshc [options] file1.fsc [file2.fsc ...]
  -o <path>                     Output binary path
  --target <triple>             x86_64-linux | x86_64-windows | x86_64-macos |
                                aarch64-linux | aarch64-android | aarch64-macos
  --shared                      Emit shared library (.so / .dylib) exporting @export fns
  --soname <name>               Set ELF DT_SONAME (default: output basename)
  --install-name <path>         Set Mach-O LC_ID_DYLIB (default: @loader_path/<name>)
  --sign-id <id>                Set Mach-O LC_CODE_SIGNATURE identifier
  --cpu=baseline                x86-64: SSE/SSE2/SSE3 (2008+); aarch64: ARMv8.0-A
  --cpu=x86-64-v2               x86-64 + SSSE3, SSE4.1, SSE4.2, POPCNT, CMPXCHG16B
  --cpu=x86-64-v3               x86-64 + AVX, AVX2, FMA, BMI1/BMI2, LZCNT, F16C
  --cpu=lse                     aarch64 + ARMv8.1-A LSE atomics (alias: armv8.1-a)
  --cpu=apple-m1                aarch64 + ARMv8.1-A LSE + `isb` pause hint
  --cpu=native                  Detect host CPU capabilities
  -O0 / -O1 / -O2 / -O3         Optimization level (default: -O2)
  -Os / -Oz                     Optimize for executable size
  --fast-math                   Allow relaxed floating-point transformations
  --single-threaded             Compile out allocator and verifier locks (`when threading == "single"`)
  --interleave=auto|off|2|4     Interleave outer iterations of latency-bound loop nests (default: auto)
  --memory=fast|verified|strict|provenance|tsan|full|off   Runtime verification mode (default: fast)
  --sanitize=<list>             Enable orthogonal sanitizers: quarantine,uninit,provenance,cfi,tsan|all|none
  --no-mem-audit                Disable static alloc/free auditor
  --mem-warnings-as-errors      Promote static audit warnings to errors
  --mem-strict-static           Reject statically unprovable memory/race hazards
  --no-proof-elision            Force runtime checks even when statically proven redundant
  --no-mem-warnings             Suppress non-fatal static memory warnings
  -Wno-mem-<cat>                Suppress category: leak|uaf|double-free|escape|null|oob|
                                unchecked-alloc|concurrent|race|uninit|alloc-overflow|
                                interior-free|ptr-int-cast|indirect-call|alloc-mismatch|
                                ffi|resource|lock|all
  -Wmem-unchecked-alloc         Warn when dereferencing @alloc/@realloc without null check
  --dump-ir[=pre|post|all]      Dump architecture-independent IR to stderr
  --dump-asm                    Dump per-function machine code bytes and sizes
  --check                       Check syntax, types, generic templates, and memory audit without codegen
  --diagnostics=json            Emit diagnostics as JSON lines to stdout
  --max-errors=N                Report up to N frontend errors (default 20; 0 = unlimited; 1 = stop at the first)
  --time-passes                 Print per-pass compilation timings
  --opt-report                  Print optimization and register-allocation counts
  --mem-report[=summary|missed|all]  Print per-function memory proof & residual check report
  --audit-stats                 Print deterministic static memory audit work & cap counters
  -I <dir>                      Add module import search directory
  --version / -V / -h / --help  Print version or usage
```
