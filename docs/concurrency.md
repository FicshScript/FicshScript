# FicshScript Concurrency & Multithreading Specification (26.1.3.1)

FicshScript exposes native OS threads, hardware atomics, and explicit synchronization primitives without a mandatory green-thread scheduler, garbage collector, borrow checker, or hidden background threads.

## 1. Memory Model and Data Races

### Conflicting Accesses

- Two memory accesses conflict if they touch overlapping bytes from different threads and at least one is a write.
- A data race occurs when two conflicting accesses are not both atomic and are not ordered by happens-before.
- Data races are undefined behavior (matching C11/C++11). Raw pointers (`*T`, `*const T`, `*noalias T`) remain unrestricted; thread ordering is established through atomics and synchronization primitives.
- Conflicting atomic accesses to the same naturally aligned address are race-free and follow the ordering rules in Section 2.

### Happens-Before Guarantees

Operation A happens-before B if A is sequenced before B on the same thread, if A synchronizes-with B across threads, or by transitivity:

1. Thread spawn: writes before `thread_spawn` / `thread_spawn_raw` happen-before the entry of the new thread (including publication of allocator multithreaded mode).
2. Thread join: the final instruction of a thread happens-before `thread_join` returns `true`.
3. Release-acquire: an atomic store or RMW with `release`, `acq_rel`, or `seq_cst` synchronizes-with an atomic load or RMW with `acquire`, `acq_rel`, or `seq_cst` that reads that value (or a value in its release sequence).
4. Sequential consistency (`seq_cst`): all `seq_cst` operations and fences form a single global total order consistent with happens-before.
5. Fences: a `release` (or `acq_rel`/`seq_cst`) fence before an atomic store synchronizes-with an `acquire` (or `acq_rel`/`seq_cst`) load or fence observing that store; a `release` store synchronizes-with a `relaxed` load followed by an `acquire` (or `acq_rel`/`seq_cst`) fence.
6. Standard library primitives:
   - `SpinLock`, `Mutex`, `RWLock` unlock happens-before the next lock.
   - `Semaphore` post happens-before the matching wait return.
   - `Once` callback completion happens-before every `once_run` return.
   - `Barrier` arrival of all N participants happens-before any participant leaves that generation.
   - `Channel[T]` `chan_send` happens-before the matching `chan_recv`.
   - `ThreadPool` `tpool_submit` happens-before task execution; task completion happens-before `tpool_wait_idle` / `tpool_destroy` returns.
   - `parallel_for` call entry happens-before every worker chunk; all chunks happen-before `parallel_for` returns.

## 2. Atomic Intrinsics and Memory Orderings

### Ordering Constants

Defined in `std/sync.fsc` and accepted as compile-time integer constants (`0..4`) by atomic intrinsics:

```ficsh
const ORDER_RELAXED = 0  // Atomicity only
const ORDER_ACQUIRE = 1  // Prevents later memory ops moving before this op
const ORDER_RELEASE = 2  // Prevents earlier memory ops moving after this op
const ORDER_ACQ_REL = 3  // Acquire + release (RMW and fences)
const ORDER_SEQ_CST = 4  // Sequential consistency (default for shorthand intrinsics)
```

### Supported Types and Alignment

- Widths: naturally aligned 8-bit (`i8`, `u8`, `bool`), 16-bit (`i16`, `u16`), 32-bit (`i32`, `u32`), 64-bit (`i64`, `u64`, `isize`, `usize`), and 64-bit pointers (`*T`, `*const T`, `*void`).
- Targets must be naturally aligned (`alignof(T)`). Unaligned atomics are undefined behavior.
- `atomic_load`, `atomic_store`, `atomic_xchg`, `atomic_cas`, and `atomic_cas_val` accept `**T` directly and preserve `*T` types. `atomic_fetch_add/sub/and/or/xor` apply to integer and `bool` types (not pointers).

### Valid Ordering Combinations

Ordering arguments must be compile-time integer constants. Invalid orderings are compile errors:

| Intrinsic | Valid Orderings | Default (shorthand) |
|---|---|---|
| `atomic_load` / `atomic_load_ord` | `RELAXED`, `ACQUIRE`, `SEQ_CST` | `SEQ_CST` |
| `atomic_store` / `atomic_store_ord` | `RELAXED`, `RELEASE`, `SEQ_CST` | `SEQ_CST` |
| `atomic_xchg` / `atomic_xchg_ord` | `RELAXED`, `ACQUIRE`, `RELEASE`, `ACQ_REL`, `SEQ_CST` | `SEQ_CST` |
| `atomic_fetch_add/sub/and/or/xor` (`_ord`) | `RELAXED`, `ACQUIRE`, `RELEASE`, `ACQ_REL`, `SEQ_CST` | `SEQ_CST` |
| `atomic_cas` / `atomic_cas_val` (`_ord`) | `succ`: any of 0..4; `fail`: `RELAXED`, `ACQUIRE`, or `SEQ_CST`, with `fail <= succ` (`succ == RELEASE` requires `fail == RELAXED`; `succ == ACQ_REL` rejects `fail == SEQ_CST`) | `SEQ_CST`, `SEQ_CST` |
| `atomic_fence` / `atomic_fence_ord` | `ACQUIRE`, `RELEASE`, `ACQ_REL`, `SEQ_CST` | `SEQ_CST` |

### Compare-Exchange Semantics

Both CAS intrinsics are strong (no spurious failures):

- `atomic_cas(ptr: *T, expected: *T, desired: T) -> bool` (and `atomic_cas_ord(..., succ, fail)`): compares `*ptr == *expected`. On match, writes `desired` to `*ptr` (`succ`) and returns `true`. On mismatch, writes the observed value into `*expected` (`fail`) and returns `false`.
- `atomic_cas_val(ptr: *T, expected: T, desired: T) -> T` (and `atomic_cas_val_ord(..., succ, fail)`): compares `*ptr == expected`, writes `desired` if equal, and always returns the previous value read from `*ptr`.

## 3. Atomic IR and Backend Lowering

### IR Opcodes (`compiler/ir.fsc`)

All atomics lower into architecture-independent IR instructions carrying element `tid` and ordering metadata:
- `AtomicLoad` (`dst = load(a)`, `imm = ord`)
- `AtomicStore` (`store(a, b)`, `imm = ord`)
- `AtomicXchg` (`dst = xchg(a, b)`, `imm = ord`)
- `AtomicCas` (`dst = old_val`, `a = ptr`, `b = expected`, `aux = desired`, `imm = succ | (fail << 4)`)
- `AtomicFetchAdd`, `AtomicFetchSub`, `AtomicFetchAnd`, `AtomicFetchOr`, `AtomicFetchXor` (`dst = old_val`, `a = ptr`, `b = operand`, `imm = ord`)
- `AtomicFence` (`imm = ord`)

### Optimizer Rules (`compiler/ir_opt.fsc`)

- Atomic operations are observable memory effects: never dropped by DCE, never deduplicated by CSE, never hoisted by LICM, and loops containing atomics are skipped by auto-vectorization and speculative unrolling.
- CSE and memory-check combining reset across acquiring, releasing, `seq_cst`, RMW, and fence instructions.
- Pure arithmetic on unrelated registers is not blocked by `relaxed` atomics.

### Target Lowering

| IR Op + Ordering | x86-64 (`baseline` TSO) | AArch64 (`--cpu=baseline`, ARMv8.0-A) | AArch64 (`--cpu=lse` / `apple-m1`) |
|---|---|---|---|
| `AtomicLoad(relaxed)` | Aligned `mov` (8/16/32/64-bit) | `ldrb`/`ldrh`/`ldr` | `ldrb`/`ldrh`/`ldr` |
| `AtomicLoad(acquire\|seq_cst)` | Aligned `mov` (8/16/32/64-bit) | `ldarb`/`ldarh`/`ldar` | `ldarb`/`ldarh`/`ldar` |
| `AtomicStore(relaxed)` | Aligned `mov` (8/16/32/64-bit) | `strb`/`strh`/`str` | `strb`/`strh`/`str` |
| `AtomicStore(release)` | Aligned `mov` (8/16/32/64-bit) | `stlrb`/`stlrh`/`stlr` | `stlrb`/`stlrh`/`stlr` |
| `AtomicStore(seq_cst)` | `xchg [ptr], reg` (implicit `LOCK`) | `stlrb`/`stlrh`/`stlr` | `stlrb`/`stlrh`/`stlr` |
| `AtomicXchg` | `xchg [ptr], reg` | `ldxr`/`ldaxr` + `stxr`/`stlxr` loop | `swp*` |
| `AtomicCas` | `lock cmpxchg [ptr], reg` | `ldxr`/`ldaxr` + `stxr`/`stlxr` (+ `clrex`) | `cas*` |
| `AtomicFetchAdd` / `Sub` | (`neg` +) `lock xadd [ptr], reg` | `ldxr`/`ldaxr` + `add`/`sub` + `stxr`/`stlxr` | `ldadd*` |
| `AtomicFetchAnd/Or/Xor` | `lock cmpxchg` CAS loop | `ldxr`/`ldaxr` + bitwise + `stxr`/`stlxr` | `ldclr`/`ldset`/`ldeor*` |
| `AtomicFence(acquire)` | Compiler barrier (0 bytes) | `dmb ishld` | `dmb ishld` |
| `AtomicFence(release\|acq_rel)` | Compiler barrier (0 bytes) | `dmb ish` | `dmb ish` |
| `AtomicFence(seq_cst)` | `mfence` (SSE2 baseline) | `dmb ish` | `dmb ish` |

AArch64 LL/SC loops under `--cpu=baseline` execute entirely in registers with no stack spills inside the exclusive monitor window.

## 4. Platform Backends in `std/sync.fsc`

- Linux (`x86_64`, `aarch64`): `libc.so.6` `pthread_create`/`pthread_join`/`pthread_detach` (keeps TLS and C-FFI libraries like Vulkan/SDL/glibc working cleanly), plus direct kernel `futex`, `sched_getaffinity`, `gettid`, and `sched_yield` syscalls.
- Android (`aarch64`): Bionic `libc.so` pthreads plus direct AArch64 `futex`, `sched_getaffinity`, `gettid`, and `sched_yield` syscalls.
- macOS (`aarch64`, `x86_64`, macOS 14.4+): `libSystem.B.dylib` pthreads, `pthread_threadid_np`, `sysconf(_SC_NPROCESSORS_ONLN)`, `sched_yield`, and public `os_sync_wait_on_address` / `os_sync_wake_by_address_any` / `os_sync_wake_by_address_all`.
- Windows (`x86_64`): `kernel32.dll` `CreateThread`, `WaitForSingleObject`, `CloseHandle`, `SwitchToThread`, `GetCurrentThreadId`, `GetSystemInfo`, `SRWLOCK`, and `CONDITION_VARIABLE`.

See [docs/stdlib.md](stdlib.md#stdsync) for the full `std.sync` API reference.

## 5. Thread-Safe Allocator, Verifier, and External Threads

- Default builds: `std/mem.fsc` uses 64 128-byte-aligned thread-stack-sharded `HeapShard` arenas (22 size classes each), and `compiler/mem_rt.fsc` uses 64 128-byte-aligned slab-sharded tables in `--memory=fast` (plus locked growable tables in `strict` and `provenance`).
- Startup mode and publication:
  - In normal executables, locking stays inactive until multithreaded mode is published, avoiding lock overhead in single-threaded code. `thread_spawn` and `thread_spawn_raw` call `mem_enable_mt()` (`seq_cst` store + `rt_enable_mt()`) before starting the OS thread.
  - In `--shared` libraries (`.so` / `.dylib`) built without `--single-threaded`, both `g_mem_mt_enabled` and `__ficsh_rt_mt_on` start initialized to `1` in `.data`, so host threads calling exported functions are immediately thread-safe without needing an init constructor.
  - External threads in executables (for example, C FFI callbacks running on an audio or driver thread): call `mem_enable_mt()` once during single-threaded startup before any foreign thread can enter FicshScript code.
- Single-threaded builds (`--single-threaded`): sets `@cfg(threading == "single")` and omits locking instructions from both `std/mem.fsc` and `<ficsh_rt>`.
- Growable verifier tables: `<ficsh_rt>` starts in `.bss` (8,192 slots, zero startup `mmap`) and grows/compacts dynamically via direct OS memory allocation under internal locks whenever load exceeds 70%, avoiding re-entrancy with `heap_alloc`.

## 6. Planned Thread-Local Storage (`@thread_local`)

Native `@thread_local var x: T` is planned for a future release (`PT_TLS` on ELF64, `.tls` / `IMAGE_TLS_DIRECTORY64` on PE32+, and Mach-O TLV sections on macOS). Until then, pass a typed per-thread `*Ctx` pointer to `thread_spawn[T]` or `parallel_for`.
