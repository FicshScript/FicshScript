# FicshScript Standard Library Reference (`std/`)

All modules in `std/` are written in pure FicshScript with **zero `libc` dependency** and target both **Linux x86-64** (direct syscalls) and **Windows x86-64** (`kernel32.dll` / `ws2_32.dll`).

Under [FSPL-1.0 Section 5.2](../LICENSE.md), all `std/` modules are **Runtime Components**: code compiled into your executables may be distributed under any license you choose.

Import modules directly or with a namespace alias:

```ficsh
import std.io
import std.mem as mem
```

### Module Index

| Module | Summary |
|---|---|
| [`std.os`](#stdos) | Low-level OS I/O, virtual memory (`os_mmap`), monotonic clock, sleep, `rdtsc`, exit |
| [`std.io`](#stdio) | Zero-libc stdout/stderr printing for strings, integers, hex, and floating-point |
| [`std.fmt`](#stdfmt) | Dynamic `StrBuf` string builder and integer parsing |
| [`std.mem`](#stdmem) | Thread-safe 64-shard heap allocator, `Arena`, generational `Pool[T]`, bytes/strings/FNV-1a |
| [`std.collections`](#stdcollections) | Generic `Vec[T]`, `RingBuf[T]`, and open-addressed `MapI64[V]` |
| [`std.math`](#stdmath) | Math constants, min/max/abs/clamp/floor, `sin_f64`/`cos_f64`, `dot_f32x4`, `Rng64` |
| [`std.sync`](#stdsync) | Atomics, native OS `Thread`, `SpinLock`/`Mutex`/`RWLock`/`CondVar`/`Semaphore`/`Barrier`/`Once`, `Channel[T]`, `ThreadPool`, `parallel_for` |
| [`std.net`](#stdnet) | Cross-platform IPv4 TCP client & server sockets |
| [`std.testing`](#stdtesting) | Minimal unit test assertions and exit-code reporting |

---

## `std.os`

Cross-platform OS primitives (Linux syscalls / Windows `kernel32.dll`).

### Constants

- `OS_STDIN = 0`, `OS_STDOUT = 1`, `OS_STDERR = 2`
- `OS_O_RDONLY = 0`, `OS_O_WRONLY = 1`, `OS_O_RDWR = 2`, `OS_O_CREAT = 0x40`, `OS_O_TRUNC = 0x200`, `OS_O_APPEND = 0x400`, `OS_O_WRONLY_CREAT_TRUNC = 0x241`
- `OS_PROT_RW = 3`, `OS_MAP_PRIV_ANON = 0x22`, `OS_CLOCK_MONOTONIC = 1`

### Functions

| Function | Description |
|---|---|
| `os_read(fd: i64, buf: *u8, len: i64) -> i64` | Reads up to `len` bytes into `buf`; returns bytes read or `< 0` on error. |
| `os_write(fd: i64, buf: *const u8, len: i64) -> i64` | Writes up to `len` bytes from `buf`; returns bytes written or `< 0`. |
| `os_open(path: *const u8, flags: i64, mode: i64) -> i64` | Opens a file (Linux syscall `open` / Windows `CreateFileA`; returns `< 0` on error). |
| `os_close(fd: i64) -> i64` | Closes a file descriptor / handle (`0` on success, `< 0` on error). |
| `os_mmap(len: i64) -> *u8` | Maps `len` bytes of anonymous read-write virtual memory (`mmap` / `VirtualAlloc`). Returns `null` on failure. |
| `os_munmap(ptr: *u8, len: i64) -> i64` | Releases memory mapped by `os_mmap` (`munmap` / `VirtualFree`). |
| `os_exit(code: i64)` | Immediately terminates the process with exit code `code`. |
| `os_clock_ns() -> i64` | Monotonic timestamp in nanoseconds (`clock_gettime` / `QueryPerformanceCounter`). |
| `os_sleep_ms(ms: i64)` | Sleeps the calling thread for `ms` milliseconds. |
| `os_rdtsc() -> u64` | Reads the x86-64 hardware timestamp counter (`rdtsc`). |

---

## `std.io`

Zero-libc printing to stdout (`OS_STDOUT`) and stderr (`OS_STDERR`). Strings are null-terminated `*const u8`.

| Function | Description |
|---|---|
| `io_write_all(fd: i64, ptr: *const u8, len: i64)` | Loops `os_write` until all `len` bytes are written. |
| `io_print(s: *const u8)` | Prints `s` to stdout without a trailing newline. |
| `io_println(s: *const u8)` | Prints `s` followed by `\n` to stdout. |
| `io_eprint(s: *const u8)` | Prints `s` to stderr without a trailing newline. |
| `io_eprintln(s: *const u8)` | Prints `s` followed by `\n` to stderr. |
| `io_print_i64(v: i64)` | Prints a signed 64-bit decimal integer to stdout. |
| `io_print_hex(v: u64)` | Prints `0x`-prefixed hexadecimal `u64` to stdout. |
| `io_print_f64(v_in: f64, decimals: i64)` | Prints a `f64` to stdout with `decimals` fractional digits. |

---

## `std.fmt`

Dynamic string formatting buffer and integer parser.

### `struct StrBuf`

Fields: `data: *u8`, `len: i64`, `cap: i64`.

| Function | Description |
|---|---|
| `strbuf_init(sb: *StrBuf, initial_cap: i64)` | Allocates backing buffer with at least `initial_cap` bytes. |
| `strbuf_free(sb: *StrBuf)` | Frees backing buffer and resets fields. |
| `strbuf_reserve(sb: *StrBuf, extra: i64)` | Ensures space for at least `extra` additional bytes. |
| `strbuf_push_byte(sb: *StrBuf, b: u8)` | Appends one byte and keeps the buffer null-terminated. |
| `strbuf_push_cstr(sb: *StrBuf, s: *const u8)` | Appends a null-terminated string. |
| `strbuf_push_i64(sb: *StrBuf, v: i64)` | Formats and appends a signed 64-bit decimal integer. |
| `strbuf_cstr(sb: *StrBuf) -> *u8` | Returns a null-terminated `*u8` view of the buffer. |
| `fmt_parse_i64(s: *const u8, out: *i64) -> bool` | Parses a signed decimal `i64` into `*out`; returns `false` on invalid input. |

### Example

```ficsh
import std.io
import std.fmt

fn main() -> i64 {
    var sb: StrBuf
    strbuf_init(&sb, 64)
    defer strbuf_free(&sb)

    strbuf_push_cstr(&sb, "port=")
    strbuf_push_i64(&sb, 8080)
    io_println(strbuf_cstr(&sb))

    var parsed: i64 = 0
    if fmt_parse_i64("-12345", &parsed) {
        io_print_i64(parsed); io_println("")
    }
    return 0
}
```

---

## `std.mem`

Thread-safe 64-shard 22-class O(1) slab heap allocator (annotated with `@alloc`/`@free`/`@realloc` for static & runtime verification), bump `Arena`, generational `Pool[T]`, and byte/string utilities.

### Heap Allocator

| Function | Attributes | Description |
|---|---|---|
| `heap_alloc(size: i64) -> *u8` | `@alloc` | Allocates `size` bytes (returns `null` on failure or `size <= 0`). Small blocks (≤ 32 KB) use 64 thread-stack-sharded slab arenas; larger blocks use `os_mmap`. |
| `heap_free(ptr: *u8)` | `@free(0)` | Frees a pointer returned by `heap_alloc` or `heap_realloc` (`null` is a safe no-op). Cross-thread frees are supported. |
| `heap_realloc(ptr: *u8, new_size: i64) -> *u8` | `@realloc(0)` | Resizes an existing allocation (behaves like `heap_alloc` if `ptr == null`, frees if `new_size <= 0`). |
| `mem_enable_mt()` | — | Explicitly activates multithreaded locking mode before externally created threads (e.g. C FFI / `pthread`) touch the heap. `std.sync` thread creation calls this automatically. |
| `mem_is_mt() -> bool` | — | Returns `true` if multithreaded allocator mode is active (always `false` under `--single-threaded`). |

### Bump Allocator (`struct Arena`)

Fields: `base: *u8`, `pos: i64`, `cap: i64`. Ideal for temporary per-frame or per-request allocations with O(1) bulk reset.

| Function | Description |
|---|---|
| `arena_init(a: *Arena, cap: i64)` | Reserves a backing slab of `cap` bytes. |
| `arena_destroy(a: *Arena)` | Frees the arena backing memory. |
| `arena_reset(a: *Arena)` | Resets `pos = 0` in O(1) without freeing the backing slab. |
| `arena_push(a: *Arena, size: i64, align: i64) -> *u8` | Allocates `size` bytes aligned to power-of-two `align` (returns `null` if full). |

### Generational Object Pool (`struct Pool[T]`, `struct Handle[T]`)

Prevents ABA/dangling-handle bugs using `(idx: u32, gen: u32)` handles.

| Function | Description |
|---|---|
| `pool_init[T](p: *Pool[T], cap: i64)` | Allocates a fixed-capacity pool of `cap` slots. |
| `pool_destroy[T](p: *Pool[T])` | Frees pool storage. |
| `pool_insert[T](p: *Pool[T], val: T) -> Handle[T]` | Inserts `val` and returns a generational `Handle[T]` (`gen == 0` if full). |
| `pool_get[T](p: *Pool[T], h: Handle[T]) -> *T` | Returns `*T` if `h` is still live and matches generation, else `null`. |
| `pool_remove[T](p: *Pool[T], h: Handle[T]) -> bool` | Removes the entry and increments its generation; returns `false` if already stale. |

### Byte, String & Hash Helpers

| Function | Description |
|---|---|
| `mem_copy_bytes(dst: *u8, src: *const u8, len: i64)` | Copies `len` bytes from `src` to `dst`. |
| `mem_set_bytes(dst: *u8, val: u8, len: i64)` | Fills `len` bytes at `dst` with `val`. |
| `mem_cmp_bytes(a: *const u8, b: *const u8, len: i64) -> i64` | Lexicographically compares `len` bytes (`< 0`, `0`, `> 0`). |
| `str_len(s: *const u8) -> i64` | Returns length of a null-terminated byte string. |
| `str_equal(a: *const u8, b: *const u8) -> bool` | Compares two null-terminated strings for equality. |
| `hash_fnv1a(p: *const u8, len: i64) -> u64` | Computes 64-bit FNV-1a hash of `[p .. p+len)`. |

---

## `std.collections`

Generic value-typed containers backed by `std.mem`.

### `struct Vec[T]`

Fields: `data: *T`, `len: i64`, `cap: i64`.

| Function | Description |
|---|---|
| `vec_init[T](v: *Vec[T], initial_cap: i64)` | Initializes a growable vector with `initial_cap` elements. |
| `vec_free[T](v: *Vec[T])` | Frees backing storage and zeroes fields. |
| `vec_push[T](v: *Vec[T], item: T)` | Appends `item`, growing capacity geometrically as needed. |
| `vec_pop[T](v: *Vec[T]) -> T` | Removes and returns the last element (caller must ensure `v.len > 0`). |
| `vec_slice[T](v: *Vec[T]) -> []T` | Returns a bounds-checked `[]T` slice over `[0..v.len)`. |

### `struct RingBuf[T]`

Fixed-capacity FIFO ring buffer. Fields: `data: *T`, `cap: i64`, `head: i64`, `tail: i64`, `len: i64`.

| Function | Description |
|---|---|
| `ring_init[T](r: *RingBuf[T], cap: i64)` | Allocates a ring buffer of capacity `cap`. |
| `ring_free[T](r: *RingBuf[T])` | Frees backing storage. |
| `ring_push[T](r: *RingBuf[T], item: T) -> bool` | Enqueues `item`; returns `false` if full. |
| `ring_pop[T](r: *RingBuf[T], out: *T) -> bool` | Dequeues oldest element into `*out`; returns `false` if empty. |

### `struct MapI64[V]`

Open-addressed hash map with `i64` keys and generic `V` values. Fields: `keys: *i64`, `vals: *V`, `used: *u8`, `cap: i64`, `len: i64`.

| Function | Description |
|---|---|
| `map_init[V](m: *MapI64[V], cap_pow2: i64)` | Initializes the table (`cap_pow2` should be a power of 2, e.g. `64`, `256`). |
| `map_free[V](m: *MapI64[V])` | Frees internal arrays. |
| `map_put[V](m: *MapI64[V], key: i64, val: V) -> bool` | Inserts or updates `key -> val`; returns `false` if table is full. |
| `map_get[V](m: *MapI64[V], key: i64, out: *V) -> bool` | Looks up `key` and writes value to `*out`; returns `false` if absent. |

---

## `std.math`

Pure-FicshScript math helpers, SIMD dot product, and fast PRNG (zero `libm` dependency).

### Constants

- `MATH_PI: f64 = 3.141592653589793`
- `MATH_TAU: f64 = 6.283185307179586`
- `MATH_HALF_PI: f64 = 1.5707963267948966`

### Functions & `struct Rng64`

| Function | Description |
|---|---|
| `min_i64(a: i64, b: i64) -> i64` / `max_i64(a: i64, b: i64) -> i64` | Integer min/max. |
| `abs_i64(x: i64) -> i64`, `abs_f64(x: f64) -> f64`, `abs_f32(x: f32) -> f32` | Absolute value. |
| `clamp_f64(x: f64, lo: f64, hi: f64) -> f64`, `clamp_f32(x: f32, lo: f32, hi: f32) -> f32` | Clamps `x` to `[lo, hi]`. |
| `floor_f64(x: f64) -> f64` | Largest integral `f64` ≤ `x`. |
| `sin_f64(x_in: f64) -> f64`, `cos_f64(x: f64) -> f64` | Range-reduced polynomial sine and cosine. |
| `dot_f32x4(a: f32x4, b: f32x4) -> f32` | 4-lane SSE2 SIMD dot product. |
| `rng_init(r: *Rng64, seed: u64)` | Seeds a 64-bit xorshift64\* generator. |
| `rng_next(r: *Rng64) -> u64` | Generates next pseudo-random `u64`. |

---

## `std.sync`

First-class explicit C-like multithreading across Linux (`clone`/futex) and Windows (`CreateThread`/`SRWLOCK`/`CONDITION_VARIABLE`). See [docs/concurrency.md](concurrency.md) for the formal memory model.

### Memory Ordering Constants & Hardware Fences

- `ORDER_RELAXED = 0`, `ORDER_ACQUIRE = 1`, `ORDER_RELEASE = 2`, `ORDER_ACQ_REL = 3`, `ORDER_SEQ_CST = 4`
- `sync_mfence()`, `sync_lfence()`, `sync_sfence()`, `sync_pause()`
- Compiler builtins: `atomic_load`, `atomic_load_ord`, `atomic_store`, `atomic_store_ord`, `atomic_xchg`, `atomic_xchg_ord`, `atomic_cas`, `atomic_cas_ord`, `atomic_fetch_add/sub/and/or/xor` (`*_ord`), `atomic_fence`, `atomic_fence_ord`.

### Zero-Cost Atomic Wrappers

`AtomicBool` (`abool_*`), `AtomicI32` (`ai32_*`), `AtomicU32` (`au32_*`), `AtomicI64` (`ai64_*`), `AtomicU64` (`au64_*`), and `AtomicPtr[T]` (`aptr_*`). Each provides:

- `<pfx>_load`, `<pfx>_load_relaxed`, `<pfx>_load_acquire`
- `<pfx>_store`, `<pfx>_store_relaxed`, `<pfx>_store_release`
- `<pfx>_xchg`, `<pfx>_cas` (takes expected value by pointer, updates `*exp` on failure)
- Integer atomics (`ai32`, `au32`, `ai64`, `au64`) also provide `<pfx>_fetch_add`, `<pfx>_fetch_add_relaxed`, `<pfx>_fetch_sub`, `<pfx>_fetch_and`, `<pfx>_fetch_or`, `<pfx>_fetch_xor`.

### Native OS Threads (`struct Thread`)

| Function | Description |
|---|---|
| `thread_spawn[T](work: fn(*T), ctx: *T) -> Thread` | Spawns a native OS thread running `work(ctx)` (zero heap allocation for launch). |
| `thread_spawn_raw(entry: fn(*void) -> *void, arg: *void) -> Thread` | Low-level untyped thread spawn. |
| `thread_valid(t: Thread) -> bool` | Returns `true` if thread creation succeeded. |
| `thread_join(t: *Thread) -> bool` | Blocks until thread exits and releases OS handle. |
| `thread_detach(t: *Thread) -> bool` | Detaches thread so resources clean up automatically on exit. |
| `thread_yield()` | Hints the OS scheduler to yield the current time slice. |
| `thread_id() -> u64` | Returns the OS thread ID of the caller. |
| `cpu_count() -> i64` | Returns the number of online logical CPUs. |

### Synchronization Primitives (Zero-Initialized Ready Unless Noted)

| Type | Functions |
|---|---|
| `SpinLock` | `spin_lock(s)`, `spin_try_lock(s) -> bool`, `spin_unlock(s)` |
| `Mutex` | `mutex_lock(m)`, `mutex_try_lock(m) -> bool`, `mutex_unlock(m)` |
| `RWLock` | `rwlock_rdlock(rw)`, `rwlock_try_rdlock(rw) -> bool`, `rwlock_rdunlock(rw)`, `rwlock_wrlock(rw)`, `rwlock_try_wrlock(rw) -> bool`, `rwlock_wrunlock(rw)` |
| `CondVar` | `cond_wait(cv, m)`, `cond_notify_one(cv)`, `cond_notify_all(cv)` |
| `Semaphore` | `sem_init(s, initial)`, `sem_wait(s)`, `sem_try_wait(s) -> bool`, `sem_post(s)`, `sem_post_n(s, n)` |
| `Barrier` | `barrier_init(b, count)`, `barrier_wait(b) -> bool` (`true` for exactly one leader thread per generation) |
| `Once` | `once_run(o, f: fn())` (executes `f` exactly once across all threads) |

### Bounded Generic `Channel[T]`

Preallocated ring-buffer MPMC channel (zero per-message heap allocation).

| Function | Description |
|---|---|
| `chan_init[T](ch: *Channel[T], cap: i64) -> bool` | Allocates a bounded channel of capacity `cap`. |
| `chan_free[T](ch: *Channel[T])` | Frees channel buffer after all senders/receivers finish. |
| `chan_close[T](ch: *Channel[T])` | Closes channel and wakes all blocked senders and receivers. |
| `chan_send[T](ch: *Channel[T], val: T) -> bool` | Blocking send; returns `false` if closed. |
| `chan_try_send[T](ch: *Channel[T], val: T) -> bool` | Non-blocking send; returns `false` if full or closed. |
| `chan_recv[T](ch: *Channel[T], out: *T) -> bool` | Blocking receive; drains buffered items, then returns `false` once closed & empty. |
| `chan_try_recv[T](ch: *Channel[T], out: *T) -> bool` | Non-blocking receive. |

### `ThreadPool` & `parallel_for`

| Function | Description |
|---|---|
| `tpool_init(tp: *ThreadPool, num_workers: i64, queue_cap: i64) -> bool` | Starts `num_workers` OS worker threads with a preallocated `queue_cap`-slot task ring. Rolls back cleanly on partial spawn failure. |
| `tpool_submit(tp: *ThreadPool, func: fn(*void), arg: *void) -> bool` | Blocking task submission (zero per-task heap allocation). |
| `tpool_try_submit(tp: *ThreadPool, func: fn(*void), arg: *void) -> bool` | Non-blocking task submission. |
| `tpool_wait_idle(tp: *ThreadPool)` | Blocks until all queued and running tasks complete. |
| `tpool_destroy(tp: *ThreadPool)` | Gracefully shuts down, joins all workers, and frees the queue. |
| `parallel_for(tp: *ThreadPool, count: i64, chunk: i64, work: fn(i64, i64, *void), ctx: *void)` | Executes `work(lo, hi, ctx)` over `[0..count)` in `chunk`-sized slices using lock-free atomic chunk claiming (calling thread also participates). |

---

## `std.net`

Cross-platform IPv4 TCP sockets (Linux syscalls / Windows `ws2_32.dll`).

| Function | Description |
|---|---|
| `net_init()` | Initializes networking subsystem (`WSAStartup` on Windows, no-op on Linux). Call once before socket operations. |
| `net_htons(v: u16) -> u16` | Host-to-network 16-bit byte order swap. |
| `net_ipv4(a: u8, b: u8, c: u8, d: u8) -> u32` | Packs 4 octets into network-order IPv4 `u32` (e.g. `net_ipv4(127, 0, 0, 1)`). |
| `net_make_addr(ip: u32, port: u16) -> SockAddrIn` | Builds an `AF_INET` `SockAddrIn`. |
| `net_tcp_socket() -> i64` | Creates a TCP socket descriptor (`< 0` on error). |
| `net_tcp_listen(ip: u32, port: u16, backlog: i64) -> i64` | Creates, sets `SO_REUSEADDR`, binds, and listens on `ip:port`. |
| `net_tcp_accept(listen_fd: i64) -> i64` | Accepts an incoming TCP connection. |
| `net_tcp_connect(ip: u32, port: u16) -> i64` | Opens a TCP connection to `ip:port`. |
| `net_send(fd: i64, buf: *const u8, len: i64) -> i64` | Sends bytes on a connected socket. |
| `net_recv(fd: i64, buf: *u8, len: i64) -> i64` | Receives bytes from a connected socket. |
| `net_close(fd: i64)` | Closes a socket descriptor. |

---

## `std.testing`

Lightweight assertion helpers used across FicshScript's own test suites.

| Function | Description |
|---|---|
| `test_expect(cond: bool, name: *const u8)` | Increments pass count if `cond` is true, else prints `FAIL: <name>` and increments fail count. |
| `test_eq_i64(got: i64, want: i64, name: *const u8)` | Asserts `got == want`. |
| `test_near_f64(got: f64, want: f64, eps: f64, name: *const u8)` | Asserts `|got - want| <= eps`. |
| `test_finish() -> i64` | Prints pass/fail summary and returns `0` if all tests passed, else `1`. |
