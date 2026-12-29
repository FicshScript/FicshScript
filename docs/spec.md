# FicshScript Language & Toolchain Specification (26.3.4.1)

See the [26.3.4.1 changelog](../CHANGELOG.md#26341-2026-12-27) for changes since 26.3.4.0.

FicshScript is a low-level native systems programming language compiled by `ficshc` directly to x86-64 and AArch64 machine code (Linux ELF64, Android ARMv8-A ELF64, Windows PE32+, and macOS Mach-O 64) with no external compiler, assembler, or linker.

The design makes FicshScript a **memory-verified** systems language rather than a fully memory-safe language: it pairs unrestricted raw pointers and manual memory management with compile-time static auditing and default-on, proof-elided tiered runtime verification, avoiding both garbage collection and borrow-checker restrictions.

## 1. Lexical Structure

- Comments: `//` line comments and non-nesting `/* ... */` block comments.
- Keywords (33): `fn`, `let`, `var`, `const`, `struct`, `union`, `enum`, `type`, `if`, `else`, `while`, `loop`, `for`, `in`, `break`, `continue`, `return`, `defer`, `errdefer`, `try`, `true`, `false`, `null`, `as`, `sizeof`, `alignof`, `offsetof`, `import`, `extern`, `asm`, `noalias`, `match`, `when`. They are reserved: declaring a function, variable, type, field, variant or import alias with one of these names is a compile error at the declaration.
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
| 128-bit SIMD (baseline and [GPU kernels](#gpu-kernels-and-launches)) | `f32x4`, `f64x2`, `i32x4`, `u32x4`, `u8x16` | `16/16` |
| 256-bit SIMD (`x86-64-v3`) | `f32x8`, `i32x8`, `f64x4` (opt-in, x86-64 AVX2 only) | `32/32` |
| Pointers | `*T`, `*const T`, `*noalias T`, `*const noalias T` (`null`) | `8/8` |
| Arrays | `[N]T` (positive compile-time constant `N`) | `N*sizeof(T)` / `alignof(T)` |
| Slices | `[]T` (`{ ptr: *T, len: i64 }`), `[]const T` (`{ ptr: *const T, len: i64 }`) | `16/8` |
| Aggregates | `struct`, `union`, `type Alias = T` | natural C layout unless `@packed`/`@align(N)` |
| Enums | `enum Name { A, B = 4, C }`, `enum Name: u8 { ... }`, open with a trailing `_` ([rules](#enums)) | those of the representation type (`i64` unless declared) |
| Enums with values | `enum Name { A(T, U), B }`, `enum Name[T]: u8 { ... }` ([rules](#enums-with-values)) | tag followed by the values of the largest variant; a single pointer for `{ A(*T), B }` |
| Parametric generics | `struct Name[T, U]`, `fn func[T](x: T) -> T` (monomorphized, up to 8 type params, max nesting depth 64) | instantiated per concrete type tuple; templates also checked once with placeholder types |
| Const generics | `struct Name[T, const N: u32]`, `fn func[T, const N: u32](...)`: value parameters of integer, enum or `bool` type (count toward the 8-parameter limit) | instantiated per concrete argument tuple; `N` is usable as a value and in array lengths |
| GPU pointer and slice qualifiers | `*global T`, `[]const global T`, `*shared T`, `*private T`, `*constant T` | Contextual address spaces, distinct from mutability and from unqualified host pointers |
| Function pointers | `fn(T1, T2) -> Ret` (structural type checking; inline `@alloc`/`@free`/`@consume`/`@realloc` ownership effects) | `8/8` |
| Foreign function pointers | `extern fn(T1, T2) -> Ret` (functions looked up at run time; exempt from the strict-mode signature check, still null-checked and foreign-buffer redzone-checked in `verified`/`strict`/`provenance`/`full`) | `8/8` |

Pointer, slice, and conversion rules:
- `null` (type `*void`) assigns to any pointer or function pointer. `*void` converts implicitly with `*T`, and `*const void` with `*const T`. `*T` converts implicitly to `*const T`, and `[]T` converts implicitly to `[]const T`. None of these drop `const`: passing `*const T` as `*void`/`*T` or `[]const T` as `[]T` requires an explicit `as` cast.
- Converting between distinct integer widths or signedness, between `f32` and `f64`, between integers and floats, between distinct non-void pointer types, between pointers and integers, or dropping `const` requires an explicit `as` cast. A struct or union cannot be cast. Unsuffixed numeric literals adapt automatically when in range.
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
- Statements: `let` (initializer required), `var` (zero-initialized if no initializer, except `@shared`), assignments (`=`, `+=`, `-=`, `*=`, `/=`, `%=`, `|=`, `&=`, `^=`, `<<=`, `>>=`), `if / else if / else`, `while`, `loop { ... }`, `for i in lo..hi [by step] [rev] { ... }`, `for [i,] [&]x in seq [rev] { ... }` (over slices `[]T` / `[]const T` and arrays `[N]T`, binding `*const T` for `&x` on `[]const T` and immutable `let`/`const`/temporary arrays), `match expr { pat => { ... }, _ => { ... } }` (braces required on every arm; `expr` is an integer, `bool`, enum or pointer, patterns are distinct constants that fit its type, a pointer matches only `null`, `_` must be the last arm, the patterns of an [enum with values](#enums-with-values) name its values, and a closed enum needs every variant or a `_` arm), `break`, `continue`, `return`, LIFO `defer`, [`errdefer`](#status-and-errdefer), `when ... else when ... else`, and raw `asm { db ... }` / `asm { dw ... }`.
- Non-void functions are checked for return reachability along all control-flow paths (a `loop` without `break` does not fall through; a `match` over a closed enum always takes one of its arms).
- `defer` statements run last-in first-out when their scope ends, at a `break` / `continue` that leaves their scope, and at `return`. Two rules fix what a `return` and a deferred statement can see of each other:
  - **U6, the return value is captured first.** `return e` evaluates `e` before any pending `defer` runs. For a scalar that is its value. For an aggregate (struct, union, array or slice) it is a copy of the whole value, taken at the `return`. A deferred statement can therefore neither change the returned value nor invalidate it: after `defer heap_free(p); return *p` the caller gets the contents `*p` had when `return` ran. The pointee of an aggregate return is read (a use-after-free or out-of-bounds read there is an error like any other read), and only the pointers stored inside the value leave with it.
  - **U8, no control flow out of a defer body.** `return` is a compile error anywhere inside a `defer`. `break` and `continue` are compile errors unless they target a loop that starts inside the same `defer` body. The message is `control flow cannot leave a defer body: ...`. This is a static rejection in every tier, including `--memory=off`.
- Generic function calls infer `[T, ...]` automatically from call arguments whenever all type parameters appear in the parameter list (`swap(&a, &b)`, `vec_push(&v, item)`). Explicit `[T]` remains accepted on any generic call and is required on generic struct types/literals (`Vec[i64]`, `Pair[i64, f64] { ... }`) and return-only generic calls (`zero[i64]()`). Generic instantiations may nest at most 64 deep (`generic instantiation depth limit (64) exceeded`), and errors inside generic instances include `note: in instantiation of ...` chains. Every generic template is also checked once with opaque placeholder types after lowering (including under `--check`) to catch `T`-independent errors even when uninstantiated.

### Enums

```ficsh
enum Color: u8 { Red, Green = 5, Blue }     // closed: exactly these values
enum Errno: u16 { Perm = 1, NoEnt, _ }      // open: other u16 values are legal

fn name(c: Color) -> *const u8 {
    match c {
        Color.Red => { return "red" }
        Color.Green, Color.Blue => { return "other" }
    }
}

fn decode(byte: u8) -> Color { return byte as Color }   // traps unless 0, 5 or 6
```

- An enum is a distinct type with the size and alignment of its representation, a built-in integer type (`i64` by default). A variant without a value is one more than the previous variant, starting at 0. Values must fit the representation. Two variants may share a value. An enum needs at least one variant unless it is open.
- A value of enum type converts implicitly to its representation type only. A variant (`Color.Green`) or a constant of enum type also adapts, like a literal, to any integer type its value fits. Every other conversion needs `as`: an integer to an enum, one enum to another, and the pointer types `*Color` and `*u8` to each other.
- `==` and `!=` compare two values of the same enum. Comparing two different enums is an error. In arithmetic, ordering, shifts, indexing and `for` ranges an enum counts as its representation, so the result is an integer. Compound assignment to an enum is an error.
- `x as E` for a closed enum: a constant that is no variant's value is a compile error. A run-time value is checked before it is narrowed, and a value that is no variant's traps with `value is not a variant of its enum`. `--memory=off` and `@no_bounds_check` remove the check, and the result is then undefined.
- `x as E` for an open enum accepts any value. A constant must fit the representation.
- A `match` over a closed enum must name every variant value or have a `_` arm. One error lists all missing variants. A forged value (written through a cast pointer, a union or foreign code) traps at such a `match`; without checks the behavior is undefined. A `match` over an open enum without `_` does nothing for a value no arm names.
- The type is a declaration, not a proof. Zeroed memory holds the value 0 whether or not a variant has it, and the memory auditor and optimizer never assume that a value of enum type is a variant.

### Enums with values

```ficsh
enum Shape { Circle(f64), Rect(f64, f64), Empty }
enum Res[T] { Ok(T), Err(i64) }
enum Opt[T] { Some(T), None }

fn area(s: Shape) -> f64 {
    match s {
        Shape.Circle(r) => { return 3.14159 * r * r }
        Shape.Rect(w, h) => { return w * h }
        Shape.Empty => { return 0.0 }
    }
}

fn find(a: []const i64, x: i64) -> Opt[*const i64] {
    for i in 0..a.len { if a[i] == x { return Opt.Some(&a[i]) } }
    return Opt.None
}
```

- If any variant of an enum lists types in parentheses, each value of the enum holds one variant together with that variant's values. A variant may list 1 to 16 types. The types have no names. Such an enum may be generic, has no `= number` and cannot be open.
- `Shape.Rect(2.0, 3.0)` builds a value; a variant without types is written without parentheses. The type arguments of a generic enum come from the expected type (a declared type, a parameter, the return type) or from the values. Otherwise write them: `Opt[i64].None`.
- The values are reached only with `match`. A pattern names every value of its variant or writes `_` for it. The names are immutable copies that live to the end of the arm, so assigning to the matched variable inside the arm does not change them. Patterns do not nest and do not compare values. An arm with several patterns can only use `_`.
- A `match` must cover every variant or have a `_` arm, as for a closed enum.
- `==`, `as` and field access do not apply to these enums.
- An enum cannot contain itself by value. Use a pointer: `enum List[T] { Cons(T, *List[T]), Nil }`.
- **Layout.** The value is a tag, numbered from 0 in declaration order with the declared representation (`i64` by default), followed by the values of each variant laid out like a struct, all variants at the same offset. This equals the C `struct { tag; union { struct ...; } }`. Unused bytes of a newly built value are zero on the host.
- **Pointer layout.** An enum with exactly two variants, one with a single pointer and one without values, and no declared representation is only that pointer: `sizeof(Opt[*T]) == 8`. Null is the variant without a value. Building the other variant from a literal `null` is a compile error, and from a pointer that is null at run time it traps with `value is not a variant of its enum`. Without checks the result is the variant without a value.
- Zeroed memory is the first variant with zeroed values, or for the pointer layout the variant without a value.
- A forged tag traps at a `match` without a `_` arm. As with other enums the checks are removed by `--memory=off` and `@no_bounds_check`, and the behavior is then undefined.
- The memory auditor treats the value like a struct with a union in it: a pointer stored in a variant keeps its owner, so leaks and uses after free through `match` are reported.
- These enums work in GPU kernels, in buffers and as kernel parameters.

### Embedding binary files

`@embed_bytes("path")` reads a regular file at compile time. It must be the entire initializer of a top-level `const`. The output contains the exact bytes in host read-only storage, with no added terminator or runtime file access.

```ficsh
const DATA = @embed_bytes("assets/table.bin")
const VIEW: []const u8 = DATA
const SIZE = DATA.len
const HEADER: [16]u8 = @embed_bytes("assets/header.bin")
```

The default type is `[]const u8`, which can also be written explicitly. Its `.len` is a compile-time `i64`. An empty file yields a non-null pointer and length zero. A slice alias shares the original bytes. A declared `[N]u8` requires exactly `N` bytes and follows ordinary fixed-array rules. Mutable slices, GPU address spaces and other element types are invalid. GPU code can use the constant length but cannot access host bytes.

The argument must be one string literal. After escape decoding, empty paths, embedded NULs, leading slashes or backslashes and drive prefixes are invalid. The compiler searches the declaring source file's directory first, then explicit `-I` directories in order. Only a missing path permits fallback. Ordinary filesystem resolution applies, including parent directories and symlinks. These lookup rules do not confine reads to the project tree.

Untaken `when` branches do not open files. Each embed must fit within the first 256 MiB of read-only data, including previous data and alignment padding. `--check` verifies file access, type and size without reading the payload. Recompile after an asset changes.

### Const Generics

A generic parameter list may mix type parameters with value parameters declared as `const NAME: Type`, in any order. The type must be an integer type (`i8`..`u64`), an enum or `bool`; anything else is `const generic parameter must have an integer, bool or enum type`.

```ficsh
import std.io

struct VecN[T, const N: u32] {
    data: [N]T,
}

fn sum_n[T, const N: u32](v: *const VecN[T, N]) -> i64 {
    var acc: i64 = 0
    var i: u32 = 0u32
    while i < N {
        acc = acc + (v.data[i] as i64)
        i += 1u32
    }
    return acc
}

fn len_of[T, const N: u32](a: [N]T) -> u32 {
    return N
}

fn main() -> i64 {
    var a: VecN[i32, 4]
    a.data[0] = 10i32
    a.data[1] = 20i32
    a.data[2] = 30i32
    a.data[3] = 40i32

    io_print_i64(sum_n(&a)); io_println("")           // 100, N = 4 inferred from the struct
    io_print_i64(sum_n[i32, 4](&a)); io_println("")   // 100, explicit arguments

    var b: [5]u8
    io_print_i64(len_of(b) as i64); io_println("")    // 5, N inferred from the array length
    io_print_i64(sizeof(VecN[u64, 3])); io_println("") // 24
    return 0
}
```

- Inside the struct or function, `N` is a compile-time value of its declared type. Use it as an ordinary expression (`while i < N`, `if B { ... }`) or in an array length (`[N]T`, `[N * 2]T`).
- Explicit arguments are constant expressions in the same bracket list, in declaration order: `VecN[i32, 4]`, `sum_n[i32, 4](&a)`, `VecN[u8, sizeof(i64)]`, `VecN[i32, K]` for a top-level `const K`. Each distinct argument tuple is its own instantiation (`VecN[i32, 4]` and `VecN[i32, 5]` are different types). An explicit list names every parameter (`wrong number of generic type arguments for struct` / `for function` otherwise).
- A call without an explicit list infers `N` from the length of an array passed by value to `[N]T`, or from a generic struct argument such as `*const VecN[T, N]` (`sum_n(&a)`). Slice lengths are runtime values and `&arr` has type `*T`, so neither supplies `N`. Return-only calls (`mk[i64, 5]()`) and kernels whose tile size is used only in the body need explicit arguments (e.g. [`tile_sum[u32, 256]`](gpu.md#generic-and-const-generic-kernels)).
- A constant argument must fit the parameter type. A float or a value that is not a constant is rejected, and a typed `const` must have exactly the parameter type.

| Mistake | Compile error |
|---|---|
| `const P: f32` or `const P: *u8` | `const generic parameter must have an integer, bool or enum type` |
| `VecN[i32, 4.0]` | `float constant cannot be used for const generic parameter` |
| `VecN[i32, 4294967296]`, `VecN[i32, -1]` (parameter `u32`) | `integer constant out of range for target type` |
| `VecN[i32, K]` with `const K: i64 = 4`, `VecN[i32, true]`, `Flag[1]` (parameter `bool`) | `const generic argument does not fit parameter type` |
| `VecN[i32, x]` with a local `x` | `local variable is not a compile-time constant` |
| `VecN[i32, i32]` | `unknown constant identifier` |
| `f(a, b)` with `a: [3]T`, `b: [4]T` for `[N]T` parameters | `conflicting inferred array sizes for const generic parameter` |
| `f(5)` for `fn f[T, const N: u32](x: T)` | `cannot infer const generic parameter 'N' of 'f' from its arguments; write all generic arguments explicitly, …` |
| `VecI[i32, -2]` for `struct VecI[T, const N: i32] { data: [N]T }` | `array size must be a positive integer`, followed by `note: in instantiation of VecI[i32, -2] requested at ...` |

Const arguments are printed as numbers in `note: in instantiation of ...` chains. The placeholder check of generic templates covers templates with const parameters too (its note shows each const parameter as `1`, for example `generic template bad[T, 1]`).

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
| `@export` | `fn` | Exports a symbol in `.dynsym` (ELF) or `LC_DYLD_EXPORTS_TRIE` (Mach-O), or defines an external symbol in a Windows COFF object |
| `@no_bounds_check` | `fn` | Disables runtime slice/array bounds-check and enum value-check codegen in the function body |
| `@must_use` | `fn`, `extern fn` | A statement may not drop the result ([rules](#must_use)) |
| `@allow(mem_...)` | `fn` | Suppresses static memory-auditor diagnostic category (`mem_all`, `mem_leak`, etc.) |
| `@kernel`, `@kernel(...)` | `fn` | GPU entry point, optionally generic; must return void |
| `@host`, `@device` | `fn` | Restrict a function to one execution domain |
| `@shared` | Kernel-local `var` | Workgroup storage, no initializer |
| `@allow(gpu_barrier_div)`, `@allow(gpu_shared_init)`, `@allow(gpu_all)` | Kernel | Suppress the named static GPU findings; `gpu_barrier_uniform` aliases `gpu_barrier_div` |

Inline parameter and return contracts (on `fn` and `extern fn` signatures):
- Parameter contracts (placed before `name: Type`): `@free` / `@free("dom")`, `@consume`, `@reads(len)`, `@writes(len)`, `@writes_all(len)`, `@inout(len)`, `@reads_cstr`, `@writes_cstr`, `@nonnull`, `@escapes`, `@region_init`, `@region_destroy`, `@region_reset`, `@use_res("kind")`, `@release_res("kind")`, `@acquire("kind")`, `@try_acquire("kind")`, `@release("kind")`, `@thread_entry`, `@thread_ctx`, `@thread_join`, `@thread_detach`.
- Return contracts (placed after `->`, before the return type): `@alloc(["dom",] [sz_param,] [zeroed])`, `@realloc(["dom",] ptr_param [, sz_param])`, `@region_alloc(reg_param [, sz_param])`, `@acquire_res("kind" [, fail=null|false|"<0"|"0"])`, `@status(ok: ...)` (`fn` only, [rules](#status-and-errdefer)).
- Unnamed function-pointer types support only the four inline ownership effects: `fn(i64) -> @alloc *u8`, `fn(@free *u8)`, `fn(@consume *u8)`, and `fn(@realloc *u8, i64) -> *u8`.

### `@must_use`

`@must_use` marks a function whose result a caller may not drop by accident, usually because it is the only sign of a failure. A statement or `defer` whose whole value is the result of such a call is an error: `the result of this @must_use call is dropped; use it, or write 'let _ = ...' to ignore it`. `let _ = f()` evaluates the call and ignores the result on purpose.

- It applies to `fn`, generic `fn` and `extern fn`. The function must return a value.
- The check looks at direct calls. A function pointer does not carry the attribute.
- It is a compile-time rule with no effect on generated code. Binding the result to a name that is never read also satisfies it.

### `@status` and `errdefer`

`-> @status(ok: ...) T` says which results of a function mean success. Every other result is a failure. `T` is a `bool`, an integer, an enum without values or a pointer.

```ficsh
fn pair_init(b: *Pair, n: i64) -> @status(ok: 0) i64 {
    b.p = heap_alloc(n)
    if b.p == null { return -12 }
    errdefer heap_free(b.p)
    b.q = heap_alloc(n)
    if b.q == null { return -12 }     // frees b.p
    return 0                          // keeps both
}
```

- After `ok:` comes a list of constants (`0`, `St.Done, St.Partial`, `true`) or one comparison with a constant (`>= 0`, `!= null`). `<`, `<=`, `>` and `>=` need an integer type. It is an error if every value of the type would be a success, or none.
- `@status` implies [`@must_use`](#must_use). It is not available on `extern fn`, and a function pointer does not carry it.
- `errdefer stmt` and `errdefer { ... }` run when a `return` leaves their scope with a failure. They share one last-in first-out order with `defer`, and the same rules apply: the return value is captured first (U6) and control flow may not leave the body (U8). Reaching the end of the scope, `break`, `continue` and a successful `return` do not run them.
- `errdefer` also works in a function that returns an [error result](#error-results-and-try). It is an error in any other function and inside a `defer` body.
- If the compiler knows whether the returned value is a success, the `return` contains no test. Otherwise the value is tested once, and only when an `errdefer` is pending.

The memory auditor uses the declaration on both sides of a call:

- In the caller, memory the function allocates into its out-parameters belongs to the caller only on a branch where every possible result is a success. Dropping it there is a leak; after a failure there is nothing to free. If the result is not compared with a constant, the auditor assumes neither.
- In the function, a `return` that is known to fail while such memory is certainly still held is an error. When that is not certain, nothing is reported.

### Error results and `try`

An error result is an [enum with values](#enums-with-values) that has exactly the two variants `Ok` and `Err`, in either order. Each may carry any values or none, but an enum where neither does is a plain enum. Use `Res[T, E]` from [`std.result`](stdlib.md#stdresult) unless `Ok` or `Err` needs a different number of values; the name of the enum does not matter.

```ficsh
import std.result

fn load(path: *const u8) -> Res[Image, i64] {
    let fd = try open_file(path)
    defer os_close(fd)
    let head = try read_header(fd)
    let px = heap_alloc(head.size)
    if px == null { return Res.Err(-12) }
    errdefer heap_free(px)
    let _ = try read_pixels(fd, px, head.size)
    return Res.Ok(Image { px: px, w: head.w, h: head.h })
}
```

- `try e` evaluates the error result `e`. If it is `Ok(v)`, its value is `v`. If it is `Err`, the function returns an `Err` with the same values after running its pending `errdefer` and `defer` statements.
- `try` stands alone as the whole value of a `let`, `var` or `=`, or as a statement when `Ok` carries no value. It cannot be part of a larger expression. A `return` needs no `try`: return the error result itself.
- The enclosing function must return an error result whose `Err` carries the same types. The `Ok` types may differ. Use `match` to convert one kind of error into another, or when `Ok` carries several values.
- `try` is an error inside a `defer` or `errdefer` body (U8).
- `errdefer` treats `Err` as the failure. A statement may not drop an error result, whether it comes from a function or a function pointer: use `try` or `match`, or write `let _ = f()`.
- A `return` of `Err` while memory the function allocated into an out-parameter is certainly still held is an error, as with [`@status`](#status-and-errdefer).
- In the caller, memory the function allocated into its out-parameters, and a pointer to new memory that `Ok` carries, belong to the caller after a `try` and in the `Ok` arm of a `match`. Dropping either there is a leak. The auditor follows a result as long as it stays in the local that received it; copying it or passing it on ends that.

### Conditional Compilation (`when`)

`when cond { ... } [else when cond2 { ... }]* [else { ... }]` works at top level (including conditional `import`s) and inside function bodies, subject to the domain restrictions below. Predicates combine `key == "val"`, `key != "val"`, `!`, `&&`, `||`, and parentheses:

- `os`: `"linux"`, `"windows"`, `"macos"`, `"android"`
- `arch`: `"x86_64"`, `"aarch64"`
- `cpu`: `"baseline"`, `"x86-64-v2"`, `"x86-64-v3"`, `"lse"`, `"armv8.1-a"`, `"apple-m1"`, `"native"`
- `feature`: `"sse4_1"`, `"popcnt"`, `"avx2"`, `"fma"`, `"bmi1"`, `"lzcnt"`, `"neon"`, `"lse"`
- `threading`: `"multi"` (default), `"single"` (`--single-threaded`)
- `output`: `"exe"` (default), `"shared"` (`--shared` or `--emit=obj`)
- `memory`: `"off"`, `"fast"`, `"verified"`, `"strict"`, `"provenance"`, `"tsan"`, `"full"`
- `sanitize`: `"quarantine"`, `"uninit"`, `"provenance"`, `"cfi"`, `"tsan"` (matches active orthogonal sanitizer flags enabled by the `--memory=*` preset or `--sanitize=*`)
- `gpu`: `"on"` unless compiled with `--gpu=off`, then `"off"`. This is a build setting, not device discovery.
- `exec_domain`: `"host"` or `"device"`, including the respective copies of a plain function.

These four keys are **function-body only**. Each device target evaluates its own conditions, independent of the order in `--gpu`. In host code only the backend value `"none"` matches; the other three keys have no matching value.

- `gpu_backend`: `"vulkan"`, `"amd"`, `"nvidia"` (SASS and PTX), `"metal"`, `"none"`.
- `gpu_arch`: the architecture spelling, e.g. `"gfx1101"`, `"sm_89"`, or `"spirv"` for Vulkan.
- `gpu_feature`: `"fp64"`, `"fp16"`, `"bf16"`, `"bda"`, `"maximal_reconvergence"`, `"dp4a"`, `"fp32_atomic_add_global"`, `"subgroup_rotate"`, `"coop_matrix"`, `"wmma"`, `"expect_assume"`, `"atomic_i64_global"`, `"atomic_i64_shared"`. Unknown names are compile errors. Target support may use emulation and does not query a physical device.
- `vulkan_version`: `"1.0"`, `"1.1"`, `"1.2"`, `"1.3"`, `"1.4"`.

Device code cannot branch on host `cpu` or `feature`. Use `exec_domain` to isolate host-only logic in shared helpers.

Untaken `when` branches are lexically skipped: imports inside them are not loaded, and declarations/statements inside them are not type-checked.

### Intrinsics (`@name(...)`) and Raw `asm`

- Hardware & system intrinsics: `@rdtsc()`, `@stack_ptr() -> u64`, `@umulhi(a: u64, b: u64) -> u64`, `@pause()`, `@nop()`, `@trap()`, `@mfence()`, `@lfence()`, `@sfence()`, `@bswap64(x: u64) -> u64`, `@bswap32(x: u32) -> u32`, `@popcnt(x: u64) -> u64`, `@lzcnt(x: u64) -> u64`, `@tzcnt(x: u64) -> u64`, `@bsr(x: u64) -> u64`, `@bsf(x: u64) -> u64`, `@cpuid(leaf, subleaf, out) -> i64`, `@xgetbv(xcr) -> u64`, `@rep_movsb(dst: *u8, src: *const u8, len: u64)` and `@rep_stosb(dst: *u8, val: u8, len: u64)` (x86-64 only, runtime-checked in checked modes), `@syscall(num, ...) -> i64`, `@sqrt(x)`, `@fma(a, b, c)`.
- Polymorphic atomics (11 intrinsics with explicit contextual ordering tags `relaxed`, `acquire`, `release`, `acq_rel`, `seq_cst`): `@atomic_load`, `@atomic_store`, `@atomic_xchg`, `@atomic_cas`, `@atomic_cas_val`, `@atomic_fetch_add`, `@atomic_fetch_sub`, `@atomic_fetch_and`, `@atomic_fetch_or`, `@atomic_fetch_xor`, `@atomic_fence`.
- Raw machine-code escape hatch: `asm { db 0x90, ... }` (x86-64 bytes) and `asm { dw 0xD503201F, ... }` (AArch64 32-bit instruction words).

### GPU kernels and launches

The [GPU guide](gpu.md) contains executable examples. The following forms are schematic; brackets in the workgroup and capability lists are literal.

```ficsh
@kernel(workgroup = [128, 1, 1], max_threads = 128, min_blocks = 2,
        max_regs = 64, subgroup_size = 32, requires = [fp64])
fn scale[T](dst: []global T, src: []const global T, factor: T) {
    let i = @global_id_x()
    if (i as i64) < dst.len && (i as i64) < src.len {
        dst[i] = src[i] * factor
    }
}
```

**Declaration and types.** An entry point is a top-level function with `@kernel` and no return value. It cannot be called directly or converted to a function pointer. `@device` functions are device-only and likewise cannot become function pointers. `@host`, `@device` and `@kernel` are mutually exclusive. Neither `@kernel` nor `@device` permits `@export`. Unannotated helpers reachable from both domains have separate bodies. All device-reachable calls must be statically resolvable, nonrecursive and device-compatible; the call depth limit is 64. Host globals, string literals, host allocation and I/O, FFI, inline assembly, system calls and CPU-specific operations are rejected in device code.

Kernel parameter types are checked recursively: scalar values, enums, supported vectors, arrays, structs and unions of permitted values, and `global` or `constant` pointers/slices. Host, `shared`, `private` and function pointers cannot cross the launch boundary. Backend layout restrictions still apply. Address qualifiers are contextual identifiers after `*` or `[]`; `const` is independent (`[]const global T`). A mutable view can supply a matching read-only parameter. Address spaces cannot be interchanged by a cast. Host code may form views, take addresses, inspect metadata and pass arguments, but cannot load or store `global` elements. Transfer through [std.gpu](stdlib.md#stdgpu).

**Kernel attributes.** All settings are optional. A fixed `workgroup` takes one to three positive compile-time dimensions with missing Y/Z equal to one. `max_threads` is a positive upper bound on the product. A positive `min_blocks` requires a fixed size or `max_threads`; `max_regs` must be at least 32. These control native launch bounds and register allocation, not guaranteed throughput. `subgroup_size` (32 or 64) is mandatory **if specified**. `requires` takes identifiers from `fp64`, `fp16`, `bf16`, `bda`, `dp4a`, `coop_matrix`, `maximal_reconvergence`. Incompatible targets can be skipped for a kernel, with a diagnostic; excluding every target is an error. Physical device capabilities are checked at launch.

**Launch expressions.** Import `std.gpu` in the host file. In the forms below `q` is a `GpuQueue`, `cfg` a `GpuLaunchCfg` passed by value, `ticket` a mutable host `u64`, and `kernel` an entry point name, optionally with a complete generic argument list.

| Expression | Result (`i64`) |
|---|---|
| `@gpu_launch(&q, cfg, kernel, args...)` | Synchronous completion status |
| `@gpu_launch_async(&q, &ticket, cfg, kernel, args...)` | Submission status; writes the ticket on success, zero on failure |

Arguments follow the declaration order and use normal literal adaptation. Type inference includes the elements of `[]global T`, `[]const global T`, `*global T` and `*const global T`. A const argument requires a compile-time inference source. Launches are host-only. `grid` counts workgroups; zero components mean 1. Nonzero `cfg.workgroup` components must agree with a fixed kernel size. Otherwise each zero component inherits the fixed size or, for dynamic kernels, the corresponding value of `[64, 1, 1]`. A runtime geometry or resource-limit violation returns `GPU_ERR_CONFIG` (−6); a missing compatible kernel returns `GPU_ERR_UNSUPPORTED` (−4).

**Execution and intrinsics.** Each work-item runs the kernel with private locals. `@shared var tile: [N]T` declares uninitialized storage shared by the workgroup. It requires a value type without pointers, slices or function pointers. All work-items must encounter each workgroup barrier and participate in cooperative matrix operations with identical arguments. See [GPU synchronization](concurrency.md#gpu-synchronization) for scope and ordering.

- IDs, sizes and counts are `u32`. Work-item and [subgroup operations](gpu.md#subgroups) use the participating lanes. `@subgroup_ballot(bool)` returns `u64`, bit *i* corresponding to lane *i*. A shuffle requires a participating source.
- The device forms of atomics operate on `*global` and `*shared` 32/64-bit integers. Device-only `@atomic_fetch_min` and `@atomic_fetch_max` return the old value.
- GPU SIMD supports `f32x4`, `f64x2`, `i32x4`, `u32x4`, `u8x16`: constructors, splats, loads/stores, constant lane reads, `+ - *`, `& | ^`, horizontal add, floating division, square root and FMA, plus byte min and equality masks. `u8x16` arithmetic wraps per byte, and `u8x16.hadd` sums modulo 256. `f32x4.hadd` computes `(x0 + x2) + (x1 + x3)`. Integer vector division, vector comparisons, unary negation/complement, casts to/from SIMD and 256-bit host vectors are unsupported. Host FMA and bit-count feature gates do not apply to device code.
- See the [arithmetic and matrix reference](gpu.md#arithmetic-vectors-and-matrices) for packed dot products, half conversions, `@expect` and the cooperative 16×16×16 multiply-add.

### Graphics shaders and recording

A GPU entry may be referenced from host code with `@gfx_shader(entry)`.
The result is an opaque program-local `i64` identity. Zero means absent in
a pipeline descriptor. Imported entries and explicit generic arguments are
allowed. `@gfx_args(&cmd, entry, args...)` returns an `i64` status and
snapshots values using the entry's parameter types. It requires a mutable
`*GfxCmd` and the matching entry of the bound pipeline. Neither expression
launches work. `@gpu_launch` and `@gpu_launch_async` accept only `@kernel`.

| Attribute | Result and stage-specific operations |
|---|---|
| `@vertex` | Return an `f32x4` clip position. Read `@vertex_id()`, `@instance_id()` or Vulkan `@vertex_attr(location)`. |
| `@fragment` | Return the final `f32x4` at color location zero. Read `@frag_coord()` and `@front_facing()`. Additional writes use `@color_out(0..3, color)` and `@frag_depth(z)`. `@discard_fragment()` terminates the invocation. |
| `@object` | Task stage. Write u32 words with `@object_payload_set(0..15, value)` and dispatch with `@object_dispatch_mesh(x, y, z)`. |
| `@mesh` | Read `@mesh_payload_get(slot)`, emit positions, varyings and triangle indices using `@mesh_set_vertex`, `@mesh_set_vary` and `@mesh_set_index`, then set `@mesh_set_prim_count`. |
| `@tess_control` | Return one `f32x4` control point per invocation. `@control_id()` gives the u32 invocation index. Write `@tess_levels(f32x4(...))` once per patch, with three outer levels and one inner level. |
| `@tess_eval` | Return an `f32x4` clip position. The first three components of `@tess_coord()` are barycentric coordinates. |
| `@geometry` | Emit up to six `@emit_vertex(position)` calls for a triangle strip. The result is void, as for task and mesh. |

Vulkan tessellation and geometry consume three positions via
`@patch_position(index)` and interpolants via `@patch_vary(location, index)`.
Use `@vary_out(location, value)` and `@vary_in(location)` for perspective
`f32x4` varyings or their `_flat` forms for flat interpolation. Locations
are constants from 0 through 7. A linked fragment input must have a matching
producer. Write each declared output on every live path. The fragment
return supersedes an earlier `@color_out(0, ...)`.

Use `@tex_read_2d`, `@tex_write_2d`, `@tex_size_2d`, `@tex_sample_2d`,
`@tex_sample_lod_2d`, `@tex_gather_2d` and `@depth_sample_2d` with
constant resource slots. Fragment derivatives `@dfdx`, `@dfdy`, `@fwidth`
and implicit LOD sampling require uniform control flow. Vulkan also has
`@tex_indexed_2d(sampler_slot, uv, index)` for nonuniform image selection.
Use `@tex_sample_lod_array`, `@tex_sample_lod_cube` or `@tex_sample_lod_3d`
for the corresponding view shapes. `@view_index()` gives the u32 multiview
index in vertex and fragment stages. The fragment stage supports one
ordered `@pixel_interlock_begin()` and `@pixel_interlock_end()` pair
in a trap-free entry block.
Variable descriptor tables use `@tex_heap_2d(sampler_slot, uv, index)`.
For single-channel integer storage, use `@tex_read_u32`, `@tex_write_u32`,
`@tex_read_i32` and `@tex_write_i32` with matching image types.
Vulkan 1.3 and 1.4 also support optional inline ray queries and the
`@raygen`, `@miss`, `@intersection`, `@any_hit`, `@closest_hit` and
`@callable` stages. The [ray ABI](vulkan_graphics.md#ray-tracing) specifies
the payload, built-ins, result types, entry arguments and dispatch rules.

See [Vulkan graphics](vulkan_graphics.md) for the stage, feature, format
and workgroup limits of this implementation.

### Modules and Imports

`import a.b` loads `a/b.fsc` and binds alias `b`; `import a.b as alias` binds `alias`. Source files use the `.fsc` extension; the legacy `.fs` extension is still accepted (`import a.b` falls back to `a/b.fs` at each search location, after `a/b.fsc`), and `ficshc` prints one warning per build that loads any `.fs` file. Search order: A program starts in the `main` of a file named on the command line. The `main` of an imported module is an ordinary function, unless no file on the command line has a `main`.

1. Current working directory
2. `-I <dir>` directories in CLI order
3. Directory of the first input file
4. Directory containing the `ficshc` binary
5. Parent directory of the `ficshc` binary, plus `<parent>/share/ficshscript`

Each file has a canonical path hash (a leading `./`, the `.fsc` or `.fs` extension and `\` vs `/` are ignored, so one file is loaded once however it is reached), allowing same-basename modules (`a/util.fsc` and `b/util.fsc`) to coexist cleanly when accessed via qualified aliases (`au.Node`, `bu.Node`). Conditional imports are supported inside top-level `when` blocks.

**Name resolution.** An unqualified name that is not a local variable resolves to a module-level declaration by level, closest first: (1) the current module (a module alias bound by `import` counts as a declaration of the current module, and types and values are separate namespaces), (2) the modules it imports directly, (3) the compiler-provided runtime sources (`<ficsh_rt>` and `<ficsh_rt_decls>`, which declare the `__ficsh_rt_*` names that the generated checks and `std` call). Those sources are not modules a file can import, so every file sees them (the implicit runtime level). If two declarations of the name sit at the same level, the use is a compile error that names both declarations (`file:line`); the fix is to qualify the name with a module alias or to drop an import. A name that is declared only in a loaded module the file does not import is a compile error that names the module to import: `'helper' is declared in module 'c', which this file does not import; add 'import c'` (JSON diagnostics carry the code `unimported`). Imports are not transitive: a file imports every module it uses a name from, whatever the modules it imports import themselves. Mutual imports (a imports b, b imports a) are allowed. An import names the file it reaches, however that file was found: a file given on the command line as `proj/main.fsc` is the module another file imports as `main` (the first input's directory and each `-I` directory are searched after the working directory), and the `add 'import ...'` text in the error gives that stem, never the path as typed. Files are told apart by their path spelling (a leading `./`, the extension and `\` against `/` aside), so one file reached through two different spellings, say with and without a `..` component, counts as two modules. Because a module sees only what it imports, adding a declaration to another module can never change what a name in this file means. The result does not depend on the order of the `import` lines or on which module loaded first, and the body of a generic function or struct resolves its names in the module where the template is written. Enum variants are looked up only inside the enum the name resolved to. Binding one alias name to two different modules in one file is an error (use `import a.util as au`). The files of `compiler/` use a top-level `when` chain of `import host.os_*` / `import host.cpu_*` to import the host shim that matches `--target`; any file may use conditional imports like that.

## 4. Targets, ABIs, and Binary Formats

`--target` selects a host ABI. Separately, `--gpu` selects SPIR-V, AMD HSA code objects, NVIDIA SASS cubins, PTX, or Metal AIR bitcode, packaged together with per-kernel selection metadata. The launch ABI includes hidden runtime arguments; it is not a C function-pointer ABI. See [device target spellings and compatibility](gpu.md#5-targets-and-runtime-selection).

`ficshc` emits standalone executables and shared libraries without an external linker:

| Target (`--target`) | Format | ABI | Notes |
|---|---|---|---|
| `x86_64-linux` (`linux`) | ELF64 | SysV AMD64 | Static syscall binary when no `extern`s; dynamic `PT_DYNAMIC`/`DT_BIND_NOW`/`.got` when importing shared libs; `--shared` emits `ET_DYN` `.so` with `DT_SONAME` and SysV `.hash`. Full `.symtab`/`.strtab` unless `-Oz`. |
| `aarch64-linux` (`arm64-linux`) | ELF64 (`ET_DYN` PIE) | AAPCS64 | 64 KB segment alignment (loads on 4K/16K/64K kernels); supports `--shared` `.so`. |
| `aarch64-android` (`arm64-android`, `android`) | ELF64 (`ET_DYN` PIE) | AAPCS64 | 16 KB segment alignment (Android 15+), `/system/bin/linker64`, `libc.so`, section headers kept even at `-Oz` for Bionic. Supports `--shared` JNI `.so`. |
| `x86_64-windows` (`windows`, `win64`) | PE32+ (`.exe`) | Microsoft x64 | `.idata` Import Directory + IAT, COFF symbols (unless `-Oz`), inline `__chkstk` page probing for frames > 4 KB, automatic `GetCommandLineA` parsing with `CommandLineToArgvW` quoting when `main` takes `(argc, argv)`. |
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
| `--cpu=x86-64-v3` | x86-64 | Adds AVX, AVX2 (`f32x8`, `i32x8`, `f64x4`), FMA3, BMI1/2, LZCNT, MOVBE, F16C. |
| `--cpu=lse` / `armv8.1-a` | AArch64 | Adds ARMv8.1-A LSE atomic instructions (`cas*`, `swp*`, `ldadd*`, `ldclr*`, `ldset*`, `ldeor*`). |
| `--cpu=apple-m1` | AArch64 | ARMv8.1-A LSE plus `isb` spin-wait hint for `@pause()`. |
| `--cpu=native` | Host | Queries host CPU (`CPUID` + `XGETBV(0)` on x86-64; `AT_HWCAP` / `sysctlbyname` on AArch64). |
| `--cpu=x86-64-v4` / `avx512` | x86-64 | Reserved; rejected cleanly at compile time. |

Using an intrinsic or vector type unavailable in the selected profile is a compile-time error.

### Host AVX2 codec and DSP intrinsics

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

For C interoperability, use a matching AVX-enabled C compiler. System V AMD64 passes fixed 256-bit vector arguments in the available YMM0 through YMM7 argument slots. Stack-passed 256-bit vectors require 32-byte alignment. The default Microsoft x64 ABI passes vectors indirectly through aligned caller-owned copies. Both ABIs return a 256-bit vector in YMM0. Windows preserves the low 128 bits of XMM6 through XMM15. All upper halves are volatile. Private direct calls may use register arguments on Windows, independently of the public ABI. This does not enable `__vectorcall`.

## 6. Memory Verification

The presets below describe **host** memory. GPU resources carry independent acquisition, use and release effects on the same signature: e.g. `gpu_alloc` uses a device and acquires a buffer, `gpu_free` uses a device and releases a buffer. Successful acquisitions require matching cleanup. Wait for outstanding accesses before release; [async work](gpu.md#4-queues-and-asynchronous-work) can surface a device trap at observation. The GPU audit and [kernel checks](cli_and_memory.md#gpu-flags) are distinct from host instrumentation.

FicshScript provides two cooperating verification layers, both enabled by default across all `-O*` levels. Because the language preserves unrestricted raw pointers, manual allocation, C FFI, and raw `asm`, each layer verifies a concrete set of properties rather than providing a sound whole-program memory-safety guarantee (see [docs/cli_and_memory.md](cli_and_memory.md#what-verification-covers-vs-what-it-does-not-guarantee) for full boundaries):

1. Static CFG & Interprocedural Memory Auditor (`compiler/audit/`): tracks inline `@alloc`, `@free`, `@consume`, `@realloc`, region, resource (`fd`/`socket`), lock, and thread contracts (plus `extern` C `malloc`/`calloc`/`free`/`realloc`) using 3-bit powerset states (`ALIVE | FREED | OTHER`), local pointer aliasing, `if p == null` path refinement, interprocedural summaries (inferred returned allocation sizes, CFG-sensitive and return-conditional free/realloc wrappers, buffers a callee frees or replaces behind a container field), stale slices and pointers into such buffers, concurrency/CFG-lockset race checks, and sparse Pentagon range proofs (within finite per-function tracking caps). Unannotated non-freeing calls `foo(p)` are treated as non-consuming reads. Definite leaks, double/interior/domain-mismatch frees, UAFs, `return &local` stack escapes, definite null derefs, constant OOB, and definite lock/resource misuse are compile errors; branch-ambiguous cases emit warnings (upgrade with `--mem-warnings-as-errors`, reject unprovable hazards with `--mem-strict-static`, filter with `-Wno-mem-<cat>` / `--no-mem-warnings` / `@allow(...)`, disable with `--no-mem-audit`). Proven invariants stamp `PRF_*` IR certificates for runtime check elision, inspectable via `--mem-report`.
2. Tiered Runtime Verification (`--memory=*` and `--sanitize=*`, `compiler/mem_rt/`, demand-synthesized so only reachable helpers are emitted):
   - `--memory=fast` (default): slice and fixed-array bounds traps, null-pointer dereference traps, allocation-size overflow traps, PageMap/BiBOP + 64-shard fallback O(1) double/invalid/interior/domain-mismatch free traps, tracked resource/lock protocol checks, deterministic zeroing of unproven `heap_alloc` calls, and exit leak reporting (aborts with exit code `134` on trap or leak). Does not check heap UAF or raw-pointer heap/stack OOB.
   - `--memory=verified`: adds `MemCheck`/`SpatialCheck`/`FetchBounds` on tracked heap and stack accesses via the wait-free 3-level PageMap, BiBOP slab metadata, write-once 2-level record directory (up to `2^31` records), wait-free multithreaded stack-bounds lookup, and MRU cache (seqlock+epoch when multithreaded), plus foreign-buffer redzone checks on `extern`/`extern fn` calls—catching spatial overflows and UAF on *still-freed* slots without quarantine, uninit-read, CFI, provenance, or TSan overhead.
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
| `-O2` (default) | General performance | `-O1` plus SROA, Phase 1.5 and Phase 2 cost-aware inlining, CSE & dominator-tree GVN (with provenance-backed `*noalias` synthesis in verified+ closed programs), load forwarding, self tail-recursion elimination, IPCP, branchless if-conversion (`Select`), 1-LEA dense `match` jump tables, loop inversion, guarded-preheader LICM and invariant/spatial check hoisting, cross-basic-block check deduplication, generalized index-space `SpatialCheck`/`FetchBounds` range versioning, exact 64-bit constant div/mod lowering, loop auto-vectorization + `f64x2` and 4-lane SLP vectorization (SSE2, AVX2, or NEON with runtime alias guards and scalar remainder), bounded unrolling, unroll-and-jam, outer-iteration loop interleaving (`--interleave`), multi-def cleanup, call-graph DCE with demand runtime synthesis, loop-weighted RA with coalescing, loop alignment, and out-of-line cold trap stubs. |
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
  --emit=obj                    Emit Windows x86-64 COFF object (.obj, default a.obj)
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
  --semantic-index              Check and stream resolved bindings as JSON Lines
  --overlay PATH COPY           Substitute source bytes while retaining PATH
  --trace-inputs                Stream input probes as JSON Lines
  --token-cache DIR             Reuse per-file lexical data in a private directory
  -g1 / -g / -g2                Emit native DWARF lines / lines and typed locals
  --time-passes                 Print per-pass timings, including under --check
  --opt-report                  Print optimization and register-allocation counts
  --mem-report[=summary|missed|all|sites]  Print per-function memory proof & residual check report (sites: pre-instrumentation inventory)
  --audit-stats                 Print deterministic static memory audit work & cap counters
  --gpu=<targets|auto|off>      Default/auto: vulkan:1.4 only; off: host-only. Native AMD, SASS, PTX and Metal are explicit.
  --gpu-emit-only               Device artifacts only (-o file for one, -o dir/ for multiple)
  --gpu-emit-dir=<dir>          Create output directory if needed; incompatible with -o
  --gpu-trap=fast|strict|off    Device checks (default follows --memory; explicit setting wins)
  --gpu-sched=serial|safe|tuned GPU instruction scheduling & hazard mode (default: tuned)
  --gpu-watchdog=N              AMD/NVIDIA loop watchdog (0 = off)
  --debug-gpu=<flags>           ir,asm,verify,report,no-assume,long-branch (comma-separated)
  -I <dir>                      Add module import search directory
  --version / -V / -h / --help  Print version or usage
```
