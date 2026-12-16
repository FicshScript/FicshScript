# FicshScript Concurrency & Multithreading Specification (26.3.2.0)

FicshScript exposes native OS threads, hardware atomics, and explicit synchronization primitives without a mandatory green-thread scheduler, garbage collector, borrow checker, or hidden background threads.

Sections 1–5 describe host threads. For kernels and asynchronous submissions see [GPU synchronization](#gpu-synchronization).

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

### Memory Ordering Tags

All 11 `@atomic_*` intrinsics take explicit contextual ordering tags (not integer constants or keywords):

- `relaxed` — Atomicity only
- `acquire` — Prevents later memory ops moving before this op
- `release` — Prevents earlier memory ops moving after this op
- `acq_rel` — Acquire + release (RMW and fences)
- `seq_cst` — Sequential consistency

### Supported Types and Alignment

- Widths: naturally aligned 8-bit (`i8`, `u8`, `bool`), 16-bit (`i16`, `u16`), 32-bit (`i32`, `u32`), 64-bit (`i64`, `u64`), and 64-bit pointers (`*T`, `*const T`, `*void`).
- Targets must be naturally aligned (`alignof(T)`). Unaligned atomics are undefined behavior.
- `@atomic_load` accepts `*T` or `*const T`; mutating atomics require a mutable `*T`. `@atomic_load`, `@atomic_store`, `@atomic_xchg`, `@atomic_cas`, and `@atomic_cas_val` accept `**T` directly and preserve `*T` types. `@atomic_fetch_add/sub/and/or/xor` apply to integer and `bool` types (not pointers).

### Valid Ordering Combinations

Invalid orderings are compile errors:

| Intrinsic | Valid Orderings |
|---|---|
| `@atomic_load(ptr, ord)` | `relaxed`, `acquire`, `seq_cst` |
| `@atomic_store(ptr, val, ord)` | `relaxed`, `release`, `seq_cst` |
| `@atomic_xchg(ptr, val, ord)` | `relaxed`, `acquire`, `release`, `acq_rel`, `seq_cst` |
| `@atomic_fetch_add/sub/and/or/xor(ptr, val, ord)` | `relaxed`, `acquire`, `release`, `acq_rel`, `seq_cst` |
| `@atomic_cas(ptr, exp_ptr, des, succ, fail)` / `@atomic_cas_val(ptr, exp, des, succ, fail)` | `succ`: any of the 5 tags; `fail`: `relaxed`, `acquire`, or `seq_cst`, with `fail <= succ` (`succ == release` requires `fail == relaxed`; `succ == acq_rel` rejects `fail == seq_cst`) |
| `@atomic_fence(ord)` | `acquire`, `release`, `acq_rel`, `seq_cst` |

### Compare-Exchange Semantics

Both CAS intrinsics are strong (no spurious failures):

- `@atomic_cas(ptr: *T, expected: *T, desired: T, succ, fail) -> bool`: compares `*ptr == *expected`. On match, writes `desired` to `*ptr` (`succ`) and returns `true`. On mismatch, writes the observed value into `*expected` (`fail`) and returns `false`.
- `@atomic_cas_val(ptr: *T, expected: T, desired: T, succ, fail) -> T`: compares `*ptr == expected`, writes `desired` if equal, and always returns the previous value read from `*ptr`.

## 3. Atomic IR and Backend Lowering

### IR Opcodes (`compiler/ir/ir_defs.fsc`)

All atomics lower into architecture-independent IR instructions carrying element `tid` and ordering metadata:
- `AtomicLoad` (`dst = load(a)`, `imm = ord`)
- `AtomicStore` (`store(a, b)`, `imm = ord`)
- `AtomicXchg` (`dst = xchg(a, b)`, `imm = ord`)
- `AtomicCas` (`dst = old_val`, `a = ptr`, `b = expected`, `aux = desired`, `imm = succ | (fail << 4)`)
- `AtomicFetchAdd`, `AtomicFetchSub`, `AtomicFetchAnd`, `AtomicFetchOr`, `AtomicFetchXor` (`dst = old_val`, `a = ptr`, `b = operand`, `imm = ord`)
- `AtomicFence` (`imm = ord`)

### Optimizer Rules (`compiler/opt/`)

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

- `Mutex` and `RWLock` are compact 8-byte zero-initialized futex/SRWLOCK structs (adaptive spin + waiter tracking on POSIX/macOS, native `SRWLOCK` on Windows), and `Channel[T]` uses a cache-line-aligned (`@align(64)`) adaptive spin-mutex bounded ring buffer with single-flight futex/CV wakeups.

See [docs/stdlib.md](stdlib.md#stdsync) for the full `std.sync` API reference.

## 5. Thread-Safe Allocator, Verifier, Concurrency Auditing, and External Threads

- Default builds (`std/mem.fsc` + `compiler/mem_rt/`):
  - **Heap allocator:** Uses a PageMap slab allocator (`33` headerless size classes up to 48 KB in checked modes, or `22` inline-header classes up to 32 KB in `--memory=off`, with direct `os_mmap` above) paired with per-thread OS-TLS `ThreadHeap` caches and owner-only slab reclamation in multithreaded mode (eliminating stack-hashing contention across cores), falling back to 64 128-byte-aligned `HeapShard`s for pre-MT or unattached threads.
  - **Runtime verifier:** Demand runtime synthesis omits unused verifier tables completely. When active, `--memory=fast` uses the wait-free 3-level radix PageMap (`16.5 KiB` BSS root) + BiBOP slab metadata (with 64-shard lazily attached hash tables as fallback), while `--memory=verified`, `strict`, `provenance`, and `full` combine PageMap/BiBOP with a write-once 2-level record directory (`4,096` initial records in `.bss`, growing dynamically via direct OS allocation up to `2^31` records without re-entering `heap_alloc`), lock-free seqlock reads, wait-free multithreaded stack-bounds lookup, and Knuth-R backward-shift deletion. Programs that may run multithreaded use a seqlock+epoch multithreaded MRU cache; provably single-threaded programs keep the simpler zero-overhead MRU.
  - **Static & dynamic race verification:** The static auditor (`compiler/audit/`) runs CFG-lockset concurrency and concurrent-UAF auditing by default on multithreaded code. `--memory=tsan` and `--memory=full` (or `--sanitize=tsan`) add proof-elided FastTrack vector-clock data-race detection across up to 64 active OS thread slots—checking shared heap/global accesses and address-taken locals whose address can reach another thread (locals whose address stays inside the function are not race-checked), verifying observed interleavings dynamically rather than statically proving race freedom across all schedules.
- Startup mode and publication:
  - In normal executables, locking stays inactive until multithreaded mode is published, avoiding lock overhead in single-threaded code. `thread_spawn` and `thread_spawn_raw` call `mem_enable_mt()` (`seq_cst` store + `@rt_enable_mt()`) before starting the OS thread.
  - In `--shared` libraries (`.so` / `.dylib`) built without `--single-threaded`, both `g_mem_mt_enabled` and `__ficsh_rt_mt_on` start initialized to `1` in `.data`, so host threads calling exported functions are immediately thread-safe without needing an init constructor.
  - External threads in executables (for example, C FFI callbacks running on an audio or driver thread): call `mem_enable_mt()` once during single-threaded startup before any foreign thread can enter FicshScript code.
- Single-threaded builds (`--single-threaded`): sets `when threading == "single"` and omits locking instructions from both `std/mem.fsc` and `<ficsh_rt>`.

## GPU synchronization

Device memory ordering and execution synchronization are separate. An atomic or fence does not wait for other work-items to reach it. A barrier synchronizes participating invocations and orders the memory classes shown here:

| Operation | Scope | Memory ordered |
|---|---|---|
| Atomics through `*global T` | Device | Global and shared, according to the order |
| Atomics through `*shared T` | Workgroup | Global and shared, according to the order |
| `@atomic_fence(ord)` | Device | Global and shared, according to the order |
| `@barrier_workgroup()` | Workgroup | Shared |
| `@barrier_workgroup_all()` | Workgroup | Shared and global |
| `@barrier_subgroup()` | Subgroup | Shared and global |

GPU atomics accept naturally aligned `i32`, `u32`, `i64` and `u64` in the specified spaces, subject to [target capabilities](gpu.md#work-items-barriers-and-atomics). The [ordering combinations](#valid-ordering-combinations) apply; device `@atomic_fetch_min` and `@atomic_fetch_max` use the fetch-operation orders. Relaxed accesses are atomic but do not publish other writes. A release orders earlier memory operations and an acquire orders later ones. Use matching scopes and a release/acquire pair when publishing data through a flag. Implementations may use stronger ordering, including on failed compare-exchange.

All work-items in a workgroup must reach the same workgroup barriers in the same order. A barrier after a conditional write belongs **outside** the condition. `@coop_mma_16x16x16_f16_f32` is also workgroup-collective; pass the same operands in every invocation and synchronize before reusing the result. A subgroup shuffle must read from a participating lane. There is no grid-wide barrier: use separate, ordered kernel launches for a dependency across all workgroups.

### Host and device ordering

- Use one host submitter per device. Queues order their own submissions. Different queues can progress independently; do not assume either overlap or ordering between them.
- A successful `gpu_wait(&dev, t)` or `gpu_poll(&dev, t) == GPU_OK` observes completion through ticket `t` on its issuing queue, including prior downloads. `GPU_PENDING` is not completion. `gpu_sync(&q)` covers only `q`.
- To consume work from queue A on queue B, call `gpu_queue_wait(&b, ticket_from_a)` **before** submitting the dependent work to B. This is a host wait. It does not order work already submitted to B.
- Keep device allocations and host download destinations alive until successful observation. A timeout is not cancellation. See [queue and transfer contracts](stdlib.md#stdgpu). Host TSan does not check races among device work-items.

## 6. Planned Thread-Local Storage (`@thread_local`)

Language-level `@thread_local var x: T` syntax is planned for a future release (`PT_TLS` on ELF64, `.tls` / `IMAGE_TLS_DIRECTORY64` on PE32+, and Mach-O TLV sections on macOS). While `std.mem` and `std.sync` internally use OS TLS/FLS keys (`pthread_key_*` / `FlsAlloc`) to attach per-thread `ThreadHeap`s, user code should pass a typed per-thread `*Ctx` pointer to `thread_spawn[T]` or `parallel_for`.
