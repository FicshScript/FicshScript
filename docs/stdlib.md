# FicshScript Standard Library (`std/`)

The standard library is written in FicshScript and supports all six host targets: Linux (`x86_64`, `aarch64`), Android (`aarch64`), Windows (`x86_64`), and macOS (`aarch64`, `x86_64`). On Linux, `std/os`, `std/fs`, `std/process`, `std/io`, `std/mem`, `std/collections`, `std/fmt`, `std/math`, `std/net`, `std/result`, and `std/testing` use direct kernel syscalls with no `libc` dependency. `std.sync` uses `libc.so.6` for pthreads, `std.dynlib` uses it for runtime dynamic loading (`libdl.so` on Android), `std.env` uses it for process environment variables, and `std.gpu` builds on `std.dynlib` and `std.env`. On Windows, macOS, and Android, the OS modules call native platform libraries (`kernel32.dll`/`ws2_32.dll`, `libSystem.B.dylib`, and Bionic `libc.so`/`libdl.so`).

Under [FSPL-1.0 Section 5.2](../LICENSE.md), all `std/` files are Runtime Components: binaries compiled from your code may be distributed under any license.

Import modules directly or with a local alias:

```ficsh
import std.io
import std.mem as mem
```

## Results That Must Be Used

These functions are marked [`@must_use`](spec.md#must_use): a caller that drops the result cannot tell that data was not written, a job was not queued or an out-parameter was not set. Write `let _ = f()` to ignore the result on purpose.

- `std.collections`: `ring_push`, `ring_pop`, `map_put`, `map_get`
- `std.env`: `env_get`, `env_set`
- `std.fmt`: `fmt_parse_i64`
- `std.fs`: `fs_stat`, `fs_lstat`, `fs_fstat`, `fs_lseek`, `fs_fsync`, `fs_mkdir`, `fs_mkdir_p`, `fs_rename`, `fs_dir_next`, `fs_cwd`, `fs_set_cwd`, `fs_exe_path`, `fs_exe_dir`
- `std.io`: `io_write_all`
- `std.gfx`: all 50 status-returning functions (`gfx_destroy`, `gfx_image_create`, `gfx_attachment_array`, `gfx_texture_create`, `gfx_texture_shape`, `gfx_sampler_create`, `gfx_pipeline_create`, `gfx_begin`, `gfx_begin_compute`, `gfx_submit`, `gfx_viewport`, `gfx_scissor`, `gfx_set_raster`, `gfx_begin_pass`, `gfx_end_pass`, `gfx_bind_pipeline`, `gfx_bind_image`, `gfx_bind_sampler`, `gfx_bind_indexed_image`, `gfx_bind_heap`, `gfx_bind_vertices`, `gfx_bind_vertex_stream`, `gfx_bind_indices`, `gfx_bind_scene`, `gfx_dispatch`, `gfx_draw`, `gfx_draw_indexed`, `gfx_draw_indirect`, `gfx_draw_indirect_count`, `gfx_draw_mesh`, `gfx_draw_mesh_indirect`, `gfx_upload`, `gfx_upload_level`, `gfx_copy_image`, `gfx_generate_mips`, `gfx_read`, `gfx_read_level`, `gfx_read_pitched`, `gfx_query_create`, `gfx_query_reset`, `gfx_query_begin`, `gfx_query_end`, `gfx_query_result`, `gfx_triangles`, `gfx_aabbs`, `gfx_instances`, `gfx_trace`, `gfx_resize`, `gfx_acquire`, `gfx_present`)
- `std.gpu`: `gpu_batch_begin`, `gpu_batch_unordered_begin`, `gpu_batch_unordered_end`, `gpu_batch_end`, `gpu_wait`, `gpu_poll`, `gpu_queue_wait`, `gpu_sync`, `gpu_upload`, `gpu_download`, `gpu_queue_upload_async`, `gpu_queue_download_async`, `gpu_upload_async`, `gpu_download_async`, `gpu_device_caps`
- `std.mem`: `checked_mul_i64`, `checked_add_i64`, `pool_insert`
- `std.net`: `net_send`, `net_recv`
- `std.os`: `os_read`, `os_write`, `os_mprotect_none`, `os_mprotect_rw`
- `std.process`: `proc_write_stdin`, `proc_read_stdout`, `proc_read_stderr`, `proc_try_wait`, `proc_wait`, `proc_run`
- `std.sync`: `thread_join`, `spin_try_lock`, `mutex_try_lock`, `rwlock_try_rdlock`, `rwlock_try_wrlock`, `sem_try_wait`, `chan_init`, `chan_send`, `chan_try_send`, `chan_recv`, `chan_try_recv`, `tpool_init`, `tpool_submit`, `tpool_try_submit`

Functions that release or clean up (`os_close`, `os_munmap`, `fs_unlink`, `thread_detach`, `proc_kill`) are not marked. Dropped allocations and handles (`heap_alloc`, `os_open`, `gpu_alloc`) are reported as leaks by the memory auditor.

## Module Index

| Module | Summary |
|---|---|
| [`std.os`](#stdos) | File I/O, virtual memory (`os_mmap`), monotonic clock, sleep, `os_rdtsc`, `os_page_size`, exit |
| [`std.fs`](#stdfs) | Filesystem metadata (`stat`/`lstat`/`fstat`), `lseek`, `fsync`, `mkdir`/`mkdir_p`, `rename`, `unlink`, `rmdir`, directory iteration, `cwd`, executable path |
| [`std.dynlib`](#stddynlib) | Runtime shared-library loader (`open`/`sym`/`close`), pinned/self handles, and module path lookup by symbol address |
| [`std.env`](#stdenv) | Caller-buffer process environment access (`env_get`, `env_has`, `env_set`, `env_unset`) |
| [`std.process`](#stdprocess) | Child process spawning, stdio redirection/pipes, environment merge, working-directory override, wait/poll/kill |
| [`std.io`](#stdio) | Stdout/stderr printing for strings, integers, hex, and floats |
| [`std.fmt`](#stdfmt) | Growable `StrBuf` string builder and decimal `i64` parsing |
| [`std.mem`](#stdmem) | PageMap slab heap allocator with OS-TLS `ThreadHeap`, `Arena`, O(1) generational `Pool[T]`, byte/string/FNV-1a helpers |
| [`std.collections`](#stdcollections) | Generic `Vec[T]`, `RingBuf[T]`, and open-addressed `MapI64[V]` |
| [`std.math`](#stdmath) | Math constants, min/max/abs/clamp/floor, `sin_f64`/`cos_f64`, `dot_f32x4`, `Rng64` |
| [`std.sync`](#stdsync) | Atomics, OS `Thread`, `SpinLock`/`Mutex`/`RWLock`/`CondVar`/`Semaphore`/`Barrier`/`Once`, `Channel[T]`, `ThreadPool`, `parallel_for` |
| [`std.net`](#stdnet) | Cross-platform IPv4 TCP sockets |
| [`std.result`](#stdresult) | `Res[T, E]`, the result of an operation that can fail |
| [`std.testing`](#stdtesting) | Minimal test assertions and pass/fail exit status |
| [`std.gfx`](#stdgfx) | Vulkan graphics pipelines, images, textures, render passes, ray tracing and presentation |
| [`std.gpu`](#stdgpu) | GPU devices, capabilities, buffers, transfers, queues, tickets and ballot helpers |

## `std.os`

Low-level OS primitives backed by direct syscalls on Linux (and Android, where `os_page_size` calls Bionic `libc.so` `getpagesize`), `libSystem.B.dylib` on macOS, and `kernel32.dll` on Windows.

### Constants

- File descriptors: `OS_STDIN = 0`, `OS_STDOUT = 1`, `OS_STDERR = 2`
- Open access modes: `OS_O_RDONLY = 0`, `OS_O_WRONLY = 1`, `OS_O_RDWR = 2`
- Open flags (OS-adjusted via `when`): `OS_O_CREAT` (`0x200` on macOS, `0x40` elsewhere), `OS_O_TRUNC` (`0x400` on macOS, `0x200` elsewhere), `OS_O_APPEND` (`0x8` on macOS, `0x400` elsewhere), `OS_O_WRONLY_CREAT_TRUNC` (`0x601` on macOS, `0x241` elsewhere)
- Memory/clock constants: `OS_PROT_RW = 3`, `OS_MAP_PRIV_ANON` (`0x1002` on macOS, `0x22` elsewhere), `OS_CLOCK_MONOTONIC` (`6` on macOS, `1` elsewhere)

### Functions

| Signature | Behavior |
|---|---|
| `os_read(fd: i64, buf: *u8, len: i64) -> i64` | Reads up to `len` bytes into `buf`; returns byte count or `< 0` on error. |
| `os_write(fd: i64, buf: *const u8, len: i64) -> i64` | Writes up to `len` bytes from `buf`; returns byte count or `< 0`. |
| `os_open(path: *const u8, flags: i64, mode: i64) -> i64` | Opens a file (Linux `open`/`openat`, macOS `open`, Windows `CreateFileA`). Returns fd/handle or `< 0` on error. |
| `os_close(fd: i64) -> i64` | Closes a descriptor/handle (`0` on success, `< 0` on error). |
| `os_mmap(len: i64) -> *u8` | Allocates `len` bytes of anonymous read-write virtual memory (`mmap` / `VirtualAlloc`). Returns `null` on failure. |
| `os_munmap(ptr: *u8, len: i64) -> i64` | Releases memory allocated by `os_mmap` (`munmap` / `VirtualFree`). |
| `os_exit(code: i64)` | Terminates the process immediately with `code`. |
| `os_clock_ns() -> i64` | Monotonic timestamp in nanoseconds (`clock_gettime` / `QueryPerformanceCounter`). |
| `os_sleep_ms(ms: i64)` | Sleeps the calling thread for `ms` milliseconds. |
| `os_rdtsc() -> u64` | Reads the hardware counter (`rdtsc` on x86-64, `CNTVCT_EL0` on AArch64). |
| `os_page_size() -> i64` | Returns the runtime OS page size (4 KB, 16 KB, or 64 KB), cached after the first call. |

Low-level untracked virtual-memory helpers (primarily used by `std.mem` / allocator internals; not tracked by `@alloc`/`@free`):
- `os_mprotect_none(ptr: *u8, len: i64) -> i64` / `os_mprotect_rw(ptr: *u8, len: i64) -> i64`: toggles page access between no-access (`PROT_NONE` / `PAGE_NOACCESS`) and read-write.
- `os_mmap_aligned(size: i64, align: i64, out_raw: **u8) -> *u8` / `os_munmap_aligned(base: *u8, size: i64, raw_base: *u8) -> i64`: power-of-two aligned anonymous mapping and release (preserves Windows `VirtualAlloc` reserve base in `out_raw`).
- `os_mremap(old_ptr: *u8, old_len: i64, new_len: i64) -> *u8`: Linux/Android `mremap(..., MREMAP_MAYMOVE)`; returns `null` on macOS/Windows or failure.

## `std.fs`

Cross-platform filesystem operations backed by direct kernel syscalls on Linux and Android (zero `libc` dependency), `libSystem.B.dylib` (`$INODE64` on `x86_64-macos`) on macOS, and `kernel32.dll` (`*A` ANSI APIs) on Windows.

### Constants and Types

- Seek origins: `FS_SEEK_SET = 0`, `FS_SEEK_CUR = 1`, `FS_SEEK_END = 2`
- Entry kinds (`i32`): `FS_KIND_UNKNOWN = 0`, `FS_KIND_FILE = 1`, `FS_KIND_DIR = 2`, `FS_KIND_SYMLINK = 3`, `FS_KIND_OTHER = 4`
- `struct FsStat`: `size: i64`, `mode: u32`, `kind: i32`, `mtime_ns: i64`, `atime_ns: i64`, `ctime_ns: i64`, `ino: u64`, `nlink: u64`
- `struct FsDirEntry`: `name: [260]u8`, `name_len: i64`, `kind: i32`, `ino: u64`
- `struct FsDir`: opaque directory stream handle (`*FsDir`), tracked as resource kind `"dir"` (`@acquire_res("dir", fail=null)` / `@use_res("dir")` / `@release_res("dir")`).

### Functions

| Signature | Behavior |
|---|---|
| `fs_stat(path: *const u8, out: *FsStat) -> i64` | Queries metadata following symlinks (`0` on success, `< 0` on error). |
| `fs_lstat(path: *const u8, out: *FsStat) -> i64` | Queries metadata without following the final symlink (`0` on success, `< 0` on error). |
| `fs_fstat(fd: i64, out: *FsStat) -> i64` | Queries metadata on an open `os_open` descriptor/handle (`@use_res("fd")`). |
| `fs_exists(path: *const u8) -> bool` | Returns `true` if `fs_stat` succeeds for `path`. |
| `fs_lseek(fd: i64, offset: i64, whence: i64) -> i64` | Repositions an open descriptor (`@use_res("fd")`); returns new byte offset or `< 0`. |
| `fs_fsync(fd: i64) -> i64` | Flushes modified file data/metadata to storage (`0` on success, `< 0` on error). |
| `fs_mkdir(path: *const u8, mode: i64) -> i64` | Creates a single directory (`mode` is ignored on Windows; `0` on success, `< 0` on error). |
| `fs_mkdir_p(path: *const u8, mode: i64) -> i64` | Creates `path` and missing parent directories; succeeds if `path` is already a directory, fails if it is a non-directory file. |
| `fs_rename(old_path: *const u8, new_path: *const u8) -> i64` | Renames/moves a file or directory, replacing an existing target file (`MOVEFILE_REPLACE_EXISTING` on Windows). |
| `fs_unlink(path: *const u8) -> i64` | Removes a file or symlink (`0` on success, `< 0` on error). |
| `fs_rmdir(path: *const u8) -> i64` | Removes an empty directory (`0` on success, `< 0` on error). |
| `fs_dir_open(path: *const u8) -> *FsDir` | Opens a directory for iteration (`@acquire_res("dir", fail=null)`). Pair with `defer fs_dir_close(dir)`. |
| `fs_dir_next(d: *FsDir, out: *FsDirEntry) -> bool` | Writes the next entry into `out` (automatically skipping `"."` and `".."`). Returns `false` at end-of-directory. |
| `fs_dir_close(d: *FsDir)` | Closes the directory handle (`@release_res("dir")`). |
| `fs_cwd(buf: []u8) -> i64` | Writes NUL-terminated current working directory into `buf`; returns byte length (excluding NUL) or `< 0`. |
| `fs_set_cwd(path: *const u8) -> i64` | Changes the process working directory (`0` on success, `< 0` on error). |
| `fs_exe_path(buf: []u8) -> i64` | Writes NUL-terminated path of the running executable into `buf` (`/proc/self/exe`, `_NSGetExecutablePath`, or `GetModuleFileNameA`). |
| `fs_exe_dir(buf: []u8) -> i64` | Writes NUL-terminated parent directory of the running executable into `buf`. |

## `std.dynlib`

Cross-platform dynamic library loader backed by `libc.so.6` (`dlopen`/`dlsym`/`dlclose`/`dladdr`) on Linux, `libdl.so` on Android, `libSystem.B.dylib` on macOS, and `kernel32.dll` (`LoadLibraryA`/`LoadLibraryExA`/`GetProcAddress`/`FreeLibrary`/`GetModuleHandle*`) on Windows.

### Constants

- `DYNLIB_LAZY = 1` (POSIX `RTLD_LAZY`, default when `flags == 0`), `DYNLIB_NOW = 2` (`RTLD_NOW`)
- `DYNLIB_LOCAL = 0` (`RTLD_LOCAL`), `DYNLIB_GLOBAL = 4` (`RTLD_GLOBAL`)
- `DYNLIB_SYSTEM_ONLY = 8` (Windows `LOAD_LIBRARY_SEARCH_SYSTEM32`; ignored on POSIX)

### Functions

| Signature | Behavior |
|---|---|
| `dynlib_open(path: *const u8, flags: i64) -> *void` | Opens a shared library (`@acquire_res("dynlib", fail=null)`). Pair with `defer dynlib_close(lib)`. |
| `dynlib_open_pinned(path: *const u8, flags: i64) -> *void` | Process-lifetime open without `"dynlib"` leak tracking (for libraries pinned until process exit, such as GPU drivers). |
| `dynlib_close_pinned(lib: *void) -> bool` | Unloads a handle returned by `dynlib_open_pinned`. |
| `dynlib_self() -> *void` | Returns a non-owning handle to the current executable/process (`dlopen(null, RTLD_LAZY)` or `GetModuleHandleA(null)`). Do not pass to `dynlib_close`. |
| `dynlib_sym(lib: *void, name: *const u8) -> *void` | Resolves a symbol address (`@use_res("dynlib")`) or returns `null`. Cast function pointers to `extern fn(...)` (not `fn(...)`) so `--memory=strict` CFI and foreign-buffer checks apply cleanly. |
| `dynlib_close(lib: *void) -> bool` | Releases an owned library handle (`@release_res("dynlib")`). |
| `dynlib_path_of_addr(addr: *const void, buf: []u8) -> i64` | Writes the NUL-terminated filesystem path of the module containing `addr` (`dladdr` / `GetModuleHandleExA` + `GetModuleFileNameA`). Returns length or `< 0`. |

**Verification boundary:** OS dynamic loaders (`dlopen` and `LoadLibrary`) reference-count repeated opens of the same library and return the same handle pointer. The runtime resource table tracks distinct handles without reference-counting duplicate opens; if your code intentionally opens the same library multiple times concurrently, use `dynlib_open_pinned` / `dynlib_close_pinned` or deduplicate handles.

## `std.env`

Cross-platform process environment variable access using explicit caller-owned buffers (no hidden heap allocations and no dangling pointers into mutated environment storage). Backed by `libc.so.6` (`getenv`/`setenv`/`unsetenv`) on Linux, Bionic `libc.so` on Android, `libSystem.B.dylib` on macOS, and `kernel32.dll` (`GetEnvironmentVariableA`/`SetEnvironmentVariableA`) on Windows. Programs that do not call `std.env` retain zero `libc` dependency on Linux.

| Signature | Behavior |
|---|---|
| `env_get(name: *const u8, buf: []u8) -> i64` | Copies the value of `name` into `buf` with a trailing NUL byte and returns its byte length (excluding NUL), or `-1` if unset/invalid. If `buf.len` is too small (including `0`), returns the exact required byte length (excluding NUL) so the caller can allocate `need + 1` bytes and retry. |
| `env_has(name: *const u8) -> bool` | Returns `true` if `name` is present in the environment (including when set to the empty string `""`). |
| `env_set(name: *const u8, val: *const u8) -> i64` | Sets or overwrites `name` (`0` on success, `< 0` if `name` is null, empty, or contains `'='`). |
| `env_unset(name: *const u8) -> i64` | Removes `name` (`0` on success, including when absent; `< 0` on invalid `name`). |

**Concurrency note:** On POSIX systems (Linux, Android, macOS), `setenv` and `unsetenv` are not thread-safe against concurrent `getenv` calls in other threads. Mutate the process environment during single-threaded initialization, or pass child overrides via `ProcOpts.env_overrides` in `std.process`.

## `std.process`

Cross-platform child process execution backed by direct kernel syscalls on Linux and Android (`clone` + `execve` + `wait4` + `pipe2` + `dup3`, zero `libc` dependency unless `std.env` was used), `posix_spawn`/`posix_spawnp` on macOS, and `CreateProcessA` + `CreatePipe` + `CommandLineToArgvW`-compliant argument quoting on Windows.

### Constants and Types

- Stdio modes (`i32`): `PROC_STDIO_INHERIT = 0`, `PROC_STDIO_NULL = 1`, `PROC_STDIO_PIPE = 2`, `PROC_STDIO_FD = 3`
- `struct ProcEnvPair`: `key: *const u8`, `val: *const u8` (set `val = null` to remove `key` when merging into the inherited environment)
- `struct ProcOpts`: `cwd: *const u8`, `env_overrides: []const ProcEnvPair`, `clear_env: bool`, `stdin_mode: i32`, `stdout_mode: i32`, `stderr_mode: i32`, `stdin_fd: i64`, `stdout_fd: i64`, `stderr_fd: i64` (zero-initialized `var opts: ProcOpts` inherits cwd, environment, and all three stdio streams)
- `struct ProcStatus`: `exited: bool`, `exit_code: i64`, `signal: i64`
- `struct Process`: opaque child process handle (`*Process`), tracked as resource kind `"process"` (`@acquire_res("process", fail=null)` / `@use_res("process")` / `@release_res("process")`).

### Functions

| Signature | Behavior |
|---|---|
| `proc_spawn(argv: []const *const u8, opts: *const ProcOpts) -> *Process` | Spawns a child process directly without a shell (`argv[0]` is resolved via `PATH` when it contains no path separator; `opts` may be `null`). Returns `null` on failure. Pair with `proc_wait` or `proc_close`. |
| `proc_pid(p: *const Process) -> i64` | Returns the child process ID (`@use_res("process")`). |
| `proc_write_stdin(p: *Process, buf: *const u8, len: i64) -> i64` | Writes up to `len` bytes to the child's stdin pipe (`PROC_STDIO_PIPE`). Returns bytes written or `< 0`. |
| `proc_read_stdout(p: *Process, buf: *u8, len: i64) -> i64` | Reads up to `len` bytes from the child's stdout pipe (`0` on EOF, `< 0` on error). |
| `proc_read_stderr(p: *Process, buf: *u8, len: i64) -> i64` | Reads up to `len` bytes from the child's stderr pipe (`0` on EOF, `< 0` on error). |
| `proc_close_stdin(p: *Process)` | Closes the parent write end of the child's stdin pipe to deliver EOF. |
| `proc_try_wait(p: *Process, out: *ProcStatus) -> i64` | Non-blocking poll: returns `0` if still running, `1` if exited (filling `out`), or `< 0` on error. Does not release `p`; still call `proc_wait` or `proc_close`. |
| `proc_kill(p: *Process) -> i64` | Forcefully terminates the child (`SIGKILL` on POSIX, `TerminateProcess(h, 137)` on Windows). |
| `proc_wait(p: *Process, out: *ProcStatus) -> i64` | Waits for child exit, fills `out`, closes any pipe handles, and releases `p` (`@release_res("process")`). |
| `proc_close(p: *Process)` | Detaches without waiting, closes pipe/OS handles, and releases `p` (`@release_res("process")`). |
| `proc_run(argv: []const *const u8, opts: *const ProcOpts, out: *ProcStatus) -> i64` | Convenience helper that spawns, waits, fills `out`, and releases the process (`0` on spawn+wait success, `< 0` on failure). |

## `std.io`

Unbuffered writing to `OS_STDOUT` and `OS_STDERR`. Strings are NUL-terminated `*const u8`. The printing functions do not report failed writes; use `io_write_all` for data that must arrive.

| Signature | Behavior |
|---|---|
| `io_write_all(fd: i64, ptr: *const u8, len: i64) -> @status(ok: 0) i64` | Loops `os_write` until all `len` bytes are written. Returns `0`, or a negative error (`-1` if `os_write` wrote nothing); some of the bytes may have been written then. Must be checked. |
| `io_print(s: *const u8)` | Writes `s` to stdout. |
| `io_println(s: *const u8)` | Writes `s` followed by `\n` to stdout. |
| `io_eprint(s: *const u8)` | Writes `s` to stderr. |
| `io_eprintln(s: *const u8)` | Writes `s` followed by `\n` to stderr. |
| `io_print_i64(v: i64)` | Writes signed decimal `v` to stdout (handles `i64` min safely). |
| `io_print_hex(v: u64)` | Writes 16-digit `0x`-prefixed lowercase hex to stdout. |
| `io_print_f64(v_in: f64, decimals: i64)` | Writes `v_in` to stdout with `decimals` truncated fractional digits. Prints `nan`, `inf`/`-inf`, and the exact integer digits of magnitudes >= 2^63. |

## `std.fmt`

Dynamic NUL-terminated string buffer and signed integer parser.

### `struct StrBuf`

Fields: `data: *u8`, `len: i64`, `cap: i64`.

| Signature | Behavior |
|---|---|
| `strbuf_init(sb: *StrBuf, initial_cap: i64)` | Allocates backing storage (minimum 32 bytes) and NUL-terminates it. |
| `strbuf_free(sb: *StrBuf)` | Frees backing storage and resets fields. |
| `strbuf_reserve(sb: *StrBuf, extra: i64)` | Grows capacity geometrically to fit at least `extra` additional bytes plus NUL (traps with allocation-size overflow in checked modes if the size overflows). |
| `strbuf_push_byte(sb: *StrBuf, b: u8)` | Appends one byte and preserves NUL termination. |
| `strbuf_push_cstr(sb: *StrBuf, s: *const u8)` | Appends a NUL-terminated string. |
| `strbuf_push_i64(sb: *StrBuf, v: i64)` | Formats and appends signed decimal `v`. |
| `strbuf_cstr(sb: *StrBuf) -> *u8` | Returns `sb.data` as a NUL-terminated `*u8`. |
| `fmt_parse_i64(s: *const u8, out: *i64) -> bool` | Parses optional sign and decimal digits into `out[0]`; returns `false` on invalid input. |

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

## `std.mem`

Thread-safe PageMap slab heap allocator with OS-TLS `ThreadHeap` owner-only reclamation (and 64-shard fallback for pre-MT/unattached threads): 33 headerless slab size classes up to 48 KB in checked modes (`64 KB` slabs for 16 B–16 KB, `256 KB` slabs for 20 KB–48 KB, direct `os_mmap` above 48 KB) and 22 inline-header size classes up to 32 KB in `--memory=off`. Also provides overflow-checked size arithmetic (`checked_mul_i64`, `checked_add_i64`), bump `Arena`, O(1) generational `Pool[T]`, and byte/string utilities.

### Heap Allocator

| Signature | Behavior |
|---|---|
| `heap_alloc(size: i64) -> @alloc("heap", size) *u8` | Allocates `size` bytes (traps with allocation-size overflow if `size < 0` or `size > 2^48` in checked modes; returns `null` under `--memory=off` or on OS allocation failure; sizes `< 16` round up to 16-byte class; unproven allocations are deterministically zeroed in `--memory=fast` and non-`uninit` checked modes). |
| `heap_alloc_zeroed(size: i64) -> @alloc("heap", size, zeroed) *u8` | Allocates `size` zero-initialized bytes (same size-overflow trap rules as `heap_alloc`; marked initialized for `--sanitize=uninit` / `--memory=strict` checks). |
| `heap_free(@free("heap") ptr: *u8)` | Frees a block from `heap_alloc`/`heap_alloc_zeroed`/`heap_realloc` (`null` is a no-op). Cross-thread frees are supported via owner-only slab reclamation. |
| `heap_realloc(ptr: *u8, new_size: i64) -> @realloc("heap", ptr, new_size) *u8` | Resizes `ptr` to `new_size` (traps on `new_size < 0` or `> 2^48` in checked modes; uses in-place/`mremap` fast paths in `off`/`fast` or when proven unaliased, and moves to a fresh block in `verified`/`strict`/`provenance`/`tsan`/`full`, copying `min(old_req, new_size)` bytes and freeing `ptr`). If `ptr == null`, acts as `heap_alloc`. |
| `mem_enable_mt()` | Enables allocator and runtime-verifier MT synchronization. Called automatically by `thread_spawn*` and pre-enabled in `--shared` libraries. Call once before external C/FFI threads invoke FicshScript code. |
| `mem_is_mt() -> bool` | Reports whether multithreaded mode is active (always `false` under `--single-threaded`). |
| `checked_mul_i64(a: i64, b: i64) -> i64` / `checked_add_i64(a: i64, b: i64) -> i64` | Non-negative overflow-checked size math (traps with allocation-size overflow in checked modes, or returns `-1` under `--memory=off`). |

### Bump Allocator (`struct Arena`)

Fields: `base: *u8`, `pos: i64`, `cap: i64`.

| Signature | Behavior |
|---|---|
| `arena_init(@region_init a: *Arena, cap: i64)` | Maps a backing buffer of `cap` bytes via `os_mmap` (traps with allocation-size overflow if `cap < 0` or `> 2^48` in checked modes). |
| `arena_destroy(@region_destroy a: *Arena)` | Unmaps the backing buffer and clears fields. |
| `arena_reset(@region_reset a: *Arena)` | Resets `pos = 0` in O(1) without releasing the buffer. |
| `arena_push(a: *Arena, size: i64, align: i64) -> @region_alloc(a, size) *u8` | Bumps `pos` to `align` and returns `size` bytes (traps on `size < 0` or `> 2^48` in checked modes; returns `null` if `align > 2^30` or out of space). |

### Generational Pool (`struct Pool[T]`, `struct Handle[T]`)

O(1) intrusive-freelist generational handle pool with parity generations (odd = live, even = dead) and fused metadata allocation.
`Handle[T]` fields: `idx: u32`, `gen: u32` (`gen == 0` indicates an invalid/full handle).
`Pool[T]` fields: `data: *T`, `gens: *u32`, `alive: *u8`, `cap: i64`, `count: i64`, `next_free: i64`, `bump: i64`, `free_head: i32`, `free_next: *i32`.

| Signature | Behavior |
|---|---|
| `pool_init[T](p: *Pool[T], cap: i64)` | Allocates a fixed-capacity pool of `cap` slots (traps with allocation-size overflow in checked modes if `cap < 0`, `cap > 2^31 - 1`, or backing byte size overflows; leaves `cap == 0` on `cap == 0` or allocation failure). |
| `pool_destroy[T](p: *Pool[T])` | Frees backing arrays and resets `cap`/`count`. |
| `pool_insert[T](p: *Pool[T], val: T) -> Handle[T]` | Inserts `val` into the first free slot; returns `{ idx: 0, gen: 0 }` if full. |
| `pool_get[T](p: *Pool[T], h: Handle[T]) -> *T` | Returns `*T` if `h` is live and matches the slot generation, else `null`. |
| `pool_remove[T](p: *Pool[T], h: Handle[T]) -> bool` | Marks the slot free and bumps its generation; returns `false` if stale. |

### Byte, String, and Hash Helpers

| Signature | Behavior |
|---|---|
| `mem_copy_bytes(dst: *u8, src: *const u8, len: i64)` | Copies `len` bytes using a SIMD/word fast path; **`dst` and `src` ranges must not overlap** (use `mem_move_bytes` for overlapping ranges). |
| `mem_move_bytes(dst: *u8, src: *const u8, len: i64)` | Overlap-safe copy of `len` bytes from `src` to `dst` (handles `dst < src`, `dst > src`, and disjoint ranges). |
| `mem_set_bytes(dst: *u8, val: u8, len: i64)` | Fills `len` bytes at `dst` with `val`. |
| `mem_cmp_bytes(a: *const u8, b: *const u8, len: i64) -> i64` | Unsigned lexicographical comparison (`< 0`, `0`, `> 0`). |
| `str_len(s: *const u8) -> i64` | Length of a NUL-terminated byte string. |
| `str_equal(a: *const u8, b: *const u8) -> bool` | Equality check for two NUL-terminated byte strings. |
| `hash_fnv1a(p: *const u8, len: i64) -> u64` | 64-bit FNV-1a hash over `[p .. p + len)`. |

## `std.collections`

Generic value containers backed by `std.mem`. Generic type parameters are inferred automatically at call sites (e.g. `vec_push(&v, 42)`); explicit `[T]` arguments remain accepted.

### Empty Containers and Allocation Failure

- **Failed `*_init` allocation (every mode, including `--memory=off`):** `vec_init`, `ring_init`, and `map_init` leave an empty container with `cap == 0` on OS allocation failure (note: in checked modes, overflowing `cap * sizeof(T)` or `cap_pow2 > 2^40` traps with allocation-size overflow, exit `134`, via `checked_mul_i64`; under `--memory=off`, those also leave `cap == 0`). Check `cap == 0` to detect failure. `vec_push` tries to grow such a `Vec` again. `ring_push`/`ring_pop` and `map_put`/`map_get` return `false` without touching memory. Calling the `*_free` function is still required and safe.
- **Fatal errors:** a `vec_push` that cannot grow the buffer (every mode) and `vec_pop` on an empty `Vec` (checked modes) print `ficsh runtime trap [std.collections]: <reason>` to stderr and exit with code `134`, the same status as runtime memory traps. They never return, so a failed check cannot fall through to an out-of-bounds read or write. The reasons are `vec_push: out of memory growing Vec` and `vec_pop on empty Vec`.

`--memory=off` has no `vec_pop` check, like every other runtime check in that mode: the caller must guarantee `v.len > 0`. Popping an empty `Vec` there sets `len` to `-1`, and the next `vec_push` writes `v.data[-1]`, in front of the buffer, where `--memory=off` keeps the allocator's inline block header. The out-of-memory abort is not a check on the caller's code: it replaces the old silent return when the allocator reports failure. It sits in the out-of-line growth path, so the `vec_push` fast path is unchanged.

### `struct Vec[T]`

Fields: `data: *T`, `len: i64`, `cap: i64`.

| Signature | Behavior |
|---|---|
| `vec_init[T](v: *Vec[T], initial_cap: i64)` | Allocates storage (minimum capacity 4). If the allocation fails, leaves an empty `Vec` with `data == null`, `cap == 0`. |
| `vec_free[T](v: *Vec[T])` | Frees `v.data` and resets fields. |
| `vec_push[T](v: *Vec[T], item: T)` | Appends `item`, doubling capacity when full. If growing fails, traps with `vec_push: out of memory growing Vec` (exit `134`). |
| `vec_pop[T](v: *Vec[T]) -> T` | Removes and returns the last element. Requires `v.len > 0`; on an empty `Vec` it traps with `vec_pop on empty Vec` (exit `134`) in checked modes. Under `--memory=off` an empty pop is undefined behavior. |
| `vec_slice[T](v: *Vec[T]) -> []T` | Returns a slice over `v.data[0..v.len]`. |

### `struct RingBuf[T]`

Fixed-capacity FIFO ring buffer. Fields: `data: *T`, `cap: i64`, `head: i64`, `tail: i64`, `len: i64`.

| Signature | Behavior |
|---|---|
| `ring_init[T](r: *RingBuf[T], cap: i64)` | Allocates a ring buffer (minimum capacity 4). If the allocation fails, leaves a zero-capacity ring (`data == null`, `cap == 0`) on which `ring_push` and `ring_pop` return `false`. |
| `ring_free[T](r: *RingBuf[T])` | Frees backing storage. |
| `ring_push[T](r: *RingBuf[T], item: T) -> bool` | Enqueues `item`; returns `false` if full. |
| `ring_pop[T](r: *RingBuf[T], out: *T) -> bool` | Dequeues oldest element into `out[0]`; returns `false` if empty. |

### `struct MapI64[V]`

Fixed-capacity open-addressed hash table mapping `i64` keys to `V` using 16-way SIMD control-byte group probing (SSE2 `pcmpeqb`+`pmovmskb` on x86-64; NEON `cmeq`+`shrn` on AArch64). `MapKV[V]` fields: `key: i64`, `val: V`. `MapI64[V]` fields: `kv: *MapKV[V]`, `used: *u8` (`0` = empty, `0x80 | h2` = occupied control tag), `cap: i64`, `len: i64`.

| Signature | Behavior |
|---|---|
| `map_init[V](m: *MapI64[V], cap_pow2: i64)` | Rounds capacity up to a power of two (minimum 16) and allocates arrays. If either array cannot be allocated, leaves a zero-capacity table (`cap == 0`) on which `map_put` and `map_get` return `false`; `map_free` releases whichever array was allocated. |
| `map_free[V](m: *MapI64[V])` | Frees internal arrays and resets fields. |
| `map_put[V](m: *MapI64[V], key: i64, val: V) -> bool` | Inserts or updates `key`; returns `false` if the table is full. |
| `map_get[V](m: *MapI64[V], key: i64, out: *V) -> bool` | Looks up `key` and writes to `out[0]`; returns `false` if missing. |

## `std.math`

Pure FicshScript math helpers, SIMD dot product, and 64-bit PRNG (no `libm` dependency).

Constants: `MATH_PI: f64`, `MATH_TAU: f64`, `MATH_HALF_PI: f64`, `MATH_INV_TAU: f64`.

| Signature | Behavior |
|---|---|
| `min_i64(a: i64, b: i64) -> i64` / `max_i64(a: i64, b: i64) -> i64` | Integer min/max. |
| `abs_i64(x: i64) -> i64`, `abs_f64(x: f64) -> f64`, `abs_f32(x: f32) -> f32` | Absolute value. |
| `clamp_f64(x: f64, lo: f64, hi: f64) -> f64`, `clamp_f32(x: f32, lo: f32, hi: f32) -> f32` | Clamps `x` to `[lo, hi]`. |
| `floor_f64(x: f64) -> f64` | Largest integral `f64` <= `x`. Returns `x` unchanged when `abs(x) >= 2^52`, `+/-inf` or NaN. |
| `sin_f64(x_in: f64) -> f64`, `cos_f64(x_in: f64) -> f64` | Range-reduced sine and cosine: 3-part Cody-Waite reduction (119-bit `pi/2`) + Estrin minimax polynomial for `abs(x) < 2^19`, and exact Payne-Hanek range reduction for `abs(x) >= 2^19`; NaN for `+/-inf` and NaN. |
| `dot_f32x4(a: f32x4, b: f32x4) -> f32` | 4-lane SIMD dot product (`f32x4.hadd(a * b)`). |
| `struct Rng64 { state: u64 }` | PRNG state struct. |
| `rng_init(r: *Rng64, seed: u64)` | Seeds xorshift64* (replaces seed `0` with a non-zero default). |
| `rng_next(r: *Rng64) -> u64` | Returns the next pseudo-random `u64`. |

## `std.sync`

Atomics, OS threads, locks, channels, thread pool, and `parallel_for` across Linux (`libc.so.6` pthreads + kernel futex), Android (`libc.so` pthreads + kernel futex), macOS 14.4+ (`libSystem.B.dylib` pthreads + `os_sync_wait_on_address`), and Windows (`kernel32.dll` `CreateThread` + `SRWLOCK` / `CONDITION_VARIABLE`). See [docs/concurrency.md](concurrency.md) for memory-model details.

### Hardware Fences and Spin Hint

- `sync_mfence()`, `sync_lfence()`, `sync_sfence()`, `sync_pause()` (thin wrappers over `@mfence()`, `@lfence()`, `@sfence()`, `@pause()`)

### Atomic Wrapper Types

`AtomicBool` (`abool_*`), `AtomicI32` (`ai32_*`), `AtomicU32` (`au32_*`), `AtomicI64` (`ai64_*`), `AtomicU64` (`au64_*`), and `AtomicPtr[T]` (`aptr_*`). Each provides:

- `<pfx>_load`, `<pfx>_load_relaxed`, `<pfx>_load_acquire`
- `<pfx>_store`, `<pfx>_store_relaxed`, `<pfx>_store_release`
- `<pfx>_xchg`, `<pfx>_cas` (takes `exp: *T`, updates `exp[0]` on failure)
- Integer types (`ai32`, `au32`, `ai64`, `au64`) also provide `<pfx>_fetch_add`, `<pfx>_fetch_add_relaxed`, `<pfx>_fetch_sub`, `<pfx>_fetch_and`, `<pfx>_fetch_or`, `<pfx>_fetch_xor`.

### OS Threads (`struct Thread { handle: u64, valid: bool }`)

| Signature | Behavior |
|---|---|
| `thread_spawn[T](work: fn(*T), ctx: *T) -> Thread` | Calls `mem_enable_mt()` and starts a native OS thread running `work(ctx)`. |
| `thread_spawn_raw(entry: fn(*void) -> *void, arg: *void) -> Thread` | Low-level untyped thread spawn. |
| `thread_valid(t: Thread) -> bool` | True if thread creation succeeded. |
| `thread_join(t: *Thread) -> bool` | Waits for thread exit and releases the handle. |
| `thread_detach(t: *Thread) -> bool` | Detaches the thread. |
| `thread_yield()` | Hints the OS scheduler to yield. |
| `thread_id() -> u64` | Caller's OS thread ID. |
| `cpu_count() -> i64` | Number of online logical CPUs. |

### Synchronization Primitives

`SpinLock`, `Mutex` (8-byte adaptive-spin futex / Windows `SRWLOCK`), `RWLock` (8-byte writer-preferring futex / Windows `SRWLOCK`), `CondVar`, and `Once` are ready to use when zero-initialized (including local `var m: Mutex` or zeroed globals). `Semaphore` and `Barrier` require `sem_init` / `barrier_init`.

| Type | Functions |
|---|---|
| `SpinLock` | `spin_lock(s)`, `spin_try_lock(s) -> bool`, `spin_unlock(s)` |
| `Mutex` | `mutex_lock(m)`, `mutex_try_lock(m) -> bool`, `mutex_unlock(m)` |
| `RWLock` | `rwlock_rdlock(rw)`, `rwlock_try_rdlock(rw) -> bool`, `rwlock_rdunlock(rw)`, `rwlock_wrlock(rw)`, `rwlock_try_wrlock(rw) -> bool`, `rwlock_wrunlock(rw)` |
| `CondVar` | `cond_wait(cv, m)`, `cond_notify_one(cv)`, `cond_notify_all(cv)` |
| `Semaphore` | `sem_init(s, initial)`, `sem_wait(s)`, `sem_try_wait(s) -> bool`, `sem_post(s)`, `sem_post_n(s, n)` |
| `Barrier` | `barrier_init(b, count)`, `barrier_wait(b) -> bool` (`true` for one thread per generation) |
| `Once` | `once_run(o, f: fn())` |

### Bounded Generic `Channel[T]`

Cache-line-aligned (`@align(64)`) adaptive spin-mutex bounded ring-buffer channel with exact capacity `cap >= 1` in a single contiguous `buf: *T` and no per-message allocations.

| Signature | Behavior |
|---|---|
| `chan_init[T](ch: *Channel[T], cap: i64) -> bool` | Allocates ring buffer of `cap` elements (`1 <= cap <= 1073741824`; traps with allocation-size overflow in checked modes if `cap * sizeof(T)` overflows; returns `false` on invalid `ch`/`cap` or allocation failure). |
| `chan_free[T](ch: *Channel[T])` | Frees buffer after all threads are done with the channel. |
| `chan_close[T](ch: *Channel[T])` | Marks closed and wakes all waiting senders and receivers. |
| `chan_send[T](ch: *Channel[T], val: T) -> bool` | Blocking send; returns `false` if closed. |
| `chan_try_send[T](ch: *Channel[T], val: T) -> bool` | Non-blocking send; returns `false` if full or closed. |
| `chan_recv[T](ch: *Channel[T], out: *T) -> bool` | Blocking receive; drains buffered items, then returns `false` when closed and empty. |
| `chan_try_recv[T](ch: *Channel[T], out: *T) -> bool` | Non-blocking receive. |
| `chan_len[T](ch: *Channel[T]) -> i64` | Returns the number of buffered items (exact when quiescent; approximate under concurrency). |

### `ThreadPool` and `parallel_for`

| Signature | Behavior |
|---|---|
| `tpool_init(tp: *ThreadPool, num_workers: i64, queue_cap: i64) -> bool` | Starts `num_workers` threads (defaults to `cpu_count()` if `<= 0`) with at least 16 queue slots. Each buffer must fit within `HEAP_MAX_ALLOC` bytes. Oversized requests trap with size overflow in checked modes and return `false` with memory checks off. Returns `false` on a null pool, allocation failure or partial spawn failure, releasing any acquired resources. |
| `tpool_submit(tp: *ThreadPool, func: fn(*void), arg: *void) -> bool` | Blocking task submission. |
| `tpool_try_submit(tp: *ThreadPool, func: fn(*void), arg: *void) -> bool` | Non-blocking task submission. |
| `tpool_wait_idle(tp: *ThreadPool)` | Waits until queue is empty and all active tasks finish. |
| `tpool_destroy(tp: *ThreadPool)` | Signals shutdown, joins workers, and frees storage. |
| `parallel_for(tp: *ThreadPool, count: i64, chunk: i64, work: fn(i64, i64, *void), ctx: *void)` | Splits `[0..count)` into chunks (`chunk <= 0` picks a default) claimed atomically by workers and the calling thread. |

## `std.net`

IPv4 TCP sockets backed by direct syscalls on Linux, `libc.so` on Android (so Bionic/netd VPN hooks run), `libSystem.B.dylib` on macOS, and `ws2_32.dll` on Windows. `SockAddrIn` uses Darwin's `(sin_len: u8, sin_family: u8, ...)` layout on macOS and standard `(sin_family: u16, ...)` elsewhere.

Constants: `AF_INET = 2`, `SOCK_STREAM = 1`, `SOCK_DGRAM = 2`, `SOL_SOCKET` (`0xFFFF` on macOS, `1` elsewhere), `SO_REUSEADDR` (`4` on macOS, `2` elsewhere).

| Signature | Behavior |
|---|---|
| `net_init()` | Calls `WSAStartup(0x0202)` on Windows; no-op on POSIX targets. |
| `net_htons(v: u16) -> u16` | Host-to-network 16-bit byte swap. |
| `net_ipv4(a: u8, b: u8, c: u8, d: u8) -> u32` | Packs 4 octets into network byte order (e.g. `net_ipv4(127, 0, 0, 1)`). |
| `net_make_addr(ip: u32, port: u16) -> SockAddrIn` | Constructs an IPv4 `SockAddrIn`. |
| `net_tcp_socket() -> i64` | Creates an `AF_INET`/`SOCK_STREAM` socket (`< 0` on error). |
| `net_tcp_listen(ip: u32, port: u16, backlog: i64) -> i64` | Creates, enables `SO_REUSEADDR` (POSIX), binds, and listens. |
| `net_tcp_accept(listen_fd: i64) -> i64` | Accepts an incoming connection. |
| `net_tcp_connect(ip: u32, port: u16) -> i64` | Connects to `ip:port`. |
| `net_send(fd: i64, buf: *const u8, len: i64) -> i64` | Sends up to `len` bytes. |
| `net_recv(fd: i64, buf: *u8, len: i64) -> i64` | Receives up to `len` bytes. |
| `net_close(fd: i64)` | Closes a socket. |

## `std.result`

| Declaration | Use |
|---|---|
| `enum Res[T, E] { Ok(T), Err(E) }` | Return type of a function that yields a `T` or explains with an `E` why it could not |

```ficsh
import std.result

fn half(x: i64) -> Res[i64, i32] {
    if x % 2 != 0 { return Res.Err(7) }
    return Res.Ok(x / 2)
}

fn quarter(x: i64) -> Res[i64, i32] {
    let h = try half(x)         // returns the Err to the caller of quarter
    return half(h)
}
```

Read a result with `match`, or pass its error on with [`try`](spec.md#error-results-and-try). Dropping one is a compile error. With an `enum` of your own as `E`, `match` checks that every error is handled. The module has no code, so importing it adds nothing to a program.

The other `std` modules do not use `Res`: they wrap system calls and return their codes.

## `std.testing`

Minimal assertion helpers used across FicshScript's test suites.

| Signature | Behavior |
|---|---|
| `test_expect(cond: bool, name: *const u8)` | Records pass or prints `  [FAIL] <name>` to stderr and increments fail count. |
| `test_eq_i64(got: i64, want: i64, name: *const u8)` | Asserts `got == want`. |
| `test_near_f64(got: f64, want: f64, eps: f64, name: *const u8)` | Asserts `abs_f64(got - want) <= eps`. |
| `test_finish() -> i64` | Prints pass/fail totals to stdout and returns `0` if 0 failures, else `1`. |

## `std.gfx`

Import [`std.gfx`](../std/gfx.fsc) and `std.gpu` together. See the
[Vulkan guide](vulkan_graphics.md) for complete examples and formats.
These operations use the same `GpuDevice` and `u64` tickets as compute.

| Operation | Contract |
|---|---|
| `gfx_init(index)`, `gfx_init_ex(&desc)`, `gfx_init_kind(index, kind)`, `gfx_init_drm(node)`, `gfx_init_window(...)`, `gfx_init_window_ex(&desc, ...)` | Open an offscreen or window graphics device. `gfx_init_ex`, `gfx_init_kind` (`GFX_DEVICE_AUTO` / `GFX_DEVICE_HARDWARE` / `GFX_DEVICE_SOFTWARE`), and `gfx_init_drm` (Linux DRM render node matching) select adapters explicitly without reading `FICSH_GPU_BACKEND`. Check `gpu_is_valid` and release with `gpu_shutdown`. |
| `gfx_caps`, `gfx_limits`, `gfx_image_supported`, `gfx_set_staging_cap` | Inspect enabled `GPU_CAP_HI_*` bits, query `GfxLimits` (`max_image_2d`, `device_mem_bytes`, slab/dedicated memory accounting, software flag, DRM IDs, adapter name), check image support, or tune the per-recording staging cap (default 256 MiB). |
| `gfx_image_create`, `gfx_image_create_swizzle`, `gfx_swizzle`, `gfx_attachment_array`, `gfx_texture_create`, `gfx_texture_shape`, `gfx_sampler_create`, `gfx_query_create`, `gfx_pipeline_create` | Return a status and write a device-owned `GfxHandle`. Supports `GFX_R8` (1-byte), color/depth/compressed formats, and sampled component swizzles (`GFX_SWIZZLE_*`). Device images ≤ 4 MiB sub-allocate from coalescing slabs. Release immediately with `gfx_destroy` or without draining the queue via `gfx_destroy_deferred`. |
| `gfx_begin`, `gfx_begin_compute`, `gfx_cancel`, `gfx_submit`, `gfx_submit_fence_fd` | Start, abandon or submit a `GfxCmd`. The command stays at the same address while recording. Large uploads overflow into temporary staging chunks up to `staging_cap`. `gfx_submit_fence_fd` (Linux) also exports a `SYNC_FD`. |
| `gfx_bind_pipeline`, `@gfx_args`, `gfx_bind_image`, `gfx_bind_sampler`, `gfx_bind_indexed_image`, `gfx_bind_heap`, `gfx_dispatch` | Bind a compute pipeline and its resources to dispatch outside passes. Prepare graphics images before beginning a pass. |
| `gfx_begin_pass`, `gfx_viewport`, `gfx_scissor`, `gfx_set_raster`, `gfx_end_pass` | Begin with a `GfxPass` (with optional partial `render_area: VkRect2D`), optionally restrict the viewport and scissor, then end rendering. |
| `gfx_bind_vertices`, `gfx_bind_vertex_stream`, `gfx_bind_indices`, `gfx_draw`, `gfx_draw_indexed`, `gfx_draw_indirect`, `gfx_draw_indirect_count`, `gfx_draw_mesh`, `gfx_draw_mesh_indirect` | Draw inside a compatible pass after binding the graphics pipeline and its arguments. |
| `gfx_triangles`, `gfx_aabbs`, `gfx_instance`, `gfx_instances` | Build or refit geometry and scenes. See [ray tracing](vulkan_graphics.md#ray-tracing) for transform, index and lifetime requirements. |
| `gfx_bind_scene`, `gfx_trace` | Bind the top-level structure for a ray query or a ray pipeline. Trace outside rendering. |
| `gfx_upload`, `gfx_upload_level`, `gfx_upload_rect`, `gfx_clear_color`, `gfx_copy_image`, `gfx_copy_rect`, `gfx_blit_rect`, `gfx_generate_mips`, `gfx_read`, `gfx_read_level`, `gfx_read_pitched`, `gfx_read_rect`, `gfx_record_read_rect`, `gfx_readback_copy`, `gfx_read_rects` | Record sub-rectangle uploads, clears, copies (including non-overlapping self-copy), nearest/linear blits, mip generation and batched readbacks outside passes; synchronous helpers take the device. |
| `gfx_dmabuf_modifiers`, `gfx_image_import_dmabuf`, `gfx_acquire_external`, `gfx_release_external`, `gfx_wait_sync_fd`, `gfx_timeline_create`, `gfx_timeline_import_fd`, `gfx_wait_timeline`, `gfx_signal_timeline`, `gfx_timeline_value`, `gfx_timeline_signal_host` | Linux DRM modifier discovery, 1–4 plane DMA-BUF import (dups FDs), external queue-family ownership barriers, incoming `SYNC_FD` waits, and external `OPAQUE_FD` timeline semaphores. Return `GPU_ERR_UNSUPPORTED` on non-Linux targets. |
| `gfx_query_reset`, `gfx_query_begin`, `gfx_query_end`, `gfx_query_result` | Get visibility or elapsed GPU nanoseconds. |
| `gfx_resize`, `gfx_acquire`, `gfx_present` | Recreate the swapchain, borrow an image, then submit and present. Handle size changes and surface loss as described in [presentation](vulkan_graphics.md#present-to-a-window). |

## `std.gpu`

`import std.gpu` in the host file that launches kernels. See the [complete example](gpu.md#2-quick-start) and [target and driver selection](gpu.md#5-targets-and-runtime-selection). The runtime loads Vulkan, ROCr or CUDA via the system loader (`libc.so.6` on Linux, `kernel32.dll` on Windows, `libSystem.B.dylib` on macOS, `libdl.so` on Android). The compiler generates the device code.

### Status codes

| `i64` status | Meaning |
|---|---|
| `GPU_OK` (0) | Success; for async submission this means accepted, not finished |
| `GPU_PENDING` (1) | `gpu_poll` has not observed completion |
| `GPU_ERR_INIT` (−1) | Invalid device or queue state |
| `GPU_ERR_ALLOC` (−2) | Resource allocation failure, including staging storage |
| `GPU_ERR_LAUNCH` (−3) | Launch, wait or ticket failure, including timeout |
| `GPU_ERR_UNSUPPORTED` (−4) | No compatible image or required capability, or GPU code disabled |
| `GPU_ERR_COPY` (−5) | Invalid transfer or copy failure |
| `GPU_ERR_CONFIG` (−6) | Inconsistent or excessive workgroup, grid or resource request |
| `GPU_ERR_DEVICE_LOST` (−8) | Vulkan device lost (`VK_ERROR_DEVICE_LOST`, same value as `GFX_DEVICE_LOST`); reopen the device |

Allocation and initialization return handles, not status codes. A [reported device trap](gpu.md#7-safety-and-debugging) exits 134 instead of returning a status.

### Devices and capabilities

| Signature | Behavior |
|---|---|
| `gpu_device_count() -> i64` | Counts candidates in the same discovery order as `gpu_init`. Complete PCI identities are counted once. Zero with `--gpu=off`. |
| `gpu_init(dev_idx: i64) -> GpuDevice` | Opens a zero-based ordinal. Negative or out-of-range index, open failure or `--gpu=off` returns an invalid handle. |
| `gpu_is_valid(dev: *const GpuDevice) -> bool` | Check before using a device. |
| `gpu_backend_name(dev: *const GpuDevice) -> *const u8` | `"amd"`, `"nvidia"`, `"vulkan"`, `"lavapipe"` or `"none"`. Both PTX and SASS report `"nvidia"`. |
| `gpu_device_caps(dev: *GpuDevice, out: *GpuDeviceCaps) -> i64` | Fills `out` on success. An invalid device or null output gives `GPU_ERR_INIT`. |
| `gpu_shutdown(dev: *GpuDevice)` | Drains work and releases the device and its queues. On failure to finish, reports the error and retains the resources. |

`GpuDeviceCaps` reports what the runtime knows about an opened device. A zero or empty field may mean the backend has no value to report.

| Fields | Types and interpretation |
|---|---|
| `backend`, `api_major`, `api_minor` | `i32`; `GPU_BACKEND_VULKAN`, `GPU_BACKEND_AMD` or `GPU_BACKEND_NVIDIA` and backend version (CUDA driver version, not SM) |
| `sg_size`, `min_sg_size`, `max_sg_size` | `i32`; default and supported subgroup sizes. Query the actual kernel size with `@subgroup_size()`. |
| `compute_units`, `max_wg_invocations`, `max_wg_x`, `max_wg_y`, `max_wg_z`, `lds_bytes`, `clock_mhz` | `i32`; compute units, group limits, shared capacity and clock |
| `mem_bytes`, `arch`, `name` | `u64`, `[32]u8`, `[64]u8` |
| `cap_lo`, `cap_hi` | `u64` bitsets; test a mask with `(caps.cap_lo & GPU_CAP_LO_ATOMIC_I64_GLOBAL) != 0u64` |

Capability masks are declared in [`std/gpu.fsc`](../std/gpu.fsc). Important groups:

- `GPU_CAP_LO_` arithmetic: `F64`, `F16`, `BF16`, `I64`, `I16`, `I8`, `INT_DOT_4X8`, `FMA_F32`, `FMA_F64`.
- `GPU_CAP_LO_` storage: `BDA_64`, `STORAGE_BUFFER_SC`, `SCALAR_BLOCK_LAYOUT`, `STORAGE_8BIT`, `STORAGE_16BIT`, `PUSH_CONST_8BIT`, `PUSH_CONST_16BIT`, `VULKAN_MEM_MODEL`, `VMM_DEVICE_SCOPE`, `WG_EXPLICIT_LAYOUT`, `ATOMIC_I64_GLOBAL`, `ATOMIC_I64_SHARED`. Vulkan shared 64-bit atomics require both `ATOMIC_I64_SHARED` and `WG_EXPLICIT_LAYOUT`.
- `GPU_CAP_LO_` lanes: `WAVE32`, `WAVE64`, `MAXIMAL_RECONVERGENCE` and `SUBGROUP_` flags for `BASIC`, `VOTE`, `ARITH`, `BALLOT`, `SHUFFLE`, `SHUFFLE_REL`, `QUAD`, `ROTATE`, `EXT_TYPES`, `SIZE_CTRL`.
- `GPU_CAP_HI_` matrices, runtime and graphics interop: `COOP_MATRIX_KHR`, `AMD_WMMA_GFX11`, `AMD_WMMA_GFX12`, `AMD_MFMA_CDNA`, `NV_HMMA_SM75`, `NV_HMMA_SM80`, `FLOAT_CONTROLS1`, `FLOAT_CONTROLS2`, `EXPECT_ASSUME`, `RT_TIMELINE_SEM`, `RT_SYNC2`, `RT_PUSH_DESC`, `RT_ROBUSTNESS2`, `GFX_DRM_NODE`, `GFX_DMABUF`, `GFX_DRM_MODIFIER`, `GFX_SYNC_FD`, `GFX_EXTERNAL_TIMELINE`.

### Buffers and views

Treat `GpuDevice`, `GpuQueue` and `GpuBuf[T]` as handles. Copying a handle does not transfer or duplicate ownership. The auditor tracks `gpu_device` and `gpu_buffer` independently, including when one call uses a device and acquires or releases a buffer. Use `defer gpu_shutdown(&dev)` after successful initialization and `defer gpu_free(&dev, &buf)` immediately after allocation. Register waits **after** those defers so waits run first.

| Signature | Behavior |
|---|---|
| `gpu_alloc[T](dev: *GpuDevice, count: i64) -> GpuBuf[T]` | Allocates `count` elements. Check `buf.count`; zero means failure, including nonpositive count. `buf.byte_len` is the logical byte size. Initialize contents before reading. |
| `gpu_free[T](dev: *GpuDevice, buf: *GpuBuf[T])` | Use the owning device. Empty buffers are harmless. Successful release clears the handle. Finish all outstanding uses first. |
| `gpu_slice[T](buf: *GpuBuf[T]) -> []global T` | Mutable view of all elements |
| `gpu_const_slice[T](buf: *const GpuBuf[T]) -> []const global T` | Read-only view |
| `gpu_ptr[T](buf: *GpuBuf[T]) -> *global T` | Mutable device pointer |
| `gpu_const_ptr[T](buf: *const GpuBuf[T]) -> *const global T` | Read-only device pointer |
| `gpu_upload[T](q: *GpuQueue, dst: *GpuBuf[T], src: []const T) -> i64` | Copies `src.len` elements to the start of `dst` and waits. |
| `gpu_download[T](q: *GpuQueue, dst: []T, src: *const GpuBuf[T]) -> i64` | Copies the first `dst.len` elements of `src` to `dst` and waits. |

Views borrow storage; a host read or write through a device view is a compile error. Synchronous transfers reject a buffer belonging to another device or a host slice longer than the buffer. Asynchronous copies below take **bytes** instead.

### Queues, launches and tickets

`Dim3` has `x`, `y`, `z` fields of type `u32`. `GpuLaunchCfg` contains `grid: Dim3` (groups), `workgroup: Dim3` (items per group), `shared_bytes: u32` (extra dynamic shared bytes on native backends; use zero for static `@shared` arrays). Grid zeros become ones. Workgroup zeros inherit fixed kernel dimensions or the corresponding defaults `[64, 1, 1]`; nonzero components must match any fixed size.

| Signature | Behavior |
|---|---|
| `gpu_queue(dev: *GpuDevice) -> GpuQueue` | Gets the default device-owned queue. |
| `gpu_queue_create(dev: *GpuDevice) -> GpuQueue` | Creates another device-owned queue; check `q.state != null`. Up to eight queues including the default. |
| `@gpu_launch(&q, cfg, kernel, args...) -> i64` | Host intrinsic. Drains prior work on `q`, submits and waits. |
| `@gpu_launch_async(&q, &ticket, cfg, kernel, args...) -> i64` | Host intrinsic. Pass a mutable `u64`; zero on submission failure. |
| `gpu_upload_async[T](dev: *GpuDevice, dst: *GpuBuf[T], src: *const u8, nbytes: i64, out_ticket: *u64) -> i64` | Default-queue upload; snapshots the source. |
| `gpu_download_async[T](dev: *GpuDevice, dst: *u8, src: *const GpuBuf[T], nbytes: i64, out_ticket: *u64) -> i64` | Default-queue download; keep `dst` valid until observed. |
| `gpu_queue_upload_async[T](q: *GpuQueue, dst: *GpuBuf[T], src: *const u8, nbytes: i64, out_ticket: *u64) -> i64` | Upload on `q`. |
| `gpu_queue_download_async[T](q: *GpuQueue, dst: *u8, src: *const GpuBuf[T], nbytes: i64, out_ticket: *u64) -> i64` | Download on `q`. |
| `gpu_poll(dev: *GpuDevice, ticket: u64) -> i64` | Observe without blocking: pending, complete or error (`GPU_ERR_DEVICE_LOST` on device loss). |
| `gpu_wait(dev: *GpuDevice, ticket: u64) -> i64` | Wait through the issuing queue's ticket (15-second budget per pending submission). Ticket zero and previously observed tickets return `GPU_OK` on a valid device. |
| `gpu_wait_timeout(dev: *GpuDevice, ticket: u64, timeout_ns: u64) -> i64` | Wait up to `timeout_ns` nanoseconds, returning `GPU_OK`, `GPU_PENDING`, `GPU_ERR_DEVICE_LOST` or another error without blocking watchdog/stop loops. |
| `gpu_queue_wait(q: *GpuQueue, ticket: u64) -> i64` | Host wait for a ticket on this device, including one from another queue, before further work on `q`. |
| `gpu_sync(q: *GpuQueue) -> i64` | Wait for work on this queue only. |
| `gpu_batch_begin(q: *GpuQueue) -> i64` | Vulkan: collect the following asynchronous launches on `q` into one submission. No effect on other backends. |
| `gpu_batch_end(q: *GpuQueue, out_ticket: *u64) -> i64` | Submit the open batch and return its ticket. |
| `gpu_batch_unordered_begin(q: *GpuQueue) -> i64` | Launches up to the matching end may overlap inside an open batch. |
| `gpu_batch_unordered_end(q: *GpuQueue) -> i64` | Order later launches after the group. |

Use a single host submitter. Queues share 32 in-flight slots and submission may wait for space. Pass a non-null ticket pointer and a byte count within the buffer. A zero-byte async copy needs no wait and leaves ticket zero. A pending download cannot be read or released. Waits have a 15-second budget per pending submission. An error or timeout does not imply cancellation. Traps are delivered at the first covering observation, before covered downloads are published. See [async lifetimes and timeout handling](gpu.md#4-queues-and-asynchronous-work).

CUDA errors name the failing driver call and image, including errors observed at completion. If both native loading and PTX fallback fail, read the native error first. With `FICSH_GPU_DEBUG=1`, a successful fallback is reported after PTX function lookup succeeds. A launch failure does not trigger a second launch.

### Ballot helpers

`@subgroup_ballot(predicate)` produces a `u64`. `gpu_ballot_count(mask: u64) -> u32` counts set bits; `gpu_ballot_rank(mask: u64, lane: u32) -> u32` counts bits strictly below `lane`. `gpu_ballot_first(mask: u64) -> u32` and `gpu_ballot_last(mask: u64) -> u32` return the lowest/highest set index, or 64 for an empty mask. `gpu_ballot_has(mask: u64, lane: u32) -> bool` returns false for lanes ≥64.
