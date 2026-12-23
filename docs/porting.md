# Porting and Upgrading

How to bring existing code to the current FicshScript: programs written for 26.3.3.1 or earlier, and code from C, Rust or Zig. Every example here is compiled by `tests/test_porting_guide.py`.

- [Work with the compiler](#work-with-the-compiler)
- [Upgrade from 26.3.3.1](#upgrade-from-26331)
- [Which error style](#which-error-style)
- [From C](#from-c)
- [From Rust](#from-rust)
- [From Zig](#from-zig)
- [Find bugs in ported code](#find-bugs-in-ported-code)

## Work with the compiler

```sh
ficshc --check --max-errors=0 main.fsc            # all errors, no output file
python3 tools/ficsh.py fix main.fsc               # preview the safe repairs
python3 tools/ficsh.py fix main.fsc --apply       # write them
```

Errors show the source line, the two types and what to write ([Reading an error](cli_and_memory.md#reading-an-error)). An error can hide later ones in the same function, so check again after each round. `fix` only makes [edits that keep the meaning](source_tools.md#repair-a-program): missing imports, `"text"[..]`, widening casts, the variant for a number, and names that became keywords.

Check each target you support (`--target=x86_64-windows`), because the branches of a `when` that are not taken are not checked.

## Upgrade from 26.3.3.1

The compiler now rejects code that used to compile and hide a mistake. Most programs need only the first change.

| Was accepted | Now | Write |
|---|---|---|
| Dropping a result that reports a failure | error | Check it, or `let _ = f()` |
| Dropping the result of `io_write_all` (it had none) | error | Check it, or `let _ = io_write_all(...)` |
| A number for an enum | error | `Mode.On`, or `n as Mode` |
| One enum for another | error | `Mode.On`, or convert with `as` |
| A `match` without all variants | error | Add the arms, or `_ => { ... }` |
| Repeated or unreachable `match` patterns, patterns that do not fit the type | error | Remove them |
| Two variants with one name | error | Rename one |
| `try`, `errdefer` and other keywords as names | error | Another name |
| Casts between a struct and a number | error | Use a field |
| A slice used after its buffer was certainly freed or moved | error | Take the slice again |
| A slice used after `vec_push` or a call that may move it | warning | Take the slice again |

### Results that report a failure

`thread_join`, `chan_send`, `map_put`, `os_write` and others are marked `@must_use` ([full list](stdlib.md#results-that-must-be-used)). The compiler does not add `let _ =` for you: decide for each call whether a failure matters.

<!-- error: the result of this @must_use call is dropped -->
```ficsh
import std.os

fn save(fd: i64, p: *const u8, n: i64) {
    os_write(fd, p, n)
}
```

<!-- ok -->
```ficsh
import std.io

fn save(fd: i64, p: *const u8, n: i64) -> bool {
    return io_write_all(fd, p, n) == 0      // also continues after a partial write
}
```

### Enums are types of their own

A variant still converts to an integer without a cast, so `t[m]`, `m > 0` and `let n: i64 = Mode.On` work as before. The other direction needs a variant or a cast.

<!-- error: write 'Mode.On' -->
```ficsh
enum Mode { Off, On }
fn set(m: Mode) { }
fn start() { set(1) }
```

<!-- ok -->
```ficsh
enum Mode { Off, On }
fn set(m: Mode) { }
fn start() { set(Mode.On) }
fn restore(saved: i64) { set(saved as Mode) }     // stops the program if `saved` is no variant
```

An enum used for bit flags, or for numbers that newer files or devices may extend, holds values that are no variant. End its list with `_`:

<!-- error: for flags end the list of variants with '_' -->
```ficsh
enum Access { Read = 1, Write = 2 }
fn both() -> Access { return Access.Read | Access.Write }
```

<!-- ok -->
```ficsh
enum Access { Read = 1, Write = 2, _ }
fn both() -> Access { return (Access.Read | Access.Write) as Access }
```

### `match` covers every variant

<!-- error: does not cover: Auto -->
```ficsh
enum Mode { Off, On, Auto }
fn power(m: Mode) -> i64 {
    match m {
        Mode.Off => { return 0 }
        Mode.On => { return 100 }
    }
    return 50
}
```

<!-- ok -->
```ficsh
enum Mode { Off, On, Auto }
fn power(m: Mode) -> i64 {
    match m {
        Mode.Off => { return 0 }
        Mode.On => { return 100 }
        Mode.Auto => { return 50 }
    }
}
```

Name the variants rather than writing `_` where a new variant should make you look at the code again.

### Slices of a buffer that moved

<!-- warning: potential use of a stale slice or pointer -->
```ficsh
import std.collections

fn first(v: *Vec[i64]) -> i64 {
    let s = vec_slice(v)
    vec_push(v, 7)          // may move the buffer
    return s[0]
}
```

<!-- ok -->
```ficsh
import std.collections

fn first(v: *Vec[i64]) -> i64 {
    vec_push(v, 7)
    let s = vec_slice(v)
    return s[0]
}
```

### Behavior that changed without an error

- `n as Mode` stops the program with `value is not a variant of its enum` if `n` is no variant. `--memory=off` removes the check.
- A generic `union` now has the layout of a union. It was laid out like a struct before, so its `sizeof` can shrink.
- A program that depended on a missing null check after a helper's failed allocation now stops with a null trap instead of a segmentation fault.

## Which error style

| The function | Returns | The caller |
|---|---|---|
| New code that can fail and has a value or a reason to give | `Res[T, E]` from [`std.result`](stdlib.md#stdresult) | `let v = try f()`, or `match` |
| Thin wrapper over the OS, a C library or the GPU; existing code that returns a code | `@status(ok: 0) i64` ([rules](spec.md#status-and-errdefer)) | Compares the code |
| "Not there" or "full" is an ordinary answer, not a failure | `bool`, or a pointer that may be `null` | `if` |
| A bug in the program | nothing: stop with `os_exit` or a trap | |

Do not convert working code from one style to another without a reason. At the border, turn a code into a `Res` once:

<!-- ok -->
```ficsh
import std.os
import std.result

fn open_file(path: *const u8) -> Res[i64, i64] {
    let fd = os_open(path, OS_O_RDONLY, 0)
    if fd < 0 { return Res.Err(fd) }
    return Res.Ok(fd)
}

fn first_byte(path: *const u8) -> Res[u8, i64] {
    let fd = try open_file(path)
    defer os_close(fd)
    var b: [1]u8
    let n = os_read(fd, &b[0], 1)
    if n < 0 { return Res.Err(n) }
    if n == 0 { return Res.Err(-1) }
    return Res.Ok(b[0])
}
```

`errdefer` works with both styles. It undoes a step only if the function fails:

<!-- ok -->
```ficsh
import std.mem

struct Pair { a: *u8, b: *u8 }

fn pair_init(p: *Pair, n: i64) -> @status(ok: 0) i64 {
    p.a = heap_alloc(n)
    if p.a == null { return -12 }
    errdefer heap_free(p.a)
    p.b = heap_alloc(n)
    if p.b == null { return -12 }
    return 0
}
```

## From C

Port one file at a time. FicshScript calls C and C calls FicshScript with the C ABI, and structs have the C layout, so both halves work together in between ([C FFI](getting_started.md#9-c-ffi)).

| C | FicshScript |
|---|---|
| `int`, `unsigned`, `short`, `char` | `i32`, `u32`, `i16`, `u8` |
| `long` | `i64` on Linux and macOS, `i32` on Windows |
| `size_t` | `u64` in a C declaration, `i64` for your own lengths |
| `const char *s`, `char *buf`, `void *p` | `s: *const u8`, `buf: *u8`, `p: *void` |
| `int x = 0;` | `var x: i32 = 0`, or `let` if it never changes |
| `p->x`, `(*p).x` | `p.x` |
| `x++`, `x += 1` | `x += 1` |
| `c ? a : b` | `var v = b` and `if c { v = a }` |
| `(int64_t)x` | `x as i64` |
| `switch` with `break` | `match`; arms do not fall through, and `1, 2 => { }` shares one |
| `do { } while (c)` | `loop { ...; if !c { break } }` |
| `for (i = 0; i < n; i++)` | `for i in 0..n { }` |
| `goto fail` for cleanup | `defer`, `errdefer` |
| `malloc`, `free`, `realloc` | `heap_alloc`, `heap_free`, `heap_realloc` from `std.mem` |
| `memcpy`, `strlen` | `mem_copy_bytes`, `str_len` from `std.mem` |
| `#define N 16`, macro function | `const N = 16`, `@inline(always) fn` |
| `#ifdef _WIN32` | `when os == "windows" { }` |
| `#include "x.h"` | `import x` |
| `static` variable in a function | `var` at the top level |
| `enum` | `enum`, `enum E: u8`, or with a trailing `_` if other values occur |
| tagged `union` | [enum with values](spec.md#enums-with-values) |

What does not carry over:

- **No implicit conversions.** Small integers are not promoted: the product of two `u8` is a `u8`. Convert before the operation, not after it.

<!-- ok -->
```ficsh
fn area(w: u8, h: u8) -> i64 {
    return (w as i64) * (h as i64)      // (w * h) as i64 would keep 8 bits
}
```

- **Overflow.** With the default checks, arithmetic wraps at the width of its type. With `--memory=off`, overflow is undefined, also for unsigned types ([details](cli_and_memory.md)). Compute a 32-bit hash in `u64` and mask it.
- **Length and pointer travel together.** Use `[]u8` instead of `u8 *buf, size_t n`. The default checks cover indexes of slices and fixed arrays, not of raw pointers.
- **`var` starts at zero**, so `= {0}` and `memset` after a declaration are not needed. Memory from `heap_alloc` can be null; check it.

<!-- error: write 'n as i64' -->
```ficsh
fn sum(a: *const i32, n: i32) -> i64 {
    var total: i64 = 0
    for i in 0..n { total += a[i] as i64 }
    return total + n
}
```

<!-- ok -->
```ficsh
fn sum(a: []const i32) -> i64 {
    var total: i64 = 0
    for x in a { total += x as i64 }
    return total + a.len
}
```

Cleanup with `goto` becomes one `defer` per resource, next to where it is acquired:

<!-- ok -->
```ficsh
import std.mem
import std.os

fn load(path: *const u8, out: []u8) -> i64 {
    let fd = os_open(path, OS_O_RDONLY, 0)
    if fd < 0 { return fd }
    defer os_close(fd)
    let tmp = heap_alloc(4096)
    if tmp == null { return -12 }
    defer heap_free(tmp)
    let n = os_read(fd, tmp, 4096)
    if n < 0 || n > out.len { return -1 }
    mem_copy_bytes(out.ptr, tmp, n)
    return n
}
```

## From Rust

| Rust | FicshScript |
|---|---|
| `let mut x` | `var x` |
| `usize`, `isize` | `i64` |
| `&str`, `String` | `[]const u8`, `StrBuf` from `std.fmt` |
| `Vec<T>`, `v.push(x)` | `Vec[T]` from `std.collections`, `vec_push(&v, x)` |
| `Result<T, E>`, `Ok(v)`, `Err(e)` | `Res[T, E]` from `std.result`, `Res.Ok(v)`, `Res.Err(e)` |
| `f()?` | `let v = try f()` |
| `Option<&T>` | `*const T`, compared with `null` |
| `Option<T>` | `enum Opt[T] { Some(T), None }` |
| `impl S { fn area(&self) }` | `fn s_area(s: *const S)` |
| traits, `dyn Trait` | generic functions, struct of function pointers |
| `Drop` | `defer` where the value is created |
| `mod`, `pub`, `use` | one module per file, `import m`; everything in it is visible |
| closures | a function and a pointer to its data |
| `#[cfg(windows)]` | `when os == "windows" { }` |
| `unsafe { }` | nothing to write; the checks are chosen with `--memory=` |

- **There is no borrow checker.** The memory checker finds definite mistakes and warns about possible ones, and the [run-time modes](cli_and_memory.md#3-runtime-memory-verification---memory-and---sanitize) catch more. Test ported code with `--memory=strict`.
- **Values are copied, never moved.** Assigning a `Vec` copies its header, and both then point to one buffer. Pass `&v`.
- **`if`, `match` and blocks have no value.** `try` stands alone, not inside a larger expression, so every early return is easy to see.
- **`match` patterns do not nest** and have no guards. Use an `if` inside the arm.

<!-- error: 'if' and 'match' give no value -->
```ficsh
fn sign(x: i64) -> i64 {
    let s = if x < 0 { -1 } else { 1 }
    return s
}
```

<!-- ok -->
```ficsh
fn sign(x: i64) -> i64 {
    var s = 1
    if x < 0 { s = -1 }
    return s
}
```

<!-- error: 'try' -->
```ficsh
import std.result

fn half(x: i64) -> Res[i64, i32] {
    if x % 2 != 0 { return Res.Err(1) }
    return Res.Ok(x / 2)
}
fn sum(a: i64, b: i64) -> Res[i64, i32] { return Res.Ok(try half(a) + try half(b)) }
```

<!-- ok -->
```ficsh
import std.result

fn half(x: i64) -> Res[i64, i32] {
    if x % 2 != 0 { return Res.Err(1) }
    return Res.Ok(x / 2)
}
fn sum(a: i64, b: i64) -> Res[i64, i32] {
    let x = try half(a)
    let y = try half(b)
    return Res.Ok(x + y)
}
```

## From Zig

| Zig | FicshScript |
|---|---|
| `const x = 1;` in a function | `let x = 1` |
| `usize` | `i64` |
| `[]const u8`, `"text"` | `[]const u8`, `"text"[..]` |
| `!T`, `error.Full` | `Res[T, E]` from `std.result` with your own `enum E` |
| `try f()` | `let v = try f()`, as a statement of its own |
| `f() catch \|e\| { }` | `match f() { Res.Ok(v) => { } Res.Err(e) => { } }` |
| `?*T`, `orelse` | `*T`, `if p == null { }` |
| `defer`, `errdefer` | the same; `errdefer` needs a function that returns a `Res` or `@status` |
| `union(enum)` | [enum with values](spec.md#enums-with-values) |
| `fn f(comptime T: type)` | `fn f[T]`, `fn f[const N: i64]` |
| `@intCast(x)`, `@as(i64, x)` | `x as i64`; a narrowing cast keeps the low bits |
| `allocator.alloc(T, n)` | `heap_alloc(n * sizeof(T)) as *T` |
| `@import("m.zig")` | `import m` |
| `switch` with a value | `match` with an assignment in each arm |
| `x +% y` | `x + y` ([overflow](cli_and_memory.md)) |
| `.On` | `Mode.On` |

<!-- ok -->
```ficsh
import std.result

enum ReadErr { Empty, TooBig }

fn digit(s: []const u8) -> Res[i64, ReadErr] {
    if s.len == 0 { return Res.Err(ReadErr.Empty) }
    if s.len > 1 { return Res.Err(ReadErr.TooBig) }
    return Res.Ok((s[0] - '0') as i64)
}

fn digit_or_zero(s: []const u8) -> i64 {
    match digit(s) {
        Res.Ok(v) => { return v }
        Res.Err(_) => { return 0 }
    }
}
```

## Find bugs in ported code

1. Fix the memory checker's errors: they are certain. Read each warning; it names the line of the allocation or free it is about.
2. Run the tests with `--memory=strict`. It finds buffer overflows, uses after free and reads of uninitialized memory that the default mode does not look for. With threads, also run `--memory=tsan`.
3. For a program that stops, build with `-O0 -g` and use a debugger ([Debug native code](source_tools.md#debug-native-code)).

A checked program stops with exit code 134 and a message that names the source line:

| Message | Usual cause in ported code |
|---|---|
| `null pointer dereference` | `heap_alloc` not checked, or a C function that returns null |
| `slice index out of bounds` | Loop ran to `<= n`, or a length counted in bytes instead of elements |
| `value is not a variant of its enum` | A number from a file or from C; make the enum open with `_` or check first |
| `double-free detected` | Two copies of a struct that owns memory |
| `invalid free of unallocated pointer` | Memory from C's `malloc` passed to `heap_free`, or the other way round |
| `allocation size integer overflow detected` | `n * sizeof(T)` with an unchecked `n` |
| `strict use-after-free detected` | A slice or pointer kept across `vec_push` or `heap_realloc` |
| `uninitialized memory read detected` | C code that relied on `calloc`, or a short read |

A leak that is still there at exit is reported too and turns exit code 0 into 134. See [the full list of messages](cli_and_memory.md#3-runtime-memory-verification---memory-and---sanitize).
